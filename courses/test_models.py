from datetime import date, datetime, time, timezone

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from faculty.models import Faculty

from .models import Course, Section, SectionMeeting, Semester, TeachingAssignment


def make_semester(code="26f", **changes):
    fields = dict(code=code, starts_on=date(2026, 8, 17), ends_on=date(2026, 12, 11))
    fields.update(changes)
    return Semester.objects.create(**fields)


def make_course(**changes):
    fields = dict(subject_prefix="CS", course_number="0012A", title="Fictional Data Systems")
    fields.update(changes)
    return Course.objects.create(**fields)


def make_faculty(name):
    return Faculty.objects.create(
        display_name=name, department="Computer Science", rank="Assistant Professor"
    )


class TeachingDataTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.semester = make_semester()
        cls.course = make_course()
        cls.section = Section.objects.create(course=cls.course, semester=cls.semester, number="001")
        cls.taylor = make_faculty("Taylor Morgan")
        cls.jordan = make_faculty("Jordan Lee")

    def assert_database_rejects(self, model, **fields):
        with self.assertRaises(IntegrityError), transaction.atomic():
            model.objects.create(**fields)

    def test_unknown_evaluation_date_keeps_existing_faculty_identity(self):
        self.taylor.refresh_from_db()
        self.assertIsNone(self.taylor.last_completed_evaluation)
        self.assertEqual(Faculty._meta.pk.name, "id")
        self.assertIsInstance(self.taylor.pk, int)

    def test_semester_has_unique_code_and_separate_ordered_dates(self):
        self.assert_database_rejects(
            Semester, code="26f", starts_on=date(2026, 1, 1), ends_on=date(2026, 5, 1)
        )
        for end in (date(2026, 8, 16), date(2026, 8, 17)):
            with self.subTest(end=end):
                self.assert_database_rejects(Semester, code="bad", starts_on=self.semester.starts_on, ends_on=end)
        self.assert_database_rejects(
            Semester, code=" \t ", starts_on=date(2026, 1, 1), ends_on=date(2026, 5, 1)
        )

    def test_course_identifiers_keep_text_and_allow_reviewed_local_records(self):
        second = make_course()
        self.assertEqual(second.course_number, "0012A")
        self.assertNotEqual(second.pk, self.course.pk)
        self.assertIsNone(second.source_provider)
        self.assertIsNone(second.source_id)
        self.assertIsNone(second.course_level)

    def test_source_identity_is_scoped_by_provider_and_entity(self):
        fields = dict(subject_prefix="CS", course_number="3300", title="Fictional Course", source_id="external-1")
        first = Course.objects.create(source_provider="provider-a", **fields)
        Course.objects.create(source_provider="provider-b", **fields)
        self.assert_database_rejects(Course, source_provider="provider-a", **fields)
        Section.objects.create(
            course=first, semester=self.semester, number="002", source_provider="provider-a", source_id="external-1"
        )
        self.assertEqual(Course.objects.filter(source_id="external-1").count(), 2)

    def test_database_rejects_half_source_pairs_and_blank_required_text(self):
        base = dict(subject_prefix="CS", course_number="3300", title="Fictional Course")
        for changes in (
            {"source_provider": "provider-a"}, {"source_id": "id-1"},
            {"source_provider": "", "source_id": ""},
            {"source_provider": "provider-a", "source_id": " \t "},
            {"subject_prefix": " "}, {"course_number": ""}, {"title": "\n\t"},
        ):
            with self.subTest(changes=changes):
                self.assert_database_rejects(Course, **(base | changes))
        for changes in (
            {"source_provider": "provider-a"}, {"source_id": "id-1"},
            {"source_provider": "", "source_id": ""}, {"number": " \t "},
        ):
            with self.subTest(section_changes=changes):
                self.assert_database_rejects(
                    Section, **(dict(course=self.course, semester=self.semester, number="002") | changes)
                )

    def test_clean_normalizes_local_source_blanks_and_rejects_partial_identity(self):
        course = Course(subject_prefix=" CS ", course_number=" 0012A ", title=" Fictional ", source_provider=" ", source_id="")
        course.full_clean()
        self.assertEqual((course.subject_prefix, course.course_number, course.title), ("CS", "0012A", "Fictional"))
        self.assertEqual((course.source_provider, course.source_id), (None, None))
        course.source_provider = "provider-a"
        with self.assertRaises(ValidationError):
            course.full_clean()

    def test_course_level_cannot_be_negative_or_inferred_from_number(self):
        self.assert_database_rejects(
            Course, subject_prefix="CS", course_number="3300", title="Fictional", course_level=-1
        )
        zero = make_course(course_level=0)
        zero.full_clean()
        self.assertEqual(zero.course_level, 0)
        self.assertIsNone(self.course.course_level)

    def test_success_timestamps_and_signup_deadline_require_aware_instants(self):
        for record, field in ((self.course, "source_checked_at"), (self.section, "source_checked_at"), (self.semester, "signup_deadline")):
            with self.subTest(field=field, model=type(record).__name__):
                setattr(record, field, datetime(2026, 10, 15, 12))
                with self.assertRaises(ValidationError):
                    record.full_clean()
                setattr(record, field, datetime(2026, 10, 15, 12, tzinfo=timezone.utc))
                record.full_clean()

    def test_section_uniqueness_uses_course_semester_number_and_source(self):
        self.assert_database_rejects(Section, course=self.course, semester=self.semester, number="001")
        spring = make_semester("26s", starts_on=date(2026, 1, 12), ends_on=date(2026, 5, 8))
        Section.objects.create(course=self.course, semester=spring, number="001")
        Section.objects.create(
            course=self.course, semester=self.semester, number="002", source_provider="mock", source_id="s-1"
        )
        self.assert_database_rejects(
            Section, course=self.course, semester=spring, number="002", source_provider="mock", source_id="s-1"
        )

    def test_co_teaching_uses_two_assignments_but_rejects_duplicate_pair(self):
        first = TeachingAssignment.objects.create(faculty=self.taylor, section=self.section)
        second = TeachingAssignment.objects.create(faculty=self.jordan, section=self.section)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(self.section.teaching_assignments.count(), 2)
        self.assert_database_rejects(TeachingAssignment, faculty=self.taylor, section=self.section)

    def test_referenced_teaching_data_cannot_be_deleted(self):
        TeachingAssignment.objects.create(faculty=self.taylor, section=self.section)
        for record in (self.taylor, self.section, self.course, self.semester):
            with self.subTest(model=type(record).__name__), self.assertRaises(ProtectedError):
                record.delete()

    def test_missing_teaching_parent_is_rejected_by_validation(self):
        assignment = TeachingAssignment(faculty_id=999999, section=self.section)
        with self.assertRaises(ValidationError) as raised:
            assignment.full_clean()
        self.assertIn("faculty", raised.exception.message_dict)


class SectionMeetingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.semester = make_semester()
        cls.section = Section.objects.create(course=make_course(), semester=cls.semester, number="001")

    def meeting(self, **changes):
        fields = dict(
            section=self.section, weekday="tuesday", start_time=time(10), end_time=time(11, 15),
            starts_on=date(2026, 8, 18), ends_on=date(2026, 12, 10), timezone="America/Chicago",
        )
        fields.update(changes)
        return SectionMeeting(**fields)

    def test_each_recurring_day_has_its_own_row(self):
        for day in ("tuesday", "thursday"):
            meeting = self.meeting(weekday=day)
            meeting.full_clean()
            meeting.save()
        self.assertEqual(self.section.meetings.count(), 2)

    def test_unknown_schedule_is_kept_unknown(self):
        meeting = self.meeting(start_time=None, end_time=None, starts_on=None, ends_on=None, timezone=" ")
        meeting.full_clean()
        meeting.save()
        meeting.refresh_from_db()
        self.assertIsNone(meeting.start_time)
        self.assertIsNone(meeting.end_time)
        self.assertIsNone(meeting.timezone)

    def test_database_rejects_half_or_reversed_clock_intervals(self):
        for changes in (
            {"end_time": None}, {"start_time": None}, {"end_time": time(10)}, {"end_time": time(9)},
        ):
            with self.subTest(changes=changes), self.assertRaises(IntegrityError), transaction.atomic():
                self.meeting(**changes).save()

    def test_database_rejects_invalid_weekday_and_reversed_dates(self):
        for changes in ({"weekday": "someday"}, {"ends_on": date(2026, 8, 17)}):
            with self.subTest(changes=changes), self.assertRaises(IntegrityError), transaction.atomic():
                self.meeting(**changes).save()

    def test_known_recurrence_dates_must_fit_the_offering_semester(self):
        for changes in (
            {"starts_on": date(2026, 8, 16)}, {"ends_on": date(2026, 12, 12)},
            {"starts_on": None, "ends_on": date(2026, 12, 12)},
            {"starts_on": date(2026, 8, 16), "ends_on": None},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                self.meeting(**changes).full_clean()
        self.meeting(starts_on=date(2026, 8, 18), ends_on=date(2026, 8, 18)).full_clean()

    def test_timezone_must_be_recognized_when_supplied(self):
        with self.assertRaises(ValidationError) as raised:
            self.meeting(timezone="Unreviewed/Timezone").full_clean()
        self.assertIn("timezone", raised.exception.message_dict)

    def test_aware_clock_values_cannot_replace_the_separate_timezone(self):
        with self.assertRaises(ValidationError):
            self.meeting(start_time=time(10, tzinfo=timezone.utc), end_time=time(11, tzinfo=timezone.utc)).full_clean()

    def test_parent_edits_cannot_leave_existing_meeting_dates_outside_semester(self):
        self.meeting().save()
        self.semester.ends_on = date(2026, 11, 1)
        with self.assertRaises(ValidationError):
            self.semester.full_clean()
        spring = make_semester("26s", starts_on=date(2026, 1, 12), ends_on=date(2026, 5, 8))
        self.section.semester = spring
        with self.assertRaises(ValidationError):
            self.section.full_clean()

    def test_section_with_recurring_meeting_is_protected(self):
        self.meeting().save()
        with self.assertRaises(ProtectedError):
            self.section.delete()
