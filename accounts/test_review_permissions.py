"""Review pass: every new committee page is limited to the committee, and faculty only see their own alerts."""
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import CommitteeAlert
from evaluations.models import Assessment, SurveyResponse
from evaluations.testing import WorkflowFixtures


class NewPagePermissionTests(WorkflowFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.assessment = Assessment.objects.create(faculty=cls.taylor, cycle=cls.cycle, course=cls.course,
                                                   status=Assessment.Status.OBSERVATION_SCHEDULED)
        cls.response = SurveyResponse.objects.create(submitted_by=cls.owner, faculty=cls.taylor,
                                                     survey_key=f"observee-{cls.cycle.pk}", role="observee", answers={})
        cls.alert = CommitteeAlert.objects.create(faculty=cls.taylor, submitted_by=cls.owner, assessment=cls.assessment,
                                                  category="observation_not_held", subject="Taylor private subject",
                                                  message="Taylor private message")

    def committee_urls(self):
        return [
            reverse("accounts:committee_faculty"),
            reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]),
            reverse("accounts:committee_survey_response", args=[self.response.pk]),
            reverse("accounts:committee_alerts"),
            reverse("accounts:committee_survey", args=[self.semester.pk]),
            reverse("accounts:committee_deadlines", args=[self.semester.pk]),
        ]

    def test_committee_pages_reject_faculty_observers_and_administrators(self):
        for user in (self.owner, self.observer, self.unrelated, self.unlinked, self.admin):
            self.client.force_login(user)
            for url in self.committee_urls():
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.committee)
        for url in self.committee_urls():
            with self.subTest(user="committee", url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_anonymous_users_are_sent_to_login(self):
        for url in self.committee_urls() + [reverse("accounts:contact_committee")]:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("accounts:login"), response["Location"])

    def test_faculty_cannot_resolve_alerts_and_resolve_is_post_only(self):
        url = reverse("accounts:committee_alert_resolve", args=[self.alert.pk])
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(url, {"action": "resolve"}).status_code, 403)
        self.alert.refresh_from_db()
        self.assertEqual(self.alert.status, "open")
        self.client.force_login(self.committee)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_alert_posts_require_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.committee)
        response = client.post(reverse("accounts:committee_alert_resolve", args=[self.alert.pk]), {"action": "resolve"})
        self.assertEqual(response.status_code, 403)
        client.force_login(self.owner)
        response = client.post(reverse("accounts:contact_committee"),
                               {"category": "other", "subject": "Hello", "message": "A long enough message."})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(CommitteeAlert.objects.count(), 1)

    def test_faculty_only_see_their_own_alerts(self):
        self.client.force_login(self.unrelated)
        page = self.client.get(reverse("accounts:contact_committee"))
        self.assertNotContains(page, "Taylor private subject")
        self.assertNotContains(page, "Taylor private message")
        self.client.force_login(self.observer)
        self.assertNotContains(self.client.get(reverse("accounts:contact_committee")), "Taylor private subject")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("accounts:contact_committee")), "Taylor private subject")

    def test_user_content_is_escaped(self):
        CommitteeAlert.objects.filter(pk=self.alert.pk).update(subject="<script>alert(1)</script>",
                                                                message="<b>bold</b>\nline")
        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_alerts"))
        self.assertNotContains(page, "<script>alert(1)</script>")
        self.assertContains(page, "&lt;script&gt;")
        self.assertContains(page, "&lt;b&gt;bold&lt;/b&gt;<br>line")
