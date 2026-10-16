"""Account-to-Faculty mapping from ER Figure A3.

Account, Role and AccountRole are Django's auth.User, Group and user.groups.
FacultyAccountLink keys on the account and holds a unique faculty, so one
account maps to at most one Faculty record and vice versa.
"""
from django.conf import settings
from django.db import models


class FacultyAccountLink(models.Model):
    account = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="faculty_link",
    )
    # PROTECT: deleting a Faculty record must not silently orphan a login.
    faculty = models.OneToOneField(
        "faculty.Faculty",
        on_delete=models.PROTECT,
        related_name="account_link",
    )

    class Meta:
        db_table = "faculty_account_link"

    def __str__(self):
        return f"{self.account.get_username()} -> {self.faculty}"
