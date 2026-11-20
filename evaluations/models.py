"""A faculty member's evaluation cycle for one semester."""

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.conf import settings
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
    # Committee approval for an evaluation before the rank-based due date (overrides "not yet due" at sign-up).
    early_approved_at = models.DateTimeField(null=True, blank=True)
    early_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+", editable=False,
    )

    class Meta:
        db_table = "evaluation_cycle"
        ordering = ["semester__starts_on", "faculty__display_name"]
        constraints = [
            models.UniqueConstraint(fields=["faculty", "semester"], name="cycle_unique_faculty_semester"),
            models.CheckConstraint(condition=Q(status__in=["due", "active", "complete"]), name="cycle_valid_status"),
        ]

    def clean(self):
        super().clean()
        # The evaluation's own status lives on the assessment. Completing the cycle in the Django admin
        # while that work is still going makes faculty eligibility say the evaluation is already done.
        if self.status != self.Status.COMPLETE or not self.pk:
            return
        try:
            assessment = self.assessment
        except ObjectDoesNotExist:
            return
        if assessment.status not in (Assessment.Status.COMPLETE, Assessment.Status.CANCELLED):
            raise ValidationError({
                "status": (
                    f"This cycle can't be marked Complete while the evaluation is still "
                    f"{assessment.get_status_display()}. Finish or cancel the evaluation first."
                ),
            })

    def __str__(self):
        return f"{self.faculty}: {self.semester} ({self.get_status_display()})"


class Assessment(models.Model):
    class Status(models.TextChoices):
        SIGNED_UP = "signed_up", "Sign-up complete"
        CANDIDATES_READY = "candidates_ready", "Candidates ready"
        REQUESTED = "requested", "Requested"
        OBSERVER_ASSIGNED = "observer_assigned", "Observer assigned"
        OBSERVATION_SCHEDULED = "observation_scheduled", "Observation scheduled"
        FORM_PENDING = "form_pending", "Form pending"
        SIGNATURE_PENDING = "signature_pending", "Signature pending"
        COMPLETE = "complete", "Complete"
        OVERDUE = "overdue", "Overdue"
        NEEDS_AC = "needs_ac", "Needs committee attention"
        CANCELLED = "cancelled", "Cancelled"

    assessment_id = models.BigAutoField(primary_key=True)
    faculty = models.ForeignKey("faculty.Faculty", on_delete=models.PROTECT, related_name="assessments")
    cycle = models.OneToOneField(EvaluationCycle, on_delete=models.PROTECT, related_name="assessment")
    course = models.ForeignKey(
        "courses.Course", on_delete=models.PROTECT, related_name="evaluation_signups", null=True, blank=True,
    )
    preferred_date = models.DateField(null=True, blank=True)
    # The Figma workflow collects up to three concrete date/time options. Keep
    # preferred_date as the first option for backwards compatibility with the
    # existing committee and observer coordination services.
    availability_options = models.JSONField(default=list, blank=True)
    reflection_strengths = models.TextField(blank=True)
    reflection_growth = models.TextField(blank=True)
    reflection_additional = models.TextField(blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    observation_missed = models.BooleanField(default=False)
    observation_missed_reason = models.TextField(blank=True)
    issue_document = models.FileField(upload_to="observation_issues/%Y/%m/", null=True, blank=True)
    # Preserve historical section selections; new signups use course/date only.
    teaching_assignments = models.ManyToManyField(
        "courses.TeachingAssignment", related_name="assessments", db_table="assessment_teaching_assignment",
    )
    status = models.CharField(max_length=40, choices=Status.choices, default=Status.SIGNED_UP)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "assessment"
        ordering = ["-created_at", "assessment_id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=[
                    "signed_up", "candidates_ready", "requested", "observer_assigned", "observation_scheduled",
                    "form_pending", "signature_pending", "complete", "overdue", "needs_ac", "cancelled",
                ]),
                name="assessment_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(preferred_date__isnull=True) | Q(course__isnull=False),
                name="assessment_date_requires_course",
            ),
        ]

    def clean(self):
        super().clean()
        if self.cycle_id and self.faculty_id and self.cycle.faculty_id != self.faculty_id:
            raise ValidationError({"faculty": "The faculty member must own this evaluation cycle."})
        if self.preferred_date and not self.course_id:
            raise ValidationError({"course": "Choose a course for the preferred observation day."})
        if self.preferred_date and self.cycle_id and not self.cycle.semester.starts_on <= self.preferred_date <= self.cycle.semester.ends_on:
            raise ValidationError({"preferred_date": "Choose a day within the evaluation semester."})
        if not isinstance(self.availability_options, list):
            raise ValidationError({"availability_options": "Availability options must be a list."})
        if len(self.availability_options) > 3:
            raise ValidationError({"availability_options": "Choose no more than three observation options."})

    @property
    def reflection_late(self):
        """Reflection signed after the semester's evaluation form deadline."""
        deadline = self.cycle.semester.feedback_deadline
        return bool(deadline and self.acknowledged_at and self.acknowledged_at > deadline)

    def __str__(self):
        return f"{self.faculty} assessment ({self.get_status_display()})"


class SurveyConfiguration(models.Model):
    semester = models.OneToOneField("courses.Semester", on_delete=models.PROTECT, related_name="survey_configuration")
    system_experience = models.TextField()
    overall_feedback = models.TextField()
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, editable=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "evaluation_survey_configuration"

    def __str__(self):
        return f"{self.semester} survey"


class SurveyResponse(models.Model):
    """Persistent role-specific survey results, unique per user and observation."""
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="assessment_surveys")
    faculty = models.ForeignKey("faculty.Faculty", on_delete=models.PROTECT, related_name="assessment_surveys")
    survey_key = models.CharField(max_length=100)
    role = models.CharField(max_length=16, choices=[("observee", "Observee"), ("observer", "Observer")])
    answers = models.JSONField(default=dict)
    attachment = models.FileField(upload_to="survey_attachments/%Y/%m/", null=True, blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "evaluation_survey_response"
        constraints = [models.UniqueConstraint(fields=["submitted_by", "survey_key"], name="survey_once_per_account_record")]
        ordering = ["-submitted_at"]

    def __str__(self):
        return f"{self.submitted_by_id}: {self.survey_key}"


def default_observation_criteria():
    """Initial editable placeholders; committee can replace them per semester."""
    return [
        "Lesson preparation and organization",
        "Clarity of instruction",
        "Student engagement",
        "Learning environment",
        "Feedback and assessment",
    ]


def default_rating_labels():
    """The five words on a 1–5 observation scale. Committee can rename them per semester."""
    return {"1": "Very poor", "2": "Poor", "3": "Fair", "4": "Good", "5": "Excellent"}


class EvaluationTemplate(models.Model):
    semester = models.OneToOneField("courses.Semester", on_delete=models.PROTECT, related_name="evaluation_template")
    criteria = models.JSONField(default=default_observation_criteria)
    maximum_rating = models.PositiveSmallIntegerField(default=5)
    rating_labels = models.JSONField(default=default_rating_labels)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "evaluation_template"

    def clean(self):
        super().clean()
        if not isinstance(self.criteria, list) or not 1 <= len(self.criteria) <= 20 or any(
            not isinstance(label, str) or not label.strip() or len(label) > 160 for label in self.criteria
        ) or len(set(self.criteria)) != len(self.criteria):
            raise ValidationError({"criteria": "Enter 1–20 distinct, nonempty evaluation criteria."})
        if self.maximum_rating != 5:
            raise ValidationError({"maximum_rating": "Ratings run from 1 (Very poor) to 5 (Excellent)."})
        labels = self.rating_labels if isinstance(self.rating_labels, dict) else {}
        cleaned = {}
        for number in range(1, 6):
            word = labels.get(str(number), "")
            if not isinstance(word, str) or not word.strip() or len(word.strip()) > 40:
                raise ValidationError({"rating_labels": "Enter a word for each rating from 1 to 5, at most 40 characters."})
            cleaned[str(number)] = word.strip()
        self.rating_labels = cleaned


class ObservationReport(models.Model):
    """Observer-authored ratings and both parties' authenticated acknowledgments."""
    assessment = models.OneToOneField(Assessment, on_delete=models.PROTECT, related_name="observation_report")
    observer = models.ForeignKey("faculty.Faculty", on_delete=models.PROTECT, related_name="authored_observations")
    ratings = models.JSONField(default=dict)
    comments = models.TextField()
    evidence = models.FileField(upload_to="observation_documents/%Y/%m/", null=True, blank=True)
    observer_signature = models.CharField(max_length=200)
    observer_signed_at = models.DateTimeField()
    observee_signature = models.CharField(max_length=200, blank=True)
    observee_signed_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "observation_report"

    @property
    def submitted_late(self):
        """Submitted after the semester's evaluation form deadline (derived; no stored flag needed)."""
        deadline = self.assessment.cycle.semester.feedback_deadline
        return bool(deadline and self.submitted_at and self.submitted_at > deadline)

    def __str__(self):
        return f"Observation report for {self.assessment_id}"
