"""One button opens observer selection after the sign-up deadline."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import FacultyAccountLink, WorkflowNotification
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import SelectionClosed, open_observer_selection
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty


class OpenSelectionTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course, status=Assessment.Status.SIGNED_UP,
        )
        self.other_cycle = EvaluationCycle.objects.create(faculty=self.other, semester=self.semester)
        self.other_assessment = Assessment.objects.create(
            faculty=self.other, cycle=self.other_cycle, course=self.course, status=Assessment.Status.SIGNED_UP,
        )

    def test_before_the_deadline_nothing_changes(self):
        self.semester.signup_deadline = timezone.now() + timedelta(days=2)
        self.semester.save(update_fields=["signup_deadline"])
        self.client.force_login(self.committee)
        response = self.client.post(reverse("accounts:committee_open_selection", args=[self.semester.pk]), follow=True)
        self.assertContains(response, "Observer selection opens after the sign-up deadline")
        self.assessment.refresh_from_db()
        self.other_assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, Assessment.Status.SIGNED_UP)
        self.assertEqual(self.other_assessment.status, Assessment.Status.SIGNED_UP)
        with self.assertRaises(SelectionClosed):
            open_observer_selection(self.committee, self.semester)

    def test_after_the_deadline_each_observee_is_told_once(self):
        self.semester.signup_deadline = timezone.now() - timedelta(hours=1)
        self.semester.save(update_fields=["signup_deadline"])
        self.client.force_login(self.committee)
        response = self.client.post(reverse("accounts:committee_open_selection", args=[self.semester.pk]), follow=True)
        self.assertContains(response, "Opened observer selection for 2 sign-ups")
        self.assertContains(response, "2 have fewer than five matches")
        self.assessment.refresh_from_db()
        self.other_assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, Assessment.Status.CANDIDATES_READY)
        self.assertEqual(self.other_assessment.status, Assessment.Status.CANDIDATES_READY)
        self.assertEqual(WorkflowNotification.objects.filter(dedupe_key=f"assessment:{self.assessment.pk}:candidates_ready").count(), 1)
        self.assertEqual(WorkflowNotification.objects.filter(dedupe_key=f"assessment:{self.other_assessment.pk}:candidates_ready").count(), 1)
        again = self.client.post(reverse("accounts:committee_open_selection", args=[self.semester.pk]), follow=True)
        self.assertContains(again, "Opened observer selection for 0 sign-ups")
        self.assertEqual(WorkflowNotification.objects.filter(message__contains="observer list is ready").count(), 2)

    def test_the_committee_members_own_record_is_skipped(self):
        own = Faculty.objects.create(display_name="Committee Self", department="Computer Science", school="ECS", rank="Assistant Professor")
        FacultyAccountLink.objects.create(account=self.committee, faculty=own)
        own_cycle = EvaluationCycle.objects.create(faculty=own, semester=self.semester)
        own_assessment = Assessment.objects.create(
            faculty=own, cycle=own_cycle, course=self.course, status=Assessment.Status.SIGNED_UP,
        )
        self.semester.signup_deadline = timezone.now() - timedelta(hours=1)
        self.semester.save(update_fields=["signup_deadline"])
        result = open_observer_selection(self.committee, self.semester)
        own_assessment.refresh_from_db()
        self.assertEqual(own_assessment.status, Assessment.Status.SIGNED_UP)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(result["opened"], 2)

    def test_faculty_cannot_open_selection(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("accounts:committee_open_selection", args=[self.semester.pk]))
        self.assertEqual(response.status_code, 403)
