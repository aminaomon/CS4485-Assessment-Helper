"""UI polish: green is reserved for done / success; in-progress states are blue."""
from pathlib import Path

from django.conf import settings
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
        for name in ("faculty_observation_requests.html", "committee_assignments.html"):
            source = (TEMPLATES / name).read_text()
            self.assertNotIn("offer.status == 'selected' or offer.status == 'accepted' %}tone-green", source)
            self.assertIn("offer.status == 'accepted' %}tone-blue", source)
        self.assertIn('tone-blue">Available · Not yet selected', (TEMPLATES / "faculty_observation_requests.html").read_text())

    def test_blue_tone_exists(self):
        css = (Path(settings.BASE_DIR) / "accounts/static/accounts/evaluation_workflow.css").read_text()
        self.assertIn(".tone-blue {", css)
