"""Current-semester Faculty pages with persisted course-and-day enrollment."""

from datetime import date, datetime, timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import CurrentCycleError, current_cycle_for_faculty
from faculty.models import Faculty

from .models import FacultyAccountLink
from .roles import FACULTY


class FacultyManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.faculty = Faculty.objects.create(display_name="Taylor Morgan", department="CS", rank="Assistant Professor")
        cls.other = Faculty.objects.create(display_name="Jordan Lee", department="CS", rank="Associate Professor")
        cls.user = get_user_model().objects.create_user(username="cycle-faculty")
        cls.user.groups.add(Group.objects.get(name=FACULTY))
        FacultyAccountLink.objects.create(account=cls.user, faculty=cls.faculty)
        cls.spring = Semester.objects.create(code="26s", starts_on=date(2026, 1, 12), ends_on=date(2026, 5, 8))
        cls.fall = Semester.objects.create(
            code="26f", starts_on=date(2026, 8, 17), ends_on=date(2026, 12, 11),
            signup_deadline=datetime(2026, 11, 6, 23, tzinfo=timezone.utc),
        )
        cls.future = Semester.objects.create(code="27s", starts_on=date(2027, 1, 11), ends_on=date(2027, 5, 7))
        cls.course = Course.objects.create(subject_prefix="CS", course_number="3300", title="Software Engineering")
        cls.second = Course.objects.create(subject_prefix="CS", course_number="4400", title="Database Systems")
        cls.sections = []
        for number in ("001", "002", "003", "004"):
            section = Section.objects.create(course=cls.course, semester=cls.fall, number=number)
            TeachingAssignment.objects.create(faculty=cls.faculty, section=section)
            SectionMeeting.objects.create(section=section, weekday="friday")
            cls.sections.append(section)
        TeachingAssignment.objects.create(faculty=cls.other, section=cls.sections[2])
        cls.other_course_section = Section.objects.create(course=cls.second, semester=cls.fall, number="001")
        cls.history = Section.objects.create(course=cls.course, semester=cls.spring, number="001")
        cls.future_section = Section.objects.create(course=cls.course, semester=cls.future, number="001")
        for section in (cls.other_course_section, cls.history, cls.future_section):
            TeachingAssignment.objects.create(faculty=cls.faculty, section=section)
            SectionMeeting.objects.create(section=section, weekday="monday")
        cls.private = Section.objects.create(course=cls.course, semester=cls.fall, number="005")
        TeachingAssignment.objects.create(faculty=cls.other, section=cls.private)
        SectionMeeting.objects.create(section=cls.private, weekday="friday")
        cls.cycle = EvaluationCycle.objects.create(
            faculty=cls.faculty, semester=cls.fall, status="due", due_date=date(2026, 11, 20),
        )
        EvaluationCycle.objects.create(faculty=cls.faculty, semester=cls.spring, status="complete")
        EvaluationCycle.objects.create(faculty=cls.faculty, semester=cls.future, status="due")

    def setUp(self):
        clock = patch(
            "evaluations.services.timezone.now",
            return_value=datetime(2026, 10, 22, 12, tzinfo=timezone.utc),
        )
        clock.start()
        self.addCleanup(clock.stop)
        self.client.force_login(self.user)
        self.signup = reverse("accounts:faculty_evaluation_signup")
        self.preferred_date = date(2026, 10, 23)

    def submit(self, *, course=None, day=None, legacy_sections=None):
        data = {
            "course": str(self.course.pk) if course is None else str(course),
            "preferred_date": self.preferred_date.isoformat() if day is None else day,
        }
        if legacy_sections is not None:
            data["sections"] = [str(item.pk) for item in legacy_sections]
        return self.client.post(self.signup, data)

    def assert_rejected(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["signup_submitted"])
        self.assertTrue(response.context["signup_error"])
        self.assertNotContains(response, "Sign-Up Submitted!")

    def test_current_cycle_uses_date_instead_of_latest_term(self):
        response = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertEqual(response.context["profile_current_cycle"]["cycle_id"], self.cycle.pk)
        self.assertEqual(response.context["profile_current_cycle"]["semester"], "Fall 2026")
        self.assertEqual(response.context["evaluation_summary"]["cycle"], self.cycle)

    def test_history_and_future_remain_in_profile_but_not_signup(self):
        profile = self.client.get(reverse("accounts:faculty_profile"))
        self.assertEqual(len(profile.context["profile_teaching_assignments"]), 7)
        self.assertEqual(len(profile.context["profile_evaluation_cycles"]), 3)
        signup = self.client.get(self.signup)
        self.assertEqual(len(signup.context["signup_teaching_assignments"]), 5)
        self.assertEqual({item["id"] for item in signup.context["signup_courses"]}, {self.course.pk, self.second.pk})
        self.assertNotContains(signup, f'name="sections" value="{self.history.pk}"')
        self.assertNotContains(signup, f'name="sections" value="{self.future_section.pk}"')

    def test_course_and_day_are_required_and_duplicate_signup_is_rejected(self):
        self.assert_rejected(self.submit(day=""))
        self.assertTrue(self.submit().context["signup_submitted"])
        self.assert_rejected(self.submit())
        assessment = Assessment.objects.get(cycle=self.cycle)
        self.assertEqual(assessment.course, self.course)
        self.assertEqual(assessment.preferred_date, self.preferred_date)

    def test_course_is_a_saved_local_identity(self):
        for course in ("", "CS 3300", "999999", "not-a-course"):
            with self.subTest(course=course):
                self.assert_rejected(self.submit(course=course))

    def test_selected_day_must_match_the_selected_course_schedule(self):
        self.assert_rejected(self.submit(course=self.second.pk))
        response = self.submit(course=self.second.pk, day="2026-10-26")
        self.assertTrue(response.context["signup_submitted"])
        self.assertEqual(Assessment.objects.get(cycle=self.cycle).course, self.second)

    def test_duplicate_legacy_section_ids_are_rejected(self):
        self.assert_rejected(self.submit(legacy_sections=[self.sections[0], self.sections[0]]))
        self.assertFalse(Assessment.objects.exists())

    def test_forged_history_future_and_other_faculty_sections_are_rejected(self):
        for section in (self.history, self.future_section, self.private):
            with self.subTest(section=section.pk):
                self.assert_rejected(self.submit(legacy_sections=[section]))
        self.assertFalse(Assessment.objects.exists())

    def test_cotaught_course_is_available_to_both_explicit_instructors(self):
        self.assertTrue(self.submit().context["signup_submitted"])
        other_user = get_user_model().objects.create_user(username="other-cycle-faculty")
        other_user.groups.add(Group.objects.get(name=FACULTY))
        FacultyAccountLink.objects.create(account=other_user, faculty=self.other)
        other_cycle = EvaluationCycle.objects.create(faculty=self.other, semester=self.fall)
        self.client.force_login(other_user)
        self.assertTrue(self.submit().context["signup_submitted"])
        self.assertEqual(Assessment.objects.get(cycle=other_cycle).faculty, self.other)
        self.assert_rejected(self.submit(course=self.second.pk, day="2026-10-26"))

    def test_missing_current_cycle_does_not_infer_not_due(self):
        self.cycle.delete()
        response = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertIsNone(response.context["profile_current_cycle"])
        self.assertContains(response, "No evaluation cycle is open for the current semester.")
        profile = self.client.get(reverse("accounts:faculty_profile"))
        self.assertContains(profile, "No evaluation cycle is recorded")
        self.assert_rejected(self.submit())

    def test_complete_cycle_prevents_new_signup_without_changing_status(self):
        self.cycle.status = "complete"
        self.cycle.save(update_fields=["status"])
        self.assert_rejected(self.submit())
        self.cycle.refresh_from_db()
        self.assertEqual(self.cycle.status, "complete")
        self.assertFalse(Assessment.objects.exists())

    def test_active_cycle_keeps_recorded_state(self):
        self.cycle.status = "active"
        self.cycle.save(update_fields=["status"])
        response = self.submit()
        self.assertTrue(response.context["signup_submitted"])
        self.cycle.refresh_from_db()
        self.assertEqual(self.cycle.status, "active")
        self.assertEqual(Assessment.objects.get(cycle=self.cycle).status, "signed_up")

    def test_signup_deadline_is_separate_from_evaluation_due_date(self):
        response = self.client.get(self.signup)
        self.assertContains(response, "Sign-up deadline: November 6, 2026")
        self.assertNotContains(response, "Sign-up due November 20")
        self.fall.signup_deadline = None
        self.fall.save(update_fields=["signup_deadline"])
        self.assertContains(self.client.get(self.signup), "No sign-up deadline set")

    def test_ambiguous_current_cycles_request_profile_review(self):
        overlap = Semester.objects.create(code="overlap", starts_on=date(2026, 9, 1), ends_on=date(2026, 11, 1))
        latest = EvaluationCycle.objects.create(faculty=self.faculty, semester=overlap)
        with self.assertRaises(CurrentCycleError):
            current_cycle_for_faculty(self.faculty)
        response = self.client.get(reverse("accounts:faculty_profile"))
        self.assertIsNone(response.context["profile_current_cycle"])
        self.assertContains(response, "Ask the Assessment Committee")
        # The existing enrollment service still selects the latest current cycle.
        # The advisory profile helper does not replace that policy.
        self.assertEqual(self.client.get(self.signup).context["signup_cycle"], latest)
        self.assert_rejected(self.submit())

    def test_semester_boundaries_are_inclusive_and_gap_has_no_cycle(self):
        for on_date in (self.fall.starts_on, self.fall.ends_on):
            with self.subTest(on_date=on_date):
                self.assertEqual(current_cycle_for_faculty(self.faculty, on_date=on_date).pk, self.cycle.pk)
        self.assertIsNone(current_cycle_for_faculty(self.faculty, on_date=date(2026, 7, 1)))

    def test_calendar_selection_is_scoped_to_own_faculty(self):
        self.assertIsNone(current_cycle_for_faculty(self.other))

    def test_signup_persists_without_rewriting_cycle_records(self):
        before = list(EvaluationCycle.objects.order_by("pk").values())
        self.assertTrue(self.submit().context["signup_submitted"])
        self.assertEqual(list(EvaluationCycle.objects.order_by("pk").values()), before)
        self.assertEqual(Assessment.objects.get(cycle=self.cycle).preferred_date, self.preferred_date)
