"""QA Low items: survey introductions are capped at 2,000 characters; the semester filter has no blank choice."""
from django.test import TestCase
from django.urls import reverse

from accounts.forms import SemesterFilterForm
from evaluations.testing import WorkflowFixtures


class SurveyIntroLengthTests(WorkflowFixtures, TestCase):
    def test_long_introductions_are_rejected(self):
        self.client.force_login(self.committee)
        url = reverse("accounts:committee_survey", args=[self.semester.pk])
        response = self.client.post(url, {"survey_deadline": "", "system_experience": "x" * 2001, "overall_feedback": ""})
        self.assertContains(response, "at most 2000 characters")
        self.assertContains(self.client.get(url), 'maxlength="2000"')


class SemesterFilterTests(WorkflowFixtures, TestCase):
    def test_no_blank_semester_choice(self):
        choices = [label for _, label in SemesterFilterForm().fields["semester"].choices]
        self.assertNotIn("---------", choices)
        self.client.force_login(self.committee)
        self.assertNotContains(self.client.get(reverse("accounts:committee_cycles")), "---------")
