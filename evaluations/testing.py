"""Shared fictional fixtures for enrollment/workflow regression tests."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone

from accounts import roles
from accounts.models import FacultyAccountLink
from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from faculty.models import Faculty

from .models import EvaluationCycle


class WorkflowFixtures:
    @classmethod
    def setUpTestData(cls):
        cls.now = timezone.now()
        today = timezone.localdate(cls.now)
        cls.preferred_date = today + timedelta(days=1)
        cls.alternate_date = cls.preferred_date + timedelta(days=7)
        cls.semester = Semester.objects.create(
            code="Current term",
            starts_on=today - timedelta(days=30),
            ends_on=today + timedelta(days=60),
        )
        cls.taylor = cls.make_faculty("Taylor Morgan")
        cls.jordan = cls.make_faculty("Jordan Lee")
        cls.other = cls.make_faculty("Other Faculty")
        cls.owner = cls.make_user("taylor", roles.FACULTY, cls.taylor)
        cls.observer = cls.make_user("jordan", roles.FACULTY, cls.jordan)
        cls.unrelated = cls.make_user("other", roles.FACULTY, cls.other)
        cls.committee = cls.make_user("committee", roles.ASSESSMENT_COMMITTEE)
        cls.admin = cls.make_user("administrator", roles.ADMINISTRATOR)
        cls.unlinked = cls.make_user("unlinked", roles.FACULTY)
        cls.cycle = EvaluationCycle.objects.create(faculty=cls.taylor, semester=cls.semester)
        cls.course = Course.objects.create(subject_prefix="CS", course_number="3300", title="Fictional Course", course_level=3, school="ECS")
        cls.assignment = cls.teach(cls.taylor, "001")
        cls.second = cls.teach(cls.taylor, "002")
        cls.jordans = cls.teach(cls.jordan, "003")

    @staticmethod
    def make_faculty(name):
        return Faculty.objects.create(display_name=name, department="Computer Science", school="ECS", rank="Assistant Professor")

    @staticmethod
    def make_user(username, role, faculty=None):
        user = get_user_model().objects.create_user(username=username)
        user.groups.add(Group.objects.get_or_create(name=role)[0])
        if faculty is not None:
            FacultyAccountLink.objects.create(account=user, faculty=faculty)
        return user

    @classmethod
    def teach(cls, faculty, number, *, course=None, semester=None):
        section = Section.objects.create(course=course or cls.course, semester=semester or cls.semester, number=number)
        SectionMeeting.objects.create(section=section, weekday=cls.preferred_date.strftime("%A").lower())
        return TeachingAssignment.objects.create(faculty=faculty, section=section)
