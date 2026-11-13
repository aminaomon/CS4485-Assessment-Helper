"""Item 5: the committee overview and cycles page do not run extra queries per evaluation row."""
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts import roles
from evaluations.models import Assessment, EvaluationCycle
from evaluations.testing import WorkflowFixtures


class OverviewQueryCeilingTests(WorkflowFixtures, TestCase):
    # Rows below use a course without a department, so the observer-matching engine (which
    # re-checks eligibility once per course-linked sign-up) is not part of this ceiling.

    def add_rows(self, start, count):
        for index in range(start, start + count):
            person = self.make_faculty(f"Row Faculty {index}")
            self.make_user(f"row{index}", roles.FACULTY, person)
            cycle = EvaluationCycle.objects.create(faculty=person, semester=self.semester)
            self.teach(person, f"9{index:02d}")
            if index % 2:
                Assessment.objects.create(faculty=person, cycle=cycle, course=self.course,
                                          status=Assessment.Status.OBSERVATION_SCHEDULED)

    def count(self, url_name):
        self.client.force_login(self.committee)
        with CaptureQueriesContext(connection) as queries:
            response = self.client.get(reverse(url_name), {"semester": self.semester.pk})
        self.assertEqual(response.status_code, 200)
        return len(queries)

    def test_query_count_does_not_grow_with_rows(self):
        self.add_rows(0, 2)
        baseline = {name: self.count(name) for name in ("accounts:committee_dashboard", "accounts:committee_cycles")}
        self.add_rows(2, 6)
        for name, queries in baseline.items():
            with self.subTest(page=name):
                self.assertEqual(self.count(name), queries)
        self.assertLessEqual(baseline["accounts:committee_dashboard"], 40)
