"""Import boundary tests using fictional records and explicit identity mappings."""

from datetime import date, time

from django.core.exceptions import ValidationError
from django.test import TestCase

from faculty.models import Faculty

from .importing import CatalogImportResult, ImportResult, import_course_catalog, import_course_data
from .models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from .providers import CourseBookJSONProvider


class ReviewedCourseImportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fall = Semester.objects.create(
            code="26f", starts_on=date(2026, 8, 24), ends_on=date(2026, 12, 11),
        )
        cls.spring = Semester.objects.create(
            code="26s", starts_on=date(2026, 1, 12), ends_on=date(2026, 5, 8),
        )
        cls.taylor = Faculty.objects.create(
            display_name="Taylor Morgan", department="Computer Science",
            school="ECS", rank="Assistant Professor",
        )
        cls.jordan = Faculty.objects.create(
            display_name="Jordan Lee", department="Computer Science",
            school="ECS", rank="Associate Professor",
        )

    def row(self, **changes):
        values = {
            "section_address": "cs3300.001.26f", "course_prefix": "cs",
            "course_number": "3300", "section": "001", "term": "26f",
            "title": "Software Engineering Foundations", "instructors": "Taylor Morgan",
            "school": "ecs", "dept": "computer_science",
            "days": "Tuesday, Thursday", "times_12h": "10:00 AM - 11:15 AM",
        }
        values.update(changes)
        return values

    def import_rows(self, rows, **changes):
        arguments = {
            "semesters": {"26f": self.fall, "26s": self.spring},
            "faculty_by_name": {"Taylor Morgan": self.taylor, "Jordan Lee": self.jordan},
            "catalog_ids": {
                "cs.3300.26f": "reviewed-cs3300", "cs.3300.26s": "reviewed-cs3300",
                "cs.4400.26f": "reviewed-cs4400",
            },
            "source_provider": "fictional_coursebook", "timezone_name": "America/Chicago",
        }
        arguments.update(changes)
        return import_course_data(CourseBookJSONProvider.from_rows(rows), **arguments)

    def import_catalog_rows(self, rows, **changes):
        arguments = {
            "semesters": {"26f": self.fall, "26s": self.spring},
            "source_provider": "coursebook_json", "timezone_name": "America/Chicago",
        }
        arguments.update(changes)
        return import_course_catalog(CourseBookJSONProvider.from_rows(rows), **arguments)

    def accepted_state(self):
        return {
            model.__name__: list(model.objects.order_by(model._meta.pk.name).values())
            for model in (Course, Section, SectionMeeting, TeachingAssignment)
        }

    def assert_no_imported_records(self):
        for model in (Course, Section, SectionMeeting, TeachingAssignment):
            with self.subTest(model=model.__name__):
                self.assertFalse(model.objects.exists())

    def test_repeated_import_reuses_existing_primary_keys(self):
        expected = ImportResult(courses=1, sections=1, teaching_assignments=1, meetings=2)
        self.assertEqual(self.import_rows([self.row()]), expected)
        primary_keys = {
            model.__name__: list(model.objects.values_list("pk", flat=True))
            for model in (Course, Section, SectionMeeting, TeachingAssignment)
        }

        self.assertEqual(self.import_rows([self.row()]), expected)

        for model in (Course, Section, SectionMeeting, TeachingAssignment):
            self.assertEqual(list(model.objects.values_list("pk", flat=True)), primary_keys[model.__name__])

    def test_explicit_catalog_mapping_combines_term_specific_course_ids(self):
        result = self.import_rows([
            self.row(), self.row(term="26s", section_address="cs3300.001.26s"),
        ])

        self.assertEqual(result, ImportResult(1, 2, 2, 4))
        course = Course.objects.get()
        self.assertEqual(course.source_id, "reviewed-cs3300")
        self.assertEqual(set(course.sections.values_list("semester__code", flat=True)), {"26f", "26s"})

    def test_missing_catalog_mapping_does_not_guess_course_identity(self):
        with self.assertRaises(ValidationError):
            self.import_rows([self.row()], catalog_ids={})
        self.assert_no_imported_records()

    def test_unmapped_faculty_does_not_fall_back_to_matching_display_name(self):
        with self.assertRaises(ValidationError):
            self.import_rows([self.row()], faculty_by_name={})
        self.assert_no_imported_records()

    def test_two_source_names_cannot_silently_map_to_one_instructor(self):
        with self.assertRaises(ValidationError):
            self.import_rows(
                [self.row(instructors="Taylor Morgan; Jordan Lee")],
                faculty_by_name={"Taylor Morgan": self.taylor, "Jordan Lee": self.taylor},
            )
        self.assert_no_imported_records()

    def test_co_teaching_retains_both_explicit_faculty_links(self):
        result = self.import_rows([self.row(instructors="Taylor Morgan; Jordan Lee")])

        self.assertEqual(result.teaching_assignments, 2)
        self.assertEqual(
            set(TeachingAssignment.objects.values_list("faculty_id", flat=True)),
            {self.taylor.pk, self.jordan.pk},
        )
        self.assertEqual(Section.objects.count(), 1)

    def test_import_persists_supported_course_and_section_metadata(self):
        self.import_rows([
            self.row(
                class_number="90001", location="ECSW 1.315", modality="In Person",
                activity_type="Lecture", enrollment_status="Open", dept="Computer Science",
            )
        ])

        course = Course.objects.get()
        section = Section.objects.get()
        self.assertEqual(course.department, "Computer Science")
        self.assertEqual(section.class_number, "90001")
        self.assertEqual(section.location, "ECSW 1.315")
        self.assertEqual(section.modality, "In Person")
        self.assertEqual(section.activity_type, "Lecture")
        self.assertEqual(section.enrollment_status, "Open")

    def test_catalog_import_keeps_instructors_unassigned_until_reviewed(self):
        result = self.import_catalog_rows([
            self.row(instructors="Unmapped Realistic Name", class_number="90001")
        ])

        self.assertEqual(result, CatalogImportResult(courses=1, sections=1, meetings=2))
        self.assertFalse(TeachingAssignment.objects.exists())
        self.assertEqual(Section.objects.get().class_number, "90001")

    def test_catalog_import_supports_reviewed_multi_interval_schedules(self):
        result = self.import_catalog_rows([
            self.row(
                days="Friday, Tuesday",
                times_12h="1:00 PM - 3:15 PM; 1:00 PM - 2:15 PM",
            )
        ])

        self.assertEqual(result.meetings, 2)
        self.assertEqual(
            set(SectionMeeting.objects.values_list("weekday", "start_time", "end_time")),
            {("friday", time(13), time(15, 15)), ("tuesday", time(13), time(14, 15))},
        )

    def test_catalog_import_supports_multiple_intervals_on_one_weekday(self):
        result = self.import_catalog_rows([
            self.row(days="Friday", times_12h="2:00 PM - 4:00 PM; 2:00 PM - 4:45 PM")
        ])

        self.assertEqual(result.meetings, 2)
        self.assertEqual(SectionMeeting.objects.filter(weekday="friday").count(), 2)

    def test_duplicate_source_section_is_rejected_before_any_write(self):
        with self.assertRaises(ValidationError):
            self.import_rows([self.row(), self.row(section="002")])
        self.assert_no_imported_records()

    def test_blank_source_section_is_rejected_before_any_write(self):
        with self.assertRaises(ValidationError):
            self.import_rows([self.row(), self.row(section="002", section_address=" ")])
        self.assert_no_imported_records()

    def test_conflicting_metadata_for_one_catalog_id_rejects_whole_batch(self):
        with self.assertRaises(ValidationError):
            self.import_rows([
                self.row(), self.row(section="002", section_address="cs3300.002.26f", title="Conflicting title"),
            ])
        self.assert_no_imported_records()

    def test_section_identity_conflict_rolls_back_prior_writes_and_freshness(self):
        self.import_rows([self.row()])
        before = self.accepted_state()

        with self.assertRaises(ValidationError):
            self.import_rows([
                self.row(
                    course_number="4400", title="Fictional Data Systems",
                    section_address="cs4400.001.26f",
                ),
                self.row(section="999", title="Changed before rejected section"),
            ])

        self.assertEqual(self.accepted_state(), before)

    def test_accepted_section_cannot_be_reassigned_to_another_semester(self):
        self.import_rows([self.row()])
        before = self.accepted_state()

        with self.assertRaises(ValidationError):
            self.import_rows([self.row(term="26s")])

        self.assertEqual(self.accepted_state(), before)

    def test_existing_catalog_relabel_rejects_batch_and_preserves_freshness(self):
        self.import_rows([self.row()])
        before = self.accepted_state()
        catalog_ids = {
            "cs.3300.26f": "reviewed-cs3300", "se.3300.26f": "reviewed-cs3300",
            "cs.4400.26f": "reviewed-cs3300", "cs.5500.26f": "reviewed-cs5500",
        }

        for relabel in ({"course_prefix": "se"}, {"course_number": "4400"}):
            with self.subTest(relabel=relabel):
                with self.assertRaises(ValidationError):
                    self.import_rows([
                        self.row(
                            course_number="5500", title="Fictional New Course",
                            section_address="cs5500.001.26f",
                        ),
                        self.row(**relabel),
                    ], catalog_ids=catalog_ids)

                self.assertEqual(self.accepted_state(), before)

    def test_instructor_replacement_rejects_batch_and_preserves_freshness(self):
        self.import_rows([self.row()])
        before = self.accepted_state()

        with self.assertRaises(ValidationError):
            self.import_rows([
                self.row(
                    section="002", section_address="cs3300.002.26f",
                    title="Rejected refresh title",
                ),
                self.row(instructors="Jordan Lee", title="Rejected refresh title"),
            ])

        self.assertEqual(self.accepted_state(), before)

    def test_existing_section_cannot_add_co_teacher_without_reconciliation(self):
        self.import_rows([self.row()])
        before = self.accepted_state()

        with self.assertRaises(ValidationError):
            self.import_rows([
                self.row(instructors="Taylor Morgan; Jordan Lee"),
            ])

        self.assertEqual(self.accepted_state(), before)

    def test_changed_schedule_rolls_back_an_earlier_valid_new_section(self):
        self.import_rows([self.row()])
        before = self.accepted_state()

        with self.assertRaises(ValidationError):
            self.import_rows([
                self.row(section="002", section_address="cs3300.002.26f"),
                self.row(times_12h="2:00 PM - 3:00 PM"),
            ])

        self.assertEqual(self.accepted_state(), before)

    def test_phase_two_model_validation_failure_rolls_back_the_batch(self):
        with self.assertRaises(ValidationError):
            self.import_rows([
                self.row(), self.row(section="", section_address="cs3300.invalid.26f"),
            ])
        self.assert_no_imported_records()

    def test_rows_absent_from_a_refresh_preserve_previously_accepted_history(self):
        self.import_rows([self.row()])
        original = Section.objects.get()

        self.import_rows([self.row(section="002", section_address="cs3300.002.26f")])

        original.refresh_from_db()
        self.assertEqual(Section.objects.count(), 2)
        self.assertTrue(TeachingAssignment.objects.filter(section=original, faculty=self.taylor).exists())
        self.assertEqual(original.meetings.count(), 2)

    def test_unknown_schedule_creates_no_invented_meetings(self):
        result = self.import_rows([self.row(days="TBA", times_12h="TBA")], timezone_name=None)

        self.assertEqual(result.meetings, 0)
        self.assertEqual(Section.objects.count(), 1)
        self.assertFalse(SectionMeeting.objects.exists())

    def test_tbd_time_range_without_days_is_treated_as_unknown(self):
        result = self.import_catalog_rows([self.row(days="", times_12h="TBD - TBD")], timezone_name=None)

        self.assertEqual(result.meetings, 0)
        self.assertFalse(SectionMeeting.objects.exists())

    def test_known_weekdays_with_unknown_times_preserve_null_times_and_timezone(self):
        result = self.import_rows([self.row(times_12h="")], timezone_name=None)

        self.assertEqual(result.meetings, 2)
        for meeting in SectionMeeting.objects.all():
            self.assertIsNone(meeting.start_time)
            self.assertIsNone(meeting.end_time)
            self.assertIsNone(meeting.timezone)
            self.assertIsNone(meeting.starts_on)
            self.assertIsNone(meeting.ends_on)

    def test_known_times_require_an_explicit_timezone(self):
        with self.assertRaises(ValidationError):
            self.import_rows([self.row()], timezone_name=None)
        self.assert_no_imported_records()

    def test_invalid_schedule_values_reject_the_entire_batch(self):
        cases = (
            {"days": "Tue, Thu"},
            {"days": "", "times_12h": "10:00 AM - 11:15 AM"},
            {"times_12h": "11:15 AM - 10:00 AM"},
            {"times_12h": "not a time"},
        )
        for changes in cases:
            with self.subTest(changes=changes):
                with self.assertRaises(ValidationError):
                    self.import_rows([
                        self.row(section="002", section_address="cs3300.002.26f"),
                        self.row(**changes),
                    ])
                self.assert_no_imported_records()

    def test_invalid_semester_dates_reject_before_writing_import_records(self):
        self.fall.ends_on = self.fall.starts_on
        with self.assertRaises(ValidationError):
            self.import_rows([self.row()])
        self.assert_no_imported_records()

    def test_source_namespace_is_required(self):
        with self.assertRaises(ValidationError):
            self.import_rows([self.row()], source_provider=" ")
        self.assert_no_imported_records()
