"""Django-admin permissions for the Administrator role.

ER notes: Administrator tasks cover accounts, faculty and course data. Runs after
every `migrate`, so models Yash adds to these apps are picked up automatically.
Administrator users also need is_staff=True to enter /admin/.
"""
from . import roles

ADMINISTRATOR_APPS = ("auth", "accounts", "faculty", "courses")


def grant_administrator_permissions(using="default", **kwargs):
    from django.contrib.auth.models import Group, Permission

    group, _ = Group.objects.using(using).get_or_create(name=roles.ADMINISTRATOR)
    group.permissions.add(
        *Permission.objects.using(using).filter(content_type__app_label__in=ADMINISTRATOR_APPS)
    )
