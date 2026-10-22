"""Login routing and role-aware dashboards."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from courses.models import TeachingAssignment
from evaluations.models import EvaluationCycle

from . import roles
from .decorators import role_required
from .faculty_link import FacultyLinkError, get_faculty_for_user


def _nav(user):
    return [
        (role, url)
        for role, url in roles.DASHBOARD_URLS.items()
        if roles.has_role(user, role)
    ]


def _faculty_context(user):
    """Return the faculty record and related data used by Faculty pages."""
    faculty = get_faculty_for_user(user)
    return {
        "faculty": faculty,
        "teaching_assignments": (
            TeachingAssignment.objects.filter(faculty=faculty)
            .select_related("section__course", "section__semester")
            .prefetch_related("section__meetings")
            .order_by(
                "-section__semester__starts_on",
                "section__course__subject_prefix",
                "section__course__course_number",
                "section__number",
            )
        ),
        "evaluation_cycles": (
            EvaluationCycle.objects.filter(faculty=faculty)
            .select_related("semester")
            .order_by("-semester__starts_on")
        ),
        "nav": _nav(user),
    }


@login_required
def dashboard(request):
    """Send a signed-in user to the dashboard for their highest role."""
    for role, url in roles.DASHBOARD_URLS.items():
        if roles.has_role(request.user, role):
            return redirect(url)
    raise PermissionDenied("This account has no Assessment Helper role.")


@role_required(roles.FACULTY)
def faculty_dashboard(request):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return render(
            request,
            "accounts/faculty_unlinked.html",
            {"nav": _nav(request.user)},
            status=403,
        )
    return render(request, "accounts/faculty_dashboard.html", context)


@role_required(roles.FACULTY)
def faculty_profile(request):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return render(
            request,
            "accounts/faculty_unlinked.html",
            {"nav": _nav(request.user)},
            status=403,
        )
    return render(request, "accounts/faculty_profile.html", context)


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_dashboard(request):
    return render(
        request, "accounts/committee_dashboard.html", {"nav": _nav(request.user)}
    )


@role_required(roles.ADMINISTRATOR)
def admin_dashboard(request):
    return render(
        request, "accounts/admin_dashboard.html", {"nav": _nav(request.user)}
    )
