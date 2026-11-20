"""Items 5 and 7: the committee sees submitted evaluation forms and surveys automatically."""
from django.test import TestCase
from django.urls import reverse

from accounts.models import WorkflowNotification
from evaluations.models import Assessment, EvaluationCycle, SurveyResponse, default_observation_criteria
from evaluations.observation_workflow import acknowledge_observation, submit_observation
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverRequest

ANSWERS = {
    "signup_ease": "4", "navigation_ease": "5", "document_access": "Yes", "notifications": "4",
    "forms_ease": "4", "status_tracking": "Yes", "technical_issues": "No", "satisfaction": "5",
    "worked_well": "Clear steps.",
}


class CommitteeRecordTests(WorkflowFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.assessment = Assessment.objects.create(faculty=cls.taylor, cycle=cls.cycle, course=cls.course,
                                                   status=Assessment.Status.OBSERVATION_SCHEDULED)
        cls.request = ObserverRequest.objects.create(assessment=cls.assessment, candidate=cls.jordan,
                                                     status="accepted", created_by=cls.owner)

    def submit_form(self):
        ratings = {label: 4 for label in default_observation_criteria()}
        return submit_observation(self.observer, self.assessment, ratings=ratings,
                                  comments="Strong student engagement.", signature="Jordan Lee")

    def test_record_page_before_submission_explains_wait(self):
        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]))
        self.assertContains(page, "has not submitted the evaluation form yet")
        self.assertContains(page, "Jordan Lee")

    def test_submitted_form_appears_automatically_and_notifies_committee(self):
        self.submit_form()
        notice = WorkflowNotification.objects.get(recipient=self.committee, title="Evaluation form update")
        self.assertIn("ready to view", notice.message)
        self.assertEqual(notice.action_url, reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]))
        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]))
        self.assertContains(page, "Strong student engagement.")
        self.assertContains(page, "4 - Good")
        overview = self.client.get(reverse("accounts:committee_dashboard"), {"semester": self.semester.pk})
        self.assertContains(overview, "Submitted evaluation forms")
        self.assertEqual([row["assessment"] for row in overview.context["submitted_forms"]], [self.assessment])
        self.assertContains(overview, "View evaluation form")
        cycles = self.client.get(reverse("accounts:committee_cycles"), {"semester": self.semester.pk, "state": "form_submitted"})
        self.assertEqual(len(cycles.context["cycle_rows"]), 1)

    def test_acknowledgment_notifies_committee(self):
        self.submit_form()
        self.assessment.refresh_from_db()
        self.assessment.reflection_strengths = "Good pacing"
        self.assessment.status = Assessment.Status.SIGNATURE_PENDING
        self.assessment.save()
        acknowledge_observation(self.owner, self.assessment, signature="Taylor Morgan")
        self.assertTrue(WorkflowNotification.objects.filter(recipient=self.committee, dedupe_key__endswith="committee:acknowledged").exists())
        observee = WorkflowNotification.objects.get(recipient=self.owner, message__contains="post-observation survey")
        observer = WorkflowNotification.objects.get(recipient=self.observer, message__contains="post-observation survey")
        self.assertEqual(observee.action_url, reverse("accounts:faculty_my_evaluations"))
        self.assertEqual(observer.action_url, reverse("accounts:faculty_my_observations"))
        # Notices saved before this split still pointed at Observation requests.
        observee.action_url = reverse("accounts:faculty_observation_requests")
        observee.save(update_fields=["action_url"])
        self.client.force_login(self.owner)
        opened = self.client.get(reverse("accounts:notification_open", args=[observee.pk]))
        self.assertRedirects(opened, reverse("accounts:faculty_my_evaluations"))
        reflection = WorkflowNotification.objects.get(recipient=self.owner, message__contains="complete your reflection")
        self.assertEqual(reflection.action_url, reverse("accounts:evaluation_form"))

    def test_survey_response_page_and_notification(self):
        self.cycle.status = EvaluationCycle.Status.COMPLETE
        self.cycle.save()
        Assessment.objects.filter(pk=self.assessment.pk).update(status=Assessment.Status.COMPLETE)
        self.client.force_login(self.owner)
        self.client.post(reverse("accounts:faculty_my_evaluations"), {"survey_key": f"observee-{self.cycle.pk}", **ANSWERS})
        response = SurveyResponse.objects.get()
        notice = WorkflowNotification.objects.get(recipient=self.committee, title="Survey response received")
        self.assertEqual(notice.action_url, reverse("accounts:committee_survey_response", args=[response.pk]))
        self.client.force_login(self.committee)
        page = self.client.get(notice.action_url)
        self.assertContains(page, "Survey from Taylor Morgan")
        self.assertContains(page, "Clear steps.")
        detail = self.client.get(reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]))
        self.assertContains(detail, "1 of 2 received")

    def test_record_pages_are_committee_only(self):
        SurveyResponse.objects.create(submitted_by=self.owner, faculty=self.taylor, survey_key=f"observee-{self.cycle.pk}",
                                      role="observee", answers=ANSWERS)
        self.client.force_login(self.owner)
        for url in (reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]),
                    reverse("accounts:committee_survey_response", args=[SurveyResponse.objects.get().pk])):
            self.assertNotEqual(self.client.get(url).status_code, 200)
