"""QA Low items: clear messages for repeat answers, a second select, and conflicting times."""
from datetime import time

from django.test import TestCase
from django.urls import reverse

from courses.models import SectionMeeting

from .invitations import AlreadyAnswered, InvitationError, choose_confirmed_observer, invite_candidates, respond_to_offer
from .test_coordinate_observer import CoordinateFixtures


class OfferMessageTests(CoordinateFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.offers = invite_candidates(self.committee, self.assessment, [self.jordan.pk, self.peers[0].pk])

    def test_accept_and_decline_use_an_or_a(self):
        from accounts.models import WorkflowNotification
        respond_to_offer(self.observer, self.offers[0], "accepted", "0")
        respond_to_offer(self.peers[0].account_link.account, self.offers[1], "declined")
        accepted = WorkflowNotification.objects.get(recipient=self.owner, message__contains="accepted response")
        declined = WorkflowNotification.objects.get(recipient=self.owner, message__contains="declined response")
        self.assertIn("received an accepted response", accepted.message)
        self.assertNotIn("a accepted", accepted.message)
        self.assertIn("received a declined response", declined.message)

    def test_double_submitted_answer_says_it_was_already_saved(self):
        self.client.force_login(self.observer)
        url = reverse("accounts:faculty_offer_response", args=[self.offers[0].pk])
        self.client.post(url, {"response": "accepted", "option_index": "0"})
        response = self.client.post(url, {"response": "accepted", "option_index": "0"}, follow=True)
        page = response.content.decode()
        self.assertIn("Your response was already saved.", page)
        self.assertNotIn("no longer open", page)

    def test_second_select_messages(self):
        respond_to_offer(self.observer, self.offers[0], "accepted", "0")
        respond_to_offer(self.peers[0].account_link.account, self.offers[1], "accepted", "0")
        choose_confirmed_observer(self.owner, self.offers[0])
        with self.assertRaisesMessage(AlreadyAnswered, "is already your selected observer"):
            choose_confirmed_observer(self.owner, self.offers[0])
        with self.assertRaisesMessage(InvitationError, "An observer has already been selected"):
            choose_confirmed_observer(self.owner, self.offers[1])

    def test_selecting_someone_who_has_not_answered(self):
        with self.assertRaisesMessage(InvitationError, "hasn't confirmed an available time yet"):
            choose_confirmed_observer(self.owner, self.offers[0])

    def test_conflicting_time_gets_the_conflict_message(self):
        # Jordan's class overlaps only the first proposed time (it stops meeting after that week).
        from datetime import date
        SectionMeeting.objects.filter(section__teaching_assignments__faculty=self.jordan).update(
            start_time=time(9, 30), end_time=time(10, 30), ends_on=date.fromisoformat(self.options[0]["date"]))
        with self.assertRaisesMessage(InvitationError, "That time conflicts with your teaching schedule. Choose another proposed time."):
            respond_to_offer(self.observer, self.offers[0], "accepted", "0")
        self.assertEqual(respond_to_offer(self.observer, self.offers[0], "accepted", "1").selected_option, self.options[1])

    def test_bad_index_message(self):
        with self.assertRaisesMessage(InvitationError, "Select an available observation time."):
            respond_to_offer(self.observer, self.offers[0], "accepted", "99")


class SubmitGuardScriptTests(TestCase):
    def test_shared_script_blocks_repeat_post_submits(self):
        from pathlib import Path
        from django.conf import settings
        script = (Path(settings.BASE_DIR) / "accounts/static/accounts/evaluation_workflow.js").read_text()
        self.assertIn("form.dataset.submitting === 'true'", script)
        self.assertIn("pageshow", script)
