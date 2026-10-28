"""Login routing and role-aware dashboards."""
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.utils import timezone

from courses.models import TeachingAssignment
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import EnrollmentError, course_signup_options, enroll, evaluation_eligibility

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
    context["signup_updated"] = False
    context["signup_error"] = ""
    context["selected_course"] = request.POST.get("course", "") if request.method == "POST" else ""
    context["selected_date"] = request.POST.get("preferred_date", "") if request.method == "POST" else ""

    decision = evaluation_eligibility(context["faculty"])
    context["signup_cycle"] = decision.cycle
    context["signup_deadline"] = decision.cycle.semester.signup_deadline if decision.cycle else None
    context["signup_semester"] = _semester_label(decision.cycle.semester) if decision.cycle else ""
    existing = Assessment.objects.filter(cycle=decision.cycle).first() if decision.cycle else None
    context["signup_courses"] = course_signup_options(context["faculty"], decision.cycle) if decision.cycle else []
    context["signup_eligible"] = decision.allowed
    if not decision.allowed:
        context["signup_error"] = decision.reason
    if existing is not None:
        if existing.status != Assessment.Status.SIGNED_UP:
            context["signup_eligible"] = False
            if request.method == "POST" or request.GET.get("edit") == "1":
                context["signup_error"] = context["signup_error"] or "Your course and day can only be edited while the evaluation is signed up."
        if request.method == "GET":
            context["signup_assessment_id"] = existing.pk
            context["selected_course"] = str(existing.course_id) if existing.course_id else ""
            context["selected_date"] = existing.preferred_date.isoformat() if existing.preferred_date else ""

    if request.method == "POST" and context["signup_eligible"]:
        context["signup_assessment_id"] = request.POST.get("assessment_id", "")
        if request.POST.getlist("sections"):
            context["signup_error"] = "Section selection is no longer used. Choose a course and preferred day."
        else:
            try:
                assessment = enroll(
                    request.user,
                    context["selected_course"],
                    context["selected_date"],
                    assessment_id=context["signup_assessment_id"] or None,
                )
            except EnrollmentError as exc:
                context["signup_error"] = str(exc)
            else:
                context["signup_submitted"] = True
                context["signup_updated"] = bool(context["signup_assessment_id"])
                context["signup_assessment_id"] = assessment.pk
                existing = assessment

    context["signup_assessment"] = existing
    context["signup_can_edit"] = existing is not None and context["signup_eligible"]
    context["signup_editing"] = context["signup_can_edit"] and not context["signup_submitted"] and (
        request.GET.get("edit") == "1" if request.method == "GET" else bool(request.POST.get("assessment_id"))
    )
    context["signup_show_form"] = existing is None or context["signup_editing"]
    today = timezone.localdate()
    context["signup_calendar"] = {
        "today": today.isoformat(),
        "min_date": max(today, decision.cycle.semester.starts_on).isoformat() if decision.cycle else today.isoformat(),
        "max_date": decision.cycle.semester.ends_on.isoformat() if decision.cycle else today.isoformat(),
        "courses": context["signup_courses"],
        "original_course": str(existing.course_id) if existing and existing.course_id else "",
        "original_date": existing.preferred_date.isoformat() if existing and existing.preferred_date else "",
    }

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
