"""QA M4: forms and reflections submitted after the evaluation form deadline stay flagged as late."""
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from courses.models import Semester
from evaluations.metrics import semester_kpis
from evaluations.models import Assessment, ObservationReport
from evaluations.testing import WorkflowFixtures


class LateFlagTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.assessment = Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, course=self.course, status="signature_pending")
        self.report = ObservationReport.objects.create(assessment=self.assessment, observer=self.jordan, ratings={"Clarity": 4},
                                                       comments="Notes", observer_signature="Jordan Lee", observer_signed_at=timezone.now())
        self.client.force_login(self.committee)

    def set_deadline(self, delta):
        Semester.objects.filter(pk=self.semester.pk).update(feedback_deadline=self.report.submitted_at + delta)

    def test_form_submitted_after_deadline_is_flagged_everywhere(self):
        self.set_deadline(timedelta(hours=-1))
        self.assertTrue(ObservationReport.objects.get().submitted_late)
        cycles = self.client.get(reverse("accounts:committee_cycles"), {"semester": self.semester.pk})
        self.assertContains(cycles, "Evaluation form submitted late")
        self.assertNotContains(cycles, "✓ Evaluation form submitted")
        detail = self.client.get(reverse("accounts:committee_assessment_detail", args=[self.assessment.pk]))
        self.assertContains(detail, "Submitted late ·")
        self.assertEqual(semester_kpis(self.semester)["late_forms"], 1)
        csv = self.client.get(reverse("accounts:committee_reports"), {"semester": self.semester.pk, "format": "csv"}).content.decode()
        self.assertIn("Form late", csv.splitlines()[0])
        self.assertIn(",Yes,", next(line for line in csv.splitlines() if line.startswith("Taylor Morgan")))

    def test_on_time_form_keeps_the_green_check(self):
        self.set_deadline(timedelta(hours=1))
        self.assertFalse(ObservationReport.objects.get().submitted_late)
        cycles = self.client.get(reverse("accounts:committee_cycles"), {"semester": self.semester.pk})
        self.assertContains(cycles, "✓ Evaluation form submitted")
        self.assertEqual(semester_kpis(self.semester)["late_forms"], 0)

    def test_late_reflection_is_flagged(self):
        self.set_deadline(timedelta(hours=1))
        Assessment.objects.filter(pk=self.assessment.pk).update(status="complete", acknowledged_at=self.report.submitted_at + timedelta(hours=2))
        self.assertTrue(Assessment.objects.get(pk=self.assessment.pk).reflection_late)
        self.assertContains(self.client.get(reverse("accounts:committee_assessment_detail", args=[self.assessment.pk])), "Acknowledged late")
        self.assertContains(self.client.get(reverse("accounts:committee_cycles"), {"semester": self.semester.pk}), "Reflection signed late")
        kpis = semester_kpis(self.semester)
        self.assertEqual((kpis["late_forms"], kpis["late_reflections"]), (0, 1))
        self.assertContains(self.client.get(reverse("accounts:committee_reports"), {"semester": self.semester.pk}), "Late after the form deadline:")

    def test_no_deadline_means_never_late(self):
        Semester.objects.filter(pk=self.semester.pk).update(feedback_deadline=None)
        self.assertFalse(ObservationReport.objects.get().submitted_late)
        self.assertEqual(semester_kpis(self.semester)["late_forms"], 0)
