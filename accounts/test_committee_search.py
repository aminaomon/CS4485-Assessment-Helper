"""Committee search bars: evaluation cycles, overview tracking and faculty members."""
from django.test import TestCase
from django.urls import reverse

from evaluations.models import EvaluationCycle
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
        self.assertContains(response, "No faculty match")
        self.assertContains(response, 'value="taylor lecturer"')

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
