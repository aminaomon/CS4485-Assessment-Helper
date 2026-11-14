"""QA M5: one "did not take place" flow for observees, observers and committee-resolved alerts."""
from django.test import TestCase
from django.urls import reverse

from accounts.models import CommitteeAlert
from evaluations.models import Assessment
from evaluations.services import change_assessment_status

from .invitations import choose_confirmed_observer, invite_candidates, respond_to_offer
from .test_coordinate_observer import CoordinateFixtures


class MissedObservationTests(CoordinateFixtures, TestCase):
    def setUp(self):
        super().setUp()
        offers = invite_candidates(self.committee, self.assessment, [self.jordan.pk])
        respond_to_offer(self.observer, offers[0], "accepted", "0")
        choose_confirmed_observer(self.owner, offers[0])
        change_assessment_status(self.committee, Assessment.objects.get(pk=self.assessment.pk), "observation_scheduled")
        self.missed_url = reverse("accounts:report_missed", args=[self.assessment.pk])

    def status(self):
        return Assessment.objects.get(pk=self.assessment.pk)

    def test_observer_can_report_missed_which_moves_to_overdue_and_opens_an_alert(self):
        self.client.force_login(self.observer)
        page = self.client.get(reverse("accounts:faculty_my_observations"))
        self.assertContains(page, "Report missed observation")
        response = self.client.post(self.missed_url, {"reason": "Class was cancelled for a fire drill."})
        self.assertRedirects(response, reverse("accounts:faculty_my_observations"), fetch_redirect_response=False)
        current = self.status()
        self.assertEqual((current.status, current.observation_missed), ("overdue", True))
        alert = CommitteeAlert.objects.get()
        self.assertEqual((alert.category, alert.assessment_id, alert.faculty), ("observation_not_held", current.pk, self.jordan))
        self.assertIn("reported by the observer", alert.subject)

    def test_observee_report_also_creates_the_alert(self):
        self.client.force_login(self.owner)
        self.client.post(self.missed_url, {"reason": "Observer did not arrive."})
        self.assertEqual(self.status().status, "overdue")
        self.assertIn("reported by the observee", CommitteeAlert.objects.get().subject)

    def test_unrelated_faculty_cannot_report(self):
        self.client.force_login(self.unrelated)
        self.assertEqual(self.client.post(self.missed_url, {"reason": "Not my evaluation"}).status_code, 403)
        self.assertEqual(self.status().status, "observation_scheduled")
        self.assertFalse(CommitteeAlert.objects.exists())

    def contact_alert(self, user, faculty):
        return CommitteeAlert.objects.create(submitted_by=user, faculty=faculty, assessment=self.status(),
                                             category="observation_not_held", subject="Did not happen", message="Room was locked all period.")

    def test_committee_can_mark_missed_when_resolving_a_contact_alert(self):
        alert = self.contact_alert(self.observer, self.jordan)
        self.client.force_login(self.committee)
        self.assertContains(self.client.get(reverse("accounts:committee_alerts")), "Mark the observation as missed")
        response = self.client.post(reverse("accounts:committee_alert_resolve", args=[alert.pk]),
                                    {"action": "resolve", "mark_missed": "on", "committee_note": "We will reschedule."}, follow=True)
        self.assertContains(response, "Observation marked missed")
        current = self.status()
        self.assertEqual((current.status, current.observation_missed, current.observation_missed_reason),
                         ("overdue", True, "Room was locked all period."))
        self.assertEqual(CommitteeAlert.objects.get(pk=alert.pk).status, "resolved")

    def test_resolving_without_the_box_leaves_the_evaluation_alone(self):
        alert = self.contact_alert(self.owner, self.taylor)
        self.client.force_login(self.committee)
        self.client.post(reverse("accounts:committee_alert_resolve", args=[alert.pk]), {"action": "resolve"})
        self.assertEqual(self.status().status, "observation_scheduled")

    def test_mark_missed_refused_for_other_categories(self):
        alert = self.contact_alert(self.owner, self.taylor)
        CommitteeAlert.objects.filter(pk=alert.pk).update(category="deadline")
        self.client.force_login(self.committee)
        response = self.client.post(reverse("accounts:committee_alert_resolve", args=[alert.pk]), {"action": "resolve", "mark_missed": "on"}, follow=True)
        self.assertContains(response, "can mark it missed")
        self.assertEqual(self.status().status, "observation_scheduled")
        self.assertEqual(CommitteeAlert.objects.get(pk=alert.pk).status, "open")
