"""Application roles, stored as Django Groups (ER Figure A3: Role/AccountRole)."""

FACULTY = "Faculty"
ASSESSMENT_COMMITTEE = "Assessment Committee"
ADMINISTRATOR = "Administrator"

ALL_ROLES = (FACULTY, ASSESSMENT_COMMITTEE, ADMINISTRATOR)

# Highest-privilege first: a user with several roles lands on the first match.
DASHBOARD_URLS = {
    ADMINISTRATOR: "accounts:admin_dashboard",
    ASSESSMENT_COMMITTEE: "accounts:committee_dashboard",
    FACULTY: "accounts:faculty_dashboard",
}


def user_roles(user):
    """Set of application role names the user holds."""
    if not user.is_authenticated or not user.is_active:
        return set()
    cached = getattr(user, "_app_roles", None)
    if cached is None:
        cached = set(
            user.groups.filter(name__in=ALL_ROLES).values_list("name", flat=True)
        )
        if user.is_superuser:
            cached.add(ADMINISTRATOR)
        user._app_roles = cached
    return cached


def has_role(user, *roles):
    return bool(user_roles(user) & set(roles))
