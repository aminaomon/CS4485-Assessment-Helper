from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .roles import has_role


def role_required(*roles):
    """Allow signed-in users holding any of `roles`; others get 403.

    Anonymous users are redirected to the login page first. This is enforced on
    the server, so typing another role's URL directly is still blocked.
    """

    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            if not has_role(request.user, *roles):
                raise PermissionDenied
            return view_func(request, *args, **kwargs)

        return login_required(wrapped)

    return decorator
