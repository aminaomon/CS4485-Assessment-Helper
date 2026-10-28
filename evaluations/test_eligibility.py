from datetime import datetime, timedelta, timezone as datetime_timezone
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as date_format

from .models import Assessment, EvaluationCycle
from .services import evaluation_eligibility
from .testing import WorkflowFixtures


class EligibilityTests(WorkflowFixtures, TestCase):
    def test_due_and_active_are_eligible_without_a_deadline(self):
        for status in (EvaluationCycle.Status.DUE, EvaluationCycle.Status.ACTIVE):
            self.cycle.status = status
            self.cycle.save()
            result = evaluation_eligibility(self.taylor, at=self.now)
            self.assertTrue(result.allowed)
            self.assertEqual(result.cycle, self.cycle)

    def test_deadline_is_inclusive_and_uses_the_reference_instant(self):
        self.semester.signup_deadline = self.now
        self.semester.save()
        self.assertTrue(evaluation_eligibility(self.taylor, at=self.now).allowed)
        self.assertFalse(evaluation_eligibility(self.taylor, at=self.now + timedelta(microseconds=1)).allowed)

    def test_current_semester_is_derived_from_local_date(self):
        # UTC is already the next day, while Chicago is still on the final day.
        instant = datetime(2031, 2, 1, 2, tzinfo=datetime_timezone.utc)
        self.semester.starts_on = instant.date() - timedelta(days=30)
        self.semester.ends_on = instant.date() - timedelta(days=1)
        self.semester.save()
        self.assertTrue(evaluation_eligibility(self.taylor, at=instant).allowed)

    def test_date_reference_is_supported(self):
        self.assertTrue(evaluation_eligibility(self.taylor, at=self.semester.starts_on).allowed)

    def test_no_current_cycle(self):
        self.assertFalse(evaluation_eligibility(self.jordan, at=self.now).allowed)
        self.assertFalse(evaluation_eligibility(self.taylor, at=self.semester.ends_on + timedelta(days=1)).allowed)

    def test_signup_displays_actual_deadline_with_local_time_instead_of_cycle_due_date(self):
        self.semester.signup_deadline = self.now + timedelta(days=1)
        self.semester.save()
        self.cycle.due_date = timezone.localdate(self.now) + timedelta(days=20)
        self.cycle.save()
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_evaluation_signup"))
        deadline = date_format(timezone.localtime(self.semester.signup_deadline), "F j, Y, g:i A T")
        self.assertContains(page, f"Sign-up deadline: {deadline}")
        self.assertNotContains(page, "Sign-up due")

    def test_missing_deadline_is_explicit_on_signup(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_evaluation_signup"))
        self.assertContains(page, "No sign-up deadline set")

    def test_ineligible_cycles_are_blocked_on_get_and_forged_post(self):
        self.client.force_login(self.owner)
        url = reverse("accounts:faculty_evaluation_signup")
        scenarios = ("complete", "deadline", "no_cycle")
        for scenario in scenarios:
            with self.subTest(scenario=scenario):
                self.cycle.status = "complete" if scenario == "complete" else "due"
                self.cycle.save()
                self.semester.signup_deadline = self.now - timedelta(seconds=1) if scenario == "deadline" else None
                self.semester.save()
                if scenario == "no_cycle":
                    self.cycle.delete()
                with patch("evaluations.services.timezone.now", return_value=self.now):
                    for response in (
                        self.client.get(url),
                        self.client.post(url, {"course": self.course.pk, "preferred_date": self.preferred_date.isoformat()}),
                    ):
                        self.assertEqual(response.status_code, 200)
                        self.assertFalse(response.context["signup_submitted"])
                        self.assertTrue(response.context["signup_error"])
                        self.assertFalse(Assessment.objects.exists())
                        self.assertFalse(Assessment.teaching_assignments.through.objects.exists())
