"""Keep an assessment's assigned observation criteria and rating scale."""
from copy import deepcopy

from django.utils import timezone

from courses.models import Semester

from .models import EvaluationTemplate, ObservationReport, default_observation_criteria


def _current_snapshot(assessment, *, source):
    template = EvaluationTemplate.objects.filter(semester_id=assessment.cycle.semester_id).first()
    return {
        "criteria": deepcopy(template.criteria) if template else default_observation_criteria(),
        "maximum_rating": template.maximum_rating if template else 5,
        "template_id": template.pk if template else None,
        "template_updated_at": template.updated_at.isoformat() if template else None,
        "captured_at": timezone.now().isoformat(),
        "source": source,
    }


def _report_snapshot(report):
    return {
        "criteria": list(report.ratings),
        # Earlier reports did not save their original rating scale.
        "maximum_rating": None,
        "template_id": None,
        "template_updated_at": None,
        "captured_at": timezone.now().isoformat(),
        "source": "legacy_report",
    }


def bind_observation_template(assessment):
    """Save once while the caller holds the assessment lock in a transaction."""
    if assessment.observation_template_snapshot:
        return
    # Committee edits use the same semester lock, including template creation.
    Semester.objects.select_for_update().get(pk=assessment.cycle.semester_id)
    report = ObservationReport.objects.filter(assessment=assessment).first()
    assessment.observation_template_snapshot = (
        _report_snapshot(report) if report else _current_snapshot(assessment, source="assignment")
    )
    assessment.save(update_fields=["observation_template_snapshot"])


def observation_template(assessment):
    """Read saved criteria without changing records on a report-page request."""
    snapshot = assessment.observation_template_snapshot
    if not snapshot:
        # Migration covers existing assigned assessments. This fallback also
        # supports records created directly by fixtures outside the workflow.
        report = ObservationReport.objects.filter(assessment=assessment).first()
        snapshot = _report_snapshot(report) if report else _current_snapshot(assessment, source="unassigned")
    return deepcopy(snapshot["criteria"]), snapshot["maximum_rating"]
