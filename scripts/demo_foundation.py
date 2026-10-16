"""Explain the seeded foundation and prove import rollback without keeping writes."""

import copy
import json
import os
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.core.exceptions import ValidationError
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

from accounts.models import FacultyAccountLink
from courses.importing import import_course_data
from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from courses.providers import CourseBookJSONProvider
from evaluations.models import EvaluationCycle
from faculty.models import Faculty


MODELS = (Faculty, Semester, Course, Section, SectionMeeting, TeachingAssignment, EvaluationCycle)
PROVIDER = "mock_coursebook"
CATALOG_IDS = {"cs.3300.26f": "demo-cs3300", "cs.4400.26s": "demo-cs4400"}


class DemoError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise DemoError(message)


def snapshot():
    """Keep every domain field in memory; account links contain only foreign keys."""
    state = {
        model._meta.label: list(model.objects.order_by("pk").values_list(
            *(field.attname for field in model._meta.concrete_fields)
        ))
        for model in MODELS
    }
    state["accounts.FacultyAccountLink"] = list(
        FacultyAccountLink.objects.order_by("pk").values_list("account_id", "faculty_id")
    )
    return state


def no_inserts(execute, sql, params, many, context):
    # Rollback does not restore PostgreSQL sequences. Require the existing seed
    # and reject INSERT before execution, including on an incomplete dataset.
    if sql.lstrip().upper().startswith("INSERT"):
        raise DemoError("The fictional seed is incomplete. Run both seed commands first.")
    return execute(sql, params, many, context)


def demonstrate():
    executor = MigrationExecutor(connection)
    pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
    require(not pending, "Migrations are pending. Run python manage.py migrate first.")
    print("1. Migrations: all repository migrations are applied.")
    for model in MODELS:
        print(f"   {model.__name__}: {model.objects.count()}")

    print("\n2. Account ownership uses Hadi's explicit FacultyAccountLink.")
    faculty_by_name = {}
    for username, name in (("demo.faculty", "Taylor Morgan"), ("demo.faculty2", "Jordan Lee")):
        link = FacultyAccountLink.objects.select_related("faculty").filter(
            account__username=username,
        ).first()
        require(link is not None and link.faculty.display_name == name,
                f"Expected fictional link for {username} is missing. Run both seed commands first.")
        faculty_by_name[name] = link.faculty
        print(f"   {username} -> Faculty {link.faculty_id}: {name}")
        offerings = TeachingAssignment.objects.filter(faculty=link.faculty).select_related(
            "section__course", "section__semester",
        ).order_by("section__semester__code", "section__course__course_number", "section__number")
        for assignment in offerings:
            section = assignment.section
            print(f"     {section.course} / section {section.number} / {section.semester.code}")

    co_taught = Section.objects.filter(
        source_provider=PROVIDER, source_id="cs3300.003.26f",
    ).first()
    require(co_taught is not None, "The fictional co-taught section 003 is missing.")
    names = list(co_taught.teaching_assignments.order_by("faculty__display_name").values_list(
        "faculty__display_name", flat=True,
    ))
    require(names == ["Jordan Lee", "Taylor Morgan"], "Section 003's fictional co-teachers differ.")
    print(f"\n3. Co-teaching: section 003 has two teaching links: {', '.join(names)}.")

    semesters = {item.code: item for item in Semester.objects.filter(code__in=("26f", "26s"))}
    require(len(semesters) == 2, "The fictional 26f/26s semesters are missing.")
    payload = json.loads((ROOT / "courses/fixtures/mock_coursebook_export.json").read_text(encoding="utf-8"))
    mappings = dict(semesters=semesters, faculty_by_name=faculty_by_name,
                    catalog_ids=CATALOG_IDS, source_provider=PROVIDER,
                    timezone_name="America/Chicago")
    original = snapshot()
    with connection.execute_wrapper(no_inserts):
        with transaction.atomic():
            result = import_course_data(CourseBookJSONProvider(payload), **mappings)
            require((result.courses, result.sections, result.teaching_assignments, result.meetings)
                    == (2, 3, 3, 6), "The committed fixture returned unexpected batch counts.")
            print("\n4. Aastha's raw fixture replay (temporary transaction):")
            print(f"   {result}")
            print("   These are processed batch counts. The co-taught fourth section is preserved.")
            before_failure = snapshot()

            invalid = copy.deepcopy(payload)
            temporary_title = "Rollback demo: Software Engineering Foundations"
            for row in invalid["report_data"]:
                if row["course_prefix"].lower() == "cs" and row["course_number"] == "3300":
                    row["title"] = temporary_title
                if row["section_address"] == "cs3300.001.26f":
                    row["instructors"] = "Jordan Lee"
            title_updates = []

            def observe_title_update(execute, sql, params, many, context):
                result = execute(sql, params, many, context)
                if (sql.lstrip().startswith(f"UPDATE {connection.ops.quote_name(Course._meta.db_table)}")
                        and temporary_title in (params or ())):
                    title_updates.append(True)
                return result

            try:
                with connection.execute_wrapper(observe_title_update):
                    import_course_data(CourseBookJSONProvider(invalid), **mappings)
            except ValidationError as exc:
                require(exc.messages == ["Existing section instructors differ; reconcile before refresh."],
                        "The invalid batch failed for an unexpected reason.")
                print("\n5. Rejected batch: a temporary title refresh, then an instructor conflict.")
                print(f"   {exc.messages[0]}")
            else:
                raise DemoError("The deliberately conflicting batch was unexpectedly accepted.")
            require(bool(title_updates), "The rejection did not follow a successful temporary title UPDATE.")
            require(snapshot() == before_failure, "The failed batch did not fully restore the model rows.")
            print("   Confirmed a title UPDATE ran before rejection; the entire batch rolled back.")
            print("   All seven domain models and account-link IDs match their pre-failure values.")
            transaction.set_rollback(True)
    require(snapshot() == original, "The outer rollback did not fully restore the original model rows.")
    print("\nPASS: Full before/after snapshots match. No demo writes were kept.")
    print("Semester dates and due dates are fictional. Live scraping is planned, not demonstrated.")


if __name__ == "__main__":
    try:
        demonstrate()
    except DemoError as exc:
        print(f"\nDEMO STOPPED: {exc}", file=sys.stderr)
        sys.exit(1)
