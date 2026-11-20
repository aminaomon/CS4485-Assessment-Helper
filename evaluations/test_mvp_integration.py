"""End-to-end MVP acceptance tests for durable workflows, templates and audit data."""
from datetime import datetime, time, timedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import WorkflowNotification
from accounts.notifications import send_semester_reminders
from courses.models import Semester
from evaluations.cycles import next_due_date, sync_cycles, due_state
from evaluations.models import Assessment, EvaluationCycle, ObservationReport, EvaluationTemplate, SurveyResponse
from evaluations.observation_workflow import ObservationError
from evaluations.services import enroll, change_assessment_status
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty
from observations.services import create_observer_request, update_observer_request


class SponsorMVPTests(WorkflowFixtures, TestCase):
    def prepared_observation(self):
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        assessment = change_assessment_status(self.committee, assessment, Assessment.Status.CANDIDATES_READY)
        request = create_observer_request(self.owner, assessment, self.jordan.pk, at=self.now)
        update_observer_request(self.observer, request, "accepted", at=self.now)
        assessment.refresh_from_db()
        return change_assessment_status(self.committee, assessment, Assessment.Status.OBSERVATION_SCHEDULED)

    def test_rank_aware_cycle_generation_is_idempotent(self):
        last = self.semester.starts_on - timedelta(days=365)
        assistant = Faculty.objects.create(display_name="Annual Due", department="Computer Science", rank="Assistant Professor", last_completed_evaluation=last)
        associate = Faculty.objects.create(display_name="Two Year Not Due", department="Computer Science", rank="Associate Professor", last_completed_evaluation=last)
        full = Faculty.objects.create(display_name="Full Due", department="Computer Science", rank="Full Professor", last_completed_evaluation=last - timedelta(days=400))
        self.assertEqual(due_state(assistant, self.semester)[0], "due")
        self.assertEqual(due_state(associate, self.semester)[0], "not_due")
        self.assertNotEqual(due_state(full, self.semester)[0], "not_due")
        sync_cycles(self.semester)
        self.assertTrue(EvaluationCycle.objects.filter(faculty=assistant, semester=self.semester).exists())
        self.assertFalse(EvaluationCycle.objects.filter(faculty=associate, semester=self.semester).exists())
        total = EvaluationCycle.objects.count()
        sync_cycles(self.semester)
        self.assertEqual(EvaluationCycle.objects.count(), total)

    def test_survey_answers_are_persisted_across_sessions(self):
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        Assessment.objects.filter(pk=assessment.pk).update(status=Assessment.Status.COMPLETE)
        EvaluationCycle.objects.filter(pk=self.cycle.pk).update(status=EvaluationCycle.Status.COMPLETE)
        payload = {
            "survey_key": f"observee-{self.cycle.pk}",
            "signup_ease": "4", "navigation_ease": "5", "document_access": "Yes",
            "notifications": "3", "forms_ease": "4", "status_tracking": "Yes",
            "technical_issues": "No", "satisfaction": "5",
            "worked_well": "The schedule was clear.", "improvements": "More reminders.",
        }
        self.client.force_login(self.owner)
        response = self.client.post(reverse("accounts:faculty_my_evaluations"), payload)
        self.assertEqual(response.status_code, 302)
        row = SurveyResponse.objects.get(submitted_by=self.owner)
        self.assertEqual(row.answers["worked_well"], "The schedule was clear.")
        self.client.logout()
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_my_evaluations"))
        self.assertContains(page, "Survey Completed")
        self.client.post(reverse("accounts:faculty_my_evaluations"), payload)
        self.assertEqual(SurveyResponse.objects.filter(submitted_by=self.owner).count(), 1)

    def test_observer_report_and_dual_signature_complete_cycle(self):
        assessment = self.prepared_observation()
        self.client.force_login(self.observer)
        fields = {f"rating_{index}": "4" for index in range(5)}
        fields.update({
            "comments": "Students engaged actively in classroom discussion.",
            "signature": self.jordan.display_name, "sign": "on",
        })
        response = self.client.post(reverse("accounts:observer_report", args=[assessment.pk]), fields)
        self.assertEqual(response.status_code, 302)
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, Assessment.Status.FORM_PENDING)
        report = ObservationReport.objects.get(assessment=assessment)
        self.assertEqual(report.observer_signature, self.jordan.display_name)
        self.assertEqual(len(report.ratings), 5)
        self.client.force_login(self.owner)
        reflection = {"strengths": "Engagement", "growth": "More discussion", "additional": "Review next time", "action": "submit"}
        self.client.post(reverse("accounts:evaluation_form"), reflection)
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, Assessment.Status.SIGNATURE_PENDING)
        page = self.client.get(reverse("accounts:evaluation_review"))
        self.assertContains(page, "Students engaged actively in classroom discussion.")
        self.client.post(reverse("accounts:evaluation_review"), {"signature": self.taylor.display_name, "acknowledge": "on"})
        assessment.refresh_from_db()
        self.cycle.refresh_from_db()
        self.taylor.refresh_from_db()
        report.refresh_from_db()
        self.assertEqual((assessment.status, self.cycle.status), ("complete", "complete"))
        self.assertEqual(report.observee_signature, self.taylor.display_name)
        self.assertEqual(self.taylor.last_completed_evaluation, timezone.localdate())

    def test_only_confirmed_observer_may_read_or_submit_report(self):
        assessment = self.prepared_observation()
        self.client.force_login(self.unrelated)
        self.assertEqual(self.client.get(reverse("accounts:observer_report", args=[assessment.pk])).status_code, 403)
        self.assertFalse(ObservationReport.objects.filter(assessment=assessment).exists())

    def test_missing_observer_report_prevents_reflection_submission(self):
        assessment = self.prepared_observation()
        change_assessment_status(self.committee, assessment, Assessment.Status.FORM_PENDING)
        self.client.force_login(self.owner)
        self.client.post(reverse("accounts:evaluation_form"), {
            "strengths": "Yes", "growth": "More", "additional": "Okay", "action": "submit"
        })
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, Assessment.Status.FORM_PENDING)

    def test_signed_criteria_can_be_changed_by_committee(self):
        self.client.force_login(self.committee)
        url = reverse("accounts:committee_template", args=[self.semester.pk])
        result = self.client.post(url, {
            "criteria_lines": "Preparation\nEngagement\nFeedback",
            "label_1": "Very poor", "label_2": "Poor", "label_3": "Fair",
            "label_4": "Good", "label_5": "Excellent",
        })
        self.assertEqual(result.status_code, 302)
        template = EvaluationTemplate.objects.get(semester=self.semester)
        self.assertEqual((template.criteria, template.maximum_rating), (["Preparation", "Engagement", "Feedback"], 5))

    def test_reminders_are_durable_and_idempotent(self):
        self.semester.signup_deadline = timezone.now() + timedelta(days=3)
        self.semester.save(update_fields=["signup_deadline"])
        send_semester_reminders(self.semester)
        first = WorkflowNotification.objects.filter(recipient=self.owner).count()
        self.assertGreater(first, 0)
        send_semester_reminders(self.semester)
        self.assertEqual(WorkflowNotification.objects.filter(recipient=self.owner).count(), first)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("accounts:notifications")), "Sign-up reminder")
        notice = WorkflowNotification.objects.get(recipient=self.owner, title="Sign-up reminder")
        self.assertEqual(notice.action_url, reverse("accounts:faculty_evaluation_signup"))

    def test_reminders_use_chicago_date_not_utc_date(self):
        local_day = timezone.localdate()
        # 11:30 PM in Chicago is the following calendar date in UTC.
        deadline = datetime.combine(
            local_day + timedelta(days=3), time(23, 30),
            tzinfo=timezone.get_default_timezone(),
        )
        self.semester.signup_deadline = deadline
        self.semester.save(update_fields=["signup_deadline"])
        send_semester_reminders(self.semester, today=local_day)
        self.assertTrue(WorkflowNotification.objects.filter(
            recipient=self.owner, title="Sign-up reminder",
        ).exists())

    def test_observee_reports_missed_observation_to_committee(self):
        assessment = self.prepared_observation()
        self.client.force_login(self.owner)
        response = self.client.post(reverse("accounts:report_missed", args=[assessment.pk]),
                                    {"reason": "The scheduled session was cancelled unexpectedly."})
        self.assertEqual(response.status_code, 302)
        assessment.refresh_from_db()
        self.assertTrue(assessment.observation_missed)
        self.assertEqual(assessment.status, Assessment.Status.OVERDUE)
        self.assertTrue(WorkflowNotification.objects.filter(recipient=self.committee).exists())
