"""Login routing and role-aware dashboards."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import redirect, render

from courses.models import TeachingAssignment
from evaluations.models import EvaluationCycle, EvaluationSignup

from . import roles
from .decorators import role_required
from .faculty_link import FacultyLinkError, get_faculty_for_user
from .workflow import WorkflowDenied, check_signup_allowed, lock_cycle_for_signup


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
            "section__number",
        )
    )
    evaluation_cycles = (
        EvaluationCycle.objects.filter(faculty=faculty)
        .select_related("semester")
        .order_by("-semester__starts_on")
    )

    name_parts = faculty.display_name.split()
    initials = "".join(part[0] for part in name_parts[:2]).upper() if name_parts else "F"

    profile_teaching_assignments = []
    for assignment in teaching_assignments:
        section = assignment.section
        meetings = list(section.meetings.all())
        profile_teaching_assignments.append(
            {
                "course": f"{section.course.subject_prefix} {section.course.course_number}",
                "title": section.course.title,
                "course_id": section.course_id,
                "section": section.number,
                "section_id": section.section_id,
                "meetings": meetings,
                "semester": _semester_label(section.semester),
                "semester_id": section.semester_id,
                "location": section.location or "Location unknown",
                "modality": section.modality or "Modality unknown",
            }
        )

    current_cycle = evaluation_cycles.first()
    profile_evaluation_cycles = [
        {
            "semester": _semester_label(cycle.semester),
            "status": cycle.status,
            "status_label": cycle.get_status_display(),
            "due_date": cycle.due_date,
            **cycle.workflow_details,
        }
        for cycle in evaluation_cycles
    ]
    signup_teaching_assignments = [
        assignment
        for assignment in profile_teaching_assignments
        if current_cycle and assignment["semester_id"] == current_cycle.semester_id
    ]

    return {
        "faculty": faculty,
        "faculty_initials": initials,
        # Keep the original QuerySets in context for existing dashboard/tests.
        "teaching_assignments": teaching_assignments,
        "evaluation_cycles": evaluation_cycles,
        # Use presentation-friendly data for Figma-aligned Faculty pages.
        "profile_teaching_assignments": profile_teaching_assignments,
        "profile_evaluation_cycles": profile_evaluation_cycles,
        "profile_current_cycle": (
            profile_evaluation_cycles[0] if profile_evaluation_cycles else None
        ),
        "current_evaluation_cycle": current_cycle,
        "signup_teaching_assignments": signup_teaching_assignments,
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

    status = 200
    if request.method == "POST":
        selected_sections = context["selected_sections"]
        cycle = context["current_evaluation_cycle"]
        valid_sections = {
            str(item["section_id"]): item
            for item in context["signup_teaching_assignments"]
        }
        denied = None
        if cycle is not None:
            try:
                check_signup_allowed(request.user, cycle)
            except WorkflowDenied as exc:
                denied = str(exc)
        if cycle is None:
            context["signup_error"] = "No current evaluation cycle is available for sign-up."
            status = 403
        elif denied:
            context["signup_error"] = denied
            status = 403
        elif not context["selected_course"]:
            context["signup_error"] = "Please select a course before choosing observation sections."
        elif not selected_sections:
            context["signup_error"] = "Please select at least one section for observation."
        elif len(selected_sections) > 3:
            context["signup_error"] = "You may select up to three sections for observation."
        elif any(section_id not in valid_sections for section_id in selected_sections):
            context["signup_error"] = "One or more selected sections are not available for this faculty account."
        elif any(
            str(valid_sections[section_id]["course_id"]) != context["selected_course"]
            for section_id in selected_sections
        ):
            context["signup_error"] = "Choose sections from the selected course only."
        else:
            try:
                with transaction.atomic():
                    # Re-check under a row lock so a double submit cannot sign up twice.
                    cycle = lock_cycle_for_signup(request.user, cycle.pk)
                    signup, _ = EvaluationSignup.objects.get_or_create(evaluation_cycle=cycle)
                    signup.sections.set([int(section_id) for section_id in selected_sections])
                    cycle.status = EvaluationCycle.Status.SIGNUP_COMPLETE
                    cycle.save(update_fields=["status"])
            except WorkflowDenied as exc:
                context["signup_error"] = str(exc)
                status = 403
            else:
                context["signup_submitted"] = True

    return render(request, "accounts/faculty_evaluation_signup.html", context, status=status)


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
