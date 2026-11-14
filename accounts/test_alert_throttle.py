"""QA M6: contact-committee alerts are rate limited per sender and exact repeats are merged."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import connection, connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse

from accounts.alert_views import ALERT_RATE_LIMIT
from accounts.models import CommitteeAlert, WorkflowNotification
from evaluations.testing import WorkflowFixtures


def payload(index=0, **extra):
    return {"category": "other", "subject": f"Question {index}", "message": f"Details for question number {index}.", **extra}


class AlertThrottleTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.client.force_login(self.owner)
        self.url = reverse("accounts:contact_committee")

    def test_exact_repeat_is_merged_and_notifies_once(self):
        for _ in range(4):
            response = self.client.post(self.url, payload(1), follow=True)
        self.assertContains(response, "already has this message")
        self.assertEqual(CommitteeAlert.objects.count(), 1)
        self.assertEqual(WorkflowNotification.objects.filter(recipient=self.committee).count(), 1)

    def test_more_than_the_limit_per_hour_is_refused_with_an_explanation(self):
        for index in range(ALERT_RATE_LIMIT):
            self.client.post(self.url, payload(index))
        response = self.client.post(self.url, payload(99))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "in the last hour")
        self.assertEqual(CommitteeAlert.objects.count(), ALERT_RATE_LIMIT)

    def test_limit_is_per_sender(self):
        for index in range(ALERT_RATE_LIMIT):
            self.client.post(self.url, payload(index))
        self.client.force_login(self.observer)
        self.client.post(self.url, payload(1))
        self.assertEqual(CommitteeAlert.objects.filter(faculty=self.jordan).count(), 1)

    def test_resolved_message_can_be_sent_again(self):
        self.client.post(self.url, payload(1))
        CommitteeAlert.objects.update(status="resolved")
        self.client.post(self.url, payload(1))
        self.assertEqual(CommitteeAlert.objects.count(), 2)


@skipUnlessDBFeature("has_select_for_update")
class AlertThrottleConcurrencyTests(WorkflowFixtures, TransactionTestCase):
    def setUp(self):
        self.setUpTestData()

    def test_simultaneous_spam_from_many_tabs_stays_within_the_limit(self):
        tabs = 12
        barrier = Barrier(tabs)

        def worker(index):
            try:
                if connection.vendor == "postgresql":
                    with connection.cursor() as cursor:
                        cursor.execute("SET lock_timeout = '10s'")
                client = Client()
                client.force_login(self.owner)
                barrier.wait(timeout=10)
                return client.post(reverse("accounts:contact_committee"), payload(index)).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=tabs) as pool:
            results = [future.result(timeout=30) for future in [pool.submit(worker, i) for i in range(tabs)]]
        self.assertEqual(CommitteeAlert.objects.count(), ALERT_RATE_LIMIT)
        self.assertEqual(results.count(302), ALERT_RATE_LIMIT)
