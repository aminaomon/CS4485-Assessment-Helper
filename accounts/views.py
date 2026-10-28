"""Login routing and role-aware dashboards."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render

from courses.models import TeachingAssignment
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import EnrollmentError, enroll, evaluation_eligibility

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
                "course_id": section.course_id,
                "title": section.course.title,
                "section": section.number,
                "section_id": section.section_id,
                "meetings": meetings,
                "semester": _semester_label(section.semester),
                "location": section.location or "Location unknown",
                "modality": section.modality or "Modality unknown",
            }
        )

    profile_evaluation_cycles = [
        {
            "semester": _semester_label(cycle.semester),
            "status": cycle.status,
            "status_label": cycle.get_status_display(),
            "due_date": cycle.due_date,
            "next_action": _next_action(cycle.status),
        }
        for cycle in evaluation_cycles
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

    decision = evaluation_eligibility(context["faculty"])
    context["signup_eligible"] = decision.allowed
    if not decision.allowed:
        context["signup_error"] = decision.reason
    else:
        current_section_ids = {
            assignment.section_id for assignment in context["teaching_assignments"]
            if assignment.section.semester_id == decision.cycle.semester_id
        }
        context["profile_teaching_assignments"] = [
            item for item in context["profile_teaching_assignments"]
            if item["section_id"] in current_section_ids
        ]
        existing = Assessment.objects.filter(cycle=decision.cycle).first()
        if existing is not None:
            if existing.status != Assessment.Status.SIGNED_UP:
                context["signup_error"] = "Sections can only be edited while the evaluation is signed up."
                context["signup_eligible"] = False
            elif request.method == "GET":
                selections = list(existing.teaching_assignments.select_related("section"))
                context["signup_assessment_id"] = existing.pk
                context["selected_sections"] = [str(row.section_id) for row in selections]
                context["selected_course"] = str(selections[0].section.course_id) if selections else ""

    if request.method == "POST" and context["signup_eligible"]:
        context["signup_assessment_id"] = request.POST.get("assessment_id", "")
        selected_sections = context["selected_sections"]
        valid_section_ids = {
            str(item["section_id"])
            for item in context["profile_teaching_assignments"]
        }
        if not context["selected_course"]:
            context["signup_error"] = "Please select a course before choosing observation sections."
        elif not selected_sections:
            context["signup_error"] = "Please select at least one section for observation."
        elif len(selected_sections) > 3:
            context["signup_error"] = "You may select up to three sections for observation."
        elif any(section_id not in valid_section_ids for section_id in selected_sections):
            context["signup_error"] = "One or more selected sections are not available for this faculty account."
        else:
            try:
                assessment = enroll(
                    request.user,
                    context["selected_course"],
                    selected_sections,
                    assessment_id=context["signup_assessment_id"] or None,
                )
            except EnrollmentError as exc:
                context["signup_error"] = str(exc)
            else:
                context["signup_submitted"] = True
                context["signup_assessment_id"] = assessment.pk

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
