"""One "observation did not take place" path shared by observees, observers and the committee.

Reporting a missed observation records the reason, marks the evaluation as missed, moves an evaluation that was
waiting on the observation to Overdue (the committee then resumes scheduling or releases the observer), and leaves a
Faculty alert in the committee inbox so it is tracked and answered in one place.
"""
from django.db import transaction

from .models import Assessment
from .services import _lock_assessment, _transition_locked

MISSABLE_STATUSES = {Assessment.Status.OBSERVER_ASSIGNED, Assessment.Status.OBSERVATION_SCHEDULED}
ISSUE_ONLY_STATUSES = {
    Assessment.Status.FORM_PENDING, Assessment.Status.SIGNATURE_PENDING, Assessment.Status.COMPLETE,
    Assessment.Status.OVERDUE,
}


class MissedObservationError(ValueError):
    pass


def can_mark_missed(assessment):
    return assessment is not None and assessment.status in MISSABLE_STATUSES


@transaction.atomic
def record_observation_issue(assessment, *, reason, document=None):
    """Store the issue; returns (assessment, missed) where missed says the evaluation moved to Overdue."""
    current = _lock_assessment(assessment)
    missed = current.status in MISSABLE_STATUSES
    if not (missed or current.status in ISSUE_ONLY_STATUSES):
        raise MissedObservationError("A confirmed observation is required before reporting an issue.")
    current.observation_missed = current.observation_missed or missed
    current.observation_missed_reason = reason
    fields = ["observation_missed", "observation_missed_reason", "updated_at"]
    if document is not None:
        current.issue_document = document
        fields.append("issue_document")
    current.save(update_fields=fields)
    if missed:
        _transition_locked(current, Assessment.Status.OVERDUE)
    return current, missed
