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


def notify_user(user, *, key, title, message, action_url=""):
    if user is None or not user.is_active:
        return None
    if action_url and not action_url.startswith("/") or action_url.startswith("//"):
        raise ValueError("Notification links must stay within Assessment Helper.")
    notification, created = WorkflowNotification.objects.get_or_create(
        recipient=user, dedupe_key=str(key)[:160],
        defaults={"title": title[:160], "message": message, "action_url": action_url[:250]},
    )
    if created and user.email:
        transaction.on_commit(partial(_send_email, notification.pk))
    return notification


def notify_faculty(faculty, **kwargs):
    link = FacultyAccountLink.objects.select_related("account").filter(faculty=faculty).first()
    return notify_user(link.account if link else None, **kwargs)


def notify_observee(assessment, *, stage, message):
    return notify_faculty(
        assessment.faculty,
        key=f"assessment:{assessment.pk}:{stage}",
        title="Evaluation update", message=message,
        action_url=reverse("accounts:faculty_observation_requests"),
    )


def notify_observer(candidate, assessment, *, stage, message):
    return notify_faculty(
        candidate, key=f"assessment:{assessment.pk}:observer:{candidate.pk}:{stage}",
        title="Observation request update", message=message,
        action_url=reverse("accounts:faculty_observation_requests"),
    )


def send_semester_reminders(semester, *, today=None, manual=False):
    """Idempotent daily reminders for sign-up, observation, and feedback deadlines."""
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
                event = ("Sign-up reminder", f"Your evaluation sign-up closes on {deadline:%B %d, %Y}.")
            elif deadline:
                event = ("Sign-up overdue", f"Your evaluation sign-up deadline was {deadline:%B %d, %Y}. Contact the Assessment Committee.")
        elif assessment.status not in ("complete", "cancelled"):
            if assessment.status in ("signed_up", "candidates_ready", "requested", "observer_assigned", "observation_scheduled"):
                deadline = semester.observation_deadline
                if deadline:
                    event = ("Observation deadline", f"Complete your classroom observation by {deadline:%B %d, %Y}.")
            elif assessment.status in ("form_pending", "signature_pending"):
                deadline = semester.feedback_deadline
                if deadline:
                    event = ("Feedback deadline", f"Complete the evaluation and feedback by {deadline:%B %d, %Y}.")
        if event:
            if not manual and deadline is not None and (timezone.localtime(deadline).date() - today).days not in (7, 3, 1, 0, -1, -7):
                continue
            kind, message = event
            notice = notify_faculty(
                cycle.faculty, key=f"daily:{semester.pk}:{cycle.pk}:{today.isoformat()}:{kind}",
                title=kind, message=message,
                action_url=reverse("accounts:faculty_dashboard"),
            )
            sent += int(notice is not None and notice.created_at.date() == today)
    return sent
