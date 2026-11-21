"""Backend-connected committee, administration, and supporting screens."""
import csv
import re
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Max, Q, TextField
from django.db.models.functions import Cast
from django.utils.dateformat import time_format
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from courses.models import Course, Section, Semester, TeachingAssignment
from evaluations.deadlines import deadline_state, form_deadline_passed, semester_deadlines
from evaluations.models import Assessment, EvaluationCycle, ObservationReport, SurveyConfiguration
from evaluations.surveys import SURVEY_QUESTIONS, semester_survey_responses, survey_assessments, survey_progress
from evaluations.metrics import semester_kpis
from evaluations.cycles import sync_cycles, due_state
from evaluations.next_step import load_cycle_steps
from evaluations.presentation import STATUS_COPY, faculty_evaluation_summary, semester_label
from evaluations.services import SelectionClosed, StatusTransitionError, change_assessment_status, observer_selection_preview, open_observer_selection, signup_deadline_state
from faculty.models import Faculty
from observations.models import ObserverRequest, ObserverOffer
from observations.matching import strict_recommendations
from observations.invitations import RELEASABLE_STATUSES, REOPENABLE_OFFER_STATUSES, invite_candidates, release_observer, InvitationError
from evaluations.authorization import WorkflowDenied
from observations.services import ObserverRequestError, create_observer_request, recommended_observers, update_observer_request

from . import roles, security
from .decorators import role_required
from .faculty_link import FacultyLinkError, get_faculty_for_user
from .forms import AccountCreateForm, AccountEditForm, CourseRecordForm, CycleRecordForm, FacultyRecordForm, SemesterFilterForm, SurveyConfigurationForm
from .models import FacultyAccountLink, SecurityEvent


def _page(request, queryset):
    page = Paginator(queryset, 20).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    page.querystring = params.urlencode()
    return page


def _table_page(request, rows):
    """50 rows per page for the committee tracking tables. `rows` is already a list, so this adds no queries."""
    page = Paginator(rows, 50).get_page(request.GET.get("page"))
    params = request.GET.copy()
    params.pop("page", None)
    page.querystring = params.urlencode()
    return page


def _semester(request):
    """The semester the committee is looking at.

    A chosen semester sticks for this browser. Opening the page with no
    semester in the address no longer jumps back to the semester happening today.
    """
    form = SemesterFilterForm(request.GET)
    selected = form.cleaned_data.get("semester") if form.is_valid() else None
    if selected is None and not request.GET.get("semester"):
        remembered = request.session.get("committee_semester_id")
        if remembered:
            selected = Semester.objects.filter(pk=remembered).first()
    if selected is None:
        today = timezone.localdate()
        selected = Semester.objects.filter(starts_on__lte=today, ends_on__gte=today).order_by("-starts_on").first()
        selected = selected or Semester.objects.order_by("-starts_on").first()
    if selected is not None:
        request.session["committee_semester_id"] = selected.pk
    if not request.GET.get("semester"):
        form = SemesterFilterForm(initial={"semester": selected})
    return selected, form


CYCLE_STATE_FILTERS = (
    ("", "All statuses"),
    ("not_signed_up", "Not signed up"),
    ("in_progress", "In progress"),
    ("form_submitted", "Evaluation form submitted"),
    ("complete", "Complete"),
    ("attention", "Needs attention / overdue"),
)


def search_terms(request):
    return " ".join(request.GET.get("q", "").replace("\x00", "").split())[:100]


COURSE_CODE = re.compile(r"^([A-Za-z]{2,4})[-_]?(\d{3,4}[A-Za-z]?)$")


def search_tokens(query):
    """Split a query into words, treating a joined class code such as CS3300 or CS-3300 as "CS 3300"."""
    tokens = []
    for term in query.split():
        match = COURSE_CODE.match(term)
        tokens.extend(match.groups() if match else [term])
    return tokens


def text_matches(query, *parts):
    """True when every search word appears in the joined text."""
    blob = search_text(*parts)
    return all(term.lower() in blob for term in search_tokens(query))


def search_text(*parts):
    """One lowercase line for data-search. Extra spaces are collapsed."""
    words = []
    for part in parts:
        if part is None or part == "":
            continue
        words.extend(str(part).replace("\x00", " ").split())
    return " ".join(words).lower()


def course_search_text(course):
    """Both "cs 3300" and "cs3300", plus the title, so either typing style matches."""
    if course is None:
        return ""
    prefix = (course.subject_prefix or "").strip()
    number = (course.course_number or "").strip()
    return search_text(f"{prefix} {number}", f"{prefix}{number}", course.title)


def taught_search_text(assignment):
    section = assignment.section
    parts = [course_search_text(section.course), section.number, section.class_number]
    for meeting in section.meetings.all():
        parts.append(meeting.get_weekday_display())
        if meeting.start_time:
            parts.append(time_format(meeting.start_time, "g:i A"))
        if meeting.end_time:
            parts.append(time_format(meeting.end_time, "g:i A"))
    return search_text(*parts)


def option_search_text(options):
    parts = []
    for option in options or []:
        if isinstance(option, dict):
            parts.extend([option.get("date"), option.get("time"), option.get("location")])
        else:
            parts.append(option)
    return search_text(*parts)


def live_search_mode(server_filtered, page):
    """Filter in the browser when every row is on the page. Otherwise fetch the table."""
    if server_filtered or page.paginator.num_pages > 1:
        return "fetch"
    return "client"


def cycle_search_filter(query):
    """Every word must match the faculty name, email, rank, department, or a class this semester.

    The queryset has to be annotated with options_text (the proposed dates and times).
    Class numbers stay exact, so 9000 does not match 90003. Section numbers are exact too.
    """
    condition = Q()
    for term in search_tokens(query):
        condition &= (
            Q(faculty__display_name__icontains=term) | Q(faculty__rank__icontains=term)
            | Q(faculty__department__icontains=term)
            | Q(faculty__account_link__account__email__icontains=term)
            | Q(faculty__account_link__account__username__icontains=term)
            | Q(assessment__course__subject_prefix__iexact=term)
            | Q(assessment__course__course_number__icontains=term)
            | Q(assessment__course__title__icontains=term)
            | Q(faculty__teaching_assignments__section__course__course_number__icontains=term,
                faculty__teaching_assignments__section__semester=F("semester"))
            | Q(faculty__teaching_assignments__section__course__subject_prefix__iexact=term,
                faculty__teaching_assignments__section__semester=F("semester"))
            | Q(faculty__teaching_assignments__section__course__title__icontains=term,
                faculty__teaching_assignments__section__semester=F("semester"))
            | Q(faculty__teaching_assignments__section__class_number__iexact=term,
                faculty__teaching_assignments__section__semester=F("semester"))
            | Q(faculty__teaching_assignments__section__number__iexact=term,
                faculty__teaching_assignments__section__semester=F("semester"))
            | Q(options_text__icontains=term)
        )
    return condition


def _row_state(row):
    assessment = row["assessment"]
    if row["cycle"].status == EvaluationCycle.Status.COMPLETE:
        return "complete"
    if row["overdue"] or (assessment and assessment.status in ("overdue", "needs_ac")):
        return "attention"
    if assessment is None:
        return "not_signed_up"
    if row["report"] is not None:
        return "form_submitted"
    return "in_progress"


def course_choices(courses, include_none=False):
    """Blank means every course. "none" is the row for a record that has no course yet."""
    choices = [("", "All courses")]
    choices.extend((str(course.pk), f"{course.subject_prefix} {course.course_number} · {course.title}") for course in courses)
    if include_none:
        choices.append(("none", "Course not selected"))
    return choices


def picked_course(request, choices):
    course = request.GET.get("course", "")
    return course if course in {value for value, _label in choices} else ""


def semester_course_choices(semester):
    """Courses signed up for this semester, plus a choice for rows that have none yet."""
    if semester is None:
        return course_choices([])
    courses = Course.objects.filter(evaluation_signups__cycle__semester=semester).distinct().order_by(
        "subject_prefix", "course_number", "title")
    missing = EvaluationCycle.objects.filter(semester=semester).filter(
        Q(assessment__isnull=True) | Q(assessment__course__isnull=True)).exists()
    return course_choices(courses, include_none=missing)


def faculty_course_choices(semester):
    """Courses taught or signed up for this semester, for the faculty list."""
    if semester is None:
        return course_choices([])
    courses = Course.objects.filter(
        Q(sections__semester=semester) | Q(evaluation_signups__cycle__semester=semester),
    ).distinct().order_by("subject_prefix", "course_number", "title")
    taught = TeachingAssignment.objects.filter(section__semester=semester).values("faculty_id")
    signed = Assessment.objects.filter(cycle__semester=semester, course__isnull=False).values("faculty_id")
    missing = Faculty.objects.exclude(pk__in=taught).exclude(pk__in=signed).exists()
    return course_choices(courses, include_none=missing)


def _search_context(request, semester):
    state = request.GET.get("state", "")
    choices = semester_course_choices(semester)
    return {"query": search_terms(request), "state": state if state in dict(CYCLE_STATE_FILTERS) else "",
            "state_filters": CYCLE_STATE_FILTERS, "course": picked_course(request, choices), "course_filters": choices}


def _cycle_rows(semester, query="", state="", course=""):
    cycles = EvaluationCycle.objects.filter(semester=semester).select_related(
        "faculty__account_link__account", "semester", "assessment__course")
    if query:
        matched = EvaluationCycle.objects.filter(semester=semester).annotate(
            options_text=Cast("assessment__availability_options", output_field=TextField()),
        ).filter(cycle_search_filter(query))
        cycles = cycles.filter(pk__in=matched.values("pk"))
    reports = {report.assessment_id: report for report in ObservationReport.objects.filter(
        assessment__cycle__semester=semester).select_related("observer", "assessment__cycle__semester")}
    # One query for every class taught this semester, grouped by (faculty, course), instead of one per row.
    taught = {}
    by_faculty = {}
    for item in TeachingAssignment.objects.filter(section__semester=semester).select_related(
            "section__course").prefetch_related("section__meetings"):
        taught.setdefault((item.faculty_id, item.section.course_id), []).append(item)
        by_faculty.setdefault(item.faculty_id, []).append(item)
    cycles = list(cycles)
    steps = load_cycle_steps(cycles)["steps"] if cycles else {}
    rows = []
    for cycle in cycles:
        assessment = getattr(cycle, "assessment", None)
        if cycle.status == EvaluationCycle.Status.COMPLETE:
            label, tone, next_action = "Complete", "green", "No action required"
        elif assessment:
            label, _, next_action, tone, _ = STATUS_COPY[assessment.status]
        else:
            label, tone, next_action = "Not signed up", "neutral", "Complete evaluation sign-up"
        rank_state, _ = due_state(cycle.faculty, cycle.semester)
        overdue = cycle.status != EvaluationCycle.Status.COMPLETE and (
            signup_deadline_state(cycle, signed_up=assessment is not None) == "overdue"
            or rank_state == "overdue"
            or (cycle.due_date is not None and cycle.due_date < timezone.localdate())
        )
        if overdue:
            label, tone, next_action = ("Sign-up overdue", "rust", "Follow up on missed sign-up") if assessment is None else ("Evaluation overdue", "rust", "Complete or resolve outstanding observation")
        step = steps.get(cycle.pk)
        if step is not None and not overdue:
            next_action = step.waiting_text
        sections = []
        if assessment and assessment.course_id:
            sections = [{"number": a.section.number, "meetings": list(a.section.meetings.all())}
                        for a in taught.get((cycle.faculty_id, assessment.course_id), [])]
        link = getattr(cycle.faculty, "account_link", None)
        account = link.account if link else None
        report = reports.get(assessment.pk) if assessment else None
        row = {"cycle": cycle, "assessment": assessment, "label": label, "tone": tone,
               "next_action": next_action, "overdue": overdue, "report": report,
               "form_late": bool(assessment and report is None and assessment.status in ("observation_scheduled", "form_pending", "signature_pending")
                                 and form_deadline_passed(cycle.semester)),
               "sections": sections, "email": account.email if account else ""}
        row["state"] = _row_state(row)
        row["course_key"] = str(assessment.course_id) if assessment and assessment.course_id else "none"
        row["search"] = search_text(
            cycle.faculty.display_name, row["email"], account.username if account else "",
            cycle.faculty.rank, cycle.faculty.department, label,
            course_search_text(assessment.course) if assessment and assessment.course_id else "",
            option_search_text(assessment.availability_options) if assessment else "",
            *(taught_search_text(item) for item in by_faculty.get(cycle.faculty_id, [])),
        )
        if state and row["state"] != state:
            continue
        if course and row["course_key"] != course:
            continue
        rows.append(row)
    return rows


def _selection_open(semester):
    """True once the sign-up deadline has passed, or when no deadline is set."""
    if semester is None or semester.signup_deadline is None:
        return True
    return timezone.now() >= semester.signup_deadline


def _observation_requests_open(semester):
    """True once the observation deadline has passed."""
    if semester is None or semester.observation_deadline is None:
        return False
    return timezone.now() >= semester.observation_deadline


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_overview(request):
    semester, filter_form = _semester(request)
    rows = _cycle_rows(semester)
    search = _search_context(request, semester)
    filtered = bool(search["query"] or search["state"] or search["course"])
    visible_rows = _cycle_rows(semester, search["query"], search["state"], search["course"]) if filtered else rows
    page = _table_page(request, visible_rows)
    survey = SurveyConfiguration.objects.filter(semester=semester).first() if semester else None
    kpis = semester_kpis(semester)
    shortfalls = []
    for row in rows:
        assessment = row["assessment"]
        if assessment and assessment.status in ("signed_up", "candidates_ready", "needs_ac") and assessment.course_id:
            available_count = kpis["recommendation_counts"][assessment.pk]
            if available_count < 5:
                shortfalls.append({"assessment": assessment, "available": available_count})
    context = {
        "selected_semester": semester, "semester_label": semester_label(semester) if semester else "No semester",
        "filter_form": filter_form, "cycle_rows": page, "page_obj": page, "match_count": len(visible_rows),
        "total_rows": len(rows), "live_mode": live_search_mode(filtered, page), **search,
        "awaiting_count": sum(row["assessment"] is None and row["cycle"].status != "complete" for row in rows),
        "active_count": sum(row["assessment"] is not None and row["cycle"].status != "complete" and row["assessment"].status != "cancelled" for row in rows),
        "overdue_count": sum(row["overdue"] for row in rows),
        "complete_count": sum(row["cycle"].status == "complete" for row in rows),
        "survey": survey, "deadlines": semester_deadlines(semester),
        "submitted_forms": sorted((row for row in rows if row["report"] is not None),
                                  key=lambda row: row["report"].submitted_at, reverse=True),
        "survey_count": semester_survey_responses(semester).count() if semester else 0,
        "kpis": kpis, "matching_shortfalls": shortfalls,
        "selection_open": _selection_open(semester),
        "observation_requests_open": _observation_requests_open(semester),
    }
    template = "accounts/_cycle_live_results.html" if request.headers.get("X-Live-Search") == "1" else "accounts/committee_dashboard.html"
    return render(request, template, context)


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_cycles(request):
    semester, filter_form = _semester(request)
    search = _search_context(request, semester)
    rows = _cycle_rows(semester, search["query"], search["state"], search["course"])
    page = _table_page(request, rows)
    context = {
        "selected_semester": semester, "filter_form": filter_form, **search,
        "cycle_rows": page, "page_obj": page, "match_count": len(rows),
        "total_rows": EvaluationCycle.objects.filter(semester=semester).count() if semester else 0,
        "live_mode": live_search_mode(bool(search["query"] or search["state"] or search["course"]), page),
        "selection_open": _selection_open(semester),
    }
    template = "accounts/_cycle_live_results.html" if request.headers.get("X-Live-Search") == "1" else "accounts/committee_cycles.html"
    return render(request, template, context)


@role_required(roles.ASSESSMENT_COMMITTEE)
def cycle_edit(request, cycle_id=None):
    from evaluations.authorization import own_faculty_id
    cycle = get_object_or_404(EvaluationCycle, pk=cycle_id) if cycle_id else None
    own = own_faculty_id(request.user)
    if cycle is not None and own is not None and cycle.faculty_id == own:
        raise WorkflowDenied("You can't edit your own evaluation cycle. Another committee member will handle it.")
    initial = {key: request.GET[key] for key in ("faculty", "semester") if cycle is None and request.GET.get(key, "").isdigit()}
    if cycle is None and "semester" not in initial and request.session.get("committee_semester_id"):
        initial["semester"] = request.session["committee_semester_id"]
    if initial.get("faculty") or request.GET.get("approve_early") == "1":
        initial["approve_early"] = True  # Arrived from "Approve early evaluation" on the Faculty members page.
    if request.method == "POST" and request.POST.get("send_another") == "1" and cycle is not None:
        from evaluations.services import send_another_evaluation_request
        from .notifications import notify_evaluation_reopened
        send_another_evaluation_request(cycle, request.user)
        notify_evaluation_reopened(cycle)
        messages.success(request, "Another evaluation request was sent. They can sign up again for this semester.")
        return redirect(f"{reverse('accounts:committee_cycles')}?semester={cycle.semester_id}")
    form = CycleRecordForm(request.POST or None, instance=cycle, actor=request.user, initial=initial)
    if request.method == "POST" and form.is_valid() and own is not None and form.cleaned_data["faculty"].pk == own:
        form.add_error("faculty", "You can't create or move an evaluation cycle onto your own faculty record.")
    if request.method == "POST" and form.is_valid():
        creating = cycle is None
        saved = form.save()
        if creating:
            from .notifications import notify_cycle_started
            notify_cycle_started(saved)
        if getattr(form, "restarted", False):
            messages.success(request, "Finished evaluation cleared. They can sign up again for this semester.")
        else:
            messages.success(request, "Evaluation cycle saved.")
        return redirect(f"{reverse('accounts:committee_cycles')}?semester={saved.semester_id}")
    return render(request, "accounts/management_form.html", {
        "heading": "Edit evaluation cycle" if cycle else "Create evaluation cycle",
        "form": form, "back_route": "accounts:committee_cycles", "send_another": cycle is not None,
    })


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_open_selection(request, semester_id):
    """Requirement 9: show each signup, its top-5 observers, alerts, and one notify button."""
    semester = get_object_or_404(Semester, pk=semester_id)
    selection_open = _selection_open(semester)
    if request.method == "POST":
        try:
            result = open_observer_selection(request.user, semester)
        except SelectionClosed as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                f"Opened observer selection for {result['opened']} sign-ups. "
                f"{result['short']} have fewer than five matches. "
                "Short lists are on this page and the committee overview.",
            )
        return redirect("accounts:committee_open_selection", semester.pk)
    preview = observer_selection_preview(request.user, semester)
    return render(request, "accounts/committee_observer_selection.html", {
        "selected_semester": semester,
        "semester_label": semester_label(semester),
        "selection_open": selection_open,
        **preview,
    })


@role_required(roles.ASSESSMENT_COMMITTEE)
@require_POST
def committee_transition(request, assessment_id):
    assessment = get_object_or_404(Assessment, pk=assessment_id)
    try:
        change_assessment_status(request.user, assessment, request.POST.get("status"), expected_status=request.POST.get("expected_status", ""))
    except StatusTransitionError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Evaluation status updated.")
        from .notifications import notify_candidates_ready, notify_observee
        if request.POST.get("status") == Assessment.Status.CANDIDATES_READY:
            notify_candidates_ready(assessment)
        elif request.POST.get("status") == Assessment.Status.OBSERVATION_SCHEDULED:
            notify_observee(
                assessment, stage=request.POST["status"],
                message="Your evaluation is ready for the next observation step. Please review your dashboard.",
                action_url=reverse("accounts:faculty_dashboard"),
            )
    return redirect("accounts:committee_cycles")


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_coordinate_observer(request, assessment_id):
    from evaluations.authorization import require_not_own
    assessment = get_object_or_404(Assessment.objects.select_related("faculty", "course"), pk=assessment_id)
    require_not_own(request.user, assessment)
    if request.method == "POST":
        try:
            if assessment.status == Assessment.Status.SIGNED_UP:
                change_assessment_status(
                    request.user, assessment, Assessment.Status.CANDIDATES_READY,
                    expected_status=Assessment.Status.SIGNED_UP,
                )
                assessment.refresh_from_db()
            chosen = request.POST.getlist("candidate_ids") or [request.POST.get("candidate_id")]
            offers = invite_candidates(request.user, assessment, chosen)
        except (ObserverRequestError, StatusTransitionError, WorkflowDenied, InvitationError) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{len(offers)} observer invitation(s) sent. Faculty can now confirm available times.")
            skipped = len(set(chosen)) - len(offers)
            if skipped > 0:
                messages.info(request, f"{skipped} selected observer(s) already had an open invitation and were skipped.")
            return redirect("accounts:committee_assignments")
        return redirect("accounts:committee_coordinate_observer", assessment.pk)
    return _render_recommendations(request, assessment, read_only=False)


def _render_recommendations(request, assessment, *, read_only):
    eligible, eligible_count = strict_recommendations(assessment)
    offers = {offer.candidate_id: offer for offer in assessment.observer_offers.all()}
    for person in eligible:
        person.offer = offers.get(person.pk)
        person.invite_open = person.offer is not None and person.offer.status not in REOPENABLE_OFFER_STATUSES
    return render(request, "accounts/committee_coordinate_observer.html", {
        "assessment": assessment, "eligible": eligible, "eligible_count": eligible_count,
        "can_send": not read_only and assessment.status in (Assessment.Status.SIGNED_UP, Assessment.Status.CANDIDATES_READY),
        "read_only": read_only,
        "options": assessment.availability_options or [],
    })


@role_required(roles.ADMINISTRATOR)
@require_GET
def admin_observer_recommendations(request, assessment_id):
    """Administrators see the same recommendations, view only (permission matrix, decision 8)."""
    assessment = get_object_or_404(Assessment.objects.select_related("faculty", "course"), pk=assessment_id)
    return _render_recommendations(request, assessment, read_only=True)


def _assignment_filter(query):
    filt = Q()
    for term in search_tokens(query):
        filt &= (
            Q(assessment__faculty__display_name__icontains=term) |
            Q(candidate__display_name__icontains=term) |
            Q(assessment__course__subject_prefix__icontains=term) |
            Q(assessment__course__course_number__icontains=term) |
            Q(assessment__course__title__icontains=term)
        )
    return filt


def _assignment_course_choices():
    courses = Course.objects.filter(
        Q(evaluation_signups__observer_requests__isnull=False) | Q(evaluation_signups__observer_offers__isnull=False),
    ).distinct().order_by("subject_prefix", "course_number", "title")
    missing = ObserverRequest.objects.filter(assessment__course__isnull=True).exists() or ObserverOffer.objects.filter(
        assessment__course__isnull=True).exists()
    return course_choices(courses, include_none=missing)


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_assignments(request):
    query = search_terms(request)
    choices = _assignment_course_choices()
    course = picked_course(request, choices)
    rows = ObserverRequest.objects.select_related("assessment__faculty", "assessment__course", "candidate").order_by("-sent_at")
    offers = ObserverOffer.objects.select_related("assessment__faculty", "assessment__course", "candidate").order_by("-sent_at")
    offer_total, request_total = offers.count(), rows.count()
    if course == "none":
        rows, offers = rows.filter(assessment__course__isnull=True), offers.filter(assessment__course__isnull=True)
    elif course:
        rows, offers = rows.filter(assessment__course_id=course), offers.filter(assessment__course_id=course)
    if query:
        narrowed = _assignment_filter(query)
        rows, offers = rows.filter(narrowed), offers.filter(narrowed)
    page = _page(request, rows)
    context = {
        "page_obj": page, "candidate_offers": offers, "query": query, "course": course, "course_filters": choices,
        "offer_total": offer_total, "request_total": request_total,
        "releasable_statuses": sorted(RELEASABLE_STATUSES),
        "live_mode": live_search_mode(bool(query or course), page),
    }
    template = "accounts/_assignment_live_results.html" if request.headers.get("X-Live-Search") == "1" else "accounts/committee_assignments.html"
    return render(request, template, context)


@role_required(roles.ASSESSMENT_COMMITTEE)
@require_POST
def committee_cancel_request(request, request_id):
    row = get_object_or_404(ObserverRequest, pk=request_id)
    try:
        update_observer_request(request.user, row, "cancelled")
    except (ObserverRequestError, StatusTransitionError) as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Observer request cancelled.")
    return redirect("accounts:committee_assignments")


@role_required(roles.ASSESSMENT_COMMITTEE)
@require_POST
def committee_release_observer(request, assessment_id):
    """Release the confirmed observer (sick, conflict of interest, no-show) and return the evaluation to matching."""
    assessment = get_object_or_404(Assessment, pk=assessment_id)
    try:
        released = release_observer(request.user, assessment, reason=request.POST.get("reason", ""))
    except (InvitationError, StatusTransitionError) as exc:
        messages.error(request, str(exc))
        return redirect("accounts:committee_assessment_detail", assessment.pk)
    messages.success(request, f"{released.candidate.display_name} was released. Invite a replacement observer below.")
    return redirect("accounts:committee_coordinate_observer", assessment.pk)


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_reports(request):
    semester, form = _semester(request)
    rows = _cycle_rows(semester)
    search = _search_context(request, semester)
    filtered = bool(search["query"] or search["state"] or search["course"])
    visible = _cycle_rows(semester, search["query"], search["state"], search["course"]) if filtered else rows
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="evaluation-report.csv"'
        writer = csv.writer(response)
        writer.writerow(["Faculty", "Semester", "Course", "Preferred day", "Status", "Next action",
                         "Evaluation form submitted", "Form late", "Reflection late"])
        for row in rows:
            assessment = row["assessment"]
            report = row["report"]
            values = [row["cycle"].faculty.display_name, semester_label(row["cycle"].semester), str(assessment.course) if assessment and assessment.course else "", str(assessment.preferred_date or "") if assessment else "", row["label"], row["next_action"],
                      timezone.localtime(report.submitted_at).strftime("%Y-%m-%d") if report else "",
                      ("Yes" if report.submitted_late else "No") if report else "",
                      ("Yes" if assessment.reflection_late else "No") if assessment and assessment.acknowledged_at else ""]
            writer.writerow(["'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else value for value in values])
        return response
    page = _table_page(request, visible)
    context = {
        "selected_semester": semester, "filter_form": form, "cycle_rows": page, "page_obj": page,
        "match_count": len(visible), "total_rows": len(rows), "kpis": semester_kpis(semester),
        "live_mode": live_search_mode(filtered, page), **search,
    }
    template = "accounts/_cycle_live_results.html" if request.headers.get("X-Live-Search") == "1" else "accounts/committee_reports.html"
    return render(request, template, context)


@role_required(roles.ASSESSMENT_COMMITTEE)
def survey_edit(request, semester_id):
    """Survey wording, survey deadline, and every submitted/outstanding response for one semester."""
    semester = get_object_or_404(Semester, pk=semester_id)
    instance = SurveyConfiguration.objects.filter(semester=semester).first()
    form = SurveyConfigurationForm(request.POST or None, instance=instance, semester=semester)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            locked = Semester.objects.select_for_update().get(pk=semester.pk)
            data = {key: (form.cleaned_data[key] or "").strip() for key in ("system_experience", "overall_feedback")}
            if instance is not None or any(data.values()):
                SurveyConfiguration.objects.update_or_create(semester=semester, defaults={**data, "updated_by": request.user})
            locked.survey_deadline = form.cleaned_data["survey_deadline"]
            locked.save(update_fields=["survey_deadline"])
        messages.success(request, "Survey wording and deadline saved.")
        return redirect("accounts:committee_survey", semester_id=semester.pk)
    responses = list(semester_survey_responses(semester).order_by("-submitted_at"))
    linked = survey_assessments(responses)
    progress = survey_progress(semester)
    query = search_terms(request)
    course_filters = semester_course_choices(semester)
    course = picked_course(request, course_filters)
    response_rows = [{"response": response, "assessment": linked[response.pk]} for response in responses]
    outstanding = progress["outstanding"]

    def survey_text(person, role, assessment):
        signed = assessment.course if assessment is not None and assessment.course_id else None
        observee = assessment.faculty.display_name if assessment is not None else ""
        return text_matches(query, person, role, observee, signed, signed.title if signed else "")

    def course_ok(assessment):
        if not course:
            return True
        key = str(assessment.course_id) if assessment is not None and assessment.course_id else "none"
        return key == course

    if query or course:
        response_rows = [row for row in response_rows if course_ok(row["assessment"]) and (
            not query or survey_text(row["response"].faculty.display_name, row["response"].get_role_display(), row["assessment"]))]
        outstanding = [row for row in outstanding if course_ok(row["assessment"]) and (
            not query or survey_text(row["person"].display_name, row["role"], row["assessment"]))]
    context = {
        "semester": semester, "semester_label": semester_label(semester), "form": form, "survey": instance,
        "responses": response_rows, "response_total": len(responses), "outstanding": outstanding,
        "outstanding_total": len(progress["outstanding"]), "shown_count": len(response_rows) + len(outstanding),
        "query": query, "course": course, "course_filters": course_filters, "progress": progress,
        "survey_deadline": deadline_state(semester.survey_deadline), "questions": SURVEY_QUESTIONS,
        "live_mode": "fetch" if query or course else "client",
    }
    template = "accounts/_survey_live_results.html" if request.headers.get("X-Live-Search") == "1" else "accounts/committee_survey.html"
    return render(request, template, context)

def _faculty_query(request):
    rows = Faculty.objects.select_related("account_link__account").prefetch_related("teaching_assignments__section__course")
    query = request.GET.get("q", "").strip()
    if query:
        rows = rows.filter(Q(display_name__icontains=query) | Q(department__icontains=query) | Q(school__icontains=query) | Q(rank__icontains=query))
    for name in ("department", "school", "rank"):
        if request.GET.get(name):
            rows = rows.filter(**{name: request.GET[name]})
    state = request.GET.get("status")
    if state == "active":
        rows = rows.filter(account_link__account__is_active=True)
    elif state == "inactive":
        rows = rows.filter(account_link__account__is_active=False)
    elif state == "unlinked":
        rows = rows.filter(account_link__isnull=True)
    return rows


@role_required(roles.ADMINISTRATOR)
def administrator_dashboard(request):
    return render(request, "accounts/admin_dashboard.html", {
        "faculty_count": Faculty.objects.count(), "account_count": get_user_model().objects.count(),
        "course_count": Course.objects.count(), "unlinked_count": Faculty.objects.filter(account_link__isnull=True).count(),
        "page_obj": _page(request, _faculty_query(request)),
    })


@role_required(roles.ADMINISTRATOR)
def admin_faculty(request):
    return render(request, "accounts/admin_faculty.html", {
        "page_obj": _page(request, _faculty_query(request)),
        "departments": Faculty.objects.order_by("department").values_list("department", flat=True).distinct(),
        "schools": Faculty.objects.exclude(school__isnull=True).exclude(school="").order_by("school").values_list("school", flat=True).distinct(),
        "ranks": Faculty.objects.order_by("rank").values_list("rank", flat=True).distinct(),
    })


@role_required(roles.ADMINISTRATOR)
def faculty_detail(request, faculty_id):
    faculty = get_object_or_404(Faculty.objects.select_related("account_link__account"), pk=faculty_id)
    assignments = TeachingAssignment.objects.filter(faculty=faculty).select_related("section__course", "section__semester").prefetch_related("section__meetings")
    cycles = faculty.evaluation_cycles.select_related("semester")
    return render(request, "accounts/admin_faculty_detail.html", {"record": faculty, "assignments": assignments, "cycles": cycles})


@role_required(roles.ADMINISTRATOR)
def faculty_edit(request, faculty_id=None):
    faculty = get_object_or_404(Faculty, pk=faculty_id) if faculty_id else None
    form = FacultyRecordForm(request.POST or None, instance=faculty)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                record = form.save()
                account = form.cleaned_data["linked_account"]
                FacultyAccountLink.objects.filter(faculty=record).exclude(account=account).delete()
                if account:
                    get_user_model().objects.select_for_update().get(pk=account.pk)
                    FacultyAccountLink.objects.update_or_create(faculty=record, defaults={"account": account})
        except IntegrityError:
            form.add_error("linked_account", "This account was linked elsewhere. Reload and choose an available account.")
        else:
            messages.success(request, "Faculty record saved.")
            return redirect("accounts:admin_faculty_detail", faculty_id=record.pk)
    return render(request, "accounts/management_form.html", {"heading": "Edit faculty" if faculty else "Add Faculty", "form": form, "back_route": "accounts:admin_faculty"})


@role_required(roles.ADMINISTRATOR)
def admin_accounts(request):
    rows = get_user_model().objects.prefetch_related("groups").order_by("username")
    query = request.GET.get("q", "").strip()
    if query:
        rows = rows.filter(Q(username__icontains=query) | Q(email__icontains=query) | Q(first_name__icontains=query) | Q(last_name__icontains=query))
    return render(request, "accounts/admin_accounts.html", {"page_obj": _page(request, rows)})


@role_required(roles.ADMINISTRATOR)
def account_edit(request, account_id=None):
    user = get_object_or_404(get_user_model(), pk=account_id) if account_id else None
    form = AccountEditForm(request.POST or None, instance=user, actor=request.user) if user else AccountCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            form.save()
        messages.success(request, "Account saved.")
        return redirect("accounts:admin_accounts")
    return render(request, "accounts/management_form.html", {"heading": "Edit account" if user else "Create account", "form": form, "back_route": "accounts:admin_accounts"})


@role_required(roles.ADMINISTRATOR)
def admin_courses(request):
    rows = Course.objects.annotate(section_count=Count("sections")).order_by("subject_prefix", "course_number", "pk")
    query = request.GET.get("q", "").strip()
    if query:
        rows = rows.filter(Q(title__icontains=query) | Q(subject_prefix__icontains=query) | Q(course_number__icontains=query))
    return render(request, "accounts/admin_courses.html", {"page_obj": _page(request, rows)})


@role_required(roles.ADMINISTRATOR)
def course_detail(request, course_id):
    course = get_object_or_404(Course, pk=course_id)
    sections = course.sections.select_related("semester").prefetch_related("meetings", "teaching_assignments__faculty")
    return render(request, "accounts/admin_course_detail.html", {"record": course, "sections": sections})


@role_required(roles.ADMINISTRATOR)
def course_edit(request, course_id=None):
    course = get_object_or_404(Course, pk=course_id) if course_id else None
    form = CourseRecordForm(request.POST or None, instance=course)
    if request.method == "POST" and form.is_valid():
        course = form.save()
        messages.success(request, "Course saved.")
        return redirect("accounts:admin_course_detail", course_id=course.pk)
    return render(request, "accounts/management_form.html", {"heading": "Edit course" if course else "Add course", "form": form, "back_route": "accounts:admin_courses"})


@role_required(roles.ADMINISTRATOR)
def admin_imports(request):
    sources = Course.objects.exclude(source_provider__isnull=True).values("source_provider").annotate(records=Count("pk"), checked_at=Max("source_checked_at")).order_by("source_provider")
    return render(request, "accounts/admin_imports.html", {"sources": sources, "imported_sections": Section.objects.exclude(source_provider__isnull=True).count()})


@login_required
def help_guidance(request):
    requested_workspace = request.GET.get("workspace", "")
    allowed = roles.user_roles(request.user)
    if requested_workspace == "committee" and roles.ASSESSMENT_COMMITTEE in allowed:
        workspace_role = "committee"
        workspace_shell = "accounts/management_base.html"
        breadcrumb = "Assessment Committee / Help & guidance"
        intro = "Quick guidance for Assessment Committee evaluation-cycle and observer coordination tasks."
    elif requested_workspace == "admin" and roles.ADMINISTRATOR in allowed:
        workspace_role = "admin"
        workspace_shell = "accounts/management_base.html"
        breadcrumb = "Administration / Help & guidance"
        intro = "Quick guidance for administrator faculty, course, account, and import tasks."
    else:
        workspace_role = "faculty"
        workspace_shell = "accounts/faculty_base.html"
        breadcrumb = "Faculty / Help & guidance"
        intro = "Quick guidance for common Faculty workspace tasks."
    return render(request, "accounts/help_guidance.html", {
        "workspace_role": workspace_role,
        "workspace_shell": workspace_shell,
        "help_breadcrumb": breadcrumb,
        "help_intro": intro,
        "faculty_page": "help" if workspace_role == "faculty" else "",
    })


@role_required(roles.FACULTY)
def evaluation_document(request, document):
    if document not in ("form", "review"):
        raise Http404
    try:
        faculty = get_faculty_for_user(request.user)
    except FacultyLinkError:
        return render(request, "accounts/faculty_unlinked.html", status=403)
    summary = faculty_evaluation_summary(faculty)
    if request.method != "GET":
        return HttpResponse("This step is not available in the current evaluation workflow.", status=409)
    return render(request, "accounts/evaluation_document.html", {
        "faculty": faculty, "faculty_initials": "".join(part[0] for part in faculty.display_name.split()[:2]),
        "faculty_page": document, "evaluation_summary": summary, "document": document,
    })


@role_required(roles.ADMINISTRATOR)
def admin_security(request):
    """Security activity log: sign-ins, failed tries, lockouts and access denials."""
    rows = SecurityEvent.objects.select_related("user")
    event = request.GET.get("event", "")
    if event in SecurityEvent.Event.values:
        rows = rows.filter(event=event)
    query = request.GET.get("q", "").strip()
    if query:
        rows = rows.filter(username__icontains=query)
    since = timezone.now() - timedelta(hours=24)
    recent = SecurityEvent.objects.filter(created_at__gte=since)
    return render(request, "accounts/admin_security.html", {
        "page_obj": _page(request, rows), "events": SecurityEvent.Event.choices,
        "selected_event": event, "query": query,
        "locked": security.locked_usernames(),
        "signin_count": recent.filter(event=SecurityEvent.Event.LOGIN_SUCCESS).count(),
        "failed_count": recent.filter(event__in=[SecurityEvent.Event.LOGIN_FAILED, SecurityEvent.Event.LOGIN_BLOCKED]).count(),
        "denied_count": recent.filter(event=SecurityEvent.Event.PERMISSION_DENIED).count(),
        "max_attempts": security.MAX_FAILED_ATTEMPTS,
        "window_minutes": int(security.LOCKOUT_WINDOW.total_seconds() // 60),
    })


@role_required(roles.ADMINISTRATOR)
@require_POST
def admin_security_unlock(request):
    username = request.POST.get("username", "").strip()
    if username and security.is_locked(username):
        security.unlock(username, request=request, by=request.user)
        messages.success(request, f"{username} can sign in again.")
    else:
        messages.error(request, "That account is not locked.")
    return redirect("accounts:admin_security")


@role_required(roles.ASSESSMENT_COMMITTEE)
@require_POST
def committee_sync_cycles(request):
    semester = get_object_or_404(Semester, pk=request.POST.get("semester_id"))
    created = sync_cycles(semester)
    from .notifications import email_cycle_digest
    email_cycle_digest(semester, created)
    messages.success(request, f"Cycle records updated: {created} faculty newly marked due.")
    return redirect(f"{reverse('accounts:committee_cycles')}?semester={semester.pk}")
