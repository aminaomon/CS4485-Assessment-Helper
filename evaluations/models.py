"""A faculty member's evaluation cycle for one semester."""

from django.db import models
from django.db.models import Q


class EvaluationCycle(models.Model):
    class Status(models.TextChoices):
        DUE = "due", "Due"
        ACTIVE = "active", "Active"
        COMPLETE = "complete", "Complete"

    cycle_id = models.BigAutoField(primary_key=True)
    faculty = models.ForeignKey("faculty.Faculty", on_delete=models.PROTECT, related_name="evaluation_cycles")
    semester = models.ForeignKey("courses.Semester", on_delete=models.PROTECT, related_name="evaluation_cycles")
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.DUE)

    class Meta:
        db_table = "evaluation_cycle"
        ordering = ["semester__starts_on", "faculty__display_name"]
        constraints = [
            models.UniqueConstraint(fields=["faculty", "semester"], name="cycle_unique_faculty_semester"),
            models.CheckConstraint(condition=Q(status__in=["due", "active", "complete"]), name="cycle_valid_status"),
        ]

    def __str__(self):
        return f"{self.faculty}: {self.semester} ({self.get_status_display()})"
