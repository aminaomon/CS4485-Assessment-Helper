"""Import one reviewed Nebula term through the existing course-data boundary."""

from __future__ import annotations

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from courses.importing import import_course_data
from courses.models import Semester
from courses.providers import NebulaAPIError, NebulaCourseDataProvider, SectionBatchProvider
from faculty.models import Faculty


def _json_object(path_value: str, label: str) -> dict[str, object]:
    path = Path(path_value)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CommandError(f"Could not read {label} JSON file: {path}") from exc
    if not isinstance(value, dict):
        raise CommandError(f"{label} JSON must be an object.")
    return value


class Command(BaseCommand):
    help = "Import one reviewed Nebula term using explicit local identity mappings."

    def add_arguments(self, parser):
        parser.add_argument("--term", required=True, help="Nebula term code, for example 26f.")
        parser.add_argument(
            "--catalog-map", required=True,
            help="JSON object mapping Nebula CourseRecord.source_id to reviewed catalog IDs.",
        )
        parser.add_argument(
            "--faculty-map", required=True,
            help="JSON object mapping exact Nebula instructor names to local Faculty primary keys.",
        )
        parser.add_argument(
            "--timezone", default="America/Chicago",
            help="IANA timezone for known meeting times (default: America/Chicago).",
        )
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Validate and report the batch, then roll back all database writes.",
        )

    def handle(self, *args, **options):
        term = options["term"].strip().lower()
        if not term:
            raise CommandError("--term must not be blank.")

        semester = Semester.objects.filter(code=term).first()
        if semester is None:
            raise CommandError(
                f"No reviewed Semester exists for {term!r}. Create and verify its dates before importing."
            )

        catalog_ids = {
            str(key).strip(): str(value).strip()
            for key, value in _json_object(options["catalog_map"], "catalog mapping").items()
            if str(key).strip() and str(value).strip()
        }
        faculty_ids = _json_object(options["faculty_map"], "faculty mapping")
        faculty_by_name = {}
        for name, faculty_id in faculty_ids.items():
            source_name = str(name).strip()
            if not source_name:
                raise CommandError("Faculty mapping names must not be blank.")
            faculty = Faculty.objects.filter(pk=faculty_id).first()
            if faculty is None:
                raise CommandError(f"Faculty mapping references an unknown local Faculty ID for {source_name!r}.")
            faculty_by_name[source_name] = faculty

        try:
            live_provider = NebulaCourseDataProvider.from_environment()
            sections = live_provider.get_sections(term=term)
        except NebulaAPIError as exc:
            raise CommandError(str(exc)) from exc
        if not sections:
            raise CommandError(
                "Nebula returned no sections for this term. Recheck the term, configured section path, and Swagger contract."
            )

        try:
            with transaction.atomic():
                result = import_course_data(
                    SectionBatchProvider(sections),
                    semesters={term: semester},
                    faculty_by_name=faculty_by_name,
                    catalog_ids=catalog_ids,
                    source_provider="nebula",
                    timezone_name=options["timezone"].strip() or None,
                )
                if options["dry_run"]:
                    transaction.set_rollback(True)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc

        suffix = " (dry run; all writes rolled back)" if options["dry_run"] else ""
        self.stdout.write(self.style.SUCCESS(
            f"Nebula import processed {result.courses} courses, {result.sections} sections, "
            f"{result.teaching_assignments} teaching assignments, and {result.meetings} meetings{suffix}."
        ))
