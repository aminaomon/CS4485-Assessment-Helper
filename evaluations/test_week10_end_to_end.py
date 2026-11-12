"""Cross-role acceptance of the persisted MVP, using fictional local records."""

from datetime import time

from django.test import TestCase
from django.urls import reverse

from courses.models import SectionMeeting
from observations.models import ObserverOffer, ObserverRequest

from .models import Assessment, EvaluationCycle, EvaluationTemplate, ObservationReport, SurveyResponse
from .services import enroll
from .testing import WorkflowFixtures


class Week10EndToEndTests(WorkflowFixtures, TestCase):
    def test_invitation_through_signatures_and_both_surveys_survives_new_sessions(self):
        self.course.department = "Computer Science"
        self.course.save(update_fields=["department"])
        for assignment in (self.assignment, self.second):
            SectionMeeting.objects.filter(section=assignment.section).update(
                start_time=time(10), end_time=time(11), timezone="America/Chicago",
            )
        SectionMeeting.objects.filter(section=self.jordans.section).update(
            start_time=time(8), end_time=time(9), timezone="America/Chicago",
        )
        EvaluationTemplate.objects.create(
            semester=self.semester, criteria=["Preparation", "Discussion"], maximum_rating=4,
        )
        observer_cycle = EvaluationCycle.objects.create(faculty=self.jordan, semester=self.semester)
        enroll(self.observer, self.course.pk, self.preferred_date, at=self.now)

        self.client.force_login(self.owner)
        signup = self.client.post(reverse("accounts:faculty_evaluation_signup"), {
            "course": str(self.course.pk), "preferred_date": self.preferred_date.isoformat(),
        })
        self.assertEqual(signup.status_code, 200)
        assessment = Assessment.objects.get(cycle=self.cycle)
        self.assertEqual(len(assessment.availability_options), 1)

        self.client.force_login(self.committee)
        transition = reverse("accounts:committee_transition", args=[assessment.pk])
        self.assertEqual(self.client.post(transition, {
            "status": "candidates_ready", "expected_status": "signed_up",
        }).status_code, 302)
        coordinate = reverse("accounts:committee_coordinate_observer", args=[assessment.pk])
        self.assertContains(self.client.get(coordinate), self.jordan.display_name)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reverse("accounts:faculty_invite_observers"), {
            "candidate_ids": [self.jordan.pk],
        }).status_code, 302)
        offer = ObserverOffer.objects.get(assessment=assessment)

        self.client.force_login(self.observer)
        self.assertEqual(self.client.post(reverse("accounts:faculty_offer_response", args=[offer.pk]), {
            "response": "accepted", "option_index": "0",
        }).status_code, 302)
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reverse("accounts:faculty_select_observer", args=[offer.pk])).status_code, 302)
        invitation = ObserverRequest.objects.get(assessment=assessment, status="accepted")
        self.assertEqual(invitation.selected_option, assessment.availability_options[0])
        offer.refresh_from_db()
        self.assertEqual(offer.status, "selected")

        self.client.force_login(self.committee)
        self.client.post(transition, {"status": "observation_scheduled", "expected_status": "observer_assigned"})
        edited = self.client.post(reverse("accounts:committee_template", args=[self.semester.pk]), {
            "criteria_lines": "Replacement criterion", "maximum_rating": "10",
        })
        self.assertEqual(edited.status_code, 302)
        template = EvaluationTemplate.objects.get(semester=self.semester)
        self.assertEqual((template.criteria, template.maximum_rating), (["Replacement criterion"], 10))
        self.client.force_login(self.observer)
        report_url = reverse("accounts:observer_report", args=[assessment.pk])
        page = self.client.get(report_url)
        self.assertContains(page, "Discussion")
        self.assertNotContains(page, "Replacement criterion")
        self.assertEqual(self.client.post(report_url, {
            "rating_0": "4", "rating_1": "3", "comments": "Students explained their reasoning clearly.",
            "signature": self.jordan.display_name, "sign": "on",
        }).status_code, 302)

        self.client.logout()
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(reverse("accounts:evaluation_form"), {
            "strengths": "Clear discussion", "growth": "Allow more practice time",
            "additional": "Use a worked example next time", "action": "submit",
        }).status_code, 302)
        self.assertEqual(self.client.post(reverse("accounts:evaluation_review"), {
            "signature": self.taylor.display_name, "acknowledge": "on",
        }).status_code, 302)
        assessment.refresh_from_db()
        self.cycle.refresh_from_db()
        self.taylor.refresh_from_db()
        report = ObservationReport.objects.get(assessment=assessment)
        self.assertEqual((assessment.status, self.cycle.status), ("complete", "complete"))
        self.assertEqual(report.ratings, {"Preparation": 4, "Discussion": 3})
        self.assertEqual((report.observer_signature, report.observee_signature), (
            self.jordan.display_name, self.taylor.display_name,
        ))
        self.assertIsNotNone(report.observer_signed_at)
        self.assertEqual(report.observee_signed_at, assessment.acknowledged_at)
        self.assertIsNotNone(self.taylor.last_completed_evaluation)

        answers = {
            "signup_ease": "4", "navigation_ease": "5", "document_access": "Yes",
            "notifications": "4", "forms_ease": "4", "status_tracking": "Yes",
            "technical_issues": "No", "satisfaction": "5", "worked_well": "The status was clear.",
        }
        for user, route, key, role in (
            (self.owner, "accounts:faculty_my_evaluations", f"observee-{self.cycle.pk}", "observee"),
            (self.observer, "accounts:faculty_my_observations", f"observer-{invitation.pk}", "observer"),
        ):
            self.client.logout()
            self.client.force_login(user)
            payload = {**answers, "survey_key": key}
            self.assertEqual(self.client.post(reverse(route), payload).status_code, 302)
            self.client.logout()
            self.client.force_login(user)
            self.assertContains(self.client.get(reverse(route)), "Survey Completed")
            self.client.post(reverse(route), payload)
            survey = SurveyResponse.objects.get(submitted_by=user, survey_key=key)
            self.assertEqual((survey.role, survey.answers["worked_well"]), (role, answers["worked_well"]))
        self.assertEqual(SurveyResponse.objects.count(), 2)
        observer_cycle.refresh_from_db()
        self.assertEqual(observer_cycle.status, "due")
