"""Figma-aligned faculty pages backed by the existing demo database."""

import json
from datetime import date

from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from evaluations.authorization import WorkflowDenied
from evaluations.deadlines import deadline_state, survey_closed
from evaluations.models import Assessment, EvaluationCycle, SurveyConfiguration, SurveyResponse
from evaluations.observation_workflow import demo_unlock_session_key
from evaluations.presentation import STATUS_COPY, semester_label as _semester_label
from evaluations.services import (
    EnrollmentError,
    course_signup_options,
    enroll,
    evaluation_eligibility,
    last_observation_day,
    signup_deadline_state,
)
from observations.models import ObserverRequest

from . import roles
from .decorators import role_required
from .faculty_link import FacultyLinkError
from .views import _faculty_context


def _survey_state(request):
    """Submitted surveys survive sign-out, session expiry and server restarts."""
    return set(SurveyResponse.objects.filter(submitted_by=request.user).values_list("survey_key", flat=True))


def _survey_copy(semester, cache=None):
    """Committee-approved section introductions for this semester's survey, if configured.

    Pass a dict as `cache` to look each semester up once while building a list of records.
    """
    if cache is not None and semester is not None:
        if semester.pk not in cache:
            cache[semester.pk] = _survey_copy(semester)
        return cache[semester.pk]
    config = SurveyConfiguration.objects.filter(semester=semester).first() if semester else None
    return {"system_experience": config.system_experience if config else "",
            "overall_feedback": config.overall_feedback if config else ""}


def _handle_survey_post(request, valid_keys, redirect_name, closed_keys=()):
    if request.method != "POST":
        return None
    key = request.POST.get("survey_key", "")
    if key in closed_keys:
        messages.error(request, "The survey deadline has passed, so new responses are no longer accepted. Contact the Assessment Committee if you need help.")
        return redirect(redirect_name)
    if key not in valid_keys:
        messages.error(request, "That survey is not available for this record.")
        return redirect(redirect_name)
    role = "observer" if key.startswith("observer-") else "observee"
    # Persist the exact approved questionnaire fields with allowed values only, not raw request metadata.
    from evaluations.surveys import SurveyAnswerError, clean_survey_answers
    try:
        answers = clean_survey_answers(request.POST)
    except SurveyAnswerError as exc:
        messages.error(request, str(exc))
        return redirect(redirect_name)
    upload = request.FILES.get("attachment")
    if upload:
        from evaluations.observation_workflow import ObservationError, validate_pdf
        try:
            upload = validate_pdf(upload)
        except ObservationError as exc:
            messages.error(request, str(exc))
            return redirect(redirect_name)
    from .faculty_link import get_faculty_for_user
    record, created = SurveyResponse.objects.get_or_create(
        submitted_by=request.user, survey_key=key,
        defaults={"faculty": get_faculty_for_user(request.user), "role": role, "answers": answers, "attachment": upload},
    )
    if not created:
        messages.info(request, "This survey has already been submitted.")
    else:
        from evaluations.surveys import survey_assessment
        from .notifications import notify_committee
        described = survey_assessment(record)
        notify_committee(key=f"survey:{record.pk}", title="Survey response received",
                         message=f"{record.faculty.display_name} submitted the {role} post-completion survey.",
                         action_url=reverse("accounts:committee_survey_response", args=[record.pk]),
                         cycle=described.cycle if described else None, audience="committee")
        messages.success(request, "Survey submitted and saved. Thank you for your feedback.")
    return redirect(redirect_name)


def _base_context(request, page):
    try:
        context = _faculty_context(request.user)
    except FacultyLinkError:
        return None
    context["faculty_page"] = page
    context["survey_yes_no_partial"] = ["Yes", "No", "Partially"]
    return context


def _validate_availability_options(course_options, course_id, raw_value, last_day=None):
    try:
        parsed_course_id = int(course_id)
    except (TypeError, ValueError):
        raise EnrollmentError("Select a course before continuing.") from None
    selected_course = next((row for row in course_options if row["id"] == parsed_course_id), None)
    if selected_course is None:
        raise EnrollmentError("This course is not available for your current evaluation semester.")
    try:
        options = json.loads(raw_value or "[]")
    except json.JSONDecodeError:
        raise EnrollmentError("Your observation options could not be read. Please select them again.") from None
    if not isinstance(options, list) or not options:
        raise EnrollmentError("Select at least one proposed observation date and time.")

    validated = []
    seen = set()
    for option in options:
        if not isinstance(option, dict):
            raise EnrollmentError("Choose observation options from the available class times.")
        date_value = option.get("date", "")
        time_value = option.get("time", "")
        meetings = selected_course["meetings"].get(date_value, [])
        match = next((meeting for meeting in meetings if meeting["time"] == time_value), None)
        if last_day is not None and isinstance(date_value, str) and date_value > last_day.isoformat():
            from django.utils.dateformat import format as date_format
            raise EnrollmentError(f"Choose a day on or before the observation deadline ({date_format(last_day, 'M j, Y')}).")
        if date_value not in selected_course["dates"] or match is None:
            raise EnrollmentError("Choose observation options from the available class dates and times.")
        key = (date_value, time_value, match["location"])
        if key in seen:
            raise EnrollmentError("Each proposed observation time can be chosen only once. Remove the duplicate and try again.")
        seen.add(key)
        validated.append({"date": date_value, "time": time_value, "location": match["location"]})
    if not validated:
        raise EnrollmentError("Select at least one proposed observation date and time.")
    return validated


def _legacy_availability_payload(course_options, course_id, preferred_date):
    """Translate the pre-Figma single-day POST shape into one concrete option."""
    if not preferred_date:
        return "[]"
    try:
        parsed_course_id = int(course_id)
    except (TypeError, ValueError):
        return "[]"
    selected_course = next((row for row in course_options if row["id"] == parsed_course_id), None)
    if selected_course is None:
        return "[]"
    meetings = selected_course["meetings"].get(preferred_date, [])
    if not meetings:
        return "[]"
    meeting = meetings[0]
    return json.dumps([{
        "date": preferred_date,
        "time": meeting["time"],
        "location": meeting["location"],
    }])


def _existing_options(existing, course_options):
    if not existing:
        return []
    if existing.availability_options:
        return existing.availability_options
    if not existing.course_id or not existing.preferred_date:
        return []
    selected_course = next((row for row in course_options if row["id"] == existing.course_id), None)
    if not selected_course:
        return []
    date_value = existing.preferred_date.isoformat()
    meetings = selected_course["meetings"].get(date_value, [])
    if not meetings:
        return []
    meeting = meetings[0]
    return [{"date": date_value, "time": meeting["time"], "location": meeting["location"]}]


def _option_keys(options):
    return sorted((row.get("date"), row.get("time"), row.get("location")) for row in options)


def _demo_past_days_key(cycle_id):
    return f"demo_past_class_days_{cycle_id}"


@role_required(roles.FACULTY)
def faculty_evaluation_signup(request):
    context = _base_context(request, "signup")
    if context is None:
        return render(request, "accounts/faculty_unlinked.html", status=403)

    context.update(signup_submitted=False, signup_updated=False, signup_error="")
    decision = evaluation_eligibility(context["faculty"])
    cycle = decision.cycle
    if cycle is not None and request.method == "POST" and request.POST.get("demo_past_days") in {"0", "1"}:
        # Demo only. Class days that already happened stay hidden unless this session asks to show them.
        demo_key = _demo_past_days_key(cycle.pk)
        if request.POST.get("demo_past_days") == "1":
            request.session[demo_key] = True
            messages.info(request, "Demo: earlier class days in this semester are open. They would normally stay hidden.")
        else:
            request.session.pop(demo_key, None)
            messages.info(request, "The date limit is back. Only class times that have not happened yet can be chosen.")
        target = reverse("accounts:faculty_evaluation_signup")
        if request.GET.get("edit") == "1":
            target = f"{target}?edit=1"
        return redirect(target)
    demo_past = bool(cycle and request.session.get(_demo_past_days_key(cycle.pk)))
    context["signup_cycle"] = cycle
    context["demo_past_days"] = demo_past
    context["signup_deadline"] = cycle.semester.signup_deadline if cycle else None
    context["signup_deadline_state"] = signup_deadline_state(cycle)
    context["signup_semester"] = _semester_label(cycle.semester) if cycle else ""
    context["signup_courses"] = course_signup_options(context["faculty"], cycle, include_past=demo_past) if cycle else []
    context["signup_eligible"] = decision.allowed
    if not decision.allowed:
        context["signup_error"] = decision.reason

    existing = Assessment.objects.filter(cycle=cycle).first() if cycle else None
    selected_course = request.POST.get("course", "") if request.method == "POST" else (
        str(existing.course_id) if existing and existing.course_id else ""
    )
    existing_options = _existing_options(existing, context["signup_courses"])
    submitted_options = existing_options

    if existing is not None and existing.status != Assessment.Status.SIGNED_UP:
        context["signup_eligible"] = False
        if request.method == "POST" or request.GET.get("edit") == "1":
            # The workflow state is the reason that matters here (it outranks a passed sign-up deadline).
            context["signup_error"] = "Your availability can only be edited while the evaluation is signed up."

    assessment_id = str(existing.pk) if existing else ""
    forged_legacy_sections = request.method == "POST" and bool(request.POST.getlist("sections"))
    if forged_legacy_sections:
        context["signup_error"] = "Section selections are not accepted by the current evaluation sign-up workflow."

    if request.method == "POST" and context["signup_eligible"] and not forged_legacy_sections:
        assessment_id = request.POST.get("assessment_id", assessment_id)
        raw_options = request.POST.get("availability_options", "")
        if raw_options in ("", "[]") and request.POST.get("preferred_date"):
            raw_options = _legacy_availability_payload(
                context["signup_courses"], selected_course, request.POST.get("preferred_date")
            )
        try:
            last_day = last_observation_day(cycle.semester) if cycle else None
            submitted_options = _validate_availability_options(
                context["signup_courses"], selected_course, raw_options, last_day=last_day,
            )
            owned_existing = None
            if assessment_id:
                try:
                    parsed_assessment_id = int(assessment_id)
                except (TypeError, ValueError):
                    raise WorkflowDenied("You can only change your own evaluation.") from None
                owned_existing = Assessment.objects.filter(pk=parsed_assessment_id).first()
                if owned_existing is None or owned_existing.faculty_id != context["faculty"].pk:
                    raise WorkflowDenied("You can only change your own evaluation.")
            if owned_existing and str(owned_existing.course_id) == str(selected_course) and _option_keys(existing_options) == _option_keys(submitted_options):
                raise EnrollmentError("These course and availability options are already saved. Choose a different option to make a change.")
            first_date = submitted_options[0]["date"]
            same_primary_choice = bool(
                owned_existing
                and str(owned_existing.course_id) == str(selected_course)
                and owned_existing.preferred_date
                and owned_existing.preferred_date.isoformat() == first_date
            )
            if same_primary_choice:
                if owned_existing.status != Assessment.Status.SIGNED_UP:
                    raise EnrollmentError("Your availability can only be edited while the evaluation is signed up.")
                assessment = owned_existing
            else:
                assessment = enroll(
                    request.user,
                    selected_course,
                    first_date,
                    assessment_id=assessment_id or None,
                    allow_past=demo_past,
                )
        except EnrollmentError as exc:
            context["signup_error"] = str(exc)
        else:
            assessment.availability_options = submitted_options
            assessment.save(update_fields=["availability_options", "updated_at"])
            context["signup_submitted"] = True
            context["signup_updated"] = bool(assessment_id)
            existing = assessment
            assessment_id = str(assessment.pk)

    context["selected_course"] = selected_course
    context["selected_date"] = (
        submitted_options[0]["date"] if submitted_options else (
            existing.preferred_date.isoformat() if existing and existing.preferred_date else ""
        )
    )
    context["signup_assessment_id"] = assessment_id
    context["signup_assessment"] = existing
    context["signup_status_tone"] = STATUS_COPY[existing.status][3] if existing else "neutral"
    context["signup_can_edit"] = existing is not None and context["signup_eligible"] and existing.status == Assessment.Status.SIGNED_UP
    context["signup_editing"] = context["signup_can_edit"] and not context["signup_submitted"] and (
        request.GET.get("edit") == "1" if request.method == "GET" else bool(request.POST.get("assessment_id"))
    )
    context["signup_show_form"] = existing is None or context["signup_editing"]
    today = timezone.localdate()
    observation_closes = min(last_observation_day(cycle.semester), cycle.semester.ends_on) if cycle else None
    context["observation_closes"] = observation_closes
    context["signup_calendar"] = {
        "today": today.isoformat(),
        "min_date": (cycle.semester.starts_on if demo_past else max(today, cycle.semester.starts_on)).isoformat() if cycle else today.isoformat(),
        "max_date": observation_closes.isoformat() if observation_closes else today.isoformat(),
        "courses": context["signup_courses"],
        "original_course": str(existing.course_id) if existing and existing.course_id else "",
        "original_options": submitted_options if context["signup_submitted"] else _existing_options(existing, context["signup_courses"]),
    }
    context["submitted_options"] = submitted_options
    return render(request, "accounts/faculty_evaluation_signup.html", context)


@role_required(roles.FACULTY)
def faculty_my_evaluations(request):
    context = _base_context(request, "my_evaluations")
    if context is None:
        return render(request, "accounts/faculty_unlinked.html", status=403)

    faculty = context["faculty"]
    cycles = list(
        EvaluationCycle.objects.filter(faculty=faculty)
        .select_related("semester")
        .prefetch_related("assessment__course")
        .order_by("-semester__starts_on", "-pk")
    )
    records = []
    copy_cache = {}
    valid_keys, closed_keys = set(), set()
    completed_surveys = _survey_state(request)
    for cycle in cycles:
        assessment = getattr(cycle, "assessment", None)
        is_complete = cycle.status == EvaluationCycle.Status.COMPLETE or (
            assessment is not None and assessment.status == Assessment.Status.COMPLETE
        )
        key = f"observee-{cycle.pk}"
        survey_available = bool(assessment) and (is_complete or bool(cycle.semester.observation_deadline and timezone.now() >= cycle.semester.observation_deadline))
        closed = survey_available and survey_closed(cycle.semester) and key not in completed_surveys
        if closed:
            closed_keys.add(key)
            survey_available = False
        if survey_available:
            valid_keys.add(key)
        records.append({
            "survey_closed": closed,
            "survey_deadline": deadline_state(cycle.semester.survey_deadline),
            "survey_copy": _survey_copy(cycle.semester, copy_cache),
            "key": key,
            "semester": _semester_label(cycle.semester),
            "course": assessment.course if assessment else None,
            "complete": is_complete,
            "survey_available": survey_available,
            "survey_completed": key in completed_surveys,
            "assessment": assessment,
            "due_date": cycle.due_date,
        })

    response = _handle_survey_post(request, valid_keys, "accounts:faculty_my_evaluations", closed_keys)
    if response:
        return response
    context["records"] = records
    return render(request, "accounts/faculty_my_evaluations.html", context)


@role_required(roles.FACULTY)
def faculty_my_observations(request):
    context = _base_context(request, "my_observations")
    if context is None:
        return render(request, "accounts/faculty_unlinked.html", status=403)

    faculty = context["faculty"]
    invitations = list(
        ObserverRequest.objects.filter(candidate=faculty)
        .select_related(
            "assessment__faculty",
            "assessment__course",
            "assessment__cycle__semester",
        )
        .order_by("-sent_at", "-pk")
    )
    records = []
    copy_cache = {}
    valid_keys, closed_keys = set(), set()
    completed_surveys = _survey_state(request)
    for invitation in invitations:
        assessment = invitation.assessment
        semester = assessment.cycle.semester
        is_complete = assessment.status == Assessment.Status.COMPLETE
        key = f"observer-{invitation.pk}"
        survey_available = is_complete or bool(semester.observation_deadline and timezone.now() >= semester.observation_deadline)
        closed = survey_available and invitation.status == ObserverRequest.Status.ACCEPTED and survey_closed(semester) and key not in completed_surveys
        if closed:
            closed_keys.add(key)
            survey_available = False
        if survey_available and invitation.status == ObserverRequest.Status.ACCEPTED:
            valid_keys.add(key)
        held_on = None
        if invitation.status == ObserverRequest.Status.ACCEPTED and isinstance(invitation.selected_option, dict):
            try:
                held_on = date.fromisoformat(str(invitation.selected_option.get("date")))
            except ValueError:
                held_on = None
        today = timezone.localdate()
        accepted = invitation.status == ObserverRequest.Status.ACCEPTED
        demo_unlocked = bool(request.session.get(demo_unlock_session_key(assessment.pk)))
        date_locked = (
            accepted and assessment.status == Assessment.Status.OBSERVATION_SCHEDULED
            and held_on is not None and held_on > today and not demo_unlocked
        )
        records.append({
            "form_opens_on": held_on if date_locked else None,
            "days_until_open": (held_on - today).days if date_locked else None,
            "demo_unlocked": demo_unlocked and accepted and assessment.status == Assessment.Status.OBSERVATION_SCHEDULED,
            "show_submit": accepted and assessment.status == Assessment.Status.OBSERVATION_SCHEDULED and not date_locked,
            "waiting_for_committee": accepted and assessment.status == Assessment.Status.OBSERVER_ASSIGNED,
            "observation_date": held_on,
            "survey_closed": closed,
            "survey_deadline": deadline_state(semester.survey_deadline),
            "form_deadline": deadline_state(semester.feedback_deadline),
            "survey_copy": _survey_copy(semester, copy_cache),
            "key": key,
            "invitation": invitation,
            "assessment": assessment,
            "complete": is_complete,
            "survey_available": survey_available and invitation.status == ObserverRequest.Status.ACCEPTED,
            "survey_completed": key in completed_surveys,
        })

    response = _handle_survey_post(request, valid_keys, "accounts:faculty_my_observations", closed_keys)
    if response:
        return response
    context["records"] = records
    return render(request, "accounts/faculty_my_observations.html", context)
