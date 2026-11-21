"""Private workflow notifications with optional email delivery.

The database notice is authoritative; optional SMTP failures are logged but never
undo a faculty action. A key prevents duplicate messages for the same event.
"""
import logging
from functools import partial

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import FacultyAccountLink, WorkflowNotification

logger = logging.getLogger(__name__)


def _send_email(notification_id):
    notice = WorkflowNotification.objects.select_related("recipient").filter(pk=notification_id).first()
    if notice is None or not notice.recipient.email:
        return
    try:
        send_mail(
            subject=f"Assessment Helper: {notice.title}",
            message=notice.message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[notice.recipient.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception("Unable to deliver optional Assessment Helper email notification")
    finally:
        WorkflowNotification.objects.filter(pk=notification_id).update(email_attempted_at=timezone.now())


def notify_user(user, *, key, title, message, action_url="", email=True, cycle=None, audience="", kind="event"):
    if user is None or not user.is_active:
        return None
    if action_url and not action_url.startswith("/") or action_url.startswith("//"):
        raise ValueError("Notification links must stay within Assessment Helper.")
    notification, created = WorkflowNotification.objects.get_or_create(
        recipient=user, dedupe_key=str(key)[:160],
        defaults={
            "title": title[:160], "message": message, "action_url": action_url[:250],
            "cycle": cycle, "audience": audience or "", "kind": kind or "event",
        },
    )
    if created and email and user.email:
        transaction.on_commit(partial(_send_email, notification.pk))
    return notification


def unread_thread_count(user):
    """How many parent rows have at least one unread notice.

    Two new notices in the same cycle count as one on the bell.
    The row itself shows how many new notices are inside.
    """
    keys = set()
    rows = WorkflowNotification.objects.filter(recipient=user, read_at__isnull=True).values_list("cycle_id", "audience")
    for cycle_id, audience in rows:
        keys.add((cycle_id or 0, audience or ""))
    return len(keys)


def notify_faculty(faculty, **kwargs):
    link = FacultyAccountLink.objects.select_related("account").filter(faculty=faculty).first()
    return notify_user(link.account if link else None, **kwargs)


def notify_committee(*, key, title, message, action_url="", email=True, cycle=None, audience="", kind="event", needs_action=False):
    """Notify every active Assessment Committee member.

    The in-app notice is always saved. Email goes out only when the committee
    has to do something (needs_action) and email is still requested.
    """
    from django.contrib.auth import get_user_model
    from . import roles
    members = get_user_model().objects.filter(groups__name=roles.ASSESSMENT_COMMITTEE, is_active=True).distinct()
    send_email = bool(email and needs_action)
    return [notify_user(
        member, key=key, title=title, message=message, action_url=action_url, email=send_email,
        cycle=cycle, audience=audience, kind=kind,
    ) for member in members]


def notify_committee_of_evaluation(assessment, *, stage, message):
    return notify_committee(
        key=f"assessment:{assessment.pk}:committee:{stage}", title="Evaluation form update", message=message,
        action_url=reverse("accounts:committee_assessment_detail", args=[assessment.pk]),
        cycle=assessment.cycle, audience="committee",
    )


def notify_observee(assessment, *, stage, message, action_url=None):
    return notify_faculty(
        assessment.faculty,
        key=f"assessment:{assessment.pk}:{stage}",
        title="Evaluation update", message=message,
        action_url=action_url or reverse("accounts:faculty_observation_requests"),
        cycle=assessment.cycle, audience="observee",
    )


def notify_observer(candidate, assessment, *, stage, message, action_url=None):
    return notify_faculty(
        candidate, key=f"assessment:{assessment.pk}:observer:{candidate.pk}:{stage}",
        title="Observation request update", message=message,
        action_url=action_url or reverse("accounts:faculty_observation_requests"),
        cycle=assessment.cycle, audience="observer",
    )


def notify_evaluation_reopened(cycle):
    """Tell the faculty member another sign-up request was sent for this semester."""
    from evaluations.presentation import semester_label
    label = semester_label(cycle.semester)
    name = cycle.faculty.display_name
    stamp = timezone.now().strftime("%Y%m%d%H%M%S%f")
    notify_faculty(
        cycle.faculty, key=f"cycle:{cycle.pk}:reopened:{stamp}", title="Another evaluation request",
        message=f"Another {label} evaluation request was sent. Propose class times to begin.",
        action_url=reverse("accounts:faculty_evaluation_signup"),
        cycle=cycle, audience="observee", kind="opener",
    )
    notify_committee(
        key=f"cycle:{cycle.pk}:reopened:{stamp}", title="Another evaluation request",
        message=f"Another evaluation request was sent for {name} ({label}).",
        action_url=f"{reverse('accounts:committee_cycles')}?semester={cycle.semester_id}",
        cycle=cycle, audience="committee", kind="event", email=False,
    )


def notify_cycle_started(cycle):
    """Open the parent row for a new cycle.

    The faculty member still gets an email. Committee members get the in-app
    notice only; a bulk sync sends them one digest instead of one email per cycle.
    """
    from evaluations.presentation import semester_label
    label = semester_label(cycle.semester)
    name = cycle.faculty.display_name
    notify_faculty(
        cycle.faculty, key=f"cycle:{cycle.pk}:started", title="Evaluation cycle started",
        message=f"Your {label} evaluation cycle has started. Propose class times to begin.",
        action_url=reverse("accounts:faculty_evaluation_signup"),
        cycle=cycle, audience="observee", kind="opener",
    )
    notify_committee(
        key=f"cycle:{cycle.pk}:started", title="Evaluation cycle started",
        message=f"{name}'s {label} evaluation cycle has started.",
        action_url=f"{reverse('accounts:committee_cycles')}?semester={cycle.semester_id}",
        cycle=cycle, audience="committee", kind="opener", email=False,
    )


def email_cycle_digest(semester, created):
    """One email per committee member after a bulk sync. No extra in-app notice."""
    if not created:
        return 0
    from django.contrib.auth import get_user_model
    from evaluations.presentation import semester_label
    from . import roles
    label = semester_label(semester)
    body = f"{created} evaluation cycles started for {label}."
    subject = "Assessment Helper: Evaluation cycles started"
    members = get_user_model().objects.filter(groups__name=roles.ASSESSMENT_COMMITTEE, is_active=True).distinct()
    sent = 0
    for member in members:
        if not member.email:
            continue
        try:
            send_mail(
                subject=subject, message=body, from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[member.email], fail_silently=False,
            )
        except Exception:
            logger.exception("Unable to deliver Assessment Helper cycle digest email")
            continue
        sent += 1
    return sent


def _course_phrase(assessment):
    course = getattr(assessment, "course", None)
    if course is None:
        return ""
    prefix = getattr(course, "subject_prefix", "") or ""
    number = getattr(course, "course_number", "") or ""
    return f"{prefix} {number}".strip()


def notify_committee_progress(assessment, *, stage, title, message):
    """One committee update on this evaluation, grouped under the same cycle card."""
    return notify_committee(
        key=f"assessment:{assessment.pk}:committee:{stage}", title=title, message=message,
        action_url=reverse("accounts:committee_assessment_detail", args=[assessment.pk]),
        cycle=assessment.cycle, audience="committee", email=False,
    )


def notify_times_proposed(assessment):
    from evaluations.presentation import semester_label
    name = assessment.faculty.display_name
    course = _course_phrase(assessment)
    where = f" for {course}" if course else ""
    label = semester_label(assessment.cycle.semester)
    return notify_committee_progress(
        assessment, stage="signed-up", title="Class times proposed",
        message=f"{name} proposed class times{where} ({label}).",
    )


def notify_invitations_sent(assessment, offers):
    names = [offer.candidate.display_name for offer in offers]
    if len(names) == 1:
        who = names[0]
    else:
        who = ", ".join(names[:-1]) + " and " + names[-1]
    stamp = timezone.now().strftime("%Y%m%d%H%M%S%f")
    return notify_committee_progress(
        assessment, stage=f"invited-{stamp}", title="Observer invitations sent",
        message=f"Invitations to observe {assessment.faculty.display_name} were sent to {who}.",
    )


def notify_offer_answered(offer):
    assessment = offer.assessment
    verb = "accepted" if offer.status == "accepted" else "declined"
    stamp = timezone.now().strftime("%Y%m%d%H%M%S%f")
    return notify_committee_progress(
        assessment, stage=f"offer-{offer.pk}-{verb}-{stamp}", title="Observer response",
        message=f"{offer.candidate.display_name} {verb} an invitation to observe {assessment.faculty.display_name}.",
    )


def notify_observer_released(assessment, observer):
    stamp = timezone.now().strftime("%Y%m%d%H%M%S%f")
    return notify_committee_progress(
        assessment, stage=f"released-{stamp}", title="Observer released",
        message=f"{observer.display_name} was released as the observer for {assessment.faculty.display_name}. A replacement can be invited.",
    )


def notify_candidates_ready(assessment):
    """Tell the observee their observer list is ready. Safe to call twice."""
    notice = notify_observee(
        assessment, stage="candidates_ready",
        message="Your observer list is ready. Review your list and choose who to invite.",
        action_url=reverse("accounts:faculty_invite_observers"),
    )
    notify_committee_progress(
        assessment, stage="candidates-ready", title="Observer list opened",
        message=f"{assessment.faculty.display_name}'s observer list is open. Invitations can be sent.",
    )
    return notice


def _assessment_anchor(notice):
    """#assessment-<id> when the dedupe key names an evaluation, else ''."""
    parts = (notice.dedupe_key or "").split(":")
    if len(parts) >= 2 and parts[0] == "assessment" and parts[1].isdigit():
        return f"#assessment-{parts[1]}"
    return ""


def resolved_action_url(notice):
    """Open the page that actually has the task, including notices saved before the links were split.

    The observee's post-survey is on My evaluations. The observer's is on My observations.
    A "review your dashboard" notice that still points at Observation requests opens Home.
    """
    text = notice.message or ""
    if "post-observation survey" in text:
        if "you observed" in text:
            return reverse("accounts:faculty_my_observations")
        return reverse("accounts:faculty_my_evaluations")
    requests = reverse("accounts:faculty_observation_requests")
    if notice.action_url == requests and "complete your reflection" in text:
        return reverse("accounts:evaluation_form")
    if text.startswith("You have been selected as the observer"):
        return reverse("accounts:faculty_my_observations") + _assessment_anchor(notice)
    if notice.action_url == requests and "review your dashboard" in text:
        return reverse("accounts:faculty_dashboard")
    return notice.action_url


def notify_schedule_needs_confirmation(assessment, observer):
    """Leftover path: a pre-automation assignment still needs the committee to confirm the date."""
    from evaluations.observation_workflow import confirmed_observation_date
    from django.utils.dateformat import format as date_format

    held = confirmed_observation_date(assessment)
    when = f" Confirmed observation date: {date_format(held, 'l, M j, Y')}." if held else ""
    waiting = "Waiting for the Assessment Committee to confirm the schedule."
    notify_observer(
        observer, assessment, stage="await-schedule",
        message=f"You have been selected as the observer for {assessment.faculty.display_name}.{when} {waiting}",
        action_url=f"{reverse('accounts:faculty_my_observations')}#assessment-{assessment.pk}",
    )
    notify_observee(
        assessment, stage="await-schedule",
        message=f"{observer.display_name} is your observer.{when} {waiting}",
    )
    notify_committee(
        key=f"assessment:{assessment.pk}:committee:confirm-schedule",
        title="Needs your action: confirm schedule",
        message=(f"{assessment.faculty.display_name} selected {observer.display_name}.{when} "
                 "Confirm the observation schedule so the evaluation form can open."),
        action_url=f"{reverse('accounts:committee_cycles')}?semester={assessment.cycle.semester_id}",
        cycle=assessment.cycle, audience="committee", needs_action=True,
    )


def notify_observation_scheduled(assessment, observer):
    """FYI: the observee accepted an observer, so the observation is scheduled."""
    from evaluations.observation_workflow import confirmed_observation_date
    from django.utils.dateformat import format as date_format

    held = confirmed_observation_date(assessment)
    when = f" Confirmed observation date: {date_format(held, 'l, M j, Y')}." if held else ""
    notify_observer(
        observer, assessment, stage="await-schedule",
        message=f"You have been selected as the observer for {assessment.faculty.display_name}.{when} The observation is scheduled.",
        action_url=f"{reverse('accounts:faculty_my_observations')}#assessment-{assessment.pk}",
    )
    notify_observee(
        assessment, stage="await-schedule",
        message=f"{observer.display_name} is your observer.{when} The observation is scheduled.",
    )
    notify_committee(
        key=f"assessment:{assessment.pk}:committee:observation-scheduled",
        title="Observation scheduled",
        message=(f"{assessment.faculty.display_name} selected {observer.display_name}.{when} "
                 "The observation is scheduled."),
        action_url=f"{reverse('accounts:committee_cycles')}?semester={assessment.cycle.semester_id}",
        cycle=assessment.cycle, audience="committee", needs_action=False,
    )


def _day(value):
    """Deadline date in the site time zone (a late-evening deadline must not read as the next UTC day)."""
    return f"{timezone.localtime(value):%B %d, %Y}"


def survey_due_suffix(semester):
    """' Submit it by <date>.' when the semester has a survey deadline, else ''."""
    deadline = getattr(semester, "survey_deadline", None)
    if not deadline:
        return ""
    local = timezone.localtime(deadline)
    return f" Submit it by {local:%B %d, %Y} at {local.hour % 12 or 12}:{local:%M %p %Z}."


def send_semester_reminders(semester, *, today=None, manual=False):
    """Idempotent daily reminders for sign-up, observation, evaluation form and survey deadlines."""
    from evaluations.models import EvaluationCycle, Assessment
    today = today or timezone.localdate()
    sent = 0
    for cycle in EvaluationCycle.objects.filter(semester=semester).select_related("faculty", "assessment"):
        assessment = getattr(cycle, "assessment", None)
        if cycle.status == "complete":
            continue
        event = None
        deadline = None
        if assessment is None:
            deadline = semester.signup_deadline
            if deadline and timezone.localtime(deadline).date() >= today:
                event = ("Sign-up reminder", f"Your evaluation sign-up closes on {_day(deadline)}.",
                         reverse("accounts:faculty_evaluation_signup"))
            elif deadline:
                event = ("Sign-up overdue", f"Your evaluation sign-up deadline was {_day(deadline)}. Contact the Assessment Committee.",
                         reverse("accounts:contact_committee"))
        elif assessment.status not in ("complete", "cancelled"):
            if assessment.status in ("signed_up", "candidates_ready", "requested", "observer_assigned", "observation_scheduled"):
                deadline = semester.observation_deadline
                if deadline:
                    event = ("Observation deadline", f"Complete your classroom observation by {_day(deadline)}.",
                             reverse("accounts:faculty_observation_requests"))
            elif assessment.status == "form_pending":
                deadline = semester.feedback_deadline
                if deadline:
                    event = ("Evaluation form deadline", f"Submit your evaluation reflection by {_day(deadline)}.",
                             reverse("accounts:evaluation_form"))
            elif assessment.status == "signature_pending":
                deadline = semester.feedback_deadline
                if deadline:
                    event = ("Evaluation form deadline", f"Review and sign your evaluation by {_day(deadline)}.",
                             reverse("accounts:evaluation_review"))
        if event:
            if not manual and deadline is not None and (timezone.localtime(deadline).date() - today).days not in (7, 3, 1, 0, -1, -7):
                continue
            kind, message, url = event
            notice = notify_faculty(
                cycle.faculty, key=f"daily:{semester.pk}:{cycle.pk}:{today.isoformat()}:{kind}",
                title=kind, message=message, action_url=url,
                cycle=cycle, audience="observee", kind="reminder",
            )
            sent += int(notice is not None and timezone.localtime(notice.created_at).date() == today)
    sent += _send_observer_form_reminders(semester, today=today, manual=manual)
    sent += _send_survey_reminders(semester, today=today, manual=manual)
    return sent


def _send_observer_form_reminders(semester, *, today, manual):
    """Remind confirmed observers to submit the signed evaluation form by the evaluation form deadline."""
    from evaluations.models import Assessment
    deadline = semester.feedback_deadline
    if deadline is None:
        return 0
    days = (timezone.localtime(deadline).date() - today).days
    if not manual and days not in (7, 3, 1, 0, -1, -7):
        return 0
    sent = 0
    pending = Assessment.objects.filter(cycle__semester=semester, status="observation_scheduled", observation_report__isnull=True)
    for assessment in pending.select_related("faculty"):
        for row in assessment.observer_requests.filter(status="accepted").select_related("candidate"):
            if days >= 0:
                kind, message = "Evaluation form deadline", f"Submit the signed evaluation form for {assessment.faculty.display_name} by {_day(deadline)}."
            else:
                kind, message = "Evaluation form past due", f"The evaluation form for {assessment.faculty.display_name} was due {_day(deadline)}. Submit it as soon as possible."
            notice = notify_faculty(row.candidate, key=f"daily:{semester.pk}:observer-form:{row.pk}:{today.isoformat()}",
                                    title=kind, message=message,
                                    action_url=reverse("accounts:observer_report", args=[assessment.pk]),
                                    cycle=assessment.cycle, audience="observer", kind="reminder")
            sent += int(notice is not None and timezone.localtime(notice.created_at).date() == today)
    return sent


def send_survey_requests(semester, *, today=None):
    """Ask every observee and accepted observer who has not submitted the survey.

    The key is one per person, so a second click does not send another notice.
    """
    from evaluations.models import Assessment, SurveyResponse
    today = today or timezone.localdate()
    suffix = survey_due_suffix(semester)
    sent = 0
    rows = Assessment.objects.filter(cycle__semester=semester).exclude(status="cancelled").select_related("faculty", "cycle")
    for assessment in rows:
        cycle = assessment.cycle
        if not SurveyResponse.objects.filter(survey_key=f"observee-{cycle.pk}").exists():
            notice = notify_faculty(
                assessment.faculty,
                key=f"survey-request:{semester.pk}:{cycle.pk}",
                title="Please take the end-of-process survey",
                message=f"Please take the end-of-process survey.{suffix}",
                action_url=reverse("accounts:faculty_my_evaluations"),
                cycle=cycle, audience="observee", kind="reminder",
            )
            sent += int(notice is not None)
        for request in assessment.observer_requests.filter(status="accepted").select_related("candidate"):
            if SurveyResponse.objects.filter(survey_key=f"observer-{request.pk}").exists():
                continue
            notice = notify_faculty(
                request.candidate,
                key=f"survey-request:{semester.pk}:observer:{request.pk}",
                title="Please take the end-of-process survey",
                message=f"Please take the end-of-process survey for the observation you accepted.{suffix}",
                action_url=reverse("accounts:faculty_my_observations"),
                cycle=cycle, audience="observer", kind="reminder",
            )
            sent += int(notice is not None)
    return sent


def _send_survey_reminders(semester, *, today, manual):
    """Remind observees and accepted observers of completed evaluations to submit the survey before it closes."""
    from evaluations.models import Assessment, SurveyResponse
    deadline = semester.survey_deadline
    if deadline is None or timezone.localtime(deadline).date() < today:
        return 0
    if not manual and (timezone.localtime(deadline).date() - today).days not in (7, 3, 1, 0):
        return 0
    submitted = set(SurveyResponse.objects.filter(survey_key__startswith="observ").values_list("survey_key", flat=True))
    message = f"Please submit your post-completion survey by {_day(deadline)}. Late surveys are not accepted."
    sent = 0
    for assessment in Assessment.objects.filter(cycle__semester=semester, status="complete").select_related("faculty"):
        recipients = []
        if f"observee-{assessment.cycle_id}" not in submitted:
            recipients.append((assessment.faculty, reverse("accounts:faculty_my_evaluations"), f"observee-{assessment.cycle_id}"))
        for row in assessment.observer_requests.filter(status="accepted").select_related("candidate"):
            if f"observer-{row.pk}" not in submitted:
                recipients.append((row.candidate, reverse("accounts:faculty_my_observations"), f"observer-{row.pk}"))
        for faculty, url, key in recipients:
            notice = notify_faculty(
                faculty, key=f"daily:{semester.pk}:{key}:{today.isoformat()}:survey",
                title="Survey deadline", message=message, action_url=url,
                cycle=assessment.cycle, audience="observee" if key.startswith("observee") else "observer", kind="reminder",
            )
            sent += int(notice is not None and timezone.localtime(notice.created_at).date() == today)
    return sent
