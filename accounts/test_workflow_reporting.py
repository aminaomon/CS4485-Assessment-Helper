from datetime import timedelta

from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from evaluations.models import Assessment, EvaluationCycle
from evaluations.testing import WorkflowFixtures


class WorkflowReportingTests(WorkflowFixtures, TestCase):
    def assessment(self, status, *, cycle_status=EvaluationCycle.Status.DUE, name=None):
        if name is None:
            cycle = self.cycle
        else:
            cycle = EvaluationCycle.objects.create(
                faculty=self.make_faculty(name), semester=self.semester, status=cycle_status,
            )
        if cycle.status != cycle_status:
            cycle.status = cycle_status
            cycle.save(update_fields=["status"])
        return Assessment.objects.create(
            faculty=cycle.faculty, cycle=cycle, course=self.course,
            preferred_date=self.preferred_date, status=status,
        )

    def test_committee_counts_saved_workflow_states_without_rewriting_cycle_history(self):
        complete = self.assessment(Assessment.Status.COMPLETE)
        self.assessment(Assessment.Status.OVERDUE, cycle_status=EvaluationCycle.Status.COMPLETE,
                        name="Completed cycle")
        cancelled = self.assessment(Assessment.Status.CANCELLED, name="Cancelled signup")
        overdue = self.assessment(Assessment.Status.OVERDUE, name="Overdue observation")
        self.assessment(Assessment.Status.SIGNED_UP, name="Signed up")
        waiting = EvaluationCycle.objects.create(faculty=self.make_faculty("Waiting"), semester=self.semester)
        self.semester.signup_deadline = self.now - timedelta(days=1)
        self.semester.save(update_fields=["signup_deadline"])

        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_dashboard"))
        self.assertEqual(page.context["complete_count"], 2)
        self.assertEqual(page.context["active_count"], 2)
        self.assertEqual(page.context["awaiting_count"], 1)
        self.assertEqual(page.context["overdue_count"], 2)
        rows = {row["cycle"].pk: row for row in page.context["cycle_rows"]}
        self.assertTrue(rows[complete.cycle_id]["complete"])
        self.assertFalse(rows[complete.cycle_id]["active"])
        self.assertFalse(rows[cancelled.cycle_id]["active"])
        self.assertFalse(rows[cancelled.cycle_id]["overdue"])
        self.assertTrue(rows[overdue.cycle_id]["overdue"])
        self.assertEqual(rows[overdue.cycle_id]["label"], "Overdue")
        self.assertEqual(rows[waiting.pk]["label"], "Sign-up overdue")
        self.cycle.refresh_from_db()
        self.taylor.refresh_from_db()
        self.assertEqual(self.cycle.status, EvaluationCycle.Status.DUE)
        self.assertIsNone(self.taylor.last_completed_evaluation)

    def test_completed_cycle_takes_precedence_over_stale_workflow_overdue_in_all_committee_views(self):
        assessment = self.assessment(Assessment.Status.OVERDUE, cycle_status=EvaluationCycle.Status.COMPLETE)
        self.client.force_login(self.committee)
        for route in ("committee_dashboard", "committee_cycles", "committee_reports"):
            with self.subTest(route=route):
                page = self.client.get(reverse("accounts:" + route))
                row, = page.context["cycle_rows"]
                self.assertEqual(row["label"], "Complete")
                self.assertTrue(row["complete"])
                self.assertFalse(row["active"])
                self.assertFalse(row["overdue"])
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, Assessment.Status.OVERDUE)

    def test_form_and_review_actions_open_existing_guidance_without_enabling_submission(self):
        assessment = self.assessment(Assessment.Status.FORM_PENDING)
        self.client.force_login(self.owner)
        for status, route in (
            (Assessment.Status.FORM_PENDING, "evaluation_form"),
            (Assessment.Status.SIGNATURE_PENDING, "evaluation_review"),
        ):
            with self.subTest(status=status):
                Assessment.objects.filter(pk=assessment.pk).update(status=status)
                home = self.client.get(reverse("accounts:faculty_dashboard"))
                target = reverse("accounts:" + route)
                self.assertEqual(home.context["evaluation_summary"]["action_url"], target)
                self.assertContains(home, f'href="{target}"')
                self.assertContains(self.client.get(target), "This step is not available in the current workflow.")
                self.assertEqual(self.client.post(target, {}).status_code, 409)

    def test_committee_owner_only_transition_shows_error_and_preserves_saved_status(self):
        assessment = self.assessment(Assessment.Status.SIGNATURE_PENDING)
        self.client.force_login(self.committee)
        response = self.client.post(reverse("accounts:committee_transition", args=[assessment.pk]), {
            "status": Assessment.Status.COMPLETE,
            "expected_status": Assessment.Status.SIGNATURE_PENDING,
        })
        self.assertRedirects(response, reverse("accounts:committee_cycles"))
        notices = list(get_messages(response.wsgi_request))
        self.assertTrue(any(message.level_tag == "error" for message in notices))
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, Assessment.Status.SIGNATURE_PENDING)
