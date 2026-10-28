"""Faculty record-level authorization (Trello: Faculty Authorization).

A Faculty user may see and act on only their own profile, teaching and
evaluation data. Every check here hits the server directly, so it proves the
backend enforces access rather than the UI merely hiding links.
"""
import datetime

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone
from django.urls import reverse

from courses.models import Course, Section, Semester, TeachingAssignment
from evaluations.models import EvaluationCycle, EvaluationSignup
from faculty.models import Faculty

from . import roles
from .models import FacultyAccountLink

PASSWORD = "fictional-Test-pass-42"
User = get_user_model()

FACULTY_PAGES = {
    "dashboard": reverse("accounts:faculty_dashboard"),
    "profile": reverse("accounts:faculty_profile"),
    "evaluation signup": reverse("accounts:faculty_evaluation_signup"),
}
SIGNUP_URL = FACULTY_PAGES["evaluation signup"]
LOGIN_URL = reverse("accounts:login")


def make_user(username, *role_names):
    user = User.objects.create_user(username=username, password=PASSWORD)
    user.groups.set(Group.objects.get(name=name) for name in role_names)
    return user


class FacultyAuthorizationTests(TestCase):
    """Two linked professors, each with distinctive teaching and evaluation data."""

    @classmethod
    def setUpTestData(cls):
        # A semester around today, so sign-up treats it as the current cycle
        # whenever the tests run.
        today = timezone.localdate()
        cls.semester = Semester.objects.create(
            code="Current Term",
            starts_on=today - datetime.timedelta(days=30),
            ends_on=today + datetime.timedelta(days=60),
        )

        cls.taylor = Faculty.objects.create(
            display_name="Taylor Morgan", department="Computer Science",
            rank="Assistant Professor",
        )
        cls.jordan = Faculty.objects.create(
            display_name="Jordan Lee", department="Computer Science",
            rank="Associate Professor",
        )
        cls.taylor_user = make_user("taylor", roles.FACULTY)
        cls.jordan_user = make_user("jordan", roles.FACULTY)
        FacultyAccountLink.objects.create(account=cls.taylor_user, faculty=cls.taylor)
        FacultyAccountLink.objects.create(account=cls.jordan_user, faculty=cls.jordan)

        # Each professor teaches a different, easy-to-spot course.
        cls.taylor_section = cls._teach(cls.taylor, "CS", "3300", "Taylor Own Course")
        cls.jordan_section = cls._teach(cls.jordan, "CS", "6999", "Jordan Private Seminar")

        # Distinct due dates make each evaluation recognizable on the page.
        EvaluationCycle.objects.create(
            faculty=cls.taylor, semester=cls.semester,
            due_date=datetime.date(2026, 11, 20), status=EvaluationCycle.Status.SIGNUP_DUE,
        )
        EvaluationCycle.objects.create(
            faculty=cls.jordan, semester=cls.semester,
            due_date=datetime.date(2026, 12, 3), status=EvaluationCycle.Status.OBSERVER_REQUESTED,
        )

    @classmethod
    def _teach(cls, faculty, prefix, number, title):
        course = Course.objects.create(
            subject_prefix=prefix, course_number=number, title=title,
            department="Computer Science",
        )
        section = Section.objects.create(course=course, semester=cls.semester, number="001")
        TeachingAssignment.objects.create(faculty=faculty, section=section)
        return section

    def login(self, username):
        self.assertTrue(self.client.login(username=username, password=PASSWORD))

    def signup(self, section, extra_sections=()):
        """Submit sign-up for `section`'s course, choosing it plus any extras."""
        sections = [section, *extra_sections]
        return self.client.post(SIGNUP_URL, {
            "course": str(section.course_id),
            "sections": [str(s.pk) for s in sections],
        })

    def assert_signup_rejected(self, response):
        # Checks the outcome, not the exact error wording, so UI copy can change.
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["signup_submitted"])
        self.assertTrue(response.context["signup_error"])

    # --- Own record: allowed -------------------------------------------------

    def test_faculty_can_open_all_own_pages(self):
        self.login("taylor")
        for name, url in FACULTY_PAGES.items():
            with self.subTest(page=name):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["faculty"], self.taylor)

    def test_own_teaching_and_evaluation_are_shown(self):
        self.login("taylor")
        response = self.client.get(FACULTY_PAGES["profile"])
        self.assertContains(response, "Taylor Own Course")
        self.assertContains(response, "November 20, 2026")

    def test_page_data_only_contains_own_records(self):
        self.login("taylor")
        for name, url in FACULTY_PAGES.items():
            with self.subTest(page=name):
                context = self.client.get(url).context
                self.assertEqual(
                    {a.faculty_id for a in context["teaching_assignments"]}, {self.taylor.pk}
                )
                self.assertEqual(
                    {c.faculty_id for c in context["evaluation_cycles"]}, {self.taylor.pk}
                )

    # --- Another professor's record: never shown ----------------------------

    def test_other_faculty_data_never_appears_on_any_page(self):
        self.login("taylor")
        for name, url in FACULTY_PAGES.items():
            with self.subTest(page=name):
                response = self.client.get(url)
                self.assertNotContains(response, "Jordan Lee")
                self.assertNotContains(response, "Jordan Private Seminar")
                self.assertNotContains(response, "December 3, 2026")

    def test_each_professor_sees_only_their_own_data(self):
        self.login("jordan")
        response = self.client.get(FACULTY_PAGES["profile"])
        self.assertContains(response, "Jordan Private Seminar")
        self.assertNotContains(response, "Taylor Own Course")
        self.assertNotContains(response, "Taylor Morgan")

    def test_record_ids_in_the_request_are_ignored(self):
        # Pages never read a faculty id from the request, so tampering does nothing.
        self.login("taylor")
        for name, url in FACULTY_PAGES.items():
            for param in ("faculty", "faculty_id", "id", "pk", "user"):
                with self.subTest(page=name, param=param):
                    response = self.client.get(url, {param: self.jordan.pk})
                    self.assertEqual(response.context["faculty"], self.taylor)
                    self.assertNotContains(response, "Jordan Private Seminar")

    # --- Actions on another professor's record: denied ----------------------

    def test_signup_accepts_own_section(self):
        self.login("taylor")
        response = self.signup(self.taylor_section)
        self.assertTrue(response.context["signup_submitted"])
        self.assertEqual(response.context["signup_error"], "")
        signup = EvaluationSignup.objects.get(evaluation_cycle__faculty=self.taylor)
        self.assertEqual(list(signup.sections.all()), [self.taylor_section])
        signup.evaluation_cycle.refresh_from_db()
        self.assertEqual(
            signup.evaluation_cycle.status, EvaluationCycle.Status.SIGNUP_COMPLETE
        )

    def test_signup_rejects_another_faculty_section(self):
        self.login("taylor")
        response = self.signup(self.jordan_section)
        self.assert_signup_rejected(response)
        self.assertNotContains(response, "Jordan Private Seminar")

    def test_signup_rejects_own_section_mixed_with_another(self):
        self.login("taylor")
        response = self.signup(self.taylor_section, [self.jordan_section])
        self.assert_signup_rejected(response)

    def test_signup_rejects_nonexistent_section(self):
        self.login("taylor")
        response = self.client.post(SIGNUP_URL, {
            "course": str(self.taylor_section.course_id), "sections": ["999999"],
        })
        self.assert_signup_rejected(response)

    # --- Wrong role, no login, no link: denied on the server ----------------

    def test_other_roles_are_denied_every_faculty_page_and_action(self):
        make_user("committee", roles.ASSESSMENT_COMMITTEE)
        make_user("admin", roles.ADMINISTRATOR)
        make_user("norole")
        User.objects.create_superuser("root", "root@example.edu", PASSWORD)
        for username in ("committee", "admin", "norole", "root"):
            self.login(username)
            for name, url in FACULTY_PAGES.items():
                with self.subTest(user=username, page=name):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 403)
                    # Stopped by the role check itself, not only by lacking a link.
                    self.assertTemplateUsed(response, "403.html")
                    self.assertTemplateNotUsed(response, "accounts/faculty_unlinked.html")
            with self.subTest(user=username, action="signup POST"):
                self.assertEqual(self.signup(self.taylor_section).status_code, 403)
            self.client.logout()

    def test_logged_out_user_is_sent_to_login(self):
        for name, url in FACULTY_PAGES.items():
            with self.subTest(page=name):
                self.assertRedirects(
                    self.client.get(url), f"{LOGIN_URL}?next={url}",
                    fetch_redirect_response=False,
                )
        response = self.signup(self.taylor_section)
        self.assertRedirects(
            response, f"{LOGIN_URL}?next={SIGNUP_URL}", fetch_redirect_response=False
        )

    def test_unlinked_faculty_gets_safe_page_and_no_data(self):
        make_user("unlinked", roles.FACULTY)
        self.login("unlinked")
        for name, url in FACULTY_PAGES.items():
            with self.subTest(page=name):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 403)
                self.assertTemplateUsed(response, "accounts/faculty_unlinked.html")
                self.assertNotContains(response, "Taylor", status_code=403)
                self.assertNotContains(response, "Jordan", status_code=403)
        response = self.signup(self.taylor_section)
        self.assertEqual(response.status_code, 403)

    def test_inactive_faculty_account_is_signed_out(self):
        self.login("taylor")
        self.taylor_user.is_active = False
        self.taylor_user.save()
        url = FACULTY_PAGES["profile"]
        self.assertRedirects(
            self.client.get(url), f"{LOGIN_URL}?next={url}", fetch_redirect_response=False
        )
