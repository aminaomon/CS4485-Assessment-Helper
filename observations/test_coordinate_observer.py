from django.test import TestCase
from django.urls import reverse

from courses.models import Course, Section, TeachingAssignment
from evaluations.models import Assessment
from evaluations.services import change_assessment_status, enroll
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty

from datetime import timedelta

from courses.models import Semester

from .models import ObserverRequest
from .services import ObserverRequestError, create_observer_request, eligible_observers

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
            self.make_user(f"peer{index}", "Faculty", person)
            self.peers.append(person)
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        Assessment.objects.filter(pk=assessment.pk).update(availability_options=OPTIONS)
        self.assessment = change_assessment_status(self.committee, Assessment.objects.get(pk=assessment.pk), "candidates_ready")

    def test_committee_sees_eligible_observers_and_sends_request(self):
        self.client.force_login(self.committee)
        url = reverse("accounts:committee_coordinate_observer", args=[self.assessment.pk])
        response = self.client.get(url)
        self.assertEqual((len(response.context["eligible"]), response.context["eligible_count"]), (5, 6))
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

    def test_candidates_use_school_filter_and_all_rules(self):
        good, wrong_school, wrong_level, stale, declined = self.peers
        Faculty.objects.filter(pk=wrong_school.pk).update(school="Arts")
        Faculty.objects.filter(pk=self.jordan.pk).update(school="  ecs ")
        TeachingAssignment.objects.filter(faculty__in=[wrong_level, stale]).delete()
        other = Course.objects.create(subject_prefix="CS", course_number="6300", title="Grad", course_level=6, school="ECS")
        TeachingAssignment.objects.create(faculty=wrong_level, section=Section.objects.create(course=other, semester=self.semester, number="61"))
        old = Semester.objects.create(code="Old", starts_on=self.semester.starts_on - timedelta(days=1500), ends_on=self.semester.starts_on - timedelta(days=1400))
        TeachingAssignment.objects.create(faculty=stale, section=Section.objects.create(course=self.course, semester=old, number="71"))
        ObserverRequest.objects.create(assessment=self.assessment, candidate=declined, created_by=self.committee,
                                       status="declined", sent_at=self.now, expires_at=self.now)
        result = eligible_observers(self.assessment)
        self.assertEqual([p.pk for p in result], [self.jordan.pk, good.pk])
        self.assertTrue(result[0].evidence.startswith("Taught CS 3300"))
        with self.assertRaises(ObserverRequestError):
            create_observer_request(self.committee, self.assessment, wrong_school.pk)

    def test_fewer_than_five_warns_without_padding(self):
        self.client.force_login(self.committee)
        url = reverse("accounts:committee_coordinate_observer", args=[self.assessment.pk])
        pool = [self.jordan, *self.peers]
        for count in range(5):
            Faculty.objects.filter(pk__in=[p.pk for p in pool]).update(school="ECS")
            Faculty.objects.filter(pk__in=[p.pk for p in pool[count:]]).update(school="Arts")
            response = self.client.get(url)
            page = response.content.decode()
            self.assertEqual(response.context["eligible_count"], count)
            self.assertEqual({p.pk for p in response.context["eligible"]}, {p.pk for p in pool[:count]})
            if count:
                self.assertIn(f"Only {count} eligible observer", page)
            else:
                self.assertIn("No eligible observers were found", page)
                self.assertNotIn("Send observer request", page)
