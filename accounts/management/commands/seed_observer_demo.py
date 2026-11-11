"""Add fictional ECS / Computer Science faculty who qualify as observers.

    python manage.py seed_foundation && python manage.py seed_demo_users
    python manage.py seed_observer_demo                 # reuses demo.faculty's password
    python manage.py seed_observer_demo --password ...  # or set one explicitly

Each person gets a demo.observerN login and recent CS 3300 and CS 4400 teaching,
so Taylor Morgan and Jordan Lee each have at least five eligible observers.
Safe to re-run: records are updated, not duplicated.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from datetime import time
from courses.models import SectionMeeting
from evaluations.models import Assessment, EvaluationCycle

from accounts import roles
from accounts.models import FacultyAccountLink
from courses.models import Course, Section, Semester, TeachingAssignment
from faculty.models import Faculty

# All names are fictional.
OBSERVERS = (
    ("demo.observer1", "Avery Chen", "Professor"),
    ("demo.observer2", "Morgan Patel", "Associate Professor"),
    ("demo.observer3", "Riley Okafor", "Assistant Professor"),
    ("demo.observer4", "Casey Romero", "Senior Lecturer"),
    ("demo.observer5", "Jamie Novak", "Associate Professor"),
)
# Demo course -> (course level, semester code) taught by every observer.
COURSES = {"demo-cs3300": (3, "26f"), "demo-cs4400": (4, "26s")}


class Command(BaseCommand):
    help = "Seed five fictional eligible observers with demo logins (development only)."

    def add_arguments(self, parser):
        parser.add_argument("--password", help="Password for the observer logins (default: copy demo.faculty's).")

    @transaction.atomic
    def handle(self, *args, password=None, **options):
        User = get_user_model()
        reference = User.objects.filter(username="demo.faculty").first()
        if password is None and reference is None:
            raise CommandError("Run seed_demo_users first or pass --password.")
        courses = {}
        for source_id, (level, code) in COURSES.items():
            course = Course.objects.filter(source_provider="mock_coursebook", source_id=source_id).first()
            semester = Semester.objects.filter(code=code).first()
            if course is None or semester is None:
                raise CommandError("Run seed_foundation first.")
            # One school (ECS), one department (Computer Science).
            course.course_level, course.department, course.school = level, "Computer Science", "ECS"
            course.save(update_fields=["course_level", "department", "school"])
            courses[course] = semester
        group = Group.objects.get_or_create(name=roles.FACULTY)[0]
        for index, (username, name, rank) in enumerate(OBSERVERS, start=1):
            person = Faculty.objects.update_or_create(
                display_name=name, defaults=dict(department="Computer Science", school="ECS", rank=rank),
            )[0]
            for course, semester in courses.items():
                section = Section.objects.get_or_create(course=course, semester=semester, number=f"0{10 + index}")[0]
                TeachingAssignment.objects.get_or_create(faculty=person, section=section)
                if not section.meetings.exists():
                    SectionMeeting.objects.create(
                        section=section, weekday="monday",
                        start_time=time(8), end_time=time(9), timezone="America/Chicago",
                    )
                if semester.code == "26f":
                    cycle, _ = EvaluationCycle.objects.get_or_create(
                        faculty=person, semester=semester,
                        defaults={"due_date": semester.ends_on, "status": EvaluationCycle.Status.ACTIVE},
                    )
                    Assessment.objects.get_or_create(
                        faculty=person, cycle=cycle,
                        defaults={"course": course, "status": Assessment.Status.SIGNED_UP},
                    )
            user, _ = User.objects.get_or_create(username=username, defaults={"email": f"{username}@example.edu"})
            user.is_active = True
            if password is not None:
                user.set_password(password)
            else:
                user.password = reference.password
            user.save()
            user.groups.set([group])
            FacultyAccountLink.objects.filter(account=user).exclude(faculty=person).delete()
            FacultyAccountLink.objects.filter(faculty=person).exclude(account=user).delete()
            FacultyAccountLink.objects.get_or_create(account=user, faculty=person)
            self.stdout.write(f"{username:16} Faculty -> {name}")
        self.stdout.write(self.style.SUCCESS("Observer demo faculty ready."))
