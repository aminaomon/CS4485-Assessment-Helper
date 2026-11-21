"""Who has to act next on an evaluation cycle.

The inbox and the committee cycle table both use this, so the two screens
say the same thing. Nothing here is stored. It is worked out from the
cycle, the assessment, and the observer invitations.
"""
from dataclasses import dataclass
from datetime import date

from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as date_format

from evaluations.deadlines import form_deadline_passed

STEP_COUNT = 9


@dataclass
class NextStep:
    code: str
    label: str
    actor: str  # faculty, committee, observer, or none
    waiting_text: str
    actionable: bool = True
    overdue: bool = False
    step_number: int = 0
    action_url: str = ""
    observer_action_url: str = ""
    observee_pending: bool = False
    observer_pending: bool = False

    @property
    def step_text(self):
        if self.step_number:
            return f"Step {self.step_number} of {STEP_COUNT}: {self.label}"
        return self.label


def _step(code, label, actor, waiting_text, number, url="", **extra):
    return NextStep(
        code=code, label=label, actor=actor, waiting_text=waiting_text,
        step_number=number, action_url=url, **extra,
    )


def _observation_date(request):
    option = getattr(request, "selected_option", None) if request else None
    if not isinstance(option, dict) or not option.get("date"):
        return None
    try:
        return date.fromisoformat(str(option["date"]))
    except ValueError:
        return None


def _person(cycle, linked):
    name = cycle.faculty.display_name
    if linked:
        return name
    return f"{name} (no account linked)"


def next_step_for_cycle(cycle, assessment, offers, accepted_request, survey_keys, *,
                        linked=True, today=None):
    """One row of the derivation table. offers and survey_keys are already loaded."""
    today = today or timezone.localdate()
    person = _person(cycle, linked)
    survey_keys = survey_keys or set()
    offers = list(offers or [])
    signup = reverse("accounts:faculty_evaluation_signup")
    cycles_url = f"{reverse('accounts:committee_cycles')}?semester={cycle.semester_id}"
    selection_url = reverse("accounts:committee_open_selection", args=[cycle.semester_id])
    requests_url = reverse("accounts:faculty_observation_requests")
    invite_url = reverse("accounts:faculty_invite_observers")

    if cycle.status == "complete":
        return _step("done", "Done", "none", "Complete", STEP_COUNT, actionable=False)

    if assessment is None:
        deadline = getattr(cycle.semester, "signup_deadline", None)
        if deadline and timezone.now() > deadline:
            return _step(
                "signup_overdue", "Follow up on missed sign-up", "committee",
                f"Sign-up deadline passed for {person}", 1, cycles_url, overdue=True,
            )
        return _step(
            "propose_times", "Propose class times", "faculty",
            f"Waiting on {person} to propose class times", 1, signup,
        )

    status = assessment.status
    detail = reverse("accounts:committee_assessment_detail", args=[assessment.pk])
    report = reverse("accounts:observer_report", args=[assessment.pk])
    late_form = status in ("observation_scheduled", "form_pending", "signature_pending") and form_deadline_passed(cycle.semester)

    if status == "cancelled":
        return _step("cancelled", "Cancelled", "none", "Cancelled", 0, actionable=False)
    if status == "overdue":
        return _step("overdue", "Resolve the overdue evaluation", "committee",
                     "Waiting on the Assessment Committee to resolve the overdue evaluation", 0, detail, overdue=True)
    if status == "needs_ac":
        return _step("needs_ac", "Needs committee attention", "committee",
                     "Waiting on the Assessment Committee", 0, detail)
    if status == "signed_up":
        return _step("mark_candidates_ready", "Open observer selection", "committee",
                     "Waiting on the Assessment Committee to open observer selection", 2, selection_url)
    if status == "candidates_ready":
        pending = [offer for offer in offers if offer.status == "pending"]
        accepted = [offer for offer in offers if offer.status == "accepted"]
        if not offers:
            return _step("choose_observers", "Choose observers", "faculty",
                         f"Waiting on {person} to choose observers", 3, invite_url)
        if pending:
            if len(pending) == 1:
                waiting = f"Waiting on {pending[0].candidate.display_name} to confirm availability"
            else:
                waiting = f"Waiting on {len(pending)} observers"
            return _step("confirm_availability", "Confirm availability", "observer", waiting, 4, requests_url)
        if accepted:
            return _step("select_observer", "Select an observer", "faculty",
                         f"Waiting on {person} to select an observer", 5, requests_url)
        return _step("invite_more", "Invite more observers", "faculty",
                     f"Waiting on {person} to invite more observers", 3, invite_url)
    if status == "requested":
        return _step("respond_request", "Respond to the observer request", "observer",
                     "Waiting on the observer to respond", 4, requests_url)
    if status == "observer_assigned":
        return _step("confirm_schedule", "Confirm the schedule", "committee",
                     "Waiting on the Assessment Committee to confirm the schedule", 6, cycles_url)
    if status == "observation_scheduled":
        held = _observation_date(accepted_request)
        if held is not None and held > today:
            return _step(
                "observation_upcoming", "Observation scheduled", "observer",
                f"Observation on {date_format(held, 'M j')}. The form opens that day.", 7,
                reverse("accounts:faculty_my_observations"), actionable=False,
            )
        return _step("submit_form", "Submit the evaluation form", "observer",
                     "Waiting on the observer to submit the evaluation form", 7, report, overdue=late_form)
    if status == "form_pending":
        return _step("reflection", "Submit reflection", "faculty",
                     f"Waiting on {person} to submit a reflection", 8,
                     reverse("accounts:evaluation_form"), overdue=late_form)
    if status == "signature_pending":
        return _step("sign", "Review and sign", "faculty",
                     f"Waiting on {person} to review and sign", 8,
                     reverse("accounts:evaluation_review"), overdue=late_form)
    if status == "complete":
        observee_key = f"observee-{cycle.pk}"
        observee_pending = observee_key not in survey_keys
        observer_pending = False
        if accepted_request is not None:
            observer_pending = f"observer-{accepted_request.pk}" not in survey_keys
        if observee_pending or observer_pending:
            if observee_pending and observer_pending:
                waiting = "Waiting on the faculty member and the observer to complete the survey"
            elif observee_pending:
                waiting = f"Waiting on {person} to complete the survey"
            else:
                waiting = "Waiting on the observer to complete the survey"
            actor = "faculty" if observee_pending else "observer"
            url = reverse("accounts:faculty_my_evaluations") if observee_pending else reverse("accounts:faculty_my_observations")
            return _step(
                "survey", "Complete the survey", actor, waiting, 9, url,
                observer_action_url=reverse("accounts:faculty_my_observations"),
                observee_pending=observee_pending, observer_pending=observer_pending,
            )
        return _step("done", "Done", "none", "Complete", STEP_COUNT, actionable=False)
    return _step("done", "Done", "none", "Complete", STEP_COUNT, actionable=False)


def viewer_needs_action(step, *, audience, viewer_faculty_id, cycle_faculty_id,
                        pending_offer=False, is_observer=False):
    """True when this viewer, wearing this hat, is the person who must act."""
    if step is None or not step.actionable or step.actor == "none":
        return False
    if audience == "committee":
        if viewer_faculty_id and viewer_faculty_id == cycle_faculty_id:
            return False
        return step.actor == "committee"
    if audience == "observee":
        if step.code == "survey":
            return step.observee_pending
        return step.actor == "faculty"
    if audience == "observer":
        if step.code == "confirm_availability":
            return pending_offer
        if step.code == "respond_request":
            return is_observer
        if step.code == "submit_form":
            return is_observer
        if step.code == "survey":
            return step.observer_pending and is_observer
        return False
    return False


def load_cycle_steps(cycles):
    """Next step plus the invitations, in a handful of queries."""
    from accounts.models import FacultyAccountLink
    from evaluations.models import Assessment, SurveyResponse
    from observations.models import ObserverOffer, ObserverRequest

    cycles = list(cycles)
    ids = [cycle.pk for cycle in cycles]
    empty = {"steps": {}, "offers": {}, "accepted": {}, "pending_requests": {}, "linked": set()}
    if not ids:
        return empty
    assessments = {
        row.cycle_id: row
        for row in Assessment.objects.filter(cycle_id__in=ids).select_related("course", "cycle__semester")
    }
    offers = {}
    for offer in ObserverOffer.objects.filter(assessment__cycle_id__in=ids).select_related("candidate"):
        offers.setdefault(offer.assessment.cycle_id, []).append(offer)
    accepted = {}
    pending_requests = {}
    for row in ObserverRequest.objects.filter(assessment__cycle_id__in=ids).select_related("candidate", "assessment"):
        if row.status == "accepted":
            accepted.setdefault(row.assessment.cycle_id, row)
        elif row.status == "pending":
            pending_requests.setdefault(row.assessment.cycle_id, row)
    keys = [f"observee-{pk}" for pk in ids]
    keys += [f"observer-{row.pk}" for row in accepted.values()]
    submitted = set(SurveyResponse.objects.filter(survey_key__in=keys).values_list("survey_key", flat=True)) if keys else set()
    linked = set(FacultyAccountLink.objects.filter(faculty_id__in=[cycle.faculty_id for cycle in cycles]).values_list("faculty_id", flat=True))
    steps = {}
    for cycle in cycles:
        steps[cycle.pk] = next_step_for_cycle(
            cycle, assessments.get(cycle.pk), offers.get(cycle.pk, []), accepted.get(cycle.pk), submitted,
            linked=cycle.faculty_id in linked,
        )
    return {"steps": steps, "offers": offers, "accepted": accepted, "pending_requests": pending_requests, "linked": linked}
