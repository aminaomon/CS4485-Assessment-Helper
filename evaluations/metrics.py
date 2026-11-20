"""Assessment Committee metrics computed from persisted evaluation facts."""
from django.utils import timezone
from observations.models import ObserverRequest
from .models import Assessment, EvaluationCycle


def _rate(numerator, denominator):
    return round(100 * numerator / denominator, 1) if denominator else 0.0


def eligibility_accuracy(assessments, cache=None, assigned=None):
    """Share of confirmed observer assignments that still satisfy every rule.

    Spec note: true "evaluation eligibility accuracy" compares the system
    against an independently reviewed expected answer set, which this project
    does not have. As a live proxy we re-check each confirmed assignment
    against the same department/level/self and timetable rules the matcher
    uses. A confirmed observer counts as correct only when they are currently
    eligible and have at least one conflict-free slot. Returns None when there
    are no confirmed assignments to measure yet.
    """
    from observations.eligibility import EligibilityPolicy, assess_observer_eligibility
    from observations.matching import available_options

    if assigned is None:
        assigned = ObserverRequest.objects.filter(
            assessment__in=assessments, status="accepted"
        ).select_related("assessment__faculty", "assessment__course", "assessment__cycle__semester", "candidate")

    total = 0
    correct = 0
    for request in assigned:
        assessment = request.assessment
        if assessment.course_id is None:
            continue
        candidate = request.candidate
        total += 1
        try:
            result = assess_observer_eligibility(
                assessment.faculty, assessment.course, [candidate],
                as_of=timezone.localdate(), policy=EligibilityPolicy(organization="department"),
                records=cache.records() if cache is not None else None,
            )
        except ValueError:
            # A record we cannot verify is not a verified-correct assignment.
            continue
        is_eligible = candidate.pk in set(result.eligible_ids)
        if cache is None:
            has_slot = bool(available_options(assessment, candidate))
        else:
            has_slot = bool(available_options(assessment, candidate, meetings=cache.meetings_for(candidate.pk), meetings_loaded=True))
        if is_eligible and has_slot:
            correct += 1
    if total == 0:
        return None
    return round(100 * correct / total, 1)


def semester_kpis(semester):
    cycles = EvaluationCycle.objects.filter(semester=semester) if semester else EvaluationCycle.objects.none()
    total_due = cycles.count()
    assessments = Assessment.objects.filter(cycle__semester=semester) if semester else Assessment.objects.none()
    total_signups = assessments.count()
    invitations = ObserverRequest.objects.filter(assessment__in=assessments)
    assigned = invitations.filter(status="accepted")
    observers_used = assigned.values("candidate_id").distinct().count()
    from .surveys import survey_progress
    surveys = survey_progress(semester)
    unmatched = assessments.exclude(observer_requests__status="accepted").count()
    missing = assessments.filter(observation_missed=True).count()
    from django.db.models import F
    from .models import ObservationReport
    late_forms = ObservationReport.objects.filter(
        assessment__in=assessments, submitted_at__gt=F("assessment__cycle__semester__feedback_deadline")).count()
    late_reflections = assessments.filter(acknowledged_at__gt=F("cycle__semester__feedback_deadline")).count()
    # Count match sufficiency with actual recommendations (no invented matches).
    from observations.matching import MatchCache, semester_candidates, strict_recommendations
    pool = semester_candidates(semester) if semester else []
    assessment_list = list(assessments.select_related("course", "faculty", "cycle__semester"))
    assigned_observers = list(assigned.select_related(
        "assessment__faculty", "assessment__course", "assessment__cycle__semester", "candidate"))
    needs_match = any(
        row.course_id and row.course.department and row.faculty.department and row.course.course_level
        for row in assessment_list
    )
    cache = MatchCache.build(
        semester, assessment_list, pool, [row.candidate_id for row in assigned_observers],
    ) if semester and (needs_match or assigned_observers) else None
    recommendation_counts = {a.pk: strict_recommendations(a, pool, cache=cache)[1]
                             for a in assessment_list if a.course_id}
    counts = list(recommendation_counts.values())
    sufficiency = round(sum(min(5, c) for c in counts) / (5 * len(counts)) * 100, 1) if counts else 0.0
    rank_groups = {}
    for cycle in cycles.select_related("faculty"):
        rank = cycle.faculty.rank or "Unspecified"
        category = ("Assistant Professor" if "assistant" in rank.lower() else
                    "Associate Professor" if "associate" in rank.lower() else
                    "Full Professor" if rank.lower() in ("full professor", "professor", "prof") else "Other faculty")
        entry = rank_groups.setdefault(category, {"rank": category, "due": 0, "outstanding": 0})
        entry["due"] += 1
        if cycle.status != "complete":
            entry["outstanding"] += 1
    for group in rank_groups.values():
        group["outstanding_rate"] = _rate(group["outstanding"], group["due"])
    return {
        "rank_breakdown": list(rank_groups.values()),
        "due": total_due,
        "signed_up": total_signups,
        "participation_rate": _rate(total_signups, total_due),
        "observer_utilization_rate": _rate(observers_used, total_signups),
        "observer_count": observers_used,
        "unmatched": unmatched,
        "missing_observations": missing,
        "late_forms": late_forms,
        "late_reflections": late_reflections,
        # Received / expected surveys from completed evaluations (observee + each accepted observer).
        "survey_completion_rate": surveys["rate"] if surveys["rate"] is not None else 0.0,
        "survey_count": surveys["received"],
        "survey_progress": surveys,
        "recommendation_sufficiency_rate": sufficiency,
        # Per-assessment verified match counts, reused by the overview's matching alerts.
        "recommendation_counts": recommendation_counts,
        "overdue": cycles.exclude(status=EvaluationCycle.Status.COMPLETE).filter(due_date__lt=timezone.localdate()).count() if semester else 0,
        # Live self-consistency proxy; see eligibility_accuracy() for the spec caveat.
        "eligibility_accuracy": eligibility_accuracy(assessments, cache=cache, assigned=assigned_observers),
    }
