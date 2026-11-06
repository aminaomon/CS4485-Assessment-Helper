from django.apps import AppConfig
from django.db.models.signals import post_migrate


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"

    def ready(self):
        from . import signals  # noqa: F401  (connects the sign-in activity log)
        from .permissions import grant_administrator_permissions

        # No sender: run after every app's migrations, so permissions for apps
        # listed after `accounts` (faculty, courses) exist by the last call.
        post_migrate.connect(
            grant_administrator_permissions, dispatch_uid="grant_administrator_permissions"
        )
