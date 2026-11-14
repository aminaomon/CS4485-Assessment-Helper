"""QA H2: the committee can release a confirmed observer and invite a replacement."""
from django.test import TestCase
from django.urls import reverse

from accounts.models import WorkflowNotification
from evaluations.authorization import WorkflowDenied
from evaluations.models import Assessment, ObservationReport
from evaluations.services import change_assessment_status

from .invitations import InvitationError, choose_confirmed_observer, invite_candidates, release_observer, respond_to_offer
from .models import ObserverOffer, ObserverRequest
from .test_coordinate_observer import CoordinateFixtures


class ReleaseObserverTests(CoordinateFixtures, TestCase):
    def assign(self):
        offers = invite_candidates(self.committee, self.assessment, [self.jordan.pk, self.peers[0].pk])
        respond_to_offer(self.observer, offers[0], "accepted", "0")
        choose_confirmed_observer(self.owner, offers[0])
        self.assessment.refresh_from_db()
        return offers

    def test_release_returns_to_candidates_ready_and_keeps_history(self):
        offers = self.assign()
        self.client.force_login(self.committee)
        response = self.client.post(reverse("accounts:committee_release_observer", args=[self.assessment.pk]), {"reason": "Observer is ill"})
        self.assertRedirects(response, reverse("accounts:committee_coordinate_observer", args=[self.assessment.pk]), fetch_redirect_response=False)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "candidates_ready")
        self.assertEqual(ObserverRequest.objects.get(assessment=self.assessment).status, "cancelled")
        self.assertFalse(ObserverOffer.objects.filter(assessment=self.assessment, status="selected").exists())
        offers[0].refresh_from_db()
        self.assertEqual(offers[0].status, "withdrawn")
        released = WorkflowNotification.objects.filter(recipient=self.observer, message__contains="released you").get()
        self.assertIn("Observer is ill", released.message)
        self.assertTrue(WorkflowNotification.objects.filter(recipient=self.owner, message__contains="released Jordan Lee").exists())
        # The released observer loses access to the observer form.
        self.client.force_login(self.observer)
        self.assertEqual(self.client.get(reverse("accounts:observer_report", args=[self.assessment.pk])).status_code, 403)

    def test_replacement_can_be_invited_and_selected_after_release(self):
        self.assign()
        release_observer(self.committee, self.assessment)
        offers = invite_candidates(self.committee, self.assessment, [self.peers[1].pk])
        respond_to_offer(self.peers[1].account_link.account, offers[0], "accepted", "0")
        request = choose_confirmed_observer(self.owner, offers[0])
        self.assertEqual(request.candidate, self.peers[1])
        self.assertEqual(ObserverRequest.objects.filter(assessment=self.assessment, status="accepted").count(), 1)

    def test_release_clears_the_missed_observation_flag_and_keeps_the_reason_in_the_notice(self):
        self.assign()
        change_assessment_status(self.committee, self.assessment, "observation_scheduled")
        Assessment.objects.filter(pk=self.assessment.pk).update(
            status="overdue", observation_missed=True, observation_missed_reason="Class was moved online that day.")
        release_observer(self.committee, Assessment.objects.get(pk=self.assessment.pk), reason="Observer is ill")
        current = Assessment.objects.get(pk=self.assessment.pk)
        self.assertEqual((current.status, current.observation_missed, current.observation_missed_reason), ("candidates_ready", False, ""))
        notice = WorkflowNotification.objects.filter(message__contains="Class was moved online that day")
        self.assertGreaterEqual(notice.count(), 1)
        self.assertTrue(notice.filter(message__contains="Observer is ill").exists())

    def test_release_also_works_once_scheduled_or_overdue(self):
        self.assign()
        change_assessment_status(self.committee, self.assessment, "observation_scheduled")
        release_observer(self.committee, Assessment.objects.get(pk=self.assessment.pk))
        self.assertEqual(Assessment.objects.get(pk=self.assessment.pk).status, "candidates_ready")

    def test_release_refused_after_form_submitted_or_without_observer(self):
        with self.assertRaises(InvitationError):
            release_observer(self.committee, self.assessment)
        self.assign()
        change_assessment_status(self.committee, self.assessment, "observation_scheduled")
        ObservationReport.objects.create(assessment=self.assessment, observer=self.jordan, ratings={}, comments="x", observer_signature="Jordan Lee", observer_signed_at=self.now)
        Assessment.objects.filter(pk=self.assessment.pk).update(status="overdue")
        with self.assertRaises(InvitationError):
            release_observer(self.committee, Assessment.objects.get(pk=self.assessment.pk))

    def test_only_committee_can_release(self):
        self.assign()
        for user in (self.owner, self.observer, self.admin):
            with self.subTest(user=user.username), self.assertRaises(WorkflowDenied):
                release_observer(user, self.assessment)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reverse("accounts:committee_release_observer", args=[self.assessment.pk])).status_code, 403)
        self.client.force_login(self.committee)
        self.assertEqual(self.client.get(reverse("accounts:committee_release_observer", args=[self.assessment.pk])).status_code, 405)

    def test_record_page_shows_release_button_only_when_allowed(self):
        self.client.force_login(self.committee)
        url = reverse("accounts:committee_assessment_detail", args=[self.assessment.pk])
        self.assertNotContains(self.client.get(url), "Release observer")
        self.assign()
        self.assertContains(self.client.get(url), "Release observer")
        self.assertContains(self.client.get(reverse("accounts:committee_assignments")), "Release observer")
