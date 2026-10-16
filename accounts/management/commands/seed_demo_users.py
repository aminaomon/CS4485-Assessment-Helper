"""Create fictional demo accounts, one per role, for local development only.

    python manage.py seed_demo_users            # prompts for a shared password
    python manage.py seed_demo_users --password ...

Safe to re-run: existing demo users are updated, not duplicated.
"""
import datetime
import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import roles
from accounts.models import FacultyAccountLink
from faculty.models import Faculty

# All names are fictional and match Aastha's mock CourseBook fixture.
DEMO_FACULTY = {
    "Taylor Morgan": dict(
        department="Computer Science", school="ECS", rank="Assistant Professor",
        last_completed_evaluation=datetime.date(2025, 4, 15),
    ),
    "Jordan Lee": dict(
        department="Computer Science", school="ECS", rank="Associate Professor",
        last_completed_evaluation=datetime.date(2024, 11, 3),
    ),
}

# username -> (roles, linked faculty display_name or None, is_staff)
DEMO_USERS = {
    "demo.faculty": ([roles.FACULTY], "Taylor Morgan", False),
    "demo.faculty2": ([roles.FACULTY], "Jordan Lee", False),
    "demo.committee": ([roles.ASSESSMENT_COMMITTEE], None, False),
    "demo.admin": ([roles.ADMINISTRATOR], None, True),
    # Has the Faculty role but no link: shows the "not linked" safeguard.
    "demo.unlinked": ([roles.FACULTY], None, False),
}


class Command(BaseCommand):
    help = "Create fictional demo users for each role (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--password", help="Password for every demo user.")

    def handle(self, *args, password=None, **options):
        if password is None:
            password = getpass.getpass("Password for demo users: ")
        User = get_user_model()
        try:
            validate_password(password, User(username="demo.faculty"))
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages))

        with transaction.atomic():
            groups = {
                name: Group.objects.get_or_create(name=name)[0]
                for name in roles.ALL_ROLES
            }
            faculty = {
                name: Faculty.objects.update_or_create(display_name=name, defaults=fields)[0]
                for name, fields in DEMO_FACULTY.items()
            }
            for username, (role_names, faculty_name, is_staff) in DEMO_USERS.items():
                user, _ = User.objects.get_or_create(
                    username=username, defaults={"email": f"{username}@example.edu"}
                )
                user.is_staff = is_staff
                user.is_active = True
                user.set_password(password)
                user.save()
                user.groups.set(groups[name] for name in role_names)
                FacultyAccountLink.objects.filter(account=user).delete()
                if faculty_name:
                    target = faculty[faculty_name]
                    FacultyAccountLink.objects.filter(faculty=target).delete()
                    FacultyAccountLink.objects.create(account=user, faculty=target)
                self.stdout.write(
                    f"{username:16} {', '.join(role_names):22} -> {faculty_name or '(no faculty link)'}"
                )
        self.stdout.write(self.style.SUCCESS("Demo users ready. Sign in at /accounts/login/"))
