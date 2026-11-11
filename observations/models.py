"""Observer invitations and their permanent request history."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class ObserverRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        CANCELLED = "cancelled", "Cancelled"
        EXPIRED = "expired", "Expired"

    request_id = models.BigAutoField(primary_key=True)
    assessment = models.ForeignKey("evaluations.Assessment", on_delete=models.PROTECT, related_name="observer_requests")
    candidate = models.ForeignKey("faculty.Faculty", on_delete=models.PROTECT, related_name="observer_invitations")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="observer_requests_created")
    sent_at = models.DateTimeField(default=timezone.now)
    answered_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    # The observee's proposed time the observer picked when accepting.
    selected_option = models.JSONField(null=True, blank=True)

    class Meta:
        db_table = "observer_request"
        ordering = ["-sent_at", "-request_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["assessment"], condition=Q(status__in=["pending", "accepted"]),
                name="one_active_observer_request",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["pending", "accepted", "declined", "cancelled", "expired"]),
                name="observer_request_valid_status",
            ),
        ]

    def _validate_relationships(self):
        if not self._state.adding:
            original = type(self).objects.filter(pk=self.pk).values("assessment_id", "candidate_id").first()
            if original and (original["assessment_id"], original["candidate_id"]) != (self.assessment_id, self.candidate_id):
                raise ValidationError("A request's assessment and candidate cannot be changed.")

    def clean(self):
        super().clean()
        self._validate_relationships()
        if self.assessment_id and self.candidate_id == self.assessment.faculty_id:
            raise ValidationError({"candidate": "The observer cannot be the faculty member being evaluated."})

    def save(self, *args, **kwargs):
        self._validate_relationships()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Assessment {self.assessment_id}: {self.get_status_display()}"


class ObserverOffer(models.Model):
    """Parallel invitations; selection yields one canonical ObserverRequest."""

    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting response"
        ACCEPTED = "accepted", "Available"
        DECLINED = "declined", "Declined"
        WITHDRAWN = "withdrawn", "Not selected"
        SELECTED = "selected", "Selected observer"

    assessment = models.ForeignKey("evaluations.Assessment", on_delete=models.PROTECT, related_name="observer_offers")
    candidate = models.ForeignKey("faculty.Faculty", on_delete=models.PROTECT, related_name="observation_offers")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="observer_offers_created")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    selected_option = models.JSONField(null=True, blank=True)
    sent_at = models.DateTimeField(default=timezone.now)
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "observer_offer"
        constraints = [
            models.UniqueConstraint(fields=["assessment", "candidate"], name="one_offer_per_candidate"),
            models.UniqueConstraint(fields=["assessment"], condition=Q(status="selected"), name="one_selected_offer"),
        ]

    def clean(self):
        super().clean()
        if self.assessment_id and self.candidate_id == self.assessment.faculty_id:
            raise ValidationError({"candidate": "Faculty cannot observe themselves."})
