"""Survey deadline: committee sets it, faculty see it, and late surveys are refused."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import WorkflowNotification
from accounts.notifications import send_semester_reminders, survey_due_suffix
from evaluations.models import Assessment, EvaluationCycle, SurveyConfiguration, SurveyResponse
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverRequest

ANSWERS = {
    "signup_ease": "4", "navigation_ease": "4", "document_access": "Yes", "notifications": "5",
    "forms_ease": "4", "status_tracking": "Yes", "technical_issues": "No", "satisfaction": "5",
}


class SurveyDeadlineTests(WorkflowFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cycle.status = EvaluationCycle.Status.COMPLETE
        cls.cycle.save()
        cls.assessment = Assessment.objects.create(faculty=cls.taylor, cycle=cls.cycle, course=cls.course, status=Assessment.Status.COMPLETE)
        cls.request = ObserverRequest.objects.create(assessment=cls.assessment, candidate=cls.jordan, status="accepted", created_by=cls.owner)

    def local_input(self, value):
        return timezone.localtime(value).strftime("%Y-%m-%dT%H:%M")

    def post_survey(self):
        self.client.force_login(self.owner)
        return self.client.post(reverse("accounts:faculty_my_evaluations"),
                                {"survey_key": f"observee-{self.cycle.pk}", **ANSWERS}, follow=True)

    def test_survey_deadline_must_follow_signup_deadline(self):
        self.semester.signup_deadline = self.now
        self.semester.survey_deadline = self.now - timedelta(days=1)
        with self.assertRaises(ValidationError):
            self.semester.full_clean()

    def test_committee_sets_three_deadlines_on_deadlines_page(self):
        self.client.force_login(self.committee)
        url = reverse("accounts:committee_deadlines", args=[self.semester.pk])
        page = self.client.get(url)
        for label in ("1. Sign-up deadline", "2. Evaluation form submission deadline", "3. Survey deadline"):
            self.assertContains(page, label)
        signup, form, survey = (self.now + timedelta(days=d) for d in (1, 10, 20))
        response = self.client.post(url, {"signup_deadline": self.local_input(signup),
                                          "feedback_deadline": self.local_input(form),
                                          "survey_deadline": self.local_input(survey)})
        self.assertEqual(response.status_code, 302)
        self.semester.refresh_from_db()
        self.assertEqual(self.semester.survey_deadline.replace(second=0, microsecond=0), survey.replace(second=0, microsecond=0))

    def test_manage_survey_saves_survey_deadline(self):
        self.client.force_login(self.committee)
        deadline = self.now + timedelta(days=5)
        response = self.client.post(reverse("accounts:committee_survey", args=[self.semester.pk]), {
            "survey_deadline": self.local_input(deadline), "system_experience": "About the system", "overall_feedback": "Overall"})
        self.assertEqual(response.status_code, 302)
        self.semester.refresh_from_db()
        self.assertIsNotNone(self.semester.survey_deadline)
        self.assertTrue(SurveyConfiguration.objects.filter(semester=self.semester).exists())

    def test_open_survey_shows_deadline_and_accepts_response(self):
        self.semester.survey_deadline = self.now + timedelta(days=2)
        self.semester.save()
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_my_evaluations"))
        self.assertContains(page, "Survey due")
        self.assertContains(page, "Complete Survey")
        self.post_survey()
        self.assertTrue(SurveyResponse.objects.filter(survey_key=f"observee-{self.cycle.pk}").exists())

    def test_survey_closes_after_deadline(self):
        self.semester.survey_deadline = self.now - timedelta(minutes=1)
        self.semester.save()
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_my_evaluations"))
        self.assertContains(page, "Survey Closed")
        self.assertNotContains(page, "Complete Survey")
        response = self.post_survey()
        self.assertContains(response, "survey deadline has passed")
        self.assertFalse(SurveyResponse.objects.exists())

    def test_submitted_survey_stays_completed_after_deadline(self):
        SurveyResponse.objects.create(submitted_by=self.owner, faculty=self.taylor, survey_key=f"observee-{self.cycle.pk}",
                                      role="observee", answers=ANSWERS)
        self.semester.survey_deadline = self.now - timedelta(minutes=1)
        self.semester.save()
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_my_evaluations"))
        self.assertContains(page, "Survey Completed")
        self.assertNotContains(page, "Survey Closed")

    def test_survey_deadline_must_follow_observation_deadline(self):
        self.semester.observation_deadline = self.now + timedelta(days=5)
        self.semester.survey_deadline = self.now + timedelta(days=4)
        with self.assertRaises(ValidationError):
            self.semester.full_clean()

    def test_no_deadline_keeps_survey_open_without_due_text(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_my_evaluations"))
        self.assertContains(page, "Complete Survey")
        self.assertNotContains(page, "Survey due")
        self.assertNotContains(page, "Survey Closed")

    def test_deadline_later_today_still_accepts_survey(self):
        self.semester.survey_deadline = timezone.now() + timedelta(minutes=30)
        self.semester.save()
        self.post_survey()
        self.assertTrue(SurveyResponse.objects.exists())

    def test_observer_side_shows_deadline_and_closes(self):
        self.client.force_login(self.observer)
        url = reverse("accounts:faculty_my_observations")
        self.semester.survey_deadline = self.now + timedelta(days=2)
        self.semester.save()
        self.assertContains(self.client.get(url), "Due ")
        self.semester.survey_deadline = self.now - timedelta(minutes=1)
        self.semester.save()
        page = self.client.get(url)
        self.assertContains(page, "Survey Closed")
        response = self.client.post(url, {"survey_key": f"observer-{self.request.pk}", **ANSWERS}, follow=True)
        self.assertContains(response, "survey deadline has passed")
        self.assertFalse(SurveyResponse.objects.exists())

    def test_reminders_go_to_observee_and_observer_until_submitted(self):
        today = timezone.localdate()
        self.semester.survey_deadline = timezone.make_aware(timezone.datetime.combine(today + timedelta(days=3), timezone.datetime.min.time())).replace(hour=23, minute=30)
        self.semester.save()
        self.assertEqual(send_semester_reminders(self.semester, today=today), 2)
        notices = WorkflowNotification.objects.filter(title="Survey deadline")
        self.assertEqual({n.recipient for n in notices}, {self.owner, self.observer})
        self.assertEqual(notices.get(recipient=self.owner).action_url, reverse("accounts:faculty_my_evaluations"))
        self.assertEqual(notices.get(recipient=self.observer).action_url, reverse("accounts:faculty_my_observations"))
        # 11:30 PM Central is the next day in UTC; the message must use the local date.
        local_day = f"{timezone.localtime(self.semester.survey_deadline):%B %d, %Y}"
        self.assertIn(local_day, notices.first().message)
        SurveyResponse.objects.create(submitted_by=self.owner, faculty=self.taylor, survey_key=f"observee-{self.cycle.pk}",
                                      role="observee", answers=ANSWERS)
        self.assertEqual(send_semester_reminders(self.semester, today=today, manual=True), 1)

    def test_no_reminders_after_deadline_or_without_one(self):
        self.assertEqual(send_semester_reminders(self.semester, manual=True), 0)
        self.semester.survey_deadline = self.now - timedelta(days=1)
        self.semester.save()
        self.assertEqual(send_semester_reminders(self.semester, manual=True), 0)

    def test_completion_notice_mentions_survey_deadline(self):
        self.assertEqual(survey_due_suffix(self.semester), "")
        self.semester.survey_deadline = self.now + timedelta(days=7)
        self.assertIn(f"{timezone.localtime(self.semester.survey_deadline):%B %d, %Y}", survey_due_suffix(self.semester))
