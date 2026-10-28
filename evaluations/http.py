"""Small shared boundary for authenticated workflow JSON endpoints."""

import json
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404

from observations.services import ObserverRequestError

from .authorization import WorkflowDenied
from .services import EnrollmentError, StatusTransitionError, positive_id


def workflow_api(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except (EnrollmentError, ObserverRequestError) as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        except StatusTransitionError as exc:
            return JsonResponse({"error": str(exc)}, status=409)
        except WorkflowDenied as exc:
            return JsonResponse({"error": str(exc) or "You do not have permission for this action."}, status=403)
    return wrapped


def json_body(request):
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise EnrollmentError("Send a valid JSON object.") from None
    if not isinstance(data, dict):
        raise EnrollmentError("Send a valid JSON object.")
    return data


def workflow_record(model, pk):
    pk = positive_id(pk, "Invalid workflow record identifier.")
    return get_object_or_404(model, pk=pk)
