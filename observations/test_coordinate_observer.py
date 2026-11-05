from django.test import TestCase
from django.urls import reverse

from courses.models import Course, Section, TeachingAssignment
from evaluations.models import Assessment
from evaluations.services import change_assessment_status, enroll
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty

from .models import ObserverRequest

OPTIONS = [{"date": "2026-12-01", "time": "10:00 AM", "location": "ECSS 2.410"},
           {"date": "2026-12-03", "time": "10:00 AM", "location": "ECSS 2.410"},
           {"date": "2026-12-08", "time": "10:00 AM", "location": "ECSS 2.410"}]


class CoordinateObserverTests(WorkflowFixtures, TestCase):
    def setUp(self):
        Faculty.objects.update(school="ECS")
        Course.objects.filter(pk=self.course.pk).update(course_level=3, school="ECS")
        self.peers = []
        for index in range(5):
            person = Faculty.objects.create(display_name=f"Peer {index}", department="Computer Science", school="ECS")
            section = Section.objects.create(course=self.course, semester=self.semester, number=f"5{index}")
            TeachingAssignment.objects.create(faculty=person, section=section)
            self.peers.append(person)
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        Assessment.objects.filter(pk=assessment.pk).update(availability_options=OPTIONS)
        self.assessment = change_assessment_status(self.committee, Assessment.objects.get(pk=assessment.pk), "candidates_ready")

    def test_committee_sees_eligible_observers_and_sends_request(self):
        self.client.force_login(self.committee)
        url = reverse("accounts:committee_coordinate_observer", args=[self.assessment.pk])
        response = self.client.get(url)
        self.assertGreaterEqual(len(response.context["eligible"]), 5)
        self.assertNotIn(self.taylor, response.context["eligible"])
        self.client.post(url, {"candidate_id": self.jordan.pk})
        self.assertEqual(Assessment.objects.get(pk=self.assessment.pk).status, "requested")
        self.assertEqual(ObserverRequest.objects.get().created_by, self.committee)

    def test_observer_sees_three_times_and_accepts_one(self):
        self.client.force_login(self.committee)
        self.client.post(reverse("accounts:committee_coordinate_observer", args=[self.assessment.pk]), {"candidate_id": self.jordan.pk})
        self.client.force_login(self.observer)
        page = self.client.get(reverse("accounts:faculty_observation_requests")).content.decode()
        for option in OPTIONS:
            self.assertIn(option["date"], page)
        row = ObserverRequest.objects.get()
        self.client.post(reverse("accounts:faculty_observation_request_action", args=[row.pk]), {"status": "accepted", "option": "1"})
        row.refresh_from_db()
        self.assertEqual((row.status, row.selected_option), ("accepted", OPTIONS[1]))
