"""The three faculty-facing semester deadlines and their display state.

Sign-up (``signup_deadline``) is enforced by enrollment. The evaluation form
deadline (``feedback_deadline``) is flagged to observers, observees and the
committee when it passes. The survey deadline (``survey_deadline``) closes
post-completion survey submission.
"""
from datetime import timedelta

from django.utils import timezone

DUE_SOON_DAYS = 3

DEADLINE_FIELDS = (
    ("signup_deadline", "Sign-up"),
    ("feedback_deadline", "Evaluation form"),
    ("survey_deadline", "Survey"),
)


def deadline_state(value, *, at=None):
    """Describe one deadline: none, upcoming, due_soon or passed."""
    if value is None:
        return {"value": None, "state": "none", "passed": False, "due_soon": False}
    instant = at or timezone.now()
    passed = instant > value
    due_soon = not passed and value - instant <= timedelta(days=DUE_SOON_DAYS)
    return {"value": value, "state": "passed" if passed else "due_soon" if due_soon else "upcoming",
            "passed": passed, "due_soon": due_soon}


def semester_deadlines(semester, *, at=None):
    """Ordered rows for templates: label, field, value and state."""
    if semester is None:
        return []
    return [{"field": field, "label": label, **deadline_state(getattr(semester, field), at=at)}
            for field, label in DEADLINE_FIELDS]


def survey_closed(semester, *, at=None):
    return bool(semester and semester.survey_deadline and (at or timezone.now()) > semester.survey_deadline)


def form_deadline_passed(semester, *, at=None):
    return bool(semester and semester.feedback_deadline and (at or timezone.now()) > semester.feedback_deadline)
