from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser, Group
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from accounts import roles
from evaluations.authorization import WorkflowDenied
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import StatusTransitionError, change_assessment_status, enroll
from evaluations.testing import WorkflowFixtures

from .models import ObserverRequest
from .services import (
    ObserverRequestError, create_observer_request, expire_due_requests,
    get_observer_request, list_observer_requests, update_observer_request,
)


class ObserverRequestTests(WorkflowFixtures, TestCase):
    def setUp(self):
        signed_up = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        self.assessment = change_assessment_status(self.committee, signed_up, "candidates_ready")

    def request_observer(self, **changes):
        values = dict(user=self.owner, assessment=self.assessment, candidate_id=self.jordan.pk, at=self.now)
        values.update(changes)
        return create_observer_request(**values)

    def test_create_and_read_keeps_associations_and_audit_timestamps(self):
        row = self.request_observer()
        self.assertEqual(row.assessment, self.assessment)
        self.assertEqual(row.candidate, self.jordan)
        self.assertEqual(row.created_by, self.owner)
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.expires_at, self.now + timedelta(days=7))
        self.assertIsNone(row.answered_at)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "requested")
        self.assertEqual(get_observer_request(self.observer, row.pk)["candidate_id"], self.jordan.pk)
        self.assertEqual(len(list_observer_requests(self.owner, self.assessment)), 1)

    def test_accept_assigns_the_observer_and_blocks_another_request(self):
        row = self.request_observer()
        accepted = update_observer_request(self.observer, row, "accepted", at=self.now)
        self.assertEqual(accepted.candidate_id, row.candidate_id)
        self.assertEqual(accepted.assessment_id, row.assessment_id)
        self.assertEqual(accepted.answered_at, self.now)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "observer_assigned")
        with self.assertRaises(ObserverRequestError):
            self.request_observer(candidate_id=self.other.pk)

    def test_decline_and_permitted_cancellations_return_to_candidates_ready(self):
        for actor, status in ((self.observer, "declined"), (self.owner, "cancelled"), (self.committee, "cancelled")):
            with self.subTest(status=status, actor=actor):
                row = self.request_observer()
                self.assertEqual(update_observer_request(actor, row, status, at=self.now).status, status)
                self.assessment.refresh_from_db()
                self.assertEqual(self.assessment.status, "candidates_ready")
        self.assertEqual(ObserverRequest.objects.count(), 3)

    def test_self_request_and_bad_candidate_ids_are_rejected(self):
        for candidate_id in (self.taylor.pk, 999999, None, [], True, "not-an-id"):
            with self.subTest(candidate=candidate_id), self.assertRaises(ObserverRequestError):
                self.request_observer(candidate_id=candidate_id)
        self.assertFalse(ObserverRequest.objects.exists())

    def test_only_owner_with_faculty_role_can_send(self):
        for actor in (self.observer, self.unrelated, self.committee, self.admin, self.unlinked, AnonymousUser(), None):
            with self.subTest(actor=actor), self.assertRaises(WorkflowDenied):
                self.request_observer(user=actor)
        self.assertFalse(ObserverRequest.objects.exists())

    def test_second_pending_request_is_rejected(self):
        row = self.request_observer()
        with self.assertRaises(ObserverRequestError):
            self.request_observer(candidate_id=self.other.pk)
        self.assertEqual(ObserverRequest.objects.count(), 1)
        self.assertEqual(ObserverRequest.objects.get().pk, row.pk)

    def test_database_enforces_one_pending_or_accepted_combined(self):
        row = self.request_observer()
        for status in ("pending", "accepted"):
            with self.subTest(status=status), self.assertRaises(IntegrityError), transaction.atomic():
                ObserverRequest.objects.create(assessment=self.assessment, candidate=self.other, created_by=self.owner, status=status)
        update_observer_request(self.observer, row, "accepted", at=self.now)
        with self.assertRaises(IntegrityError), transaction.atomic():
            ObserverRequest.objects.create(assessment=self.assessment, candidate=self.other, created_by=self.owner)

    def test_wrong_actor_cannot_respond_cancel_or_expire(self):
        row = self.request_observer()
        denied = (
            (self.owner, "accepted"), (self.owner, "declined"), (self.unrelated, "accepted"),
            (self.unrelated, "cancelled"), (self.committee, "accepted"), (self.admin, "cancelled"),
            (self.observer, "cancelled"), (self.owner, "expired"), (self.committee, "expired"),
            (self.observer, "invalid"), (self.observer, []), (self.unlinked, "accepted"),
            (AnonymousUser(), "accepted"), (None, "accepted"),
        )
        for actor, status in denied:
            with self.subTest(actor=actor, status=status), self.assertRaises(WorkflowDenied):
                update_observer_request(actor, row, status, at=self.now)
        row.refresh_from_db()
        self.assertEqual(row.status, "pending")

    def test_faculty_link_without_faculty_role_does_not_authorize_response(self):
        row = self.request_observer()
        self.observer.groups.set([Group.objects.get(name=roles.ADMINISTRATOR)])
        self.observer.__dict__.pop("_app_roles", None)
        with self.assertRaises(WorkflowDenied):
            update_observer_request(self.observer, row, "accepted", at=self.now)

    def test_terminal_and_stale_requests_cannot_change(self):
        row = self.request_observer()
        declined = update_observer_request(self.observer, row, "declined", at=self.now)
        for current in (row, declined):
            with self.subTest(status=current.status), self.assertRaises(ObserverRequestError):
                update_observer_request(self.observer, current, "accepted", at=self.now)
        row.refresh_from_db()
        self.assertEqual(row.status, "declined")

    def test_immutable_relationship_mutations_are_rejected(self):
        row = self.request_observer()
        row.candidate = self.other
        with self.assertRaises(ValidationError):
            row.save()
        with self.assertRaises(ObserverRequestError):
            update_observer_request(self.observer, row, "accepted", at=self.now)
        row.refresh_from_db()
        cycle = EvaluationCycle.objects.create(faculty=self.jordan, semester=self.semester)
        row.assessment = Assessment.objects.create(faculty=self.jordan, cycle=cycle)
        with self.assertRaises(ValidationError):
            row.save()
        with self.assertRaises(ObserverRequestError):
            update_observer_request(self.observer, row, "accepted", at=self.now)
        row.refresh_from_db()
        self.assertEqual(row.assessment_id, self.assessment.pk)
        self.assertEqual(row.candidate_id, self.jordan.pk)

    def test_original_creator_and_send_timestamps_cannot_be_rewritten(self):
        row = self.request_observer()
        changes = (
            ("created_by", self.committee),
            ("sent_at", self.now - timedelta(hours=1)),
            ("expires_at", row.expires_at + timedelta(days=1)),
        )
        for field, value in changes:
            row.refresh_from_db()
            setattr(row, field, value)
            with self.subTest(field=field), self.assertRaises(ValidationError):
                row.save(update_fields=[field])
        row.refresh_from_db()
        self.assertEqual(row.created_by_id, self.owner.pk)
        self.assertEqual(row.sent_at, self.now)
        self.assertEqual(row.expires_at, self.now + timedelta(days=7))

    def test_responses_before_the_send_time_leave_both_records_unchanged(self):
        row = self.request_observer()
        for actor, status in ((self.observer, "accepted"), (self.observer, "declined"), (self.owner, "cancelled")):
            with self.subTest(status=status), self.assertRaisesMessage(ObserverRequestError, "before it was sent"):
                update_observer_request(actor, row, status, at=self.now - timedelta(microseconds=1))
        row.refresh_from_db()
        self.assessment.refresh_from_db()
        self.assertEqual(row.status, "pending")
        self.assertIsNone(row.answered_at)
        self.assertEqual(self.assessment.status, "requested")

    def test_model_validation_rejects_self_request(self):
        with self.assertRaises(ValidationError):
            ObserverRequest(assessment=self.assessment, candidate=self.taylor, created_by=self.owner).full_clean()

    def test_creation_rolls_back_if_assessment_transition_fails(self):
        with patch("observations.services._transition_locked", side_effect=StatusTransitionError("simulated conflict")):
            with self.assertRaises(StatusTransitionError):
                self.request_observer()
        self.assertFalse(ObserverRequest.objects.exists())
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "candidates_ready")

    def test_response_rolls_back_if_assessment_transition_fails(self):
        row = self.request_observer()
        with patch("observations.services._transition_locked", side_effect=StatusTransitionError("simulated conflict")):
            with self.assertRaises(StatusTransitionError):
                update_observer_request(self.observer, row, "accepted", at=self.now)
        row.refresh_from_db()
        self.assessment.refresh_from_db()
        self.assertEqual(row.status, "pending")
        self.assertIsNone(row.answered_at)
        self.assertEqual(self.assessment.status, "requested")

    def test_system_expiry_synchronizes_both_records(self):
        row = self.request_observer()
        self.assertEqual(expire_due_requests(at=row.expires_at - timedelta(microseconds=1)), 0)
        self.assertEqual(expire_due_requests(at=row.expires_at), 1)
        self.assertEqual(expire_due_requests(at=row.expires_at + timedelta(days=1)), 0)
        row.refresh_from_db()
        self.assessment.refresh_from_db()
        self.assertEqual(row.status, "expired")
        self.assertEqual(row.answered_at, row.expires_at)
        self.assertEqual(self.assessment.status, "candidates_ready")

    def test_late_expiry_keeps_the_original_deadline_and_records_processing_time(self):
        row = self.request_observer()
        processed_at = row.expires_at + timedelta(hours=2)
        self.assertEqual(expire_due_requests(at=processed_at), 1)
        row.refresh_from_db()
        self.assertEqual(row.status, "expired")
        self.assertEqual(row.expires_at, self.now + timedelta(days=7))
        self.assertEqual(row.answered_at, processed_at)

    def test_expired_pending_request_cannot_be_accepted(self):
        row = self.request_observer()
        with self.assertRaises(ObserverRequestError):
            update_observer_request(self.observer, row, "accepted", at=row.expires_at)
        row.refresh_from_db()
        self.assertEqual(row.status, "pending")

    def test_expiry_command_processes_due_requests(self):
        row = self.request_observer()
        output = StringIO()
        with patch("evaluations.services.timezone.now", return_value=row.expires_at):
            call_command("expire_observer_requests", stdout=output)
        self.assertIn("Expired 1", output.getvalue())

    def test_owner_history_redacts_declined_identity_and_candidate_loses_access(self):
        row = self.request_observer()
        update_observer_request(self.observer, row, "declined", at=self.now)
        payload = get_observer_request(self.owner, row.pk)
        self.assertEqual(payload["status"], "declined")
        self.assertIsNone(payload["candidate_id"])
        self.assertIsNone(payload["candidate_name"])
        for actor in (self.committee, self.admin):
            self.assertEqual(get_observer_request(actor, row.pk)["candidate_id"], self.jordan.pk)
        with self.assertRaises(WorkflowDenied):
            get_observer_request(self.observer, row.pk)
        with self.assertRaises(WorkflowDenied):
            list_observer_requests(self.observer, self.assessment)

    def test_other_faculty_and_anonymous_cannot_read_records(self):
        row = self.request_observer()
        for actor in (self.unrelated, self.unlinked, AnonymousUser(), None):
            with self.subTest(actor=actor), self.assertRaises(WorkflowDenied):
                get_observer_request(actor, row.pk)
            with self.subTest(actor=actor), self.assertRaises(WorkflowDenied):
                list_observer_requests(actor, self.assessment)
