import datetime

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from evaluations.models import EvaluationCycle
from faculty.models import Faculty

from . import roles
from .models import FacultyAccountLink


PASSWORD = "fictional-Test-pass-42"
User = get_user_model()


class FacultyProfileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.faculty = Faculty.objects.create(
            display_name="Taylor Morgan",
            department="Computer Science",
            school="Erik Jonsson School of Engineering and Computer Science",
            rank="Assistant Professor",
            last_completed_evaluation=datetime.date(2026, 4, 28),
        )
        cls.other_faculty = Faculty.objects.create(
            display_name="Jordan Lee",
            department="Computer Science",
            school="Erik Jonsson School of Engineering and Computer Science",
            rank="Associate Professor",
        )

        cls.user = User.objects.create_user(username="faculty1", password=PASSWORD)
        cls.user.groups.add(Group.objects.get(name=roles.FACULTY))
        FacultyAccountLink.objects.create(account=cls.user, faculty=cls.faculty)

        cls.other_user = User.objects.create_user(username="faculty2", password=PASSWORD)
        cls.other_user.groups.add(Group.objects.get(name=roles.FACULTY))
        FacultyAccountLink.objects.create(account=cls.other_user, faculty=cls.other_faculty)

        cls.semester = Semester.objects.create(
            code="Fall 2026",
            starts_on=datetime.date(2026, 8, 24),
            ends_on=datetime.date(2026, 12, 10),
        )
        cls.course = Course.objects.create(
            subject_prefix="ENG",
            course_number="101",
            title="Introduction to Composition",
            department="English",
        )
        cls.section = Section.objects.create(
            course=cls.course,
            semester=cls.semester,
            number="001",
            location="JO 4.102",
            modality="In person",
        )
        SectionMeeting.objects.create(
            section=cls.section,
            weekday=SectionMeeting.Weekday.MONDAY,
            start_time=datetime.time(9, 0),
            end_time=datetime.time(10, 15),
        )
        TeachingAssignment.objects.create(faculty=cls.faculty, section=cls.section)
        EvaluationCycle.objects.create(
            faculty=cls.faculty,
            semester=cls.semester,
            due_date=datetime.date(2026, 11, 20),
            status=EvaluationCycle.Status.ACTIVE,
        )

    def setUp(self):
        self.client.login(username="faculty1", password=PASSWORD)
        self.url = reverse("accounts:faculty_profile")

    def test_profile_route_renders_signed_in_faculty_data(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Taylor Morgan")
        self.assertContains(response, "Computer Science")
        self.assertContains(response, "April 28, 2026")

    def test_profile_renders_teaching_assignment_and_meeting(self):
        response = self.client.get(self.url)
        self.assertContains(response, "ENG 101")
        self.assertContains(response, "Introduction to Composition")
        self.assertContains(response, "Monday")
        self.assertContains(response, "9:00 AM")
        self.assertContains(response, "JO 4.102")
        self.assertContains(response, "In person")
        # The Figma-aligned teaching-history table intentionally omits section number.
        self.assertNotContains(response, ">001<")

    def test_profile_renders_current_evaluation_cycle(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Fall 2026")
        self.assertContains(response, "Active")
        self.assertContains(response, "November 20, 2026")
        self.assertContains(response, "Continue the active evaluation workflow")

    def test_profile_does_not_expose_another_faculty_record(self):
        response = self.client.get(self.url)
        self.assertNotContains(response, "Jordan Lee")

    def test_anonymous_user_is_redirected_to_login(self):
        self.client.logout()
        response = self.client.get(self.url)
        login_url = reverse("accounts:login")
        self.assertRedirects(response, f"{login_url}?next={self.url}", fetch_redirect_response=False)

    def test_non_faculty_role_is_denied(self):
        self.client.logout()
        committee = User.objects.create_user(username="committee", password=PASSWORD)
        committee.groups.add(Group.objects.get(name=roles.ASSESSMENT_COMMITTEE))
        self.client.login(username="committee", password=PASSWORD)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Access denied", status_code=403)
        self.assertContains(response, "ACCESS RESTRICTED", status_code=403)

    def test_faculty_dashboard_links_to_profile(self):
        response = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertContains(response, self.url)

    def test_faculty_dashboard_uses_figma_workspace_and_links_signup(self):
        response = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Welcome back")
        self.assertContains(response, "Your evaluation cycle")
        self.assertContains(response, reverse("accounts:faculty_evaluation_signup"))

    def test_evaluation_signup_route_is_available_to_faculty(self):
        response = self.client.get(reverse("accounts:faculty_evaluation_signup"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sign up for evaluation")
        self.assertContains(response, "ENG 101")
        self.assertContains(response, "Choose your preferred day")

    def test_login_page_uses_figma_sign_in_card(self):
        self.client.logout()
        response = self.client.get(reverse("accounts:login"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sign in to open your workspace.")
        self.assertContains(response, "account_states.css")
        self.assertContains(response, "Sign In")

    def test_change_password_page_uses_figma_account_layout(self):
        response = self.client.get(reverse("accounts:password_change"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Account / Security")
        self.assertContains(response, "Update the password used to access Assessment Helper.")
        self.assertContains(response, "account_states.css")

    def test_unlinked_faculty_uses_figma_state_page(self):
        self.client.logout()
        unlinked = User.objects.create_user(username="unlinked-faculty", password=PASSWORD)
        unlinked.groups.add(Group.objects.get(name=roles.FACULTY))
        self.client.login(username="unlinked-faculty", password=PASSWORD)
        response = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "Faculty profile not linked", status_code=403)
        self.assertContains(response, "FACULTY ACCOUNT", status_code=403)
