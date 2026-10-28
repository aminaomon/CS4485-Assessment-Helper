"""Workflow-aware authorization (Trello: Workflow Authorization).

Every workflow action is allowed only when both are true:
1. the signed-in user has the right relationship to the record (for example,
   they own the evaluation cycle through their FacultyAccountLink), and
2. the record is in a workflow state that allows the action.

Views call these checks on the server for every request, then turn a
WorkflowDenied into a 403 response. Hiding a button is never the protection.
See docs/OBSERVER_REQUEST_PERMISSIONS.md for the planned observer-request rules.
"""
from django.core.exceptions import PermissionDenied
from django.db import transaction

from evaluations.models import EvaluationCycle

from .faculty_link import FacultyLinkError, get_faculty_for_user


class WorkflowDenied(PermissionDenied):
    """The user or the current workflow state does not allow this action."""


def require_cycle_owner(user, cycle):
    """Allow only the faculty member the evaluation cycle belongs to."""
    try:
        faculty = get_faculty_for_user(user)
    except FacultyLinkError:
        raise WorkflowDenied("This account is not linked to a faculty record.") from None
    if cycle.faculty_id != faculty.pk:
        raise WorkflowDenied("This evaluation belongs to another faculty member.")
    return faculty


def require_signup_open(cycle):
    """Sign-up is allowed only in states the cycle marks as open for sign-up."""
    if not cycle.workflow_details["allows_signup"]:
        raise WorkflowDenied("Sign-up is not available in the current evaluation status.")


def check_signup_allowed(user, cycle):
    """Raise WorkflowDenied unless `user` may sign up for `cycle` right now."""
    require_cycle_owner(user, cycle)
    require_signup_open(cycle)


def lock_cycle_for_signup(user, cycle_id):
    """Re-read the cycle with a row lock and re-check it before saving.

    Call inside transaction.atomic(). Two submissions at once then cannot both
    pass the state check: the second waits for the first, sees the new status
    and is denied.
    """
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("lock_cycle_for_signup must run inside transaction.atomic().")
    cycle = EvaluationCycle.objects.select_for_update().get(pk=cycle_id)
    check_signup_allowed(user, cycle)
    return cycle
