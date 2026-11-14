"""QA M1/M2: proposed observation times are 1-3 unique, real, not-yet-started class meetings."""
import json
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from courses.models import SectionMeeting
from evaluations.models import Assessment
from evaluations.services import course_signup_options
from evaluations.testing import WorkflowFixtures


class SignupSlotTests(WorkflowFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        SectionMeeting.objects.filter(section__teaching_assignments__faculty=cls.taylor).update(
            start_time=time(10), end_time=time(11), timezone="America/Chicago")

    def setUp(self):
        self.client.force_login(self.owner)
        course = course_signup_options(self.taylor, self.cycle)[0]
        self.slots = [{"date": day, "time": course["meetings"][day][0]["time"]} for day in course["dates"][:4]]

    def post(self, options):
        return self.client.post(reverse("accounts:faculty_evaluation_signup"),
                                {"course": str(self.course.pk), "availability_options": json.dumps(options)})

    def test_four_times_are_rejected_and_nothing_is_saved(self):
        response = self.post(self.slots[:4])
        self.assertContains(response, "Select between one and three proposed observation dates and times.")
        self.assertFalse(Assessment.objects.exists())

    def test_duplicates_are_rejected_explicitly_whatever_the_count(self):
        for options in ([self.slots[0], self.slots[0]], [*self.slots[:3], self.slots[0]], [self.slots[0], self.slots[1], self.slots[1]]):
            with self.subTest(count=len(options)):
                response = self.post(options)
                self.assertContains(response, "can be chosen only once")
                self.assertFalse(Assessment.objects.exists())

    def test_three_unique_times_are_saved(self):
        self.post(self.slots[:3])
        self.assertEqual(len(Assessment.objects.get().availability_options), 3)

    def test_todays_class_is_offered_until_it_starts(self):
        zone = ZoneInfo("America/Chicago")
        today = timezone.localdate()
        SectionMeeting.objects.filter(section=self.assignment.section).update(weekday=today.strftime("%A").lower())
        before = datetime.combine(today, time(9, 30), zone)
        after = datetime.combine(today, time(10, 0), zone)
        self.assertIn(today.isoformat(), course_signup_options(self.taylor, self.cycle, at=before)[0]["dates"])
        dates_after = course_signup_options(self.taylor, self.cycle, at=after)[0]["dates"]
        self.assertNotIn(today.isoformat(), dates_after)
        self.assertIn((today + timedelta(days=7)).isoformat(), dates_after)

    def test_a_class_that_already_started_today_cannot_be_submitted(self):
        now = timezone.localtime()
        if now.time() < time(0, 5):
            self.skipTest("Too close to midnight to place a class that already started today.")
        SectionMeeting.objects.filter(section=self.assignment.section).update(
            weekday=now.strftime("%A").lower(), start_time=time(0, 1), end_time=time(0, 2), timezone=str(timezone.get_current_timezone()))
        response = self.post([{"date": now.date().isoformat(), "time": "12:01 AM–12:02 AM"}])
        self.assertContains(response, "Choose observation options from the available class dates and times.")
        self.assertFalse(Assessment.objects.exists())


class SignupCalendarStylingTests(TestCase):
    """The day being viewed is not styled as chosen; disabled times explain the 3-time limit."""

    def test_script_separates_focus_from_choice_and_explains_the_limit(self):
        script = (Path(settings.BASE_DIR) / "accounts/static/accounts/evaluation_signup.js").read_text()
        self.assertNotIn("'is-selected'", script)
        self.assertIn("'is-focused'", script)
        self.assertIn("'has-choice'", script)
        self.assertIn("You have chosen 3 of 3 times", script)
        self.assertNotIn("Choose one or more available class times", script)
        css = (Path(settings.BASE_DIR) / "accounts/static/accounts/mvp_ui_polish.css").read_text()
        self.assertIn(".calendar-day.is-focused", css)
        self.assertIn("--select:", css)
