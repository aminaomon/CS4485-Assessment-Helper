"""Assessment Committee metrics computed from persisted evaluation facts."""
from django.utils import timezone
from observations.models import ObserverRequest
from .models import Assessment, EvaluationCycle


def _rate(numerator, denominator):
    return round(100 * numerator / denominator, 1) if denominator else 0.0


def _observee_survey_rate(assessments, total_signups):
    """Submitted observee surveys divided by sign-ups. Observer surveys do not count."""
    from .models import SurveyResponse
    if not total_signups:
        return 0.0
    cycle_ids = list(assessments.values_list("cycle_id", flat=True))
    keys = [f"observee-{pk}" for pk in cycle_ids]
    submitted = SurveyResponse.objects.filter(survey_key__in=keys, role="observee").count() if keys else 0
    return _rate(submitted, total_signups)


def _recommendation_rates(counts):
    """Average matches per sign-up, and the percent of a five-match target."""
    if not counts:
        return 0.0, 0.0
    average = round(sum(counts) / len(counts), 1)
    sufficiency = round(sum(min(5, count) for count in counts) / (5 * len(counts)) * 100, 1)
    return average, sufficiency


def _violation_bucket(assessment, candidate, cache):
    """a self, b other department, c different level, d no free slot. None when the offer is fine."""
    from observations.eligibility import EligibilityPolicy, assess_observer_eligibility
    from observations.matching import available_options

    if candidate.pk == assessment.faculty_id:
        return "a"
    if assessment.course_id is None:
        return "c"
    try:
        result = assess_observer_eligibility(
            assessment.faculty, assessment.course, [candidate],
            as_of=timezone.localdate(), policy=EligibilityPolicy(organization="department"),
            records=cache.records() if cache is not None else None,
        )
    except ValueError:
        return "c"
    decision = next((row for row in result.decisions if row.faculty_id == candidate.pk), None)
    reasons = set(decision.reasons) if decision else set()
    if "self_observation" in reasons:
        return "a"
    if candidate.pk in set(result.eligible_ids):
        if cache is None:
            has_slot = bool(available_options(assessment, candidate))
        else:
            has_slot = bool(available_options(
                assessment, candidate, meetings=cache.meetings_for(candidate.pk), meetings_loaded=True,
            ))
        return None if has_slot else "d"
    if "organization_mismatch" in reasons:
        return "b"
    return "c"


def eligibility_audit(assessments, cache=None, assigned=None):
    """Re-check every offered observer and say which rule failed.

    Counts ObserverOffer rows that were not withdrawn, plus accepted
    ObserverRequest rows, once per person. This is still a proxy: it uses the
    same rules the matcher uses, not an independent answer key.
    """
    from observations.models import ObserverOffer

    offers = ObserverOffer.objects.filter(assessment__in=assessments).exclude(status="withdrawn").select_related(
        "assessment__faculty", "assessment__course", "assessment__cycle__semester", "candidate",
    )
    if assigned is None:
        requests = ObserverRequest.objects.filter(assessment__in=assessments, status="accepted").select_related(
            "assessment__faculty", "assessment__course", "assessment__cycle__semester", "candidate",
        )
    else:
        requests = assigned
    seen = set()
    people = []
    for row in list(offers) + list(requests):
        key = (row.assessment_id, row.candidate_id)
        if key in seen:
            continue
        seen.add(key)
        people.append((row.assessment, row.candidate))
    wrong = {"a": 0, "b": 0, "c": 0, "d": 0}
    correct = 0
    for assessment, candidate in people:
        bucket = _violation_bucket(assessment, candidate, cache)
        if bucket is None:
            correct += 1
        else:
            wrong[bucket] += 1
    checked = correct + sum(wrong.values())
    return {
        "checked": checked,
        "correct": correct,
        "wrong": wrong,
        "accuracy": round(100 * correct / checked, 1) if checked else None,
    }


def eligibility_accuracy(assessments, cache=None, assigned=None):
    """Headline percent from eligibility_audit. None when nothing was offered."""
    return eligibility_audit(assessments, cache=cache, assigned=assigned)["accuracy"]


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
    recommendation_average, sufficiency = _recommendation_rates(counts)
    audit = eligibility_audit(assessments, cache=cache, assigned=assigned_observers)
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
        # Headline: submitted observee surveys / sign-ups. survey_progress stays received / expected.
        "survey_completion_rate": _observee_survey_rate(assessments, total_signups),
        "survey_count": surveys["received"],
        "survey_progress": surveys,
        "recommendation_average": recommendation_average,
        "recommendation_sufficiency_rate": sufficiency,
        # Per-assessment verified match counts, reused by the overview's matching alerts.
        "recommendation_counts": recommendation_counts,
        "overdue": cycles.exclude(status=EvaluationCycle.Status.COMPLETE).filter(due_date__lt=timezone.localdate()).count() if semester else 0,
        # Live self-consistency proxy; see eligibility_audit() for the spec caveat.
        "eligibility_accuracy": audit["accuracy"],
        "eligibility_breakdown": audit["wrong"],
    }
