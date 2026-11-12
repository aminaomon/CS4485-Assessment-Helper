import json
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from observations.services import create_observer_request, update_observer_request

from .models import Assessment
from .observation_workflow import acknowledge_observation, submit_observation
from .services import StatusTransitionError, change_assessment_status, enroll, signup_deadline_state
from .testing import WorkflowFixtures


class WorkflowCompletionTests(WorkflowFixtures, TestCase):
    def post_json(self, user, url, body):
        self.client.force_login(user)
        return self.client.post(url, json.dumps(body), content_type="application/json")

    def test_recently_evaluated_faculty_is_blocked_on_direct_post(self):
        self.taylor.last_completed_evaluation = self.semester.starts_on - timedelta(days=30)
        self.taylor.save()
        response = self.post_json(self.owner, reverse("evaluations:enroll"),
                                  {"course_id": self.course.pk, "preferred_date": self.preferred_date.isoformat()})
        self.assertEqual(response.status_code, 400)
        self.assertIn("not yet due", response.json()["error"])
        self.assertFalse(Assessment.objects.exists())

    def test_assessment_moves_through_workflow_and_rejects_jumps(self):
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        assessment = change_assessment_status(self.committee, assessment, "candidates_ready")
        row = create_observer_request(self.owner, assessment, self.jordan.pk, at=self.now)
        update_observer_request(self.observer, row, "accepted", at=self.now)
        assessment = Assessment.objects.get(pk=assessment.pk)
        with self.assertRaises(StatusTransitionError):
            change_assessment_status(self.committee, assessment, "complete")
        assessment = change_assessment_status(self.committee, assessment, "observation_scheduled")
        assessment = change_assessment_status(self.committee, assessment, "overdue")
        assessment = change_assessment_status(self.committee, assessment, "observation_scheduled")
        submit_observation(
            self.observer, assessment,
            ratings={label: 4 for label in assessment.observation_template_snapshot["criteria"]},
            comments="Students explained their reasoning during the discussion.", signature=self.jordan.display_name,
        )
        assessment.refresh_from_db()
        assessment.reflection_strengths = "Students compared their solutions."
        assessment.reflection_growth = "Leave more time for questions."
        assessment.reflection_additional = "Review the exercise at the next class."
        assessment.save(update_fields=["reflection_strengths", "reflection_growth", "reflection_additional"])
        assessment = change_assessment_status(self.owner, assessment, "signature_pending")
        acknowledge_observation(self.owner, assessment, signature=self.taylor.display_name)
        self.assertEqual(Assessment.objects.get(pk=assessment.pk).status, "complete")
        self.cycle.refresh_from_db()
        self.taylor.refresh_from_db()
        self.assertEqual(self.cycle.status, "complete")
        self.assertEqual(self.taylor.last_completed_evaluation, timezone.localdate())

    def test_deadline_state_follows_controlled_dates(self):
        self.semester.signup_deadline = self.now + timedelta(days=10)
        self.semester.save()
        self.assertEqual(signup_deadline_state(self.cycle, at=self.now), "upcoming")
        self.assertEqual(signup_deadline_state(self.cycle, at=self.now + timedelta(days=8)), "due_soon")
        self.assertEqual(signup_deadline_state(self.cycle, at=self.now + timedelta(days=11)), "overdue")
        enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        self.assertEqual(signup_deadline_state(self.cycle, at=self.now + timedelta(days=11)), "signed_up")

    def test_due_soon_and_overdue_indicators_follow_saved_deadline(self):
        self.client.force_login(self.owner)
        self.semester.signup_deadline = timezone.now() + timedelta(days=2, hours=1)
        self.semester.save()
        self.assertContains(self.client.get(reverse("accounts:faculty_dashboard")), "Sign-up closes in 2 days")
        self.semester.signup_deadline = timezone.now() - timedelta(minutes=1)
        self.semester.save()
        self.assertContains(self.client.get(reverse("accounts:faculty_dashboard")), "Sign-up overdue")
        self.client.force_login(self.committee)
        self.assertContains(self.client.get(reverse("accounts:committee_dashboard")), "1 overdue")

    def test_denied_api_action_returns_json_403(self):
        response = self.post_json(self.committee, reverse("evaluations:enroll"), {"course_id": self.course.pk})
        self.assertEqual(response.status_code, 403)
        self.assertIn("faculty account", response.json()["error"])
