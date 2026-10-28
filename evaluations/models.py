"""A faculty member's evaluation cycle for one semester."""

from django.db import models
from django.db.models import Q


class EvaluationCycle(models.Model):
    class Status(models.TextChoices):
        SIGNUP_DUE = "signup_due", "Sign-up due"
        SIGNUP_COMPLETE = "signup_complete", "Sign-up complete"
        OBSERVER_REQUESTED = "observer_requested", "Observer requested"
        SCHEDULED = "scheduled", "Scheduled"
        FORM_PENDING = "form_pending", "Form pending"
        SIGNATURE_PENDING = "signature_pending", "Signature pending"
        COMPLETE = "complete", "Complete"
        OVERDUE = "overdue", "Overdue"

    cycle_id = models.BigAutoField(primary_key=True)
    faculty = models.ForeignKey("faculty.Faculty", on_delete=models.PROTECT, related_name="evaluation_cycles")
    semester = models.ForeignKey("courses.Semester", on_delete=models.PROTECT, related_name="evaluation_cycles")
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=30, choices=Status.choices, default=Status.SIGNUP_DUE
    )

    class Meta:
        db_table = "evaluation_cycle"
        ordering = ["semester__starts_on", "faculty__display_name"]
        constraints = [
            models.UniqueConstraint(fields=["faculty", "semester"], name="cycle_unique_faculty_semester"),
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "signup_due", "signup_complete", "observer_requested", "scheduled",
                        "form_pending", "signature_pending", "complete", "overdue",
                    ]
                ),
                name="cycle_valid_status",
            ),
        ]

    def __str__(self):
        return f"{self.faculty}: {self.semester} ({self.get_status_display()})"

    @property
    def workflow_details(self):
        """Presentation-safe copy for the Faculty workspace's current state."""
        return {
            self.Status.SIGNUP_DUE: {
                "next_action": "Complete evaluation sign-up",
                "description": "Choose a course and select up to three section meeting times for your classroom observation.",
                "observation_heading": "Sign-up needed",
                "observation_description": "Submit your preferred meeting times so the committee can begin observer matching.",
                "allows_signup": True,
            },
            self.Status.SIGNUP_COMPLETE: {
                "next_action": "Wait for observer matching",
                "description": "Your preferred observation sections have been saved and are ready for committee review.",
                "observation_heading": "Observer matching pending",
                "observation_description": "The committee will use your selected sections to request an eligible observer.",
                "allows_signup": False,
            },
            self.Status.OBSERVER_REQUESTED: {
                "next_action": "Await observer response",
                "description": "An observer request has been sent for this evaluation cycle.",
                "observation_heading": "Observer requested",
                "observation_description": "The request is awaiting confirmation from the selected observer.",
                "allows_signup": False,
            },
            self.Status.SCHEDULED: {
                "next_action": "Prepare for the observation",
                "description": "The classroom observation has been scheduled.",
                "observation_heading": "Observation scheduled",
                "observation_description": "The scheduled observation is the next required evaluation activity.",
                "allows_signup": False,
            },
            self.Status.FORM_PENDING: {
                "next_action": "Complete the evaluation form",
                "description": "The observation is complete and the evaluation form is awaiting completion.",
                "observation_heading": "Evaluation form pending",
                "observation_description": "The assigned evaluator still needs to submit the observation form.",
                "allows_signup": False,
            },
            self.Status.SIGNATURE_PENDING: {
                "next_action": "Review and sign the evaluation",
                "description": "The evaluation form is ready for the required signature step.",
                "observation_heading": "Signature pending",
                "observation_description": "The evaluation is awaiting its final acknowledgement or signature.",
                "allows_signup": False,
            },
            self.Status.COMPLETE: {
                "next_action": "No action required",
                "description": "This evaluation cycle is complete.",
                "observation_heading": "Evaluation complete",
                "observation_description": "All required observation and evaluation steps are complete.",
                "allows_signup": False,
            },
            self.Status.OVERDUE: {
                "next_action": "Contact the assessment committee",
                "description": "The evaluation sign-up deadline has passed.",
                "observation_heading": "Sign-up overdue",
                "observation_description": "Contact the assessment committee to determine the next available action.",
                "allows_signup": False,
            },
        }[self.status]


class EvaluationSignup(models.Model):
    """A faculty member's persisted section choices for one evaluation cycle."""

    signup_id = models.BigAutoField(primary_key=True)
    evaluation_cycle = models.OneToOneField(
        EvaluationCycle, on_delete=models.PROTECT, related_name="signup"
    )
    sections = models.ManyToManyField("courses.Section", related_name="evaluation_signups")
    submitted_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "evaluation_signup"
        ordering = ["-submitted_at"]

    def __str__(self):
        return f"Sign-up for {self.evaluation_cycle}"
