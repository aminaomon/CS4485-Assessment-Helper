"""Committee-only controls for observation criteria, deadlines and reminders."""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as date_format
from django.views.decorators.http import require_POST

from accounts import roles
from accounts.decorators import role_required
from accounts.forms import EvaluationTemplateForm, SemesterDeadlinesForm
from accounts.notifications import send_semester_reminders, send_survey_requests
from courses.models import Semester
from evaluations.models import EvaluationTemplate


@role_required(roles.ASSESSMENT_COMMITTEE)
def edit_template(request, semester_id):
    semester = get_object_or_404(Semester, pk=semester_id)
    existing = EvaluationTemplate.objects.filter(semester=semester).first()
    form = EvaluationTemplateForm(request.POST or None, instance=existing)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            Semester.objects.select_for_update().get(pk=semester.pk)
            template, _ = EvaluationTemplate.objects.update_or_create(
                semester=semester,
                defaults={"criteria": form.cleaned_data["criteria_lines"],
                          "maximum_rating": 5,
                          "rating_labels": form.cleaned_data["rating_labels"],
                          "updated_by": request.user},
            )
            template.full_clean()
        messages.success(request, "Observation criteria and ratings updated.")
        return redirect(reverse("accounts:committee_dashboard") + f"?semester={semester.pk}")
    return render(request, "accounts/management_form.html", {
        "heading": "Evaluation criteria & ratings",
        "description": f"Approved observation criteria for {semester}. Ratings stay 1 through 5. You can rename the five labels for this semester.",
        "form": form, "back_route": "accounts:committee_dashboard",
    })


@role_required(roles.ASSESSMENT_COMMITTEE)
def edit_deadlines(request, semester_id):
    semester = get_object_or_404(Semester, pk=semester_id)
    form = SemesterDeadlinesForm(request.POST or None, instance=semester)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Sign-up, evaluation form and survey deadlines updated.")
        return redirect(reverse("accounts:committee_dashboard") + f"?semester={semester.pk}")
    return render(request, "accounts/management_form.html", {
        "heading": "Evaluation deadlines", "description": f"Semester {semester}",
        "form": form, "back_route": "accounts:committee_dashboard",
    })


@role_required(roles.ASSESSMENT_COMMITTEE)
@require_POST
def send_reminders(request, semester_id):
    semester = get_object_or_404(Semester, pk=semester_id)
    send_semester_reminders(semester, manual=True)
    messages.success(request, "Due/overdue evaluation reminders have been saved to the faculty notification inboxes. Email is attempted for users with an address.")
    return redirect(reverse("accounts:committee_dashboard") + f"?semester={semester.pk}")


@role_required(roles.ASSESSMENT_COMMITTEE)
@require_POST
def send_survey_requests_view(request, semester_id):
    semester = get_object_or_404(Semester, pk=semester_id)
    deadline = semester.observation_deadline
    if deadline is None or timezone.now() < deadline:
        when = date_format(timezone.localtime(deadline), "M j, Y") if deadline else "a date is set"
        messages.error(request, f"Survey requests open after the observation deadline ({when}).")
        return redirect(reverse("accounts:committee_dashboard") + f"?semester={semester.pk}")
    sent = send_survey_requests(semester)
    messages.success(request, f"Survey requests saved for {sent} people who have not submitted yet.")
    return redirect(reverse("accounts:committee_dashboard") + f"?semester={semester.pk}")
