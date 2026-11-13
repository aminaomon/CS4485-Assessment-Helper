"""seed_workflow_demo builds every workflow stage on top of the other demo seeds and is re-runnable."""
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from accounts.models import CommitteeAlert
from courses.models import Section
from evaluations.models import Assessment, ObservationReport, SurveyResponse


class SeedWorkflowDemoTests(TestCase):
    def test_seed_is_complete_and_idempotent(self):
        quiet = {"stdout": StringIO()}
        call_command("seed_foundation", **quiet)
        call_command("seed_demo_users", password="Fictional-Demo-Pass-2026!", **quiet)
        for command in ("seed_observer_demo", "seed_workflow_demo", "seed_workflow_demo"):
            call_command(command, **quiet)
        statuses = set(Assessment.objects.values_list("status", flat=True))
        self.assertTrue({"complete", "form_pending", "observation_scheduled", "overdue", "signed_up"} <= statuses)
        self.assertEqual(ObservationReport.objects.count(), 2)
        self.assertEqual(SurveyResponse.objects.count(), 2)
        self.assertEqual(CommitteeAlert.objects.count(), 2)
        self.assertTrue(Section.objects.filter(class_number="90161", course__course_number="4485").exists())
        self.assertGreaterEqual(len(set(Assessment.objects.values_list("course__course_number", flat=True))), 5)
        # Rank-based due rules: only Jamie (missed spring anniversary) is overdue; Taylor is due this semester.
        from courses.models import Semester
        from evaluations.cycles import due_state
        from faculty.models import Faculty
        semester = Semester.objects.get(code="26f")
        state = {name: due_state(Faculty.objects.get(display_name=name), semester)[0] for name in ("Taylor Morgan", "Jamie Novak")}
        self.assertEqual(state, {"Taylor Morgan": "due", "Jamie Novak": "overdue"})


class SeedAvailabilityFormatTests(TestCase):
    """QA M9: seeded proposed times use the sign-up page's real format, so matching and the KPIs can read them."""

    def test_seeded_options_match_real_class_meetings_and_yield_recommendations(self):
        from evaluations.services import course_signup_options
        from observations.matching import strict_recommendations
        quiet = {"stdout": StringIO()}
        call_command("seed_foundation", **quiet)
        call_command("seed_demo_users", password="Fictional-Demo-Pass-2026!", **quiet)
        call_command("seed_observer_demo", **quiet)
        call_command("seed_workflow_demo", **quiet)
        for record in Assessment.objects.exclude(availability_options=[]):
            for option in record.availability_options:
                with self.subTest(faculty=record.faculty.display_name, option=option):
                    self.assertRegex(option["time"], r"^\d{1,2}:\d{2} [AP]M–\d{1,2}:\d{2} [AP]M$")
                    self.assertIn(record.faculty.teaching_assignments.filter(
                        section__location=option["location"]).exists(), (True,))
        riley = Assessment.objects.get(faculty__display_name="Riley Okafor")
        future = course_signup_options(riley.faculty, riley.cycle)
        self.assertTrue(all(any(option["date"] in course["dates"] for course in future) for option in riley.availability_options))
        # Upper-division demo evaluations now get verified observer matches (they all had 0 with "08:00").
        for name in ("Riley Okafor", "Taylor Morgan", "Jamie Novak"):
            self.assertGreater(strict_recommendations(Assessment.objects.get(faculty__display_name=name))[1], 0, name)
        taylor = Assessment.objects.get(faculty__display_name="Taylor Morgan")
        from evaluations.observation_workflow import observation_not_yet_held
        self.assertFalse(observation_not_yet_held(taylor))  # Avery can submit the demo form right away.
