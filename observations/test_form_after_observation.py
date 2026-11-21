"""QA H3: the observer form attests the observation happened, so it opens on the confirmed observation date."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as date_format

from accounts.models import WorkflowNotification

from evaluations.models import Assessment, ObservationReport
from evaluations.observation_workflow import ObservationError, submit_observation

from .invitations import choose_confirmed_observer, invite_candidates, respond_to_offer
from .models import ObserverRequest
from .test_coordinate_observer import CoordinateFixtures

RATINGS = {"Lesson preparation and organization": 5, "Clarity of instruction": 4, "Student engagement": 4,
           "Learning environment": 5, "Feedback and assessment": 3}


class FormAfterObservationTests(CoordinateFixtures, TestCase):
    def setUp(self):
        super().setUp()
        offers = invite_candidates(self.committee, self.assessment, [self.jordan.pk])
        respond_to_offer(self.observer, offers[0], "accepted", "0")  # options[0] is tomorrow
        choose_confirmed_observer(self.owner, offers[0])
        self.assessment.refresh_from_db()

    def submit(self):
        return submit_observation(self.observer, self.assessment, ratings=RATINGS, comments="Observed.", signature="Jordan Lee")

    def set_observation_date(self, day):
        request = ObserverRequest.objects.get(assessment=self.assessment, status="accepted")
        request.selected_option = {**request.selected_option, "date": day.isoformat()}
        request.save(update_fields=["selected_option"])

    def test_service_rejects_a_form_before_the_observation_date(self):
        with self.assertRaisesMessage(ObservationError, "Submit the evaluation form on or after that date"):
            self.submit()
        self.assertFalse(ObservationReport.objects.exists())
        self.assertEqual(Assessment.objects.get(pk=self.assessment.pk).status, "observation_scheduled")

    def test_form_is_accepted_on_and_after_the_observation_date(self):
        self.set_observation_date(timezone.localdate())
        self.submit()
        self.assertEqual(Assessment.objects.get(pk=self.assessment.pk).status, "form_pending")

    def test_direct_post_before_date_is_rejected_and_page_explains_when_it_opens(self):
        self.client.force_login(self.observer)
        url = reverse("accounts:observer_report", args=[self.assessment.pk])
        page = self.client.get(url)
        opens = date_format(self.preferred_date, "l, M j, Y")
        self.assertNotContains(page, "Sign and submit evaluation")
        self.assertContains(page, "Evaluation form locked")
        self.assertContains(page, f"Opens {opens}")
        self.assertContains(page, "in 1 day")
        response = self.client.post(url, {"sign": "on", "signature": "Jordan Lee", "comments": "x",
                                          **{f"rating_{i}": "4" for i in range(5)}})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Submit the evaluation form on or after that date")
        self.assertFalse(ObservationReport.objects.exists())
        observations = self.client.get(reverse("accounts:faculty_my_observations"))
        self.assertContains(observations, "Evaluation form locked")
        self.assertContains(observations, f"Opens {opens}")
        self.assertNotContains(observations, "Submit observer evaluation")

    def test_demo_unlock_opens_the_form_before_the_observation_date(self):
        self.client.force_login(self.observer)
        url = reverse("accounts:observer_report", args=[self.assessment.pk])
        locked = self.client.get(url)
        self.assertContains(locked, "Demo: continue today")
        self.assertContains(locked, "Because this is a demo, you can skip that date")
        opened = self.client.post(url, {"demo_unlock": "1"})
        self.assertRedirects(opened, url)
        page = self.client.get(url)
        self.assertContains(page, "Sign and submit evaluation")
        self.assertContains(page, "Demo: date lock skipped")
        self.assertNotContains(page, "Evaluation form locked")
        observations = self.client.get(reverse("accounts:faculty_my_observations"))
        self.assertContains(observations, "Submit observer evaluation")
        self.assertContains(observations, "It is open today so you can continue.")
        response = self.client.post(url, {
            "sign": "on", "signature": "Jordan Lee", "comments": "Observed the class.",
            **{f"rating_{index}": "4" for index in range(5)},
        })
        self.assertRedirects(response, reverse("accounts:faculty_my_observations"))
        self.assertTrue(ObservationReport.objects.filter(assessment=self.assessment).exists())

    def test_page_offers_the_form_once_the_date_arrives(self):
        self.set_observation_date(timezone.localdate() - timedelta(days=1))
        self.client.force_login(self.observer)
        report = self.client.get(reverse("accounts:observer_report", args=[self.assessment.pk]))
        observations = self.client.get(reverse("accounts:faculty_my_observations"))
        self.assertContains(report, "Sign and submit evaluation")
        self.assertNotContains(report, "Evaluation form locked")
        self.assertContains(observations, "Submit observer evaluation")
        self.assertContains(observations, "form-open-icon")
        self.assertNotContains(observations, "Evaluation form locked")

    def test_observer_assigned_shows_the_waiting_lock(self):
        Assessment.objects.filter(pk=self.assessment.pk).update(status="observer_assigned")
        self.client.force_login(self.observer)
        observations = self.client.get(reverse("accounts:faculty_my_observations"))
        report = self.client.get(reverse("accounts:observer_report", args=[self.assessment.pk]))
        for page in (observations, report):
            self.assertContains(page, "Evaluation form locked")
            self.assertContains(page, "Waiting for the Assessment Committee to confirm the observation schedule")
            self.assertContains(page, "Confirmed observation date:")
            self.assertNotContains(page, "Submit observer evaluation")
            self.assertNotContains(page, "Sign and submit evaluation")
        self.client.force_login(self.owner)
        home = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertContains(home, "Waiting for the Assessment Committee to confirm the observation schedule")

    def test_selecting_an_observer_schedules_the_observation_and_notifies_as_fyi(self):
        self.assertEqual(self.assessment.status, "observation_scheduled")
        notice = WorkflowNotification.objects.get(recipient=self.committee, title="Observation scheduled")
        self.assertIn(self.taylor.display_name, notice.message)
        self.assertIn(self.jordan.display_name, notice.message)
        self.assertIn("The observation is scheduled.", notice.message)
        self.assertIn(reverse("accounts:committee_cycles"), notice.action_url)
        self.assertFalse(WorkflowNotification.objects.filter(recipient=self.committee, title="Needs your action: confirm schedule").exists())
        observer_notice = WorkflowNotification.objects.get(recipient=self.observer, message__contains="selected as the observer")
        selected_url = f"{reverse('accounts:faculty_my_observations')}#assessment-{self.assessment.pk}"
        self.assertEqual(observer_notice.action_url, selected_url)
        self.assertIn("The observation is scheduled.", observer_notice.message)
        self.client.force_login(self.observer)
        opened = self.client.get(reverse("accounts:notification_open", args=[observer_notice.pk]))
        self.assertEqual(opened.status_code, 302)
        self.assertEqual(opened["Location"], selected_url)
        page = self.client.get(selected_url)
        self.assertContains(page, f'id="assessment-{self.assessment.pk}"')
        self.assertContains(page, "My Observations")
        observee_notice = WorkflowNotification.objects.get(recipient=self.owner, message__contains="is your observer")
        self.assertEqual(observee_notice.action_url, reverse("accounts:faculty_observation_requests"))
        self.assertIn("The observation is scheduled.", observee_notice.message)
        self.assertFalse(WorkflowNotification.objects.filter(message__contains="Waiting for the Assessment Committee to confirm the schedule.").exists())
        self.client.force_login(self.committee)
        cycles = self.client.get(reverse("accounts:committee_cycles"))
        self.assertNotContains(cycles, "Confirm observation scheduled")

    def test_leftover_assigned_rows_still_offer_confirm_schedule(self):
        Assessment.objects.filter(pk=self.assessment.pk).update(status="observer_assigned")
        self.client.force_login(self.committee)
        cycles = self.client.get(reverse("accounts:committee_cycles"))
        self.assertContains(cycles, "Leftover: confirm schedule")
        self.assertContains(cycles, "Confirm observation scheduled")
