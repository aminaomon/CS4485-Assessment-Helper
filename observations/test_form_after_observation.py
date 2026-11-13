"""QA H3: the observer form attests the observation happened, so it opens on the confirmed observation date."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from evaluations.models import Assessment, ObservationReport
from evaluations.observation_workflow import ObservationError, submit_observation
from evaluations.services import change_assessment_status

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
        change_assessment_status(self.committee, Assessment.objects.get(pk=self.assessment.pk), "observation_scheduled")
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
        self.assertNotContains(page, "Sign and submit evaluation")
        self.assertContains(page, "so it opens on that date")
        response = self.client.post(url, {"sign": "on", "signature": "Jordan Lee", "comments": "x",
                                          **{f"rating_{i}": "4" for i in range(5)}})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Submit the evaluation form on or after that date")
        self.assertFalse(ObservationReport.objects.exists())
        observations = self.client.get(reverse("accounts:faculty_my_observations"))
        self.assertContains(observations, "Evaluation form opens")
        self.assertNotContains(observations, "Submit observer evaluation")

    def test_page_offers_the_form_once_the_date_arrives(self):
        self.set_observation_date(timezone.localdate() - timedelta(days=1))
        self.client.force_login(self.observer)
        self.assertContains(self.client.get(reverse("accounts:observer_report", args=[self.assessment.pk])), "Sign and submit evaluation")
        self.assertContains(self.client.get(reverse("accounts:faculty_my_observations")), "Submit observer evaluation")
