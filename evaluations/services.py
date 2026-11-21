"""Business rules for evaluation enrollment and its initial workflow."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateformat import format as date_format

from courses.models import TeachingAssignment

from .authorization import WorkflowDenied, require_faculty, require_owner, require_status_actor
from .models import Assessment, EvaluationCycle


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


def _no_cycle_reason(today):
    """Say which semester is (or isn't) in session, so the page never looks empty between terms."""
    from courses.models import Semester, semester_display
    current = Semester.objects.filter(starts_on__lte=today, ends_on__gte=today).order_by("-starts_on").first()
    if current is not None:
        return (f"You don't have an evaluation cycle in {semester_display(current.code)}. If you expected one, "
                "contact the Assessment Committee.")
    previous = Semester.objects.filter(ends_on__lt=today).order_by("-ends_on").first()
    upcoming = Semester.objects.filter(starts_on__gt=today).order_by("starts_on").first()
    parts = ["No semester is in session today."]
    if previous is not None:
        parts.append(f"{semester_display(previous.code)} ended on {date_format(previous.ends_on, 'F j, Y')}.")
    if upcoming is not None:
        parts.append(f"{semester_display(upcoming.code)} starts on {date_format(upcoming.starts_on, 'F j, Y')}; sign-up opens once your cycle is created.")
    return " ".join(parts)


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
        return EligibilityDecision(False, _no_cycle_reason(today))
    if cycle.status == EvaluationCycle.Status.COMPLETE:
        return EligibilityDecision(False, "This evaluation cycle is already complete.", cycle)
    if cycle.status not in (EvaluationCycle.Status.DUE, EvaluationCycle.Status.ACTIVE):
        return EligibilityDecision(False, "This evaluation cycle is not open for sign-up.", cycle)
    last = faculty.last_completed_evaluation
    from .cycles import next_due_date
    due = next_due_date(faculty)
    if due is not None and due > cycle.semester.ends_on and cycle.early_approved_at is None:
        from .cycles import due_semester_label
        when = due_semester_label(faculty) or f"{due:%B %Y}"
        return EligibilityDecision(False, f"You are not yet due; your next evaluation is due in {when}. Contact the Assessment Committee if you need an early evaluation.", cycle)
    if cycle.semester.signup_deadline is not None and instant > cycle.semester.signup_deadline:
        return EligibilityDecision(False, "The sign-up deadline for this semester has passed.", cycle)
    return EligibilityDecision(True, "", cycle)


def clear_semester_signup(cycle):
    """Remove this semester's signup, report, and observer rows so another request can start.

    One person still has one cycle per semester. The last completed date is left alone.
    """
    assessment = Assessment.objects.filter(cycle=cycle).first()
    if assessment is None:
        cycle.status = EvaluationCycle.Status.DUE
        return False
    from accounts.models import CommitteeAlert
    from observations.models import ObserverOffer, ObserverRequest
    from .models import ObservationReport, SurveyResponse
    request_ids = list(ObserverRequest.objects.filter(assessment=assessment).values_list("pk", flat=True))
    survey_keys = [f"observee-{cycle.pk}", *[f"observer-{pk}" for pk in request_ids]]
    SurveyResponse.objects.filter(survey_key__in=survey_keys).delete()
    CommitteeAlert.objects.filter(assessment=assessment).update(assessment=None)
    ObservationReport.objects.filter(assessment=assessment).delete()
    ObserverOffer.objects.filter(assessment=assessment).delete()
    ObserverRequest.objects.filter(assessment=assessment).delete()
    assessment.teaching_assignments.clear()
    assessment.delete()
    cycle.status = EvaluationCycle.Status.DUE
    return True


def reopen_completed_evaluation(cycle):
    """Clear a finished evaluation so this same semester can be done again."""
    assessment = Assessment.objects.filter(cycle=cycle).first()
    finished = cycle.status == EvaluationCycle.Status.COMPLETE or (
        assessment is not None and assessment.status == Assessment.Status.COMPLETE
    )
    if not finished:
        return False
    clear_semester_signup(cycle)
    return True


def send_another_evaluation_request(cycle, actor):
    """Open another sign-up request for this semester, even if one was already sent or finished."""
    clear_semester_signup(cycle)
    cycle.status = EvaluationCycle.Status.DUE
    if cycle.early_approved_at is None:
        cycle.early_approved_at = timezone.now()
        cycle.early_approved_by = actor
    cycle.save(update_fields=["status", "early_approved_at", "early_approved_by"])
    return cycle


SIGNUP_DUE_SOON_DAYS = 3


def signup_deadline_state(cycle, *, at=None, signed_up=None):
    """Deadline state for reminders and committee reporting.

    Returns one of: none (no cycle/deadline), closed (cycle complete),
    signed_up, upcoming, due_soon (within SIGNUP_DUE_SOON_DAYS), overdue
    (deadline passed without a signup; the committee must follow up).
    """
    if cycle is None:
        return "none"
    if cycle.status == EvaluationCycle.Status.COMPLETE:
        return "closed"
    # Callers that already loaded the assessment pass signed_up to skip the lookup.
    if signed_up if signed_up is not None else Assessment.objects.filter(cycle=cycle).exists():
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


def _meeting_started(meeting, instant):
    """True once a meeting with a known start time has begun today (in the meeting's own time zone)."""
    if not meeting.start_time:
        return False
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        zone = ZoneInfo(meeting.timezone) if meeting.timezone else timezone.get_current_timezone()
    except (ZoneInfoNotFoundError, ValueError):
        zone = timezone.get_current_timezone()
    return timezone.localtime(instant, zone).time() >= meeting.start_time


def last_observation_day(semester):
    """Last day a class can be observed: the observation deadline, or the semester end."""
    if semester.observation_deadline:
        return timezone.localdate(semester.observation_deadline)
    return semester.ends_on


def course_signup_options(faculty, cycle, *, at=None, include_past=False):
    """Owned current-term courses and the class dates that can be observed.

    Past meetings stay hidden unless include_past is set for a demo. The list
    still stops at the observation close, and it still only includes real meetings.
    """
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
            semester_start = meeting.starts_on or cycle.semester.starts_on
            if include_past:
                first = max(cycle.semester.starts_on, semester_start)
            else:
                first = max(today, cycle.semester.starts_on, semester_start)
            last = min(
                last_observation_day(cycle.semester),
                cycle.semester.ends_on,
                meeting.ends_on or cycle.semester.ends_on,
            )
            first += timedelta(days=(weekdays[meeting.weekday] - first.weekday()) % 7)
            if not include_past and first == today and _meeting_started(meeting, reference_time(at)):
                first += timedelta(days=7)  # Today's class already began; it can't be observed any more.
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


def _selected_course_date(faculty, cycle, course_id, preferred_date, *, at=None, allow_past=False):
    course_id = positive_id(course_id, "Please select a course for observation.")
    options = course_signup_options(faculty, cycle, at=at, include_past=allow_past)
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
    if not allow_past and preferred_date < timezone.localdate(reference_time(at)):
        raise EnrollmentError("Choose today or a future observation day.")
    if not cycle.semester.starts_on <= preferred_date <= cycle.semester.ends_on:
        raise EnrollmentError("Choose an observation day within the current evaluation semester.")
    limit = last_observation_day(cycle.semester)
    if preferred_date > limit:
        raise EnrollmentError(f"Choose a day on or before the observation deadline ({date_format(limit, 'M j, Y')}).")
    if preferred_date.isoformat() not in selected["dates"]:
        raise EnrollmentError("Choose a highlighted day when your selected course meets.")
    return course_id, preferred_date


@transaction.atomic
def enroll(user, course_id, preferred_date, *, assessment_id=None, at=None, allow_past=False):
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
    course_id, preferred_date = _selected_course_date(
        faculty, cycle, course_id, preferred_date, at=at, allow_past=allow_past,
    )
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
    if assessment_id is None:
        from accounts.notifications import notify_times_proposed
        notify_times_proposed(assessment)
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
    return _transition_locked(current, new_status)


class SelectionClosed(Exception):
    """Observer selection stays closed until the sign-up deadline has passed."""


def open_observer_selection(user, semester, *, force=False):
    """Move every signed-up evaluation in the semester to observer selection.

    Skips the committee member's own record. Unless force is set, a future
    sign-up deadline refuses the whole batch. Returns opened, skipped, and how
    many opened sign-ups have fewer than five matches.
    """
    from accounts.notifications import notify_candidates_ready
    from observations.matching import strict_recommendations

    from .authorization import own_faculty_id

    deadline = semester.signup_deadline
    if not force and deadline is not None and timezone.now() < deadline:
        when = date_format(timezone.localtime(deadline), "M j, Y")
        raise SelectionClosed(f"Observer selection opens after the sign-up deadline ({when}).")
    own = own_faculty_id(user)
    opened = skipped = short = 0
    rows = Assessment.objects.filter(
        cycle__semester=semester, status=Assessment.Status.SIGNED_UP,
    ).select_related("faculty", "cycle", "course")
    for assessment in rows:
        if own is not None and assessment.faculty_id == own:
            skipped += 1
            continue
        try:
            change_assessment_status(
                user, assessment, Assessment.Status.CANDIDATES_READY,
                expected_status=Assessment.Status.SIGNED_UP,
            )
        except (WorkflowDenied, StatusTransitionError):
            skipped += 1
            continue
        notify_candidates_ready(assessment)
        opened += 1
        _matches, count = strict_recommendations(assessment)
        if count < 5:
            short += 1
    return {"opened": opened, "skipped": skipped, "short": short}


def observer_selection_preview(user, semester):
    """Each observee sign-up, its top-five eligible observers, and shortfall alerts."""
    from accounts.models import FacultyAccountLink
    from courses.models import TeachingAssignment
    from observations.matching import strict_recommendations

    from .authorization import own_faculty_id

    own = own_faculty_id(user)
    assessments = list(
        Assessment.objects.filter(
            cycle__semester=semester,
            status__in=[
                Assessment.Status.SIGNED_UP,
                Assessment.Status.CANDIDATES_READY,
                Assessment.Status.NEEDS_AC,
            ],
        ).select_related("faculty", "cycle", "course").order_by("faculty__display_name", "pk")
    )
    faculty_ids = [row.faculty_id for row in assessments]
    emails = {
        link.faculty_id: link.account.email
        for link in FacultyAccountLink.objects.filter(faculty_id__in=faculty_ids).select_related("account")
    }
    taught = {}
    course_ids = [row.course_id for row in assessments if row.course_id]
    if faculty_ids and course_ids:
        for item in TeachingAssignment.objects.filter(
            faculty_id__in=faculty_ids, section__semester=semester, section__course_id__in=course_ids,
        ).select_related("section").prefetch_related("section__meetings"):
            taught.setdefault((item.faculty_id, item.section.course_id), []).append(item)

    rows = []
    pending_open = alert_none = alert_short = notified = 0
    for assessment in assessments:
        matches, count = strict_recommendations(assessment)
        is_own = own is not None and assessment.faculty_id == own
        none = count == 0
        insufficient = 0 < count < 5
        if none:
            alert_none += 1
        elif count < 5:
            alert_short += 1
        if assessment.status == Assessment.Status.SIGNED_UP and not is_own:
            pending_open += 1
        if assessment.status == Assessment.Status.CANDIDATES_READY and not is_own:
            notified += 1
        sections = []
        if assessment.course_id:
            sections = [
                {"number": item.section.number, "meetings": list(item.section.meetings.all())}
                for item in taught.get((assessment.faculty_id, assessment.course_id), [])
            ]
        rows.append({
            "assessment": assessment,
            "email": emails.get(assessment.faculty_id, ""),
            "sections": sections,
            "options": assessment.availability_options or [],
            "observers": list(matches)[:5],
            "match_count": count,
            "is_own": is_own,
            "alert_none": none,
            "alert_insufficient": insufficient,
            "notified": assessment.status == Assessment.Status.CANDIDATES_READY,
        })
    return {
        "selection_rows": rows,
        "pending_open": pending_open,
        "alert_count": alert_none + alert_short,
        "alert_none": alert_none,
        "alert_short": alert_short,
        "notified_count": notified,
        "signup_count": len(rows),
    }
