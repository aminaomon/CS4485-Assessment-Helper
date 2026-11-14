"""Faculty, Committee, and Administrator notification inbox."""
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import Http404
from django.urls import Resolver404, resolve
from django.utils.http import url_has_allowed_host_and_scheme
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from .models import WorkflowNotification
from .workspace_context import workspace_context


@login_required
def inbox(request):
    context = workspace_context(request)
    context["notifications"] = WorkflowNotification.objects.filter(recipient=request.user).order_by("-created_at")[:100]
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


@login_required
def open_notification(request, notice_id):
    """Follow a notification link, explaining (instead of a bare 404) when its record no longer exists."""
    notice = get_object_or_404(WorkflowNotification, pk=notice_id, recipient=request.user)
    target = notice.action_url
    if not target or not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect("accounts:notifications")
    if not _target_exists(target):
        messages.info(request, GONE_MESSAGE)
        return redirect("accounts:notifications")
    return redirect(target)
