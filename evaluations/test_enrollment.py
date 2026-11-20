from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from courses.models import Course, SectionMeeting, Semester
from .authorization import WorkflowDenied
from .models import Assessment, EvaluationCycle
from .services import EnrollmentError, change_assessment_status, course_signup_options, enroll
from .testing import WorkflowFixtures


class EnrollmentTests(WorkflowFixtures, TestCase):
    def signup(self, **changes):
        values = dict(user=self.owner, course_id=self.course.pk, preferred_date=self.preferred_date, at=self.now)
        values.update(changes)
        return enroll(**values)

    def test_creates_course_and_preferred_day_without_selecting_sections(self):
        assessment = self.signup()
        self.assertEqual(assessment.faculty, self.taylor)
        self.assertEqual(assessment.cycle, self.cycle)
        self.assertEqual(assessment.course, self.course)
        self.assertEqual(assessment.preferred_date, self.preferred_date)
        self.assertEqual(assessment.status, Assessment.Status.SIGNED_UP)
        self.assertFalse(assessment.teaching_assignments.exists())

    def test_duplicate_creation_is_rejected_and_explicit_edit_changes_the_same_row(self):
        assessment = self.signup()
        with self.assertRaises(EnrollmentError):
            self.signup()
        edited = self.signup(assessment_id=assessment.pk, preferred_date=self.alternate_date)
        self.assertEqual(edited.pk, assessment.pk)
        self.assertEqual(edited.preferred_date, self.alternate_date)
        self.assertEqual(Assessment.objects.count(), 1)

    def test_identical_edit_is_rejected_without_changing_timestamp(self):
        assessment = self.signup()
        with self.assertRaisesMessage(EnrollmentError, "already saved"):
            self.signup(assessment_id=assessment.pk)
        saved_timestamp = assessment.updated_at
        assessment.refresh_from_db()
        self.assertEqual(assessment.updated_at, saved_timestamp)

    def test_bad_courses_are_rejected_without_creating_an_assessment(self):
        foreign = Course.objects.create(subject_prefix="CS", course_number="6999", title="Private Course")
        self.teach(self.jordan, "001", course=foreign)
        for course_id in (None, "", True, 1.5, [], "CS 3300", 999999, foreign.pk, "99999999999999999999999"):
            with self.subTest(course_id=course_id), self.assertRaises(EnrollmentError):
                self.signup(course_id=course_id)
        self.assertFalse(Assessment.objects.exists())

    def test_only_current_semester_owned_courses_are_available(self):
        past = Semester.objects.create(
            code="Old term", starts_on=self.semester.starts_on - timedelta(days=200),
            ends_on=self.semester.starts_on - timedelta(days=100),
        )
        historical = Course.objects.create(subject_prefix="CS", course_number="4400", title="Historical Course")
        self.teach(self.taylor, "001", course=historical, semester=past)
        options = course_signup_options(self.taylor, self.cycle, at=self.now)
        self.assertEqual([option["id"] for option in options], [self.course.pk])
        with self.assertRaises(EnrollmentError):
            self.signup(course_id=historical.pk)

    def test_invalid_missing_or_nonmeeting_dates_are_rejected(self):
        values = (None, "", [], {}, True, "tomorrow", "2026-02-30", "2026-2-03",
                  self.preferred_date - timedelta(days=2), self.preferred_date + timedelta(days=1),
                  self.semester.ends_on + timedelta(days=1), "99999-12-01")
        for preferred_date in values:
            with self.subTest(preferred_date=preferred_date), self.assertRaises(EnrollmentError):
                self.signup(preferred_date=preferred_date)
        self.assertFalse(Assessment.objects.exists())

    def test_iso_date_is_accepted_and_round_trips(self):
        assessment = self.signup(preferred_date=self.preferred_date.isoformat())
        assessment.refresh_from_db()
        self.assertEqual(assessment.preferred_date, self.preferred_date)

    def test_multiple_offerings_make_one_course_option_with_unique_dates(self):
        options = course_signup_options(self.taylor, self.cycle, at=self.now)
        self.assertEqual(len(options), 1)
        self.assertEqual(options[0]["dates"], sorted(set(options[0]["dates"])))
        self.assertIn(self.preferred_date.isoformat(), options[0]["dates"])
        self.assertNotIn((self.preferred_date + timedelta(days=1)).isoformat(), options[0]["dates"])

    def test_meeting_recurrence_bounds_are_respected(self):
        SectionMeeting.objects.filter(section__teaching_assignments__faculty=self.taylor).update(
            starts_on=self.alternate_date, ends_on=self.alternate_date,
        )
        option = course_signup_options(self.taylor, self.cycle, at=self.now)[0]
        self.assertEqual(option["dates"], [self.alternate_date.isoformat()])
        with self.assertRaises(EnrollmentError):
            self.signup()
        self.assertEqual(self.signup(preferred_date=self.alternate_date).preferred_date, self.alternate_date)

    def test_unknown_schedule_does_not_invent_available_dates(self):
        SectionMeeting.objects.filter(section__teaching_assignments__faculty=self.taylor).delete()
        self.assertEqual(course_signup_options(self.taylor, self.cycle, at=self.now)[0]["dates"], [])
        with self.assertRaises(EnrollmentError):
            self.signup()

    def test_deadline_and_status_block_edits(self):
        assessment = self.signup()
        self.semester.signup_deadline = self.now - timedelta(seconds=1)
        self.semester.save()
        with self.assertRaises(EnrollmentError):
            self.signup(assessment_id=assessment.pk, preferred_date=self.alternate_date)
        self.semester.signup_deadline = None
        self.semester.save()
        for status in Assessment.Status.values:
            if status == Assessment.Status.SIGNED_UP:
                continue
            Assessment.objects.filter(pk=assessment.pk).update(status=status)
            with self.subTest(status=status), self.assertRaises(EnrollmentError):
                self.signup(assessment_id=assessment.pk, preferred_date=self.alternate_date)

    def test_service_rejects_wrong_roles_unlinked_and_anonymous(self):
        for user in (AnonymousUser(), None, self.unlinked, self.committee, self.admin):
            with self.subTest(user=user), self.assertRaises(WorkflowDenied):
                self.signup(user=user)
        self.assertFalse(Assessment.objects.exists())

    def test_other_faculty_cannot_edit_by_id_even_with_their_own_course(self):
        assessment = self.signup()
        with self.assertRaises(WorkflowDenied):
            self.signup(user=self.observer, assessment_id=assessment.pk)
        assessment.refresh_from_db()
        self.assertEqual(assessment.preferred_date, self.preferred_date)

    def test_invalid_edit_preserves_the_original_day(self):
        assessment = self.signup()
        with self.assertRaises(EnrollmentError):
            self.signup(assessment_id=assessment.pk, preferred_date="not-a-day")
        assessment.refresh_from_db()
        self.assertEqual(assessment.preferred_date, self.preferred_date)

    def test_model_validation_rejects_mismatched_faculty_and_cycle(self):
        with self.assertRaises(ValidationError):
            Assessment(faculty=self.jordan, cycle=self.cycle).full_clean()

    def test_database_enforces_unique_cycle_valid_status_and_date_with_course(self):
        assessment = self.signup()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Assessment.objects.create(faculty=self.jordan, cycle=self.cycle)
        for changes in ({"status": "archived"}, {"course": None}):
            with self.subTest(changes=changes), self.assertRaises(IntegrityError), transaction.atomic():
                Assessment.objects.filter(pk=assessment.pk).update(**changes)

    def test_form_shows_calendar_without_section_picker(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_evaluation_signup"))
        self.assertContains(page, "Choose your preferred day")
        self.assertContains(page, 'id="observation-calendar"')
        self.assertContains(page, 'name="preferred_date"')
        self.assertNotContains(page, 'name="sections"')
        self.assertEqual(len(page.context["signup_courses"]), 1)

    def test_form_saves_then_shows_existing_signup_and_explicit_edit(self):
        self.client.force_login(self.owner)
        url = reverse("accounts:faculty_evaluation_signup")
        response = self.client.post(url, {"course": self.course.pk, "preferred_date": self.preferred_date.isoformat()})
        self.assertTrue(response.context["signup_submitted"])
        assessment = Assessment.objects.get()
        page = self.client.get(url)
        self.assertContains(page, "You're already signed up")
        self.assertContains(page, "Edit course or day")
        self.assertNotContains(page, 'id="evaluation-signup-form"')
        edit = self.client.get(url, {"edit": "1"})
        self.assertContains(edit, "Save changes")
        self.assertEqual(edit.context["selected_date"], self.preferred_date.isoformat())
        response = self.client.post(url, {
            "assessment_id": assessment.pk, "course": self.course.pk,
            "preferred_date": self.alternate_date.isoformat(),
        })
        self.assertContains(response, "Changes saved")
        self.assertNotContains(response, "Sign-Up Submitted!")
        assessment.refresh_from_db()
        self.assertEqual(assessment.preferred_date, self.alternate_date)
        self.assertEqual(Assessment.objects.count(), 1)

    def test_repeated_create_or_identical_edit_does_not_show_success(self):
        assessment = self.signup()
        self.client.force_login(self.owner)
        for extra in ({}, {"assessment_id": assessment.pk}):
            response = self.client.post(reverse("accounts:faculty_evaluation_signup"), {
                "course": self.course.pk, "preferred_date": self.preferred_date.isoformat(), **extra,
            })
            self.assertFalse(response.context["signup_submitted"])
            self.assertTrue(response.context["signup_error"])
            self.assertNotContains(response, "Sign-Up Submitted!")
        self.assertEqual(Assessment.objects.count(), 1)

    def test_expired_or_progressed_signup_is_visible_without_edit_controls(self):
        assessment = self.signup()
        self.client.force_login(self.owner)
        self.semester.signup_deadline = self.now - timedelta(seconds=1)
        self.semester.save()
        page = self.client.get(reverse("accounts:faculty_evaluation_signup"), {"edit": "1"})
        self.assertContains(page, "You're already signed up")
        self.assertNotContains(page, "Edit course or day")
        self.assertNotContains(page, 'id="evaluation-signup-form"')
        self.semester.signup_deadline = None
        self.semester.save()
        change_assessment_status(self.committee, assessment, "candidates_ready")
        page = self.client.get(reverse("accounts:faculty_evaluation_signup"))
        self.assertContains(page, "Candidates ready")
        self.assertNotContains(page, "Edit course or day")

    def test_legacy_enrollment_can_choose_date_without_creating_another_row(self):
        assessment = Assessment.objects.create(faculty=self.taylor, cycle=self.cycle)
        assessment.teaching_assignments.add(self.assignment)
        edited = self.signup(assessment_id=assessment.pk)
        self.assertEqual(edited.pk, assessment.pk)
        self.assertEqual(edited.preferred_date, self.preferred_date)
        self.assertEqual(list(edited.teaching_assignments.all()), [self.assignment])
        self.assertEqual(Assessment.objects.count(), 1)


class ObservationDeadlineSignupTests(WorkflowFixtures, TestCase):
    def test_the_deadline_day_is_allowed_and_the_next_class_is_not(self):
        from datetime import datetime, time
        from django.utils import timezone
        deadline = self.preferred_date
        self.semester.observation_deadline = timezone.make_aware(datetime.combine(deadline, time(18)))
        self.semester.save(update_fields=["observation_deadline"])
        options = course_signup_options(self.taylor, self.cycle, at=self.now)
        self.assertIn(deadline.isoformat(), options[0]["dates"])
        self.assertNotIn((deadline + timedelta(days=7)).isoformat(), options[0]["dates"])
        saved = enroll(self.owner, self.course.pk, deadline, at=self.now)
        self.assertEqual(saved.preferred_date, deadline)
        with self.assertRaisesMessage(EnrollmentError, "observation deadline"):
            enroll(self.owner, self.course.pk, deadline + timedelta(days=7), at=self.now, assessment_id=saved.pk)

    def test_no_observation_deadline_uses_the_semester_end(self):
        from evaluations.services import last_observation_day
        self.assertIsNone(self.semester.observation_deadline)
        self.assertEqual(last_observation_day(self.semester), self.semester.ends_on)

    def test_calendar_max_date_is_the_deadline_day(self):
        from datetime import datetime, time
        from django.utils import timezone
        self.semester.observation_deadline = timezone.make_aware(datetime.combine(self.preferred_date, time(18)))
        self.semester.save(update_fields=["observation_deadline"])
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_evaluation_signup"))
        self.assertEqual(page.context["signup_calendar"]["max_date"], self.preferred_date.isoformat())
        self.assertContains(page, "Observations close")

    def test_a_slot_after_the_deadline_is_not_offered(self):
        from datetime import datetime, time
        from django.utils import timezone
        from courses.models import SectionMeeting
        from observations.matching import available_options
        SectionMeeting.objects.filter(section=self.jordans.section).update(
            weekday=self.preferred_date.strftime("%A").lower(), start_time=time(15), end_time=time(16),
        )
        self.semester.observation_deadline = timezone.make_aware(
            datetime.combine(self.preferred_date - timedelta(days=1), time(18)),
        )
        self.semester.save(update_fields=["observation_deadline"])
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course, status=Assessment.Status.CANDIDATES_READY,
            availability_options=[{"date": self.preferred_date.isoformat(), "time": "10:00 AM – 11:00 AM"}],
        )
        self.assertEqual(available_options(assessment, self.jordan), [])
