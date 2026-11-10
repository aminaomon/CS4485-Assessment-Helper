"""Faculty, Committee, and Administrator notification inbox."""
from django.contrib.auth.decorators import login_required
from django.http import Http404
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
