"""Rank-aware cycle planning based on calendar-year anniversaries.

Assistant Professors are evaluated each calendar year; Associate/Full Professors
every two. A missing history makes the faculty member due. Existing cycles are
preserved, and a given faculty/semester combination is never duplicated.
"""
from datetime import date

from django.db import transaction
from django.utils import timezone

from courses.models import Semester
from faculty.models import Faculty
from .models import EvaluationCycle


def frequency_years(faculty):
    rank = (faculty.rank or "").strip().casefold()
    if "associate" in rank or "full" in rank or rank in ("professor", "prof"):
        return 2
    return 1


def next_due_date(faculty):
    last = faculty.last_completed_evaluation
    if last is None:
        return None
    year = last.year + frequency_years(faculty)
    try:
        return last.replace(year=year)
    except ValueError:  # February 29
        return date(year, 2, 28)


def due_state(faculty, semester):
    """Return ('due'|'overdue'|'not_due', anniversary).

    An overdue previous cycle remains overdue even if a new term starts.
    """
    anniversary = next_due_date(faculty)
    if anniversary is not None and anniversary > semester.ends_on:
        return "not_due", anniversary
    if anniversary is not None and anniversary < semester.starts_on:
        return "overdue", anniversary
    return "due", anniversary


@transaction.atomic
def sync_cycles(semester):
    created = 0
    for faculty in Faculty.objects.all().order_by("pk"):
        state, anniversary = due_state(faculty, semester)
        if state == "not_due":
            continue
        cycle, was_created = EvaluationCycle.objects.get_or_create(
            faculty=faculty, semester=semester,
            defaults={"due_date": anniversary or semester.ends_on, "status": EvaluationCycle.Status.DUE},
        )
        if was_created:
            from accounts.notifications import notify_cycle_started
            notify_cycle_started(cycle)
        created += int(was_created)
    return created
