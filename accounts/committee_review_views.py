"""Committee views of faculty due status and submitted evaluation records.

Submitted observer forms, observee reflections and surveys are read directly
from saved records, so the committee sees them as soon as they are submitted.
"""
from django.db.models import Prefetch, Q, TextField
from django.db.models.functions import Cast
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from courses.models import TeachingAssignment
from evaluations.cycles import due_state, next_due_date
from evaluations.deadlines import deadline_state, semester_deadlines
from evaluations.models import Assessment, EvaluationCycle, EvaluationTemplate, ObservationReport, SurveyResponse, default_rating_labels
from evaluations.presentation import STATUS_COPY, semester_label
from evaluations.surveys import answer_rows, assessment_survey_responses, survey_assessment
from faculty.models import Faculty
from evaluations.authorization import require_not_own
from observations.invitations import RELEASABLE_STATUSES
from observations.models import ObserverRequest

from . import roles
from .decorators import role_required
from .workspace_views import (
    _page, _semester, course_search_text, faculty_course_choices, live_search_mode, option_search_text,
    picked_course, search_terms, search_text, search_tokens, taught_search_text,
)

DUE_FILTERS = (
    ("", "All faculty"),
    ("due", "Due for evaluation"),
    ("overdue", "Overdue"),
    ("in_progress", "Evaluation in progress"),
    ("complete", "Completed this semester"),
    ("not_due", "Not due this semester"),
)


def faculty_search_filter(query, semester):
    """Same words as the cycle search. The queryset is annotated with options_text."""
    condition = Q()
    for term in search_tokens(query):
        course = Q(teaching_assignments__section__course__course_number__icontains=term) | Q(
            teaching_assignments__section__course__subject_prefix__iexact=term) | Q(
            teaching_assignments__section__course__title__icontains=term) | Q(
            teaching_assignments__section__class_number__iexact=term) | Q(
            teaching_assignments__section__number__iexact=term)
        if semester is not None:
            course &= Q(teaching_assignments__section__semester=semester)
        times = Q(options_text__icontains=term)
        if semester is not None:
            times &= Q(evaluation_cycles__semester=semester)
        condition &= (
            Q(display_name__icontains=term) | Q(rank__icontains=term) | Q(department__icontains=term)
            | Q(school__icontains=term) | Q(account_link__account__email__icontains=term)
            | Q(account_link__account__username__icontains=term) | course | times
        )
    return condition


def _faculty_row(person, semester):
    cycle = next((c for c in person.semester_cycles), None)
    assessment = getattr(cycle, "assessment", None) if cycle else None
    rank_state, anniversary = due_state(person, semester) if semester else ("not_due", None)
    cycle_due_passed = bool(cycle and cycle.due_date and cycle.due_date < timezone.localdate())
    if cycle and cycle.status == EvaluationCycle.Status.COMPLETE:
        state, label, tone = "complete", "Complete", "green"
    elif cycle and assessment and assessment.status not in ("cancelled",):
        state, label, tone = "in_progress", STATUS_COPY[assessment.status][0], STATUS_COPY[assessment.status][3]
        if rank_state == "overdue" or assessment.status == "overdue" or cycle_due_passed:
            state, label, tone = "overdue", "Evaluation overdue", "rust"
    elif cycle_due_passed:
        state, label, tone = "overdue", "Overdue · not signed up", "rust"
    elif cycle and rank_state == "not_due" and cycle.early_approved_at is None:
        # A cycle exists but the rank rule still blocks sign-up until the committee approves it early.
        state, label, tone = "not_due", "Not yet due · needs early approval to sign up", "neutral"
    elif cycle or rank_state != "not_due":
        # Same rule as the Evaluation cycles page: a missed sign-up deadline is overdue too.
        signup_missed = bool(cycle and semester.signup_deadline and timezone.now() > semester.signup_deadline)
        state = "overdue" if rank_state == "overdue" or signup_missed else "due"
        label, tone = ("Overdue · not signed up", "rust") if state == "overdue" else ("Due · not signed up", "amber")
    else:
        state, label, tone = "not_due", "Not due", "neutral"
    courses = sorted({(str(a.section.course), a.section.class_number or "") for a in person.semester_teaching})
    link = getattr(person, "account_link", None)
    account = link.account if link else None
    email = account.email if account else ""
    next_due = next_due_date(person) or (cycle.due_date if cycle else None)
    search = search_text(
        person.display_name, email, account.username if account else "", person.rank, person.department, person.school, label,
        course_search_text(assessment.course) if assessment and assessment.course_id else "",
        option_search_text(assessment.availability_options) if assessment else "",
        *(taught_search_text(item) for item in person.semester_teaching),
    )
    course_ids = []
    for item in person.semester_teaching:
        course_id = str(item.section.course_id)
        if course_id not in course_ids:
            course_ids.append(course_id)
    if assessment is not None and assessment.course_id and str(assessment.course_id) not in course_ids:
        course_ids.append(str(assessment.course_id))
    return {"faculty": person, "cycle": cycle, "assessment": assessment, "state": state, "label": label, "tone": tone,
            "courses": courses, "course_key": " ".join(course_ids) if course_ids else "none", "email": email, "search": search,
            "next_due": next_due,
            "due_passed": bool(next_due and state != "complete" and next_due < timezone.localdate())}


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_faculty(request):
    semester, filter_form = _semester(request)
    query = search_terms(request)
    due = request.GET.get("due", "")
    due = due if due in dict(DUE_FILTERS) else ""
    course_filters = faculty_course_choices(semester)
    course = picked_course(request, course_filters)
    people = Faculty.objects.select_related("account_link__account").prefetch_related(
        Prefetch("evaluation_cycles", queryset=EvaluationCycle.objects.filter(semester=semester).select_related("assessment__course"),
                 to_attr="semester_cycles"),
        Prefetch("teaching_assignments", queryset=TeachingAssignment.objects.filter(section__semester=semester).select_related(
            "section__course").prefetch_related("section__meetings"), to_attr="semester_teaching"),
    ).order_by("display_name")
    if query:
        matched = Faculty.objects.annotate(
            options_text=Cast("evaluation_cycles__assessment__availability_options", output_field=TextField()),
        ).filter(faculty_search_filter(query, semester))
        people = people.filter(pk__in=matched.values("pk"))
    rows = [_faculty_row(person, semester) for person in people]
    counts = {key: sum(row["state"] == key for row in rows) for key, _ in DUE_FILTERS if key}
    counts["due"] += counts["overdue"]
    if course == "none":
        rows = [row for row in rows if row["course_key"] == "none"]
    elif course:
        rows = [row for row in rows if course in row["course_key"].split()]
    if due == "due":
        rows = [row for row in rows if row["state"] in ("due", "overdue")]
    elif due:
        rows = [row for row in rows if row["state"] == due]
    page = _page(request, rows)
    context = {
        "selected_semester": semester, "semester_label": semester_label(semester) if semester else "No semester",
        "filter_form": filter_form, "query": query, "due": due, "due_filters": DUE_FILTERS,
        "course": course, "course_filters": course_filters,
        "page_obj": page, "result_count": len(rows), "counts": counts,
        "total_faculty": Faculty.objects.count(),
        "live_mode": live_search_mode(bool(query or due or course), page),
    }
    template = "accounts/_faculty_live_results.html" if request.headers.get("X-Live-Search") == "1" else "accounts/committee_faculty.html"
    return render(request, template, context)


def _detail_extras(assessment):
    """Related records shown on the evaluation page: faculty alerts about this evaluation."""
    from .models import CommitteeAlert
    return {"alerts": CommitteeAlert.objects.filter(assessment=assessment).select_related("faculty")}


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_assessment_detail(request, assessment_id):
    assessment = get_object_or_404(
        Assessment.objects.select_related("faculty__account_link__account", "course", "cycle__semester"), pk=assessment_id)
    require_not_own(request.user, assessment)
    semester = assessment.cycle.semester
    report = ObservationReport.objects.select_related("observer", "assessment__cycle__semester").filter(assessment=assessment).first()
    maximum = 5
    template = EvaluationTemplate.objects.filter(semester=semester).first()
    rating_labels = template.rating_labels if template and template.rating_labels else default_rating_labels()
    observer = assessment.observer_requests.filter(status=ObserverRequest.Status.ACCEPTED).select_related("candidate").first()
    surveys = [{"response": response, "answers": answer_rows(response)} for response in assessment_survey_responses(assessment)]
    label, description, next_action, tone, _ = STATUS_COPY[assessment.status]
    return render(request, "accounts/committee_assessment_detail.html", {
        "assessment": assessment, "semester_label": semester_label(semester), "report": report,
        "ratings": [{"label": key, "value": value, "percent": round(100 * int(value) / maximum) if str(value).isdigit() else 0}
                    for key, value in (report.ratings.items() if report else [])],
        "maximum_rating": maximum, "rating_labels": rating_labels, "observer": observer.candidate if observer else None,
        "selected_option": observer.selected_option if observer else None,
        "surveys": surveys, "status_label": label, "status_tone": tone, "next_action": next_action,
        "form_deadline": deadline_state(semester.feedback_deadline), "deadlines": semester_deadlines(semester),
        "has_reflection": any([assessment.reflection_strengths, assessment.reflection_growth, assessment.reflection_additional]),
        "can_release_observer": observer is not None and report is None and assessment.status in RELEASABLE_STATUSES,
        **_detail_extras(assessment),
    })


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_survey_response(request, response_id):
    response = get_object_or_404(SurveyResponse.objects.select_related("faculty", "submitted_by"), pk=response_id)
    assessment = survey_assessment(response)
    require_not_own(request.user, assessment)
    return render(request, "accounts/committee_survey_response.html", {
        "response": response, "assessment": assessment, "answers": answer_rows(response),
        "semester": assessment.cycle.semester if assessment else None,
        "semester_label": semester_label(assessment.cycle.semester) if assessment else "",
    })
