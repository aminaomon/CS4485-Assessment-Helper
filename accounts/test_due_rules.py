"""Rank-based due rules: overdue only when an anniversary or the sign-up deadline was missed."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from evaluations.models import Assessment, EvaluationCycle
from evaluations.testing import WorkflowFixtures


class DueRuleDisplayTests(WorkflowFixtures, TestCase):
    def rows(self, url_name):
        self.client.force_login(self.committee)
        response = self.client.get(reverse(url_name), {"semester": self.semester.pk})
        rows = response.context["cycle_rows"] if url_name == "accounts:committee_cycles" else response.context["page_obj"].object_list
        return {row["faculty"].display_name if "faculty" in row else row["cycle"].faculty.display_name: row for row in rows}

    def test_anniversary_inside_the_semester_is_due_not_overdue(self):
        today = timezone.localdate()
        self.taylor.rank = "Assistant Professor"
        self.taylor.last_completed_evaluation = (today + timedelta(days=7)).replace(year=today.year - 1)
        self.taylor.save()
        Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, course=self.course,
                                  status=Assessment.Status.OBSERVATION_SCHEDULED)
        row = self.rows("accounts:committee_cycles")["Taylor Morgan"]
        self.assertFalse(row["overdue"])
        self.assertEqual(row["label"], "Observation scheduled")
        faculty_row = self.rows("accounts:committee_faculty")["Taylor Morgan"]
        self.assertEqual(faculty_row["state"], "in_progress")
        self.assertFalse(faculty_row["due_passed"])

    def test_missed_anniversary_carries_over_and_shows_past_due(self):
        self.taylor.rank = "Assistant Professor"
        self.taylor.last_completed_evaluation = self.semester.starts_on.replace(year=self.semester.starts_on.year - 1) - timedelta(days=30)
        self.taylor.save()
        Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, course=self.course,
                                  status=Assessment.Status.OBSERVATION_SCHEDULED)
        self.assertEqual(self.rows("accounts:committee_cycles")["Taylor Morgan"]["label"], "Evaluation overdue")
        faculty_row = self.rows("accounts:committee_faculty")["Taylor Morgan"]
        self.assertEqual(faculty_row["state"], "overdue")
        self.assertTrue(faculty_row["due_passed"])
        self.client.force_login(self.committee)
        self.assertContains(self.client.get(reverse("accounts:committee_faculty"), {"semester": self.semester.pk}), "Past due ·")

    def test_faculty_list_matches_cycles_page_for_missed_sign_up(self):
        self.semester.signup_deadline = timezone.now() - timedelta(days=1)
        self.semester.save()
        EvaluationCycle.objects.create(faculty=self.jordan, semester=self.semester)
        self.assertEqual(self.rows("accounts:committee_cycles")["Jordan Lee"]["label"], "Sign-up overdue")
        self.assertEqual(self.rows("accounts:committee_faculty")["Jordan Lee"]["label"], "Overdue · not signed up")
