"""Authenticated enrollment/status endpoints, using the same rules as signup."""

from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .authorization import require_assessment_reader, require_faculty, require_workflow_actor
from .http import json_body, workflow_api, workflow_record
from .models import Assessment
from .services import EnrollmentError, change_assessment_status, enroll, evaluation_eligibility


def _assessment_payload(assessment):
    return {
        "id": assessment.pk,
        "status": assessment.status,
        "cycle_id": assessment.cycle_id,
        "section_ids": list(assessment.teaching_assignments.values_list("section_id", flat=True)),
    }


@workflow_api
@require_GET
def eligibility_api(request):
    faculty = require_faculty(request.user)
    decision = evaluation_eligibility(faculty)
    return JsonResponse({
        "allowed": decision.allowed, "reason": decision.reason,
        "cycle_id": decision.cycle.pk if decision.cycle is not None else None,
    })


@workflow_api
@require_POST
def enroll_api(request):
    require_faculty(request.user)
    data = json_body(request)
    assessment = enroll(
        request.user, data.get("course_id"), data.get("section_ids"),
        assessment_id=data.get("assessment_id"),
    )
    return JsonResponse(_assessment_payload(assessment), status=200 if data.get("assessment_id") is not None else 201)


@workflow_api
@require_http_methods(["GET", "POST"])
def assessment_status_api(request, assessment_id):
    assessment = workflow_record(Assessment, assessment_id)
    if request.method == "GET":
        require_assessment_reader(request.user, assessment)
    else:
        require_workflow_actor(request.user, assessment)
        data = json_body(request)
        if not isinstance(data.get("expected_status"), str):
            raise EnrollmentError("Include the expected current evaluation status.")
        assessment = change_assessment_status(
            request.user, assessment, data.get("status"), expected_status=data["expected_status"],
        )
    return JsonResponse(_assessment_payload(assessment))
