"""Login routing and role-aware dashboards."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from courses.models import TeachingAssignment
from evaluations.models import EvaluationCycle
from evaluations.services import CurrentCycleError, current_cycle_for_faculty

from . import roles
from .decorators import role_required
from .faculty_link import FacultyLinkError, get_faculty_for_user


def _nav(user):
    return [
        (role, url)
        for role, url in roles.DASHBOARD_URLS.items()
        if roles.has_role(user, role)
    ]


def _semester_label(semester):
    """Return a user-facing semester label for provider codes such as 26f."""
    code = (semester.code or "").strip()
    if len(code) == 3 and code[:2].isdigit():
        season = {"f": "Fall", "s": "Spring", "u": "Summer"}.get(code[2].lower())
        if season:
            return f"{season} 20{code[:2]}"
    return code


def _next_action(status):
    return {
        EvaluationCycle.Status.DUE: "Complete evaluation sign-up",
        EvaluationCycle.Status.ACTIVE: "Continue the active evaluation workflow",
        EvaluationCycle.Status.COMPLETE: "No action required",
    }.get(status, "Review evaluation status")


def _faculty_context(user):
    """Return the faculty record and related data used by Faculty pages."""
    faculty = get_faculty_for_user(user)

    teaching_assignments = (
        TeachingAssignment.objects.filter(faculty=faculty)
        .select_related("section__course", "section__semester")
        .prefetch_related("section__meetings")
        .order_by(
            "-section__semester__starts_on",
            "section__course__subject_prefix",
            "section__course__course_number",
            "section__course_id",
            "section__number",
        )
    )
    evaluation_cycles = (
        EvaluationCycle.objects.filter(faculty=faculty)
        .select_related("semester")
        .order_by("-semester__starts_on")
    )

    current_cycle_error = ""
    try:
        current_cycle = current_cycle_for_faculty(faculty)
    except CurrentCycleError as exc:
        current_cycle = None
        current_cycle_error = str(exc)

    name_parts = faculty.display_name.split()
    initials = "".join(part[0] for part in name_parts[:2]).upper() if name_parts else "F"

    profile_teaching_assignments = []
    for assignment in teaching_assignments:
        section = assignment.section
        meetings = list(section.meetings.all())
        profile_teaching_assignments.append(
            {
                "course": f"{section.course.subject_prefix} {section.course.course_number}",
                "course_id": section.course_id,
                "title": section.course.title,
                "section": section.number,
                "section_id": section.section_id,
                "meetings": meetings,
                "semester": _semester_label(section.semester),
                "semester_id": section.semester_id,
                "location": section.location or "Location unknown",
                "modality": section.modality or "Modality unknown",
            }
        )

    profile_evaluation_cycles = [
        {
            "cycle_id": cycle.cycle_id,
            "semester": _semester_label(cycle.semester),
            "status": cycle.status,
            "status_label": cycle.get_status_display(),
            "due_date": cycle.due_date,
            "next_action": _next_action(cycle.status),
        }
        for cycle in evaluation_cycles
    ]

    signup_teaching_assignments = [
        item for item in profile_teaching_assignments
        if current_cycle and item["semester_id"] == current_cycle.semester_id
    ]
    signup_available = bool(
        current_cycle and current_cycle.status != EvaluationCycle.Status.COMPLETE
        and signup_teaching_assignments
    )

    return {
        "faculty": faculty,
        "faculty_initials": initials,
        # Keep the original QuerySets in context for existing dashboard/tests.
        "teaching_assignments": teaching_assignments,
        "evaluation_cycles": evaluation_cycles,
        # Use presentation-friendly data for Figma-aligned Faculty pages.
        "profile_teaching_assignments": profile_teaching_assignments,
        "profile_evaluation_cycles": profile_evaluation_cycles,
        "profile_current_cycle": next(
            (item for item in profile_evaluation_cycles
             if current_cycle and item["cycle_id"] == current_cycle.cycle_id), None
        ),
        "current_cycle_error": current_cycle_error,
        "signup_teaching_assignments": signup_teaching_assignments,
        "signup_available": signup_available,
        "signup_deadline": current_cycle.semester.signup_deadline if current_cycle else None,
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
def faculty_evaluation_signup(request):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return render(
            request,
            "accounts/faculty_unlinked.html",
            {"nav": _nav(request.user)},
            status=403,
        )

    context["signup_submitted"] = False
    context["signup_error"] = ""
    context["selected_course"] = request.POST.get("course", "") if request.method == "POST" else ""
    context["selected_sections"] = request.POST.getlist("sections") if request.method == "POST" else []

    if request.method == "POST":
        selected_sections = context["selected_sections"]
        available = context["signup_teaching_assignments"]
        course_ids = {str(item["course_id"]) for item in available}
        valid_section_ids = {
            str(item["section_id"]) for item in available
            if str(item["course_id"]) == context["selected_course"]
        }
        if not context["signup_available"]:
            context["signup_error"] = context["current_cycle_error"] or (
                "No open evaluation cycle with linked courses is available for the current semester."
            )
        elif not context["selected_course"]:
            context["signup_error"] = "Please select a course before choosing observation sections."
        elif context["selected_course"] not in course_ids:
            context["signup_error"] = "Please select one of your courses in the current semester."
        elif not selected_sections:
            context["signup_error"] = "Please select at least one section for observation."
        elif len(selected_sections) > 3:
            context["signup_error"] = "You may select up to three sections for observation."
        elif len(set(selected_sections)) != len(selected_sections):
            context["signup_error"] = "Select each section only once."
        elif any(section_id not in valid_section_ids for section_id in selected_sections):
            context["signup_error"] = (
                "Choose sections from the selected course that are linked to your account "
                "in the current semester."
            )
        else:
            context["signup_submitted"] = True

    return render(request, "accounts/faculty_evaluation_signup.html", context)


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
