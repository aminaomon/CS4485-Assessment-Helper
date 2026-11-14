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


class StripNullCharactersMiddleware:
    """Remove NUL characters from query-string values.

    PostgreSQL text columns cannot hold "\\x00", so a filter such as ?q=%00 raised a DataError (HTTP 500) on every
    page that searches or filters with a GET value. Form POSTs are already validated by Django's form fields.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if "\x00" in request.META.get("QUERY_STRING", "") or "%00" in request.META.get("QUERY_STRING", ""):
            cleaned = request.GET.copy()
            for key in list(cleaned.keys()):
                cleaned.setlist(key.replace("\x00", ""), [value.replace("\x00", "") for value in cleaned.getlist(key)])
                if "\x00" in key:
                    del cleaned[key]
            cleaned._mutable = False
            request.GET = cleaned
        return self.get_response(request)


class PrivatePageCacheMiddleware:
    """Tell browsers and proxies not to store pages shown to a signed-in user.

    Without this, the Back button after signing out (or on a shared computer) could redisplay private evaluation
    pages from the browser cache, and a re-opened tab showed stale forms that were then resubmitted.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and not response.has_header("Cache-Control"):
            from django.utils.cache import add_never_cache_headers, patch_cache_control
            add_never_cache_headers(response)
            patch_cache_control(response, private=True)
        return response
