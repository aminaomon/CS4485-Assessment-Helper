"""QA M10: the committee can approve an early evaluation so a not-yet-due faculty member can sign up."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse

from .models import Assessment, EvaluationCycle
from .services import enroll, evaluation_eligibility
from .testing import WorkflowFixtures


class EarlyApprovalTests(WorkflowFixtures, TestCase):
    def setUp(self):
        # Evaluated 30 days before the term: an Assistant Professor is not due again until next year.
        self.taylor.last_completed_evaluation = self.semester.starts_on - timedelta(days=30)
        self.taylor.save()
        self.client.force_login(self.committee)
        self.edit_url = reverse("accounts:committee_cycle_edit", args=[self.cycle.pk])

    def post_cycle(self, url, **extra):
        return self.client.post(url, {"faculty": self.taylor.pk, "semester": self.semester.pk, "due_date": "", "status": "due", **extra})

    def test_not_yet_due_blocks_signup_until_committee_approves(self):
        self.assertIn("not yet due", evaluation_eligibility(self.taylor).reason)
        response = self.post_cycle(self.edit_url)
        self.assertContains(response, "Tick \u201cOverride and evaluate again\u201d")
        self.assertIsNone(EvaluationCycle.objects.get(pk=self.cycle.pk).early_approved_at)
        self.post_cycle(self.edit_url, approve_early="on")
        cycle = EvaluationCycle.objects.get(pk=self.cycle.pk)
        self.assertIsNotNone(cycle.early_approved_at)
        self.assertEqual(cycle.early_approved_by, self.committee)
        self.assertTrue(evaluation_eligibility(self.taylor).allowed)
        enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        self.assertTrue(Assessment.objects.filter(cycle=self.cycle).exists())

    def test_unticking_after_signup_says_they_already_signed_up(self):
        self.post_cycle(self.edit_url, approve_early="on")
        enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        response = self.post_cycle(self.edit_url)
        self.assertContains(response, "already signed up under an early approval; keep it ticked or cancel the evaluation first")
        self.assertNotContains(response, "could not sign up")
        self.assertIsNotNone(EvaluationCycle.objects.get(pk=self.cycle.pk).early_approved_at)
        self.assertTrue(Assessment.objects.filter(cycle=self.cycle).exists())

    def test_unticking_removes_the_override(self):
        self.post_cycle(self.edit_url, approve_early="on")
        self.taylor.last_completed_evaluation = None  # make the faculty due so the form saves without approval
        self.taylor.save()
        self.post_cycle(self.edit_url)
        self.assertIsNone(EvaluationCycle.objects.get(pk=self.cycle.pk).early_approved_at)

    def test_faculty_page_explains_and_links_to_early_approval(self):
        page = self.client.get(reverse("accounts:committee_faculty"), {"semester": self.semester.pk})
        self.assertContains(page, "Not yet due · needs early approval to sign up")
        self.assertContains(page, "Override and evaluate again →")
        self.post_cycle(self.edit_url, approve_early="on")
        page = self.client.get(reverse("accounts:committee_faculty"), {"semester": self.semester.pk})
        self.assertContains(page, "Another evaluation allowed")
        cycles = self.client.get(reverse("accounts:committee_cycles"), {"semester": self.semester.pk})
        self.assertContains(cycles, "Another evaluation allowed")

    def test_create_link_prefills_faculty_semester_and_approval(self):
        form = self.client.get(reverse("accounts:committee_cycle_create"), {"faculty": self.jordan.pk, "semester": self.semester.pk}).context["form"]
        self.assertEqual((str(form["faculty"].value()), str(form["semester"].value()), form["approve_early"].value()),
                         (str(self.jordan.pk), str(self.semester.pk), True))

    def test_override_reopens_a_finished_evaluation_in_the_same_semester(self):
        from observations.models import ObserverOffer, ObserverRequest
        from .models import ObservationReport, SurveyResponse
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course, status=Assessment.Status.COMPLETE,
        )
        ObserverRequest.objects.create(
            assessment=assessment, candidate=self.jordan, created_by=self.committee, status="accepted",
        )
        ObserverOffer.objects.create(
            assessment=assessment, candidate=self.jordan, created_by=self.owner, status="selected",
        )
        ObservationReport.objects.create(
            assessment=assessment, observer=self.jordan, ratings={"Clarity of instruction": 5},
            comments="Finished.", observer_signature="Jordan Lee", observer_signed_at=self.now,
        )
        SurveyResponse.objects.create(
            submitted_by=self.owner, faculty=self.taylor, survey_key=f"observee-{self.cycle.pk}",
            role="observee", answers={},
        )
        self.cycle.status = EvaluationCycle.Status.COMPLETE
        self.cycle.save(update_fields=["status"])
        self.assertIn("already complete", evaluation_eligibility(self.taylor).reason)
        response = self.post_cycle(self.edit_url, approve_early="on", status="complete")
        self.assertRedirects(response, f"{reverse('accounts:committee_cycles')}?semester={self.semester.pk}")
        cycle = EvaluationCycle.objects.get(pk=self.cycle.pk)
        self.assertEqual(cycle.status, EvaluationCycle.Status.DUE)
        self.assertIsNotNone(cycle.early_approved_at)
        self.assertFalse(Assessment.objects.filter(cycle=cycle).exists())
        self.assertFalse(ObservationReport.objects.exists())
        self.assertFalse(SurveyResponse.objects.filter(survey_key=f"observee-{self.cycle.pk}").exists())
        self.assertTrue(evaluation_eligibility(self.taylor).allowed)
        enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        self.assertTrue(Assessment.objects.filter(cycle=cycle, status=Assessment.Status.SIGNED_UP).exists())

    def test_send_another_request_works_after_a_signup_and_can_be_repeated(self):
        from accounts.models import WorkflowNotification
        self.post_cycle(self.edit_url, approve_early="on")
        enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        self.assertTrue(Assessment.objects.filter(cycle=self.cycle).exists())
        first = self.post_cycle(self.edit_url, send_another="1")
        self.assertRedirects(first, f"{reverse('accounts:committee_cycles')}?semester={self.semester.pk}")
        cycle = EvaluationCycle.objects.get(pk=self.cycle.pk)
        self.assertEqual(cycle.status, EvaluationCycle.Status.DUE)
        self.assertFalse(Assessment.objects.filter(cycle=cycle).exists())
        self.assertTrue(evaluation_eligibility(self.taylor).allowed)
        self.assertEqual(WorkflowNotification.objects.filter(recipient=self.owner, title="Another evaluation request").count(), 1)
        enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        second = self.post_cycle(self.edit_url, send_another="1")
        self.assertRedirects(second, f"{reverse('accounts:committee_cycles')}?semester={self.semester.pk}")
        self.assertFalse(Assessment.objects.filter(cycle=cycle).exists())
        self.assertEqual(WorkflowNotification.objects.filter(recipient=self.owner, title="Another evaluation request").count(), 2)

    def test_signup_message_points_to_the_committee(self):
        self.assertIn("Contact the Assessment Committee", evaluation_eligibility(self.taylor).reason)

    def test_existing_cycle_link_prefills_the_approval_box(self):
        page = self.client.get(reverse("accounts:committee_faculty"), {"semester": self.semester.pk})
        self.assertContains(page, f'{self.edit_url}?approve_early=1')
        form = self.client.get(self.edit_url, {"approve_early": "1"}).context["form"]
        self.assertTrue(form["approve_early"].value())
        self.assertFalse(self.client.get(self.edit_url).context["form"]["approve_early"].value())
