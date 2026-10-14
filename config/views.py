from django.http import JsonResponse


def health(request):
    """Process health only; does not assert database or migration readiness."""
    return JsonResponse({"status": "ok"})
