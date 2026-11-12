"""Business rules for evaluation enrollment and its initial workflow."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from courses.models import TeachingAssignment

from .authorization import WorkflowDenied, require_faculty, require_owner, require_status_actor
from .models import Assessment, EvaluationCycle, ObservationReport


@dataclass(frozen=True)
class EligibilityDecision:
    allowed: bool
    reason: str
    cycle: EvaluationCycle | None = None


def reference_time(at=None):
    """Use one local, aware instant for both the current term and deadlines.

    A date denotes midnight in the application's timezone. Callers testing an
    exact deadline should supply an aware datetime instead.
    """
    if at is None:
        return timezone.now()
    if isinstance(at, date) and not isinstance(at, datetime):
        return timezone.make_aware(datetime.combine(at, time.min))
    if not isinstance(at, datetime) or timezone.is_naive(at):
        raise ValueError("Use a date or a timezone-aware datetime.")
    return at


def evaluation_eligibility(faculty, *, at=None):
    """The existing current-semester cycle is authoritative for eligibility.

    Both due and active cycles can enroll and the signup deadline is inclusive.
    History rule: a faculty member whose last completed evaluation falls on or
    after the semester start, or within EVALUATION_MIN_INTERVAL_DAYS (default
    365) before it, is not yet due and cannot sign up.
    """
    instant = reference_time(at)
    today = timezone.localdate(instant)
    cycle = (
        EvaluationCycle.objects.filter(
            faculty=faculty,
            semester__starts_on__lte=today,
            semester__ends_on__gte=today,
        )
        .select_related("semester")
        .order_by("-semester__starts_on", "-pk")
        .first()
    )
    if cycle is None:
        return EligibilityDecision(False, "No evaluation cycle is open for the current semester.")
    if cycle.status == EvaluationCycle.Status.COMPLETE:
        return EligibilityDecision(False, "This evaluation cycle is already complete.", cycle)
    if cycle.status not in (EvaluationCycle.Status.DUE, EvaluationCycle.Status.ACTIVE):
        return EligibilityDecision(False, "This evaluation cycle is not open for sign-up.", cycle)
    last = faculty.last_completed_evaluation
    from .cycles import next_due_date
    due = next_due_date(faculty)
    if due is not None and due > cycle.semester.ends_on:
        return EligibilityDecision(False, f"You are not yet due; your next evaluation is due in {due:%B %Y}.", cycle)
    if cycle.semester.signup_deadline is not None and instant > cycle.semester.signup_deadline:
        return EligibilityDecision(False, "The sign-up deadline for this semester has passed.", cycle)
    return EligibilityDecision(True, "", cycle)


SIGNUP_DUE_SOON_DAYS = 3


def signup_deadline_state(cycle, *, at=None):
    """Deadline state for reminders and committee reporting.

    Returns one of: none (no cycle/deadline), closed (cycle complete),
    signed_up, upcoming, due_soon (within SIGNUP_DUE_SOON_DAYS), overdue
    (deadline passed without a signup; the committee must follow up).
    """
    if cycle is None:
        return "none"
    if cycle.status == EvaluationCycle.Status.COMPLETE:
        return "closed"
    if Assessment.objects.filter(cycle=cycle).exists():
        return "signed_up"
    deadline = cycle.semester.signup_deadline
    if deadline is None:
        return "none"
    instant = reference_time(at)
    if instant > deadline:
        return "overdue"
    if deadline - instant <= timedelta(days=getattr(settings, "SIGNUP_DUE_SOON_DAYS", SIGNUP_DUE_SOON_DAYS)):
        return "due_soon"
    return "upcoming"


class EnrollmentError(Exception):
    """An input or workflow error that is safe to display on the signup form."""


def positive_id(value, message):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise EnrollmentError(message)
    try:
        parsed = int(value)
    except ValueError:
        raise EnrollmentError(message) from None
    if parsed <= 0 or parsed > 9223372036854775807:
        raise EnrollmentError(message)
    return parsed


def course_signup_options(faculty, cycle, *, at=None):
    """Owned current-term courses and upcoming dates from their recurring meetings."""
    today = timezone.localdate(reference_time(at))
    assignments = (
        TeachingAssignment.objects.filter(faculty=faculty, section__semester=cycle.semester)
        .select_related("section__course")
        .prefetch_related("section__meetings")
        .order_by("section__course__subject_prefix", "section__course__course_number", "section__course_id")
    )
    courses = {}
    weekdays = {name: index for index, name in enumerate(
        ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
    )}
    for assignment in assignments:
        course = assignment.section.course
        option = courses.setdefault(course.pk, {
            "id": course.pk, "label": str(course), "title": course.title, "dates": set(), "meetings": {},
        })
        for meeting in assignment.section.meetings.all():
            first = max(today, cycle.semester.starts_on, meeting.starts_on or cycle.semester.starts_on)
            last = min(cycle.semester.ends_on, meeting.ends_on or cycle.semester.ends_on)
            first += timedelta(days=(weekdays[meeting.weekday] - first.weekday()) % 7)
            while first <= last:
                key = first.isoformat()
                option["dates"].add(key)
                details = {
                    "time": f"{meeting.start_time.strftime('%I:%M %p').lstrip('0')}–{meeting.end_time.strftime('%I:%M %p').lstrip('0')}" if meeting.start_time and meeting.end_time else "Time to be confirmed",
                    "location": assignment.section.location or "Location to be confirmed",
                    "timezone": meeting.timezone or "",
                }
                previews = option["meetings"].setdefault(key, [])
                if details not in previews:
                    previews.append(details)
                first += timedelta(days=7)
    return [{**option, "dates": sorted(option["dates"])} for option in courses.values()]


def _selected_course_date(faculty, cycle, course_id, preferred_date, *, at=None):
    course_id = positive_id(course_id, "Please select a course for observation.")
    options = course_signup_options(faculty, cycle, at=at)
    selected = next((option for option in options if option["id"] == course_id), None)
    if selected is None:
        raise EnrollmentError("This course is not available for your current evaluation semester.")
    if isinstance(preferred_date, str):
        try:
            if len(preferred_date) != 10:
                raise ValueError
            preferred_date = date.fromisoformat(preferred_date)
        except ValueError:
            raise EnrollmentError("Please choose a valid preferred day from the calendar.") from None
    if not isinstance(preferred_date, date) or isinstance(preferred_date, datetime):
        raise EnrollmentError("Please choose a preferred day from the calendar.")
    if preferred_date < timezone.localdate(reference_time(at)):
        raise EnrollmentError("Choose today or a future observation day.")
    if not cycle.semester.starts_on <= preferred_date <= cycle.semester.ends_on:
        raise EnrollmentError("Choose an observation day within the current evaluation semester.")
    if preferred_date.isoformat() not in selected["dates"]:
        raise EnrollmentError("Choose a highlighted day when your selected course meets.")
    return course_id, preferred_date


@transaction.atomic
def enroll(user, course_id, preferred_date, *, assessment_id=None, at=None):
    """Create once; an explicit assessment ID edits that same signup.

    Serialize creates on the cycle (including when no assessment exists yet).
    The unique cycle relationship is the final protection against duplicates.
    """
    faculty = require_faculty(user)
    if assessment_id is not None:
        assessment_id = positive_id(assessment_id, "Invalid evaluation signup.")
        if not Assessment.objects.filter(pk=assessment_id, faculty=faculty).exists():
            raise WorkflowDenied("You can only change your own evaluation.")
    decision = evaluation_eligibility(faculty, at=at)
    if not decision.allowed:
        raise EnrollmentError(decision.reason)
    cycle = EvaluationCycle.objects.select_for_update().get(pk=decision.cycle.pk)
    # A lock wait may cross the deadline or another operation may close a cycle.
    decision = evaluation_eligibility(faculty, at=at)
    if not decision.allowed or decision.cycle.pk != cycle.pk:
        raise EnrollmentError(decision.reason or "The evaluation cycle changed. Please reload the form.")
    course_id, preferred_date = _selected_course_date(faculty, cycle, course_id, preferred_date, at=at)
    if assessment_id is not None:
        assessment = Assessment.objects.select_for_update().filter(pk=assessment_id).first()
        if assessment is None:
            raise WorkflowDenied("You can only change your own evaluation.")
        require_owner(user, assessment)
        if assessment.cycle_id != cycle.pk:
            raise EnrollmentError("This signup does not belong to the current evaluation cycle.")
        if assessment.status != Assessment.Status.SIGNED_UP:
            raise EnrollmentError("Your course and day can only be edited while the evaluation is signed up.")
        if assessment.course_id == course_id and assessment.preferred_date == preferred_date:
            raise EnrollmentError("This course and day are already saved. Choose a different day or course to make a change.")
    else:
        try:
            with transaction.atomic():
                assessment = Assessment.objects.create(
                    faculty=faculty, cycle=cycle, course_id=course_id, preferred_date=preferred_date,
                )
        except IntegrityError:
            if Assessment.objects.filter(cycle=cycle).exists():
                raise EnrollmentError("An evaluation signup already exists for this cycle. Open it to edit your course or day.") from None
            raise
    assessment.course_id = course_id
    assessment.preferred_date = preferred_date
    assessment.save(update_fields=["course", "preferred_date", "updated_at"])
    return assessment


class StatusTransitionError(Exception):
    """An invalid or stale workflow change; no database changes are committed."""


ALLOWED_STATUS_TRANSITIONS = {
    Assessment.Status.SIGNED_UP: {Assessment.Status.CANDIDATES_READY, Assessment.Status.CANCELLED},
    Assessment.Status.CANDIDATES_READY: {Assessment.Status.REQUESTED, Assessment.Status.NEEDS_AC},
    # The committee resolves a flagged evaluation: retry candidates or cancel it.
    Assessment.Status.NEEDS_AC: {Assessment.Status.CANDIDATES_READY, Assessment.Status.CANCELLED},
    Assessment.Status.REQUESTED: {Assessment.Status.OBSERVER_ASSIGNED, Assessment.Status.CANDIDATES_READY},
    Assessment.Status.OBSERVER_ASSIGNED: {Assessment.Status.OBSERVATION_SCHEDULED, Assessment.Status.OVERDUE},
    Assessment.Status.OBSERVATION_SCHEDULED: {Assessment.Status.FORM_PENDING, Assessment.Status.OVERDUE},
    Assessment.Status.FORM_PENDING: {Assessment.Status.SIGNATURE_PENDING, Assessment.Status.OVERDUE},
    Assessment.Status.SIGNATURE_PENDING: {Assessment.Status.COMPLETE, Assessment.Status.OVERDUE},
    # Overdue work resumes at any post-assignment step once the committee resolves it.
    Assessment.Status.OVERDUE: {
        Assessment.Status.OBSERVATION_SCHEDULED, Assessment.Status.FORM_PENDING, Assessment.Status.SIGNATURE_PENDING,
    },
}

# States after an observer accepted; the accepted request must stay active.
POST_ASSIGNMENT_STATUSES = {
    Assessment.Status.OBSERVATION_SCHEDULED, Assessment.Status.FORM_PENDING,
    Assessment.Status.SIGNATURE_PENDING, Assessment.Status.COMPLETE, Assessment.Status.OVERDUE,
}


def _lock_assessment(assessment):
    if not isinstance(assessment, Assessment) or assessment.pk is None:
        raise StatusTransitionError("The evaluation was not found.")
    current = Assessment.objects.select_for_update().filter(pk=assessment.pk).first()
    if current is None:
        raise StatusTransitionError("The evaluation was not found.")
    if (current.faculty_id, current.cycle_id) != (assessment.faculty_id, assessment.cycle_id):
        raise StatusTransitionError("An evaluation's faculty and cycle cannot be changed.")
    return current


def _require_observation_prerequisites(assessment, new_status, active_requests):
    if new_status not in {
        Assessment.Status.FORM_PENDING, Assessment.Status.SIGNATURE_PENDING, Assessment.Status.COMPLETE,
    }:
        return
    report = ObservationReport.objects.select_for_update().filter(assessment=assessment).first()
    if (
        report is None or not report.observer_signed_at or not report.observer_signature.strip()
        or not active_requests.filter(candidate_id=report.observer_id, status="accepted").exists()
    ):
        raise StatusTransitionError("The confirmed observer must submit and sign the observation report first.")
    if new_status == Assessment.Status.FORM_PENDING:
        return
    saved = Assessment.objects.values(
        "reflection_strengths", "reflection_growth", "reflection_additional", "acknowledged_at",
    ).get(pk=assessment.pk)
    if not all(saved[field].strip() for field in (
        "reflection_strengths", "reflection_growth", "reflection_additional",
    )):
        raise StatusTransitionError("Complete and save every reflection field before continuing.")
    if new_status == Assessment.Status.COMPLETE and (
        not report.observee_signature.strip() or report.observee_signed_at is None
        or saved["acknowledged_at"] != report.observee_signed_at
    ):
        raise StatusTransitionError("The faculty member must sign and acknowledge the observation report first.")


def _transition_locked(assessment, new_status, *, observer_request=None):
    """Internal writer; callers hold the assessment lock and authorize the actor."""
    if not isinstance(new_status, str) or new_status not in ALLOWED_STATUS_TRANSITIONS.get(assessment.status, set()):
        raise StatusTransitionError(f"Cannot change evaluation status from {assessment.status} to {new_status}.")
    from observations.models import ObserverRequest

    active = ObserverRequest.objects.filter(assessment=assessment, status__in=["pending", "accepted"])
    request_transition = new_status in (Assessment.Status.REQUESTED, Assessment.Status.OBSERVER_ASSIGNED) or assessment.status == Assessment.Status.REQUESTED
    if request_transition:
        if observer_request is None or observer_request.assessment_id != assessment.pk:
            raise StatusTransitionError("Change the observer request to perform this workflow transition.")
        if new_status == Assessment.Status.REQUESTED:
            consistent = observer_request.status == "pending" and active.filter(pk=observer_request.pk).exists()
        elif new_status == Assessment.Status.OBSERVER_ASSIGNED:
            consistent = observer_request.status == "accepted" and active.filter(pk=observer_request.pk).exists()
        else:
            consistent = observer_request.status in ("declined", "cancelled", "expired") and not active.exists()
        if not consistent or active.exclude(pk=observer_request.pk).exists():
            raise StatusTransitionError("The observer request and evaluation states do not agree.")
    elif new_status in POST_ASSIGNMENT_STATUSES:
        if active.exclude(status="accepted").exists() or not active.filter(status="accepted").exists():
            raise StatusTransitionError("The observer request and evaluation states do not agree.")
    elif active.exists():
        raise StatusTransitionError("Resolve the active observer request before changing this evaluation.")
    _require_observation_prerequisites(assessment, new_status, active)
    if new_status == Assessment.Status.OBSERVER_ASSIGNED:
        from .template_snapshots import bind_observation_template
        bind_observation_template(assessment)
    assessment.status = new_status
    assessment.save(update_fields=["status", "updated_at"])
    return assessment


@transaction.atomic
def change_assessment_status(user, assessment, new_status, *, expected_status=None):
    """Authorize and lock a transition, rejecting stale instances or browser state.

    Request-related states are controlled by observer-request services, so a
    caller cannot mark an observer assigned without an accepted request.
    """
    current = _lock_assessment(assessment)
    require_status_actor(user, current, new_status)
    expected = assessment.status if expected_status is None else expected_status
    if current.status != expected:
        raise StatusTransitionError("The evaluation status changed. Reload before trying again.")
    if new_status == Assessment.Status.COMPLETE:
        raise StatusTransitionError("Complete the evaluation by signing its acknowledgment.")
    if new_status == Assessment.Status.FORM_PENDING and current.status != Assessment.Status.OVERDUE:
        raise StatusTransitionError("The confirmed observer must submit the signed observation report.")
    return _transition_locked(current, new_status)
