"""Week 11 reporting regressions against saved cycle and missed-observation facts."""
import csv
import io
from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from courses.models import Semester
from evaluations.metrics import semester_kpis
from evaluations.models import Assessment, EvaluationCycle
from evaluations.testing import WorkflowFixtures


class Week11ReportingTests(WorkflowFixtures, TestCase):
    def cycle_for(self, name, *, status="due", due_date=None, semester=None):
        return EvaluationCycle.objects.create(
            faculty=self.make_faculty(name), semester=semester or self.semester,
            status=status, due_date=due_date,
        )

    def test_overdue_counts_unfinished_cycles_and_respects_date_and_semester(self):
        today = timezone.localdate()
        for status in ("due", "active", "complete"):
            self.cycle_for(f"Past {status}", status=status, due_date=today - timedelta(days=1))
        self.cycle_for("Due today", due_date=today)
        self.cycle_for("Future", status="active", due_date=today + timedelta(days=1))
        self.cycle_for("Unknown due date", status="active")
        other_term = Semester.objects.create(
            code="Other reporting term", starts_on=today - timedelta(days=400),
            ends_on=today - timedelta(days=200),
        )
        self.cycle_for("Other term overdue", due_date=today - timedelta(days=250), semester=other_term)
        self.assertEqual(semester_kpis(self.semester)["overdue"], 2)
        self.assertEqual(semester_kpis(other_term)["overdue"], 1)
        self.assertEqual(semester_kpis(None)["overdue"], 0)

    def test_report_page_and_csv_flag_active_cycle_past_saved_due_date(self):
        self.cycle.status = "active"
        self.cycle.due_date = timezone.localdate() - timedelta(days=1)
        self.cycle.save(update_fields=["status", "due_date"])
        Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, course=self.course)
        self.client.force_login(self.committee)
        for route in ("accounts:committee_reports", "accounts:committee_dashboard", "accounts:committee_cycles"):
            with self.subTest(route=route):
                response = self.client.get(reverse(route), {"semester": self.semester.pk, "state": "attention"})
                self.assertEqual(response.status_code, 200)
                row = next(row for row in response.context["cycle_rows"] if row["cycle"].pk == self.cycle.pk)
                self.assertTrue(row["overdue"])
                self.assertEqual((row["label"], row["state"]), ("Evaluation overdue", "attention"))
        response = self.client.get(reverse("accounts:committee_faculty"), {
            "semester": self.semester.pk, "due": "overdue",
        })
        self.assertEqual(response.status_code, 200)
        rows = list(response.context["page_obj"])
        self.assertEqual([row["faculty"].pk for row in rows], [self.taylor.pk])
        self.assertEqual((rows[0]["label"], rows[0]["state"]), ("Evaluation overdue", "overdue"))
        response = self.client.get(reverse("accounts:committee_reports"), {
            "semester": self.semester.pk, "format": "csv",
        })
        exported = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertEqual(exported[0]["Status"], "Evaluation overdue")

    def test_completed_cycle_is_not_overdue_after_saved_due_date(self):
        self.cycle.status = "complete"
        self.cycle.due_date = timezone.localdate() - timedelta(days=1)
        self.cycle.save(update_fields=["status", "due_date"])
        self.client.force_login(self.committee)
        response = self.client.get(reverse("accounts:committee_reports"), {"semester": self.semester.pk})
        row = list(response.context["cycle_rows"])[0]
        self.assertFalse(row["overdue"])
        self.assertEqual((row["label"], row["state"]), ("Complete", "complete"))

    def test_missing_observations_require_explicit_flag_and_stay_in_selected_term(self):
        Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            status="overdue", observation_missed=True,
        )
        unreported = self.cycle_for("Overdue without missed report", status="active",
                                    due_date=timezone.localdate() - timedelta(days=1))
        Assessment.objects.create(faculty=unreported.faculty, cycle=unreported, status="overdue")
        other_term = Semester.objects.create(
            code="Earlier missed term", starts_on=timezone.localdate() - timedelta(days=400),
            ends_on=timezone.localdate() - timedelta(days=200),
        )
        other = self.cycle_for("Other term missed", semester=other_term)
        Assessment.objects.create(faculty=other.faculty, cycle=other, observation_missed=True)
        self.assertEqual(semester_kpis(self.semester)["missing_observations"], 1)
        self.assertEqual(semester_kpis(None)["missing_observations"], 0)
