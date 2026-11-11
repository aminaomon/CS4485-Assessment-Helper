"""Observer matching permissions (Trello: Observer Matching authorization).

Recommendation lists are generated and shown only to approved roles:
- Assessment Committee: views recommendations and sends requests.
- Administrator: views recommendations only (permission matrix, decision 8).
- Everyone else (the observee, candidates, other faculty, unlinked accounts,
  signed-out visitors): denied on the server, with no names leaked.
Every check calls the server directly, so hiding links is never what protects it.
"""
import json
from datetime import time

from django.test import TestCase
from django.urls import reverse

from courses.models import Course, Section, SectionMeeting, TeachingAssignment
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import change_assessment_status, enroll
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty

from .models import ObserverRequest, ObserverOffer


class ObserverMatchingPermissionTests(WorkflowFixtures, TestCase):
    def setUp(self):
        Course.objects.filter(pk=self.course.pk).update(course_level=3, school="ECS", department="Computer Science")
        # Distinctive names, so a leak shows up in the page text.
        self.peer = Faculty.objects.create(display_name="Recommended Peer Zed", department="Computer Science", school="ECS")
        section = Section.objects.create(course=self.course, semester=self.semester, number="501")
        TeachingAssignment.objects.create(faculty=self.peer, section=section)
        SectionMeeting.objects.create(section=section, weekday=self.preferred_date.strftime("%A").lower(), start_time=time(8), end_time=time(9), timezone="America/Chicago")
        self.make_user("peer", "Faculty", self.peer)
        for faculty in (self.peer, self.jordan):
            cycle = EvaluationCycle.objects.create(faculty=faculty, semester=self.semester)
            Assessment.objects.create(faculty=faculty, cycle=cycle, course=self.course, preferred_date=self.preferred_date)
        for row in (section, self.jordans.section):
            SectionMeeting.objects.filter(section=row).update(start_time=time(8), end_time=time(9), timezone="America/Chicago")
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        Assessment.objects.filter(pk=assessment.pk).update(availability_options=[{
            "date": self.preferred_date.isoformat(), "time": "10:00 AM–11:00 AM", "location": "ECSS"
        }])
        self.assessment = change_assessment_status(self.committee, assessment, "candidates_ready")
        self.committee_url = reverse("accounts:committee_coordinate_observer", args=[self.assessment.pk])
        self.admin_url = reverse("accounts:admin_observer_recommendations", args=[self.assessment.pk])
        self.api_url = reverse("evaluations:observer_requests", args=[self.assessment.pk])
        self.names = ("Recommended Peer Zed", "Jordan Lee")

    def denied_users(self):
        return {
            "observee": self.owner,
            "candidate": self.observer,
            "other faculty": self.unrelated,
            "unlinked faculty": self.unlinked,
        }

    def assert_nothing_sent(self):
        self.assertFalse(ObserverRequest.objects.exists())
        self.assertFalse(ObserverOffer.objects.exists())
        self.assertEqual(Assessment.objects.get(pk=self.assessment.pk).status, "candidates_ready")

    def assert_no_names(self, response):
        for name in self.names:
            self.assertNotContains(response, name, status_code=response.status_code)

    # --- Allowed -------------------------------------------------------------

    def test_committee_can_view_recommendations(self):
        self.client.force_login(self.committee)
        response = self.client.get(self.committee_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Recommended Peer Zed")
        self.assertContains(response, "Send selected invitations")

    def test_committee_can_send_a_request(self):
        self.client.force_login(self.committee)
        self.client.post(self.committee_url, {"candidate_id": self.peer.pk})
        row = ObserverOffer.objects.get()
        self.assertEqual((row.candidate, row.created_by), (self.peer, self.committee))

    def test_administrator_can_view_recommendations_read_only(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.admin_url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["read_only"])
        self.assertFalse(response.context["can_send"])
        self.assertContains(response, "Recommended Peer Zed")
        self.assertNotContains(response, "Send selected invitations")
        self.assertNotContains(response, 'name="candidate_ids"')

    # --- Administrator cannot act -------------------------------------------

    def test_administrator_cannot_send_requests(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(self.admin_url, {"candidate_id": self.peer.pk}).status_code, 405)
        self.assertEqual(self.client.post(self.committee_url, {"candidate_id": self.peer.pk}).status_code, 403)
        self.assertEqual(self.client.get(self.committee_url).status_code, 403)
        api = self.client.post(self.api_url, json.dumps({"candidate_id": self.peer.pk}), content_type="application/json")
        self.assertEqual(api.status_code, 403)
        self.assert_nothing_sent()

    def test_committee_cannot_use_the_admin_page(self):
        self.client.force_login(self.committee)
        self.assertEqual(self.client.get(self.admin_url).status_code, 403)

    # --- Faculty and unlinked accounts: denied ------------------------------

    def test_faculty_cannot_view_any_recommendation_list(self):
        for label, user in self.denied_users().items():
            self.client.force_login(user)
            for url in (self.committee_url, self.admin_url):
                with self.subTest(user=label, url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 403)
                    self.assertTemplateUsed(response, "403.html")
                    self.assert_no_names(response)

    def test_faculty_cannot_send_requests_through_the_page(self):
        for label, user in self.denied_users().items():
            self.client.force_login(user)
            with self.subTest(user=label):
                response = self.client.post(self.committee_url, {"candidate_id": self.peer.pk})
                self.assertEqual(response.status_code, 403)
        self.assert_nothing_sent()

    def test_unrelated_faculty_cannot_use_the_api(self):
        for label in ("candidate", "other faculty", "unlinked faculty"):
            self.client.force_login(self.denied_users()[label])
            with self.subTest(user=label):
                post = self.client.post(self.api_url, json.dumps({"candidate_id": self.peer.pk}), content_type="application/json")
                self.assertEqual(post.status_code, 403)
                self.assert_no_names(post)
                self.assertEqual(self.client.get(self.api_url).status_code, 403)
        self.assert_nothing_sent()

    def test_other_assessments_ids_do_not_open_the_list(self):
        # Changing the id in the URL never reaches a list the user cannot see.
        self.client.force_login(self.unrelated)
        for assessment_id in (self.assessment.pk, self.assessment.pk + 1, 999999):
            for name in ("accounts:committee_coordinate_observer", "accounts:admin_observer_recommendations"):
                with self.subTest(name=name, assessment_id=assessment_id):
                    self.assertEqual(self.client.get(reverse(name, args=[assessment_id])).status_code, 403)

    # --- Signed out / deactivated -------------------------------------------

    def test_signed_out_visitor_is_sent_to_login(self):
        login = reverse("accounts:login")
        for url in (self.committee_url, self.admin_url):
            with self.subTest(url=url):
                self.assertRedirects(self.client.get(url), f"{login}?next={url}", fetch_redirect_response=False)
                self.assertRedirects(self.client.post(url, {"candidate_id": self.peer.pk}), f"{login}?next={url}",
                                     fetch_redirect_response=False)
        self.assert_nothing_sent()

    def test_deactivated_committee_account_loses_access(self):
        self.client.force_login(self.committee)
        self.committee.is_active = False
        self.committee.save()
        self.assertEqual(self.client.get(self.committee_url).status_code, 302)
        self.client.post(self.committee_url, {"candidate_id": self.peer.pk})
        self.assert_nothing_sent()
