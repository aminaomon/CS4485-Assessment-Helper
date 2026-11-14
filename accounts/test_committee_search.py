"""Committee search bars: evaluation cycles, overview tracking and faculty members."""
import re

from django.test import TestCase
from django.urls import reverse

from evaluations.models import Assessment, EvaluationCycle
from evaluations.testing import WorkflowFixtures


class CommitteeSearchTests(WorkflowFixtures, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.owner.email = "taylor.morgan@example.edu"
        cls.owner.save()
        cls.other.rank = "Senior Lecturer"
        cls.other.save()
        EvaluationCycle.objects.create(faculty=cls.other, semester=cls.semester)

    def setUp(self):
        self.client.force_login(self.committee)

    def names(self, route, **params):
        response = self.client.get(reverse(route), {"semester": self.semester.pk, **params})
        self.assertEqual(response.status_code, 200)
        rows = response.context["cycle_rows"] if "cycle_rows" in response.context else list(response.context["page_obj"])
        key = "cycle" if "cycle_rows" in response.context else None
        return sorted(row["cycle"].faculty.display_name if key else row["faculty"].display_name for row in rows), response

    def test_cycles_search_matches_name_email_rank_and_class_number(self):
        for query in ("taylor", "TAYLOR.MORGAN@example", "Assistant", "3300", "CS 3300"):
            with self.subTest(query=query):
                names, _ = self.names("accounts:committee_cycles", q=query)
                self.assertEqual(names, ["Taylor Morgan"])
        names, _ = self.names("accounts:committee_cycles", q="lecturer")
        self.assertEqual(names, ["Other Faculty"])

    def test_cycles_search_requires_every_word_and_explains_no_match(self):
        names, response = self.names("accounts:committee_cycles", q="taylor lecturer")
        self.assertEqual(names, [])
        self.assertContains(response, 'No records match "taylor lecturer"')
        self.assertContains(response, 'value="taylor lecturer"')
        self.assertContains(response, ">Clear</a>")

    def test_cycles_status_filter(self):
        names, _ = self.names("accounts:committee_cycles", state="not_signed_up")
        self.assertEqual(names, ["Other Faculty", "Taylor Morgan"])
        names, _ = self.names("accounts:committee_cycles", state="complete")
        self.assertEqual(names, [])

    def test_overview_tracking_search_keeps_semester_totals(self):
        names, response = self.names("accounts:committee_dashboard", q="3300")
        self.assertEqual(names, ["Taylor Morgan"])
        self.assertEqual(response.context["total_rows"], 2)
        self.assertContains(response, "Showing 1 of 2 records.")

    def test_faculty_members_search_and_due_filter(self):
        names, response = self.names("accounts:committee_faculty")
        self.assertEqual(names, ["Jordan Lee", "Other Faculty", "Taylor Morgan"])
        names, _ = self.names("accounts:committee_faculty", q="3300")
        self.assertEqual(names, ["Jordan Lee", "Taylor Morgan"])
        names, _ = self.names("accounts:committee_faculty", q="taylor.morgan@")
        self.assertEqual(names, ["Taylor Morgan"])
        names, _ = self.names("accounts:committee_faculty", due="due")
        self.assertIn("Taylor Morgan", names)
        self.assertIn("Other Faculty", names)

    def test_faculty_members_page_is_committee_only(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("accounts:committee_faculty"))
        self.assertNotEqual(response.status_code, 200)

    def test_section_number_and_proposed_time_match_without_javascript(self):
        Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            availability_options=[{"date": "2026-11-14", "time": "10:00 AM", "location": "ECSS 2.306"}],
        )
        for route in ("accounts:committee_cycles", "accounts:committee_dashboard", "accounts:committee_faculty"):
            for query in ("001", "ECSS 2.306", "10:00 AM"):
                with self.subTest(route=route, query=query):
                    names, _ = self.names(route, q=query)
                    self.assertEqual(names, ["Taylor Morgan"])

    def test_rows_include_email_and_course_code_for_live_search(self):
        for route in ("accounts:committee_cycles", "accounts:committee_dashboard", "accounts:committee_faculty"):
            with self.subTest(route=route):
                response = self.client.get(reverse(route), {"semester": self.semester.pk})
                html = response.content.decode()
                match = re.search(r'data-search="([^"]*taylor\.morgan@example\.edu[^"]*)"', html)
                self.assertIsNotNone(match, html[html.find("data-search"):html.find("data-search") + 200])
                blob = match.group(1)
                self.assertIn("cs 3300", blob)
                self.assertIn("cs3300", blob)
                self.assertIn("001", blob)
                self.assertContains(response, 'data-live-mode="client"')
                self.assertContains(response, "live_search.js")
                self.assertContains(response, 'class="primary-button search-submit"')
        filtered = self.client.get(reverse("accounts:committee_cycles"), {"semester": self.semester.pk, "q": "3300"})
        self.assertContains(filtered, 'data-live-mode="fetch"')

    def test_live_search_header_returns_only_the_table(self):
        response = self.client.get(
            reverse("accounts:committee_dashboard"),
            {"semester": self.semester.pk, "q": "3300"},
            HTTP_X_LIVE_SEARCH="1",
        )
        self.assertContains(response, "Showing 1 of 2 records.")
        self.assertContains(response, "data-search=")
        self.assertNotContains(response, "Process KPI snapshot")
        self.assertNotContains(response, "<!doctype")


class CommitteeSearchCodeTests(WorkflowFixtures, TestCase):
    """Joined class codes, section class numbers, and keeping the search when the semester changes."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        EvaluationCycle.objects.create(faculty=cls.jordan, semester=cls.semester)
        cls.jordans.section.class_number = "90003"
        cls.jordans.section.save()

    def setUp(self):
        self.client.force_login(self.committee)

    def test_joined_course_code_and_class_number_filter_both_lists(self):
        for route, key in (("accounts:committee_cycles", "cycle_rows"), ("accounts:committee_faculty", "page_obj")):
            for query, expected in (("CS3300", 2), ("cs-3300", 2), ("90003", 1), ("9000", 0)):
                with self.subTest(route=route, query=query):
                    response = self.client.get(reverse(route), {"semester": self.semester.pk, "q": query})
                    self.assertEqual(len(list(response.context[key])), expected)
        response = self.client.get(reverse("accounts:committee_faculty"), {"semester": self.semester.pk, "q": "90003"})
        self.assertEqual(list(response.context["page_obj"])[0]["faculty"], self.jordan)
        self.assertContains(response, "CS 3300 · 90003")

    def test_semester_filter_keeps_search_and_status(self):
        for route in ("accounts:committee_cycles", "accounts:committee_dashboard", "accounts:committee_faculty"):
            with self.subTest(route=route):
                response = self.client.get(reverse(route), {"semester": self.semester.pk, "q": "jordan"})
                self.assertContains(response, '<input type="hidden" name="q" value="jordan">', html=True)
