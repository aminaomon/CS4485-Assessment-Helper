"""QA M3: no pre-checked repeat invites, partial batches succeed, declined/not-selected observers can be invited again."""
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import WorkflowNotification
from evaluations.models import Assessment

from .invitations import InvitationError, choose_confirmed_observer, invite_candidates, release_observer, respond_to_offer
from .models import ObserverOffer
from .test_coordinate_observer import CoordinateFixtures


class ReinviteTests(CoordinateFixtures, TestCase):
    def test_coordinate_page_checks_nobody_and_disables_open_invitations(self):
        invite_candidates(self.committee, self.assessment, [self.jordan.pk])
        self.client.force_login(self.committee)
        page = self.client.get(self.url).content.decode()
        self.assertNotIn(" checked", page)
        self.assertIn(f'value="{self.jordan.pk}" id="candidate-{self.jordan.pk}" disabled', page)
        self.assertIn("Invited · Awaiting response", page)

    def test_batch_with_an_already_invited_person_still_invites_the_new_one(self):
        invite_candidates(self.committee, self.assessment, [self.jordan.pk])
        self.client.force_login(self.committee)
        response = self.client.post(self.url, {"candidate_ids": [str(self.jordan.pk), str(self.peers[0].pk)]}, follow=True)
        self.assertContains(response, "1 observer invitation(s) sent")
        self.assertContains(response, "already had an open invitation and were skipped")
        self.assertEqual(ObserverOffer.objects.filter(assessment=self.assessment).count(), 2)

    def test_only_already_invited_people_gives_a_clear_error(self):
        invite_candidates(self.committee, self.assessment, [self.jordan.pk])
        with self.assertRaisesMessage(InvitationError, "already has an open invitation"):
            invite_candidates(self.committee, self.assessment, [self.jordan.pk])

    def test_declined_observer_can_be_reinvited_and_is_notified_again(self):
        offer = invite_candidates(self.committee, self.assessment, [self.jordan.pk])[0]
        invited = WorkflowNotification.objects.get(recipient=self.observer, message__contains="invited to observe")
        self.assertEqual(invited.action_url, f"{reverse('accounts:faculty_observation_requests')}#candidate-invitation-{offer.pk}")
        respond_to_offer(self.observer, offer, "declined")
        self.client.force_login(self.committee)
        self.assertContains(self.client.get(self.url), "Declined earlier · can be invited again")
        before = WorkflowNotification.objects.filter(recipient=self.observer, message__contains="invited to observe").count()
        reopened = invite_candidates(self.committee, self.assessment, [self.jordan.pk])[0]
        self.assertEqual((reopened.pk, reopened.status, reopened.selected_option), (offer.pk, "pending", None))
        self.assertEqual(WorkflowNotification.objects.filter(recipient=self.observer, message__contains="invited to observe").count(), before + 1)
        respond_to_offer(self.observer, reopened, "accepted", "0")
        self.assertEqual(choose_confirmed_observer(self.owner, reopened).candidate, self.jordan)

    def test_not_selected_observer_can_be_reinvited_after_release(self):
        offers = invite_candidates(self.committee, self.assessment, [self.jordan.pk, self.peers[0].pk])
        respond_to_offer(self.observer, offers[0], "accepted", "0")
        choose_confirmed_observer(self.owner, offers[0])
        release_observer(self.committee, self.assessment)
        self.assertEqual(ObserverOffer.objects.get(pk=offers[1].pk).status, "withdrawn")
        self.assertEqual(len(invite_candidates(self.committee, self.assessment, [self.peers[0].pk])), 1)
        # The observee's own invite page offers not-selected observers again, but not open invitations or declines.
        self.client.force_login(self.owner)
        names = [p.pk for p in self.client.get(reverse("accounts:faculty_invite_observers")).context["eligible"]]
        self.assertIn(self.jordan.pk, names)  # released (withdrawn)
        self.assertNotIn(self.peers[0].pk, names)  # open invitation

    def test_selected_observer_is_the_only_open_response(self):
        offers = invite_candidates(self.committee, self.assessment, [self.jordan.pk, self.peers[0].pk, self.peers[1].pk])
        respond_to_offer(self.observer, offers[0], "accepted", "0")
        choose_confirmed_observer(self.owner, offers[0])
        self.assertEqual(ObserverOffer.objects.get(pk=offers[1].pk).status, "withdrawn")

        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:faculty_observation_requests"))
        self.assertContains(page, "Selected observer")
        self.assertContains(page, self.jordan.display_name)
        self.assertContains(page, "Other invited observers (2), no longer needed")
        self.assertContains(page, "Invitation closed · Not needed")
        self.assertNotContains(page, "Awaiting a proposed time")

        self.client.force_login(get_user_model().objects.get(username="peer0"))
        peer_page = self.client.get(reverse("accounts:faculty_observation_requests"))
        self.assertContains(peer_page, "No active observation invitations")
        self.assertNotContains(peer_page, "Awaiting your response")
        home = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertNotContains(home, "proposed time")

        self.client.force_login(self.committee)
        coordinate = self.client.get(self.url)
        self.assertContains(coordinate, "Selected observer")
        self.assertContains(coordinate, "Invitation closed · Not needed")
        release_observer(self.committee, self.assessment)
        reopened = self.client.get(self.url)
        self.assertContains(reopened, "Not selected earlier · can be invited again")
        self.assertNotContains(reopened, "Invitation closed")

        choose_again = invite_candidates(self.committee, self.assessment, [self.jordan.pk])[0]
        respond_to_offer(self.observer, choose_again, "accepted", "0")
        choose_confirmed_observer(self.owner, choose_again)
        Assessment.objects.filter(pk=self.assessment.pk).update(status="form_pending")
        self.client.force_login(self.owner)
        form_page = self.client.get(reverse("accounts:faculty_observation_requests"))
        self.assertContains(form_page, "Complete your evaluation form")
        self.assertContains(form_page, "Observer form submitted")
        self.assertContains(form_page, "Your reflection")
        Assessment.objects.filter(pk=self.assessment.pk).update(status="signature_pending")
        sign_page = self.client.get(reverse("accounts:faculty_observation_requests"))
        self.assertContains(sign_page, "Review &amp; sign")
        self.assertContains(sign_page, "View your sign-up")
