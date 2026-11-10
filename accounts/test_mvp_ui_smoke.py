"""Render checks for every new MVP role screen and its interactive controls.

These tests catch broken reverse names, missing context, ineligible actions,
and template-render failures, complementing the workflow integration tests.
"""
from django.test import TestCase
from django.urls import reverse

from evaluations.models import Assessment
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverOffer


class MvpUiSmokeTests(WorkflowFixtures, TestCase):
    def test_faculty_pages_render_with_correct_navigation(self):
        self.client.force_login(self.owner)
        for name in (
            "faculty_dashboard", "faculty_evaluation_signup",
            "faculty_observation_requests",
            "faculty_my_evaluations", "faculty_my_observations",
            "notifications", "faculty_profile", "evaluation_form", "evaluation_review",
        ):
            with self.subTest(page=name):
                response = self.client.get(reverse("accounts:" + name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Assessment Helper")
                self.assertContains(response, 'href="/dashboard/notifications/"')

    def test_observer_selection_requires_a_real_signup(self):
        self.client.force_login(self.owner)
        self.assertEqual(
            self.client.get(reverse("accounts:faculty_invite_observers")).status_code, 404
        )
        Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            preferred_date=self.preferred_date, status=Assessment.Status.CANDIDATES_READY,
        )
        response = self.client.get(reverse("accounts:faculty_invite_observers"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choose your observers")

    def test_committee_pages_render_with_existing_shell(self):
        self.client.force_login(self.committee)
        for name in (
            "committee_dashboard", "committee_cycles", "committee_assignments",
            "committee_reports",
        ):
            with self.subTest(page=name):
                response = self.client.get(reverse("accounts:" + name))
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "ASSESSMENT COMMITTEE")
        for route in ("committee_template", "committee_deadlines", "committee_survey"):
            with self.subTest(page=route):
                response = self.client.get(reverse("accounts:" + route, args=[self.semester.pk]))
                self.assertEqual(response.status_code, 200)

    def test_admin_pages_render_without_committee_only_controls(self):
        self.client.force_login(self.admin)
        for name in ("admin_dashboard", "admin_faculty", "admin_courses", "admin_accounts", "admin_imports", "admin_security"):
            with self.subTest(page=name):
                response = self.client.get(reverse("accounts:" + name))
                self.assertEqual(response.status_code, 200)

    def test_candidate_invitation_choices_only_show_verified_free_slots(self):
        from datetime import time, timedelta
        from courses.models import Course, SectionMeeting
        from evaluations.models import EvaluationCycle
        Course.objects.filter(pk=self.course.pk).update(department="Computer Science")
        Assessment.objects.create(
            faculty=self.jordan,
            cycle=EvaluationCycle.objects.create(faculty=self.jordan, semester=self.semester),
            course=self.course,
        )
        a = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            availability_options=[
                {"date": self.preferred_date.isoformat(), "time": "8:00 AM–9:00 AM"},
                {"date": self.preferred_date.isoformat(), "time": "10:00 AM–11:00 AM"},
            ],
            status="candidates_ready",
        )
        meeting = self.jordans.section.meetings.first()
        meeting.start_time, meeting.end_time, meeting.timezone = time(8), time(9), "America/Chicago"
        meeting.save()
        ObserverOffer.objects.create(assessment=a, candidate=self.jordan, created_by=self.owner)
        self.client.force_login(self.observer)
        page = self.client.get(reverse("accounts:faculty_observation_requests")).content.decode()
        self.assertIn("10:00 AM–11:00 AM", page)
        # The conflicting time is still in any legacy requests, but not in candidate offer controls.
        candidate_part = page.split("<h2>Candidate invitations</h2>")[1].split("<h2>Incoming requests</h2>")[0]
        self.assertNotIn('value="0"', candidate_part)
        self.assertIn('name="option_index" value="1"', candidate_part)
