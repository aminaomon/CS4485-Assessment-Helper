"""Record sign-in activity using Django's built-in auth signals."""
from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from . import security
from .models import SecurityEvent

Event = SecurityEvent.Event


@receiver(user_logged_in, dispatch_uid="security_login_success")
def on_login(sender, request, user, **kwargs):
    # request is None when login() runs outside a web request.
    if request is not None:
        security.record(Event.LOGIN_SUCCESS, request=request, user=user)


@receiver(user_logged_out, dispatch_uid="security_logout")
def on_logout(sender, request, user, **kwargs):
    if user is not None:
        security.record(Event.LOGOUT, request=request, user=user)


@receiver(user_login_failed, dispatch_uid="security_login_failed")
def on_login_failed(sender, credentials, request=None, **kwargs):
    # Django already hides the password in ``credentials``; only the username is kept.
    username = str(credentials.get("username") or "")
    event = Event.LOGIN_BLOCKED if security.is_locked(username) else Event.LOGIN_FAILED
    security.record(event, request=request, username=username)
