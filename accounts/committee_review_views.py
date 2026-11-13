"""Committee view of every faculty member and their evaluation due status."""
from django.db.models import Prefetch, Q
from django.shortcuts import render

from courses.models import TeachingAssignment
from evaluations.cycles import due_state, next_due_date
from evaluations.models import EvaluationCycle
from evaluations.presentation import STATUS_COPY, semester_label
from faculty.models import Faculty

from . import roles
from .decorators import role_required
from .workspace_views import _page, _semester, search_terms, search_tokens

DUE_FILTERS = (
    ("", "All faculty"),
    ("due", "Due for evaluation"),
    ("overdue", "Overdue"),
    ("in_progress", "Evaluation in progress"),
    ("complete", "Completed this semester"),
    ("not_due", "Not due this semester"),
)


def faculty_search_filter(query, semester):
    condition = Q()
    for term in search_tokens(query):
        course = Q(teaching_assignments__section__course__course_number__icontains=term) | Q(
            teaching_assignments__section__course__subject_prefix__iexact=term) | Q(
            teaching_assignments__section__course__title__icontains=term) | Q(
            teaching_assignments__section__class_number__iexact=term)
        if semester is not None:
            course &= Q(teaching_assignments__section__semester=semester)
        condition &= (
            Q(display_name__icontains=term) | Q(rank__icontains=term) | Q(department__icontains=term)
            | Q(school__icontains=term) | Q(account_link__account__email__icontains=term)
            | Q(account_link__account__username__icontains=term) | course
        )
    return condition


def _faculty_row(person, semester):
    cycle = next((c for c in person.semester_cycles), None)
    assessment = getattr(cycle, "assessment", None) if cycle else None
    rank_state, anniversary = due_state(person, semester) if semester else ("not_due", None)
    if cycle and cycle.status == EvaluationCycle.Status.COMPLETE:
        state, label, tone = "complete", "Complete", "green"
    elif cycle and assessment and assessment.status not in ("cancelled",):
        state, label, tone = "in_progress", STATUS_COPY[assessment.status][0], STATUS_COPY[assessment.status][3]
        if rank_state == "overdue" or assessment.status == "overdue":
            state, tone = "overdue", "rust"
    elif cycle or rank_state != "not_due":
        state = "overdue" if rank_state == "overdue" else "due"
        label, tone = ("Overdue · not signed up", "rust") if state == "overdue" else ("Due · not signed up", "amber")
    else:
        state, label, tone = "not_due", "Not due", "neutral"
    courses = sorted({(str(a.section.course), a.section.class_number or "") for a in person.semester_teaching})
    link = getattr(person, "account_link", None)
    return {"faculty": person, "cycle": cycle, "assessment": assessment, "state": state, "label": label, "tone": tone,
            "courses": courses, "email": link.account.email if link else "",
            "next_due": next_due_date(person) or (cycle.due_date if cycle else None)}


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_faculty(request):
    semester, filter_form = _semester(request)
    query = search_terms(request)
    due = request.GET.get("due", "")
    due = due if due in dict(DUE_FILTERS) else ""
    people = Faculty.objects.select_related("account_link__account").prefetch_related(
        Prefetch("evaluation_cycles", queryset=EvaluationCycle.objects.filter(semester=semester).select_related("assessment__course"),
                 to_attr="semester_cycles"),
        Prefetch("teaching_assignments", queryset=TeachingAssignment.objects.filter(section__semester=semester).select_related("section__course"),
                 to_attr="semester_teaching"),
    ).order_by("display_name")
    if query:
        people = people.filter(pk__in=Faculty.objects.filter(faculty_search_filter(query, semester)).values("pk"))
    rows = [_faculty_row(person, semester) for person in people]
    counts = {key: sum(row["state"] == key for row in rows) for key, _ in DUE_FILTERS if key}
    counts["due"] += counts["overdue"]
    if due == "due":
        rows = [row for row in rows if row["state"] in ("due", "overdue")]
    elif due:
        rows = [row for row in rows if row["state"] == due]
    return render(request, "accounts/committee_faculty.html", {
        "selected_semester": semester, "semester_label": semester_label(semester) if semester else "No semester",
        "filter_form": filter_form, "query": query, "due": due, "due_filters": DUE_FILTERS,
        "page_obj": _page(request, rows), "result_count": len(rows), "counts": counts,
        "total_faculty": Faculty.objects.count(),
    })
