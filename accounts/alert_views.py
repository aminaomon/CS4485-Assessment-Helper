"""Faculty can alert the Assessment Committee at any time; the committee works the alerts inbox."""
from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import roles
from .decorators import role_required
from .faculty_link import FacultyLinkError
from .forms import CommitteeAlertForm, CommitteeAlertResolveForm
from .models import CommitteeAlert
from .notifications import notify_committee, notify_faculty
from .views import _faculty_context

ALERT_FILTERS = (("open", "Open"), ("resolved", "Resolved"), ("all", "All"))


def notify_committee_of_alert(alert, *, email=True):
    """In-app notice for every active committee member; email follows when an address is on file."""
    return notify_committee(
        key=f"committee-alert:{alert.pk}", title=f"Faculty alert: {alert.get_category_display()}",
        message=f"{alert.faculty.display_name} wrote: {alert.subject}\n\n{alert.message}",
        action_url=reverse("accounts:committee_alerts") + f"#alert-{alert.pk}", email=email,
    )


@role_required(roles.FACULTY)
def contact_committee(request):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return render(request, "accounts/faculty_unlinked.html", status=403)
    faculty = context["faculty"]
    initial = {"category": request.GET.get("category", "")} if request.method == "GET" else None
    form = CommitteeAlertForm(request.POST or None, faculty=faculty, initial=initial)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            alert = form.save(commit=False)
            alert.submitted_by, alert.faculty = request.user, faculty
            alert.save()
            notify_committee_of_alert(alert, email=form.cleaned_data.get("send_email", False))
        messages.success(request, "Your message was sent to the Assessment Committee. You will see their reply here.")
        return redirect("accounts:contact_committee")
    context.update({
        "faculty_page": "contact", "form": form,
        "alerts": CommitteeAlert.objects.filter(faculty=faculty).select_related("assessment__course", "resolved_by")[:25],
    })
    return render(request, "accounts/faculty_contact_committee.html", context)


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_alerts(request):
    selected = request.GET.get("status", "open")
    selected = selected if selected in dict(ALERT_FILTERS) else "open"
    rows = CommitteeAlert.objects.select_related("faculty", "submitted_by", "assessment__course", "assessment__faculty", "resolved_by")
    if selected != "all":
        rows = rows.filter(status=selected)
    return render(request, "accounts/committee_alerts.html", {
        "alerts": rows[:200], "filters": ALERT_FILTERS, "selected": selected,
        "open_count": CommitteeAlert.objects.filter(status=CommitteeAlert.Status.OPEN).count(),
        "resolve_form": CommitteeAlertResolveForm(),
    })


@role_required(roles.ASSESSMENT_COMMITTEE)
@require_POST
def committee_alert_resolve(request, alert_id):
    alert = get_object_or_404(CommitteeAlert, pk=alert_id)
    form = CommitteeAlertResolveForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Keep the reply under 2000 characters.")
    elif request.POST.get("action") == "reopen":
        alert.status, alert.resolved_at, alert.resolved_by = CommitteeAlert.Status.OPEN, None, None
        alert.save(update_fields=["status", "resolved_at", "resolved_by"])
        messages.success(request, "Alert reopened.")
    else:
        alert.status = CommitteeAlert.Status.RESOLVED
        alert.resolved_at, alert.resolved_by = timezone.now(), request.user
        alert.committee_note = form.cleaned_data["committee_note"].strip() or alert.committee_note
        alert.save(update_fields=["status", "resolved_at", "resolved_by", "committee_note"])
        reply = f" Committee reply: {alert.committee_note}" if alert.committee_note else ""
        notify_faculty(alert.faculty, key=f"committee-alert:{alert.pk}:resolved:{alert.resolved_at:%Y%m%d%H%M%S}",
                       title="The Assessment Committee responded",
                       message=f"Your message \u201c{alert.subject}\u201d was marked resolved.{reply}",
                       action_url=reverse("accounts:contact_committee"))
        messages.success(request, "Alert marked resolved and the faculty member was notified.")
    back = request.POST.get("return_status", "open")
    return redirect(reverse("accounts:committee_alerts") + f"?status={back if back in dict(ALERT_FILTERS) else 'open'}")
