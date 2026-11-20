"""Item 6: the Manage survey page (wording, deadline, submitted and outstanding responses)."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from evaluations.models import Assessment, EvaluationCycle, SurveyConfiguration, SurveyResponse
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverRequest


class ManageSurveyTests(WorkflowFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cycle.status = EvaluationCycle.Status.COMPLETE
        cls.cycle.save()
        cls.assessment = Assessment.objects.create(faculty=cls.taylor, cycle=cls.cycle, course=cls.course, status=Assessment.Status.COMPLETE)
        cls.request = ObserverRequest.objects.create(assessment=cls.assessment, candidate=cls.jordan, status="accepted", created_by=cls.owner)
        cls.url = reverse("accounts:committee_survey", args=[cls.semester.pk])

    def setUp(self):
        self.client.force_login(self.committee)

    def test_deadline_can_be_saved_without_intro_text(self):
        deadline = timezone.localtime(self.now + timedelta(days=10)).strftime("%Y-%m-%dT%H:%M")
        page = self.client.post(self.url, {"survey_deadline": deadline, "system_experience": "", "overall_feedback": ""}, follow=True)
        self.assertEqual(page.redirect_chain[-1][0], self.url)
        self.semester.refresh_from_db()
        self.assertIsNotNone(self.semester.survey_deadline)
        self.assertFalse(SurveyConfiguration.objects.exists())
        self.assertContains(page, "Survey wording and deadline saved.")
        self.assertContains(page, "(optional)")

    def test_page_lists_submitted_and_outstanding_responses(self):
        SurveyResponse.objects.create(submitted_by=self.owner, faculty=self.taylor, survey_key=f"observee-{self.cycle.pk}",
                                      role="observee", answers={"satisfaction": "4"})
        page = self.client.get(self.url)
        self.assertEqual(len(page.context["responses"]), 1)
        self.assertContains(page, "4 / 5")
        self.assertEqual([(row["person"], row["role"]) for row in page.context["outstanding"]], [(self.jordan, "Observer")])
        self.assertContains(page, reverse("accounts:committee_survey_response", args=[SurveyResponse.objects.get().pk]))

    def test_custom_intro_is_shown_to_faculty(self):
        self.client.post(self.url, {"survey_deadline": "", "system_experience": "Tell us about the portal.", "overall_feedback": ""})
        self.assertEqual(SurveyConfiguration.objects.get().system_experience, "Tell us about the portal.")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("accounts:faculty_my_evaluations")), "Tell us about the portal.")

    def test_query_count_does_not_grow_with_responses(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def count():
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(self.url).status_code, 200)
            return len(queries)

        SurveyResponse.objects.create(submitted_by=self.owner, faculty=self.taylor, survey_key=f"observee-{self.cycle.pk}",
                                      role="observee", answers={})
        SurveyResponse.objects.create(submitted_by=self.observer, faculty=self.jordan, survey_key=f"observer-{self.request.pk}",
                                      role="observer", answers={})
        baseline = count()
        for index in range(3):
            person = self.make_faculty(f"Extra {index}")
            cycle = EvaluationCycle.objects.create(faculty=person, semester=self.semester, status=EvaluationCycle.Status.COMPLETE)
            assessment = Assessment.objects.create(faculty=person, cycle=cycle, course=self.course, status=Assessment.Status.COMPLETE)
            request = ObserverRequest.objects.create(assessment=assessment, candidate=self.jordan, status="accepted", created_by=self.owner)
            SurveyResponse.objects.create(submitted_by=self.observer, faculty=self.jordan, survey_key=f"observer-{request.pk}",
                                          role="observer", answers={})
        self.assertEqual(count(), baseline)


class SurveyCompletionConsistencyTests(WorkflowFixtures, TestCase):
    """Item 4: the overview KPI and Manage survey use the same received / expected definition."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cycle.status = EvaluationCycle.Status.COMPLETE
        cls.cycle.save()
        cls.assessment = Assessment.objects.create(faculty=cls.taylor, cycle=cls.cycle, course=cls.course, status=Assessment.Status.COMPLETE)
        cls.request = ObserverRequest.objects.create(assessment=cls.assessment, candidate=cls.jordan, status="accepted", created_by=cls.owner)
        # An in-progress evaluation does not expect a survey yet.
        other_cycle = EvaluationCycle.objects.create(faculty=cls.other, semester=cls.semester)
        Assessment.objects.create(faculty=cls.other, cycle=other_cycle, course=cls.course, status=Assessment.Status.SIGNED_UP)
        SurveyResponse.objects.create(submitted_by=cls.observer, faculty=cls.jordan, survey_key=f"observer-{cls.request.pk}",
                                      role="observer", answers={})

    def test_overview_and_manage_survey_agree(self):
        from evaluations.metrics import semester_kpis
        from evaluations.surveys import survey_progress

        progress = survey_progress(self.semester)
        self.assertEqual((progress["observee_received"], progress["observee_expected"],
                          progress["observer_received"], progress["observer_expected"], progress["rate"]), (0, 1, 1, 1, 50.0))
        # Headline is observee surveys / sign-ups (0 of 2). The 50% figure stays on survey_progress.
        self.assertEqual(semester_kpis(self.semester)["survey_completion_rate"], 0.0)
        self.assertEqual(semester_kpis(self.semester)["survey_progress"]["rate"], 50.0)
        self.client.force_login(self.committee)
        overview = self.client.get(reverse("accounts:committee_dashboard"), {"semester": self.semester.pk})
        self.assertContains(overview, "observees 0/1, observers 1/1")
        manage = self.client.get(reverse("accounts:committee_survey", args=[self.semester.pk]))
        self.assertContains(manage, "50.0%")
        self.assertContains(manage, "observees 0/1, observers 1/1")
        self.assertEqual([row["role"] for row in manage.context["outstanding"]], ["Observee"])

    def test_no_completed_evaluations_shows_a_dash(self):
        from evaluations.surveys import survey_progress

        Assessment.objects.filter(pk=self.assessment.pk).update(status=Assessment.Status.SIGNATURE_PENDING)
        self.assertIsNone(survey_progress(self.semester)["rate"])
        self.client.force_login(self.committee)
        self.assertContains(self.client.get(reverse("accounts:committee_dashboard"), {"semester": self.semester.pk}),
                            "No completed evaluations yet")
