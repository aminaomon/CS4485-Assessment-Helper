"""Course offerings, recurring meetings and explicit faculty teaching links."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.utils.dateformat import format as date_format
from django.utils import timezone as django_timezone


def _required_text(instance, *fields):
    errors = {}
    for field in fields:
        value = getattr(instance, field)
        if isinstance(value, str):
            value = value.strip()
            setattr(instance, field, value)
        if not value:
            errors[field] = "Enter a nonempty value."
    if errors:
        raise ValidationError(errors)


def _source_pair_condition():
    return Q(source_provider__isnull=True, source_id__isnull=True) | (
        Q(source_provider__isnull=False, source_id__isnull=False)
        & Q(source_provider__regex=r"\S", source_id__regex=r"\S")
    )


def _clean_source_identity(instance):
    for field in ("source_provider", "source_id"):
        value = getattr(instance, field)
        if isinstance(value, str):
            setattr(instance, field, value.strip() or None)
    if bool(instance.source_provider) != bool(instance.source_id):
        raise ValidationError(
            {"source_id": "Provide both the source provider and its identifier, or neither."}
        )
    _aware_instant(instance.source_checked_at, "source_checked_at")


def _aware_instant(value, field):
    if isinstance(value, datetime) and django_timezone.is_naive(value):
        raise ValidationError({field: "Use a timezone-aware timestamp."})


# Deadlines must fall within this many days of the semester (catches typos such as 2020 or 2031).
DEADLINE_SLACK_DAYS = 120


def semester_display(code):
    """Turn a short code such as 26f into '2026 Fall'. Other text is left as stored."""
    text = (code or "").strip()
    if len(text) == 3 and text[:2].isdigit():
        season = {"f": "Fall", "s": "Spring", "u": "Summer"}.get(text[2].lower())
        if season:
            return f"20{text[:2]} {season}"
    return text


class Semester(models.Model):
    semester_id = models.BigAutoField(primary_key=True)
    code = models.CharField(max_length=20, unique=True)
    starts_on = models.DateField()
    ends_on = models.DateField()
    signup_deadline = models.DateTimeField(null=True, blank=True)
    observation_deadline = models.DateTimeField(null=True, blank=True)
    # Shown to faculty as the "evaluation form submission deadline".
    feedback_deadline = models.DateTimeField(null=True, blank=True)
    survey_deadline = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "semester"
        ordering = ["starts_on", "code"]
        constraints = [
            models.CheckConstraint(condition=Q(code__regex=r"\S"), name="semester_code_not_blank"),
            models.CheckConstraint(condition=Q(ends_on__gt=F("starts_on")), name="semester_dates_in_order"),
        ]

    def clean(self):
        super().clean()
        _required_text(self, "code")
        if isinstance(self.starts_on, date) and isinstance(self.ends_on, date):
            if self.ends_on <= self.starts_on:
                raise ValidationError({"ends_on": "The semester must end after it starts."})
            if self.pk and SectionMeeting.objects.filter(section__semester_id=self.pk).filter(
                Q(starts_on__lt=self.starts_on) | Q(starts_on__gt=self.ends_on)
                | Q(ends_on__lt=self.starts_on) | Q(ends_on__gt=self.ends_on)
            ).exists():
                raise ValidationError({"ends_on": "The semester must contain its existing meeting dates."})
        _aware_instant(self.signup_deadline, "signup_deadline")
        _aware_instant(self.observation_deadline, "observation_deadline")
        _aware_instant(self.feedback_deadline, "feedback_deadline")
        _aware_instant(self.survey_deadline, "survey_deadline")
        # Report every problem at once instead of one per save.
        errors = {}

        def add(field, message):
            errors.setdefault(field, []).append(message)

        signup, observation, feedback, survey = (
            self.signup_deadline, self.observation_deadline, self.feedback_deadline, self.survey_deadline)
        if signup and observation and observation <= signup:
            add("observation_deadline", "Observation deadline must follow sign-up deadline.")
        if observation and feedback and feedback <= observation:
            add("feedback_deadline", "Evaluation form deadline must follow observation deadline.")
        if signup and feedback and feedback <= signup:
            add("feedback_deadline", "Evaluation form deadline must follow sign-up deadline.")
        if signup and survey and survey <= signup:
            add("survey_deadline", "Survey deadline must follow sign-up deadline.")
        if observation and survey and survey <= observation:
            add("survey_deadline", "Survey deadline must follow the observation deadline, when surveys open.")
        if feedback and survey and survey < feedback:
            add("survey_deadline", "Survey deadline must be on or after the evaluation form deadline.")
        if isinstance(self.starts_on, date) and isinstance(self.ends_on, date):
            earliest = self.starts_on - timedelta(days=DEADLINE_SLACK_DAYS)
            latest = self.ends_on + timedelta(days=DEADLINE_SLACK_DAYS)
            for field, value in (("signup_deadline", signup), ("observation_deadline", observation),
                                 ("feedback_deadline", feedback), ("survey_deadline", survey)):
                if isinstance(value, datetime) and django_timezone.is_aware(value) and not earliest <= django_timezone.localdate(value) <= latest:
                    add(field, f"Choose a date between {date_format(earliest, 'F j, Y')} and {date_format(latest, 'F j, Y')} "
                               f"(within {DEADLINE_SLACK_DAYS} days of this semester).")
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return semester_display(self.code)


class Course(models.Model):
    course_id = models.BigAutoField(primary_key=True)
    source_provider = models.CharField(max_length=30, null=True, blank=True)
    source_id = models.CharField(max_length=100, null=True, blank=True)
    subject_prefix = models.CharField(max_length=20)
    course_number = models.CharField(max_length=20)
    title = models.CharField(max_length=200)
    course_level = models.IntegerField(null=True, blank=True, validators=[MinValueValidator(0)])
    department = models.CharField(max_length=100, null=True, blank=True)
    school = models.CharField(max_length=100, null=True, blank=True)
    source_checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "course"
        ordering = ["subject_prefix", "course_number", "course_id"]
        constraints = [
            models.UniqueConstraint(fields=["source_provider", "source_id"], name="course_unique_source"),
            models.CheckConstraint(condition=_source_pair_condition(), name="course_source_pair_complete"),
            models.CheckConstraint(condition=Q(subject_prefix__regex=r"\S"), name="course_prefix_not_blank"),
            models.CheckConstraint(condition=Q(course_number__regex=r"\S"), name="course_number_not_blank"),
            models.CheckConstraint(condition=Q(title__regex=r"\S"), name="course_title_not_blank"),
            models.CheckConstraint(
                condition=Q(course_level__isnull=True) | Q(course_level__gte=0),
                name="course_level_nonnegative",
            ),
        ]

    def clean(self):
        super().clean()
        _required_text(self, "subject_prefix", "course_number", "title")
        _clean_source_identity(self)

    def __str__(self):
        return f"{self.subject_prefix} {self.course_number}"


class Section(models.Model):
    section_id = models.BigAutoField(primary_key=True)
    course = models.ForeignKey(Course, on_delete=models.PROTECT, related_name="sections")
    semester = models.ForeignKey(Semester, on_delete=models.PROTECT, related_name="sections")
    number = models.CharField(max_length=20)
    class_number = models.CharField(max_length=50, null=True, blank=True)
    location = models.CharField(max_length=200, null=True, blank=True)
    modality = models.CharField(max_length=100, null=True, blank=True)
    activity_type = models.CharField(max_length=100, null=True, blank=True)
    enrollment_status = models.CharField(max_length=100, null=True, blank=True)
    source_provider = models.CharField(max_length=30, null=True, blank=True)
    source_id = models.CharField(max_length=100, null=True, blank=True)
    source_checked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "section"
        ordering = ["semester__starts_on", "course__subject_prefix", "course__course_number", "number"]
        constraints = [
            models.UniqueConstraint(fields=["course", "semester", "number"], name="section_unique_offering"),
            models.UniqueConstraint(fields=["source_provider", "source_id"], name="section_unique_source"),
            models.CheckConstraint(condition=_source_pair_condition(), name="section_source_pair_complete"),
            models.CheckConstraint(condition=Q(number__regex=r"\S"), name="section_number_not_blank"),
        ]

    def clean(self):
        super().clean()
        _required_text(self, "number")
        _clean_source_identity(self)
        if self.pk and self.semester_id:
            try:
                semester = self.semester
            except ObjectDoesNotExist:
                return
            if self.meetings.filter(
                Q(starts_on__lt=semester.starts_on) | Q(starts_on__gt=semester.ends_on)
                | Q(ends_on__lt=semester.starts_on) | Q(ends_on__gt=semester.ends_on)
            ).exists():
                raise ValidationError({"semester": "The semester must contain this section's existing meeting dates."})

    def __str__(self):
        return f"{self.course}.{self.number} ({self.semester})"


class SectionMeeting(models.Model):
    class Weekday(models.TextChoices):
        MONDAY = "monday", "Monday"
        TUESDAY = "tuesday", "Tuesday"
        WEDNESDAY = "wednesday", "Wednesday"
        THURSDAY = "thursday", "Thursday"
        FRIDAY = "friday", "Friday"
        SATURDAY = "saturday", "Saturday"
        SUNDAY = "sunday", "Sunday"

    meeting_id = models.BigAutoField(primary_key=True)
    section = models.ForeignKey(Section, on_delete=models.PROTECT, related_name="meetings")
    weekday = models.CharField(max_length=10, choices=Weekday.choices)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    starts_on = models.DateField(null=True, blank=True)
    ends_on = models.DateField(null=True, blank=True)
    timezone = models.CharField(max_length=50, null=True, blank=True)

    class Meta:
        db_table = "section_meeting"
        ordering = ["section_id", "weekday", "start_time", "meeting_id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(weekday__in=["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]),
                name="meeting_valid_weekday",
            ),
            models.CheckConstraint(
                condition=Q(start_time__isnull=True, end_time__isnull=True)
                | Q(start_time__isnull=False, end_time__isnull=False, end_time__gt=F("start_time")),
                name="meeting_times_in_order",
            ),
            models.CheckConstraint(
                condition=Q(starts_on__isnull=True) | Q(ends_on__isnull=True) | Q(ends_on__gte=F("starts_on")),
                name="meeting_dates_in_order",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        if (self.start_time is None) != (self.end_time is None):
            errors["end_time"] = "Provide both clock times, or leave both unknown."
        elif isinstance(self.start_time, time) and isinstance(self.end_time, time):
            if self.start_time.tzinfo is not None or self.end_time.tzinfo is not None:
                errors["start_time"] = "Keep local clock times separate from the timezone."
            elif self.end_time <= self.start_time:
                errors["end_time"] = "The meeting must end after it starts on the same day."
        if isinstance(self.starts_on, date) and isinstance(self.ends_on, date):
            if self.ends_on < self.starts_on:
                errors["ends_on"] = "The recurrence cannot end before it starts."
        if isinstance(self.timezone, str):
            self.timezone = self.timezone.strip() or None
        if self.timezone:
            try:
                ZoneInfo(self.timezone)
            except (ZoneInfoNotFoundError, ValueError):
                errors["timezone"] = "Use a recognized IANA timezone, or leave it unknown."
        if self.section_id:
            try:
                semester = self.section.semester
            except ObjectDoesNotExist:
                semester = None  # Field validation reports the missing parent.
            if semester is not None:
                for field in ("starts_on", "ends_on"):
                    value = getattr(self, field)
                    if isinstance(value, date) and not semester.starts_on <= value <= semester.ends_on:
                        errors[field] = "The recurrence date must fall within the section's semester."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.section}: {self.get_weekday_display()}"


class TeachingAssignment(models.Model):
    assignment_id = models.BigAutoField(primary_key=True)
    faculty = models.ForeignKey("faculty.Faculty", on_delete=models.PROTECT, related_name="teaching_assignments")
    section = models.ForeignKey(Section, on_delete=models.PROTECT, related_name="teaching_assignments")

    class Meta:
        db_table = "teaching_assignment"
        ordering = ["faculty_id", "section_id"]
        constraints = [
            models.UniqueConstraint(fields=["faculty", "section"], name="teaching_unique_faculty_section"),
        ]

    def __str__(self):
        return f"{self.faculty}: {self.section}"
