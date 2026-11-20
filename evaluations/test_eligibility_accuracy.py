#################
# Tests for the eligibility-accuracy KPI proxy: a confirmed observer counts as
# correct only when they still pass the department, level, self and timetable rules.
#################
from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from accounts import roles
from accounts.models import FacultyAccountLink
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from faculty.models import Faculty

from .metrics import eligibility_accuracy
from .models import Assessment, EvaluationCycle
from observations.models import ObserverRequest


def _next_weekday(start, weekday_index):
    # weekday_index: Monday=0 .. Sunday=6
    days = (weekday_index - start.weekday()) % 7
    return start + timedelta(days=days or 7)


class EligibilityAccuracyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        today = timezone.localdate()
        cls.sem = Semester.objects.create(code="Term X", starts_on=today - timedelta(days=30), ends_on=today + timedelta(days=60))
        cls.course = Course.objects.create(subject_prefix="CS", course_number="3300", title="Course", course_level=3, department="Computer Science", school="ECS")
        cls.observee = Faculty.objects.create(display_name="Obs One", department="Computer Science", school="ECS", rank="Assistant Professor")
        cls.good = Faculty.objects.create(display_name="Good Cand", department="Computer Science", school="ECS", rank="Assistant Professor")
        cls.bad = Faculty.objects.create(display_name="Bad Cand", department="Mathematics", school="NSM", rank="Assistant Professor")
        cls.creator = cls._user("maker", roles.ASSESSMENT_COMMITTEE)
        # Good candidate teaches the same dept+level course this semester, meeting on Monday.
        cls._teach(cls.good, "001", "monday")
        cls._teach(cls.bad, "002", "monday")

    @staticmethod
    def _user(username, role):
        u = get_user_model().objects.create_user(username=username)
        u.groups.add(Group.objects.get_or_create(name=role)[0])
        return u

    @classmethod
    def _teach(cls, faculty, number, weekday):
        section = Section.objects.create(course=cls.course, semester=cls.sem, number=number)
        SectionMeeting.objects.create(section=section, weekday=weekday, start_time="13:00", end_time="14:00")
        return TeachingAssignment.objects.create(faculty=faculty, section=section)

    def _assessment(self, observee):
        cycle = EvaluationCycle.objects.create(faculty=observee, semester=self.sem)
        # Observation proposed on a Tuesday 10-11am: no conflict with the Monday class.
        tue = _next_weekday(self.sem.starts_on, 1)
        return Assessment.objects.create(
            faculty=observee, cycle=cycle, course=self.course,
            availability_options=[{"date": tue.isoformat(), "time": "10:00 AM – 11:00 AM"}],
        )

    def _accept(self, assessment, candidate):
        return ObserverRequest.objects.create(assessment=assessment, candidate=candidate, status="accepted", created_by=self.creator)

    def test_none_when_no_assignments(self):
        assessments = Assessment.objects.filter(cycle__semester=self.sem)
        self.assertIsNone(eligibility_accuracy(assessments))

    def test_all_good_is_100(self):
        a = self._assessment(self.observee)
        self._accept(a, self.good)
        assessments = Assessment.objects.filter(cycle__semester=self.sem)
        self.assertEqual(eligibility_accuracy(assessments), 100.0)

    def test_mixed_is_50(self):
        a1 = self._assessment(self.observee)
        self._accept(a1, self.good)
        other = Faculty.objects.create(display_name="Obs Two", department="Computer Science", school="ECS", rank="Assistant Professor")
        a2 = self._assessment(other)
        self._accept(a2, self.bad)  # wrong department -> ineligible
        assessments = Assessment.objects.filter(cycle__semester=self.sem)
        self.assertEqual(eligibility_accuracy(assessments), 50.0)

    def test_four_broken_rules_split_the_audit(self):
        from datetime import time
        from observations.models import ObserverOffer
        from .metrics import eligibility_audit
        assessment = self._assessment(self.observee)
        level_course = Course.objects.create(
            subject_prefix="CS", course_number="1100", title="Intro", course_level=1,
            department="Computer Science", school="ECS",
        )
        different_level = Faculty.objects.create(display_name="Level Cand", department="Computer Science", school="ECS", rank="Assistant Professor")
        section = Section.objects.create(course=level_course, semester=self.sem, number="009")
        SectionMeeting.objects.create(section=section, weekday="monday", start_time="13:00", end_time="14:00")
        TeachingAssignment.objects.create(faculty=different_level, section=section)
        busy = Faculty.objects.create(display_name="Busy Cand", department="Computer Science", school="ECS", rank="Assistant Professor")
        tue = _next_weekday(self.sem.starts_on, 1)
        busy_section = Section.objects.create(course=self.course, semester=self.sem, number="010")
        SectionMeeting.objects.create(section=busy_section, weekday="tuesday", start_time=time(10), end_time=time(11))
        TeachingAssignment.objects.create(faculty=busy, section=busy_section)
        for person in (self.good, self.observee, self.bad, different_level, busy):
            ObserverOffer.objects.create(assessment=assessment, candidate=person, created_by=self.creator, status="pending")
        audit = eligibility_audit(Assessment.objects.filter(pk=assessment.pk))
        self.assertEqual(audit["accuracy"], 20.0)
        self.assertEqual(audit["wrong"], {"a": 1, "b": 1, "c": 1, "d": 1})
        self.assertEqual(audit["correct"], 1)
