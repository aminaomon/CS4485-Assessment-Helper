"""Figma-aligned faculty record pages backed by the existing demo database."""

from django.contrib import messages
from django.shortcuts import redirect, render

from evaluations.models import Assessment, EvaluationCycle
from observations.models import ObserverRequest

from . import roles
from .decorators import role_required
from .faculty_link import FacultyLinkError
from .views import _faculty_context


def _survey_state(request):
    return set(request.session.get("faculty_demo_surveys", []))


def _handle_survey_post(request, valid_keys, redirect_name):
    if request.method != "POST":
        return None
    key = request.POST.get("survey_key", "")
    if key not in valid_keys:
        messages.error(request, "That survey is not available for this record.")
        return redirect(redirect_name)
    completed = _survey_state(request)
    completed.add(key)
    request.session["faculty_demo_surveys"] = sorted(completed)
    request.session.modified = True
    messages.success(request, "Survey Submitted! Thank you for your feedback.")
    return redirect(redirect_name)


def _base_context(request, page):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return None
    context["faculty_page"] = page
    context["survey_yes_no_partial"] = ["Yes", "No", "Partially"]
    return context


@role_required(roles.FACULTY)
def faculty_my_evaluations(request):
    context = _base_context(request, "my_evaluations")
    if context is None:
        return render(request, "accounts/faculty_unlinked.html", status=403)

    faculty = context["faculty"]
    cycles = list(
        EvaluationCycle.objects.filter(faculty=faculty)
        .select_related("semester")
        .prefetch_related("assessment__course")
        .order_by("-semester__starts_on", "-pk")
    )
    records = []
    valid_keys = set()
    completed_surveys = _survey_state(request)
    for cycle in cycles:
        assessment = getattr(cycle, "assessment", None)
        is_complete = cycle.status == EvaluationCycle.Status.COMPLETE or (
            assessment is not None and assessment.status == Assessment.Status.COMPLETE
        )
        key = f"observee-{cycle.pk}"
        if is_complete:
            valid_keys.add(key)
        records.append({
            "key": key,
            "semester": str(cycle.semester),
            "course": assessment.course if assessment else None,
            "complete": is_complete,
            "survey_completed": key in completed_surveys,
            "assessment": assessment,
            "due_date": cycle.due_date,
        })

    response = _handle_survey_post(request, valid_keys, "accounts:faculty_my_evaluations")
    if response:
        return response
    context["records"] = records
    return render(request, "accounts/faculty_my_evaluations.html", context)


@role_required(roles.FACULTY)
def faculty_my_observations(request):
    context = _base_context(request, "my_observations")
    if context is None:
        return render(request, "accounts/faculty_unlinked.html", status=403)

    faculty = context["faculty"]
    invitations = list(
        ObserverRequest.objects.filter(candidate=faculty)
        .select_related(
            "assessment__faculty",
            "assessment__course",
            "assessment__cycle__semester",
        )
        .order_by("-sent_at", "-pk")
    )
    records = []
    valid_keys = set()
    completed_surveys = _survey_state(request)
    for invitation in invitations:
        assessment = invitation.assessment
        is_complete = assessment.status == Assessment.Status.COMPLETE
        key = f"observer-{invitation.pk}"
        if is_complete:
            valid_keys.add(key)
        records.append({
            "key": key,
            "invitation": invitation,
            "assessment": assessment,
            "complete": is_complete,
            "survey_completed": key in completed_surveys,
        })

    response = _handle_survey_post(request, valid_keys, "accounts:faculty_my_observations")
    if response:
        return response
    context["records"] = records
    return render(request, "accounts/faculty_my_observations.html", context)
