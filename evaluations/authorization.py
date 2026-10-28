"""Backend policy shared by signup and the observer workflow."""

from django.core.exceptions import PermissionDenied

from accounts.faculty_link import FacultyLinkError, get_faculty_for_user
from accounts.roles import ADMINISTRATOR, ASSESSMENT_COMMITTEE, FACULTY, has_role


class WorkflowDenied(PermissionDenied):
    pass


def require_faculty(user):
    if user is None or not user.is_authenticated or not has_role(user, FACULTY):
        raise WorkflowDenied("A signed-in faculty account is required.")
    try:
        return get_faculty_for_user(user)
    except FacultyLinkError:
        raise WorkflowDenied("This account is not linked to a faculty record.") from None


def require_owner(user, assessment):
    faculty = require_faculty(user)
    if assessment.faculty_id != faculty.pk:
        raise WorkflowDenied("You can only change your own evaluation.")
    return faculty


def is_committee(user):
    return user is not None and has_role(user, ASSESSMENT_COMMITTEE)


def require_workflow_actor(user, assessment):
    """Committee members act by account role, independently of faculty links."""
    if not is_committee(user):
        require_owner(user, assessment)


COMMITTEE_STATUSES = {"candidates_ready", "needs_ac", "observation_scheduled", "form_pending", "overdue"}
OWNER_STATUSES = {"signature_pending", "complete"}


def require_status_actor(user, assessment, new_status):
    """Committee prepares, schedules and flags overdue work (and resumes it);
    the evaluated faculty member submits the form and signs."""
    require_workflow_actor(user, assessment)
    if new_status in ("candidates_ready", "needs_ac") and not is_committee(user):
        raise WorkflowDenied("Only the Assessment Committee can prepare or escalate candidates.")
    from .services import ALLOWED_STATUS_TRANSITIONS

    if not isinstance(new_status, str) or new_status not in ALLOWED_STATUS_TRANSITIONS.get(assessment.status, set()):
        return  # The service rejects invalid transitions with a conflict.
    if new_status in COMMITTEE_STATUSES or assessment.status in ("overdue", "needs_ac"):
        if not is_committee(user):
            raise WorkflowDenied("Only the Assessment Committee can make this workflow change.")
    elif new_status in OWNER_STATUSES:
        require_owner(user, assessment)


def can_audit(user):
    return user is not None and has_role(user, ASSESSMENT_COMMITTEE, ADMINISTRATOR)


def require_request_actor(user, row, new_status):
    if new_status == "cancelled":
        require_workflow_actor(user, row.assessment)
    elif new_status in ("accepted", "declined"):
        faculty = require_faculty(user)
        if faculty.pk != row.candidate_id:
            raise WorkflowDenied("Only the requested observer can answer this request.")
    else:
        raise WorkflowDenied("This observer-request action is not permitted.")


def request_read_scope(user, assessment):
    if can_audit(user):
        return "audit", None
    faculty = require_faculty(user)
    if assessment.faculty_id == faculty.pk:
        return "owner", faculty
    return "candidate", faculty


def require_assessment_reader(user, assessment):
    scope, faculty = request_read_scope(user, assessment)
    if scope == "candidate" and not assessment.observer_requests.filter(
        candidate=faculty, status__in=["pending", "accepted"],
    ).exists():
        raise WorkflowDenied("You cannot view this evaluation.")
