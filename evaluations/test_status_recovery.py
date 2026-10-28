"""Recovery and command checks for the saved evaluation workflow."""

from io import StringIO

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse

from observations.services import create_observer_request, update_observer_request

from .authorization import WorkflowDenied
from .models import Assessment
from .services import StatusTransitionError, change_assessment_status, enroll
from .testing import WorkflowFixtures


class WorkflowRecoveryTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)

    def ready(self):
        self.assessment = change_assessment_status(self.committee, self.assessment, "candidates_ready")

    def accepted(self):
        self.ready()
        row = create_observer_request(self.owner, self.assessment, self.jordan.pk, at=self.now)
        update_observer_request(self.observer, row, "accepted", at=self.now)
        self.assessment.refresh_from_db()

    def command(self, status, **overrides):
        options = {
            "cycle_id": self.cycle.pk, "actor": self.committee.username,
            "expected_status": self.assessment.status, "status": status, "stdout": StringIO(),
        }
        options.update(overrides)
        call_command("set_evaluation_status", **options)

    def test_committee_can_resume_overdue_at_each_supported_step(self):
        self.accepted()
        for target in ("observation_scheduled", "form_pending", "signature_pending"):
            with self.subTest(target=target):
                self.assessment = change_assessment_status(self.committee, self.assessment, "overdue")
                with self.assertRaises(WorkflowDenied):
                    change_assessment_status(self.owner, self.assessment, target)
                self.assessment = change_assessment_status(self.committee, self.assessment, target)
                self.assertEqual(Assessment.objects.get(pk=self.assessment.pk).status, target)

    def test_committee_can_resolve_review_and_continue_to_observer_acceptance(self):
        self.ready()
        review = change_assessment_status(self.committee, self.assessment, "needs_ac")
        with self.assertRaises(WorkflowDenied):
            change_assessment_status(self.owner, review, "candidates_ready")
        ready = change_assessment_status(self.committee, review, "candidates_ready")
        row = create_observer_request(self.owner, ready, self.jordan.pk, at=self.now)
        update_observer_request(self.observer, row, "accepted", at=self.now)
        ready.refresh_from_db()
        self.assertEqual(ready.status, "observer_assigned")

    def test_only_committee_can_cancel_review(self):
        self.ready()
        review = change_assessment_status(self.committee, self.assessment, "needs_ac")
        with self.assertRaises(WorkflowDenied):
            change_assessment_status(self.owner, review, "cancelled")
        self.assertEqual(change_assessment_status(self.committee, review, "cancelled").status, "cancelled")

    def test_committee_can_resume_review_from_the_cycle_page(self):
        self.ready()
        self.assessment = change_assessment_status(self.committee, self.assessment, "needs_ac")
        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_cycles"))
        self.assertContains(page, "Resume observer coordination")
        response = self.client.post(reverse("accounts:committee_transition", args=[self.assessment.pk]), {
            "status": "candidates_ready", "expected_status": "needs_ac",
        })
        self.assertRedirects(response, reverse("accounts:committee_cycles"))
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "candidates_ready")

    def test_completed_cycle_hides_actions_for_its_earlier_assessment_status(self):
        self.cycle.status = "complete"
        self.cycle.save(update_fields=["status"])
        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_cycles"))
        self.assertNotContains(page, "Mark candidates ready")

    def test_command_uses_role_and_stale_status_checks(self):
        for overrides in ({"actor": self.owner.username}, {"actor": self.admin.username},
                          {"actor": "missing-account"}, {"expected_status": "candidates_ready"}):
            with self.subTest(overrides=overrides), self.assertRaises(CommandError):
                self.command("candidates_ready", **overrides)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "signed_up")
        self.command("candidates_ready")
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "candidates_ready")

    def test_command_rejects_skipped_steps_and_missing_requests(self):
        for target in ("complete", "signature_pending", "observer_assigned", "observation_scheduled"):
            with self.subTest(target=target), self.assertRaises(CommandError):
                self.command(target)
        self.ready()
        with self.assertRaisesMessage(CommandError, "observer request"):
            self.command("requested")
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "candidates_ready")

    def test_inactive_actor_and_terminal_status_are_rejected(self):
        self.committee.is_active = False
        self.committee.save()
        with self.assertRaises(CommandError):
            self.command("candidates_ready")
        self.assessment = change_assessment_status(self.owner, self.assessment, "cancelled")
        with self.assertRaises(StatusTransitionError):
            change_assessment_status(self.owner, self.assessment, "signed_up")

    def test_command_preserves_request_consistency_and_formal_cycle_history(self):
        self.accepted()
        self.command("observation_scheduled")
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "observation_scheduled")
        self.assertEqual(self.assessment.observer_requests.get().status, "accepted")
        self.cycle.refresh_from_db()
        self.taylor.refresh_from_db()
        self.assertEqual(self.cycle.status, "due")
        self.assertIsNone(self.taylor.last_completed_evaluation)
