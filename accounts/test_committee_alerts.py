"""Item 9: faculty can alert the committee at any time; the committee has an alerts inbox."""
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from accounts.models import CommitteeAlert, WorkflowNotification
from evaluations.models import Assessment
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverRequest


class CommitteeAlertTests(WorkflowFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.committee.email = "committee@example.edu"
        cls.committee.save()
        cls.assessment = Assessment.objects.create(faculty=cls.taylor, cycle=cls.cycle, course=cls.course,
                                                   status=Assessment.Status.OBSERVATION_SCHEDULED)
        ObserverRequest.objects.create(assessment=cls.assessment, candidate=cls.jordan, status="accepted", created_by=cls.owner)

    def send(self, user, **extra):
        self.client.force_login(user)
        data = {"category": "observation_not_held", "subject": "Observer did not come", "message": "Nobody showed up on Monday.", **extra}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("accounts:contact_committee"), data, follow=True)

    def test_faculty_sends_alert_and_committee_is_notified_with_email(self):
        self.client.force_login(self.owner)
        page = self.client.get(reverse("accounts:contact_committee"))
        self.assertContains(page, "Observation did not take place")
        response = self.send(self.owner, assessment=self.assessment.pk, send_email="on")
        self.assertContains(response, "sent to the Assessment Committee")
        alert = CommitteeAlert.objects.get()
        self.assertEqual((alert.faculty, alert.assessment, alert.status), (self.taylor, self.assessment, "open"))
        notice = WorkflowNotification.objects.get(recipient=self.committee)
        self.assertIn("Observer did not come", notice.message)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["committee@example.edu"])

    def test_email_is_optional(self):
        self.send(self.owner)
        self.assertTrue(WorkflowNotification.objects.filter(recipient=self.committee).exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_observer_can_link_the_evaluation_they_observe(self):
        self.client.force_login(self.observer)
        form = self.client.get(reverse("accounts:contact_committee")).context["form"]
        self.assertIn(self.assessment, list(form.fields["assessment"].queryset))
        self.client.force_login(self.unrelated)
        form = self.client.get(reverse("accounts:contact_committee")).context["form"]
        self.assertNotIn(self.assessment, list(form.fields["assessment"].queryset))
        response = self.send(self.unrelated, assessment=self.assessment.pk)
        self.assertFalse(CommitteeAlert.objects.exists())
        self.assertEqual(response.status_code, 200)

    def test_inbox_count_resolve_reply_and_reopen(self):
        self.send(self.owner, assessment=self.assessment.pk)
        alert = CommitteeAlert.objects.get()
        self.client.force_login(self.committee)
        overview = self.client.get(reverse("accounts:committee_dashboard"))
        self.assertContains(overview, "1 open faculty alert")
        self.assertContains(overview, 'class="nav-count"')
        inbox = self.client.get(reverse("accounts:committee_alerts"))
        self.assertContains(inbox, "Nobody showed up on Monday.")
        detail = self.client.get(reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]))
        self.assertContains(detail, "Messages about this evaluation")
        self.client.post(reverse("accounts:committee_alert_resolve", args=[alert.pk]),
                         {"action": "resolve", "committee_note": "We will reschedule."})
        alert.refresh_from_db()
        self.assertEqual((alert.status, alert.committee_note, alert.resolved_by), ("resolved", "We will reschedule.", self.committee))
        self.assertTrue(WorkflowNotification.objects.filter(recipient=self.owner, title="The Assessment Committee responded").exists())
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("accounts:contact_committee")), "We will reschedule.")
        self.client.force_login(self.committee)
        self.client.post(reverse("accounts:committee_alert_resolve", args=[alert.pk]), {"action": "reopen"})
        alert.refresh_from_db()
        self.assertEqual(alert.status, "open")

    def test_access_is_role_limited(self):
        self.client.force_login(self.owner)
        self.assertNotEqual(self.client.get(reverse("accounts:committee_alerts")).status_code, 200)
        self.client.force_login(self.committee)
        self.assertNotEqual(self.client.get(reverse("accounts:contact_committee")).status_code, 200)

    def test_message_validation(self):
        self.send(self.owner, message="hi")
        self.assertFalse(CommitteeAlert.objects.exists())
