from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import Group
from django.db.models import Q

from courses.models import Course, Semester
from evaluations.models import EvaluationCycle, SurveyConfiguration, EvaluationTemplate, default_observation_criteria
from faculty.models import Faculty

from . import roles
from .models import FacultyAccountLink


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
    class Meta:
        model = EvaluationCycle
        fields = ["faculty", "semester", "due_date", "status"]
        widgets = {"due_date": forms.DateInput(attrs={"type": "date"})}


class SurveyConfigurationForm(forms.ModelForm):
    class Meta:
        model = SurveyConfiguration
        fields = ["system_experience", "overall_feedback"]
        widgets = {name: forms.Textarea(attrs={"rows": 4}) for name in fields}


class SemesterFilterForm(forms.Form):
    semester = forms.ModelChoiceField(queryset=Semester.objects.all(), required=False)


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
    class Meta:
        model = Semester
        fields = ["signup_deadline", "observation_deadline", "feedback_deadline"]
        widgets = {
            name: forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")
            for name in fields
        }


class EvaluationTemplateForm(forms.Form):
    criteria_lines = forms.CharField(
        label="Observation criteria (one criterion per line)",
        help_text="Enter 1–20 distinct criteria in the order the Observer should rate them.",
        widget=forms.Textarea(attrs={"rows": 10}),
    )
    maximum_rating = forms.IntegerField(min_value=2, max_value=10, initial=5, label="Highest allowed rating")

    def __init__(self, *args, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            self.initial["criteria_lines"] = "\n".join(instance.criteria if instance else default_observation_criteria())
            self.initial["maximum_rating"] = instance.maximum_rating if instance else 5

    def clean_criteria_lines(self):
        lines = [line.strip() for line in self.cleaned_data["criteria_lines"].splitlines() if line.strip()]
        if not 1 <= len(lines) <= 20 or len(set(lines)) != len(lines) or any(len(line) > 160 for line in lines):
            raise forms.ValidationError("Enter 1–20 unique criteria, each at most 160 characters.")
        return lines
