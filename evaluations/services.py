"""Read the recorded evaluation cycle for the current calendar semester."""

from django.utils import timezone

from .models import EvaluationCycle


class CurrentCycleError(Exception):
    """Overlapping semester records need review by the Assessment Committee."""


def current_cycle_for_faculty(faculty, *, on_date=None):
    """Return one owned cycle containing the date, without inferring eligibility.

    A past or future cycle cannot stand in for a current cycle. Multiple
    overlapping records are ambiguous and must be corrected explicitly.
    """
    on_date = timezone.localdate() if on_date is None else on_date
    cycles = list(
        EvaluationCycle.objects.filter(
            faculty=faculty,
            semester__starts_on__lte=on_date,
            semester__ends_on__gte=on_date,
        ).select_related("semester").order_by("semester_id")[:2]
    )
    if len(cycles) > 1:
        raise CurrentCycleError(
            "More than one evaluation cycle covers the current date. "
            "Ask the Assessment Committee to review the semester records."
        )
    return cycles[0] if cycles else None
