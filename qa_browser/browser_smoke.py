"""Actual Chromium smoke tests: routes, responsive width, interactive forms.

Run separately: python manage.py test qa_browser.browser_smoke --noinput
Uses fictional DB fixtures and NEVER touches a running faculty database.
"""
import os
import re
from datetime import timedelta, time
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone
from playwright.sync_api import sync_playwright

from evaluations.models import Assessment, EvaluationCycle
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverOffer, ObserverRequest
from accounts.models import WorkflowNotification

ROOT = Path(os.environ.get("BROWSER_SHOT_DIR", "/tmp/assessment-helper-screens"))
ROOT.mkdir(parents=True, exist_ok=True)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class RealBrowserMvpTests(WorkflowFixtures, StaticLiveServerTestCase):
    def setUp(self):
        # StaticLiveServerTestCase uses transaction tests; create fixtures for each test.
        type(self).setUpTestData()

    def _auth_cookie(self, user):
        # Create Django's database-backed session before Playwright opens its event loop.
        client = Client()
        client.force_login(user)
        return client.cookies[settings.SESSION_COOKIE_NAME].value

    def _browser_page(self, browser, session_cookie=None, width=1440):
        context = browser.new_context(
            viewport={"width": width, "height": 900 if width > 500 else 844},
            device_scale_factor=1,
        )
        if session_cookie is not None:
            context.add_cookies([{
                "name": settings.SESSION_COOKIE_NAME,
                "value": session_cookie,
                "url": self.live_server_url,
                "httpOnly": True,
                "sameSite": "Lax",
            }])
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        return context, page, errors

    def _inspect(self, page, errors, route, label, width):
        url = self.live_server_url + reverse("accounts:" + route)
        response = page.goto(url, wait_until="networkidle")
        self.assertEqual(response.status, 200, f"{route} returned {response.status}")
        from urllib.parse import urlparse
        self.assertEqual(
            urlparse(page.url).path, reverse("accounts:" + route),
            f"{route} redirected unexpectedly to {page.url}",
        )
        self.assertNotIn("Server Error (500)", page.title())
        self.assertFalse(errors, f"JavaScript errors on {route}: {errors}")
        image_name = f"{width}_{label}_{route}.png"
        page.screenshot(path=str(ROOT / image_name), full_page=True)
        if width <= 500:
            # Tables should be independently scrollable; page itself shouldn't.
            viewport = page.evaluate("window.innerWidth")
            content = page.evaluate("document.documentElement.scrollWidth")
            self.assertLessEqual(content, viewport + 6, f"Horizontal page overflow on {route}: {content}px > {viewport}px")

    def test_all_role_pages_in_desktop_and_mobile_browser(self):
        Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            preferred_date=self.preferred_date, status=Assessment.Status.CANDIDATES_READY,
            availability_options=[{
                "date": self.preferred_date.isoformat(),
                "time": "10:00 AM–11:00 AM", "location": "ECSS",
            }],
        )
        faculty_pages = [
            "faculty_dashboard", "faculty_evaluation_signup", "faculty_observation_requests",
            "faculty_invite_observers", "faculty_my_evaluations", "faculty_my_observations",
            "faculty_profile", "notifications", "evaluation_form", "evaluation_review",
        ]
        committee_pages = [
            "committee_dashboard", "committee_cycles", "committee_assignments",
            "committee_reports", "notifications",
        ]
        admin_pages = [
            "admin_dashboard", "admin_faculty", "admin_courses", "admin_accounts",
            "admin_imports", "admin_security", "notifications",
        ]
        sessions = {role: self._auth_cookie(user) for role, user in (
            ("faculty", self.owner), ("committee", self.committee), ("admin", self.admin),
        )}
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            for width in (1440, 390):
                for role, user, pages in (
                    ("faculty", self.owner, faculty_pages),
                    ("committee", self.committee, committee_pages),
                    ("admin", self.admin, admin_pages),
                ):
                    context, page, errors = self._browser_page(browser, sessions[role], width)
                    try:
                        for route in pages:
                            with self.subTest(role=role, width=width, route=route):
                                self._inspect(page, errors, route, role, width)
                                if route == "faculty_invite_observers":
                                    self.assertIn("Choose your observers", page.locator("main").inner_text())
                        if role == "committee":
                            for route in ("committee_template", "committee_deadlines", "committee_survey"):
                                with self.subTest(role=role, width=width, route=route):
                                    response = page.goto(
                                        self.live_server_url + reverse("accounts:" + route, args=[self.semester.pk]),
                                        wait_until="networkidle",
                                    )
                                    self.assertEqual(response.status, 200)
                                    self.assertFalse(errors, errors)
                                    page.screenshot(path=str(ROOT / f"{width}_{role}_{route}.png"), full_page=True)
                    finally:
                        context.close()
            context, page, errors = self._browser_page(browser, None)
            try:
                self._inspect(page, errors, "login", "public", 1440)
            finally:
                context.close()
            browser.close()

    def test_invitation_choices_and_report_grid_alignment(self):
        # Exercise actual HTML radio layout with three valid, separately selectable times.
        self.jordans.section.meetings.update(
            start_time=time(8, 0), end_time=time(9, 0),
            timezone=timezone.get_default_timezone_name(),
        )
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            preferred_date=self.preferred_date, status=Assessment.Status.CANDIDATES_READY,
            availability_options=[
                {"date": (self.preferred_date + timedelta(days=7 * index)).isoformat(),
                 "time": "10:00 AM–11:00 AM", "location": "ECSS"}
                for index in range(3)
            ],
        )
        ObserverOffer.objects.create(assessment=assessment, candidate=self.jordan, created_by=self.owner)
        observer_cookie = self._auth_cookie(self.observer)
        committee_cookie = self._auth_cookie(self.committee)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            for width in (1440, 390):
                context, page, errors = self._browser_page(browser, observer_cookie, width)
                try:
                    response = page.goto(
                        self.live_server_url + reverse("accounts:faculty_observation_requests"),
                        wait_until="networkidle",
                    )
                    self.assertEqual(response.status, 200)
                    self.assertEqual(page.locator(".invite-time-choice").count(), 3)
                    positions = [page.locator(".invite-time-choice").nth(i).bounding_box() for i in range(3)]
                    self.assertTrue(all(a and b and a["y"] + a["height"] <= b["y"] for a, b in zip(positions, positions[1:])))
                    self.assertFalse(errors, errors)
                    if width == 390:
                        self.assertLessEqual(
                            page.evaluate("document.documentElement.scrollWidth"),
                            page.evaluate("window.innerWidth") + 6,
                        )
                    page.screenshot(path=str(ROOT / f"{width}_observer_three_time_choices.png"), full_page=True)
                finally:
                    context.close()

            for width in (1440, 390):
                context, page, errors = self._browser_page(browser, committee_cookie, width)
                try:
                    for route in ("committee_dashboard", "committee_reports"):
                        page.goto(self.live_server_url + reverse("accounts:" + route), wait_until="networkidle")
                        cards = page.locator(".committee-kpi-card")
                        self.assertEqual(cards.count(), 6)
                        positions = [card.bounding_box() for card in cards.all()]
                        self.assertTrue(all(abs(positions[0]["width"] - item["width"]) <= 3 for item in positions))
                        if width > 1320:
                            self.assertLess(abs(positions[0]["y"] - positions[1]["y"]), 3)
                            self.assertLess(abs(positions[1]["y"] - positions[2]["y"]), 3)
                            self.assertGreater(positions[3]["y"], positions[0]["y"])
                        else:
                            self.assertTrue(all(a["y"] + a["height"] <= b["y"] for a, b in zip(positions, positions[1:])))
                        self.assertFalse(errors, errors)
                        page.screenshot(path=str(ROOT / f"{width}_committee_{route}_kpi_validation.png"), full_page=True)
                finally:
                    context.close()

            context, page, errors = self._browser_page(browser, observer_cookie, 1440)
            try:
                page.goto(self.live_server_url + reverse("accounts:faculty_observation_requests"), wait_until="networkidle")
                page.locator('.invite-time-choice').nth(1).click()
                page.get_by_role("button", name="Confirm availability").click()
                self.assertIn("Accepted invitations", page.locator("main").inner_text())
                self.assertFalse(errors, errors)
            finally:
                context.close()
                browser.close()

    def test_browser_notification_read_and_survey_modal_submission(self):
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            preferred_date=self.preferred_date, status=Assessment.Status.COMPLETE,
        )
        EvaluationCycle.objects.filter(pk=self.cycle.pk).update(status=EvaluationCycle.Status.COMPLETE)
        notice = WorkflowNotification.objects.create(
            recipient=self.owner, title="QA notification", message="Check this notification",
            dedupe_key="browser-qa-1",
        )
        session_cookie = self._auth_cookie(self.owner)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
            context, page, errors = self._browser_page(browser, session_cookie, 1440)
            try:
                page.goto(self.live_server_url + reverse("accounts:notifications"), wait_until="networkidle")
                self.assertIn("QA notification", page.locator("main").inner_text())
                page.get_by_role("button", name="Mark read").click()
                self.assertIn("Read", page.locator("main").inner_text())
                page.goto(self.live_server_url + reverse("accounts:faculty_my_evaluations"), wait_until="networkidle")
                page.get_by_role("button", name="Complete Survey").click()
                self.assertTrue(page.locator("dialog[open]").count())
                answers = {
                    "signup_ease": "5", "navigation_ease": "5", "document_access": "Yes",
                    "notifications": "4", "forms_ease": "4", "status_tracking": "Yes",
                    "technical_issues": "No", "satisfaction": "5",
                }
                for name, value in answers.items():
                    page.locator(f'dialog[open] input[name="{name}"][value="{value}"]').check(force=True)
                page.locator('dialog[open] textarea[name="worked_well"]').fill("Browser QA was successful")
                page.locator('dialog[open] button[type="submit"]').click()
                page.wait_for_load_state("networkidle")
                self.assertIn("Survey Completed", page.locator("main").inner_text())
                self.assertFalse(errors, errors)
            finally:
                context.close()
                browser.close()
        notice.refresh_from_db()
        self.assertIsNotNone(notice.read_at)
        from evaluations.models import SurveyResponse
        survey = SurveyResponse.objects.get(submitted_by=self.owner)
        self.assertEqual(survey.answers["worked_well"], "Browser QA was successful")
