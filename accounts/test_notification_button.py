"""The notifications button is green only while something is unread."""
from datetime import datetime, time, timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as date_format

from accounts.models import WorkflowNotification
from evaluations.testing import WorkflowFixtures


def contrast(foreground, background):
    def channel(value):
        value = value / 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    def luminance(color):
        red, green, blue = (int(color[i:i + 2], 16) for i in (0, 2, 4))
        return 0.2126 * channel(red) + 0.7152 * channel(green) + 0.0722 * channel(blue)

    lighter, darker = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


class NotificationButtonTests(WorkflowFixtures, TestCase):
    def notice(self, user, key="invite"):
        return WorkflowNotification.objects.create(
            recipient=user, title="New invitation", message="Review the proposed times.",
            dedupe_key=key,
        )

    def test_unread_notice_turns_the_button_green(self):
        self.notice(self.observer)
        self.client.force_login(self.observer)
        page = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertContains(page, "notif-button has-unread")
        self.assertContains(page, 'class="notif-count">1<')
        self.assertContains(page, 'aria-label="Notifications, 1 unread"')

    def test_button_is_white_again_after_the_notice_is_read(self):
        notice = self.notice(self.observer)
        self.client.force_login(self.observer)
        self.client.post(reverse("accounts:notification_read", args=[notice.pk]))
        page = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertNotContains(page, "has-unread")
        self.assertContains(page, 'aria-label="Notifications"')
        notice.refresh_from_db()
        self.assertIsNotNone(notice.read_at)

    def test_opening_the_inbox_clears_the_button_and_highlights_new_rows(self):
        self.notice(self.observer, "one")
        already = self.notice(self.observer, "two")
        already.read_at = timezone.now()
        already.save(update_fields=["read_at"])
        self.client.force_login(self.observer)
        inbox = self.client.get(reverse("accounts:notifications"))
        self.assertNotContains(inbox, "has-unread")
        self.assertNotContains(inbox, "Mark all read")
        self.assertEqual(inbox.content.count(b'request-history-row notice-new"'), 1)
        self.assertContains(inbox, 'notice-new-pill">New<')
        self.assertFalse(WorkflowNotification.objects.filter(recipient=self.observer, read_at__isnull=True).exists())
        again = self.client.get(reverse("accounts:notifications"))
        self.assertNotContains(again, "notice-new")
        self.assertNotContains(again, "has-unread")
        home = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertNotContains(home, "has-unread")

    def test_inbox_groups_the_last_week_by_day(self):
        local_now = timezone.localtime()
        noon = time(12, 0)

        def on_day(days_ago, key):
            notice = self.notice(self.observer, key)
            sent = timezone.make_aware(datetime.combine(local_now.date() - timedelta(days=days_ago), noon))
            WorkflowNotification.objects.filter(pk=notice.pk).update(created_at=sent)

        on_day(0, "today")
        on_day(1, "yesterday")
        on_day(3, "mid")
        on_day(10, "old")
        on_day(21, "older")
        self.client.force_login(self.observer)
        page = self.client.get(reverse("accounts:notifications")).content.decode()
        mid_label = date_format(local_now.date() - timedelta(days=3), "l, M j")
        self.assertLess(page.index(">Today<"), page.index(">Yesterday<"))
        self.assertLess(page.index(">Yesterday<"), page.index(f">{mid_label}<"))
        self.assertLess(page.index(f">{mid_label}<"), page.index(">Older<"))
        self.assertEqual(page.count(">Today<"), 1)
        self.assertEqual(page.count(">Older<"), 1)

    def test_mark_all_read_clears_every_unread_notice(self):
        self.notice(self.observer, "one")
        self.notice(self.observer, "two")
        self.client.force_login(self.observer)
        self.client.post(reverse("accounts:notification_read_all"))
        page = self.client.get(reverse("accounts:faculty_dashboard"))
        self.assertNotContains(page, "has-unread")
        self.assertFalse(WorkflowNotification.objects.filter(recipient=self.observer, read_at__isnull=True).exists())

    def test_committee_header_uses_the_same_unread_state(self):
        self.notice(self.committee)
        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_dashboard"))
        self.assertContains(page, "notif-button has-unread")

    def test_unread_green_meets_contrast(self):
        self.assertGreaterEqual(contrast("1a2e05", "d9f99d"), 4.5)
        self.assertGreaterEqual(contrast("ffffff", "3f6212"), 4.5)
