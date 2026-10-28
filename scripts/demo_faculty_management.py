"""Verify the combined Faculty demo without retaining database changes."""

import argparse
from datetime import date, datetime, time
import logging
import os
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import connection, transaction
from django.test import Client
from django.test.utils import setup_test_environment, teardown_test_environment
from django.urls import reverse
from django.utils import timezone

from accounts.models import FacultyAccountLink
from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import current_cycle_for_faculty
from faculty.models import Faculty


class DemoError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise DemoError(message)


def snapshot():
    """Compare complete records locally; do not print credentials or private data."""
    models = (
        Faculty, Semester, Course, Section, SectionMeeting, TeachingAssignment,
        EvaluationCycle, Assessment, FacultyAccountLink, get_user_model(),
    )
    return {model._meta.label: list(model.objects.order_by("pk").values()) for model in models}


def read_only_domain(execute, sql, params, many, context):
    # Sessions use random character keys. A temporary Assessment has an explicit
    # bigint key, so its rollback does not consume a PostgreSQL sequence value.
    # Reject other inserts, including auto-numbered enrollment creates.
    if sql.lstrip().upper().startswith("INSERT"):
        session_insert = '"django_session"' in sql
        explicit_assessment = sql.lstrip().startswith('INSERT INTO "assessment" ') and '"assessment_id"' in sql
        if not session_insert and not explicit_assessment:
            raise DemoError("The demo cannot insert auto-numbered domain records. Run the seed commands first.")
    return execute(sql, params, many, context)


def demonstrate(on_date):
    password = os.environ.get("ASSESSMENT_DEMO_PASSWORD")
    require(password, "Set ASSESSMENT_DEMO_PASSWORD in your ignored local .env, then seed demo users.")
    before = snapshot()
    sessions = list(Session.objects.order_by("pk").values())
    request_logger = logging.getLogger("django.request")
    original_log_level = request_logger.level
    request_logger.setLevel(logging.CRITICAL)
    setup_test_environment()
    try:
        with connection.execute_wrapper(read_only_domain), transaction.atomic():
            clients = {}
            for username in ("demo.faculty", "demo.faculty2", "demo.committee", "demo.unlinked"):
                client = Client(HTTP_HOST="localhost")
                require(client.login(username=username, password=password), f"Cannot sign in as {username}.")
                clients[username] = client
            print("1. Hadi's authentication: all four fictional accounts sign in successfully.")

            first = FacultyAccountLink.objects.select_related("faculty").get(account__username="demo.faculty")
            second = FacultyAccountLink.objects.select_related("faculty").get(account__username="demo.faculty2")
            require(first.faculty.display_name == "Taylor Morgan" and second.faculty.display_name == "Jordan Lee",
                    "The expected fictional account mappings have changed.")
            print("2. Explicit account mapping: demo.faculty -> Taylor Morgan; demo.faculty2 -> Jordan Lee.")

            replay_instant = timezone.make_aware(datetime.combine(on_date, time(12)))
            with patch("evaluations.services.timezone.localdate", return_value=on_date), patch(
                "evaluations.services.timezone.now", return_value=replay_instant,
            ):
                cycle = current_cycle_for_faculty(first.faculty)
                require(cycle is not None, "No current fictional cycle for this date. Use --as-of 2026-10-22 for a labelled replay.")
                require(cycle.status != "complete", "The fictional cycle is already complete; the demo will preserve its state.")
                original_cycle_status = cycle.status
                print(f"3. Current recorded cycle on {on_date}: {cycle.semester.code}, {cycle.get_status_display()}.")
                print("   Status comes from the saved cycle, without guessing rank or evaluation frequency.")

                profile_url = reverse("accounts:faculty_profile")
                own = clients["demo.faculty"].get(profile_url)
                other = clients["demo.faculty2"].get(profile_url)
                require(own.status_code == other.status_code == 200, "Faculty profiles did not load.")
                own_rows = own.context["profile_teaching_assignments"]
                other_rows = other.context["profile_teaching_assignments"]
                own_ids = {row["section_id"] for row in own_rows}
                other_ids = {row["section_id"] for row in other_rows}
                shared = Section.objects.get(source_provider="mock_coursebook", source_id="cs3300.003.26f")
                historical = Section.objects.get(source_provider="mock_coursebook", source_id="cs4400.001.26s")
                require(shared.pk in own_ids & other_ids, "The co-taught section is not visible to both instructors.")
                require(historical.pk in own_ids and historical.pk not in other_ids,
                        "Historical teaching data is not isolated by account.")
                print("4. Amina's profile/history views show the mapped records from PostgreSQL:")
                for row in own_rows:
                    print(f"   Taylor: {row['course']}.{row['section']} / {row['semester']} / {len(row['meetings'])} meetings")
                print("   Both instructors see co-taught section 003; Jordan cannot see Taylor's historical CS 4400.")

                signup_url = reverse("accounts:faculty_evaluation_signup")
                signup = clients["demo.faculty"].get(signup_url)
                current = signup.context["signup_teaching_assignments"]
                require(historical.pk not in {row["section_id"] for row in current}, "History leaked into current sign-up.")
                assessment = Assessment.objects.filter(cycle=cycle).first()
                if assessment is None or signup.context["signup_can_edit"]:
                    require(signup.context["signup_available"], "No open course/day signup is available for this fictional cycle.")
                    choices = [
                        (option["id"], date.fromisoformat(day))
                        for option in signup.context["signup_courses"] for day in option["dates"]
                    ]
                    require(choices, "The current fictional courses have no available meeting days.")
                    EvaluationCycle.objects.select_for_update().get(pk=cycle.pk)
                    if assessment is None:
                        # Exercise the real update endpoint without advancing the
                        # assessment sequence in the user's development database.
                        probe_id = 9223372036854775807
                        while Assessment.objects.filter(pk=probe_id).exists():
                            probe_id -= 1
                        baseline_course, baseline_day = choices[0]
                        assessment = Assessment(
                            pk=probe_id, faculty=first.faculty, cycle=cycle,
                            course_id=baseline_course, preferred_date=baseline_day,
                        )
                        assessment.full_clean()
                        assessment.save(force_insert=True)
                    change = next(
                        (choice for choice in choices if choice != (assessment.course_id, assessment.preferred_date)),
                        None,
                    )
                    require(change is not None, "The demo needs another available course/day to verify an explicit edit.")
                    selected_course, selected_day = change
                    valid = clients["demo.faculty"].post(signup_url, {
                        "course": str(selected_course), "preferred_date": selected_day.isoformat(),
                        "assessment_id": str(assessment.pk),
                    })
                    require(valid.context["signup_submitted"] and valid.context["signup_updated"],
                            "A valid explicit course/day edit was rejected.")
                    assessment.refresh_from_db()
                    require((assessment.course_id, assessment.preferred_date) == change,
                            "The explicit course/day edit was not saved.")
                    print("5. The course/day form saves an explicit signup edit in PostgreSQL; this demo rolls it back.")
                    for label, data in (
                        ("forged legacy section", {"course": str(selected_course), "preferred_date": selected_day.isoformat(), "sections": [str(historical.pk)]}),
                        ("wrong course", {"course": "not-a-course", "preferred_date": selected_day.isoformat()}),
                        ("missing day", {"course": str(selected_course), "preferred_date": ""}),
                    ):
                        response = clients["demo.faculty"].post(signup_url, {
                            **data, "assessment_id": str(assessment.pk),
                        })
                        require(not response.context["signup_submitted"] and response.context["signup_error"],
                                f"Invalid selection accepted: {label}.")
                        print(f"   Sign-up validation rejects {label}.")
                else:
                    require(signup.context["signup_assessment"] == assessment, "The saved signup was not displayed.")
                    print(f"5. Saved evaluation status: {assessment.get_status_display()}; course/day edits stay closed.")
                    print("   Enrollment persistence and edit boundaries are covered by the automated workflow tests.")
                cycle.refresh_from_db()
                require(cycle.status == original_cycle_status, "The signup demo unexpectedly changed the evaluation cycle.")

                for username in ("demo.committee", "demo.unlinked"):
                    response = clients[username].get(profile_url)
                    require(response.status_code == 403, f"{username} unexpectedly accessed the Faculty profile.")
                    print(f"6. Backend denies {username}: HTTP 403.")
                anonymous = Client(HTTP_HOST="localhost").get(profile_url)
                require(anonymous.status_code == 302 and "/accounts/login/" in anonymous.url,
                        "Anonymous access did not require authentication.")
                print("   Anonymous access redirects to sign in.")

            transaction.set_rollback(True)
        require(snapshot() == before, "Database records changed after demo rollback.")
        require(list(Session.objects.order_by("pk").values()) == sessions,
                "Temporary demo sessions were not rolled back.")
        print("\nPASS: database records, account mappings, login timestamps and sessions are unchanged.")
        print("All displayed Faculty records are fictional. No external API was called.")
    finally:
        request_logger.setLevel(original_log_level)
        teardown_test_environment()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, help="Replay cycle selection on a labelled ISO date.")
    args = parser.parse_args()
    print("ASSESSMENT HELPER FACULTY MANAGEMENT DEMO")
    print("Date mode:", f"explicit replay for {args.as_of}" if args.as_of else "current local date")
    try:
        demonstrate(args.as_of or timezone.localdate())
    except DemoError as exc:
        print(f"\nDEMO STOPPED: {exc}", file=sys.stderr)
        sys.exit(1)
