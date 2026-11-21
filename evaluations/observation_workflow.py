"""Signed observer reports with an auditable end-to-end completion path."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as date_format

from .authorization import WorkflowDenied, require_faculty, require_owner
from .models import Assessment, EvaluationTemplate, ObservationReport, default_observation_criteria, default_rating_labels
from .services import _lock_assessment, _transition_locked


class ObservationError(ValueError):
    pass


def _template(assessment):
    template = EvaluationTemplate.objects.filter(semester=assessment.cycle.semester).first()
    # The scale is locked at 5 even if an older row still says something else.
    if template:
        return template.criteria, 5, template.rating_labels or default_rating_labels()
    return default_observation_criteria(), 5, default_rating_labels()


def validate_pdf(upload):
    if upload is None:
        return None
    if upload.size > 10 * 1024 * 1024 or not upload.name.lower().endswith(".pdf"):
        raise ObservationError("Upload a PDF document no larger than 10 MB.")
    header = upload.read(5)
    upload.seek(0)
    if header != b"%PDF-":
        raise ObservationError("The uploaded file is not a valid PDF.")
    return upload


def confirmed_observation_date(assessment):
    """The date of the observee's proposed time that the confirmed observer accepted (None if unknown)."""
    from datetime import date

    request = assessment.observer_requests.filter(status="accepted").only("selected_option").first()
    option = request.selected_option if request else None
    try:
        return date.fromisoformat(str(option["date"])) if isinstance(option, dict) and option.get("date") else None
    except ValueError:
        return None


def observation_not_yet_held(assessment, *, today=None):
    """True while the confirmed observation date is still in the future (the form attests it took place)."""
    held_on = confirmed_observation_date(assessment)
    return held_on is not None and held_on > (today or timezone.localdate())


def demo_unlock_session_key(assessment_id):
    return f"demo_unlock_observation_{assessment_id}"


@transaction.atomic
def submit_observation(user, assessment, *, ratings, comments, signature, evidence=None, skip_date_lock=False):
    faculty = require_faculty(user)
    current = _lock_assessment(assessment)
    if current.status != Assessment.Status.OBSERVATION_SCHEDULED:
        raise ObservationError("An observation report can only be submitted after scheduling.")
    confirmed = current.observer_requests.filter(candidate=faculty, status="accepted").exists()
    if not confirmed:
        raise WorkflowDenied("Only the confirmed observer can submit this evaluation.")
    if ObservationReport.objects.filter(assessment=current).exists():
        raise ObservationError("An observation report was already submitted.")
    if observation_not_yet_held(current) and not skip_date_lock:
        raise ObservationError(
            f"The observation is scheduled for {date_format(confirmed_observation_date(current), 'F j, Y')}. "
            "Submit the evaluation form on or after that date.")
    labels, maximum, _rating_words = _template(current)
    try:
        values = {label: int(ratings[label]) for label in labels}
    except (TypeError, ValueError, KeyError):
        raise ObservationError("Rate every evaluation criterion.") from None
    if any(not 1 <= value <= maximum for value in values.values()):
        raise ObservationError("Every rating must be within the approved scale.")
    comments = (comments or "").strip()
    if not comments or len(comments) > 10000:
        raise ObservationError("Enter observation notes (up to 10,000 characters).")
    if (signature or "").strip().casefold() != faculty.display_name.strip().casefold():
        raise ObservationError("Sign the evaluation using your full faculty profile name.")
    evidence = validate_pdf(evidence)
    report = ObservationReport.objects.create(
        assessment=current, observer=faculty, ratings=values, comments=comments,
        observer_signature=faculty.display_name, observer_signed_at=timezone.now(), evidence=evidence,
    )
    _transition_locked(current, Assessment.Status.FORM_PENDING)
    from accounts.notifications import notify_committee_of_evaluation, notify_observee
    notify_observee(current, stage="observer-report-submitted",
                    message="Your observer submitted the signed classroom evaluation. Please review and complete your reflection.",
                    action_url=reverse("accounts:evaluation_form"))
    notify_committee_of_evaluation(current, stage="observer-report-submitted",
                                   message=f"{faculty.display_name} submitted the signed evaluation form for {current.faculty.display_name}. It is ready to view.")
    return report


@transaction.atomic
def acknowledge_observation(user, assessment, *, signature):
    faculty = require_owner(user, assessment)
    current = _lock_assessment(assessment)
    if current.status != Assessment.Status.SIGNATURE_PENDING:
        raise ObservationError("The evaluation is not ready for acknowledgment.")
    report = ObservationReport.objects.select_for_update().filter(assessment=current).first()
    if report is None or not report.observer_signed_at:
        raise ObservationError("The observer must submit and sign their evaluation first.")
    if (signature or "").strip().casefold() != faculty.display_name.strip().casefold():
        raise ObservationError("Sign the evaluation using your full faculty profile name.")
    # Authenticated acknowledgment records occurrence, not agreement with ratings.
    if report.observee_signed_at is not None:
        raise ObservationError("You already acknowledged this evaluation.")
    report.observee_signature = faculty.display_name
    report.observee_signed_at = timezone.now()
    report.save(update_fields=["observee_signature", "observee_signed_at"])
    current.acknowledged_at = report.observee_signed_at
    current.save(update_fields=["acknowledged_at", "updated_at"])
    # Status permissions are enforced at the view entry point and by require_owner.
    _transition_locked(current, Assessment.Status.COMPLETE)
    cycle = current.cycle
    cycle.status = "complete"
    cycle.save(update_fields=["status"])
    faculty.last_completed_evaluation = timezone.localdate()
    faculty.save(update_fields=["last_completed_evaluation"])
    from accounts.notifications import notify_committee_of_evaluation, notify_observee, notify_observer, survey_due_suffix
    due = survey_due_suffix(cycle.semester)
    notify_committee_of_evaluation(current, stage="acknowledged",
                                   message=f"{faculty.display_name} reviewed and signed their evaluation. The completed evaluation form is ready to view.")
    notify_observee(current, stage="complete-survey",
                    message=f"Your evaluation is complete. Please submit the post-observation survey.{due}",
                    action_url=reverse("accounts:faculty_my_evaluations"))
    notify_observer(report.observer, current, stage="complete-survey",
                    message=f"The evaluation you observed is complete. Please submit your post-observation survey.{due}",
                    action_url=reverse("accounts:faculty_my_observations"))
    return report
