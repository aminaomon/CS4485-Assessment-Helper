from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import connection, connections
from django.test import TransactionTestCase, skipUnlessDBFeature

from observations.models import ObserverRequest
from observations.services import ObserverRequestError, create_observer_request, update_observer_request

from .models import Assessment
from .services import EnrollmentError, change_assessment_status, enroll
from .testing import WorkflowFixtures


@skipUnlessDBFeature("has_select_for_update")
class WorkflowConcurrencyTests(WorkflowFixtures, TransactionTestCase):
    def setUp(self):
        self.setUpTestData()

    def race(self, action):
        barrier = Barrier(2)

        def worker(index):
            try:
                # Bound lock waits so a locking regression fails promptly.
                if connection.vendor == "postgresql":
                    with connection.cursor() as cursor:
                        cursor.execute("SET lock_timeout = '5s'")
                        cursor.execute("SET statement_timeout = '10s'")
                barrier.wait(timeout=10)
                return action(index)
            except (EnrollmentError, ObserverRequestError) as exc:
                return type(exc).__name__
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(worker, index) for index in range(2)]
            return [future.result(timeout=20) for future in futures]

    def test_concurrent_enrollment_creates_exactly_one_assessment(self):
        def action(index):
            user = get_user_model().objects.get(pk=self.owner.pk)
            enroll(user, self.course.pk, [self.assignment.section_id], at=self.now)
            return "created"
        results = self.race(action)
        self.assertCountEqual(results, ["created", "EnrollmentError"])
        self.assertEqual(Assessment.objects.count(), 1)
        self.assertEqual(Assessment.teaching_assignments.through.objects.count(), 1)

    def test_concurrent_request_creation_creates_exactly_one_active_request(self):
        assessment = enroll(self.owner, self.course.pk, [self.assignment.section_id], at=self.now)
        assessment = change_assessment_status(self.committee, assessment, "candidates_ready")

        def action(index):
            user = get_user_model().objects.get(pk=self.owner.pk)
            current = Assessment.objects.get(pk=assessment.pk)
            create_observer_request(user, current, self.jordan.pk if index == 0 else self.other.pk, at=self.now)
            return "created"
        self.assertCountEqual(self.race(action), ["created", "ObserverRequestError"])
        self.assertEqual(ObserverRequest.objects.count(), 1)
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, "requested")

    def test_racing_responses_commit_only_one_terminal_result(self):
        assessment = enroll(self.owner, self.course.pk, [self.assignment.section_id], at=self.now)
        assessment = change_assessment_status(self.committee, assessment, "candidates_ready")
        row = create_observer_request(self.owner, assessment, self.jordan.pk, at=self.now)

        def action(index):
            user = get_user_model().objects.get(pk=self.observer.pk)
            current = ObserverRequest.objects.get(pk=row.pk)
            update_observer_request(user, current, "accepted" if index == 0 else "declined", at=self.now)
            return "answered"
        self.assertCountEqual(self.race(action), ["answered", "ObserverRequestError"])
        row.refresh_from_db()
        assessment.refresh_from_db()
        expected = "observer_assigned" if row.status == "accepted" else "candidates_ready"
        self.assertEqual(assessment.status, expected)
