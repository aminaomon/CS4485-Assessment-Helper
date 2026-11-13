"""Protected observer-authored report, downloadable evidence, and missed-observation actions."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts import roles
from accounts.decorators import role_required
from accounts.faculty_link import get_faculty_for_user, FacultyLinkError
from evaluations.authorization import require_owner
from evaluations.deadlines import deadline_state
from evaluations.models import Assessment, EvaluationTemplate, ObservationReport, default_observation_criteria
from evaluations.observation_workflow import confirmed_observation_date, observation_not_yet_held, submit_observation, validate_pdf, ObservationError
from evaluations.services import _lock_assessment, _transition_locked
from observations.models import ObserverRequest


@role_required(roles.FACULTY)
def observer_report(request, assessment_id):
    try:
        faculty = get_faculty_for_user(request.user)
    except FacultyLinkError:
        return render(request, "accounts/faculty_unlinked.html", status=403)
    assessment = get_object_or_404(Assessment.objects.select_related("faculty", "course", "cycle__semester"), pk=assessment_id)
    if not ObserverRequest.objects.filter(assessment=assessment, candidate=faculty, status="accepted").exists():
        raise PermissionDenied("Only the selected observer can view this report.")
    existing = ObservationReport.objects.filter(assessment=assessment).first()
    template = EvaluationTemplate.objects.filter(semester=assessment.cycle.semester).first()
    labels = template.criteria if template else default_observation_criteria()
    maximum = template.maximum_rating if template else 5
    error = ""
    if request.method == "POST":
        if request.POST.get("sign") != "on":
            error = "Confirm that you are signing your observation report."
        else:
            ratings = {label: request.POST.get(f"rating_{index}") for index, label in enumerate(labels)}
            try:
                submit_observation(
                    request.user, assessment, ratings=ratings,
                    comments=request.POST.get("comments"),
                    signature=request.POST.get("signature"),
                    evidence=request.FILES.get("evidence"),
                )
            except ObservationError as exc:
                error = str(exc)
            else:
                messages.success(request, "Your signed observation report was submitted.")
                return redirect("accounts:faculty_my_observations")
    rows = [{"index": index, "label": label} for index, label in enumerate(labels)]
    return render(request, "accounts/observer_report.html", {
        "faculty": faculty,
        "faculty_page": "my_observations",
        "assessment": assessment,
        "criteria": rows,
        "ratings": range(1, maximum + 1),
        "existing_report": existing,
        "can_submit": assessment.status == Assessment.Status.OBSERVATION_SCHEDULED and existing is None and not observation_not_yet_held(assessment),
        "not_yet_held": existing is None and observation_not_yet_held(assessment),
        "observation_date": confirmed_observation_date(assessment),
        "form_deadline": deadline_state(assessment.cycle.semester.feedback_deadline),
        "error": error,
    })


@role_required(roles.FACULTY)
@require_POST
def report_missed(request, assessment_id):
    assessment = get_object_or_404(Assessment, pk=assessment_id)
    require_owner(request.user, assessment)
    reason = request.POST.get("reason", "").strip()
    if not 5 <= len(reason) <= 2000:
        messages.error(request, "Describe why the observation could not occur (5–2000 characters).")
        return redirect("accounts:faculty_observation_requests")
    file = request.FILES.get("issue_document")
    try:
        validate_pdf(file)
    except ObservationError as exc:
        messages.error(request, str(exc))
        return redirect("accounts:faculty_observation_requests")
    with transaction.atomic():
        current = _lock_assessment(assessment)
        missed = current.status in (Assessment.Status.OBSERVER_ASSIGNED, Assessment.Status.OBSERVATION_SCHEDULED)
        issue_only = current.status in (Assessment.Status.FORM_PENDING, Assessment.Status.SIGNATURE_PENDING, Assessment.Status.COMPLETE, Assessment.Status.OVERDUE)
        if not (missed or issue_only):
            messages.error(request, "A confirmed observation is required before reporting an issue.")
            return redirect("accounts:faculty_observation_requests")
        current.observation_missed = current.observation_missed or missed
        current.observation_missed_reason = reason
        if file is not None:
            current.issue_document = file
        current.save(update_fields=["observation_missed", "observation_missed_reason", "issue_document", "updated_at"])
        if missed:
            _transition_locked(current, Assessment.Status.OVERDUE)
        from django.contrib.auth import get_user_model
        from . import roles
        from .notifications import notify_user
        for ac in get_user_model().objects.filter(groups__name=roles.ASSESSMENT_COMMITTEE, is_active=True).distinct():
            notify_user(ac, key=f"observation-issue:{current.pk}:{timezone.now().date()}",
                        title="Observation issue requires review",
                        message=f"{current.faculty.display_name} reported a classroom observation issue.",
                        action_url="/dashboard/committee/cycles/")
    messages.success(request, "Your observation issue was recorded for committee review.")
    return redirect("accounts:faculty_observation_requests")


@role_required(roles.FACULTY, roles.ASSESSMENT_COMMITTEE, roles.ADMINISTRATOR)
def download_observation_document(request, assessment_id, document):
    assessment = get_object_or_404(Assessment, pk=assessment_id)
    if not roles.has_role(request.user, roles.ASSESSMENT_COMMITTEE, roles.ADMINISTRATOR):
        try:
            faculty = get_faculty_for_user(request.user)
        except FacultyLinkError:
            raise PermissionDenied("This account is not linked to a faculty record.") from None
        if assessment.faculty_id != faculty.pk and not ObserverRequest.objects.filter(
            assessment=assessment, candidate=faculty, status="accepted"
        ).exists():
            raise PermissionDenied("This observation document belongs to another faculty member.")
    if document == "report":
        report = ObservationReport.objects.filter(assessment=assessment).first()
        target = report.evidence if report else None
    elif document == "issue":
        target = assessment.issue_document
    else:
        raise Http404
    if not target:
        raise Http404("No document has been uploaded.")
    return FileResponse(target.open("rb"), as_attachment=True, filename="observation-document.pdf", content_type="application/pdf")
