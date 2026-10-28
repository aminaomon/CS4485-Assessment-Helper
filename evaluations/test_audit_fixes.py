"""Fixes from the observer-request permission audit (docs/OBSERVER_REQUEST_PERMISSIONS.md).

D2: an evaluation flagged "needs committee attention" must have a way forward,
    and only the committee may take it.
D5: an observer request can't be answered (accepted or declined) after its
    7-day response deadline.
"""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse

from observations.models import ObserverRequest
from observations.services import ObserverRequestError, create_observer_request, update_observer_request

from .authorization import WorkflowDenied
from .services import StatusTransitionError, change_assessment_status, enroll
from .testing import WorkflowFixtures


class NeedsCommitteeAttentionTests(WorkflowFixtures, TestCase):
    """D2: needs_ac is no longer a dead end."""

    def flagged(self):
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        ready = change_assessment_status(self.committee, assessment, "candidates_ready")
        return change_assessment_status(self.committee, ready, "needs_ac")

    def test_committee_can_return_flagged_evaluation_to_candidates(self):
        resumed = change_assessment_status(self.committee, self.flagged(), "candidates_ready")
        self.assertEqual(resumed.status, "candidates_ready")
        # The workflow continues normally afterwards.
        create_observer_request(self.owner, resumed, self.jordan.pk, at=self.now)
        resumed.refresh_from_db()
        self.assertEqual(resumed.status, "requested")

    def test_committee_can_cancel_flagged_evaluation(self):
        cancelled = change_assessment_status(self.committee, self.flagged(), "cancelled")
        self.assertEqual(cancelled.status, "cancelled")

    def test_only_committee_can_resolve_flagged_evaluation(self):
        flagged = self.flagged()
        for actor in (self.owner, self.observer, self.unrelated, self.admin, self.unlinked):
            for status in ("candidates_ready", "cancelled"):
                with self.subTest(actor=actor.username, status=status):
                    with self.assertRaises(WorkflowDenied):
                        change_assessment_status(actor, flagged, status)
        flagged.refresh_from_db()
        self.assertEqual(flagged.status, "needs_ac")

    def test_flagged_evaluation_cannot_skip_ahead(self):
        flagged = self.flagged()
        for status in ("requested", "observer_assigned", "observation_scheduled", "complete"):
            with self.subTest(status=status):
                with self.assertRaises(StatusTransitionError):
                    change_assessment_status(self.committee, flagged, status)

    def test_committee_page_offers_and_performs_the_way_out(self):
        flagged = self.flagged()
        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_cycles"))
        self.assertContains(page, "Return to candidates")
        self.assertContains(page, "Cancel evaluation")
        self.client.post(
            reverse("accounts:committee_transition", args=[flagged.pk]),
            {"status": "candidates_ready", "expected_status": "needs_ac"},
        )
        flagged.refresh_from_db()
        self.assertEqual(flagged.status, "candidates_ready")

    def test_faculty_cannot_use_the_committee_button(self):
        flagged = self.flagged()
        self.client.force_login(self.owner)
        response = self.client.post(
            reverse("accounts:committee_transition", args=[flagged.pk]),
            {"status": "cancelled", "expected_status": "needs_ac"},
        )
        self.assertEqual(response.status_code, 403)
        flagged.refresh_from_db()
        self.assertEqual(flagged.status, "needs_ac")


class ResponseDeadlineTests(WorkflowFixtures, TestCase):
    """D5: the 7-day deadline closes both answers, not only accept."""

    def setUp(self):
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        self.assessment = change_assessment_status(self.committee, assessment, "candidates_ready")
        self.row = create_observer_request(self.owner, self.assessment, self.jordan.pk, at=self.now)

    def test_decline_before_deadline_still_works(self):
        row = update_observer_request(self.observer, self.row, "declined", at=self.now + timedelta(days=6))
        self.assertEqual(row.status, "declined")

    def test_accept_and_decline_are_both_closed_after_deadline(self):
        late = self.row.expires_at + timedelta(minutes=1)
        for answer in ("accepted", "declined"):
            with self.subTest(answer=answer):
                with self.assertRaisesMessage(ObserverRequestError, "deadline"):
                    update_observer_request(self.observer, self.row, answer, at=late)
        self.row.refresh_from_db()
        self.assertEqual(self.row.status, ObserverRequest.Status.PENDING)

    def test_deadline_is_exact(self):
        with self.assertRaises(ObserverRequestError):
            update_observer_request(self.observer, self.row, "declined", at=self.row.expires_at)

    def test_cancel_after_deadline_is_still_allowed_for_cleanup(self):
        late = self.row.expires_at + timedelta(days=1)
        row = update_observer_request(self.owner, self.row, "cancelled", at=late)
        self.assertEqual(row.status, "cancelled")
