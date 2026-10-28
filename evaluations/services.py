"""Business rules for evaluation enrollment and its initial workflow."""

from dataclasses import dataclass
from datetime import date, datetime, time

from django.utils import timezone

from .models import EvaluationCycle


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
