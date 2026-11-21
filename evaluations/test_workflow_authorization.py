from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.test import Client, TestCase
from django.urls import reverse

from accounts import roles
from observations.models import ObserverRequest
from observations.services import create_observer_request

from .models import Assessment
from .services import change_assessment_status, enroll
from .testing import WorkflowFixtures


class WorkflowEndpointTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.enroll_url = reverse("evaluations:enroll")
        self.eligibility_url = reverse("evaluations:eligibility")

    def post(self, url, data, actor=None):
        if actor is not None:
            self.client.force_login(actor)
        return self.client.post(url, data=data, content_type="application/json")

    def enrollment_data(self, **changes):
        data = {"course_id": self.course.pk, "preferred_date": self.preferred_date.isoformat()}
        data.update(changes)
        return data

    def assessment(self, ready=False):
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        if ready:
            return change_assessment_status(self.committee, assessment, "candidates_ready")
        return assessment

    def request_observer(self):
        assessment = self.assessment(ready=True)
        row = create_observer_request(self.owner, assessment, self.jordan.pk, at=self.now)
        return assessment, row

    def test_owner_can_enroll_edit_and_read_saved_status(self):
        response = self.post(self.enroll_url, self.enrollment_data(), self.owner)
        self.assertEqual(response.status_code, 201)
        assessment_id = response.json()["id"]
        response = self.post(self.enroll_url, self.enrollment_data(
            assessment_id=assessment_id, preferred_date=self.alternate_date.isoformat(),
        ))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["id"], assessment_id)
        url = reverse("evaluations:status", args=[assessment_id])
        self.assertEqual(self.client.get(url).json()["preferred_date"], self.alternate_date.isoformat())
        self.assertEqual(Assessment.objects.count(), 1)

    def test_duplicate_api_create_returns_a_useful_error(self):
        self.post(self.enroll_url, self.enrollment_data(), self.owner)
        response = self.post(self.enroll_url, self.enrollment_data())
        self.assertEqual(response.status_code, 400)
        self.assertIn("already exists", response.json()["error"])
        self.assertEqual(Assessment.objects.count(), 1)

    def test_identical_api_edit_is_rejected(self):
        assessment = self.assessment()
        response = self.post(self.enroll_url, self.enrollment_data(assessment_id=assessment.pk), self.owner)
        self.assertEqual(response.status_code, 400)
        self.assertIn("already saved", response.json()["error"])
        self.assertEqual(Assessment.objects.count(), 1)

    def test_authenticated_wrong_roles_and_unlinked_faculty_cannot_enroll(self):
        for actor in (self.committee, self.admin, self.unlinked):
            with self.subTest(actor=actor):
                self.assertEqual(self.post(self.enroll_url, self.enrollment_data(), actor).status_code, 403)
                self.assertEqual(self.client.get(self.eligibility_url).status_code, 403)
        self.assertFalse(Assessment.objects.exists())

    def test_forged_faculty_id_does_not_change_the_observee(self):
        response = self.post(self.enroll_url, self.enrollment_data(faculty_id=self.jordan.pk), self.owner)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Assessment.objects.get().faculty_id, self.taylor.pk)

    def test_other_faculty_cannot_edit_by_id_even_without_a_cycle(self):
        assessment = self.assessment()
        response = self.post(self.enroll_url, self.enrollment_data(
            assessment_id=assessment.pk,
        ), self.observer)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(assessment.preferred_date, self.preferred_date)

    def test_expired_deadline_blocks_direct_api_and_cannot_be_forged(self):
        self.semester.signup_deadline = self.now - timedelta(days=1)
        self.semester.save()
        response = self.post(self.enroll_url, self.enrollment_data(at="2000-01-01"), self.owner)
        self.assertEqual(response.status_code, 400)
        self.assertIn("deadline", response.json()["error"])
        self.assertFalse(self.client.get(self.eligibility_url).json()["allowed"])
        self.assertFalse(Assessment.objects.exists())

    def test_malformed_json_and_invalid_dates_are_bad_requests(self):
        self.client.force_login(self.owner)
        for data in ("{", "[]", "null", "1", b"\xff"):
            with self.subTest(data=data):
                response = self.client.post(self.enroll_url, data=data, content_type="application/json")
                self.assertEqual(response.status_code, 400)
        for value in (None, "1", {}, [None], True, "2026-02-30"):
            with self.subTest(value=value):
                self.assertEqual(self.post(self.enroll_url, self.enrollment_data(preferred_date=value)).status_code, 400)
        self.assertFalse(Assessment.objects.exists())

    def test_legacy_section_selection_is_rejected(self):
        response = self.post(self.enroll_url, self.enrollment_data(section_ids=[self.assignment.section_id]), self.owner)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Assessment.objects.exists())

    def test_only_committee_can_prepare_candidates_and_stale_browser_state_is_rejected(self):
        assessment = self.assessment()
        url = reverse("evaluations:status", args=[assessment.pk])
        data = {"status": "candidates_ready", "expected_status": "signed_up"}
        for actor in (self.owner, self.observer, self.unrelated, self.admin, self.unlinked):
            with self.subTest(actor=actor):
                self.assertEqual(self.post(url, data, actor).status_code, 403)
        self.assertEqual(self.post(url, data, self.committee).status_code, 200)
        response = self.post(url, {"status": "needs_ac", "expected_status": "signed_up"})
        self.assertEqual(response.status_code, 409)
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, "candidates_ready")

    def test_browser_cannot_set_request_related_or_future_states(self):
        assessment = self.assessment()
        url = reverse("evaluations:status", args=[assessment.pk])
        for status in ("requested", "observer_assigned", "complete", "overdue", []):
            with self.subTest(status=status):
                self.assertEqual(self.post(url, {"status": status, "expected_status": "signed_up"}, self.committee).status_code, 409)
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, "signed_up")

    def test_status_updates_require_expected_state(self):
        assessment = self.assessment()
        url = reverse("evaluations:status", args=[assessment.pk])
        self.assertEqual(self.post(url, {"status": "cancelled"}, self.owner).status_code, 400)

    def test_owner_can_cancel_signed_up_assessment(self):
        assessment = self.assessment()
        url = reverse("evaluations:status", args=[assessment.pk])
        response = self.post(url, {"status": "cancelled", "expected_status": "signed_up"}, self.owner)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "cancelled")

    def test_request_creation_and_only_requested_observer_can_accept(self):
        assessment = self.assessment(ready=True)
        url = reverse("evaluations:observer_requests", args=[assessment.pk])
        for actor in (self.observer, self.unrelated, self.committee, self.admin, self.unlinked):
            with self.subTest(actor=actor):
                self.assertEqual(self.post(url, {"candidate_id": self.jordan.pk}, actor).status_code, 403)
        created = self.post(url, {"candidate_id": self.jordan.pk}, self.owner)
        self.assertEqual(created.status_code, 201)
        row = ObserverRequest.objects.get(pk=created.json()["id"])
        self.assertEqual(row.created_by_id, self.owner.pk)
        detail = reverse("evaluations:observer_request", args=[row.pk])
        for actor in (self.owner, self.unrelated, self.committee, self.admin, self.unlinked):
            with self.subTest(actor=actor):
                self.assertEqual(self.post(detail, {"status": "accepted"}, actor).status_code, 403)
        accepted = self.post(detail, {"status": "accepted"}, self.observer)
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json()["status"], "accepted")
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, "observation_scheduled")

    def test_committee_without_faculty_link_can_cancel_a_pending_request(self):
        assessment, row = self.request_observer()
        response = self.post(reverse("evaluations:observer_request", args=[row.pk]), {"status": "cancelled"}, self.committee)
        self.assertEqual(response.status_code, 200)
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, "candidates_ready")

    def test_request_relations_and_expiry_cannot_be_changed_through_browser(self):
        _, row = self.request_observer()
        url = reverse("evaluations:observer_request", args=[row.pk])
        response = self.post(url, {"status": "accepted", "candidate_id": self.other.pk}, self.observer)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.post(url, {"status": "expired"}, self.committee).status_code, 403)
        row.refresh_from_db()
        self.assertEqual(row.status, "pending")
        self.assertEqual(row.candidate_id, self.jordan.pk)

    def test_request_read_access_follows_active_relationship_and_redacts_declines(self):
        assessment, row = self.request_observer()
        detail = reverse("evaluations:observer_request", args=[row.pk])
        status = reverse("evaluations:status", args=[assessment.pk])
        history = reverse("evaluations:observer_requests", args=[assessment.pk])
        for actor in (self.owner, self.observer, self.committee, self.admin):
            self.client.force_login(actor)
            self.assertEqual(self.client.get(detail).status_code, 200)
            self.assertEqual(self.client.get(status).status_code, 200)
            self.assertEqual(self.client.get(history).status_code, 200)
        self.client.force_login(self.unrelated)
        for url in (detail, status, history):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.post(detail, {"status": "declined"}, self.observer).status_code, 200)
        for url in (detail, status, history):
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.owner)
        for payload in (self.client.get(detail).json(), self.client.get(history).json()["requests"][0]):
            self.assertIsNone(payload["candidate_id"])
            self.assertIsNone(payload["candidate_name"])

    def test_faculty_link_without_faculty_role_cannot_answer_through_api(self):
        _, row = self.request_observer()
        self.observer.groups.set([Group.objects.get(name=roles.ADMINISTRATOR)])
        response = self.post(reverse("evaluations:observer_request", args=[row.pk]), {"status": "accepted"}, self.observer)
        self.assertEqual(response.status_code, 403)

    def test_anonymous_requests_redirect_to_login(self):
        assessment, row = self.request_observer()
        urls = (self.enroll_url, self.eligibility_url, reverse("evaluations:status", args=[assessment.pk]),
                reverse("evaluations:observer_requests", args=[assessment.pk]), reverse("evaluations:observer_request", args=[row.pk]))
        for url in urls:
            for method in (self.client.get, self.client.post):
                with self.subTest(url=url, method=method):
                    self.assertRedirects(method(url), f'{reverse("accounts:login")}?next={url}', fetch_redirect_response=False)

    def test_csrf_protection_is_preserved(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.owner)
        response = client.post(self.enroll_url, data=self.enrollment_data(), content_type="application/json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Assessment.objects.exists())

    def test_form_rejects_forged_foreign_assessment_id(self):
        assessment = self.assessment()
        # Both users have eligible cycles; an ID cannot transfer ownership.
        self.cycle.__class__.objects.create(faculty=self.jordan, semester=self.semester)
        self.client.force_login(self.observer)
        response = self.client.post(reverse("accounts:faculty_evaluation_signup"), {
            "assessment_id": assessment.pk, "course": self.course.pk, "preferred_date": self.preferred_date.isoformat(),
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(assessment.preferred_date, self.preferred_date)
