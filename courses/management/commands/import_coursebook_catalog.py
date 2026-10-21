"""Load a reviewed local CourseBook JSON export without creating Faculty rows."""

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from courses.importing import import_course_catalog
from courses.models import Semester
from courses.providers import CourseBookJSONProvider


class Command(BaseCommand):
    help = "Import a local CourseBook JSON export into courses, sections, and meetings."

    def add_arguments(self, parser):
        parser.add_argument("--input", required=True, help="Path to a CourseBook-format JSON export.")
        parser.add_argument("--term", required=True, help="Reviewed Semester code to import, for example 26f.")
        parser.add_argument(
            "--timezone", default="America/Chicago",
            help="IANA timezone for known meeting times (default: America/Chicago).",
        )
        parser.add_argument(
            "--dry-run", action="store_true",
            help="Validate and report the import, then roll back all writes.",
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
        try:
            provider = CourseBookJSONProvider(options["input"])
            sections = provider.get_sections(term=term)
        except (OSError, ValueError) as exc:
            raise CommandError("Could not read a valid CourseBook JSON export.") from exc
        if not sections:
            raise CommandError(f"The export contains no sections for {term!r}.")

        class TermProvider:
            def get_sections(self, **kwargs):
                return sections

        try:
            with transaction.atomic():
                result = import_course_catalog(
                    TermProvider(), semesters={term: semester}, source_provider="coursebook_json",
                    timezone_name=options["timezone"].strip() or None,
                )
                if options["dry_run"]:
                    transaction.set_rollback(True)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc

        suffix = " (dry run; all writes rolled back)" if options["dry_run"] else ""
        self.stdout.write(self.style.SUCCESS(
            f"CourseBook catalog import processed {result.courses} courses, {result.sections} sections, "
            f"and {result.meetings} meetings{suffix}."
        ))
