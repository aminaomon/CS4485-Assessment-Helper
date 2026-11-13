"""QA M3: no pre-checked repeat invites, partial batches succeed, declined/not-selected observers can be invited again."""
from django.test import TestCase
from django.urls import reverse

from accounts.models import WorkflowNotification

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
