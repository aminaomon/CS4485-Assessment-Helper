"""The committee overview, cycles and reports pages stay flat as faculty are added, and page the table."""
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts import roles
from courses.models import Course
from evaluations.models import Assessment, EvaluationCycle
from evaluations.testing import WorkflowFixtures
from observations.matching import strict_recommendations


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
        # The overview always runs a few extra constant queries for the
        # eligibility audit (ObserverOffer) and observee survey-completion
        # rate. Those do not grow as faculty rows are added; the assertion
        # above already checks that the count stays flat.
        self.assertLessEqual(baseline["accounts:committee_dashboard"], 45)

    def test_matching_queries_stay_flat_when_courses_have_departments(self):
        course = Course.objects.create(
            subject_prefix="CS", course_number="4485", title="Department Course", course_level=4,
            department="Computer Science", school="ECS",
        )
        self.add_rows(0, 2)
        # Point the new sign-ups at a course the matcher will actually score.
        Assessment.objects.filter(faculty__display_name__startswith="Row Faculty").update(course=course)
        for index in range(2):
            person = EvaluationCycle.objects.get(faculty__display_name=f"Row Faculty {index}").faculty
            self.teach(person, f"7{index:02d}", course=course)
        baseline = self.count("accounts:committee_dashboard")
        report_baseline = self.count("accounts:committee_reports")
        self.add_rows(2, 6)
        Assessment.objects.filter(faculty__display_name__startswith="Row Faculty", course=self.course).update(course=course)
        for index in range(2, 8):
            self.teach(EvaluationCycle.objects.get(faculty__display_name=f"Row Faculty {index}").faculty, f"7{index:02d}", course=course)
        self.assertEqual(self.count("accounts:committee_dashboard"), baseline)
        self.assertEqual(self.count("accounts:committee_reports"), report_baseline)
        sample = Assessment.objects.filter(course=course).select_related("faculty", "course", "cycle__semester").first()
        plain = strict_recommendations(sample)
        from observations.matching import MatchCache, semester_candidates
        pool = semester_candidates(sample.cycle.semester)
        cached = strict_recommendations(sample, pool, cache=MatchCache.build(sample.cycle.semester, [sample], pool))
        self.assertEqual([person.pk for person in plain[0]], [person.pk for person in cached[0]])
        self.assertEqual(plain[1], cached[1])

    def test_tracking_tables_page_at_fifty(self):
        for index in range(55):
            person = self.make_faculty(f"Page Faculty {index:02d}")
            EvaluationCycle.objects.create(faculty=person, semester=self.semester)
        self.client.force_login(self.committee)
        for name in ("accounts:committee_dashboard", "accounts:committee_cycles", "accounts:committee_reports"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name), {"semester": self.semester.pk})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "Page 1 of")
                self.assertContains(response, "Next")
                self.assertEqual(len(response.context["page_obj"]), 50)
                self.assertGreater(response.context["page_obj"].paginator.count, 50)
                self.assertContains(response, 'aria-label="Semester"')
        second = self.client.get(reverse("accounts:committee_cycles"), {"semester": self.semester.pk, "page": 2})
        self.assertContains(second, "Taylor Morgan")
        exported = self.client.get(reverse("accounts:committee_reports"), {"semester": self.semester.pk, "format": "csv"})
        self.assertContains(exported, "Taylor Morgan")
        self.assertContains(exported, "Page Faculty 00")
