"""Faculty can alert the Assessment Committee at any time; the committee works the alerts inbox."""
from datetime import timedelta

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from evaluations.missed import MISSABLE_STATUSES

from . import roles
from .decorators import role_required
from .faculty_link import FacultyLinkError
from .forms import CommitteeAlertForm, CommitteeAlertResolveForm
from .models import CommitteeAlert
from .notifications import notify_committee, notify_faculty
from .views import _faculty_context

ALERT_FILTERS = (("open", "Open"), ("resolved", "Resolved"), ("all", "All"))

# Each alert notifies (and may email) the whole committee, so a sender is limited and exact repeats are merged.
ALERT_RATE_LIMIT = 5
ALERT_RATE_WINDOW = timedelta(hours=1)
ALERT_DUPLICATE_WINDOW = timedelta(minutes=10)


def alert_throttle(user, faculty, *, subject=None, message=None):
    """Call inside a transaction. Returns ("duplicate", alert), ("limited", None) or (None, None).

    Locks the faculty row so simultaneous submissions from several tabs are counted one at a time.
    """
    from faculty.models import Faculty
    Faculty.objects.select_for_update().filter(pk=faculty.pk).first()
    now = timezone.now()
    duplicate = None if subject is None else CommitteeAlert.objects.filter(
        faculty=faculty, status=CommitteeAlert.Status.OPEN, created_at__gte=now - ALERT_DUPLICATE_WINDOW,
        subject__iexact=subject.strip(), message__iexact=(message or "").strip(),
    ).first()
    if duplicate is not None:
        return "duplicate", duplicate
    if CommitteeAlert.objects.filter(submitted_by=user, created_at__gte=now - ALERT_RATE_WINDOW).count() >= ALERT_RATE_LIMIT:
        return "limited", None
    return None, None


LIMIT_MESSAGE = (f"You have sent {ALERT_RATE_LIMIT} messages to the committee in the last hour. Please wait for a reply "
                 "or add details to an earlier message before sending another.")
DUPLICATE_MESSAGE = "The committee already has this message (sent a few minutes ago). They will reply here."


def notify_committee_of_alert(alert, *, email=True):
    """In-app notice for every active committee member; email follows when an address is on file."""
    cycle = alert.assessment.cycle if alert.assessment_id else None
    return notify_committee(
        key=f"committee-alert:{alert.pk}", title=f"Faculty alert: {alert.get_category_display()}",
        message=f"{alert.faculty.display_name} wrote: {alert.subject}\n\n{alert.message}",
        action_url=reverse("accounts:committee_alerts") + f"#alert-{alert.pk}", email=email,
        cycle=cycle, audience="committee", needs_action=True,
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
            state, _ = alert_throttle(request.user, faculty, subject=form.cleaned_data["subject"], message=form.cleaned_data["message"])
            if state is None:
                alert = form.save(commit=False)
                alert.submitted_by, alert.faculty = request.user, faculty
                alert.save()
                notify_committee_of_alert(alert, email=form.cleaned_data.get("send_email", False))
        if state == "duplicate":
            messages.info(request, DUPLICATE_MESSAGE)
            return redirect("accounts:contact_committee")
        if state == "limited":
            form.add_error(None, LIMIT_MESSAGE)
        else:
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
    from courses.models import Course
    from .workspace_views import course_choices, picked_course, search_terms, search_tokens
    rows = CommitteeAlert.objects.select_related("faculty", "submitted_by", "assessment__course", "assessment__faculty", "resolved_by")
    if selected != "all":
        rows = rows.filter(status=selected)
    query = search_terms(request)
    courses = Course.objects.filter(evaluation_signups__committee_alerts__isnull=False).distinct().order_by(
        "subject_prefix", "course_number", "title")
    missing = CommitteeAlert.objects.filter(Q(assessment__isnull=True) | Q(assessment__course__isnull=True)).exists()
    course_filters = course_choices(courses, include_none=missing)
    course = picked_course(request, course_filters)
    total = rows.count()
    if course == "none":
        rows = rows.filter(Q(assessment__isnull=True) | Q(assessment__course__isnull=True))
    elif course:
        rows = rows.filter(assessment__course_id=course)
    if query:
        narrowed = Q()
        for term in search_tokens(query):
            narrowed &= (
                Q(faculty__display_name__icontains=term) | Q(submitted_by__email__icontains=term) |
                Q(subject__icontains=term) | Q(message__icontains=term) | Q(category__icontains=term)
            )
        rows = rows.filter(narrowed)
    context = {
        "alerts": rows[:200], "alert_total": total, "query": query, "course": course, "course_filters": course_filters,
        "filters": ALERT_FILTERS, "selected": selected,
        "open_count": CommitteeAlert.objects.filter(status=CommitteeAlert.Status.OPEN).count(),
        "resolve_form": CommitteeAlertResolveForm(), "missable_statuses": sorted(MISSABLE_STATUSES),
        "live_mode": "fetch" if query or course else "client",
    }
    template = "accounts/_alert_live_results.html" if request.headers.get("X-Live-Search") == "1" else "accounts/committee_alerts.html"
    return render(request, template, context)


@role_required(roles.ASSESSMENT_COMMITTEE)
@require_POST
def committee_alert_resolve(request, alert_id):
    alert = get_object_or_404(CommitteeAlert.objects.select_related("assessment"), pk=alert_id)
    back = request.POST.get("return_status", "open")
    back = back if back in dict(ALERT_FILTERS) else "open"
    from evaluations.authorization import WorkflowDenied, own_faculty_id
    own = own_faculty_id(request.user)
    if own is not None and (alert.faculty_id == own or (alert.assessment is not None and alert.assessment.faculty_id == own)):
        raise WorkflowDenied("You can't resolve an alert about yourself or your own evaluation. Another committee member will handle it.")
    form = CommitteeAlertResolveForm(request.POST)
    action = request.POST.get("action")
    if action not in ("resolve", "reopen"):
        messages.error(request, "Choose whether to resolve or reopen the alert.")
    elif not form.is_valid():
        messages.error(request, "Keep the reply under 2000 characters.")
    elif action == "reopen" and alert.status == CommitteeAlert.Status.OPEN:
        messages.info(request, "This alert is already open.")
    elif action == "resolve" and alert.status == CommitteeAlert.Status.RESOLVED:
        messages.error(request, "This alert was already resolved (possibly in another tab). Reopen it first to change the reply.")
    elif action == "reopen":
        alert.status, alert.resolved_at, alert.resolved_by = CommitteeAlert.Status.OPEN, None, None
        alert.save(update_fields=["status", "resolved_at", "resolved_by"])
        messages.success(request, "Alert reopened.")
    else:
        marked_missed = False
        if request.POST.get("mark_missed") == "on":
            from evaluations.missed import MissedObservationError, can_mark_missed, record_observation_issue
            if alert.category != CommitteeAlert.Category.OBSERVATION_NOT_HELD or not can_mark_missed(alert.assessment):
                messages.error(request, "Only an “observation did not take place” alert about a scheduled observation can mark it missed.")
                return redirect(reverse("accounts:committee_alerts") + f"?status={back}")
            try:
                record_observation_issue(alert.assessment, reason=alert.message)
            except MissedObservationError as exc:
                messages.error(request, str(exc))
                return redirect(reverse("accounts:committee_alerts") + f"?status={back}")
            marked_missed = True
        alert.status = CommitteeAlert.Status.RESOLVED
        alert.resolved_at, alert.resolved_by = timezone.now(), request.user
        alert.committee_note = form.cleaned_data["committee_note"].strip() or alert.committee_note
        alert.save(update_fields=["status", "resolved_at", "resolved_by", "committee_note"])
        reply = f" Committee reply: {alert.committee_note}" if alert.committee_note else ""
        if marked_missed:
            reply += " The committee marked the observation as missed and will arrange next steps."
            if alert.assessment.faculty_id != alert.faculty_id:
                from .notifications import notify_observee
                notify_observee(alert.assessment, stage=f"marked-missed-{alert.pk}",
                                message="The Assessment Committee marked your observation as missed. They will contact you about rescheduling.")
        notify_faculty(alert.faculty, key=f"committee-alert:{alert.pk}:resolved:{alert.resolved_at:%Y%m%d%H%M%S}",
                       title="The Assessment Committee responded",
                       message=f"Your message \u201c{alert.subject}\u201d was marked resolved.{reply}",
                       action_url=reverse("accounts:contact_committee"),
                       cycle=alert.assessment.cycle if alert.assessment_id else None, audience="observee")
        messages.success(request, "Observation marked missed (evaluation now overdue), alert resolved and the faculty member notified."
                         if marked_missed else "Alert marked resolved and the faculty member was notified.")
    return redirect(reverse("accounts:committee_alerts") + f"?status={back}")
