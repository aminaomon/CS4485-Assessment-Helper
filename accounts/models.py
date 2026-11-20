"""Account-to-Faculty mapping from ER Figure A3.

Account, Role and AccountRole are Django's auth.User, Group and user.groups.
FacultyAccountLink keys on the account and holds a unique faculty, so one
account maps to at most one Faculty record and vice versa.
"""
from django.conf import settings
from django.db import models


class FacultyAccountLink(models.Model):
    account = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="faculty_link",
    )
    # PROTECT: deleting a Faculty record must not silently orphan a login.
    faculty = models.OneToOneField(
        "faculty.Faculty",
        on_delete=models.PROTECT,
        related_name="account_link",
    )

    class Meta:
        db_table = "faculty_account_link"

    def __str__(self):
        return f"{self.account.get_username()} -> {self.faculty}"


class SecurityEvent(models.Model):
    """Audit trail of sign-ins and access denials (Hadi: security activity log).

    ``username`` is stored as typed, so failed attempts for accounts that don't
    exist are recorded too; ``user`` is filled only when the account exists.
    """

    class Event(models.TextChoices):
        LOGIN_SUCCESS = "login_success", "Signed in"
        LOGIN_FAILED = "login_failed", "Wrong password"
        LOGIN_BLOCKED = "login_blocked", "Blocked (locked out)"
        LOGOUT = "logout", "Signed out"
        PASSWORD_CHANGED = "password_changed", "Password changed"
        PERMISSION_DENIED = "permission_denied", "Access denied"
        UNLOCKED = "unlocked", "Unlocked by administrator"

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    event = models.CharField(max_length=32, choices=Event.choices)
    username = models.CharField(max_length=150, blank=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="security_events",
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    path = models.CharField(max_length=255, blank=True)
    detail = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "security_event"
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["username", "event", "created_at"])]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.username or '-'} {self.get_event_display()}"


class WorkflowNotification(models.Model):
    """Private, durable in-app notice with an idempotency key.

    cycle and audience group notices into one row per person per cycle.
    kind is opener (cycle started), event, or reminder. Needs-action is not stored.
    """
    class Audience(models.TextChoices):
        COMMITTEE = "committee", "Committee"
        OBSERVEE = "observee", "Faculty"
        OBSERVER = "observer", "Observer"

    class Kind(models.TextChoices):
        OPENER = "opener", "Cycle started"
        EVENT = "event", "Update"
        REMINDER = "reminder", "Reminder"

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assessment_notifications")
    title = models.CharField(max_length=160)
    message = models.TextField()
    action_url = models.CharField(max_length=250, blank=True)
    dedupe_key = models.CharField(max_length=160)
    cycle = models.ForeignKey(
        "evaluations.EvaluationCycle", null=True, blank=True, on_delete=models.SET_NULL, related_name="notifications",
    )
    audience = models.CharField(max_length=12, blank=True, choices=Audience.choices)
    kind = models.CharField(max_length=12, default=Kind.EVENT, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    email_attempted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "workflow_notification"
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["recipient", "dedupe_key"], name="one_notice_per_user_key")]
        indexes = [models.Index(fields=["recipient", "cycle", "-created_at"], name="notice_by_cycle")]

    def __str__(self):
        return f"{self.recipient_id}: {self.title}"


class CommitteeAlert(models.Model):
    """A faculty member's message to the Assessment Committee, sent from the portal at any time."""

    class Category(models.TextChoices):
        OBSERVATION_NOT_HELD = "observation_not_held", "Observation did not take place"
        SCHEDULING = "scheduling", "Scheduling or observer problem"
        FORM_OR_SURVEY = "form_or_survey", "Evaluation form or survey problem"
        DEADLINE = "deadline", "Deadline question or extension request"
        OTHER = "other", "Other question for the committee"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"

    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="committee_alerts")
    faculty = models.ForeignKey("faculty.Faculty", on_delete=models.PROTECT, related_name="committee_alerts")
    assessment = models.ForeignKey(
        "evaluations.Assessment", on_delete=models.SET_NULL, null=True, blank=True, related_name="committee_alerts",
    )
    category = models.CharField(max_length=32, choices=Category.choices)
    subject = models.CharField(max_length=160)
    message = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="resolved_committee_alerts",
    )
    committee_note = models.TextField(blank=True)

    class Meta:
        db_table = "committee_alert"
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["status", "created_at"])]

    def __str__(self):
        return f"{self.faculty}: {self.subject}"
