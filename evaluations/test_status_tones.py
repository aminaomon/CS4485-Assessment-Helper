"""UI polish: green is reserved for done / success; in-progress states are blue."""
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings
from django.core.paginator import Paginator
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from evaluations.models import Assessment
from evaluations.presentation import STATUS_COPY

TEMPLATES = Path(settings.BASE_DIR) / "accounts/templates/accounts"


class StatusToneTests(SimpleTestCase):
    def test_only_complete_is_green(self):
        green = {status for status, copy in STATUS_COPY.items() if copy[3] == "green"}
        self.assertEqual(green, {Assessment.Status.COMPLETE})
        for status in (Assessment.Status.SIGNED_UP, Assessment.Status.CANDIDATES_READY,
                       Assessment.Status.OBSERVER_ASSIGNED, Assessment.Status.OBSERVATION_SCHEDULED):
            self.assertEqual(STATUS_COPY[status][3], "blue")

    def test_accepted_offers_are_blue_and_selected_offers_green(self):
        source = (TEMPLATES / "faculty_observation_requests.html").read_text(encoding="utf-8")
        self.assertNotIn("offer.status == 'selected' or offer.status == 'accepted' %}tone-green", source)
        self.assertIn("offer.status == 'accepted' %}tone-blue", source)
        self.assertIn('tone-blue">Available · Not yet selected', source)

        assessment = SimpleNamespace(
            faculty=SimpleNamespace(display_name="Fictional observee"), course_id=None, course=None,
        )
        offers = [SimpleNamespace(
            assessment=assessment, candidate=SimpleNamespace(display_name=f"{status} candidate"),
            status=status, get_status_display=status.title(), selected_option=None,
        ) for status in ("accepted", "selected")]
        html = render_to_string("accounts/_assignment_live_results.html", {
            "candidate_offers": offers, "offer_total": 2, "request_total": 0,
            "page_obj": Paginator([], 50).get_page(1),
        })
        self.assertIn('<span class="status-pill tone-blue">Accepted</span>', html)
        self.assertIn('<span class="status-pill tone-green">Selected</span>', html)
        self.assertNotIn('<span class="status-pill tone-green">Accepted</span>', html)

    def test_blue_tone_exists(self):
        css = (Path(settings.BASE_DIR) / "accounts/static/accounts/evaluation_workflow.css").read_text(encoding="utf-8")
        self.assertIn(".tone-blue {", css)
