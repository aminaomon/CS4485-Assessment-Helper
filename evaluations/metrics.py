"""Assessment Committee metrics computed from persisted evaluation facts."""
from django.db.models import Q
from observations.models import ObserverRequest
from .models import Assessment, EvaluationCycle, SurveyResponse


def _rate(numerator, denominator):
    return round(100 * numerator / denominator, 1) if denominator else 0.0


def semester_kpis(semester):
    cycles = EvaluationCycle.objects.filter(semester=semester) if semester else EvaluationCycle.objects.none()
    total_due = cycles.count()
    assessments = Assessment.objects.filter(cycle__semester=semester) if semester else Assessment.objects.none()
    total_signups = assessments.count()
    invitations = ObserverRequest.objects.filter(assessment__in=assessments)
    assigned = invitations.filter(status="accepted")
    observers_used = assigned.values("candidate_id").distinct().count()
    survey_responses = SurveyResponse.objects.filter(
        survey_key__in=["observee-" + str(pk) for pk in cycles.values_list("pk", flat=True)],
        role="observee",
    ).count()
    unmatched = sum(
        not assessment.observer_requests.filter(status="accepted").exists()
        for assessment in assessments
    )
    missing = assessments.filter(observation_missed=True).count()
    # Count match sufficiency with actual recommendations (no invented matches).
    from observations.services import recommended_observers
    counts = [recommended_observers(a)[1] for a in assessments if a.course_id]
    sufficiency = round(sum(min(5, c) for c in counts) / (5 * len(counts)) * 100, 1) if counts else 0.0
    return {
        "due": total_due,
        "signed_up": total_signups,
        "participation_rate": _rate(total_signups, total_due),
        "observer_utilization_rate": _rate(observers_used, total_signups),
        "observer_count": observers_used,
        "unmatched": unmatched,
        "missing_observations": missing,
        "survey_completion_rate": _rate(survey_responses, total_signups),
        "survey_count": survey_responses,
        "recommendation_sufficiency_rate": sufficiency,
        "overdue": cycles.filter(Q(due_date__lt=semester.starts_on) | Q(status="due", due_date__lt=semester.ends_on)).count() if semester else 0,
        # Eligibility accuracy needs independently reviewed true/false outcomes.
        "eligibility_accuracy": None,
    }
