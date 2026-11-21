"""Group a person's notices under one row per evaluation cycle.

The parent row is the cycle (name plus CYC id). Each event stays its own
notice underneath it, and still sends its own email.
"""
from datetime import timedelta

from django.core.exceptions import ObjectDoesNotExist
from django.urls import reverse
from django.utils import timezone

from evaluations.next_step import load_cycle_steps, viewer_needs_action
from evaluations.presentation import semester_label


def history_label(moment, today=None):
    """Today, yesterday, then the rest of the week, last week, and this month."""
    today = today or timezone.localdate()
    day = timezone.localtime(moment).date()
    age = (today - day).days
    if age <= 0:
        return "Today"
    if age == 1:
        return "Yesterday"
    if age == 2:
        return "Day before yesterday"
    week_start = today - timedelta(days=today.weekday())
    if day >= week_start:
        return "Earlier this week"
    if day >= week_start - timedelta(days=7):
        return "Last week"
    if day.year == today.year and day.month == today.month:
        return "This month"
    if day.year == today.year:
        return day.strftime("%B")
    return day.strftime("%B %Y")


def parse_dedupe_key(key):
    """Turn a notice key into a lookup hint. No database access.

    Returns None when the key is not one of the known patterns.
    """
    parts = (key or "").split(":")
    if len(parts) < 2 or not parts[0]:
        return None
    if parts[0] == "assessment" and parts[1].isdigit():
        if len(parts) >= 3 and parts[2] == "committee":
            audience = "committee"
        elif len(parts) >= 3 and parts[2] == "observer":
            audience = "observer"
        else:
            audience = "observee"
        return {"lookup": "assessment", "pk": int(parts[1]), "audience": audience, "kind": "event"}
    if parts[0] == "cycle" and parts[1].isdigit():
        return {"lookup": "cycle", "pk": int(parts[1]), "audience": "", "kind": "opener"}
    if parts[0] == "survey" and parts[1].isdigit():
        return {"lookup": "survey", "pk": int(parts[1]), "audience": "committee", "kind": "event"}
    if parts[0] == "committee-alert" and parts[1].isdigit():
        audience = "observee" if "resolved" in parts else "committee"
        return {"lookup": "alert", "pk": int(parts[1]), "audience": audience, "kind": "event"}
    if parts[0] != "daily" or len(parts) < 4:
        return None
    token = parts[2]
    if token == "observer-form" and parts[3].isdigit():
        return {"lookup": "observer_request", "pk": int(parts[3]), "audience": "observer", "kind": "reminder"}
    if token.startswith("observee-") and token.split("-", 1)[1].isdigit():
        return {"lookup": "cycle", "pk": int(token.split("-", 1)[1]), "audience": "observee", "kind": "reminder"}
    if token.startswith("observer-") and token.split("-", 1)[1].isdigit():
        return {"lookup": "observer_request", "pk": int(token.split("-", 1)[1]), "audience": "observer", "kind": "reminder"}
    if token.isdigit():
        return {"lookup": "cycle", "pk": int(token), "audience": "observee", "kind": "reminder"}
    return None


def cycle_id_for_hint(hint, maps):
    """Resolve a hint against id maps. Missing targets return None."""
    return _map_get(hint, maps)


def _map_get(hint, maps):
    if not hint:
        return None
    pk = hint["pk"]
    found = {
        "cycle": pk if pk in maps["cycles"] else None,
        "assessment": maps["assessments"].get(pk),
        "observer_request": maps["requests"].get(pk),
        "survey": maps["surveys"].get(pk),
        "alert": maps["alerts"].get(pk),
    }[hint["lookup"]]
    return found


def backfill_threads(apps):
    """Fill cycle, audience, and kind on older notices. Skips keys we cannot place."""
    Notice = apps.get_model("accounts", "WorkflowNotification")
    Assessment = apps.get_model("evaluations", "Assessment")
    Cycle = apps.get_model("evaluations", "EvaluationCycle")
    Request = apps.get_model("observations", "ObserverRequest")
    Survey = apps.get_model("evaluations", "SurveyResponse")
    Alert = apps.get_model("accounts", "CommitteeAlert")
    maps = {
        "cycles": set(Cycle.objects.values_list("pk", flat=True)),
        "assessments": dict(Assessment.objects.values_list("pk", "cycle_id")),
        "requests": dict(Request.objects.values_list("pk", "assessment__cycle_id")),
        "surveys": {},
        "alerts": dict(Alert.objects.exclude(assessment_id=None).values_list("pk", "assessment__cycle_id")),
    }
    for pk, key in Survey.objects.values_list("pk", "survey_key"):
        kind, _, raw = (key or "").partition("-")
        if not raw.isdigit():
            continue
        number = int(raw)
        if kind == "observee" and number in maps["cycles"]:
            maps["surveys"][pk] = number
        elif kind == "observer":
            cycle_id = maps["requests"].get(number)
            if cycle_id:
                maps["surveys"][pk] = cycle_id
    updated = 0
    for notice in Notice.objects.filter(cycle__isnull=True).iterator():
        hint = parse_dedupe_key(notice.dedupe_key)
        cycle_id = _map_get(hint, maps)
        if not cycle_id or not hint["audience"]:
            continue
        notice.cycle_id = cycle_id
        notice.audience = hint["audience"]
        notice.kind = hint["kind"]
        notice.save(update_fields=["cycle", "audience", "kind"])
        updated += 1
    return updated


def _course_text(assessment):
    course = getattr(assessment, "course", None) if assessment is not None else None
    if course is None:
        return ""
    prefix = getattr(course, "subject_prefix", "")
    number = getattr(course, "course_number", "")
    if prefix or number:
        return f"{prefix} {number}".strip()
    return str(course)


def _viewer_flags(audience, faculty_id, offers, accepted, pending_request):
    mine = [offer for offer in offers if getattr(offer, "candidate_id", None) == faculty_id]
    pending_offer = any(offer.status == "pending" for offer in mine)
    selected = any(offer.status in ("accepted", "selected") for offer in mine)
    if accepted is not None and getattr(accepted, "candidate_id", None) == faculty_id:
        selected = True
    if pending_request is not None and getattr(pending_request, "candidate_id", None) == faculty_id:
        selected = True
    closed = audience == "observer" and bool(mine) and not pending_offer and not selected
    return pending_offer, selected, closed


def _saved_assessment(cycle):
    try:
        return cycle.assessment
    except ObjectDoesNotExist:
        return None


def build_threads(notices, packed, *, viewer_faculty_id, emails=None):
    """One thread per (cycle, audience). Notices with no cycle sit in General."""
    today = timezone.localdate()
    groups = {}
    order = []
    for notice in notices:
        notice.is_new = notice.read_at is None
        notice.when = history_label(notice.created_at, today)
        if notice.cycle_id:
            key = (notice.cycle_id, notice.audience or "")
        else:
            key = (None, "")
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(notice)

    steps = packed["steps"]
    emails = emails or {}
    threads = []
    for cycle_id, audience in order:
        rows = groups[(cycle_id, audience)]
        latest = rows[0].created_at
        unread_count = sum(1 for row in rows if row.read_at is None)
        if cycle_id is None:
            threads.append({
                "ref": "General", "title": "General", "detail": "", "identity": "", "pill": "Updates", "tone": "neutral",
                "step_text": "Updates that are not tied to one evaluation cycle.",
                "unread_count": unread_count, "unread": unread_count > 0, "needs_action": False,
                "action_url": "", "read_url": reverse("accounts:notification_thread_read", args=[0, "general"]),
                "notices": rows, "latest": latest, "when": history_label(latest, today),
                "bucket": "waiting" if unread_count else "complete",
            })
            continue
        cycle = rows[0].cycle
        step = steps.get(cycle_id)
        offers = packed["offers"].get(cycle_id, [])
        accepted = packed["accepted"].get(cycle_id)
        pending_request = packed["pending_requests"].get(cycle_id)
        pending_offer, is_observer, closed = _viewer_flags(audience, viewer_faculty_id, offers, accepted, pending_request)
        needs = False
        if step is not None and not closed:
            needs = viewer_needs_action(
                step, audience=audience, viewer_faculty_id=viewer_faculty_id, cycle_faculty_id=cycle.faculty_id,
                pending_offer=pending_offer, is_observer=is_observer,
            )
        own_record = audience == "committee" and viewer_faculty_id and viewer_faculty_id == cycle.faculty_id
        if own_record:
            pill, tone, bucket = "Another committee member handles this", "neutral", "waiting"
            needs = False
        elif closed:
            pill, tone, bucket = "Closed", "neutral", "complete"
        elif needs:
            pill, tone, bucket = "Needs action", "amber", "needs_action"
        elif step is not None and step.code in ("done", "cancelled"):
            pill, tone = step.waiting_text, "green" if step.code == "done" else "neutral"
            bucket = "complete"
        elif step is not None:
            pill, tone, bucket = step.waiting_text, "neutral", "waiting"
        else:
            pill, tone, bucket = "Update", "neutral", "waiting"
        course = _course_text(_saved_assessment(cycle))
        semester = semester_label(cycle.semester) if getattr(cycle, "semester_id", None) else ""
        detail = " · ".join(part for part in (course, semester) if part)
        faculty = cycle.faculty
        identity = " · ".join(part for part in (emails.get(faculty.pk, ""), faculty.rank, faculty.department) if part)
        title = faculty.display_name
        if audience == "observer":
            title = f"Observing {title}"
        action_url = ""
        if step is not None:
            action_url = step.observer_action_url if audience == "observer" and step.code == "survey" else step.action_url
        slug = audience if audience in ("committee", "observee", "observer") else "event"
        threads.append({
            "ref": f"CYC-{cycle_id:04d}", "title": title, "detail": detail, "identity": identity, "pill": pill, "tone": tone,
            "step_text": step.step_text if step is not None else "",
            "waiting_text": step.waiting_text if step is not None else "",
            "unread_count": unread_count, "unread": unread_count > 0, "needs_action": needs,
            "action_url": action_url if needs else "",
            "read_url": reverse("accounts:notification_thread_read", args=[cycle_id, slug]),
            "notices": rows, "latest": latest, "when": history_label(latest, today), "bucket": bucket,
        })
    threads.sort(key=lambda thread: -thread["latest"].timestamp())
    return threads


def threads_for_inbox(user, notices, *, viewer_faculty_id):
    cycle_ids = {notice.cycle_id for notice in notices if notice.cycle_id}
    cycles = []
    if cycle_ids:
        from evaluations.models import EvaluationCycle
        cycles = list(EvaluationCycle.objects.filter(pk__in=cycle_ids).select_related("faculty", "semester", "assessment__course"))
    packed = load_cycle_steps(cycles)
    faculty_ids = {cycle.faculty_id for cycle in cycles}
    emails = {}
    if faculty_ids:
        from accounts.models import FacultyAccountLink
        emails = {
            faculty_id: email
            for faculty_id, email in FacultyAccountLink.objects.filter(faculty_id__in=faculty_ids).values_list("faculty_id", "account__email")
            if email
        }
    return build_threads(notices, packed, viewer_faculty_id=viewer_faculty_id, emails=emails)
