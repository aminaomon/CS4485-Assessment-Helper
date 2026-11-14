"""Academic observer eligibility from an explicit pool and saved teaching records.

Callers choose the organization policy and reference date. Results describe
academic eligibility only; schedules, sign-up pool membership and permission
to invite someone require separate checks.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Literal

from courses.models import Course, TeachingAssignment
from faculty.models import Faculty


@dataclass(frozen=True, kw_only=True)
class EligibilityPolicy:
    """An explicit rule choice, independent of sponsor approval or app settings."""

    organization: Literal["school", "department"]
    history_years: int = 2

    def __post_init__(self):
        if self.organization not in ("school", "department"):
            raise ValueError("Choose school or department for the organization policy.")
        if type(self.history_years) is not int or self.history_years < 1:
            raise ValueError("The teaching-history window must be a positive number of calendar years.")


@dataclass(frozen=True)
class CandidateDecision:
    faculty_id: int
    status: Literal["eligible", "ineligible", "review_required"]
    reasons: tuple[str, ...] = ()
    evidence_assignment_ids: tuple[int, ...] = ()
    schedule_status: Literal["not_checked"] = "not_checked"


@dataclass(frozen=True)
class CandidatePoolResult:
    observee_id: int
    course_id: int
    as_of: date
    cutoff: date
    policy: EligibilityPolicy
    decisions: tuple[CandidateDecision, ...]

    @property
    def eligible(self):
        return tuple(row for row in self.decisions if row.status == "eligible")

    @property
    def ineligible(self):
        return tuple(row for row in self.decisions if row.status == "ineligible")

    @property
    def review_required(self):
        return tuple(row for row in self.decisions if row.status == "review_required")

    @property
    def eligible_ids(self):
        return tuple(row.faculty_id for row in self.eligible)


def _organization(value):
    return value.strip().casefold() if isinstance(value, str) else ""


def _known_level(value):
    return type(value) is int and value > 0


def _saved_id(value, model, database):
    if not isinstance(value, model) or value.pk is None or value._state.adding:
        raise ValueError(f"Supply a saved {model.__name__} record.")
    if value._state.db != database:
        raise ValueError("All eligibility records must come from the same database.")
    return value.pk


def _calendar_cutoff(as_of, years):
    if as_of.year <= years:
        raise ValueError("The reference date must allow the complete teaching-history window.")
    try:
        return as_of.replace(year=as_of.year - years)
    except ValueError:
        return as_of.replace(year=as_of.year - years, day=28)


def _target_reasons(observee, course, organization):
    faculty_org = _organization(getattr(observee, organization))
    course_org = _organization(getattr(course, organization))
    reasons = []
    if not faculty_org:
        reasons.append("observee_organization_unknown")
    if not course_org:
        reasons.append("target_organization_unknown")
    if faculty_org and course_org and faculty_org != course_org:
        reasons.append("target_organization_mismatch")
    if not _known_level(course.course_level):
        reasons.append("target_course_level_unknown")
    return faculty_org, tuple(reasons)


def _teaching_decision(candidate_id, assignments, target_org, level, organization, cutoff, as_of):
    evidence = []
    unknown = []
    for assignment in assignments:
        section = assignment.section
        semester = section.semester
        if semester.starts_on > as_of or semester.ends_on < cutoff:
            continue
        course = section.course
        course_org = _organization(getattr(course, organization))
        known_level = _known_level(course.course_level)
        if (course_org and course_org != target_org) or (known_level and course.course_level != level):
            continue
        if not course_org:
            unknown.append("teaching_organization_unknown")
        if not known_level:
            unknown.append("teaching_course_level_unknown")
        if course_org and known_level:
            evidence.append(assignment.pk)
    if evidence:
        return CandidateDecision(candidate_id, "eligible", evidence_assignment_ids=tuple(evidence))
    if unknown:
        return CandidateDecision(candidate_id, "review_required", tuple(dict.fromkeys(unknown)))
    if not assignments:
        return CandidateDecision(candidate_id, "review_required", ("teaching_history_unknown",))
    return CandidateDecision(candidate_id, "ineligible", ("no_recent_relevant_teaching",))


def load_eligibility_records(observee_ids, candidate_ids, course_ids, *, database=None):
    """Faculty, courses and teaching history for many eligibility checks, in three queries."""
    faculty_ids = list(dict.fromkeys([*observee_ids, *candidate_ids]))
    faculty = Faculty.objects.using(database).in_bulk(faculty_ids)
    courses = Course.objects.using(database).in_bulk(course_ids)
    history = defaultdict(list)
    if candidate_ids:
        assignments = (
            TeachingAssignment.objects.using(database)
            .filter(faculty_id__in=list(dict.fromkeys(candidate_ids)))
            .select_related("section__course", "section__semester")
            .order_by("assignment_id")
        )
        for assignment in assignments:
            history[assignment.faculty_id].append(assignment)
    return faculty, courses, history


def assess_observer_eligibility(
    observee: Faculty,
    course: Course,
    candidates: Iterable[Faculty],
    *,
    as_of: date,
    policy: EligibilityPolicy,
    records=None,
) -> CandidatePoolResult:
    """Return the complete academic result for the supplied candidate pool.

    The selected course, observee, candidate and qualifying teaching course
    must share a known organization under the chosen policy. Course levels
    must match saved positive integers exactly. A teaching term qualifies if
    it overlaps the inclusive calendar-year window ending on ``as_of``.
    February 29 moves to February 28 when the cutoff year is not a leap year.

    Saved database values take precedence over caller-side edits. Missing
    metadata needs review; a proven qualifying assignment can resolve other
    incomplete history. No assignment rows means the history is unknown.
    Repeated candidates produce one result in the original input order.
    This function neither selects five people nor changes workflow records.
    """
    if type(as_of) is not date:
        raise ValueError("Supply an explicit reference date without a time component.")
    if not isinstance(policy, EligibilityPolicy):
        raise ValueError("Supply an explicit EligibilityPolicy.")
    cutoff = _calendar_cutoff(as_of, policy.history_years)
    database = observee._state.db if isinstance(observee, Faculty) else None
    observee_id = _saved_id(observee, Faculty, database)
    course_id = _saved_id(course, Course, database)
    candidate_ids = list(dict.fromkeys(_saved_id(row, Faculty, database) for row in candidates))

    if records is None:
        faculty, courses, history = load_eligibility_records([observee_id], candidate_ids, [course_id], database=database)
    else:
        faculty, courses, history = records
    if any(pk not in faculty for pk in [observee_id, *candidate_ids]):
        raise ValueError("An eligibility faculty record no longer exists.")
    selected_course = courses.get(course_id)
    if selected_course is None:
        raise ValueError("The selected eligibility course no longer exists.")

    target_org, target_reasons = _target_reasons(faculty[observee_id], selected_course, policy.organization)
    decisions = []
    for candidate_id in candidate_ids:
        candidate_org = _organization(getattr(faculty[candidate_id], policy.organization))
        if candidate_id == observee_id:
            decision = CandidateDecision(candidate_id, "ineligible", ("self_observation",))
        elif target_reasons:
            decision = CandidateDecision(candidate_id, "review_required", target_reasons)
        elif not candidate_org:
            decision = CandidateDecision(candidate_id, "review_required", ("candidate_organization_unknown",))
        elif candidate_org != target_org:
            decision = CandidateDecision(candidate_id, "ineligible", ("organization_mismatch",))
        else:
            decision = _teaching_decision(
                candidate_id, history[candidate_id], target_org, selected_course.course_level,
                policy.organization, cutoff, as_of,
            )
        decisions.append(decision)
    return CandidatePoolResult(observee_id, course_id, as_of, cutoff, policy, tuple(decisions))
