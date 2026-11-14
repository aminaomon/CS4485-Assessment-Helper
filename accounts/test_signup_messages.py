"""QA Low items on the sign-up page: honest banners, stale tabs, back-button hint, no classes, between semesters."""
import json
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from courses.models import Semester, TeachingAssignment
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import course_signup_options
from evaluations.testing import WorkflowFixtures

URL = "accounts:faculty_evaluation_signup"


class SignupMessageTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.client.force_login(self.owner)
        course = course_signup_options(self.taylor, self.cycle)[0]
        self.slots = [{"date": day, "time": course["meetings"][day][0]["time"]} for day in course["dates"][:2]]

    def submit(self, options, **extra):
        return self.client.post(reverse(URL), {"course": str(self.course.pk), "availability_options": json.dumps(options), **extra})

    def test_stale_tab_after_coordination_shows_the_real_reason(self):
        self.submit(self.slots[:1])
        assessment = Assessment.objects.get()
        Assessment.objects.filter(pk=assessment.pk).update(status=Assessment.Status.CANDIDATES_READY)
        response = self.submit(self.slots[1:2], assessment_id=str(assessment.pk))
        self.assertContains(response, "Your availability can only be edited while the evaluation is signed up.")
        self.assertNotContains(response, "Duplicate submission is disabled")
        self.assertNotContains(response, "workflow-message success")

    def test_stale_tab_reason_outranks_a_passed_deadline(self):
        self.submit(self.slots[:1])
        assessment = Assessment.objects.get()
        Assessment.objects.filter(pk=assessment.pk).update(status=Assessment.Status.OBSERVATION_SCHEDULED)
        type(self.semester).objects.filter(pk=self.semester.pk).update(signup_deadline=timezone.now() - timedelta(days=1))
        response = self.submit(self.slots[1:2], assessment_id=str(assessment.pk))
        self.assertContains(response, "Your availability can only be edited while the evaluation is signed up.")
        self.assertNotContains(response, "The sign-up deadline for this semester has passed.")

    def test_successful_edit_has_no_contradicting_banner(self):
        self.submit(self.slots[:1])
        assessment = Assessment.objects.get()
        response = self.submit(self.slots[1:2], assessment_id=str(assessment.pk))
        self.assertContains(response, "Changes saved")
        self.assertNotContains(response, "already complete")
        self.assertNotContains(response, "You're signed up. You can still change")

    def test_saved_signup_uses_a_neutral_banner_and_editing_shows_the_last_submission(self):
        self.submit(self.slots[:1])
        response = self.client.get(reverse(URL))
        self.assertContains(response, 'class="workflow-message info"')
        self.assertContains(response, "You can still change your course or proposed times")
        response = self.client.get(reverse(URL) + "?edit=1")
        self.assertContains(response, "You submitted this sign-up on")
        self.assertContains(response, "Saving replaces your proposed times.")

    def test_faculty_without_classes_is_told_why(self):
        TeachingAssignment.objects.filter(faculty=self.taylor).delete()
        response = self.client.get(reverse(URL))
        self.assertContains(response, "You have no classes recorded for")
        self.assertContains(response, reverse("accounts:contact_committee"))

    def test_between_semesters_names_the_last_and_next_terms(self):
        today = timezone.localdate()
        EvaluationCycle.objects.all().delete()
        Semester.objects.filter(pk=self.semester.pk).update(starts_on=today - timedelta(days=100), ends_on=today - timedelta(days=10))
        Semester.objects.create(code="Next term", starts_on=today + timedelta(days=20), ends_on=today + timedelta(days=120))
        response = self.client.get(reverse(URL))
        self.assertContains(response, "No semester is in session today.")
        self.assertContains(response, "Current term ended on")
        self.assertContains(response, "Next term starts on")

    def test_no_cycle_in_the_current_semester(self):
        EvaluationCycle.objects.all().delete()
        response = self.client.get(reverse(URL))
        self.assertContains(response, "You don&#x27;t have an evaluation cycle in Current term.")
