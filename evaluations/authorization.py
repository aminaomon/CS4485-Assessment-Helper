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


def own_faculty_id(user):
    """The faculty record linked to this account, or None (committee-only accounts have none)."""
    if user is None or not user.is_authenticated:
        return None
    try:
        return get_faculty_for_user(user).pk
    except FacultyLinkError:
        return None


def owns_assessment(user, assessment):
    return assessment is not None and own_faculty_id(user) == assessment.faculty_id


def acts_as_committee(user, assessment):
    """Committee rights apply to everyone's evaluation except your own (conflict of interest)."""
    return is_committee(user) and not owns_assessment(user, assessment)


def require_not_own(user, assessment, message="You can't review or act on your own evaluation as a committee member. Another committee member will handle it."):
    if owns_assessment(user, assessment):
        raise WorkflowDenied(message)


def require_workflow_actor(user, assessment):
    """Committee members act by account role, independently of faculty links, except on their own evaluation."""
    if not acts_as_committee(user, assessment):
        require_owner(user, assessment)


COMMITTEE_STATUSES = {"candidates_ready", "needs_ac", "observation_scheduled", "form_pending", "overdue"}
OWNER_STATUSES = {"signature_pending", "complete"}


def require_status_actor(user, assessment, new_status):
    """Committee prepares, schedules and flags overdue work (and resumes it);
    the evaluated faculty member submits the form and signs."""
    require_workflow_actor(user, assessment)
    if new_status in ("candidates_ready", "needs_ac") and not acts_as_committee(user, assessment):
        raise WorkflowDenied("Only the Assessment Committee can prepare or escalate candidates.")
    from .services import ALLOWED_STATUS_TRANSITIONS

    if not isinstance(new_status, str) or new_status not in ALLOWED_STATUS_TRANSITIONS.get(assessment.status, set()):
        return  # The service rejects invalid transitions with a conflict.
    if (new_status in COMMITTEE_STATUSES or assessment.status in ("overdue", "needs_ac")) and not acts_as_committee(user, assessment):
        raise WorkflowDenied("Only the Assessment Committee can make this workflow change.")
    if new_status in OWNER_STATUSES:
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
    if can_audit(user) and not owns_assessment(user, assessment):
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
