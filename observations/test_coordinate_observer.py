"""Regression tests for the sponsor-required observer coordination workflow."""
from datetime import time, timedelta
from django.test import TestCase
from django.urls import reverse

from courses.models import Course, Section, SectionMeeting, Semester, TeachingAssignment
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import change_assessment_status, enroll
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty

from .invitations import InvitationError, choose_confirmed_observer, invite_candidates, respond_to_offer
from .matching import strict_recommendations
from .models import ObserverOffer, ObserverRequest


class CoordinateFixtures(WorkflowFixtures):
    """Taylor's evaluation in candidates_ready with Jordan and five same-course peers as the observer pool."""

    def setUp(self):
        Course.objects.filter(pk=self.course.pk).update(
            course_level=3, school="ECS", department="Computer Science",
        )
        self.course.refresh_from_db()
        self.options = [
            {"date": (self.preferred_date + timedelta(days=7 * index)).isoformat(),
             "time": "10:00 AM–11:00 AM", "location": "ECSS 2.410"}
            for index in range(3)
        ]
        self.peers = []
        for index in range(5):
            person = Faculty.objects.create(
                display_name=f"Peer {index}", department="Computer Science", school="ECS",
                rank="Assistant Professor",
            )
            section = Section.objects.create(course=self.course, semester=self.semester, number=f"5{index}")
            TeachingAssignment.objects.create(faculty=person, section=section)
            self.make_user(f"peer{index}", "Faculty", person)
            SectionMeeting.objects.create(
                section=section, weekday=self.preferred_date.strftime("%A").lower(),
                start_time=time(8), end_time=time(9), timezone="America/Chicago",
            )
            self.peers.append(person)
        for faculty in [self.jordan, *self.peers]:
            cycle = EvaluationCycle.objects.create(faculty=faculty, semester=self.semester)
            Assessment.objects.create(
                faculty=faculty, cycle=cycle, course=self.course,
                preferred_date=self.preferred_date, availability_options=self.options,
            )
            SectionMeeting.objects.filter(
                section__teaching_assignments__faculty=faculty, section__semester=self.semester,
            ).update(start_time=time(8), end_time=time(9), timezone="America/Chicago")
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        Assessment.objects.filter(pk=assessment.pk).update(availability_options=self.options)
        self.assessment = change_assessment_status(
            self.committee, Assessment.objects.get(pk=assessment.pk), "candidates_ready",
        )
        self.url = reverse("accounts:committee_coordinate_observer", args=[self.assessment.pk])


class CoordinateObserverTests(CoordinateFixtures, TestCase):

    def test_committee_lists_up_to_five_verified_matches_and_sends_multiple_offers(self):
        self.client.force_login(self.committee)
        response = self.client.get(self.url)
        self.assertEqual((len(response.context["eligible"]), response.context["eligible_count"]), (5, 6))
        self.assertNotIn(self.taylor, response.context["eligible"])
        response = self.client.post(self.url, {"candidate_ids": [str(self.jordan.pk), str(self.peers[0].pk)]})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(ObserverOffer.objects.count(), 2)
        self.assertEqual(ObserverRequest.objects.count(), 0)
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "candidates_ready")

    def test_confirm_and_select_one_observer_closes_others(self):
        offers = invite_candidates(self.committee, self.assessment, [self.jordan.pk, self.peers[0].pk])
        response = self.client.force_login(self.observer)
        page = self.client.get(reverse("accounts:faculty_observation_requests")).content.decode()
        for option in self.options:
            self.assertIn(option["date"], page)
        self.client.post(reverse("accounts:faculty_offer_response", args=[offers[0].pk]), {
            "response": "accepted", "option_index": "1",
        })
        offers[0].refresh_from_db()
        self.assertEqual(offers[0].selected_option, self.options[1])
        self.client.force_login(self.owner)
        self.client.post(reverse("accounts:faculty_select_observer", args=[offers[0].pk]))
        self.assessment.refresh_from_db()
        self.assertEqual(self.assessment.status, "observation_scheduled")
        self.assertEqual(ObserverRequest.objects.get(assessment=self.assessment).candidate, self.jordan)
        self.assertEqual(ObserverRequest.objects.get().selected_option, self.options[1])
        offers[0].refresh_from_db()
        offers[1].refresh_from_db()
        self.assertEqual((offers[0].status, offers[1].status), ("selected", "withdrawn"))

    def test_availability_department_and_course_level_are_enforced(self):
        good, wrong_department, wrong_level, busy, unknown = self.peers
        Faculty.objects.filter(pk=wrong_department.pk).update(department="Mathematics")
        TeachingAssignment.objects.filter(faculty=wrong_level).delete()
        other = Course.objects.create(
            subject_prefix="CS", course_number="6300", title="Advanced", course_level=6,
            school="ECS", department="Computer Science",
        )
        section = Section.objects.create(course=other, semester=self.semester, number="61")
        TeachingAssignment.objects.create(faculty=wrong_level, section=section)
        SectionMeeting.objects.create(section=section, weekday=self.preferred_date.strftime("%A").lower(),
                                      start_time=time(8), end_time=time(9), timezone="America/Chicago")
        SectionMeeting.objects.filter(section__teaching_assignments__faculty=busy).update(
            start_time=time(10), end_time=time(11))
        SectionMeeting.objects.filter(section__teaching_assignments__faculty=unknown).update(
            start_time=None, end_time=None)
        eligible, total = strict_recommendations(self.assessment)
        self.assertEqual({p.pk for p in eligible}, {self.jordan.pk, good.pk})
        self.assertEqual(total, 2)
        with self.assertRaises(InvitationError):
            invite_candidates(self.committee, self.assessment, [busy.pk])

    def test_fewer_than_five_alerts_and_does_not_pad(self):
        self.client.force_login(self.committee)
        pool = [self.jordan, *self.peers]
        for count in range(5):
            Faculty.objects.filter(pk__in=[p.pk for p in pool]).update(department="Computer Science")
            Faculty.objects.filter(pk__in=[p.pk for p in pool[count:]]).update(department="Mathematics")
            response = self.client.get(self.url)
            self.assertEqual(response.context["eligible_count"], count)
            self.assertEqual({p.pk for p in response.context["eligible"]}, {p.pk for p in pool[:count]})
            if count:
                self.assertContains(response, f"Only {count} eligible observer")
            else:
                self.assertContains(response, "No eligible observers were found")

    def test_observee_can_select_candidates_without_committee_sending_them(self):
        self.client.force_login(self.owner)
        url = reverse("accounts:faculty_invite_observers")
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choose your observers")
        self.assertContains(response, self.jordan.display_name)
        self.client.post(url, {"candidate_ids": [str(self.jordan.pk), str(self.peers[0].pk)]})
        self.assertEqual(set(ObserverOffer.objects.values_list("candidate_id", flat=True)),
                         {self.jordan.pk, self.peers[0].pk})
        self.client.force_login(self.unrelated)
        self.assertEqual(self.client.post(url, {"candidate_ids": [str(self.peers[1].pk)]}).status_code, 404)
        self.assertEqual(ObserverOffer.objects.count(), 2)

    def test_legacy_single_request_api_cannot_bypass_parallel_selection(self):
        from .services import ObserverRequestError, create_observer_request
        with self.assertRaises(ObserverRequestError) as error:
            create_observer_request(self.owner, self.assessment, self.jordan.pk)
        self.assertIn("multi-observer invitation workflow", str(error.exception))
        self.assertEqual(ObserverRequest.objects.count(), 0)
        self.assertEqual(self.assessment.observer_offers.count(), 0)

    def test_invitation_answers_are_authorized_and_cannot_choose_unconfirmed(self):
        offers = invite_candidates(self.committee, self.assessment, [self.jordan.pk, self.peers[0].pk])
        with self.assertRaises(InvitationError):
            choose_confirmed_observer(self.owner, offers[0])
        from evaluations.authorization import WorkflowDenied
        with self.assertRaises(WorkflowDenied):
            respond_to_offer(self.owner, offers[0], "accepted", "0")
        respond_to_offer(self.observer, offers[0], "accepted", "0")
        with self.assertRaises(WorkflowDenied):
            choose_confirmed_observer(self.unrelated, offers[0])
        request = choose_confirmed_observer(self.owner, offers[0])
        self.assertEqual(request.status, "accepted")
        with self.assertRaises(InvitationError):
            choose_confirmed_observer(self.owner, offers[0])
