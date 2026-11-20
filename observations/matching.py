"""Strict academic and timetable eligibility for the Assessment Helper MVP.

We never infer that unknown times imply availability. A candidate must have
signed up in the current semester and have evidence of same-department,
same-level recent teaching, and at least one conflict-free observation slot.
"""
from collections import defaultdict
from datetime import date, datetime
import re

from django.utils import timezone

from courses.models import TeachingAssignment
from faculty.models import Faculty
from .eligibility import EligibilityPolicy, assess_observer_eligibility, load_eligibility_records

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


def _load_timetables(semester, faculty_ids):
    """{faculty id: meetings} for one semester. None means a section has no saved meeting times."""
    grouped = defaultdict(list)
    unknown = set()
    if not faculty_ids:
        return {}
    assignments = TeachingAssignment.objects.filter(
        faculty_id__in=faculty_ids, section__semester=semester,
    ).prefetch_related("section__meetings")
    for assignment in assignments:
        meetings = list(assignment.section.meetings.all())
        if not meetings:
            unknown.add(assignment.faculty_id)
        else:
            grouped[assignment.faculty_id].extend(meetings)
    return {faculty_id: None if faculty_id in unknown else grouped.get(faculty_id, [])
            for faculty_id in set(grouped) | unknown}


class MatchCache:
    """One eligibility and timetable load, shared by every row on a committee page."""

    def __init__(self, faculty, courses, history, timetables, pool):
        self.faculty = faculty
        self.courses = courses
        self.history = history
        self.timetables = timetables
        self.pool = pool

    @classmethod
    def build(cls, semester, assessments, pool, extra_faculty_ids=()):
        candidate_ids = list(dict.fromkeys([person.pk for person in pool] + list(extra_faculty_ids)))
        observee_ids = [assessment.faculty_id for assessment in assessments if assessment.faculty_id]
        course_ids = [assessment.course_id for assessment in assessments if assessment.course_id]
        faculty, courses, history = load_eligibility_records(
            observee_ids, candidate_ids, course_ids, database=semester._state.db,
        )
        return cls(faculty, courses, history, _load_timetables(semester, candidate_ids), pool)

    def records(self):
        return self.faculty, self.courses, self.history

    def meetings_for(self, faculty_id):
        # A faculty member with no teaching row this semester has an empty timetable, not an unknown one.
        return self.timetables.get(faculty_id, [])


def available_options(assessment, candidate, *, meetings=None, meetings_loaded=False):
    slots = _proposed_slots(assessment)
    if not slots:
        return []
    if not meetings_loaded:
        assignments = list(
            TeachingAssignment.objects.filter(faculty=candidate, section__semester=assessment.cycle.semester)
            .prefetch_related("section__meetings")
        )
        # Unknown recurring timetables require manual review; never assume free.
        if any(not list(assignment.section.meetings.all()) for assignment in assignments):
            return []
        meetings = [meeting for assignment in assignments for meeting in assignment.section.meetings.all()]
    elif meetings is None:
        return []
    from evaluations.services import last_observation_day
    limit = last_observation_day(assessment.cycle.semester)
    clear = []
    for day, start, end, slot in slots:
        if day > limit:
            continue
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


def strict_recommendations(assessment, pool=None, *, cache=None):
    """Return up to five matches and the full count, never padded with guesses.

    `pool` is an optional semester_candidates() list for the assessment's semester, so callers
    scoring many evaluations look the pool up once. `cache` reuses one eligibility and timetable load.
    """
    course = assessment.course
    if course is None or not course.department or not assessment.faculty.department or not course.course_level:
        return [], 0
    if pool is None:
        pool = cache.pool if cache is not None and cache.pool is not None else semester_candidates(assessment.cycle.semester)
    candidates = [candidate for candidate in pool if candidate.pk != assessment.faculty_id]
    if not candidates:
        return [], 0
    result = assess_observer_eligibility(
        assessment.faculty, course, candidates,
        as_of=timezone.localdate(), policy=EligibilityPolicy(organization="department"),
        records=cache.records() if cache is not None else None,
    )
    allowed = set(result.eligible_ids)
    matches = []
    for candidate in candidates:
        if candidate.pk in allowed:
            if cache is None:
                options = available_options(assessment, candidate)
            else:
                options = available_options(assessment, candidate, meetings=cache.meetings_for(candidate.pk), meetings_loaded=True)
            if options:
                candidate.available_options = options
                matches.append(candidate)
    return matches[:5], len(matches)
