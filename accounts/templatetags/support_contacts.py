"""Who an account without a faculty link can contact (administrators link accounts; the committee runs evaluations)."""
from django import template
from django.contrib.auth import get_user_model

from accounts import roles

register = template.Library()


@register.simple_tag
def support_contacts():
    people = get_user_model().objects.filter(
        is_active=True, groups__name__in=[roles.ADMINISTRATOR, roles.ASSESSMENT_COMMITTEE],
    ).exclude(email="").prefetch_related("groups").distinct().order_by("last_name", "first_name", "username")
    rows = []
    for person in people[:8]:
        role = "Administrator" if roles.has_role(person, roles.ADMINISTRATOR) else "Assessment Committee"
        rows.append({"name": person.get_full_name() or person.username, "email": person.email, "role": role})
    return rows
