"""Acceptance checks for fictional seed data and owner-scoped dashboard data."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from accounts.faculty_link import get_faculty_for_user
from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from evaluations.models import EvaluationCycle
from faculty.models import Faculty


class FoundationDemoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_demo_users", password="fictional-Test-pass-42", stdout=StringIO())
        call_command("seed_foundation", stdout=StringIO())

    def test_seed_twice_preserves_rows_keys_and_account_links(self):
        models = (Faculty, Semester, Course, Section, SectionMeeting, TeachingAssignment, EvaluationCycle)
        before = {model: set(model.objects.values_list("pk", flat=True)) for model in models}
        user = get_user_model().objects.get(username="demo.faculty")
        faculty_id = get_faculty_for_user(user).pk
        call_command("seed_foundation", stdout=StringIO())
        self.assertEqual(before, {model: set(model.objects.values_list("pk", flat=True)) for model in models})
        self.assertEqual(get_faculty_for_user(user).pk, faculty_id)

    def test_fictional_seed_supports_co_teaching(self):
        section = Section.objects.get(number="003", semester__code="26f")
        names = set(TeachingAssignment.objects.filter(section=section).values_list(
            "faculty__display_name", flat=True,
        ))
        self.assertEqual(names, {"Taylor Morgan", "Jordan Lee"})
        self.assertEqual(Course.objects.count(), 2)
        self.assertEqual(EvaluationCycle.objects.count(), 2)

    def test_login_shows_only_linked_faculty_teaching_and_cycles(self):
        response = self.client.post(reverse("accounts:login"), {
            "username": "demo.faculty2", "password": "fictional-Test-pass-42",
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Jordan Lee")
        self.assertNotContains(response, "Taylor Morgan")

        linked_sections = set(
            response.context["teaching_assignments"].values_list(
                "section__course__subject_prefix",
                "section__course__course_number",
                "section__number",
            )
        )
        self.assertEqual(
            linked_sections,
            {("CS", "3300", "002"), ("CS", "3300", "003")},
        )
        self.assertNotIn(("CS", "4400", "001"), linked_sections)
        self.assertEqual(response.context["evaluation_cycles"].count(), 1)

    def test_unlinked_user_cannot_read_teaching_records(self):
        user = get_user_model().objects.get(username="demo.unlinked")
        self.client.force_login(user)
        response = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertEqual(response.status_code, 403)
        self.assertNotContains(response, "CS 3300", status_code=403)

    def test_login_seed_can_be_repeated_after_domain_seed(self):
        call_command("seed_demo_users", password="fictional-Test-pass-42", stdout=StringIO())
        self.assertEqual(Faculty.objects.count(), 2)
        self.assertEqual(TeachingAssignment.objects.count(), 5)


class FoundationSeedOrderTests(TestCase):
    def test_domain_seed_runs_before_login_seed_without_duplicate_faculty(self):
        call_command("seed_foundation", stdout=StringIO())
        self.assertEqual(Faculty.objects.count(), 2)
        self.assertFalse(get_user_model().objects.filter(username="demo.faculty").exists())
        call_command("seed_demo_users", password="fictional-Test-pass-42", stdout=StringIO())
        self.assertEqual(Faculty.objects.count(), 2)
        user = get_user_model().objects.get(username="demo.faculty")
        self.assertEqual(TeachingAssignment.objects.filter(faculty=get_faculty_for_user(user)).count(), 3)
