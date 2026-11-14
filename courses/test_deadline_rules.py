"""QA Low items: deadlines stay near their semester, the survey follows the form deadline, all errors show at once,
and clock-change times get a plain-language message."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from evaluations.testing import WorkflowFixtures


class DeadlineRuleTests(WorkflowFixtures, TestCase):
    def at(self, days):
        return timezone.now() + timedelta(days=days)

    def test_far_away_years_are_rejected(self):
        self.semester.signup_deadline = datetime(2020, 1, 1, 12, tzinfo=ZoneInfo("America/Chicago"))
        with self.assertRaises(ValidationError) as error:
            self.semester.full_clean()
        self.assertIn("within 120 days of this semester", str(error.exception.message_dict["signup_deadline"]))

    def test_survey_cannot_be_before_the_form_deadline(self):
        self.semester.feedback_deadline, self.semester.survey_deadline = self.at(10), self.at(5)
        with self.assertRaises(ValidationError) as error:
            self.semester.full_clean()
        self.assertIn("on or after the evaluation form deadline", str(error.exception.message_dict["survey_deadline"]))

    def test_every_problem_is_reported_together(self):
        self.semester.signup_deadline, self.semester.feedback_deadline, self.semester.survey_deadline = self.at(10), self.at(5), self.at(1)
        with self.assertRaises(ValidationError) as error:
            self.semester.full_clean()
        errors = error.exception.message_dict
        self.assertIn("feedback_deadline", errors)
        self.assertGreaterEqual(len(errors["survey_deadline"]), 2)

    def test_valid_deadlines_save(self):
        self.semester.signup_deadline, self.semester.feedback_deadline, self.semester.survey_deadline = self.at(1), self.at(5), self.at(10)
        self.semester.full_clean()

    def test_daylight_saving_gap_has_a_plain_message(self):
        self.client.force_login(self.committee)
        response = self.client.post(reverse("accounts:committee_deadlines", args=[self.semester.pk]),
                                    {"signup_deadline": "2026-03-08T02:30", "feedback_deadline": "", "survey_deadline": "", "observation_deadline": ""})
        self.assertContains(response, "skipped or repeated when the clocks change")
        self.assertNotContains(response, "couldn’t be interpreted")


class SurveyFormDeadlineTests(WorkflowFixtures, TestCase):
    def test_manage_survey_applies_the_same_rules(self):
        self.semester.feedback_deadline = timezone.now() + timedelta(days=10)
        self.semester.save()
        self.client.force_login(self.committee)
        early = timezone.localtime(timezone.now() + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M")
        response = self.client.post(reverse("accounts:committee_survey", args=[self.semester.pk]),
                                    {"survey_deadline": early, "system_experience": "", "overall_feedback": ""})
        self.assertContains(response, "on or after the evaluation form deadline")
        response = self.client.post(reverse("accounts:committee_survey", args=[self.semester.pk]),
                                    {"survey_deadline": "2031-01-01T10:00", "system_experience": "", "overall_feedback": ""})
        self.assertContains(response, "within 120 days of this semester")
