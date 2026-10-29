"""Regression tests for role-specific workspace shells and Figma-aligned navigation."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from faculty.models import Faculty

from . import roles
from .models import FacultyAccountLink

PASSWORD = "workspace-Test-pass-42"
User = get_user_model()


class WorkspaceNavigationRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for role_name in roles.ALL_ROLES:
            Group.objects.get_or_create(name=role_name)

        faculty = Faculty.objects.create(
            display_name="Taylor Morgan",
            department="Computer Science",
            school="School of Engineering",
            rank="Assistant Professor",
        )
        cls.faculty_user = User.objects.create_user("nav.faculty", password=PASSWORD)
        cls.faculty_user.groups.add(Group.objects.get(name=roles.FACULTY))
        FacultyAccountLink.objects.create(account=cls.faculty_user, faculty=faculty)

        cls.committee_user = User.objects.create_user("nav.committee", password=PASSWORD)
        cls.committee_user.groups.add(Group.objects.get(name=roles.ASSESSMENT_COMMITTEE))

        cls.admin_user = User.objects.create_user("nav.admin", password=PASSWORD)
        cls.admin_user.groups.add(Group.objects.get(name=roles.ADMINISTRATOR))

    def login(self, username):
        self.assertTrue(self.client.login(username=username, password=PASSWORD))

    def assert_committee_shell(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ASSESSMENT COMMITTEE")
        for label in ("Overview", "Evaluation cycles", "Observer assignments", "Reports"):
            self.assertContains(response, label)
        self.assertNotContains(response, "FACULTY WORKSPACE")
        self.assertNotContains(response, "My evaluations")

    def assert_admin_shell(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ADMINISTRATION")
        for label in ("Dashboard", "Faculty", "Courses &amp; sections", "Users &amp; roles", "Data imports"):
            self.assertContains(response, label, html=False)
        self.assertNotContains(response, "FACULTY WORKSPACE")
        self.assertNotContains(response, "My evaluations")

    def test_committee_primary_pages_never_render_faculty_sidebar(self):
        self.login("nav.committee")
        for route in (
            "accounts:committee_dashboard",
            "accounts:committee_cycles",
            "accounts:committee_assignments",
            "accounts:committee_reports",
            "accounts:committee_cycle_create",
        ):
            with self.subTest(route=route):
                self.assert_committee_shell(self.client.get(reverse(route)))

    def test_admin_primary_pages_never_render_faculty_sidebar(self):
        self.login("nav.admin")
        for route in (
            "accounts:admin_dashboard",
            "accounts:admin_faculty",
            "accounts:admin_courses",
            "accounts:admin_accounts",
            "accounts:admin_imports",
            "accounts:admin_faculty_create",
            "accounts:admin_course_create",
            "accounts:admin_account_create",
        ):
            with self.subTest(route=route):
                self.assert_admin_shell(self.client.get(reverse(route)))

    def test_help_preserves_originating_workspace(self):
        cases = (
            ("nav.faculty", "faculty", "FACULTY WORKSPACE", "Faculty / Help &amp; guidance"),
            ("nav.committee", "committee", "ASSESSMENT COMMITTEE", "Assessment Committee / Help &amp; guidance"),
            ("nav.admin", "admin", "ADMINISTRATION", "Administration / Help &amp; guidance"),
        )
        for username, workspace, sidebar_label, breadcrumb in cases:
            with self.subTest(workspace=workspace):
                self.client.logout()
                self.login(username)
                response = self.client.get(reverse("accounts:help"), {"workspace": workspace})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, sidebar_label)
                self.assertContains(response, breadcrumb)

    def test_faculty_sidebar_uses_distinct_inline_figma_icons(self):
        self.login("nav.faculty")
        response = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "FACULTY WORKSPACE")
        # Eye, calendar-plus, and envelope paths prove these are distinct vector icons,
        # rather than repeated external image references.
        self.assertContains(response, 'd="M2.4 9s2.5-4 6.6-4')
        self.assertContains(response, 'd="M5.5 2.5v3.2M12.5 2.5v3.2')
        self.assertContains(response, 'd="m3 7 6 4 6-4')
        self.assertNotContains(response, "nav-evaluations.svg")
        self.assertNotContains(response, "nav-observations.svg")
