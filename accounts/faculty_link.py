"""Resolve the logged-in account to its own Faculty record.

Only the explicit FacultyAccountLink row is used. There is deliberately no
fallback by username, email or display name: a missing link is an error, never
a guess that could expose another faculty member's data.
"""
from .models import FacultyAccountLink


class FacultyLinkError(Exception):
    """The account cannot be mapped to exactly one Faculty record."""


class FacultyLinkMissing(FacultyLinkError):
    pass


def get_faculty_for_user(user):
    if not user.is_authenticated or not user.is_active:
        raise FacultyLinkMissing("Account is not signed in or is inactive.")
    try:
        link = FacultyAccountLink.objects.select_related("faculty").get(account=user)
    except FacultyAccountLink.DoesNotExist:
        raise FacultyLinkMissing(
            f"Account {user.get_username()!r} is not linked to a Faculty record."
        ) from None
    return link.faculty
