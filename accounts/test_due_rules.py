"""Rank-based due rules: overdue only when an anniversary or the sign-up deadline was missed."""
from datetime import date, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from evaluations.cycles import due_semester_label, overdue_since_label
from evaluations.models import Assessment, EvaluationCycle
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty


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


class DueSemesterLabelTests(WorkflowFixtures, TestCase):
    def test_associate_after_spring_2025_is_due_spring_2027(self):
        self.taylor.last_completed_evaluation = date(2025, 3, 15)
        self.taylor.rank = "Associate Professor"
        self.taylor.save()
        self.assertEqual(due_semester_label(self.taylor), "Spring 2027")
        self.assertIsNone(overdue_since_label(self.taylor))
        self.client.force_login(self.owner)
        home = self.client.get(reverse("accounts:faculty_dashboard"))
        profile = self.client.get(reverse("accounts:faculty_profile"))
        self.assertContains(home, "Spring 2027")
        self.assertContains(profile, "Spring 2027")
        self.assertNotContains(home, "Overdue since")

    def test_assistant_after_spring_2025_is_due_spring_2026(self):
        self.taylor.last_completed_evaluation = date(2025, 3, 15)
        self.taylor.rank = "Assistant Professor"
        self.taylor.save()
        self.assertEqual(due_semester_label(self.taylor), "Spring 2026")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("accounts:faculty_dashboard")), "Spring 2026")
        self.assertContains(self.client.get(reverse("accounts:faculty_profile")), "Spring 2026")

    def test_overdue_faculty_shows_the_missed_semester(self):
        self.taylor.last_completed_evaluation = date(2020, 4, 1)
        self.taylor.rank = "Assistant Professor"
        self.taylor.save()
        self.assertEqual(overdue_since_label(self.taylor), "Spring 2021")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("accounts:faculty_dashboard")), "Overdue since Spring 2021")

    def test_no_history_has_no_card(self):
        person = Faculty.objects.create(display_name="New Hire", department="Computer Science", school="ECS", rank="Assistant Professor")
        self.assertIsNone(due_semester_label(person))
        self.assertIsNone(overdue_since_label(person))
        self.taylor.last_completed_evaluation = None
        self.taylor.save(update_fields=["last_completed_evaluation"])
        self.client.force_login(self.owner)
        home = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertNotContains(home, "NEXT EVALUATION DUE")
        self.assertEqual(home.status_code, 200)
