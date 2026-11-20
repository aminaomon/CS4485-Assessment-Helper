"""Login routing and role-aware dashboards."""
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from courses.models import TeachingAssignment
from evaluations.authorization import require_request_actor, WorkflowDenied
from evaluations.models import Assessment, EvaluationCycle
from evaluations.cycles import due_semester_label, overdue_since_label
from evaluations.presentation import STATUS_COPY, candidate_observation_offers, faculty_evaluation_summary, incoming_observer_requests, semester_label as _semester_label
from evaluations.services import EnrollmentError, StatusTransitionError, course_signup_options, enroll, evaluation_eligibility, signup_deadline_state
from observations.models import ObserverRequest, ObserverOffer
from observations.invitations import AlreadyAnswered, respond_to_offer, choose_confirmed_observer, invite_candidates, InvitationError
from observations.matching import strict_recommendations, available_options
from observations.services import ObserverRequestError, list_observer_requests, update_observer_request

from . import roles, security
from .decorators import role_required
from .faculty_link import FacultyLinkError, get_faculty_for_user
from .models import SecurityEvent


def _nav(user):
    return [
        (role, url)
        for role, url in roles.DASHBOARD_URLS.items()
        if roles.has_role(user, role)
    ]


def _next_action(status):
    return {
        EvaluationCycle.Status.DUE: "Complete evaluation sign-up",
        EvaluationCycle.Status.ACTIVE: "Continue the active evaluation workflow",
        EvaluationCycle.Status.COMPLETE: "No action required",
    }.get(status, "Review evaluation status")


def _faculty_context(user):
    """Return the faculty record and related data used by Faculty pages."""
    faculty = get_faculty_for_user(user)

    teaching_assignments = (
        TeachingAssignment.objects.filter(faculty=faculty)
        .select_related("section__course", "section__semester")
        .prefetch_related("section__meetings")
        .order_by(
            "-section__semester__starts_on",
            "section__course__subject_prefix",
            "section__course__course_number",
            "section__number",
        )
    )
    evaluation_cycles = (
        EvaluationCycle.objects.filter(faculty=faculty)
        .select_related("semester")
        .order_by("-semester__starts_on")
    )

    name_parts = faculty.display_name.split()
    initials = "".join(part[0] for part in name_parts[:2]).upper() if name_parts else "F"

    profile_teaching_assignments = []
    for assignment in teaching_assignments:
        section = assignment.section
        meetings = list(section.meetings.all())
        profile_teaching_assignments.append(
            {
                "course": f"{section.course.subject_prefix} {section.course.course_number}",
                "course_id": section.course_id,
                "title": section.course.title,
                "section": section.number,
                "section_id": section.section_id,
                "meetings": meetings,
                "semester": _semester_label(section.semester),
                "location": section.location or "Location unknown",
                "modality": section.modality or "Modality unknown",
            }
        )

    profile_evaluation_cycles = [
        {
            "id": cycle.pk,
            "semester": _semester_label(cycle.semester),
            "status": cycle.status,
            "status_label": cycle.get_status_display(),
            "due_date": cycle.due_date,
            "next_action": _next_action(cycle.status),
        }
        for cycle in evaluation_cycles
    ]

    return {
        "faculty": faculty,
        "faculty_first_name": name_parts[0] if name_parts else faculty.display_name,
        "faculty_initials": initials,
        # Keep the original QuerySets in context for existing dashboard/tests.
        "teaching_assignments": teaching_assignments,
        "evaluation_cycles": evaluation_cycles,
        # Use presentation-friendly data for Figma-aligned Faculty pages.
        "profile_teaching_assignments": profile_teaching_assignments,
        "profile_evaluation_cycles": profile_evaluation_cycles,
        "profile_current_cycle": (
            profile_evaluation_cycles[0] if profile_evaluation_cycles else None
        ),
        "nav": _nav(user),
    }


@login_required
def dashboard(request):
    """Send a signed-in user to the dashboard for their highest role."""
    for role, url in roles.DASHBOARD_URLS.items():
        if roles.has_role(request.user, role):
            return redirect(url)
    raise PermissionDenied("This account has no Assessment Helper role.")


@role_required(roles.FACULTY)
def faculty_dashboard(request):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return render(
            request,
            "accounts/faculty_unlinked.html",
            {"nav": _nav(request.user)},
            status=403,
        )
    context["faculty_page"] = "home"
    context["evaluation_summary"] = faculty_evaluation_summary(context["faculty"])
    offers = candidate_observation_offers(context["faculty"])
    legacy = [row for row in incoming_observer_requests(context["faculty"]) if row["can_decline"]]
    context["home_offer"] = offers[0] if offers else None
    shown = 1 if offers or legacy else 0
    context["home_offer_more"] = len(offers) + len(legacy) - shown
    context["incoming_requests"] = legacy
    return render(request, "accounts/faculty_dashboard.html", context)


@role_required(roles.FACULTY)
def faculty_evaluation_signup(request):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return render(
            request,
            "accounts/faculty_unlinked.html",
            {"nav": _nav(request.user)},
            status=403,
        )

    context["signup_submitted"] = False
    context["faculty_page"] = "signup"
    context["signup_updated"] = False
    context["signup_error"] = ""
    context["selected_course"] = request.POST.get("course", "") if request.method == "POST" else ""
    context["selected_date"] = request.POST.get("preferred_date", "") if request.method == "POST" else ""

    decision = evaluation_eligibility(context["faculty"])
    context["signup_cycle"] = decision.cycle
    context["signup_deadline"] = decision.cycle.semester.signup_deadline if decision.cycle else None
    context["signup_deadline_state"] = signup_deadline_state(decision.cycle)
    context["signup_semester"] = _semester_label(decision.cycle.semester) if decision.cycle else ""
    existing = Assessment.objects.filter(cycle=decision.cycle).first() if decision.cycle else None
    context["signup_courses"] = course_signup_options(context["faculty"], decision.cycle) if decision.cycle else []
    context["signup_eligible"] = decision.allowed
    if not decision.allowed:
        context["signup_error"] = decision.reason
    if existing is not None:
        if existing.status != Assessment.Status.SIGNED_UP:
            context["signup_eligible"] = False
            if request.method == "POST" or request.GET.get("edit") == "1":
                context["signup_error"] = context["signup_error"] or "Your course and day can only be edited while the evaluation is signed up."
        if request.method == "GET":
            context["signup_assessment_id"] = existing.pk
            context["selected_course"] = str(existing.course_id) if existing.course_id else ""
            context["selected_date"] = existing.preferred_date.isoformat() if existing.preferred_date else ""

    if request.method == "POST" and context["signup_eligible"]:
        context["signup_assessment_id"] = request.POST.get("assessment_id", "")
        if request.POST.getlist("sections"):
            context["signup_error"] = "Section selection is no longer used. Choose a course and preferred day."
        else:
            try:
                assessment = enroll(
                    request.user,
                    context["selected_course"],
                    context["selected_date"],
                    assessment_id=context["signup_assessment_id"] or None,
                )
            except EnrollmentError as exc:
                context["signup_error"] = str(exc)
            else:
                context["signup_submitted"] = True
                context["signup_updated"] = bool(context["signup_assessment_id"])
                context["signup_assessment_id"] = assessment.pk
                existing = assessment

    context["signup_assessment"] = existing
    context["signup_status_tone"] = STATUS_COPY[existing.status][3] if existing else "neutral"
    context["signup_can_edit"] = existing is not None and context["signup_eligible"]
    context["signup_editing"] = context["signup_can_edit"] and not context["signup_submitted"] and (
        request.GET.get("edit") == "1" if request.method == "GET" else bool(request.POST.get("assessment_id"))
    )
    context["signup_show_form"] = existing is None or context["signup_editing"]
    today = timezone.localdate()
    context["signup_calendar"] = {
        "today": today.isoformat(),
        "min_date": max(today, decision.cycle.semester.starts_on).isoformat() if decision.cycle else today.isoformat(),
        "max_date": decision.cycle.semester.ends_on.isoformat() if decision.cycle else today.isoformat(),
        "courses": context["signup_courses"],
        "original_course": str(existing.course_id) if existing and existing.course_id else "",
        "original_date": existing.preferred_date.isoformat() if existing and existing.preferred_date else "",
    }

    return render(request, "accounts/faculty_evaluation_signup.html", context)


@role_required(roles.FACULTY)
def faculty_observation_requests(request):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return render(request, "accounts/faculty_unlinked.html", {"nav": _nav(request.user)}, status=403)
    summary = faculty_evaluation_summary(context["faculty"])
    context.update(faculty_page="requests", evaluation_summary=summary,
                   incoming_requests=incoming_observer_requests(context["faculty"]))
    history = list_observer_requests(request.user, summary["assessment"]) if summary["assessment"] else []
    context["own_request_history"] = [
        {**row, "status_label": ObserverRequest.Status(row["status"]).label,
         "can_cancel": row["status"] == ObserverRequest.Status.PENDING and summary["status"] == Assessment.Status.REQUESTED}
        for row in history
    ]
    candidate_offers = candidate_observation_offers(context["faculty"])
    for offer in candidate_offers:
        verified = available_options(offer.assessment, context["faculty"]) if offer.status == ObserverOffer.Status.PENDING else []
        offer.available_choices = [
            {"index": index, "date": option.get("date"), "time": option.get("time"), "location": option.get("location")}
            for index, option in enumerate(offer.assessment.availability_options or [])
            if option in verified
        ]
    context["candidate_offers"] = candidate_offers
    context["pending_offers"] = [offer for offer in candidate_offers if offer.status == ObserverOffer.Status.PENDING]
    context["accepted_offers"] = [offer for offer in candidate_offers if offer.status == ObserverOffer.Status.ACCEPTED]
    context["legacy_pending_requests"] = [item for item in context["incoming_requests"] if not item["accepted"]]
    context["legacy_accepted_requests"] = [item for item in context["incoming_requests"] if item["accepted"]]
    own_offers = ObserverOffer.objects.filter(assessment__faculty=context["faculty"]).select_related("candidate", "assessment").order_by("-sent_at")
    selected_offer = own_offers.filter(status=ObserverOffer.Status.SELECTED).first()
    context["own_offers"] = own_offers
    context["selected_offer"] = selected_offer
    context["other_offers"] = own_offers if selected_offer is None else own_offers.exclude(pk=selected_offer.pk)
    return render(request, "accounts/faculty_observation_requests.html", context)


@role_required(roles.FACULTY)
@require_POST
def faculty_observation_request_action(request, request_id):
    if request_id > 9223372036854775807:
        raise Http404("The observer request was not found.")
    row = get_object_or_404(ObserverRequest, pk=request_id)
    if "candidate_id" in request.POST or "assessment_id" in request.POST:
        require_request_actor(request.user, row, request.POST.get("status"))
        return HttpResponseBadRequest("A request's assessment and candidate cannot be changed.")
    try:
        updated = update_observer_request(request.user, row, request.POST.get("status"), option=request.POST.get("option"))
    except (ObserverRequestError, StatusTransitionError) as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, {
            ObserverRequest.Status.ACCEPTED: "Observer request accepted.",
            ObserverRequest.Status.DECLINED: "Observer request declined.",
            ObserverRequest.Status.CANCELLED: "Observer request cancelled.",
        }[updated.status])
    return redirect("accounts:faculty_observation_requests")


@role_required(roles.FACULTY)
def faculty_profile(request):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return render(
            request,
            "accounts/faculty_unlinked.html",
            {"nav": _nav(request.user)},
            status=403,
        )
    context["faculty_page"] = "profile"
    context["due_semester"] = due_semester_label(context["faculty"])
    context["overdue_since"] = overdue_since_label(context["faculty"])
    return render(request, "accounts/faculty_profile.html", context)


@role_required(roles.ASSESSMENT_COMMITTEE)
def committee_dashboard(request):
    return render(
        request, "accounts/committee_dashboard.html", {"nav": _nav(request.user)}
    )


@role_required(roles.ADMINISTRATOR)
def admin_dashboard(request):
    return render(
        request, "accounts/admin_dashboard.html", {"nav": _nav(request.user)}
    )


class AuditedPasswordChangeView(auth_views.PasswordChangeView):
    """Django's password change, also written to the security activity log."""

    def form_valid(self, form):
        response = super().form_valid(form)
        security.record(SecurityEvent.Event.PASSWORD_CHANGED, request=self.request, user=form.user)
        return response


class AuditedPasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    def form_valid(self, form):
        response = super().form_valid(form)
        security.record(SecurityEvent.Event.PASSWORD_CHANGED, request=self.request, user=form.user,
                        detail="Set through a password reset link")
        return response


@role_required(roles.FACULTY)
@require_POST
def faculty_offer_response(request, offer_id):
    offer = get_object_or_404(ObserverOffer, pk=offer_id)
    try:
        respond_to_offer(request.user, offer, request.POST.get("response"), request.POST.get("option_index"))
    except AlreadyAnswered as exc:
        messages.info(request, str(exc))
    except (InvitationError, WorkflowDenied) as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Your availability response was saved.")
    return redirect("accounts:faculty_observation_requests")


@role_required(roles.FACULTY)
@require_POST
def faculty_select_observer(request, offer_id):
    offer = get_object_or_404(ObserverOffer, pk=offer_id)
    try:
        choose_confirmed_observer(request.user, offer)
    except AlreadyAnswered as exc:
        messages.info(request, str(exc))
    except (InvitationError, WorkflowDenied, StatusTransitionError) as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Observer selected. Other offers have been closed.")
    return redirect("accounts:faculty_observation_requests")


@role_required(roles.FACULTY)
def faculty_invite_observers(request):
    """Observee chooses which committee-prepared observer candidates to invite."""
    try:
        faculty = get_faculty_for_user(request.user)
    except FacultyLinkError:
        return render(request, "accounts/faculty_unlinked.html", status=403)
    summary = faculty_evaluation_summary(faculty)
    assessment = summary.get("assessment")
    if assessment is None:
        raise Http404("Complete evaluation sign-up before selecting observers.")
    if request.method == "POST":
        try:
            offers = invite_candidates(request.user, assessment, request.POST.getlist("candidate_ids"))
        except (InvitationError, WorkflowDenied) as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Invitations sent to {len(offers)} selected observer(s).")
            return redirect("accounts:faculty_observation_requests")
    eligible, eligible_count = strict_recommendations(assessment)
    # Open invitations and people who declined are not offered again from the observee's page; observers who were
    # not selected (or were released) can be invited again.
    already_invited = set(assessment.observer_offers.exclude(status=ObserverOffer.Status.WITHDRAWN).values_list("candidate_id", flat=True))
    return render(request, "accounts/faculty_invite_observers.html", {
        "faculty": faculty,
        "faculty_initials": "".join(part[0] for part in faculty.display_name.split()[:2]).upper(),
        "faculty_page": "requests",
        "assessment": assessment,
        "eligible": [person for person in eligible if person.pk not in already_invited],
        "eligible_count": eligible_count,
        "can_send": assessment.status == Assessment.Status.CANDIDATES_READY,
        "already_invited_count": len(already_invited),
    })
