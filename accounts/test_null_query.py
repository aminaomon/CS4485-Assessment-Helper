"""A NUL character in a query string must never reach PostgreSQL (it raised a DataError / HTTP 500)."""
from django.test import TestCase
from django.urls import reverse

from evaluations.testing import WorkflowFixtures


class NullCharacterQueryTests(WorkflowFixtures, TestCase):
    def test_committee_search_pages_ignore_nul_in_q(self):
        self.client.force_login(self.committee)
        for route in ("accounts:committee_cycles", "accounts:committee_faculty", "accounts:committee_dashboard"):
            for value in ("\x00", "tay\x00lor", "%00"):
                with self.subTest(route=route, value=value):
                    self.assertEqual(self.client.get(reverse(route), {"q": value}).status_code, 200)

    def test_nul_search_is_treated_as_the_search_without_it(self):
        self.client.force_login(self.committee)
        response = self.client.get(reverse("accounts:committee_cycles"), {"q": "tay\x00lor", "semester": self.semester.pk})
        self.assertEqual([row["cycle"].faculty.display_name for row in response.context["cycle_rows"]], ["Taylor Morgan"])

    def test_admin_filters_ignore_nul(self):
        self.client.force_login(self.admin)
        for params in ({"q": "\x00"}, {"department": "\x00"}, {"rank": "x\x00"}, {"page": "\x00"}):
            with self.subTest(params=params):
                for route in ("accounts:admin_faculty", "accounts:admin_accounts", "accounts:admin_courses", "accounts:admin_security"):
                    self.assertEqual(self.client.get(reverse(route), params).status_code, 200)

    def test_nul_in_parameter_name_is_dropped(self):
        self.client.force_login(self.committee)
        self.assertEqual(self.client.get(reverse("accounts:committee_cycles") + "?q%00=x&q=taylor").status_code, 200)
