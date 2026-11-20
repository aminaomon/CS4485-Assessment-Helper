"""Bulk cycle creation still succeeds when digest email delivery fails."""
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from evaluations.models import EvaluationCycle
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty


class CycleDigestEmailTests(WorkflowFixtures, TestCase):
    def test_a_mail_error_does_not_fail_cycle_sync(self):
        self.committee.email = "committee@example.edu"
        self.committee.save(update_fields=["email"])
        person = Faculty.objects.create(
            display_name="Due Without Account", department="Computer Science",
            school="ECS", rank="Assistant Professor",
        )
        self.client.force_login(self.committee)
        with mock.patch("accounts.notifications.send_mail", side_effect=OSError("smtp down")):
            response = self.client.post(
                reverse("accounts:committee_sync_cycles"), {"semester_id": self.semester.pk},
            )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(EvaluationCycle.objects.filter(faculty=person, semester=self.semester).exists())
