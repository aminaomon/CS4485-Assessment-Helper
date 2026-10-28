"""Acceptance tests for reviewed local CourseBook teaching imports."""

import json
from datetime import date
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.urls import reverse

from accounts.models import FacultyAccountLink
from accounts.roles import FACULTY
from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from evaluations.models import EvaluationCycle
from faculty.models import Faculty


class ReviewedTeachingImportCommandTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.fall = Semester.objects.create(
            code="26f", starts_on=date(2026, 8, 24), ends_on=date(2026, 12, 11),
        )
        cls.spring = Semester.objects.create(
            code="26s", starts_on=date(2026, 1, 12), ends_on=date(2026, 5, 8),
        )
        cls.taylor = Faculty.objects.create(
            display_name="Taylor Morgan", department="Computer Science", rank="Assistant Professor",
        )
        cls.jordan = Faculty.objects.create(
            display_name="Jordan Lee", department="Computer Science", rank="Associate Professor",
        )

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.input_path = self.write_json("export.json", {"report_data": [self.row()]})
        self.catalog_path = self.write_json("catalog.json", {"cs.3300.26f": "cs.3300.26f"})
        self.faculty_path = self.write_json("faculty.json", {
            "Taylor Morgan": self.taylor.pk, "Jordan Lee": self.jordan.pk,
        })

    def write_json(self, filename, value):
        path = self.directory / filename
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def row(self, **changes):
        return {
            "section_address": "cs3300.001.26f", "course_prefix": "cs", "course_number": "3300",
            "section": "001", "term": "26f", "title": "Fictional Software Systems",
            "instructors": "Taylor Morgan", "days": "Tuesday, Thursday",
            "times_12h": "10:00 AM - 11:15 AM", "dept": "Computer Science", "school": "ECS",
            "class_number": "90001", "location": "ECSW 1.315", "modality": "In person",
        } | changes

    def run_import(self, **changes):
        output = StringIO()
        options = {
            "input": str(self.input_path), "term": "26f", "faculty_map": str(self.faculty_path),
            "catalog_map": str(self.catalog_path), "timezone": "America/Chicago", "stdout": output,
        } | changes
        call_command("import_coursebook_teaching", **options)
        return output.getvalue()

    def run_catalog(self):
        call_command(
            "import_coursebook_catalog", input=str(self.input_path), term="26f",
            timezone="America/Chicago", stdout=StringIO(),
        )

    def state(self):
        return {
            model.__name__: list(model.objects.order_by("pk").values())
            for model in (Faculty, Semester, Course, Section, SectionMeeting, TeachingAssignment)
        }

    def test_catalog_then_teaching_import_preserves_catalog_rows_and_keys(self):
        self.run_catalog()
        keys = {model: list(model.objects.values_list("pk", flat=True)) for model in (Course, Section, SectionMeeting)}
        self.assertFalse(TeachingAssignment.objects.exists())

        output = self.run_import()

        self.assertIn("1 courses, 1 sections, 1 teaching assignments, and 2 meetings", output)
        for model, original_keys in keys.items():
            self.assertEqual(list(model.objects.values_list("pk", flat=True)), original_keys)
        self.assertEqual(Course.objects.get().source_provider, "coursebook_json")
        self.assertEqual(Course.objects.get().source_id, "cs.3300.26f")
        assignment = TeachingAssignment.objects.select_related("section").get()
        self.assertEqual(assignment.faculty_id, self.taylor.pk)
        self.assertEqual(assignment.section.semester_id, self.fall.pk)
        self.assertEqual(assignment.section.location, "ECSW 1.315")
        self.assertEqual(Faculty.objects.count(), 2)

    def test_repeated_co_teaching_import_reuses_all_primary_keys(self):
        self.write_json("export.json", {"report_data": [self.row(instructors="Taylor Morgan; Jordan Lee")]})
        self.run_catalog()
        self.run_import()
        keys = {
            model: list(model.objects.order_by("pk").values_list("pk", flat=True))
            for model in (Course, Section, SectionMeeting, TeachingAssignment)
        }

        self.run_import()

        for model, original_keys in keys.items():
            self.assertEqual(list(model.objects.order_by("pk").values_list("pk", flat=True)), original_keys)
        self.assertEqual(set(TeachingAssignment.objects.values_list("faculty_id", flat=True)), {
            self.taylor.pk, self.jordan.pk,
        })

    def test_imported_history_and_meetings_reach_only_the_explicitly_linked_faculty_pages(self):
        self.write_json("export.json", {"report_data": [
            self.row(), self.row(
                term="26s", course_number="4400", section_address="cs4400.001.26s",
                title="Fictional Historical Systems", location="ECSS 2.201",
            ),
        ]})
        self.write_json("catalog.json", {
            "cs.3300.26f": "cs.3300.26f", "cs.4400.26s": "cs.4400.26s",
        })
        self.run_catalog()
        call_command(
            "import_coursebook_catalog", input=str(self.input_path), term="26s",
            timezone="America/Chicago", stdout=StringIO(),
        )
        self.run_import()
        self.run_import(term="26s")

        for username, person in (("import-taylor", self.taylor), ("import-jordan", self.jordan)):
            user = get_user_model().objects.create_user(username=username, password="fictional-Import-pass-42")
            user.groups.add(Group.objects.get(name=FACULTY))
            FacultyAccountLink.objects.create(account=user, faculty=person)
        EvaluationCycle.objects.create(faculty=self.taylor, semester=self.fall)

        with patch("evaluations.services.timezone.localdate", return_value=date(2026, 10, 22)):
            self.assertTrue(self.client.login(username="import-taylor", password="fictional-Import-pass-42"))
            profile = self.client.get(reverse("accounts:faculty_profile"))
            self.assertEqual(profile.status_code, 200)
            for text in (
                "Fictional Software Systems", "Fictional Historical Systems", "ECSW 1.315",
                "ECSS 2.201", "In person", "Tuesday", "Thursday", "10:00 AM", "Spring 2026",
            ):
                self.assertContains(profile, text)
            home = self.client.get(reverse("accounts:faculty_dashboard"))
            self.assertEqual(home.status_code, 200)
            self.assertContains(home, "Taylor Morgan")
            self.assertEqual(home.context["teaching_assignments"].count(), 2)
            self.assertEqual(home.context["profile_current_cycle"]["semester"], "Fall 2026")
            self.assertEqual(len(home.context["signup_teaching_assignments"]), 1)

            self.client.logout()
            self.assertTrue(self.client.login(username="import-jordan", password="fictional-Import-pass-42"))
            for route in ("accounts:faculty_profile", "accounts:faculty_dashboard"):
                response = self.client.get(reverse(route))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Jordan Lee")
                self.assertEqual(response.context["teaching_assignments"].count(), 0)
                for text in ("Taylor Morgan", "Fictional Software Systems", "Fictional Historical Systems", "ECSW 1.315"):
                    self.assertNotContains(response, text)

    def test_only_selected_term_needs_mappings_and_is_imported(self):
        self.write_json("export.json", {"report_data": [
            self.row(), self.row(term="26s", section_address="cs3300.001.26s", instructors="Unmapped Instructor"),
        ]})

        self.run_import(term=" 26F ")

        self.assertEqual(list(Section.objects.values_list("semester_id", flat=True)), [self.fall.pk])
        self.assertEqual(TeachingAssignment.objects.count(), 1)

    def test_dry_run_restores_existing_values_and_does_not_add_teaching_links(self):
        self.run_catalog()
        before = self.state()
        self.write_json("export.json", {"report_data": [self.row(title="Reviewed updated title")]})

        output = self.run_import(dry_run=True)

        self.assertIn("database row changes rolled back", output)
        self.assertEqual(self.state(), before)

    def test_dry_run_leaves_an_empty_catalog_empty(self):
        before = self.state()

        self.run_import(dry_run=True)

        self.assertEqual(self.state(), before)

    def test_missing_faculty_mapping_cannot_guess_existing_display_name(self):
        self.write_json("faculty.json", {})
        before = self.state()
        with self.assertRaisesMessage(CommandError, "missing an instructor"):
            self.run_import()
        self.assertEqual(self.state(), before)

    def test_missing_catalog_mapping_is_rejected_before_writes(self):
        self.write_json("catalog.json", {})
        before = self.state()
        with self.assertRaisesMessage(CommandError, "missing a course"):
            self.run_import()
        self.assertEqual(self.state(), before)

    def test_missing_or_blank_semester_is_rejected(self):
        for term in ("27s", " "):
            with self.subTest(term=term), self.assertRaises(CommandError):
                self.run_import(term=term)
        self.assertFalse(Course.objects.exists())

    def test_invalid_faculty_mapping_values_are_rejected_without_writes(self):
        before = self.state()
        for faculty_id in (True, None, "1", 0, -1, 1.2, [], {}, 10**100, 999999):
            with self.subTest(faculty_id=faculty_id):
                self.write_json("faculty.json", {"Taylor Morgan": faculty_id})
                with self.assertRaises(CommandError):
                    self.run_import()
                self.assertEqual(self.state(), before)

    def test_invalid_catalog_mapping_values_are_rejected_without_writes(self):
        before = self.state()
        for catalog_id in (None, True, 12, [], {}, " "):
            with self.subTest(catalog_id=catalog_id):
                self.write_json("catalog.json", {"cs.3300.26f": catalog_id})
                with self.assertRaises(CommandError):
                    self.run_import()
                self.assertEqual(self.state(), before)

    def test_ambiguous_mapping_names_are_rejected(self):
        for mapping in (
            {"": self.taylor.pk},
            {"Taylor Morgan": self.taylor.pk, " Taylor Morgan ": self.jordan.pk},
        ):
            with self.subTest(mapping=mapping):
                self.write_json("faculty.json", mapping)
                with self.assertRaises(CommandError):
                    self.run_import()
        self.assertFalse(Course.objects.exists())

    def test_duplicate_json_mapping_keys_are_rejected(self):
        self.faculty_path.write_text('{"Taylor Morgan": 1, "Taylor Morgan": 2}', encoding="utf-8")
        with self.assertRaisesMessage(CommandError, "valid Faculty mapping JSON"):
            self.run_import()
        self.assertFalse(Course.objects.exists())

    def test_two_source_names_cannot_map_to_one_co_teacher(self):
        self.write_json("export.json", {"report_data": [self.row(instructors="Taylor Morgan; Jordan Lee")]})
        self.write_json("faculty.json", {"Taylor Morgan": self.taylor.pk, "Jordan Lee": self.taylor.pk})
        before = self.state()
        with self.assertRaises(CommandError):
            self.run_import()
        self.assertEqual(self.state(), before)

    def test_wrong_catalog_mapping_cannot_move_an_existing_catalog_section(self):
        self.run_catalog()
        before = self.state()
        self.write_json("catalog.json", {"cs.3300.26f": "different-catalog-id"})

        with self.assertRaisesMessage(CommandError, "cannot be reassigned"):
            self.run_import()

        self.assertEqual(self.state(), before)

    def test_late_instructor_conflict_rolls_back_new_rows_and_earlier_title_change(self):
        self.run_import()
        before = self.state()
        self.write_json("export.json", {"report_data": [
            self.row(section="000", section_address="cs3300.000.26f", title="Rejected new title"),
            self.row(instructors="Jordan Lee", title="Rejected new title"),
        ]})

        with self.assertRaisesMessage(CommandError, "instructors differ"):
            self.run_import()

        self.assertEqual(self.state(), before)

    def test_known_schedule_requires_reviewed_timezone(self):
        before = self.state()
        with self.assertRaisesMessage(CommandError, "explicit source timezone"):
            self.run_import(timezone=None)
        self.assertEqual(self.state(), before)

    def test_malformed_or_incomplete_export_is_rejected(self):
        payloads = (
            [], {}, {"report_data": None}, {"report_data": [None]},
            {"report_data": [self.row(term=None)]},
            {"report_data": [self.row(instructors=" ")]},
            {"report_data": [self.row(location={"building": "ECS"})]},
            {"report_data": [self.row(course_number=True)]},
            {"report_data": [self.row(section_address=None)]},
        )
        before = self.state()
        for payload in payloads:
            with self.subTest(payload=payload):
                self.write_json("export.json", payload)
                with self.assertRaises(CommandError):
                    self.run_import()
                self.assertEqual(self.state(), before)

    def test_no_requested_term_or_missing_file_is_reported_as_command_error(self):
        self.write_json("export.json", {"report_data": [self.row(term="26s")]})
        with self.assertRaisesMessage(CommandError, "no sections"):
            self.run_import()
        with self.assertRaisesMessage(CommandError, "valid CourseBook export JSON"):
            self.run_import(input=str(self.directory / "missing.json"))

    def test_invalid_mapping_files_are_reported_as_command_errors(self):
        for filename in ("faculty.json", "catalog.json"):
            with self.subTest(filename=filename):
                path = self.directory / filename
                original = path.read_text(encoding="utf-8")
                path.write_text("[]", encoding="utf-8")
                with self.assertRaises(CommandError):
                    self.run_import()
                path.write_text(original, encoding="utf-8")
        self.assertFalse(Course.objects.exists())
