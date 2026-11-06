"""Login lockout and the security activity log.

Rule: 5 wrong passwords for the same username within 15 minutes locks that
username for 15 minutes. A successful sign-in or an administrator unlock
resets the count. Attempts made while locked are recorded as "blocked" and
don't extend the lock. Everything is stored in our own database (free, no
outside service).
"""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from .models import SecurityEvent

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_WINDOW = timedelta(minutes=15)
Event = SecurityEvent.Event


def client_ip(request):
    # REMOTE_ADDR only: X-Forwarded-For is set by the client and can be faked.
    if request is None:
        return None
    return request.META.get("REMOTE_ADDR") or None


def record(event, *, request=None, user=None, username="", detail=""):
    if user is not None and not getattr(user, "is_authenticated", False):
        user = None
    if user is not None and not username:
        username = user.get_username()
    if user is None and username:
        user = get_user_model().objects.filter(username__iexact=username).first()
    return SecurityEvent.objects.create(
        event=event, username=(username or "")[:150], user=user,
        ip_address=client_ip(request),
        path=(request.path[:255] if request is not None else ""),
        detail=detail[:255],
    )


def locked_until(username, *, now=None):
    """When the lock on ``username`` ends, or None if it isn't locked."""
    if not username:
        return None
    now = now or timezone.now()
    events = SecurityEvent.objects.filter(username__iexact=username)
    start = now - LOCKOUT_WINDOW
    reset = (events.filter(event__in=[Event.LOGIN_SUCCESS, Event.UNLOCKED], created_at__gt=start)
             .order_by("-created_at").values_list("created_at", flat=True).first())
    failures = list(events.filter(event=Event.LOGIN_FAILED, created_at__gt=reset or start)
                    .order_by("-created_at").values_list("created_at", flat=True)[:MAX_FAILED_ATTEMPTS])
    if len(failures) < MAX_FAILED_ATTEMPTS:
        return None
    return failures[0] + LOCKOUT_WINDOW


def is_locked(username, *, now=None):
    return locked_until(username, now=now) is not None


def minutes_left(username, *, now=None):
    until = locked_until(username, now=now)
    if until is None:
        return 0
    seconds = (until - (now or timezone.now())).total_seconds()
    return max(1, int(-(-seconds // 60)))


def locked_usernames(*, now=None):
    now = now or timezone.now()
    recent = (SecurityEvent.objects.filter(event=Event.LOGIN_FAILED, created_at__gt=now - LOCKOUT_WINDOW)
              .values_list("username", flat=True).distinct())
    seen, locked = set(), []
    for name in recent:
        key = name.casefold()
        if key not in seen:
            seen.add(key)
            if is_locked(name, now=now):
                locked.append({"username": name, "minutes_left": minutes_left(name, now=now)})
    return sorted(locked, key=lambda row: row["username"].casefold())


def unlock(username, *, request=None, by=None):
    return record(Event.UNLOCKED, request=request, username=username,
                  detail=f"Unlocked by {by.get_username()}" if by is not None else "")
