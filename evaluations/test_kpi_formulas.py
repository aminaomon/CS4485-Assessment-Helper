"""KPI formulas from the project document."""
from django.test import TestCase

from evaluations.metrics import _recommendation_rates
from evaluations.models import Assessment, EvaluationCycle, SurveyResponse
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty
from observations.models import ObserverRequest


class RecommendationAverageTests(TestCase):
    def test_five_two_and_zero_average_2_3(self):
        average, sufficiency = _recommendation_rates([5, 2, 0])
        self.assertEqual(average, 2.3)
        self.assertEqual(sufficiency, 46.7)

    def test_no_signups_is_zero(self):
        self.assertEqual(_recommendation_rates([]), (0.0, 0.0))


class SurveySignupRateTests(WorkflowFixtures, TestCase):
    def test_observee_surveys_over_signups_ignores_observer_surveys(self):
        from evaluations.metrics import semester_kpis
        people = [self.taylor, self.jordan, self.other]
        extra = Faculty.objects.create(display_name="Fourth", department="Computer Science", school="ECS", rank="Assistant Professor")
        people.append(extra)
        assessments = []
        for person in people:
            cycle = self.cycle if person == self.taylor else EvaluationCycle.objects.create(faculty=person, semester=self.semester)
            assessments.append(Assessment.objects.create(
                faculty=person, cycle=cycle, course=self.course, status=Assessment.Status.SIGNED_UP,
            ))
        for assessment in assessments[:2]:
            SurveyResponse.objects.create(
                submitted_by=self.owner, faculty=assessment.faculty,
                survey_key=f"observee-{assessment.cycle_id}", role="observee", answers={},
            )
        request = ObserverRequest.objects.create(
            assessment=assessments[0], candidate=self.jordan, created_by=self.committee, status="accepted",
        )
        SurveyResponse.objects.create(
            submitted_by=self.observer, faculty=self.jordan, survey_key=f"observer-{request.pk}", role="observer", answers={},
        )
        self.assertEqual(semester_kpis(self.semester)["survey_completion_rate"], 50.0)
        empty = EvaluationCycle.objects.first().semester
        empty_semester_rate = semester_kpis(None)["survey_completion_rate"]
        self.assertEqual(empty_semester_rate, 0.0)
        self.assertIsNotNone(empty)