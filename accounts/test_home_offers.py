"""Home shows the same observer invitations as the requests page."""
from django.test import TestCase
from django.urls import reverse

from evaluations.models import Assessment, EvaluationCycle
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverOffer
from observations.services import create_observer_request
from evaluations.services import change_assessment_status, enroll


class HomeOfferCardTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course, status=Assessment.Status.CANDIDATES_READY,
            availability_options=[
                {"date": self.preferred_date.isoformat(), "time": "10:00 AM-11:00 AM"},
                {"date": self.alternate_date.isoformat(), "time": "1:00 PM-2:00 PM"},
                {"date": self.preferred_date.isoformat(), "time": "2:00 PM-3:00 PM"},
            ],
        )
        self.client.force_login(self.observer)
        self.home = reverse("accounts:faculty_dashboard")

    def offer(self, status="pending", candidate=None, assessment=None):
        return ObserverOffer.objects.create(
            assessment=assessment or self.assessment, candidate=candidate or self.jordan,
            created_by=self.committee, status=status,
        )

    def test_pending_offer_replaces_the_empty_home_card(self):
        offer = self.offer()
        page = self.client.get(self.home)
        self.assertNotContains(page, "No pending observation requests")
        self.assertContains(page, "Taylor Morgan")
        self.assertContains(page, "CS 3300")
        self.assertContains(page, "3 proposed times")
        self.assertContains(page, "Awaiting your response")
        self.assertContains(page, f"#candidate-invitation-{offer.pk}")
        requests = self.client.get(reverse("accounts:faculty_observation_requests"))
        self.assertContains(requests, f'id="candidate-invitation-{offer.pk}"')
        self.assertContains(page, 'aria-label="1 awaiting response"')

    def test_accepted_offer_offers_a_view_link(self):
        offer = self.offer(status="accepted")
        page = self.client.get(self.home)
        self.assertContains(page, "Accepted")
        self.assertContains(page, "View request")
        self.assertContains(page, f"#candidate-invitation-{offer.pk}")
        self.assertNotContains(page, "No pending observation requests")
        self.assertNotContains(page, "awaiting response")

    def test_no_offers_keeps_the_empty_state(self):
        page = self.client.get(self.home)
        self.assertContains(page, "No pending observation requests")

    def test_declined_withdrawn_and_selected_offers_stay_off_home(self):
        for status in ("declined", "withdrawn", "selected"):
            with self.subTest(status=status):
                ObserverOffer.objects.filter(candidate=self.jordan).delete()
                self.offer(status=status)
                page = self.client.get(self.home)
                self.assertContains(page, "No pending observation requests")
                self.assertNotContains(page, "Awaiting your response")

    def test_extra_invitations_link_to_the_requests_page(self):
        self.offer()
        other_faculty = self.make_faculty("Casey Romero")
        cycle = EvaluationCycle.objects.create(faculty=other_faculty, semester=self.semester)
        other = Assessment.objects.create(
            faculty=other_faculty, cycle=cycle, course=self.course, status=Assessment.Status.CANDIDATES_READY,
            availability_options=[{"date": self.preferred_date.isoformat(), "time": "9:00 AM-10:00 AM"}],
        )
        self.offer(assessment=other)
        page = self.client.get(self.home)
        self.assertContains(page, "+1 more")
        self.assertContains(page, reverse("accounts:faculty_observation_requests"))

    def test_legacy_request_still_shows_when_there_is_no_offer(self):
        self.assessment.delete()
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        assessment = change_assessment_status(self.committee, assessment, "candidates_ready")
        create_observer_request(self.owner, assessment, self.jordan.pk, at=self.now)
        page = self.client.get(self.home)
        self.assertContains(page, "Taylor Morgan")
        self.assertContains(page, "Awaiting your response")
        self.assertNotContains(page, "No pending observation requests")
