"""Committee-side lookups for post-completion survey responses.

Survey keys are ``observee-<cycle id>`` or ``observer-<observer request id>``.
"""
from observations.models import ObserverRequest

from .models import Assessment, EvaluationCycle, SurveyResponse

# Words shown next to a 1–5 answer. Ease and satisfaction stay question-specific.
# The notifications question uses the same 1–5 words as an observation rating.
# The faculty survey radios and the committee question list both read this.
SURVEY_OPTION_LABELS = {
    "signup_ease": {"1": "Very Difficult", "5": "Very Easy"},
    "navigation_ease": {"1": "Very Difficult", "5": "Very Easy"},
    "forms_ease": {"1": "Very Difficult", "5": "Very Easy"},
    "satisfaction": {"1": "Very Dissatisfied", "5": "Very Satisfied"},
    "notifications": {"1": "Very poor", "2": "Poor", "3": "Fair", "4": "Good", "5": "Excellent"},
}


def survey_choice_suffix(field, value):
    """' · Very Easy' for a survey radio, or '' when that number has no words."""
    text = SURVEY_OPTION_LABELS.get(field, {}).get(str(value))
    return f" · {text}" if text else ""


def _scale_text(field, na=False):
    labels = SURVEY_OPTION_LABELS[field]
    if set(labels) == {"1", "5"}:
        text = f"1 = {labels['1']} · 5 = {labels['5']}"
    else:
        text = " · ".join(f"{number} = {labels[number]}" for number in ("1", "2", "3", "4", "5"))
    if na:
        text += ", or N/A"
    return text


def survey_answer_text(field, answer):
    """Show the words for a saved 1–5 answer. Stored values stay '1'..'5'."""
    if answer in (None, ""):
        return ""
    suffix = survey_choice_suffix(field, answer)
    if suffix:
        return f"{answer}{suffix}"
    return str(answer)


# Order and wording match accounts/_faculty_post_completion_survey.html.
SURVEY_QUESTIONS = (
    ("signup_ease", "How easy was it to sign up for and confirm your observation?", _scale_text("signup_ease")),
    ("navigation_ease", "How easy was it to navigate the Assessment Helper system?", _scale_text("navigation_ease")),
    ("document_access", "Were you able to easily access the required observation documents?", ""),
    ("notifications", "Were the notifications and reminders clear and helpful?", _scale_text("notifications", na=True)),
    ("forms_ease", "How easy was it to complete the required forms and signatures?", _scale_text("forms_ease", na=True)),
    ("status_tracking", "Were you able to easily track your observation status and deadlines?", ""),
    ("technical_issues", "Did you experience any technical issues?", ""),
    ("technical_details", "If yes, what technical issues did you experience?", ""),
    ("satisfaction", "Overall, how satisfied were you with the observation process?", _scale_text("satisfaction")),
    ("worked_well", "What worked well during the observation process?", ""),
    ("improvements", "What improvements would you suggest?", ""),
)


SCALE = ("1", "2", "3", "4", "5")
YES_NO_PARTIAL = ("Yes", "No", "Partially")
# Allowed values per question; free-text questions are capped instead.
SURVEY_CHOICES = {
    "signup_ease": SCALE, "navigation_ease": SCALE, "satisfaction": SCALE,
    "notifications": SCALE + ("N/A",), "forms_ease": SCALE + ("N/A",),
    "document_access": YES_NO_PARTIAL, "status_tracking": YES_NO_PARTIAL,
    "technical_issues": ("Yes", "No"),
}
SURVEY_TEXT_FIELDS = ("technical_details", "worked_well", "improvements")
SURVEY_TEXT_LIMIT = 4000


class SurveyAnswerError(ValueError):
    pass


def clean_survey_answers(data):
    """Validate a submitted questionnaire: every choice question answered with an allowed value, text capped."""
    answers = {}
    for field, allowed in SURVEY_CHOICES.items():
        value = (data.get(field) or "").strip()
        if not value:
            raise SurveyAnswerError("Complete the required survey questions before submitting.")
        if value not in allowed:
            raise SurveyAnswerError("One of the survey answers is not a valid choice. Reload the survey and try again.")
        answers[field] = value
    for field in SURVEY_TEXT_FIELDS:
        value = (data.get(field) or "").replace("\x00", "").strip()
        if len(value) > SURVEY_TEXT_LIMIT:
            raise SurveyAnswerError(f"Keep each written answer under {SURVEY_TEXT_LIMIT:,} characters.")
        answers[field] = value
    return {field: answers[field] for field, _, _ in SURVEY_QUESTIONS}


def semester_survey_keys(semester):
    if semester is None:
        return []
    cycles = EvaluationCycle.objects.filter(semester=semester).values_list("pk", flat=True)
    requests = ObserverRequest.objects.filter(assessment__cycle__semester=semester).values_list("pk", flat=True)
    return [f"observee-{pk}" for pk in cycles] + [f"observer-{pk}" for pk in requests]


def semester_survey_responses(semester):
    return SurveyResponse.objects.filter(survey_key__in=semester_survey_keys(semester)).select_related("faculty", "submitted_by")


def survey_progress(semester):
    """Survey completion for a semester, shared by the overview KPI and the Manage survey page.

    A survey opens when an evaluation is complete, so each completed evaluation expects one
    observee response plus one per accepted observer. Completion = received / expected.
    """
    from django.db.models import Prefetch

    progress = {"observee_expected": 0, "observee_received": 0, "observer_expected": 0, "observer_received": 0,
                "expected": 0, "received": 0, "rate": None, "outstanding": []}
    if semester is None:
        return progress
    complete = list(Assessment.objects.filter(cycle__semester=semester, status=Assessment.Status.COMPLETE).select_related(
        "faculty", "course").prefetch_related(Prefetch(
            "observer_requests", to_attr="accepted_requests",
            queryset=ObserverRequest.objects.filter(status=ObserverRequest.Status.ACCEPTED).select_related("candidate"))))
    keys = [f"observee-{a.cycle_id}" for a in complete] + [f"observer-{r.pk}" for a in complete for r in a.accepted_requests]
    submitted = set(SurveyResponse.objects.filter(survey_key__in=keys).values_list("survey_key", flat=True)) if keys else set()
    for assessment in complete:
        progress["observee_expected"] += 1
        if f"observee-{assessment.cycle_id}" in submitted:
            progress["observee_received"] += 1
        else:
            progress["outstanding"].append({"person": assessment.faculty, "role": "Observee", "assessment": assessment})
        for row in assessment.accepted_requests:
            progress["observer_expected"] += 1
            if f"observer-{row.pk}" in submitted:
                progress["observer_received"] += 1
            else:
                progress["outstanding"].append({"person": row.candidate, "role": "Observer", "assessment": assessment})
    progress["expected"] = progress["observee_expected"] + progress["observer_expected"]
    progress["received"] = progress["observee_received"] + progress["observer_received"]
    if progress["expected"]:
        progress["rate"] = round(100 * progress["received"] / progress["expected"], 1)
    return progress


def survey_assessment(response):
    """The evaluation a survey response describes, or None for an unknown key."""
    kind, _, raw_id = response.survey_key.partition("-")
    if not raw_id.isdigit():
        return None
    if kind == "observee":
        return Assessment.objects.select_related("faculty", "course", "cycle__semester").filter(cycle_id=int(raw_id)).first()
    if kind == "observer":
        request = ObserverRequest.objects.select_related(
            "assessment__faculty", "assessment__course", "assessment__cycle__semester").filter(pk=int(raw_id)).first()
        return request.assessment if request else None
    return None


def survey_assessments(responses):
    """Batch form of survey_assessment: {response pk: assessment or None} in two queries."""
    cycle_ids, request_ids = set(), set()
    for response in responses:
        kind, _, raw_id = response.survey_key.partition("-")
        if raw_id.isdigit():
            (cycle_ids if kind == "observee" else request_ids if kind == "observer" else set()).add(int(raw_id))
    related = ("faculty", "course", "cycle__semester")
    by_cycle = {}
    for assessment in Assessment.objects.select_related(*related).filter(cycle_id__in=cycle_ids).order_by("pk"):
        by_cycle.setdefault(assessment.cycle_id, assessment)
    by_request = {row.pk: row.assessment for row in ObserverRequest.objects.select_related(
        *(f"assessment__{name}" for name in related)).filter(pk__in=request_ids)}
    result = {}
    for response in responses:
        kind, _, raw_id = response.survey_key.partition("-")
        source = by_cycle if kind == "observee" else by_request if kind == "observer" else {}
        result[response.pk] = source.get(int(raw_id)) if raw_id.isdigit() else None
    return result


def assessment_survey_responses(assessment):
    keys = [f"observee-{assessment.cycle_id}"] + [f"observer-{pk}" for pk in assessment.observer_requests.values_list("pk", flat=True)]
    return SurveyResponse.objects.filter(survey_key__in=keys).select_related("faculty", "submitted_by").order_by("role", "submitted_at")


def answer_rows(response):
    rows = []
    for key, question, scale in SURVEY_QUESTIONS:
        answer = (response.answers or {}).get(key, "")
        rows.append({
            "key": key, "question": question, "scale": scale, "answer": answer,
            "answer_text": survey_answer_text(key, answer) or answer,
        })
    return rows
