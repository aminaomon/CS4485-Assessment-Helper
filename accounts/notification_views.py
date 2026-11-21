"""Faculty, Committee, and Administrator notification inbox."""
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import Http404
from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from evaluations.authorization import own_faculty_id

from .models import WorkflowNotification
from .notification_threads import threads_for_inbox
from .notifications import resolved_action_url
from .workspace_context import workspace_context

THREAD_AUDIENCES = {"committee", "observee", "observer", "general", "event"}
# Page the grouped cards. Mark all read still covers every page, and the bell
# counts every unread thread, not just the ones on this page.
PAGE_SIZE = 50
SHORT_PILLS = {"Needs action", "Complete", "Closed", "Cancelled"}


@login_required
def inbox(request):
    """One card per person and cycle. The card shows who they are and the latest update. Earlier updates open in the panel under it."""
    notices = list(
        WorkflowNotification.objects.filter(recipient=request.user).select_related(
            "cycle__faculty", "cycle__semester", "cycle__assessment__course",
        ).order_by("-created_at")
    )
    threads = threads_for_inbox(request.user, notices, viewer_faculty_id=own_faculty_id(request.user))
    for thread in threads:
        thread["show_pill"] = thread["pill"] in SHORT_PILLS
    page = Paginator(threads, PAGE_SIZE).get_page(request.GET.get("page"))
    context = workspace_context(request)
    context.update(threads=page, page_obj=page)
    return render(request, "accounts/notifications.html", context)


@login_required
@require_POST
def mark_read(request, notice_id):
    notice = get_object_or_404(WorkflowNotification, pk=notice_id, recipient=request.user)
    if notice.read_at is None:
        notice.read_at = timezone.now()
        notice.save(update_fields=["read_at"])
    return redirect("accounts:notifications")


@login_required
@require_POST
def mark_all_read(request):
    WorkflowNotification.objects.filter(recipient=request.user, read_at__isnull=True).update(read_at=timezone.now())
    return redirect("accounts:notifications")


@login_required
@require_POST
def mark_thread_read(request, cycle_id, audience):
    """Mark every unread notice in one parent row. Only the signed-in user's rows."""
    if audience not in THREAD_AUDIENCES:
        raise Http404
    notices = WorkflowNotification.objects.filter(recipient=request.user, read_at__isnull=True)
    if cycle_id == 0 or audience == "general":
        notices = notices.filter(cycle__isnull=True)
    elif audience == "event":
        notices = notices.filter(cycle_id=cycle_id, audience="")
    else:
        notices = notices.filter(cycle_id=cycle_id, audience=audience)
    notices.update(read_at=timezone.now())
    return redirect("accounts:notifications")


GONE_MESSAGE = ("The item this notification points to is no longer available. It may have been cancelled, "
                "reassigned, or removed. Your current tasks are listed on your dashboard.")


def _target_exists(path):
    """True when the linked page resolves and the record it shows still exists."""
    from evaluations.models import Assessment, SurveyResponse
    try:
        match = resolve(path.split("#", 1)[0].split("?", 1)[0])
    except Resolver404:
        return False
    if "assessment_id" in match.kwargs:
        return Assessment.objects.filter(pk=match.kwargs["assessment_id"]).exists()
    if "response_id" in match.kwargs:
        return SurveyResponse.objects.filter(pk=match.kwargs["response_id"]).exists()
    return True


def _document_step_open(user, document):
    """The reflection form and the sign page only work in their own status."""
    from evaluations.models import Assessment
    from evaluations.presentation import faculty_evaluation_summary
    from .faculty_link import FacultyLinkError, get_faculty_for_user
    try:
        faculty = get_faculty_for_user(user)
    except FacultyLinkError:
        return False
    assessment = faculty_evaluation_summary(faculty).get("assessment")
    if assessment is None:
        return False
    expected = Assessment.Status.FORM_PENDING if document == "form" else Assessment.Status.SIGNATURE_PENDING
    return assessment.status == expected


def _invite_still_listed(offer_id):
    """The invitation card is on Observation requests only while it can still be answered or chosen."""
    from observations.models import ObserverOffer
    offer = ObserverOffer.objects.filter(pk=offer_id).only("status").first()
    if offer is None:
        return False
    return offer.status in (ObserverOffer.Status.PENDING, ObserverOffer.Status.ACCEPTED)


def _step_still_open(user, target):
    """False when the link is a finished form step or an invitation card that is no longer on the page.

    Those form pages answer a late POST with 409. Opening the notice should explain that
    instead of sending the faculty member there.
    """
    path, _, fragment = target.partition("#")
    try:
        match = resolve(path.split("?", 1)[0])
    except Resolver404:
        return True
    if match.url_name == "evaluation_form":
        return _document_step_open(user, "form")
    if match.url_name == "evaluation_review":
        return _document_step_open(user, "review")
    prefix = "candidate-invitation-"
    if fragment.startswith(prefix) and fragment[len(prefix):].isdigit():
        return _invite_still_listed(int(fragment[len(prefix):]))
    return True


@login_required
def open_notification(request, notice_id):
    """Follow a notification link, explaining (instead of a bare 404 or 409) when its step is gone."""
    notice = get_object_or_404(WorkflowNotification, pk=notice_id, recipient=request.user)
    if notice.read_at is None:
        notice.read_at = timezone.now()
        notice.save(update_fields=["read_at"])
    target = resolved_action_url(notice)
    if not target or not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect("accounts:notifications")
    if not _target_exists(target) or not _step_still_open(request.user, target):
        messages.info(request, GONE_MESSAGE)
        return redirect("accounts:notifications")
    return redirect(target)
