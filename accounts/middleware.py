from . import security
from .models import SecurityEvent


class SecurityAuditMiddleware:
    """Log every 403 (wrong role, someone else's record, workflow denial)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.status_code == 403:
            user = getattr(request, "user", None)
            security.record(
                SecurityEvent.Event.PERMISSION_DENIED, request=request,
                user=user if user is not None and user.is_authenticated else None,
                detail=f"{request.method} request refused",
            )
        return response
