"""Strict academic and timetable eligibility for the Assessment Helper MVP.

We never infer that unknown times imply availability. A candidate must have
signed up in the current semester and have evidence of same-department,
same-level recent teaching, and at least one conflict-free observation slot.
"""
from datetime import date, datetime
import re

from django.utils import timezone

from courses.models import TeachingAssignment
from faculty.models import Faculty
from .eligibility import EligibilityPolicy, assess_observer_eligibility

_RANGE = re.compile(r"^\s*(\d{1,2}:\d{2}\s*[AP]M)\s*[–—-]\s*(\d{1,2}:\d{2}\s*[AP]M)\s*$", re.I)


def _clock(value):
    return datetime.strptime(value.replace(" ", "").upper(), "%I:%M%p").time()


def _proposed_slots(assessment):
    slots = []
    for value in assessment.availability_options or []:
        if not isinstance(value, dict):
            continue
        try:
            day = date.fromisoformat(value["date"])
            match = _RANGE.fullmatch(value["time"])
            if not match:
                continue
            start, end = _clock(match.group(1)), _clock(match.group(2))
            if start < end and assessment.cycle.semester.starts_on <= day <= assessment.cycle.semester.ends_on:
                slots.append((day, start, end, value))
        except (KeyError, TypeError, ValueError):
            continue
    return slots


def available_options(assessment, candidate):
    slots = _proposed_slots(assessment)
    if not slots:
        return []
    assignments = list(
        TeachingAssignment.objects.filter(faculty=candidate, section__semester=assessment.cycle.semester)
        .prefetch_related("section__meetings")
    )
    # Unknown recurring timetables require manual review; never assume free.
    if any(not list(assignment.section.meetings.all()) for assignment in assignments):
        return []
    meetings = [meeting for assignment in assignments for meeting in assignment.section.meetings.all()]
    clear = []
    for day, start, end, slot in slots:
        conflicts = False
        for meeting in meetings:
            if meeting.weekday != day.strftime("%A").lower():
                continue
            if (meeting.starts_on and day < meeting.starts_on) or (meeting.ends_on and day > meeting.ends_on):
                continue
            if meeting.start_time is None or meeting.end_time is None:
                conflicts = True
                break
            if meeting.timezone and meeting.timezone != timezone.get_default_timezone_name():
                # Different clock zones are not treated as comparable by naive-time arithmetic.
                conflicts = True
                break
            if start < meeting.end_time and meeting.start_time < end:
                conflicts = True
                break
        if not conflicts:
            clear.append(slot)
    return clear


def semester_candidates(semester):
    """Active faculty who signed up this semester, the observer pool for every evaluation in it."""
    candidate_ids = Faculty.objects.filter(
        assessments__cycle__semester=semester, account_link__account__is_active=True,
    ).values_list("pk", flat=True).distinct()
    return list(Faculty.objects.filter(pk__in=list(candidate_ids)).order_by("display_name"))


def strict_recommendations(assessment, pool=None):
    """Return up to five matches and the full count, never padded with guesses.

    `pool` is an optional semester_candidates() list for the assessment's semester, so callers
    scoring many evaluations look the pool up once.
    """
    course = assessment.course
    if course is None or not course.department or not assessment.faculty.department or not course.course_level:
        return [], 0
    if pool is None:
        pool = semester_candidates(assessment.cycle.semester)
    candidates = [candidate for candidate in pool if candidate.pk != assessment.faculty_id]
    if not candidates:
        return [], 0
    result = assess_observer_eligibility(
        assessment.faculty, course, candidates,
        as_of=timezone.localdate(), policy=EligibilityPolicy(organization="department"),
    )
    allowed = set(result.eligible_ids)
    matches = []
    for candidate in candidates:
        if candidate.pk in allowed:
            options = available_options(assessment, candidate)
            if options:
                candidate.available_options = options
                matches.append(candidate)
    return matches[:5], len(matches)
