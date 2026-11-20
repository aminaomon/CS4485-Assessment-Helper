"""Live faculty workflow data for the UI; mutations remain in the services."""

from django.urls import reverse
from django.utils import timezone

from observations.models import ObserverOffer, ObserverRequest

from .cycles import due_semester_label, overdue_since_label
from .deadlines import deadline_state, semester_deadlines
from .models import Assessment, EvaluationCycle
from .services import evaluation_eligibility, signup_deadline_state


STATUS_COPY = {
    Assessment.Status.SIGNED_UP: (
        "Sign-up complete", "Your course and preferred day have been saved.",
        "Await observer coordination", "blue", 1,
    ),
    Assessment.Status.CANDIDATES_READY: (
        "Candidates ready", "Observer candidates have been prepared for your evaluation.",
        "Await an observer request", "blue", 2,
    ),
    Assessment.Status.REQUESTED: (
        "Observer requested", "An observer has been invited for your evaluation.",
        "Await observer response", "amber", 3,
    ),
    Assessment.Status.OBSERVER_ASSIGNED: (
        "Observer confirmed", "An observer has accepted. Your preferred day still needs scheduling confirmation. Waiting for the Assessment Committee to confirm the observation schedule.",
        "Review observer details", "blue", 4,
    ),
    Assessment.Status.OBSERVATION_SCHEDULED: (
        "Observation scheduled", "Your classroom observation has been scheduled.",
        "Attend your scheduled observation", "blue", 5,
    ),
    Assessment.Status.FORM_PENDING: (
        "Form pending", "Your observation took place. The evaluation form is due next.",
        "Submit the evaluation form", "amber", 6,
    ),
    Assessment.Status.SIGNATURE_PENDING: (
        "Signature pending", "The evaluation form is submitted and awaits your acknowledgment.",
        "Sign the evaluation", "amber", 7,
    ),
    Assessment.Status.COMPLETE: (
        "Complete", "This evaluation is complete.", "No action required", "green", 9,
    ),
    Assessment.Status.OVERDUE: (
        "Overdue", "A workflow step is past due. The Assessment Committee will follow up.",
        "Contact the Assessment Committee", "rust", 4,
    ),
    Assessment.Status.NEEDS_AC: (
        "Committee review needed", "The Assessment Committee is reviewing observer coordination.",
        "Await committee review", "amber", 2,
    ),
    Assessment.Status.CANCELLED: (
        "Cancelled", "This evaluation signup has been withdrawn.",
        "Contact the committee about further changes", "neutral", 1,
    ),
}


def semester_label(semester):
    code = (semester.code or "").strip()
    if len(code) == 3 and code[:2].isdigit():
        season = {"f": "Fall", "s": "Spring", "u": "Summer"}.get(code[2].lower())
        if season:
            return f"{season} 20{code[:2]}"
    return code


def faculty_evaluation_summary(faculty):
    """Caller resolves this faculty from the authenticated account's explicit link."""
    decision = evaluation_eligibility(faculty)
    cycle = decision.cycle
    assessment = (
        Assessment.objects.filter(faculty=faculty, cycle=cycle).select_related("course").first()
        if cycle else None
    )
    summary = {
        "cycle": cycle, "assessment": assessment, "semester_label": semester_label(cycle.semester) if cycle else "",
        "deadline": cycle.semester.signup_deadline if cycle else None,
        "deadline_state": signup_deadline_state(cycle),
        "deadline_days_left": max(0, (cycle.semester.signup_deadline - timezone.now()).days) if cycle and cycle.semester.signup_deadline else None,
        "deadline_passed": bool(cycle and cycle.semester.signup_deadline and timezone.now() > cycle.semester.signup_deadline),
        "deadlines": semester_deadlines(cycle.semester) if cycle else [],
        "any_deadline": bool(cycle and any(row["value"] for row in semester_deadlines(cycle.semester))),
        "form_deadline": deadline_state(cycle.semester.feedback_deadline) if cycle else deadline_state(None),
        "observer": None, "timeline": [], "can_edit": False,
        "action_url": reverse("accounts:faculty_evaluation_signup"),
        "action_label": "Start sign-up" if decision.allowed else "View sign-up",
        "due_semester": due_semester_label(faculty),
        "overdue_since": overdue_since_label(faculty),
    }
    if cycle and cycle.status == EvaluationCycle.Status.COMPLETE:
        summary.update(status="complete", label="Complete", description="This evaluation cycle is complete.",
                       next_action="No action required", tone="green", action_label="")
    elif assessment:
        label, description, next_action, tone, completed = STATUS_COPY[assessment.status]
        summary.update(status=assessment.status, label=label, description=description, next_action=next_action, tone=tone)
        summary["can_edit"] = decision.allowed and assessment.status == Assessment.Status.SIGNED_UP
        summary["action_label"] = "View sign-up"
        if assessment.status in (Assessment.Status.REQUESTED, Assessment.Status.OBSERVER_ASSIGNED, Assessment.Status.NEEDS_AC):
            summary["action_url"] = reverse("accounts:faculty_observation_requests")
            summary["action_label"] = "View request status"
        if summary["can_edit"] and not assessment.preferred_date:
            summary["description"] = "Your signup is saved. Add a preferred observation day to finish your availability."
            summary["next_action"] = "Choose your preferred observation day"
            summary["action_url"] += "?edit=1"
            summary["action_label"] = "Choose a day"
        if assessment.status in (Assessment.Status.OBSERVER_ASSIGNED, Assessment.Status.OBSERVATION_SCHEDULED, Assessment.Status.FORM_PENDING, Assessment.Status.SIGNATURE_PENDING, Assessment.Status.COMPLETE, Assessment.Status.OVERDUE):
            accepted = assessment.observer_requests.filter(status=ObserverRequest.Status.ACCEPTED).select_related("candidate").first()
            summary["observer"] = accepted.candidate if accepted else None
        labels = ("Sign-up saved", "Candidates prepared", "Observer requested", "Observer confirmed",
                  "Observation scheduled", "Observer form submitted", "Your reflection",
                  "Review & sign", "Complete")
        summary["timeline"] = [
            {"label": text, "number": index + 1, "done": index < completed,
             "current": index == completed and assessment.status not in (Assessment.Status.NEEDS_AC, Assessment.Status.CANCELLED, Assessment.Status.OVERDUE)}
            for index, text in enumerate(labels)
        ]
    else:
        summary.update(status="signup_required", label="Sign-up required" if cycle else "No current cycle",
                       description="Choose a course and your preferred observation day." if decision.allowed else decision.reason,
                       next_action="Complete evaluation sign-up" if decision.allowed else "Review eligibility with the committee",
                       tone="rust" if summary["deadline_passed"] else "neutral")
    return summary


def candidate_observation_offers(faculty):
    """Pending and accepted invitations from the current offer flow, newest first.

    Pending offers come first so Home leads with one that still needs an answer.
    Declined, withdrawn, and selected offers stay off this list.
    """
    offers = list(ObserverOffer.objects.filter(
        candidate=faculty,
        status__in=[ObserverOffer.Status.PENDING, ObserverOffer.Status.ACCEPTED],
    ).select_related("assessment__faculty", "assessment__course").order_by("-sent_at", "-pk"))
    offers.sort(key=lambda offer: offer.status != ObserverOffer.Status.PENDING)
    return offers


def incoming_observer_requests(faculty):
    """Only the addressed observer's active invitations, with teaching details."""
    now = timezone.now()
    rows = ObserverRequest.objects.filter(
        candidate=faculty, status__in=[ObserverRequest.Status.PENDING, ObserverRequest.Status.ACCEPTED],
        assessment__status__in=[Assessment.Status.REQUESTED, Assessment.Status.OBSERVER_ASSIGNED],
    ).select_related("assessment__faculty", "assessment__course")
    return [
        {
            "id": row.pk, "faculty_name": row.assessment.faculty.display_name,
            "course": row.assessment.course, "preferred_date": row.assessment.preferred_date,
            "options": row.assessment.availability_options or [], "selected_option": row.selected_option,
            "expires_at": row.expires_at, "status": row.status,
            "accepted": row.status == ObserverRequest.Status.ACCEPTED,
            "expired": row.status == ObserverRequest.Status.PENDING and row.expires_at is not None and now >= row.expires_at,
            "can_accept": row.status == ObserverRequest.Status.PENDING and (row.expires_at is None or now < row.expires_at),
            "can_decline": row.status == ObserverRequest.Status.PENDING,
        }
        for row in rows
    ]
