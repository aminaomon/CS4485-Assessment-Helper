"""QA M8: a committee member who is also faculty can't act on, or read the committee record of, their own evaluation."""
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from accounts import roles
from accounts.models import CommitteeAlert
from evaluations.authorization import WorkflowDenied
from evaluations.models import Assessment, EvaluationCycle, SurveyResponse
from evaluations.services import change_assessment_status

from .invitations import choose_confirmed_observer, invite_candidates, release_observer, respond_to_offer
from .test_coordinate_observer import CoordinateFixtures


class OwnEvaluationTests(CoordinateFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.owner.groups.add(Group.objects.get_or_create(name=roles.ASSESSMENT_COMMITTEE)[0])  # Taylor: faculty + committee
        self.client.force_login(self.owner)

    def test_committee_record_coordinate_and_cycle_edit_of_own_evaluation_are_refused(self):
        for url in (reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]),
                    reverse("accounts:committee_coordinate_observer", args=[self.assessment.pk]),
                    reverse("accounts:committee_cycle_edit", args=[self.cycle.pk])):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        # Another faculty member's record stays available to the same account.
        other = Assessment.objects.get(faculty=self.jordan)
        self.assertEqual(self.client.get(reverse("accounts:committee_assessment_detail", args=[other.pk])).status_code, 200)

    def test_cannot_change_status_of_own_evaluation(self):
        with self.assertRaises(WorkflowDenied):
            change_assessment_status(self.owner, Assessment.objects.get(pk=self.assessment.pk), "needs_ac")

    def test_cannot_release_own_observer(self):
        offer = invite_candidates(self.committee, self.assessment, [self.jordan.pk])[0]
        respond_to_offer(self.observer, offer, "accepted", "0")
        choose_confirmed_observer(self.owner, offer)
        with self.assertRaisesMessage(WorkflowDenied, "your own evaluation"):
            release_observer(self.owner, Assessment.objects.get(pk=self.assessment.pk))

    def test_cannot_resolve_own_alert_and_the_inbox_says_why(self):
        alert = CommitteeAlert.objects.create(submitted_by=self.owner, faculty=self.taylor, category="other", subject="Mine", message="About me")
        self.assertContains(self.client.get(reverse("accounts:committee_alerts")), "another committee member will respond")
        self.assertEqual(self.client.post(reverse("accounts:committee_alert_resolve", args=[alert.pk]), {"action": "resolve"}).status_code, 403)
        self.assertEqual(CommitteeAlert.objects.get(pk=alert.pk).status, "open")
        # An alert from someone else about Taylor's evaluation is also off limits.
        about = CommitteeAlert.objects.create(submitted_by=self.observer, faculty=self.jordan, assessment=self.assessment,
                                              category="scheduling", subject="About Taylor", message="Observer issue")
        self.assertEqual(self.client.post(reverse("accounts:committee_alert_resolve", args=[about.pk]), {"action": "resolve"}).status_code, 403)

    def test_cannot_read_survey_responses_about_own_evaluation(self):
        response = SurveyResponse.objects.create(submitted_by=self.observer, faculty=self.jordan, role="observee",
                                                 survey_key=f"observee-{self.cycle.pk}", answers={})
        self.assertEqual(self.client.get(reverse("accounts:committee_survey_response", args=[response.pk])).status_code, 403)

    def test_cycles_list_shows_own_row_without_actions(self):
        page = self.client.get(reverse("accounts:committee_cycles"), {"semester": self.semester.pk}).content.decode()
        self.assertIn("Your own evaluation · another committee member handles it", page)
        self.assertNotIn(reverse("accounts:committee_coordinate_observer", args=[self.assessment.pk]), page)

    def test_cannot_create_a_cycle_for_yourself(self):
        from datetime import timedelta
        from courses.models import Semester
        later = Semester.objects.create(code="Next term", starts_on=self.semester.ends_on + timedelta(days=1),
                                        ends_on=self.semester.ends_on + timedelta(days=100))
        response = self.client.post(reverse("accounts:committee_cycle_create"), {
            "faculty": self.taylor.pk, "semester": later.pk, "due_date": "", "status": "due"})
        self.assertFalse(EvaluationCycle.objects.filter(semester=later).exists())
        self.assertContains(response, "onto your own faculty record")

    def test_plain_committee_member_keeps_full_rights(self):
        self.client.force_login(self.committee)
        self.assertEqual(self.client.get(reverse("accounts:committee_assessment_detail", args=[self.assessment.pk])).status_code, 200)
        change_assessment_status(self.committee, Assessment.objects.get(pk=self.assessment.pk), "needs_ac")
