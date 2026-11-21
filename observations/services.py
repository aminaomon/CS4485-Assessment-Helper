"""Authorized observer requests with atomic assessment/request transitions."""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from evaluations.authorization import WorkflowDenied, request_read_scope, require_request_actor, require_workflow_actor
from evaluations.models import Assessment
from evaluations.services import EnrollmentError, _lock_assessment, _transition_locked, positive_id, reference_time
from faculty.models import Faculty

from .models import ObserverOffer, ObserverRequest


class ObserverRequestError(Exception):
    """Invalid input or an observer workflow conflict, safe to show to the actor."""


def _candidate_id(value):
    try:
        return positive_id(value, "Select an existing observer faculty record.")
    except EnrollmentError as exc:
        raise ObserverRequestError(str(exc)) from None


def _payload(row, scope):
    # The observee sees a declined outcome without the colleague's identity.
    reveal = scope != "owner" or row.status != ObserverRequest.Status.DECLINED
    return {
        "id": row.pk,
        "assessment_id": row.assessment_id,
        "candidate_id": row.candidate_id if reveal else None,
        "candidate_name": row.candidate.display_name if reveal else None,
        "status": row.status,
        "sent_at": row.sent_at,
        "answered_at": row.answered_at,
        "expires_at": row.expires_at,
    }


def list_observer_requests(user, assessment):
    current = Assessment.objects.get(pk=assessment.pk)
    scope, faculty = request_read_scope(user, current)
    rows = ObserverRequest.objects.filter(assessment=current).select_related("candidate")
    if scope == "candidate":
        rows = rows.filter(candidate=faculty, status__in=["pending", "accepted"])
        if not rows.exists():
            raise WorkflowDenied("You cannot view this evaluation's observer requests.")
    return [_payload(row, scope) for row in rows]


def get_observer_request(user, request_id):
    row = ObserverRequest.objects.select_related("assessment", "candidate").get(pk=request_id)
    scope, faculty = request_read_scope(user, row.assessment)
    if scope == "candidate" and (row.candidate_id != faculty.pk or row.status not in ("pending", "accepted")):
        raise WorkflowDenied("You cannot view this observer request.")
    return _payload(row, scope)


@transaction.atomic
def create_observer_request(user, assessment, candidate_id, *, at=None):
    current = _lock_assessment(assessment)
    # The Assessment Committee coordinates observers; the owner may still request.
    require_workflow_actor(user, current)
    if current.status != Assessment.Status.CANDIDATES_READY:
        raise ObserverRequestError("An observer can only be requested while candidates are ready.")
    if current.availability_options:
        raise ObserverRequestError("Use the multi-observer invitation workflow and observee selection for a signup with proposed observation times.")
    candidate = Faculty.objects.filter(pk=_candidate_id(candidate_id)).first()
    if candidate is None:
        raise ObserverRequestError("Select an existing observer faculty record.")
    if candidate.pk == current.faculty_id:
        raise ObserverRequestError("The observer cannot be the faculty member being evaluated.")
    if candidate.pk not in {person.pk for person in eligible_observers(current, as_of=timezone.localdate(at) if at else None)}:
        raise ObserverRequestError("The selected faculty member is not an eligible observer for this evaluation.")
    if ObserverRequest.objects.filter(assessment=current, status__in=["pending", "accepted"]).exists():
        raise ObserverRequestError("This assessment already has an active observer request.")
    instant = reference_time(at)
    try:
        with transaction.atomic():
            row = ObserverRequest.objects.create(
                assessment=current, candidate=candidate, created_by=user,
                sent_at=instant, expires_at=instant + timedelta(days=7),
            )
    except IntegrityError:
        if ObserverRequest.objects.filter(assessment=current, status__in=["pending", "accepted"]).exists():
            raise ObserverRequestError("This assessment already has an active observer request.") from None
        raise
    _transition_locked(current, Assessment.Status.REQUESTED, observer_request=row)
    return row


RECOMMENDED_OBSERVERS = 5


def _same_school(left, right):
    return bool(left and right) and left.strip().casefold() == right.strip().casefold()


def same_school_candidates(assessment):
    """Step 1: narrow the faculty pool to the observee course's school (case/space-insensitive)."""
    school = (assessment.course.school or "").strip() if assessment.course_id else ""
    if not school:
        return Faculty.objects.none()
    ids = [pk for pk, value in Faculty.objects.exclude(pk=assessment.faculty_id).values_list("pk", "school")
           if _same_school(value, school)]
    return Faculty.objects.filter(pk__in=ids)


def eligible_observers(assessment, *, as_of=None):
    """The single candidate service: ranked eligible faculty with qualifying evidence.

    Pool: same school as the course, minus the observee, anyone who declined or
    was cancelled for this assessment, and faculty without an active login.
    Each returned Faculty gets ``evidence`` (e.g. "Taught CS 3300 · Fall 2026")
    and ``latest_teaching`` (start date). Ranked most recent teaching first, then name.
    """
    from courses.models import TeachingAssignment
    from .eligibility import EligibilityPolicy, assess_observer_eligibility

    if assessment.course_id is None:
        return []
    excluded = ObserverRequest.objects.filter(
        assessment_id=assessment.pk, status__in=[ObserverRequest.Status.DECLINED, ObserverRequest.Status.CANCELLED],
    ).values("candidate_id")
    candidates = list(
        same_school_candidates(assessment).exclude(pk__in=excluded)
        .filter(account_link__account__is_active=True).order_by("display_name")
    )
    result = assess_observer_eligibility(
        assessment.faculty, assessment.course, candidates,
        as_of=as_of or timezone.localdate(), policy=EligibilityPolicy(organization="school"),
    )
    evidence = {row.faculty_id: row.evidence_assignment_ids for row in result.eligible}
    eligible = []
    for person in candidates:
        if person.pk not in evidence:
            continue
        latest = (TeachingAssignment.objects.filter(pk__in=evidence[person.pk])
                  .select_related("section__course", "section__semester")
                  .order_by("-section__semester__starts_on").first())
        person.latest_teaching = latest.section.semester.starts_on
        person.evidence = f"Taught {latest.section.course} · {latest.section.semester}"
        eligible.append(person)
    eligible.sort(key=lambda person: person.display_name)
    eligible.sort(key=lambda person: person.latest_teaching, reverse=True)
    return eligible


def recommended_observers(assessment, *, as_of=None):
    """Top five ranked eligible observers plus the true eligible count (never padded)."""
    eligible = eligible_observers(assessment, as_of=as_of)
    return eligible[:RECOMMENDED_OBSERVERS], len(eligible)


def _lock_request(row):
    if not isinstance(row, ObserverRequest) or row.pk is None:
        raise ObserverRequestError("The observer request was not found.")
    original = ObserverRequest.objects.select_related("assessment").filter(pk=row.pk).first()
    if original is None:
        raise ObserverRequestError("The observer request was not found.")
    # Always lock assessment first, then request: all writers use this order.
    assessment = _lock_assessment(original.assessment)
    current = ObserverRequest.objects.select_for_update().get(pk=row.pk)
    if (current.assessment_id, current.candidate_id) != (row.assessment_id, row.candidate_id):
        raise ObserverRequestError("A request's assessment and candidate cannot be changed.")
    return current, assessment


def _finish_request(row, assessment, new_status, instant, option=None):
    if row.status != ObserverRequest.Status.PENDING or assessment.status != Assessment.Status.REQUESTED:
        raise ObserverRequestError("This observer request can no longer be changed.")
    row.status = new_status
    row.answered_at = instant
    fields = ["status", "answered_at"]
    if new_status == ObserverRequest.Status.ACCEPTED and option not in (None, ""):
        options = assessment.availability_options or []
        try:
            row.selected_option = options[int(option)]
        except (TypeError, ValueError, IndexError):
            raise ObserverRequestError("Choose one of the proposed observation times.") from None
        fields.append("selected_option")
    row.save(update_fields=fields)
    target = Assessment.Status.OBSERVER_ASSIGNED if new_status == ObserverRequest.Status.ACCEPTED else Assessment.Status.CANDIDATES_READY
    _transition_locked(assessment, target, observer_request=row)
    if new_status == ObserverRequest.Status.ACCEPTED:
        # Same auto-schedule as offer selection: the doc has no committee confirm step.
        _transition_locked(assessment, Assessment.Status.OBSERVATION_SCHEDULED, observer_request=row)
        from accounts.notifications import notify_observer, notify_observation_scheduled
        notify_observation_scheduled(assessment, row.candidate)
        # Offer selection closes invites itself and does not come through here.
        # Same stage key as that path, so a candidate is told only once.
        open_offers = list(ObserverOffer.objects.filter(
            assessment=assessment,
            status__in=[ObserverOffer.Status.PENDING, ObserverOffer.Status.ACCEPTED],
        ).select_related("candidate"))
        if open_offers:
            ObserverOffer.objects.filter(pk__in=[offer.pk for offer in open_offers]).update(
                status=ObserverOffer.Status.WITHDRAWN, answered_at=instant,
            )
            for offer in open_offers:
                if offer.candidate_id == row.candidate_id:
                    continue
                notify_observer(
                    offer.candidate, assessment, stage=f"offer-{offer.pk}-closed-{row.pk}",
                    message="Another observer was selected. Thank you for responding.",
                )
    return row


@transaction.atomic
def update_observer_request(user, row, new_status, *, at=None, option=None):
    current, assessment = _lock_request(row)
    require_request_actor(user, current, new_status)
    if current.status != row.status:
        raise ObserverRequestError("The observer request changed. Reload before trying again.")
    instant = reference_time(at)
    # Answers (accept or decline) close at the deadline; cancelling stays possible for cleanup.
    answering = new_status in (ObserverRequest.Status.ACCEPTED, ObserverRequest.Status.DECLINED)
    if answering and current.expires_at is not None and instant >= current.expires_at:
        raise ObserverRequestError("The response deadline for this observer request has passed.")
    return _finish_request(current, assessment, new_status, instant, option)


@transaction.atomic
def _expire_request(request_id, instant):
    original = ObserverRequest.objects.filter(pk=request_id).first()
    if original is None:
        return False
    row, assessment = _lock_request(original)
    if row.status != ObserverRequest.Status.PENDING or row.expires_at is None or instant < row.expires_at:
        return False
    _finish_request(row, assessment, ObserverRequest.Status.EXPIRED, instant)
    return True


def expire_due_requests(*, at=None):
    """Trusted system entrypoint for the maintenance command; never an HTTP action."""
    instant = reference_time(at)
    ids = ObserverRequest.objects.filter(status="pending", expires_at__lte=instant).values_list("pk", flat=True)
    return sum(_expire_request(pk, instant) for pk in list(ids))
