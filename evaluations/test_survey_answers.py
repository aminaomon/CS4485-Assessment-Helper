"""QA M7: survey answers are limited to the questionnaire's allowed values."""
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from evaluations.models import Assessment, EvaluationCycle, SurveyResponse
from evaluations.surveys import SurveyAnswerError, clean_survey_answers
from evaluations.testing import WorkflowFixtures

from .test_survey_deadline import ANSWERS


class CleanSurveyAnswersTests(SimpleTestCase):
    def test_valid_answers_are_kept_in_question_order(self):
        cleaned = clean_survey_answers({**ANSWERS, "worked_well": "  Clear steps  ", "extra": "ignored"})
        self.assertEqual(cleaned["worked_well"], "Clear steps")
        self.assertNotIn("extra", cleaned)
        self.assertEqual(list(cleaned)[0], "signup_ease")

    def test_out_of_range_and_unknown_values_are_rejected(self):
        for field, value in (("satisfaction", "99"), ("satisfaction", "0"), ("signup_ease", "<b>x</b>"),
                             ("document_access", "Maybe"), ("technical_issues", "Partially"), ("notifications", "n/a ")):
            with self.subTest(field=field, value=value):
                data = {**ANSWERS, field: value}
                if value.strip() == "n/a":
                    data[field] = "n/a"
                with self.assertRaises(SurveyAnswerError):
                    clean_survey_answers(data)

    def test_missing_and_overlong_answers_are_rejected(self):
        with self.assertRaisesMessage(SurveyAnswerError, "Complete the required"):
            clean_survey_answers({**ANSWERS, "satisfaction": ""})
        with self.assertRaisesMessage(SurveyAnswerError, "under 4,000"):
            clean_survey_answers({**ANSWERS, "improvements": "x" * 4001})

    def test_na_is_allowed_where_offered(self):
        self.assertEqual(clean_survey_answers({**ANSWERS, "forms_ease": "N/A"})["forms_ease"], "N/A")


class SurveyPostValidationTests(WorkflowFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.cycle.status = EvaluationCycle.Status.COMPLETE
        cls.cycle.save()
        Assessment.objects.create(faculty=cls.taylor, cycle=cls.cycle, course=cls.course, status=Assessment.Status.COMPLETE)

    def test_tampered_post_is_refused_and_nothing_saved(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("accounts:faculty_my_evaluations"),
                                    {"survey_key": f"observee-{self.cycle.pk}", **ANSWERS, "satisfaction": "99"}, follow=True)
        self.assertContains(response, "not a valid choice")
        self.assertFalse(SurveyResponse.objects.exists())
        self.client.post(reverse("accounts:faculty_my_evaluations"), {"survey_key": f"observee-{self.cycle.pk}", **ANSWERS})
        self.assertEqual(SurveyResponse.objects.get().answers["satisfaction"], "5")
