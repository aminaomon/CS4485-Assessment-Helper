"""Business rules for evaluation enrollment and its initial workflow."""

from dataclasses import dataclass
from datetime import date, datetime, time

from django.db import IntegrityError, transaction
from django.utils import timezone

from courses.models import TeachingAssignment

from .authorization import WorkflowDenied, require_faculty, require_owner, require_status_actor
from .models import Assessment, EvaluationCycle


@dataclass(frozen=True)
class EligibilityDecision:
    allowed: bool
    reason: str
    cycle: EvaluationCycle | None = None


def reference_time(at=None):
    """Use one local, aware instant for both the current term and deadlines.

    A date denotes midnight in the application's timezone. Callers testing an
    exact deadline should supply an aware datetime instead.
    """
    if at is None:
        return timezone.now()
    if isinstance(at, date) and not isinstance(at, datetime):
        return timezone.make_aware(datetime.combine(at, time.min))
    if not isinstance(at, datetime) or timezone.is_naive(at):
        raise ValueError("Use a date or a timezone-aware datetime.")
    return at


def evaluation_eligibility(faculty, *, at=None):
    """The existing current-semester cycle is authoritative for eligibility.

    Both due and active cycles can enroll; rank/history calculations belong
    to cycle generation. The signup deadline is inclusive.
    """
    instant = reference_time(at)
    today = timezone.localdate(instant)
    cycle = (
        EvaluationCycle.objects.filter(
            faculty=faculty,
            semester__starts_on__lte=today,
            semester__ends_on__gte=today,
        )
        .select_related("semester")
        .order_by("-semester__starts_on", "-pk")
        .first()
    )
    if cycle is None:
        return EligibilityDecision(False, "No evaluation cycle is open for the current semester.")
    if cycle.status == EvaluationCycle.Status.COMPLETE:
        return EligibilityDecision(False, "This evaluation cycle is already complete.", cycle)
    if cycle.status not in (EvaluationCycle.Status.DUE, EvaluationCycle.Status.ACTIVE):
        return EligibilityDecision(False, "This evaluation cycle is not open for sign-up.", cycle)
    if cycle.semester.signup_deadline is not None and instant > cycle.semester.signup_deadline:
        return EligibilityDecision(False, "The sign-up deadline for this semester has passed.", cycle)
    return EligibilityDecision(True, "", cycle)


class EnrollmentError(Exception):
    """An input or workflow error that is safe to display on the signup form."""


def positive_id(value, message):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise EnrollmentError(message)
    try:
        parsed = int(value)
    except ValueError:
        raise EnrollmentError(message) from None
    if parsed <= 0 or parsed > 9223372036854775807:
        raise EnrollmentError(message)
    return parsed


def _selected_assignments(faculty, cycle, course_id, section_ids):
    course_id = positive_id(course_id, "Please select a course before choosing observation sections.")
    if not isinstance(section_ids, (list, tuple)) or not section_ids:
        raise EnrollmentError("Please select at least one section for observation.")
    if len(section_ids) > 3:
        raise EnrollmentError("You may select up to three sections for observation.")
    ids = [positive_id(value, "One or more selected sections are not available for this faculty account.")
           for value in section_ids]
    if len(set(ids)) != len(ids):
        raise EnrollmentError("Select each section only once.")
    assignments = list(
        TeachingAssignment.objects.filter(faculty=faculty, section_id__in=ids).select_related("section")
    )
    if len(assignments) != len(ids):
        raise EnrollmentError("One or more selected sections are not available for this faculty account.")
    if any(row.section.course_id != course_id for row in assignments):
        raise EnrollmentError("Selected sections must all belong to the chosen course.")
    if any(row.section.semester_id != cycle.semester_id for row in assignments):
        raise EnrollmentError("Selected sections must belong to the current evaluation semester.")
    return assignments


@transaction.atomic
def enroll(user, course_id, section_ids, *, assessment_id=None, at=None):
    """Create once; an explicit assessment ID edits that same signup.

    Serialize creates on the cycle (including when no assessment exists yet).
    The unique cycle relationship is the final protection against duplicates.
    """
    faculty = require_faculty(user)
    if assessment_id is not None:
        assessment_id = positive_id(assessment_id, "Invalid evaluation signup.")
        if not Assessment.objects.filter(pk=assessment_id, faculty=faculty).exists():
            raise WorkflowDenied("You can only change your own evaluation.")
    decision = evaluation_eligibility(faculty, at=at)
    if not decision.allowed:
        raise EnrollmentError(decision.reason)
    cycle = EvaluationCycle.objects.select_for_update().get(pk=decision.cycle.pk)
    # A lock wait may cross the deadline or another operation may close a cycle.
    decision = evaluation_eligibility(faculty, at=at)
    if not decision.allowed or decision.cycle.pk != cycle.pk:
        raise EnrollmentError(decision.reason or "The evaluation cycle changed. Please reload the form.")
    assignments = _selected_assignments(faculty, cycle, course_id, section_ids)
    if assessment_id is not None:
        assessment = Assessment.objects.select_for_update().filter(pk=assessment_id).first()
        if assessment is None:
            raise WorkflowDenied("You can only change your own evaluation.")
        require_owner(user, assessment)
        if assessment.cycle_id != cycle.pk:
            raise EnrollmentError("This signup does not belong to the current evaluation cycle.")
        if assessment.status != Assessment.Status.SIGNED_UP:
            raise EnrollmentError("Sections can only be edited while the evaluation is signed up.")
    else:
        try:
            with transaction.atomic():
                assessment = Assessment.objects.create(faculty=faculty, cycle=cycle)
        except IntegrityError:
            if Assessment.objects.filter(cycle=cycle).exists():
                raise EnrollmentError("An evaluation signup already exists for this cycle. Open it to edit your sections.") from None
            raise
    assessment.teaching_assignments.set(assignments)
    assessment.save(update_fields=["updated_at"])
    return assessment


class StatusTransitionError(Exception):
    """An invalid or stale workflow change; no database changes are committed."""


ALLOWED_STATUS_TRANSITIONS = {
    Assessment.Status.SIGNED_UP: {Assessment.Status.CANDIDATES_READY, Assessment.Status.CANCELLED},
    Assessment.Status.CANDIDATES_READY: {Assessment.Status.REQUESTED, Assessment.Status.NEEDS_AC},
    Assessment.Status.REQUESTED: {Assessment.Status.OBSERVER_ASSIGNED, Assessment.Status.CANDIDATES_READY},
}


def _lock_assessment(assessment):
    if not isinstance(assessment, Assessment) or assessment.pk is None:
        raise StatusTransitionError("The evaluation was not found.")
    current = Assessment.objects.select_for_update().filter(pk=assessment.pk).first()
    if current is None:
        raise StatusTransitionError("The evaluation was not found.")
    if (current.faculty_id, current.cycle_id) != (assessment.faculty_id, assessment.cycle_id):
        raise StatusTransitionError("An evaluation's faculty and cycle cannot be changed.")
    return current


def _transition_locked(assessment, new_status, *, observer_request=None):
    """Internal writer; callers hold the assessment lock and authorize the actor."""
    if not isinstance(new_status, str) or new_status not in ALLOWED_STATUS_TRANSITIONS.get(assessment.status, set()):
        raise StatusTransitionError(f"Cannot change evaluation status from {assessment.status} to {new_status}.")
    from observations.models import ObserverRequest

    active = ObserverRequest.objects.filter(assessment=assessment, status__in=["pending", "accepted"])
    request_transition = new_status in (Assessment.Status.REQUESTED, Assessment.Status.OBSERVER_ASSIGNED) or assessment.status == Assessment.Status.REQUESTED
    if request_transition:
        if observer_request is None or observer_request.assessment_id != assessment.pk:
            raise StatusTransitionError("Change the observer request to perform this workflow transition.")
        if new_status == Assessment.Status.REQUESTED:
            consistent = observer_request.status == "pending" and active.filter(pk=observer_request.pk).exists()
        elif new_status == Assessment.Status.OBSERVER_ASSIGNED:
            consistent = observer_request.status == "accepted" and active.filter(pk=observer_request.pk).exists()
        else:
            consistent = observer_request.status in ("declined", "cancelled", "expired") and not active.exists()
        if not consistent or active.exclude(pk=observer_request.pk).exists():
            raise StatusTransitionError("The observer request and evaluation states do not agree.")
    elif active.exists():
        raise StatusTransitionError("Resolve the active observer request before changing this evaluation.")
    assessment.status = new_status
    assessment.save(update_fields=["status", "updated_at"])
    return assessment


@transaction.atomic
def change_assessment_status(user, assessment, new_status, *, expected_status=None):
    """Authorize and lock a transition, rejecting stale instances or browser state.

    Request-related states are controlled by observer-request services, so a
    caller cannot mark an observer assigned without an accepted request.
    """
    current = _lock_assessment(assessment)
    require_status_actor(user, current, new_status)
    expected = assessment.status if expected_status is None else expected_status
    if current.status != expected:
        raise StatusTransitionError("The evaluation status changed. Reload before trying again.")
    return _transition_locked(current, new_status)
