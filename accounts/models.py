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
    """Private, durable in-app notice with an idempotency key."""
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="assessment_notifications")
    title = models.CharField(max_length=160)
    message = models.TextField()
    action_url = models.CharField(max_length=250, blank=True)
    dedupe_key = models.CharField(max_length=160)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)
    email_attempted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "workflow_notification"
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["recipient", "dedupe_key"], name="one_notice_per_user_key")]

    def __str__(self):
        return f"{self.recipient_id}: {self.title}"
