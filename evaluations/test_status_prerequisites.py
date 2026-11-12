"""Persisted reports and acknowledgments control the final workflow steps."""
from datetime import timedelta
from unittest.mock import patch

from django.db import transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from observations.services import create_observer_request, update_observer_request

from .models import Assessment, ObservationReport, default_observation_criteria
from .observation_workflow import acknowledge_observation, submit_observation
from .services import (
    StatusTransitionError, _lock_assessment, _transition_locked, change_assessment_status, enroll,
)
from .testing import WorkflowFixtures


class StatusPrerequisiteTests(WorkflowFixtures, TestCase):
    def setUp(self):
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        assessment = change_assessment_status(self.committee, assessment, "candidates_ready")
        request = create_observer_request(self.owner, assessment, self.jordan.pk, at=self.now)
        update_observer_request(self.observer, request, "accepted", at=self.now)
        assessment.refresh_from_db()
        self.assessment = change_assessment_status(self.committee, assessment, "observation_scheduled")

    def signed_report(self):
        report = submit_observation(
            self.observer, self.assessment,
            ratings={label: 4 for label in default_observation_criteria()},
            comments="Students explained their solutions to the class.", signature=self.jordan.display_name,
        )
        self.assessment.refresh_from_db()
        return report

    def save_reflection(self):
        self.assessment.reflection_strengths = "Students compared several approaches."
        self.assessment.reflection_growth = "Leave more time for questions."
        self.assessment.reflection_additional = "Review the exercise next class."
        self.assessment.save(update_fields=[
            "reflection_strengths", "reflection_growth", "reflection_additional",
        ])

    def internal_transition(self, status):
        with transaction.atomic():
            return _transition_locked(_lock_assessment(self.assessment), status)

    def assert_not_complete(self, status):
        self.assessment.refresh_from_db()
        self.cycle.refresh_from_db()
        self.taylor.refresh_from_db()
        self.assertEqual(self.assessment.status, status)
        self.assertEqual(self.cycle.status, "due")
        self.assertIsNone(self.taylor.last_completed_evaluation)

    def test_status_api_cannot_replace_observer_report_submission(self):
        self.client.force_login(self.committee)
        response = self.client.post(reverse("evaluations:status", args=[self.assessment.pk]), {
            "status": "form_pending", "expected_status": "observation_scheduled",
        }, content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assertFalse(ObservationReport.objects.exists())
        self.assert_not_complete("observation_scheduled")

    def test_internal_transition_rejects_missing_or_wrong_observer_report(self):
        with self.assertRaises(StatusTransitionError):
            self.internal_transition("form_pending")
        report = self.signed_report()
        Assessment.objects.filter(pk=self.assessment.pk).update(status="observation_scheduled")
        ObservationReport.objects.filter(pk=report.pk).update(observer=self.other)
        with self.assertRaises(StatusTransitionError):
            self.internal_transition("form_pending")
        self.assert_not_complete("observation_scheduled")

    def test_signature_pending_requires_every_saved_reflection_field(self):
        self.signed_report()
        self.save_reflection()
        for field in ("reflection_strengths", "reflection_growth", "reflection_additional"):
            with self.subTest(field=field):
                self.save_reflection()
                Assessment.objects.filter(pk=self.assessment.pk).update(**{field: "   "})
                with self.assertRaises(StatusTransitionError):
                    change_assessment_status(self.owner, self.assessment, "signature_pending")
                self.assert_not_complete("form_pending")

    def test_status_api_cannot_skip_report_and_reflection(self):
        Assessment.objects.filter(pk=self.assessment.pk).update(status="form_pending")
        self.client.force_login(self.owner)
        response = self.client.post(reverse("evaluations:status", args=[self.assessment.pk]), {
            "status": "signature_pending", "expected_status": "form_pending",
        }, content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assert_not_complete("form_pending")

    def test_internal_completion_requires_both_signatures_and_matching_acknowledgment(self):
        report = self.signed_report()
        self.save_reflection()
        self.assessment = change_assessment_status(self.owner, self.assessment, "signature_pending")
        signed_at = timezone.now()
        for signature, acknowledgment in (("", signed_at), (self.taylor.display_name, None),
                                          (self.taylor.display_name, signed_at - timedelta(seconds=1))):
            with self.subTest(signature=signature, acknowledgment=acknowledgment):
                ObservationReport.objects.filter(pk=report.pk).update(
                    observee_signature=signature, observee_signed_at=signed_at,
                )
                Assessment.objects.filter(pk=self.assessment.pk).update(acknowledged_at=acknowledgment)
                with self.assertRaises(StatusTransitionError):
                    self.internal_transition("complete")
                self.assert_not_complete("signature_pending")

    def test_generic_completion_is_rejected_even_with_saved_signatures(self):
        report = self.signed_report()
        self.save_reflection()
        self.assessment = change_assessment_status(self.owner, self.assessment, "signature_pending")
        signed_at = timezone.now()
        ObservationReport.objects.filter(pk=report.pk).update(
            observee_signature=self.taylor.display_name, observee_signed_at=signed_at,
        )
        Assessment.objects.filter(pk=self.assessment.pk).update(acknowledged_at=signed_at)
        self.client.force_login(self.owner)
        response = self.client.post(reverse("evaluations:status", args=[self.assessment.pk]), {
            "status": "complete", "expected_status": "signature_pending",
        }, content_type="application/json")
        self.assertEqual(response.status_code, 409)
        self.assert_not_complete("signature_pending")

    def test_overdue_work_resumes_only_at_a_supported_step(self):
        self.assessment = change_assessment_status(self.committee, self.assessment, "overdue")
        with self.assertRaises(StatusTransitionError):
            change_assessment_status(self.committee, self.assessment, "form_pending")
        self.assessment = change_assessment_status(self.committee, self.assessment, "observation_scheduled")
        self.signed_report()
        self.assessment = change_assessment_status(self.committee, self.assessment, "overdue")
        self.assessment = change_assessment_status(self.committee, self.assessment, "form_pending")
        self.assert_not_complete("form_pending")

    def test_stale_reflection_post_cannot_edit_a_completed_evaluation(self):
        report = self.signed_report()
        self.save_reflection()
        stale = Assessment.objects.get(pk=self.assessment.pk)
        self.assessment = change_assessment_status(self.owner, self.assessment, "signature_pending")
        acknowledge_observation(self.owner, self.assessment, signature=self.taylor.display_name)
        original = Assessment.objects.values(
            "reflection_strengths", "reflection_growth", "reflection_additional", "acknowledged_at", "status",
        ).get(pk=self.assessment.pk)
        original_report = ObservationReport.objects.values().get(pk=report.pk)
        self.client.force_login(self.owner)
        with patch("accounts.faculty_workflow_views.faculty_evaluation_summary", return_value={"assessment": stale}):
            response = self.client.post(reverse("accounts:evaluation_form"), {
                "strengths": "Changed after completion", "growth": "Changed", "additional": "Changed",
                "action": "save_draft",
            })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Assessment.objects.values(*original).get(pk=self.assessment.pk), original)
        self.assertEqual(ObservationReport.objects.values().get(pk=report.pk), original_report)
        self.cycle.refresh_from_db()
        self.assertEqual(self.cycle.status, "complete")
