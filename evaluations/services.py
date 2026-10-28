"""Business rules for evaluation enrollment and its initial workflow."""

from dataclasses import dataclass
from datetime import date, datetime, time

from django.db import IntegrityError, transaction
from django.utils import timezone

from courses.models import TeachingAssignment

from .authorization import WorkflowDenied, require_faculty, require_owner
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
        assessment_id = positive_id(assessment_id, "Invalid evaluation signup.")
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
