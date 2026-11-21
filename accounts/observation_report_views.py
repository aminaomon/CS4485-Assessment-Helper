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
from evaluations.models import Assessment, EvaluationTemplate, ObservationReport, default_observation_criteria, default_rating_labels
from evaluations.rating_scale import rating_options
from evaluations.observation_workflow import (
    ObservationError, confirmed_observation_date, demo_unlock_session_key,
    observation_not_yet_held, submit_observation, validate_pdf,
)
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
    rating_labels = template.rating_labels if template and template.rating_labels else default_rating_labels()
    maximum = 5
    error = ""
    demo_key = demo_unlock_session_key(assessment.pk)
    if request.method == "POST" and request.POST.get("demo_unlock") in {"0", "1"}:
        # Demo only. The real form stays closed until the observation date unless this session asks to skip it.
        scheduled = assessment.status == Assessment.Status.OBSERVATION_SCHEDULED and existing is None
        if request.POST.get("demo_unlock") == "1" and scheduled and observation_not_yet_held(assessment):
            request.session[demo_key] = True
            messages.info(request, "Demo: the evaluation form would normally stay locked until the observation date. It is open today so you can continue.")
        else:
            request.session.pop(demo_key, None)
            messages.info(request, "The date lock is back. The form stays closed until the observation date.")
        return redirect("accounts:observer_report", assessment_id)
    demo_unlocked = bool(request.session.get(demo_key))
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
                    skip_date_lock=demo_unlocked,
                )
            except ObservationError as exc:
                error = str(exc)
            else:
                messages.success(request, "Your signed observation report was submitted.")
                return redirect("accounts:faculty_my_observations")
    rows = [{"index": index, "label": label} for index, label in enumerate(labels)]
    held_on = confirmed_observation_date(assessment)
    today = timezone.localdate()
    date_locked = (
        existing is None and assessment.status == Assessment.Status.OBSERVATION_SCHEDULED
        and observation_not_yet_held(assessment, today=today) and not demo_unlocked
    )
    waiting = existing is None and assessment.status == Assessment.Status.OBSERVER_ASSIGNED
    return render(request, "accounts/observer_report.html", {
        "faculty": faculty,
        "faculty_page": "my_observations",
        "assessment": assessment,
        "criteria": rows,
        "ratings": rating_options(maximum, rating_labels),
        "rating_labels": rating_labels,
        "existing_report": existing,
        "can_submit": assessment.status == Assessment.Status.OBSERVATION_SCHEDULED and existing is None and not date_locked,
        "not_yet_held": date_locked,
        "waiting_for_committee": waiting,
        "show_lock": existing is None and (date_locked or waiting or assessment.status != Assessment.Status.OBSERVATION_SCHEDULED),
        "form_opens_on": held_on if date_locked else None,
        "demo_assessment_id": assessment.pk if date_locked else None,
        "demo_unlocked": demo_unlocked and existing is None and assessment.status == Assessment.Status.OBSERVATION_SCHEDULED,
        "days_until_open": (held_on - today).days if date_locked and held_on else None,
        "observation_date": held_on,
        "form_deadline": deadline_state(assessment.cycle.semester.feedback_deadline),
        "error": error,
    })


@role_required(roles.FACULTY)
@require_POST
def report_missed(request, assessment_id):
    """The observee or the confirmed observer reports that the observation did not take place (or another issue)."""
    assessment = get_object_or_404(Assessment.objects.select_related("faculty"), pk=assessment_id)
    try:
        faculty = get_faculty_for_user(request.user)
    except FacultyLinkError:
        raise PermissionDenied("This account is not linked to a faculty record.") from None
    is_owner = assessment.faculty_id == faculty.pk
    is_observer = ObserverRequest.objects.filter(assessment=assessment, candidate=faculty, status="accepted").exists()
    if not (is_owner or is_observer):
        raise PermissionDenied("Only the observee or the confirmed observer can report an observation issue.")
    back = "accounts:faculty_observation_requests" if is_owner else "accounts:faculty_my_observations"
    reason = request.POST.get("reason", "").replace("\x00", "").strip()
    if not 5 <= len(reason) <= 2000:
        messages.error(request, "Describe why the observation could not occur (5–2000 characters).")
        return redirect(back)
    file = request.FILES.get("issue_document")
    try:
        validate_pdf(file)
    except ObservationError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    from evaluations.missed import MissedObservationError, record_observation_issue
    from .alert_views import LIMIT_MESSAGE, alert_throttle, notify_committee_of_alert
    from .models import CommitteeAlert
    with transaction.atomic():
        if alert_throttle(request.user, faculty)[0] == "limited":
            messages.error(request, LIMIT_MESSAGE)
            return redirect(back)
        if CommitteeAlert.objects.filter(assessment=assessment, faculty=faculty, status=CommitteeAlert.Status.OPEN,
                                         message__iexact=reason).exists():
            messages.info(request, "The committee already has this report. They will follow up.")
            return redirect(back)
        try:
            current, missed = record_observation_issue(assessment, reason=reason, document=file)
        except MissedObservationError as exc:
            messages.error(request, str(exc))
            return redirect(back)
        role = "observee" if is_owner else "observer"
        alert = CommitteeAlert.objects.create(
            submitted_by=request.user, faculty=faculty, assessment=current,
            category=CommitteeAlert.Category.OBSERVATION_NOT_HELD if missed else CommitteeAlert.Category.SCHEDULING,
            subject=(f"Observation did not take place (reported by the {role})" if missed
                     else f"Observation issue reported by the {role}"),
            message=reason,
        )
        notify_committee_of_alert(alert)
    if missed:
        messages.success(request, "Recorded: the observation did not take place. The evaluation is now overdue and the committee will arrange next steps.")
    else:
        messages.success(request, "Your observation issue was recorded for committee review.")
    return redirect(back)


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


@role_required(roles.ASSESSMENT_COMMITTEE)
def download_survey_attachment(request, response_id):
    from evaluations.models import SurveyResponse
    record = get_object_or_404(SurveyResponse, pk=response_id)
    if not record.attachment:
        raise Http404("No document has been uploaded.")
    name = record.attachment.name.rsplit("/", 1)[-1]
    return FileResponse(record.attachment.open("rb"), as_attachment=True, filename=name, content_type="application/pdf")
