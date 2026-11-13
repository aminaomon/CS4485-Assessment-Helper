"""QA Low items: alert resolve actions are explicit; accounts without a faculty link see who to contact."""
from django.test import TestCase
from django.urls import reverse

from accounts.models import CommitteeAlert
from evaluations.testing import WorkflowFixtures


class AlertResolveActionTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.alert = CommitteeAlert.objects.create(faculty=self.taylor, submitted_by=self.owner, category="other", subject="Q", message="A question")
        self.url = reverse("accounts:committee_alert_resolve", args=[self.alert.pk])
        self.client.force_login(self.committee)

    def test_unknown_action_is_rejected(self):
        response = self.client.post(self.url, {"action": "explode"}, follow=True)
        self.assertContains(response, "Choose whether to resolve or reopen")
        self.assertEqual(CommitteeAlert.objects.get().status, "open")

    def test_resolving_twice_keeps_the_first_reply(self):
        self.client.post(self.url, {"action": "resolve", "committee_note": "First reply"})
        response = self.client.post(self.url, {"action": "resolve", "committee_note": "Overwrite"}, follow=True)
        self.assertContains(response, "already resolved")
        self.assertEqual(CommitteeAlert.objects.get().committee_note, "First reply")

    def test_reopen_then_resolve_can_change_the_reply(self):
        self.client.post(self.url, {"action": "resolve", "committee_note": "First reply"})
        self.client.post(self.url, {"action": "reopen"})
        self.client.post(self.url, {"action": "resolve", "committee_note": "Second reply"})
        self.assertEqual(CommitteeAlert.objects.get().committee_note, "Second reply")


class UnlinkedContactTests(WorkflowFixtures, TestCase):
    def test_unlinked_faculty_see_who_to_contact(self):
        self.admin.email, self.admin.first_name = "admin@example.edu", "Ada"
        self.admin.save()
        self.committee.email = "committee@example.edu"
        self.committee.save()
        self.client.force_login(self.unlinked)
        response = self.client.get(reverse("accounts:contact_committee"))
        self.assertEqual(response.status_code, 403)
        self.assertContains(response, "mailto:admin@example.edu", status_code=403)
        self.assertContains(response, "mailto:committee@example.edu", status_code=403)
