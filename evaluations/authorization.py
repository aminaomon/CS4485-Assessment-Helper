"""Backend policy shared by signup and the observer workflow."""

from django.core.exceptions import PermissionDenied

from accounts.faculty_link import FacultyLinkError, get_faculty_for_user
from accounts.roles import FACULTY, has_role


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
