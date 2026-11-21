from datetime import time, timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.dateformat import format as date_format

from courses.models import Section, SectionMeeting
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import change_assessment_status, enroll
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverRequest
from observations.services import create_observer_request, update_observer_request


class EvaluationUITests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.home = reverse("accounts:faculty_dashboard")
        self.inbox = reverse("accounts:faculty_observation_requests")
        self.signup = reverse("accounts:faculty_evaluation_signup")

    def enrollment(self):
        return enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)

    def invitation(self):
        assessment = self.enrollment()
        assessment = change_assessment_status(self.committee, assessment, "candidates_ready")
        return create_observer_request(self.owner, assessment, self.jordan.pk, at=self.now)

    @staticmethod
    def action(row):
        return reverse("accounts:faculty_observation_request_action", args=[row.pk])

    def test_home_reads_saved_enrollment_instead_of_showing_start_again(self):
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.home), "Start sign-up")
        self.enrollment()
        page = self.client.get(self.home)
        self.assertContains(page, "Sign-up complete")
        self.assertContains(page, "CS 3300")
        self.assertNotContains(page, "Start sign-up")
        self.assertNotContains(page, "section meeting times")

    def test_legacy_signup_does_not_claim_a_missing_preferred_day_was_saved(self):
        Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, course=self.course)
        self.client.force_login(self.owner)
        page = self.client.get(self.home)
        self.assertContains(page, "Add a preferred observation day")
        self.assertNotContains(page, "Your course and preferred day have been saved.")

    def test_status_and_observer_identity_follow_database_transitions(self):
        row = self.invitation()
        self.client.force_login(self.owner)
        page = self.client.get(self.home)
        self.assertContains(page, "Observer requested")
        self.assertNotContains(page, self.jordan.display_name)
        update_observer_request(self.observer, row, "accepted", at=self.now)
        page = self.client.get(self.home)
        self.assertContains(page, "Observation scheduled")
        self.assertContains(page, self.jordan.display_name)
        self.assertNotContains(page, "scheduling confirmation")

    def test_cycle_complete_remains_authoritative_when_an_assessment_exists(self):
        self.enrollment()
        self.cycle.status = EvaluationCycle.Status.COMPLETE
        self.cycle.save()
        self.client.force_login(self.owner)
        page = self.client.get(self.home)
        self.assertEqual(page.context["evaluation_summary"]["label"], "Complete")
        self.assertNotContains(page, "Start sign-up")

    def test_requests_page_keeps_own_evaluation_apart_from_invitations(self):
        assessment = self.enrollment()
        change_assessment_status(self.committee, assessment, "candidates_ready")
        self.client.force_login(self.owner)
        page = self.client.get(self.inbox).content.decode()
        self.assertLess(page.index("Your evaluation"), page.index("Requests to observe"))
        self.assertLess(page.index("Choose observers"), page.index("Requests to observe"))
        self.assertNotIn("Your recommended observers", page)
        self.assertNotIn("My confirmed observations", page)

    def test_confirmed_visit_is_one_short_row(self):
        row = self.invitation()
        update_observer_request(self.observer, row, "accepted", at=self.now)
        self.client.force_login(self.observer)
        page = self.client.get(self.inbox).content.decode()
        self.assertIn("Accepted invitations", page)
        self.assertNotIn("My confirmed observations", page)
        self.assertEqual(page.count('">My observations</a>'), 1)

    def test_home_and_inbox_use_real_empty_states(self):
        self.client.force_login(self.owner)
        for url in (self.home, self.inbox):
            page = self.client.get(url)
            self.assertNotContains(page, "Professor A")
            self.assertNotContains(page, "Riley Hart")
            self.assertNotContains(page, "Coming in Observer Matching sprint")
        self.assertContains(self.client.get(self.inbox), "No active observation invitations")

    def test_deadline_banner_uses_the_saved_timestamp(self):
        self.semester.signup_deadline = self.now + timedelta(days=9)
        self.semester.save()
        self.client.force_login(self.owner)
        page = self.client.get(self.home)
        expected = date_format(timezone.localtime(self.semester.signup_deadline), "F j, Y, g:i A T")
        self.assertContains(page, expected)
        self.semester.signup_deadline = self.now - timedelta(minutes=1)
        self.semester.save()
        self.assertContains(self.client.get(self.home), "Evaluation sign-up has closed")

    def test_calendar_previews_only_the_logged_in_faculty_meeting_data(self):
        Section.objects.filter(teaching_assignments__faculty=self.taylor).update(location="TEST-ROOM-42")
        SectionMeeting.objects.filter(section__teaching_assignments__faculty=self.taylor).update(
            start_time=time(14, 5), end_time=time(15, 20), timezone="America/Chicago",
        )
        Section.objects.filter(pk=self.jordans.section_id).update(location="PRIVATE-ROOM-99")
        self.client.force_login(self.owner)
        page = self.client.get(self.signup)
        meetings = page.context["signup_courses"][0]["meetings"][self.preferred_date.isoformat()]
        self.assertEqual(meetings, [{"time": "2:05 PM–3:20 PM", "location": "TEST-ROOM-42", "timezone": "America/Chicago"}])
        self.assertNotContains(page, "PRIVATE-ROOM-99")
        self.assertContains(page, "TEST-ROOM-42")

    def test_only_addressed_observer_sees_incoming_invitation(self):
        self.invitation()
        self.client.force_login(self.observer)
        page = self.client.get(self.inbox)
        self.assertContains(page, self.taylor.display_name)
        self.assertContains(page, "Review request")
        self.assertContains(page, 'value="accepted"')
        self.client.force_login(self.unrelated)
        for url in (self.inbox, self.home):
            page = self.client.get(url)
            self.assertNotContains(page, self.taylor.display_name)
            self.assertNotContains(page, 'value="accepted"')

    def test_observer_accept_form_persists_both_workflow_states(self):
        row = self.invitation()
        self.client.force_login(self.observer)
        response = self.client.post(self.action(row), {"status": "accepted"}, follow=True)
        self.assertContains(response, "Observer request accepted.")
        row.refresh_from_db()
        row.assessment.refresh_from_db()
        self.assertEqual(row.status, "accepted")
        self.assertEqual(row.assessment.status, "observation_scheduled")
        self.assertNotContains(response, 'value="declined"')

    def test_decline_form_revokes_details_and_redacts_owner_history(self):
        row = self.invitation()
        self.client.force_login(self.observer)
        response = self.client.post(self.action(row), {"status": "declined"}, follow=True)
        self.assertContains(response, "Observer request declined.")
        self.assertNotContains(response, self.taylor.display_name)
        self.client.force_login(self.owner)
        history = self.client.get(self.inbox)
        self.assertContains(history, "Declined")
        self.assertNotContains(history, self.jordan.display_name)
        self.assertIsNone(history.context["own_request_history"][0]["candidate_name"])

    def test_observee_can_cancel_their_own_pending_request(self):
        row = self.invitation()
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.inbox), "Cancel pending request")
        response = self.client.post(self.action(row), {"status": "cancelled"}, follow=True)
        self.assertContains(response, "Observer request cancelled.")
        row.refresh_from_db()
        row.assessment.refresh_from_db()
        self.assertEqual(row.status, "cancelled")
        self.assertEqual(row.assessment.status, "candidates_ready")

    def test_wrong_actor_cannot_answer_by_posting_a_guessed_id(self):
        row = self.invitation()
        for actor in (self.owner, self.unrelated, self.unlinked, self.committee, self.admin):
            self.client.force_login(actor)
            with self.subTest(actor=actor):
                self.assertEqual(self.client.post(self.action(row), {"status": "accepted"}).status_code, 403)
        row.refresh_from_db()
        self.assertEqual(row.status, "pending")

    def test_expired_invitation_disables_accept_and_server_rejects_forged_post(self):
        row = self.invitation()
        ObserverRequest.objects.filter(pk=row.pk).update(expires_at=self.now - timedelta(minutes=1))
        self.client.force_login(self.observer)
        page = self.client.get(self.inbox)
        self.assertFalse(page.context["incoming_requests"][0]["can_accept"])
        response = self.client.post(self.action(row), {"status": "accepted"}, follow=True)
        self.assertContains(response, "response deadline")
        row.refresh_from_db()
        self.assertEqual(row.status, "pending")

    def test_terminal_request_cannot_be_reanswered(self):
        row = self.invitation()
        update_observer_request(self.observer, row, "accepted", at=self.now)
        self.client.force_login(self.observer)
        self.client.post(self.action(row), {"status": "declined"})
        row.refresh_from_db()
        self.assertEqual(row.status, "accepted")

    def test_browser_cannot_change_request_relationships(self):
        row = self.invitation()
        self.client.force_login(self.observer)
        response = self.client.post(self.action(row), {"status": "accepted", "candidate_id": self.other.pk})
        self.assertEqual(response.status_code, 400)
        row.refresh_from_db()
        self.assertEqual(row.candidate_id, self.jordan.pk)
        self.assertEqual(row.status, "pending")

    def test_response_requires_post_csrf_and_login(self):
        row = self.invitation()
        self.client.force_login(self.observer)
        self.assertEqual(self.client.get(self.action(row)).status_code, 405)
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.observer)
        self.assertEqual(protected.post(self.action(row), {"status": "accepted"}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(self.action(row), {"status": "accepted"}).status_code, 302)
        row.refresh_from_db()
        self.assertEqual(row.status, "pending")
