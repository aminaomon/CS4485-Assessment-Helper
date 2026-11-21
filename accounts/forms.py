from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import Group
from django.core.validators import MaxLengthValidator
from django.db.models import Q
from django.utils.dateformat import format as date_format

from courses.models import Course, Semester
from evaluations.models import EvaluationCycle, SurveyConfiguration, EvaluationTemplate, default_observation_criteria, default_rating_labels
from faculty.models import Faculty

from . import roles
from .models import CommitteeAlert, FacultyAccountLink


def _save_roles(user, selected):
    existing = list(user.groups.exclude(name__in=roles.ALL_ROLES))
    application = [Group.objects.get_or_create(name=name)[0] for name in selected]
    user.groups.set(existing + application)


class FacultyRecordForm(forms.ModelForm):
    linked_account = forms.ModelChoiceField(queryset=get_user_model().objects.none(), required=False)

    class Meta:
        model = Faculty
        fields = ["display_name", "department", "school", "rank", "last_completed_evaluation"]
        widgets = {"last_completed_evaluation": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        users = get_user_model().objects.filter(groups__name=roles.FACULTY)
        self.fields["linked_account"].queryset = users.filter(Q(faculty_link__isnull=True) | Q(faculty_link__faculty=self.instance)).distinct() if self.instance.pk else users.filter(faculty_link__isnull=True)
        if self.instance.pk:
            self.fields["linked_account"].initial = FacultyAccountLink.objects.filter(faculty=self.instance).values_list("account_id", flat=True).first()


class AccountCreateForm(UserCreationForm):
    account_roles = forms.MultipleChoiceField(choices=[(role, role) for role in roles.ALL_ROLES], widget=forms.CheckboxSelectMultiple)

    class Meta(UserCreationForm.Meta):
        model = get_user_model()
        fields = ["username", "first_name", "last_name", "email"]

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = user.is_superuser or roles.ADMINISTRATOR in self.cleaned_data["account_roles"]
        if commit:
            user.save()
            _save_roles(user, self.cleaned_data["account_roles"])
        return user


class AccountEditForm(forms.ModelForm):
    account_roles = forms.MultipleChoiceField(choices=[(role, role) for role in roles.ALL_ROLES], widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = get_user_model()
        fields = ["username", "first_name", "last_name", "email", "is_active"]

    def __init__(self, *args, actor=None, **kwargs):
        self.actor = actor
        super().__init__(*args, **kwargs)
        self.fields["account_roles"].initial = sorted(roles.user_roles(self.instance))

    def clean(self):
        data = super().clean()
        if self.actor and self.instance.pk == self.actor.pk:
            if not data.get("is_active") or roles.ADMINISTRATOR not in data.get("account_roles", []):
                raise forms.ValidationError("Keep your own administrator account active and retain its Administrator role.")
        if self.instance.pk and FacultyAccountLink.objects.filter(account=self.instance).exists() and roles.FACULTY not in data.get("account_roles", []):
            raise forms.ValidationError("Unlink this account from its faculty record before removing its Faculty role.")
        return data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = user.is_superuser or roles.ADMINISTRATOR in self.cleaned_data["account_roles"]
        if commit:
            user.save()
            _save_roles(user, self.cleaned_data["account_roles"])
        return user


class CourseRecordForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ["subject_prefix", "course_number", "title", "department", "school", "course_level"]


class CycleRecordForm(forms.ModelForm):
    approve_early = forms.BooleanField(
        required=False, label="Override and evaluate again",
        help_text=(
            "Check this when this person is not due yet and you still want them evaluated this semester. "
            "After a request was already sent or finished, use Send another request. "
            "You can send another one as many times as you need. "
            "Assistant professors are normally due once a year. "
            "Associate and full professors are normally due every two years."
        ),
    )

    class Meta:
        model = EvaluationCycle
        fields = ["faculty", "semester", "due_date", "status"]
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        # A finished evaluation leaves the box off. Checking it on save is what starts that one over.
        if self._finished_evaluation():
            self.fields["approve_early"].initial = False
        else:
            self.fields["approve_early"].initial = bool(self.instance.pk and self.instance.early_approved_at)

    def _finished_evaluation(self):
        from evaluations.models import Assessment
        if not self.instance.pk:
            return False
        # Read the saved row. Validation may already have copied the posted status onto this instance.
        original = EvaluationCycle.objects.filter(pk=self.instance.pk).values_list("status", flat=True).first()
        if original == EvaluationCycle.Status.COMPLETE:
            return True
        return Assessment.objects.filter(cycle_id=self.instance.pk, status=Assessment.Status.COMPLETE).exists()

    def clean(self):
        cleaned = super().clean()
        faculty, semester = cleaned.get("faculty"), cleaned.get("semester")
        if self._finished_evaluation():
            return cleaned
        if faculty is not None and semester is not None and not cleaned.get("approve_early"):
            from evaluations.cycles import due_state
            from evaluations.models import Assessment
            state, anniversary = due_state(faculty, semester)
            if state == "not_due":
                signed_up = bool(self.instance.pk and Assessment.objects.filter(cycle_id=self.instance.pk).exists())
                if signed_up:
                    self.add_error(
                        "approve_early",
                        f"{faculty.display_name} already signed up under an early approval; "
                        "keep it ticked or cancel the evaluation first.",
                    )
                else:
                    self.add_error("approve_early", f"{faculty.display_name} is not due until {date_format(anniversary, 'F j, Y')}, so they "
                                   "could not sign up. Tick \u201cOverride and evaluate again\u201d to allow it this semester.")
        return cleaned

    def save(self, commit=True):
        from django.db import transaction
        from django.utils import timezone
        from evaluations.services import reopen_completed_evaluation
        self.restarted = False
        finished = self._finished_evaluation()
        with transaction.atomic():
            cycle = super().save(commit=False)
            if finished:
                if self.cleaned_data.get("approve_early") and commit:
                    if cycle.early_approved_at is None:
                        cycle.early_approved_at, cycle.early_approved_by = timezone.now(), self.actor
                    self.restarted = reopen_completed_evaluation(cycle)
                else:
                    cycle.status = EvaluationCycle.Status.COMPLETE
            elif self.cleaned_data.get("approve_early"):
                if cycle.early_approved_at is None:
                    cycle.early_approved_at, cycle.early_approved_by = timezone.now(), self.actor
            else:
                cycle.early_approved_at, cycle.early_approved_by = None, None
            if commit:
                cycle.save()
                if self.restarted:
                    from .notifications import notify_evaluation_reopened
                    notify_evaluation_reopened(cycle)
        return cycle


DATETIME_WIDGET = {"attrs": {"type": "datetime-local"}, "format": "%Y-%m-%dT%H:%M"}


SURVEY_INTRO_MAX_LENGTH = 2000


class LocalDateTimeField(forms.DateTimeField):
    """Datetime input with a plain-language message for clock-change (daylight saving) times."""

    def to_python(self, value):
        try:
            return super().to_python(value)
        except forms.ValidationError as error:
            if getattr(error, "code", None) == "ambiguous_timezone":
                raise forms.ValidationError(
                    "That time is skipped or repeated when the clocks change for daylight saving. "
                    "Choose a time at least an hour earlier or later.", code="ambiguous_timezone") from None
            raise


class SurveyConfigurationForm(forms.ModelForm):
    """Survey wording shown to faculty, plus the semester's survey deadline."""
    survey_deadline = LocalDateTimeField(
        required=False, label="Survey deadline",
        help_text="Faculty cannot submit the post-completion survey after this date and time. Leave blank to keep it open.",
        widget=forms.DateTimeInput(**DATETIME_WIDGET),
    )

    class Meta:
        model = SurveyConfiguration
        fields = ["system_experience", "overall_feedback"]
        labels = {
            "system_experience": "System Experience introduction (optional)",
            "overall_feedback": "Overall Feedback introduction (optional)",
        }
        help_texts = {
            "system_experience": "Shown above questions 1–8 (sign-up, navigation, documents, notifications and forms).",
            "overall_feedback": "Shown above questions 9–11 (satisfaction, what worked well and suggested improvements).",
        }
        widgets = {name: forms.Textarea(attrs={"rows": 3}) for name in fields}

    def __init__(self, *args, semester=None, **kwargs):
        self.semester = semester
        super().__init__(*args, **kwargs)
        if semester is not None and not self.is_bound:
            self.fields["survey_deadline"].initial = semester.survey_deadline
        # Intro texts are optional so the committee can set just the deadline; blank keeps the standard wording.
        for name in ("system_experience", "overall_feedback"):
            self.fields[name].required = False
            self.fields[name].max_length = SURVEY_INTRO_MAX_LENGTH
            self.fields[name].widget.attrs["maxlength"] = SURVEY_INTRO_MAX_LENGTH
            self.fields[name].validators.append(MaxLengthValidator(SURVEY_INTRO_MAX_LENGTH))
        self.order_fields(["survey_deadline", "system_experience", "overall_feedback"])

    def clean_survey_deadline(self):
        """Apply the semester's own deadline rules (order, form deadline, distance from the semester)."""
        import copy
        from django.core.exceptions import ValidationError
        value = self.cleaned_data.get("survey_deadline")
        if value and self.semester is not None:
            probe = copy.copy(self.semester)
            probe.survey_deadline = value
            try:
                probe.clean()
            except ValidationError as error:
                problems = getattr(error, "message_dict", {}).get("survey_deadline")
                if problems:
                    raise forms.ValidationError(problems) from None
        return value


class SemesterFilterForm(forms.Form):
    # No blank "---------" choice: every page always shows one semester (the current one by default).
    semester = forms.ModelChoiceField(
        queryset=Semester.objects.order_by("-starts_on"), required=False, empty_label=None, label="Semester",
        widget=forms.Select(attrs={"aria-label": "Semester"}),
    )


class LockoutAuthenticationForm(AuthenticationForm):
    """Sign-in form that explains a lockout instead of saying "wrong password"."""

    locked = False

    def clean(self):
        from . import security
        from .models import SecurityEvent

        username = self.cleaned_data.get("username")
        if username and security.is_locked(username):
            self.locked = True
            security.record(SecurityEvent.Event.LOGIN_BLOCKED, request=self.request, username=username)
            minutes = security.minutes_left(username)
            raise forms.ValidationError(
                f"Too many failed sign-in attempts. Try again in {minutes} minute{'s' if minutes != 1 else ''}, "
                "or ask an administrator to unlock your account.",
                code="locked",
            )
        return super().clean()


class SemesterDeadlinesForm(forms.ModelForm):
    """The three faculty-facing deadlines, plus the optional observation window."""

    class Meta:
        model = Semester
        fields = ["signup_deadline", "feedback_deadline", "survey_deadline", "observation_deadline"]
        labels = {
            "signup_deadline": "1. Sign-up deadline",
            "feedback_deadline": "2. Evaluation form submission deadline",
            "survey_deadline": "3. Survey deadline",
            "observation_deadline": "Observation window closes (optional)",
        }
        help_texts = {
            "signup_deadline": "Faculty cannot sign up or change availability after this time.",
            "feedback_deadline": "Observers submit the signed evaluation form, and observees complete their reflection and signature, by this time.",
            "survey_deadline": "Observees and observers submit the post-completion survey by this time. Late surveys are not accepted.",
            "observation_deadline": "Classroom observations should take place by this time. Surveys also open once it passes.",
        }
        widgets = {name: forms.DateTimeInput(**DATETIME_WIDGET) for name in fields}
        field_classes = {name: LocalDateTimeField for name in fields}


class CommitteeAlertForm(forms.ModelForm):
    """Faculty-to-committee message. The view sets the sender and faculty record."""

    send_email = forms.BooleanField(
        required=False, initial=True, label="Also email the committee",
        help_text="Committee members always see your message in their portal. Untick to skip the email copy.",
    )

    class Meta:
        model = CommitteeAlert
        fields = ["category", "assessment", "subject", "message"]
        labels = {"category": "What is this about?", "assessment": "Related evaluation or observation (optional)",
                  "message": "Details for the Assessment Committee"}
        widgets = {"message": forms.Textarea(attrs={"rows": 6, "maxlength": 4000}),
                   "subject": forms.TextInput(attrs={"maxlength": 160})}

    def __init__(self, *args, faculty=None, **kwargs):
        super().__init__(*args, **kwargs)
        from evaluations.models import Assessment
        related = Assessment.objects.filter(Q(faculty=faculty) | Q(observer_requests__candidate=faculty, observer_requests__status="accepted")).select_related(
            "faculty", "course", "cycle__semester").distinct() if faculty else Assessment.objects.none()
        self.fields["category"].choices = [("", "Choose a topic")] + list(CommitteeAlert.Category.choices)
        self.fields["assessment"].queryset = related
        self.fields["assessment"].required = False
        self.fields["assessment"].empty_label = "Not about a specific evaluation"
        self.fields["assessment"].label_from_instance = lambda a: (
            f"{'My evaluation' if a.faculty_id == getattr(faculty, 'pk', None) else 'Observing ' + a.faculty.display_name}"
            f" · {a.course or 'Course not selected'} · {a.cycle.semester}"
        )

    def clean_message(self):
        message = self.cleaned_data["message"].strip()
        if not 5 <= len(message) <= 4000:
            raise forms.ValidationError("Describe the issue in 5–4000 characters.")
        return message


class CommitteeAlertResolveForm(forms.Form):
    committee_note = forms.CharField(
        required=False, max_length=2000, label="Reply to faculty (optional)",
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class EvaluationTemplateForm(forms.Form):
    criteria_lines = forms.CharField(
        label="Observation criteria (one criterion per line)",
        help_text="Enter 1–20 distinct criteria. Each one is rated from 1 to 5. The scale stays at 5; you can rename the five labels below.",
        widget=forms.Textarea(attrs={"rows": 10}),
    )
    label_1 = forms.CharField(label="1", max_length=40)
    label_2 = forms.CharField(label="2", max_length=40)
    label_3 = forms.CharField(label="3", max_length=40)
    label_4 = forms.CharField(label="4", max_length=40)
    label_5 = forms.CharField(label="5", max_length=40)

    def __init__(self, *args, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        saved = instance.rating_labels if instance and instance.rating_labels else default_rating_labels()
        if not self.is_bound:
            self.initial["criteria_lines"] = "\n".join(instance.criteria if instance else default_observation_criteria())
            for number in range(1, 6):
                self.initial[f"label_{number}"] = saved.get(str(number), default_rating_labels()[str(number)])

    def clean_criteria_lines(self):
        lines = [line.strip() for line in self.cleaned_data["criteria_lines"].splitlines() if line.strip()]
        if not 1 <= len(lines) <= 20 or len(set(lines)) != len(lines) or any(len(line) > 160 for line in lines):
            raise forms.ValidationError("Enter 1–20 unique criteria, each at most 160 characters.")
        return lines

    def clean(self):
        cleaned = super().clean()
        labels = {}
        for number in range(1, 6):
            word = (cleaned.get(f"label_{number}") or "").strip()
            if not word or len(word) > 40:
                self.add_error(f"label_{number}", "Enter a label of 1 to 40 characters.")
            else:
                labels[str(number)] = word
        cleaned["rating_labels"] = labels
        return cleaned
