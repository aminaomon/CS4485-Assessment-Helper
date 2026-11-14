"""The notifications button is green only while something is unread."""
from django.test import TestCase
from django.urls import reverse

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

    def test_mark_all_read_clears_every_unread_notice(self):
        self.notice(self.observer, "one")
        self.notice(self.observer, "two")
        self.client.force_login(self.observer)
        inbox = self.client.get(reverse("accounts:notifications"))
        self.assertContains(inbox, "Mark all read")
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
