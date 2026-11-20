"""The committee can ask everyone who has not taken the end-of-process survey."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import WorkflowNotification
from evaluations.models import Assessment, EvaluationCycle, SurveyResponse
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverRequest


class SurveyRequestTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course, status=Assessment.Status.OBSERVATION_SCHEDULED,
        )
        self.request = ObserverRequest.objects.create(
            assessment=self.assessment, candidate=self.jordan, created_by=self.committee, status="accepted",
        )

    def test_before_the_observation_deadline_the_request_is_refused(self):
        self.semester.observation_deadline = timezone.now() + timedelta(days=3)
        self.semester.save(update_fields=["observation_deadline"])
        self.client.force_login(self.committee)
        response = self.client.post(reverse("accounts:committee_send_survey_requests", args=[self.semester.pk]), follow=True)
        self.assertContains(response, "Survey requests open after the observation deadline")
        self.assertFalse(WorkflowNotification.objects.filter(title="Please take the end-of-process survey").exists())

    def test_after_the_deadline_each_person_is_asked_once_and_a_finished_survey_is_skipped(self):
        done_cycle = EvaluationCycle.objects.create(faculty=self.other, semester=self.semester)
        Assessment.objects.create(faculty=self.other, cycle=done_cycle, course=self.course, status=Assessment.Status.SIGNED_UP)
        SurveyResponse.objects.create(
            submitted_by=self.unrelated, faculty=self.other, survey_key=f"observee-{done_cycle.pk}", role="observee", answers={},
        )
        self.semester.observation_deadline = timezone.now() - timedelta(hours=1)
        self.semester.save(update_fields=["observation_deadline"])
        self.client.force_login(self.committee)
        response = self.client.post(reverse("accounts:committee_send_survey_requests", args=[self.semester.pk]), follow=True)
        self.assertContains(response, "Survey requests saved")
        self.assertTrue(WorkflowNotification.objects.filter(
            dedupe_key=f"survey-request:{self.semester.pk}:{self.cycle.pk}", audience="observee",
        ).exists())
        self.assertTrue(WorkflowNotification.objects.filter(
            dedupe_key=f"survey-request:{self.semester.pk}:observer:{self.request.pk}", audience="observer",
        ).exists())
        self.assertFalse(WorkflowNotification.objects.filter(dedupe_key=f"survey-request:{self.semester.pk}:{done_cycle.pk}").exists())
        before = WorkflowNotification.objects.filter(title="Please take the end-of-process survey").count()
        self.client.post(reverse("accounts:committee_send_survey_requests", args=[self.semester.pk]))
        self.assertEqual(WorkflowNotification.objects.filter(title="Please take the end-of-process survey").count(), before)

    def test_faculty_cannot_send_survey_requests(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("accounts:committee_send_survey_requests", args=[self.semester.pk]))
        self.assertEqual(response.status_code, 403)
