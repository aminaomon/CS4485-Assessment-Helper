"""Observer request records and actions; no candidate picker or invitation UI."""

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from evaluations.authorization import require_owner, require_request_actor
from evaluations.http import json_body, workflow_api, workflow_record
from evaluations.models import Assessment
from evaluations.services import EnrollmentError

from .models import ObserverRequest
from .services import create_observer_request, get_observer_request, list_observer_requests, update_observer_request


@workflow_api
@require_http_methods(["GET", "POST"])
def observer_requests_api(request, assessment_id):
    assessment = workflow_record(Assessment, assessment_id)
    if request.method == "GET":
        return JsonResponse({"requests": list_observer_requests(request.user, assessment)})
    require_owner(request.user, assessment)
    data = json_body(request)
    row = create_observer_request(request.user, assessment, data.get("candidate_id"))
    return JsonResponse(get_observer_request(request.user, row.pk), status=201)


@workflow_api
@require_http_methods(["GET", "POST"])
def observer_request_api(request, request_id):
    row = workflow_record(ObserverRequest, request_id)
    if request.method == "GET":
        return JsonResponse(get_observer_request(request.user, row.pk))
    data = json_body(request)
    require_request_actor(request.user, row, data.get("status"))
    if "candidate_id" in data or "assessment_id" in data:
        raise EnrollmentError("A request's assessment and candidate cannot be changed.")
    row = update_observer_request(request.user, row, data.get("status"))
    return JsonResponse({"id": row.pk, "assessment_id": row.assessment_id, "status": row.status})
