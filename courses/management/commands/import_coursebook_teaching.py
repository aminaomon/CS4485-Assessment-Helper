"""Import local CourseBook teaching records with reviewed identity mappings."""

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from courses.importing import import_course_data
from courses.models import Semester
from courses.providers import CourseBookJSONProvider, SectionBatchProvider
from faculty.models import Faculty


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON object contains a duplicate key.")
        result[key] = value
    return result


def _json_object(path_value, label):
    try:
        payload = json.loads(
            Path(path_value).read_text(encoding="utf-8-sig"),
            object_pairs_hook=_unique_object,
        )
    except (OSError, UnicodeError, ValueError) as exc:
        raise CommandError(f"Could not read a valid {label} JSON file.") from exc
    if not isinstance(payload, dict):
        raise CommandError(f"{label} JSON must be an object.")
    return payload


def _mapping(path_value, label):
    result = {}
    for name, value in _json_object(path_value, label).items():
        normalized = name.strip()
        if not normalized or normalized in result:
            raise CommandError(f"{label} names must be nonempty and distinct after trimming spaces.")
        result[normalized] = value
    return result


def _reviewed_sections(path_value, term):
    payload = _json_object(path_value, "CourseBook export")
    rows = payload.get("report_data")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise CommandError("CourseBook export must contain a report_data list of section objects.")

    required = ("section_address", "course_prefix", "course_number", "section", "title", "instructors")
    optional = (
        "class_number", "days", "times_12h", "times", "location", "instruction_mode",
        "modality", "activity_type", "enrolled_status", "enrollment_status", "school", "dept",
    )
    numeric_fields = {"course_number", "section", "class_number"}
    selected_rows = []
    for index, row in enumerate(rows, start=1):
        row_term = row.get("term")
        if not isinstance(row_term, str) or not row_term.strip():
            raise CommandError(f"CourseBook section row {index} needs an explicit term string.")
        if row_term.strip().lower() != term:
            continue
        for field in required + optional:
            value = row.get(field)
            is_text = isinstance(value, str)
            is_number = field in numeric_fields and type(value) is int
            if field in required and (value is None or (is_text and not value.strip())):
                raise CommandError(f"CourseBook section row {index} needs a nonempty {field}.")
            if value is not None and not (is_text or is_number):
                raise CommandError(f"CourseBook section row {index} has an invalid {field} value.")
        selected_rows.append(row)
    sections = CourseBookJSONProvider.from_rows(selected_rows).get_sections()
    if not sections:
        raise CommandError(f"The export contains no sections for {term!r}.")
    return sections


class Command(BaseCommand):
    help = "Import one local CourseBook term with reviewed Faculty and catalog mappings."

    def add_arguments(self, parser):
        parser.add_argument("--input", required=True, help="Path to a CourseBook-format JSON export.")
        parser.add_argument("--term", required=True, help="Existing reviewed Semester code, for example 26f.")
        parser.add_argument(
            "--faculty-map", required=True,
            help="JSON object mapping exact instructor names to local Faculty integer primary keys.",
        )
        parser.add_argument(
            "--catalog-map", required=True,
            help="JSON object mapping provider course IDs to reviewed coursebook_json catalog IDs.",
        )
        parser.add_argument("--timezone", help="Reviewed IANA timezone, required for known meeting times.")
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Validate the import and roll back database row changes.",
        )

    def handle(self, *args, **options):
        term = options["term"].strip().lower()
        if not term:
            raise CommandError("--term must not be blank.")
        semester = Semester.objects.filter(code=term).first()
        if semester is None:
            raise CommandError(f"No reviewed Semester exists for {term!r}. Verify its dates before importing.")

        sections = _reviewed_sections(options["input"], term)
        catalog_ids = _mapping(options["catalog_map"], "catalog mapping")
        for source_id, catalog_id in catalog_ids.items():
            if not isinstance(catalog_id, str) or not catalog_id.strip():
                raise CommandError("Catalog mapping values must be nonempty catalog ID strings.")
            catalog_ids[source_id] = catalog_id.strip()
        missing_courses = {section.course.source_id for section in sections} - catalog_ids.keys()
        if missing_courses:
            raise CommandError("Catalog mapping is missing a course from the selected term.")

        faculty_ids = _mapping(options["faculty_map"], "Faculty mapping")
        faculty_by_name = {}
        for name, faculty_id in faculty_ids.items():
            if type(faculty_id) is not int or not 0 < faculty_id <= 9223372036854775807:
                raise CommandError("Faculty mapping values must be positive integer Faculty primary keys.")
            faculty = Faculty.objects.filter(pk=faculty_id).first()
            if faculty is None:
                raise CommandError("Faculty mapping references an unknown local Faculty primary key.")
            faculty_by_name[name] = faculty
        missing_names = {
            name for section in sections for name in section.instructor_names
        } - faculty_by_name.keys()
        if missing_names:
            raise CommandError("Faculty mapping is missing an instructor from the selected term.")

        try:
            with transaction.atomic():
                result = import_course_data(
                    SectionBatchProvider(sections),
                    semesters={term: semester},
                    faculty_by_name=faculty_by_name,
                    catalog_ids=catalog_ids,
                    source_provider="coursebook_json",
                    timezone_name=(options["timezone"] or "").strip() or None,
                )
                if options["dry_run"]:
                    transaction.set_rollback(True)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc

        suffix = " (dry run; database row changes rolled back)" if options["dry_run"] else ""
        self.stdout.write(self.style.SUCCESS(
            f"CourseBook teaching import processed {result.courses} courses, {result.sections} sections, "
            f"{result.teaching_assignments} teaching assignments, and {result.meetings} meetings{suffix}."
        ))
