"""Create repeatable fictional teaching and evaluation data for the sprint demo."""

import json
from datetime import date
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from courses.importing import import_course_data
from courses.models import Semester
from courses.providers import CourseBookJSONProvider
from evaluations.models import EvaluationCycle
from faculty.models import Faculty


class Command(BaseCommand):
    help = "Seed fictional semesters, courses, co-teaching and evaluation cycles."

    @transaction.atomic
    def handle(self, *args, **options):
        # These are fictional demo windows, not claims about UTD term dates.
        semesters = {}
        for code, start, end in (
            ("26s", date(2026, 1, 12), date(2026, 5, 8)),
            ("26f", date(2026, 8, 24), date(2026, 12, 11)),
        ):
            semester, _ = Semester.objects.get_or_create(
                code=code, defaults={"starts_on": start, "ends_on": end},
            )
            semester.full_clean()
            semesters[code] = semester

        faculty = {}
        for name, rank in (
            ("Taylor Morgan", "Assistant Professor"), ("Jordan Lee", "Associate Professor"),
        ):
            matches = list(Faculty.objects.filter(display_name=name)[:2])
            if len(matches) > 1:
                raise CommandError(f"Ambiguous fictional Faculty record: {name}.")
            faculty[name] = matches[0] if matches else Faculty.objects.create(
                display_name=name, department="Computer Science", school="ECS", rank=rank,
                last_completed_evaluation=None,
            )

        fixture = Path(__file__).resolve().parents[2] / "fixtures" / "mock_coursebook_export.json"
        payload = json.loads(fixture.read_text(encoding="utf-8"))
        co_taught = dict(payload["report_data"][0])
        co_taught.update(section_address="cs3300.003.26f", section="003",
                         class_number="90003", instructors="Taylor Morgan; Jordan Lee")
        payload["report_data"].append(co_taught)
        try:
            result = import_course_data(
                CourseBookJSONProvider(payload), semesters=semesters, faculty_by_name=faculty,
                catalog_ids={"cs.3300.26f": "demo-cs3300", "cs.4400.26s": "demo-cs4400"},
                source_provider="mock_coursebook", timezone_name="America/Chicago",
            )
            for person in faculty.values():
                cycle, _ = EvaluationCycle.objects.get_or_create(
                    faculty=person, semester=semesters["26f"],
                    defaults={"status": EvaluationCycle.Status.SIGNUP_DUE, "due_date": date(2026, 11, 20)},
                )
                cycle.full_clean()
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"Fictional foundation ready: {result.courses} courses, {result.sections} sections, "
            f"{result.teaching_assignments} teaching links, {result.meetings} meetings, 2 cycles."
        ))
        self.stdout.write("Demo windows and due dates are fictional. No external API was contacted.")
