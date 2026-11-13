"""QA Low items: private pages are not cached, unsaved long answers survive a re-login, stale notification links."""
from pathlib import Path

from django.conf import settings
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import WorkflowNotification
from evaluations.models import Assessment
from evaluations.testing import WorkflowFixtures


class PrivateCacheTests(WorkflowFixtures, TestCase):
    def test_signed_in_pages_are_not_stored(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("accounts:faculty_dashboard"))
        for directive in ("no-store", "no-cache", "private"):
            self.assertIn(directive, response["Cache-Control"])

    def test_csv_exports_are_not_stored_either(self):
        self.client.force_login(self.committee)
        response = self.client.get(reverse("accounts:committee_reports") + "?export=csv")
        self.assertIn("no-store", response.get("Cache-Control", ""))

    def test_existing_cache_headers_are_kept(self):
        response = self.client.get(reverse("accounts:login"))  # Django's own never_cache, anonymous
        self.assertIn("no-cache", response["Cache-Control"])


class DraftScriptTests(TestCase):
    def test_textarea_drafts_are_kept_per_tab_and_cleared_after_save_or_sign_out(self):
        script = (Path(settings.BASE_DIR) / "accounts/static/accounts/evaluation_workflow.js").read_text()
        self.assertIn("window.sessionStorage", script)
        self.assertIn("We restored text you typed earlier that was not saved.", script)
        self.assertIn("/logout/.test", script)
        self.assertIn(".workflow-message.success", script)


class StaleNotificationTests(WorkflowFixtures, TestCase):
    def notice(self, url):
        return WorkflowNotification.objects.create(recipient=self.committee, title="t", message="m", action_url=url, dedupe_key=url)

    def test_link_to_a_deleted_record_explains_instead_of_404(self):
        assessment = Assessment.objects.create(cycle=self.cycle, faculty=self.taylor, course=self.course)
        notice = self.notice(reverse("accounts:committee_assessment_detail", args=[assessment.pk]))
        assessment.delete()
        self.client.force_login(self.committee)
        response = self.client.get(reverse("accounts:notification_open", args=[notice.pk]), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "no longer available")

    def test_live_link_redirects_to_the_record(self):
        assessment = Assessment.objects.create(cycle=self.cycle, faculty=self.taylor, course=self.course)
        url = reverse("accounts:committee_assessment_detail", args=[assessment.pk])
        notice = self.notice(url)
        self.client.force_login(self.committee)
        self.assertRedirects(self.client.get(reverse("accounts:notification_open", args=[notice.pk])), url, fetch_redirect_response=False)

    def test_inbox_links_go_through_the_checker_and_others_cannot_open_my_notices(self):
        notice = self.notice(reverse("accounts:committee_alerts"))
        self.client.force_login(self.committee)
        self.assertContains(self.client.get(reverse("accounts:notifications")), reverse("accounts:notification_open", args=[notice.pk]))
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("accounts:notification_open", args=[notice.pk])).status_code, 404)

    def test_external_links_are_not_followed(self):
        notice = self.notice("https://evil.example/")
        self.client.force_login(self.committee)
        self.assertRedirects(self.client.get(reverse("accounts:notification_open", args=[notice.pk])), reverse("accounts:notifications"), fetch_redirect_response=False)

    @override_settings(DEBUG=False)
    def test_unknown_pages_use_the_friendly_404(self):
        self.client.force_login(self.owner)
        response = self.client.get("/dashboard/committee/assessments/999999/")
        self.assertIn(response.status_code, (403, 404))
        response = self.client.get("/no-such-page/")
        self.assertContains(response, "This page isn’t available", status_code=404)
