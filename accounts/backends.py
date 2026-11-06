from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

from .security import is_locked


class LockoutModelBackend(ModelBackend):
    """Normal username/password sign-in that refuses locked usernames.

    Lives in the backend so every login page is covered, including /admin/.
    """

    def authenticate(self, request, username=None, password=None, **kwargs):
        if username is None:
            username = kwargs.get(get_user_model().USERNAME_FIELD)
        if username and is_locked(username):
            return None
        return super().authenticate(request, username=username, password=password, **kwargs)
