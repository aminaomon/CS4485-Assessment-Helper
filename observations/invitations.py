"""Parallel candidate invitations with a single explicit final appointment."""
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from evaluations.authorization import WorkflowDenied, require_faculty, require_owner, require_workflow_actor
from evaluations.models import Assessment
from evaluations.services import _lock_assessment, _transition_locked
from .matching import strict_recommendations, available_options
from .models import ObserverOffer, ObserverRequest


class InvitationError(ValueError):
    pass


class AlreadyAnswered(InvitationError):
    """A repeated submission of the same answer (double click, back button, second tab)."""


# Offers that can be sent again: the observer declined, or was not selected / was released.
REOPENABLE_OFFER_STATUSES = {ObserverOffer.Status.DECLINED, ObserverOffer.Status.WITHDRAWN}


@transaction.atomic
def invite_candidates(user, assessment, candidate_ids):
    current = _lock_assessment(assessment)
    require_workflow_actor(user, current)
    if current.status != Assessment.Status.CANDIDATES_READY:
        raise InvitationError("Candidates must be prepared before invitations can be sent.")
    try:
        chosen = list(dict.fromkeys(int(value) for value in candidate_ids))
    except (TypeError, ValueError):
        raise InvitationError("Select valid observers.") from None
    recommended, _ = strict_recommendations(current)
    eligible_ids = {candidate.pk for candidate in recommended}
    if not chosen or len(chosen) > 5 or not set(chosen).issubset(eligible_ids):
        raise InvitationError("Choose up to five currently recommended, available observers.")
    offers = []
    instant = timezone.now()
    for pk in chosen:
        offer, created = ObserverOffer.objects.select_for_update().get_or_create(
            assessment=current, candidate_id=pk, defaults={"created_by": user, "sent_at": instant},
        )
        if not created:
            if offer.status not in REOPENABLE_OFFER_STATUSES:
                continue  # Still awaiting an answer or already available: skip it rather than failing the batch.
            # A declined or not-selected observer can be asked again: reopen the same offer row.
            offer.status, offer.selected_option, offer.answered_at = ObserverOffer.Status.PENDING, None, None
            offer.created_by, offer.sent_at = user, instant
            offer.save(update_fields=["status", "selected_option", "answered_at", "created_by", "sent_at"])
        offers.append(offer)
    if not offers:
        raise InvitationError("Everyone you selected already has an open invitation. Choose someone else.")
    from accounts.notifications import notify_invitations_sent, notify_observer
    notify_invitations_sent(current, offers)
    for offer in offers:
        notify_observer(
            offer.candidate, current, stage=f"offer-{offer.pk}-sent-{int(instant.timestamp() * 1_000_000)}",
            message=f"You have been invited to observe {current.faculty.display_name}. Review the proposed observation times.",
            action_url=f"{reverse('accounts:faculty_observation_requests')}#candidate-invitation-{offer.pk}",
        )
    return offers


@transaction.atomic
def respond_to_offer(user, offer, response, option_index=None):
    faculty = require_faculty(user)
    row = ObserverOffer.objects.select_for_update().select_related("assessment").get(pk=offer.pk)
    if row.candidate_id != faculty.pk:
        raise WorkflowDenied("Only the invited faculty member can respond.")
    if response not in ("accepted", "declined"):
        raise InvitationError("Choose accept or decline.")
    if row.status == response:
        raise AlreadyAnswered("Your response was already saved.")
    if row.status != ObserverOffer.Status.PENDING or row.assessment.status != Assessment.Status.CANDIDATES_READY:
        raise InvitationError("This invitation is no longer open.")
    if response == "accepted":
        choices = available_options(row.assessment, faculty)
        if not choices:
            raise InvitationError("Your timetable no longer confirms availability. Contact the committee.")
        if option_index is None:
            selected = choices[0]
        else:
            try:
                selected = (row.assessment.availability_options or [])[int(option_index)]
            except (ValueError, TypeError, IndexError):
                raise InvitationError("Select an available observation time.") from None
            if selected not in choices:
                raise InvitationError("That time conflicts with your teaching schedule. Choose another proposed time.")
        row.selected_option = selected
    row.status = response
    row.answered_at = timezone.now()
    row.save(update_fields=["status", "answered_at", "selected_option"])
    from accounts.notifications import notify_observee, notify_offer_answered
    article = "an" if response == "accepted" else "a"
    notify_observee(row.assessment, stage=f"offer-{row.pk}-{response}", message=f"An observer invitation for your evaluation received {article} {response} response. Review the available observers.")
    notify_offer_answered(row)
    return row


@transaction.atomic
def choose_confirmed_observer(user, offer):
    original = ObserverOffer.objects.select_related("assessment", "candidate").get(pk=offer.pk)
    assessment = _lock_assessment(original.assessment)
    require_owner(user, assessment)
    offer = ObserverOffer.objects.select_for_update().select_related("candidate").get(pk=original.pk)
    if offer.status == ObserverOffer.Status.SELECTED:
        raise AlreadyAnswered(f"{offer.candidate.display_name} is already your selected observer.")
    if assessment.observer_requests.filter(status__in=["pending", "accepted"]).exists() or assessment.status != Assessment.Status.CANDIDATES_READY:
        raise InvitationError("An observer has already been selected for this evaluation.")
    if offer.status != ObserverOffer.Status.ACCEPTED:
        raise InvitationError(f"{offer.candidate.display_name} hasn't confirmed an available time yet.")
    instant = timezone.now()
    request = ObserverRequest.objects.create(
        assessment=assessment, candidate=offer.candidate, created_by=user,
        status=ObserverRequest.Status.PENDING, sent_at=instant,
        expires_at=instant, selected_option=offer.selected_option,
    )
    _transition_locked(assessment, Assessment.Status.REQUESTED, observer_request=request)
    request.status = ObserverRequest.Status.ACCEPTED
    request.answered_at = instant
    request.save(update_fields=["status", "answered_at"])
    _transition_locked(assessment, Assessment.Status.OBSERVER_ASSIGNED, observer_request=request)
    offer.status = ObserverOffer.Status.SELECTED
    offer.save(update_fields=["status"])
    ObserverOffer.objects.filter(assessment=assessment).exclude(pk=offer.pk).filter(
        status__in=[ObserverOffer.Status.PENDING, ObserverOffer.Status.ACCEPTED],
    ).update(status=ObserverOffer.Status.WITHDRAWN, answered_at=instant)
    # The project doc has no committee "confirm schedule" step. Once the
    # observee accepts an observer, the observation is scheduled automatically.
    _transition_locked(assessment, Assessment.Status.OBSERVATION_SCHEDULED, observer_request=request)
    from accounts.notifications import notify_observer, notify_observation_scheduled
    notify_observation_scheduled(assessment, offer.candidate)
    for alternative in ObserverOffer.objects.filter(assessment=assessment).exclude(pk=offer.pk).select_related("candidate"):
        notify_observer(alternative.candidate, assessment, stage=f"offer-{alternative.pk}-closed-{request.pk}", message="Another observer was selected. Thank you for responding.")
    return request


RELEASABLE_STATUSES = {
    Assessment.Status.OBSERVER_ASSIGNED, Assessment.Status.OBSERVATION_SCHEDULED, Assessment.Status.OVERDUE,
}


@transaction.atomic
def release_observer(user, assessment, *, reason=""):
    """Committee removes the confirmed observer so a replacement can be invited.

    The accepted request is cancelled (kept as history), the selected offer is withdrawn, and the evaluation
    returns to "Candidates ready". Not allowed once the observer has submitted the evaluation form.
    """
    from evaluations.authorization import acts_as_committee, owns_assessment
    from evaluations.models import ObservationReport

    current = _lock_assessment(assessment)
    if not acts_as_committee(user, current):
        raise WorkflowDenied("You can't release the observer on your own evaluation." if owns_assessment(user, current)
                             else "Only the Assessment Committee can release an observer.")
    if current.status not in RELEASABLE_STATUSES:
        raise InvitationError("An observer can only be released after one is confirmed and before the evaluation form is submitted.")
    if ObservationReport.objects.filter(assessment=current).exists():
        raise InvitationError("The observer already submitted the evaluation form, so they can no longer be released.")
    request = ObserverRequest.objects.select_for_update().select_related("candidate").filter(
        assessment=current, status=ObserverRequest.Status.ACCEPTED).first()
    if request is None:
        raise InvitationError("This evaluation has no confirmed observer to release.")
    instant = timezone.now()
    request.status = ObserverRequest.Status.CANCELLED
    request.answered_at = request.answered_at or instant
    request.save(update_fields=["status", "answered_at"])
    ObserverOffer.objects.filter(assessment=current, status=ObserverOffer.Status.SELECTED).update(
        status=ObserverOffer.Status.WITHDRAWN, answered_at=instant)
    # The missed flag belongs to the attempt that just ended. Keeping it would count the new observer as missed too.
    missed_note = ""
    if current.observation_missed:
        missed_note = f" Earlier missed-observation report: {current.observation_missed_reason}." if current.observation_missed_reason else " An earlier missed-observation report was cleared for this new attempt."
        current.observation_missed = False
        current.observation_missed_reason = ""
    # Direct write: this is the one sanctioned way back to matching, guarded above (committee, no report).
    current.status = Assessment.Status.CANDIDATES_READY
    current.save(update_fields=["status", "observation_missed", "observation_missed_reason", "updated_at"])
    reason = (reason or "").strip()[:500]
    from accounts.notifications import notify_observee, notify_observer, notify_observer_released
    note = f" Reason: {reason}" if reason else ""
    note = f"{note}{missed_note}"
    stamp = int(instant.timestamp() * 1_000_000)
    notify_observer(request.candidate, current, stage=f"released-{request.pk}",
                    message=f"The Assessment Committee released you as the observer for {current.faculty.display_name}. No further action is needed.{note}",
                    action_url=reverse("accounts:faculty_my_observations"))
    notify_observee(current, stage=f"observer-released-{request.pk}-{stamp}",
                    message=f"The Assessment Committee released {request.candidate.display_name} as your observer and will help arrange a replacement.{note}")
    notify_observer_released(current, request.candidate)
    return request
