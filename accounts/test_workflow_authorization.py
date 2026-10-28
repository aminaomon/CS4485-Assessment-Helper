"""Workflow authorization (Trello: Workflow Authorization).

Workflow actions depend on both who you are and the evaluation's current
status. These tests prove the server refuses the action, with a 403 and no
saved changes, whenever either one is wrong.
"""
import datetime
import threading

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import connection, transaction
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from courses.models import Course, Section, Semester, TeachingAssignment
from evaluations.models import EvaluationCycle, EvaluationSignup
from faculty.models import Faculty

from . import roles
from .models import FacultyAccountLink
from .workflow import (
    WorkflowDenied,
    check_signup_allowed,
    lock_cycle_for_signup,
    require_cycle_owner,
    require_signup_open,
)

PASSWORD = "fictional-Test-pass-42"
User = get_user_model()
SIGNUP_URL = reverse("accounts:faculty_evaluation_signup")
Status = EvaluationCycle.Status
CLOSED_STATUSES = [s for s in Status if s != Status.SIGNUP_DUE]


def make_user(username, *role_names):
    user = User.objects.create_user(username=username, password=PASSWORD)
    user.groups.set(Group.objects.get(name=name) for name in role_names)
    return user


def build_world():
    """Two linked professors, each with one section and a current cycle."""
    today = timezone.localdate()
    semester = Semester.objects.create(
        code="Current Term",
        starts_on=today - datetime.timedelta(days=30),
        ends_on=today + datetime.timedelta(days=60),
    )
    world = {"semester": semester}
    for key, name, number in (("taylor", "Taylor Morgan", "3300"), ("jordan", "Jordan Lee", "6999")):
        faculty = Faculty.objects.create(
            display_name=name, department="Computer Science", rank="Assistant Professor"
        )
        user = make_user(key, roles.FACULTY)
        FacultyAccountLink.objects.create(account=user, faculty=faculty)
        course = Course.objects.create(
            subject_prefix="CS", course_number=number, title=f"{name} course",
            department="Computer Science",
        )
        section = Section.objects.create(course=course, semester=semester, number="001")
        TeachingAssignment.objects.create(faculty=faculty, section=section)
        cycle = EvaluationCycle.objects.create(
            faculty=faculty, semester=semester, status=Status.SIGNUP_DUE
        )
        world[key] = {"faculty": faculty, "user": user, "section": section, "cycle": cycle}
    return world


class SignupWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        w = build_world()
        cls.taylor, cls.jordan = w["taylor"], w["jordan"]

    def setUp(self):
        self.client.login(username="taylor", password=PASSWORD)

    def set_status(self, status):
        cycle = self.taylor["cycle"]
        cycle.status = status
        cycle.save(update_fields=["status"])

    def sign_up(self, section=None):
        section = section or self.taylor["section"]
        return self.client.post(SIGNUP_URL, {
            "course": str(section.course_id), "sections": [str(section.pk)],
        })

    def assert_denied_without_changes(self, response, status_before):
        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.context["signup_submitted"])
        self.assertTrue(response.context["signup_error"])
        cycle = EvaluationCycle.objects.get(pk=self.taylor["cycle"].pk)
        self.assertEqual(cycle.status, status_before)

    # --- Allowed: right person, right status ---------------------------------

    def test_owner_can_sign_up_while_signup_is_due(self):
        response = self.sign_up()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["signup_submitted"])
        cycle = EvaluationCycle.objects.get(pk=self.taylor["cycle"].pk)
        self.assertEqual(cycle.status, Status.SIGNUP_COMPLETE)
        self.assertEqual(list(cycle.signup.sections.all()), [self.taylor["section"]])

    # --- Denied: wrong status ------------------------------------------------

    def test_signup_is_denied_in_every_other_status(self):
        for status in CLOSED_STATUSES:
            with self.subTest(status=status):
                self.set_status(status)
                response = self.sign_up()
                self.assert_denied_without_changes(response, status)
                self.assertFalse(
                    EvaluationSignup.objects.filter(evaluation_cycle=self.taylor["cycle"]).exists()
                )

    def test_second_signup_is_denied_and_keeps_first_choice(self):
        self.assertTrue(self.sign_up().context["signup_submitted"])
        response = self.sign_up()
        self.assert_denied_without_changes(response, Status.SIGNUP_COMPLETE)
        signup = EvaluationSignup.objects.get(evaluation_cycle=self.taylor["cycle"])
        self.assertEqual(list(signup.sections.all()), [self.taylor["section"]])

    def test_no_current_cycle_is_denied(self):
        EvaluationCycle.objects.filter(pk=self.taylor["cycle"].pk).delete()
        response = self.sign_up()
        self.assertEqual(response.status_code, 403)
        self.assertFalse(EvaluationSignup.objects.exists())

    # --- Denied: wrong person ------------------------------------------------

    def test_signing_up_never_changes_another_faculty_cycle(self):
        self.sign_up()
        self.sign_up(self.jordan["section"])
        jordan_cycle = EvaluationCycle.objects.get(pk=self.jordan["cycle"].pk)
        self.assertEqual(jordan_cycle.status, Status.SIGNUP_DUE)
        self.assertFalse(EvaluationSignup.objects.filter(evaluation_cycle=jordan_cycle).exists())

    def test_other_roles_cannot_trigger_signup(self):
        make_user("committee", roles.ASSESSMENT_COMMITTEE)
        make_user("admin", roles.ADMINISTRATOR)
        for username in ("committee", "admin"):
            with self.subTest(user=username):
                self.client.logout()
                self.client.login(username=username, password=PASSWORD)
                self.assertEqual(self.sign_up().status_code, 403)
        self.assertFalse(EvaluationSignup.objects.exists())
        self.assertEqual(
            EvaluationCycle.objects.get(pk=self.taylor["cycle"].pk).status, Status.SIGNUP_DUE
        )


class WorkflowCheckTests(TestCase):
    """The reusable checks themselves, independent of any page."""

    @classmethod
    def setUpTestData(cls):
        w = build_world()
        cls.taylor, cls.jordan = w["taylor"], w["jordan"]

    def test_owner_check(self):
        cycle = self.taylor["cycle"]
        self.assertEqual(require_cycle_owner(self.taylor["user"], cycle), self.taylor["faculty"])
        with self.assertRaises(WorkflowDenied):
            require_cycle_owner(self.jordan["user"], cycle)
        with self.assertRaises(WorkflowDenied):
            require_cycle_owner(make_user("unlinked", roles.FACULTY), cycle)

    def test_signup_open_only_while_due(self):
        cycle = self.taylor["cycle"]
        require_signup_open(cycle)
        for status in CLOSED_STATUSES:
            with self.subTest(status=status):
                cycle.status = status
                with self.assertRaises(WorkflowDenied):
                    require_signup_open(cycle)

    def test_signup_check_needs_owner_and_open_status(self):
        cycle = self.taylor["cycle"]
        check_signup_allowed(self.taylor["user"], cycle)
        with self.assertRaises(WorkflowDenied):
            check_signup_allowed(self.jordan["user"], cycle)
        cycle.status = Status.OBSERVER_REQUESTED
        with self.assertRaises(WorkflowDenied):
            check_signup_allowed(self.taylor["user"], cycle)

    def test_denial_is_a_permission_error(self):
        # Django turns PermissionDenied into a 403 if a view does not catch it.
        from django.core.exceptions import PermissionDenied

        self.assertTrue(issubclass(WorkflowDenied, PermissionDenied))

    def test_lock_rechecks_the_latest_status(self):
        cycle = self.taylor["cycle"]
        EvaluationCycle.objects.filter(pk=cycle.pk).update(status=Status.SIGNUP_COMPLETE)
        # The in-memory copy still says "due"; the locked re-read must not trust it.
        self.assertEqual(cycle.status, Status.SIGNUP_DUE)
        with self.assertRaises(WorkflowDenied), transaction.atomic():
            lock_cycle_for_signup(self.taylor["user"], cycle.pk)


class ConcurrentSignupTests(TransactionTestCase):
    """Two submissions at the same moment: only one may succeed."""

    # Real commits are needed for row locks; restore migration data (role groups)
    # afterwards so later tests still find them.
    serialized_rollback = True

    def test_simultaneous_signups_only_succeed_once(self):
        w = build_world()
        user, cycle = w["taylor"]["user"], w["taylor"]["cycle"]
        results = []
        start = threading.Barrier(2)

        def attempt():
            try:
                start.wait(timeout=5)
                with transaction.atomic():
                    locked = lock_cycle_for_signup(user, cycle.pk)
                    locked.status = Status.SIGNUP_COMPLETE
                    locked.save(update_fields=["status"])
                results.append("ok")
            except WorkflowDenied:
                results.append("denied")
            finally:
                connection.close()

        threads = [threading.Thread(target=attempt) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(sorted(results), ["denied", "ok"])

    def test_lock_requires_a_transaction(self):
        w = build_world()
        with self.assertRaises(RuntimeError):
            lock_cycle_for_signup(w["taylor"]["user"], w["taylor"]["cycle"].pk)
