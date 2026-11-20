"""Open buttons land on the page where the next step actually is."""
from datetime import datetime, timedelta
from unittest import mock

from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import WorkflowNotification
from accounts.notifications import send_semester_reminders
from evaluations.models import Assessment, default_observation_criteria
from evaluations.observation_workflow import acknowledge_observation, submit_observation
from evaluations.services import enroll
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverOffer, ObserverRequest
from observations.services import create_observer_request, update_observer_request


class OpenDestinationTests(WorkflowFixtures, TestCase):
    def test_dashboard_notices_open_home(self):
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        self.client.force_login(self.committee)
        self.client.post(reverse("accounts:committee_transition", args=[assessment.pk]), {
            "status": "candidates_ready", "expected_status": "signed_up",
        })
        assessment.refresh_from_db()
        request = create_observer_request(self.owner, assessment, self.jordan.pk, at=self.now)
        update_observer_request(self.observer, request, "accepted", at=self.now)
        assessment.refresh_from_db()
        self.client.post(reverse("accounts:committee_transition", args=[assessment.pk]), {
            "status": "observation_scheduled", "expected_status": "observer_assigned",
        })
        home = reverse("accounts:faculty_dashboard")
        notices = [
            row for row in WorkflowNotification.objects.filter(recipient=self.owner)
            if "review your dashboard" in (row.message or "").casefold()
        ]
        self.assertEqual(len(notices), 2)
        for notice in notices:
            self.assertEqual(notice.action_url, home)
        notice = notices[0]
        notice.action_url = reverse("accounts:faculty_observation_requests")
        notice.save(update_fields=["action_url"])
        self.client.force_login(self.owner)
        opened = self.client.get(reverse("accounts:notification_open", args=[notice.pk]))
        self.assertEqual(opened.status_code, 302)
        self.assertEqual(opened["Location"], home)
        self.assertContains(self.client.get(home), "Welcome back")

    def test_reflection_opens_the_form_until_that_step_is_finished(self):
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            status=Assessment.Status.OBSERVATION_SCHEDULED,
        )
        ObserverRequest.objects.create(
            assessment=assessment, candidate=self.jordan, status="accepted", created_by=self.owner,
        )
        ratings = {label: 4 for label in default_observation_criteria()}
        submit_observation(self.observer, assessment, ratings=ratings, comments="Observed.", signature="Jordan Lee")
        notice = WorkflowNotification.objects.get(recipient=self.owner, message__contains="complete your reflection")
        self.assertEqual(notice.action_url, reverse("accounts:evaluation_form"))
        self.client.force_login(self.owner)
        form = self.client.get(reverse("accounts:notification_open", args=[notice.pk]), follow=True)
        self.assertContains(form, 'name="strengths"')
        self.assertContains(form, "What went well during the observed class?")
        self.assertNotContains(form, 'name="strengths" rows="4" required disabled')

        Assessment.objects.filter(pk=assessment.pk).update(status=Assessment.Status.COMPLETE)
        gone = self.client.get(reverse("accounts:notification_open", args=[notice.pk]))
        self.assertEqual(gone.status_code, 302)
        self.assertEqual(gone["Location"], reverse("accounts:notifications"))
        self.assertNotEqual(gone.status_code, 409)
        self.assertContains(self.client.get(gone["Location"]), "no longer available")

    def test_review_opens_while_signing_and_says_gone_afterward(self):
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            status=Assessment.Status.OBSERVATION_SCHEDULED,
        )
        ObserverRequest.objects.create(
            assessment=assessment, candidate=self.jordan, status="accepted", created_by=self.owner,
        )
        ratings = {label: 4 for label in default_observation_criteria()}
        submit_observation(self.observer, assessment, ratings=ratings, comments="Observed.", signature="Jordan Lee")
        Assessment.objects.filter(pk=assessment.pk).update(status=Assessment.Status.SIGNATURE_PENDING)
        notice = WorkflowNotification.objects.create(
            recipient=self.owner, title="Evaluation form deadline",
            message="Review and sign your evaluation by November 20, 2026.",
            action_url=reverse("accounts:evaluation_review"), dedupe_key="sign-now",
        )
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:notification_open", args=[notice.pk]), follow=True)
        self.assertContains(page, "Sign and acknowledge evaluation")
        self.assertNotContains(page, 'type="submit" disabled>Sign and acknowledge evaluation')
        acknowledge_observation(self.owner, Assessment.objects.get(pk=assessment.pk), signature="Taylor Morgan")
        gone = self.client.get(reverse("accounts:notification_open", args=[notice.pk]))
        self.assertEqual(gone["Location"], reverse("accounts:notifications"))
        self.assertContains(self.client.get(gone["Location"]), "no longer available")

    def test_survey_notices_open_complete_survey(self):
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            status=Assessment.Status.OBSERVATION_SCHEDULED,
        )
        ObserverRequest.objects.create(
            assessment=assessment, candidate=self.jordan, status="accepted", created_by=self.owner,
        )
        ratings = {label: 4 for label in default_observation_criteria()}
        submit_observation(self.observer, assessment, ratings=ratings, comments="Observed.", signature="Jordan Lee")
        Assessment.objects.filter(pk=assessment.pk).update(status=Assessment.Status.SIGNATURE_PENDING)
        acknowledge_observation(self.owner, Assessment.objects.get(pk=assessment.pk), signature="Taylor Morgan")
        observee = WorkflowNotification.objects.get(recipient=self.owner, message__contains="post-observation survey")
        observer = WorkflowNotification.objects.get(recipient=self.observer, message__contains="post-observation survey")
        self.assertEqual(observee.action_url, reverse("accounts:faculty_my_evaluations"))
        self.assertEqual(observer.action_url, reverse("accounts:faculty_my_observations"))
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:notification_open", args=[observee.pk]), follow=True)
        self.assertContains(page, "Complete Survey")
        self.assertNotContains(page, "no longer available")
        self.client.force_login(self.observer)
        page = self.client.get(reverse("accounts:notification_open", args=[observer.pk]), follow=True)
        self.assertContains(page, "Complete Survey")
        self.assertContains(page, f'id="assessment-{assessment.pk}"')

    def test_a_closed_invitation_says_the_item_is_gone(self):
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course, status=Assessment.Status.CANDIDATES_READY,
        )
        offer = ObserverOffer.objects.create(
            assessment=assessment, candidate=self.jordan, created_by=self.committee,
        )
        url = reverse("accounts:faculty_observation_requests") + f"#candidate-invitation-{offer.pk}"
        notice = WorkflowNotification.objects.create(
            recipient=self.observer, title="Observation request update",
            message="You have been invited to observe Taylor Morgan.",
            action_url=url, dedupe_key=f"invite-{offer.pk}",
        )
        self.client.force_login(self.observer)
        opened = self.client.get(reverse("accounts:notification_open", args=[notice.pk]))
        self.assertEqual(opened["Location"], url)
        offer.status = ObserverOffer.Status.WITHDRAWN
        offer.save(update_fields=["status"])
        gone = self.client.get(reverse("accounts:notification_open", args=[notice.pk]), follow=True)
        self.assertContains(gone, "no longer available")
        self.assertEqual(gone.status_code, 200)

    def test_someone_else_cannot_open_my_notice(self):
        notice = WorkflowNotification.objects.create(
            recipient=self.owner, title="Evaluation update", message="Please review your dashboard.",
            action_url=reverse("accounts:faculty_dashboard"), dedupe_key="mine",
        )
        self.client.force_login(self.observer)
        self.assertEqual(self.client.get(reverse("accounts:notification_open", args=[notice.pk])).status_code, 404)

    def test_reminder_count_matches_notices_created_at_7pm_central(self):
        evening = datetime(2026, 11, 13, 19, 0, tzinfo=timezone.get_default_timezone())
        self.semester.signup_deadline = evening + timedelta(days=3)
        self.semester.save(update_fields=["signup_deadline"])
        with mock.patch("django.utils.timezone.now", return_value=evening):
            sent = send_semester_reminders(self.semester, today=evening.date(), manual=True)
        notice = WorkflowNotification.objects.get(recipient=self.owner, title="Sign-up reminder")
        self.assertEqual(timezone.localtime(notice.created_at), evening)
        self.assertNotEqual(notice.created_at.date(), evening.date())
        self.assertEqual(sent, WorkflowNotification.objects.count())
        self.assertEqual(sent, 1)


class StableCommitteeLinkTests(SimpleTestCase):
    def test_survey_response_is_not_the_template_editor(self):
        response_path = reverse("accounts:committee_survey_response", args=[4])
        editor_path = reverse("accounts:committee_survey", args=[4])
        self.assertTrue(response_path.endswith("/surveys/4/"))
        self.assertTrue(editor_path.endswith("/survey/4/"))

    def test_alert_cards_keep_their_anchor(self):
        from pathlib import Path
        from django.conf import settings
        template = (Path(settings.BASE_DIR) / "accounts/templates/accounts/_alert_live_results.html").read_text()
        self.assertIn('id="alert-{{ alert.pk }}"', template)
