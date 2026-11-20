"""Faculty-owned evaluation form and acknowledgment screens from the Figma workflow."""

from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from evaluations.models import Assessment, EvaluationTemplate, ObservationReport, default_rating_labels
from evaluations.presentation import faculty_evaluation_summary
from evaluations.services import StatusTransitionError, change_assessment_status
from evaluations.observation_workflow import acknowledge_observation, ObservationError

from . import roles
from .decorators import role_required
from .faculty_link import FacultyLinkError, get_faculty_for_user


@role_required(roles.FACULTY)
def evaluation_document(request, document):
    if document not in ("form", "review"):
        raise Http404
    try:
        faculty = get_faculty_for_user(request.user)
    except FacultyLinkError:
        return render(request, "accounts/faculty_unlinked.html", status=403)

    summary = faculty_evaluation_summary(faculty)
    assessment = summary.get("assessment")
    context = {
        "faculty": faculty,
        "faculty_initials": "".join(part[0] for part in faculty.display_name.split()[:2]).upper(),
        "faculty_page": document,
        "evaluation_summary": summary,
        "document": document,
        "assessment": assessment,
        "form_error": "",
    }
    if assessment is None:
        if request.method != "GET":
            return HttpResponse("This step is not available in the current workflow.", status=409)
        context["form_error"] = "Complete evaluation sign-up before this step becomes available."
        return render(request, "accounts/evaluation_document.html", context)

    report = ObservationReport.objects.filter(assessment=assessment).first()
    template = EvaluationTemplate.objects.filter(semester=assessment.cycle.semester).first()
    context["observation_report"] = report
    context["rating_labels"] = template.rating_labels if template and template.rating_labels else default_rating_labels()
    expected_status = Assessment.Status.FORM_PENDING if document == "form" else Assessment.Status.SIGNATURE_PENDING
    if request.method != "GET" and assessment.status != expected_status:
        return HttpResponse("This step is not available in the current workflow.", status=409)

    if request.method == "POST" and document == "form" and report is None:
        context["form_error"] = "The confirmed observer must submit and sign their observation report first."
        return render(request, "accounts/evaluation_document.html", context)

    if request.method == "POST" and document == "form":
        strengths = request.POST.get("strengths", "").strip()
        growth = request.POST.get("growth", "").strip()
        additional = request.POST.get("additional", "").strip()
        if not strengths or not growth or not additional:
            context["form_error"] = "Complete all required reflection fields before submitting."
        else:
            assessment.reflection_strengths = strengths
            assessment.reflection_growth = growth
            assessment.reflection_additional = additional
            assessment.save(update_fields=["reflection_strengths", "reflection_growth", "reflection_additional", "updated_at"])
            if request.POST.get("action") == "save_draft":
                messages.success(request, "Draft saved.")
                return redirect("accounts:evaluation_form")
            try:
                change_assessment_status(
                    request.user,
                    assessment,
                    Assessment.Status.SIGNATURE_PENDING,
                    expected_status=Assessment.Status.FORM_PENDING,
                )
            except StatusTransitionError as exc:
                context["form_error"] = str(exc)
            else:
                from .notifications import notify_committee_of_evaluation
                notify_committee_of_evaluation(assessment, stage="reflection-submitted",
                                               message=f"{faculty.display_name} submitted their evaluation reflection.")
                messages.success(request, "Evaluation form submitted.")
                return redirect("accounts:evaluation_review")

    if request.method == "POST" and document == "review":
        if request.POST.get("acknowledge") != "on":
            context["form_error"] = "Confirm that you reviewed the evaluation before acknowledging it."
        else:
            try:
                acknowledge_observation(
                    request.user, assessment, signature=request.POST.get("signature", ""),
                )
            except ObservationError as exc:
                context["form_error"] = str(exc)
            else:
                messages.success(request, "Your signed evaluation is complete.")
                return redirect("accounts:faculty_dashboard")

    return render(request, "accounts/evaluation_document.html", context)
