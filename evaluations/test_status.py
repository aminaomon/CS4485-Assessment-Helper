from django.contrib.auth.models import AnonymousUser
from django.test import TestCase

from .authorization import WorkflowDenied
from .models import Assessment
from .services import StatusTransitionError, change_assessment_status, enroll
from .testing import WorkflowFixtures


class AssessmentStatusTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)

    def test_committee_without_faculty_link_can_prepare_and_escalate(self):
        ready = change_assessment_status(self.committee, self.assessment, "candidates_ready")
        escalated = change_assessment_status(self.committee, ready, "needs_ac")
        escalated.refresh_from_db()
        self.assertEqual(escalated.status, "needs_ac")

    def test_owner_or_committee_can_cancel_a_signed_up_assessment(self):
        for user in (self.owner, self.committee):
            with self.subTest(user=user):
                Assessment.objects.filter(pk=self.assessment.pk).update(status="signed_up")
                result = change_assessment_status(user, self.assessment, "cancelled")
                self.assertEqual(result.status, "cancelled")

    def test_owner_cannot_generate_or_escalate_candidates(self):
        with self.assertRaises(WorkflowDenied):
            change_assessment_status(self.owner, self.assessment, "candidates_ready")
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "signed_up")

    def test_wrong_roles_unlinked_and_anonymous_are_denied_at_service(self):
        for user in (self.unrelated, self.observer, self.admin, self.unlinked, AnonymousUser(), None):
            with self.subTest(user=user), self.assertRaises(WorkflowDenied):
                change_assessment_status(user, self.assessment, "cancelled")
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "signed_up")

    def test_invalid_jumps_unknown_and_reserved_states_are_rejected(self):
        for new_status in ("requested", "observer_assigned", "complete", "overdue", "form_pending", "signed_up", "invalid", [], None):
            with self.subTest(status=new_status), self.assertRaises(StatusTransitionError):
                change_assessment_status(self.committee, self.assessment, new_status)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "signed_up")

    def test_stale_instance_and_stale_explicit_state_are_rejected(self):
        ready = change_assessment_status(self.committee, self.assessment, "candidates_ready")
        with self.assertRaises(StatusTransitionError):
            change_assessment_status(self.committee, self.assessment, "needs_ac")
        with self.assertRaises(StatusTransitionError):
            change_assessment_status(self.committee, ready, "needs_ac", expected_status="signed_up")
        ready.refresh_from_db()
        self.assertEqual(ready.status, "candidates_ready")

    def test_terminal_assessments_cannot_change_or_reopen(self):
        # needs_ac is no longer terminal: the committee can resolve it
        # (see test_audit_fixes.NeedsCommitteeAttentionTests).
        for status in ("cancelled", "observer_assigned"):
            Assessment.objects.filter(pk=self.assessment.pk).update(status=status)
            self.assessment.refresh_from_db()
            for target in Assessment.Status.values:
                with self.subTest(status=status, target=target), self.assertRaises(StatusTransitionError):
                    change_assessment_status(self.committee, self.assessment, target)

    def test_needs_ac_only_returns_to_candidates_or_cancels(self):
        Assessment.objects.filter(pk=self.assessment.pk).update(status="needs_ac")
        self.assessment.refresh_from_db()
        for target in set(Assessment.Status.values) - {"candidates_ready", "cancelled"}:
            with self.subTest(target=target), self.assertRaises(StatusTransitionError):
                change_assessment_status(self.committee, self.assessment, target)

    def test_request_states_cannot_be_changed_without_request_operations(self):
        for status, target in (("candidates_ready", "requested"), ("requested", "observer_assigned"), ("requested", "candidates_ready")):
            Assessment.objects.filter(pk=self.assessment.pk).update(status=status)
            self.assessment.refresh_from_db()
            with self.subTest(status=status), self.assertRaises(StatusTransitionError):
                change_assessment_status(self.committee, self.assessment, target)
            self.assessment.refresh_from_db()
            self.assertEqual(self.assessment.status, status)
