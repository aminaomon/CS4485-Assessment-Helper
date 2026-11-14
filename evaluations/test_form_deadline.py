"""Item 8: deadlines shown to faculty, late evaluation forms flagged, observers reminded."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import WorkflowNotification
from accounts.notifications import send_semester_reminders
from evaluations.models import Assessment
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverRequest


class FormDeadlineTests(WorkflowFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.assessment = Assessment.objects.create(faculty=cls.taylor, cycle=cls.cycle, course=cls.course,
                                                   status=Assessment.Status.OBSERVATION_SCHEDULED)
        cls.request = ObserverRequest.objects.create(assessment=cls.assessment, candidate=cls.jordan, status="accepted", created_by=cls.owner)

    def set_deadlines(self, form_days, survey_days=30):
        self.semester.signup_deadline = self.now - timedelta(days=20)
        self.semester.feedback_deadline = self.now + timedelta(days=form_days)
        self.semester.survey_deadline = self.now + timedelta(days=survey_days)
        self.semester.save()

    def test_faculty_home_shows_three_deadlines(self):
        self.set_deadlines(5)
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_dashboard"))
        for label in ("SEMESTER DEADLINES", "SIGN-UP", "EVALUATION FORM", "SURVEY"):
            self.assertContains(page, label)
        self.assertContains(page, "Passed")

    def test_no_deadlines_hides_grid(self):
        self.client.force_login(self.owner)
        self.assertNotContains(self.client.get(reverse("accounts:faculty_dashboard")), "faculty-deadline-grid")

    def test_observer_sees_due_then_past_due_and_can_still_submit(self):
        self.set_deadlines(2)
        self.client.force_login(self.observer)
        url = reverse("accounts:observer_report", args=[self.assessment.pk])
        self.assertContains(self.client.get(url), "Evaluation form due")
        self.assertContains(self.client.get(reverse("accounts:faculty_my_observations")), "Evaluation form due")
        self.semester.feedback_deadline = self.now - timedelta(hours=1)
        self.semester.survey_deadline = self.now + timedelta(days=5)
        self.semester.save()
        page = self.client.get(url)
        self.assertContains(page, "Evaluation form past due")
        self.assertContains(page, "You can still submit")

    def test_committee_tracking_flags_late_form(self):
        self.semester.feedback_deadline = self.now - timedelta(hours=1)
        self.semester.save()
        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_cycles"), {"semester": self.semester.pk})
        self.assertContains(page, "Evaluation form past due")
        detail = self.client.get(reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]))
        self.assertContains(detail, "Past due · no form submitted")

    def test_observee_form_page_flags_deadline(self):
        self.set_deadlines(-1 / 24, 10)
        Assessment.objects.filter(pk=self.assessment.pk).update(status=Assessment.Status.FORM_PENDING)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("accounts:faculty_dashboard")), "Evaluation form past due")

    def test_observer_form_reminder(self):
        today = timezone.localdate()
        self.semester.feedback_deadline = self.now + timedelta(days=3)
        self.semester.save()
        days = (timezone.localtime(self.semester.feedback_deadline).date() - today).days
        send_semester_reminders(self.semester, today=today, manual=True)
        notice = WorkflowNotification.objects.get(recipient=self.observer, title="Evaluation form deadline")
        self.assertIn("Taylor Morgan", notice.message)
        self.assertEqual(notice.action_url, reverse("accounts:observer_report", args=[self.assessment.pk]))
        self.assertIn(days, (3, 4))

    def test_observee_form_and_signature_reminders_open_the_form(self):
        today = timezone.localdate()
        self.semester.feedback_deadline = self.now + timedelta(days=3)
        self.semester.save()
        Assessment.objects.filter(pk=self.assessment.pk).update(status="form_pending")
        send_semester_reminders(self.semester, today=today, manual=True)
        notice = WorkflowNotification.objects.get(recipient=self.owner, title="Evaluation form deadline")
        self.assertEqual(notice.action_url, reverse("accounts:evaluation_form"))
        self.assertIn("reflection", notice.message)
        notice.delete()
        Assessment.objects.filter(pk=self.assessment.pk).update(status="signature_pending")
        send_semester_reminders(self.semester, today=today, manual=True)
        notice = WorkflowNotification.objects.get(recipient=self.owner, title="Evaluation form deadline")
        self.assertEqual(notice.action_url, reverse("accounts:evaluation_review"))
        self.assertIn("Review and sign", notice.message)
