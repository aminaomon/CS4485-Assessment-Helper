"""Assigned observation forms retain their criteria and scale across edits."""
from importlib import import_module

from django.apps import apps
from django.db import connection, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from observations.services import create_observer_request, update_observer_request

from .models import Assessment, EvaluationCycle, EvaluationTemplate, ObservationReport, default_observation_criteria
from .observation_workflow import ObservationError, submit_observation
from .services import change_assessment_status, enroll
from .template_snapshots import bind_observation_template, observation_template
from .testing import WorkflowFixtures


class TemplateSnapshotTests(WorkflowFixtures, TestCase):
    def prepare_observation(self, *, user=None, faculty=None):
        user = user or self.owner
        faculty = faculty or self.taylor
        if faculty != self.taylor:
            EvaluationCycle.objects.create(faculty=faculty, semester=self.semester)
            self.teach(faculty, "004")
        assessment = enroll(user, self.course.pk, self.preferred_date, at=self.now)
        assessment = change_assessment_status(self.committee, assessment, "candidates_ready")
        request = create_observer_request(user, assessment, self.jordan.pk, at=self.now)
        update_observer_request(self.observer, request, "accepted", at=self.now)
        assessment.refresh_from_db()
        return change_assessment_status(self.committee, assessment, "observation_scheduled")

    def edit_template(self, labels, maximum):
        self.client.force_login(self.committee)
        response = self.client.post(
            reverse("accounts:committee_template", args=[self.semester.pk]),
            {"criteria_lines": "\n".join(labels), "maximum_rating": str(maximum)},
        )
        self.assertEqual(response.status_code, 302)

    def submit(self, assessment, ratings):
        return submit_observation(
            self.observer, assessment, ratings=ratings,
            comments="Students discussed the worked examples.", signature=self.jordan.display_name,
        )

    def test_later_committee_edit_does_not_change_displayed_or_submitted_form(self):
        original = ["Preparation", "Discussion", "Feedback"]
        self.edit_template(original, 4)
        assessment = self.prepare_observation()
        saved = assessment.observation_template_snapshot.copy()
        self.edit_template(["New criterion"], 7)

        self.client.force_login(self.observer)
        page = self.client.get(reverse("accounts:observer_report", args=[assessment.pk]))
        self.assertEqual([row["label"] for row in page.context["criteria"]], original)
        self.assertEqual(list(page.context["ratings"]), [1, 2, 3, 4])
        self.assertNotContains(page, "New criterion")
        response = self.client.post(reverse("accounts:observer_report", args=[assessment.pk]), {
            "rating_0": "2", "rating_1": "3", "rating_2": "4",
            "comments": "Students discussed the worked examples.",
            "signature": self.jordan.display_name, "sign": "on",
        })
        self.assertEqual(response.status_code, 302)
        report = ObservationReport.objects.get(assessment=assessment)
        self.assertEqual(report.ratings, dict(zip(original, [2, 3, 4])))
        assessment.refresh_from_db()
        self.assertEqual(assessment.observation_template_snapshot, saved)

    def test_assigned_scale_rejects_rating_added_by_later_template_edit(self):
        self.edit_template(["Preparation"], 4)
        assessment = self.prepare_observation()
        self.edit_template(["Preparation"], 7)
        with self.assertRaisesMessage(ObservationError, "approved scale"):
            self.submit(assessment, {"Preparation": 5})
        self.assertFalse(ObservationReport.objects.filter(assessment=assessment).exists())
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, "observation_scheduled")

    def test_later_assignment_gets_the_updated_template(self):
        self.edit_template(["Original"], 4)
        first = self.prepare_observation()
        self.edit_template(["Updated", "Discussion"], 7)
        second = self.prepare_observation(user=self.unrelated, faculty=self.other)
        self.assertEqual(observation_template(first), (["Original"], 4))
        self.assertEqual(observation_template(second), (["Updated", "Discussion"], 7))
        self.assertNotEqual(
            first.observation_template_snapshot["template_updated_at"],
            second.observation_template_snapshot["template_updated_at"],
        )

    def test_default_form_is_bound_before_a_semester_template_exists(self):
        assessment = self.prepare_observation()
        self.edit_template(["Replacement"], 9)
        assessment.refresh_from_db()
        self.assertEqual(observation_template(assessment), (default_observation_criteria(), 5))
        self.assertIsNone(assessment.observation_template_snapshot["template_id"])

    def test_binding_is_idempotent_and_returned_labels_are_independent(self):
        self.edit_template(["Original"], 4)
        assessment = self.prepare_observation()
        snapshot = assessment.observation_template_snapshot.copy()
        self.edit_template(["Replacement"], 7)
        with transaction.atomic():
            bind_observation_template(assessment)
        labels, _ = observation_template(assessment)
        labels.append("Unsaved change")
        assessment.refresh_from_db()
        self.assertEqual(assessment.observation_template_snapshot, snapshot)
        self.assertEqual(EvaluationTemplate.objects.get(semester=self.semester).criteria, ["Replacement"])

    def test_report_page_does_not_write_a_snapshot_for_fixture_created_records(self):
        assessment = self.prepare_observation()
        Assessment.objects.filter(pk=assessment.pk).update(observation_template_snapshot={})
        self.client.force_login(self.observer)
        self.assertEqual(self.client.get(reverse("accounts:observer_report", args=[assessment.pk])).status_code, 200)
        assessment.refresh_from_db()
        self.assertEqual(assessment.observation_template_snapshot, {})


class LegacyTemplateSnapshotTests(WorkflowFixtures, TestCase):
    def test_backfill_preserves_saved_answers_without_inventing_the_original_scale(self):
        template = EvaluationTemplate.objects.create(semester=self.semester, criteria=["Current criterion"], maximum_rating=8)
        assessment = Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, status="complete")
        report = ObservationReport.objects.create(
            assessment=assessment, observer=self.jordan, ratings={"Earlier criterion": 3},
            comments="Earlier saved notes", observer_signature=self.jordan.display_name,
            observer_signed_at=timezone.now(),
        )
        original_report = (report.ratings.copy(), report.comments, report.observer_signed_at)
        migration = import_module("evaluations.migrations.0013_assessment_observation_template_snapshot")
        migration.preserve_existing_templates(apps, connection.schema_editor())
        assessment.refresh_from_db()
        report.refresh_from_db()
        self.assertEqual(observation_template(assessment), (["Earlier criterion"], None))
        self.assertEqual(assessment.observation_template_snapshot["source"], "legacy_report")
        self.assertIsNone(assessment.observation_template_snapshot["template_id"])
        self.assertEqual((report.ratings, report.comments, report.observer_signed_at), original_report)
        self.assertEqual(EvaluationTemplate.objects.get(pk=template.pk).criteria, ["Current criterion"])

    def test_backfill_freezes_assigned_records_and_leaves_future_assignment_unbound(self):
        EvaluationTemplate.objects.create(semester=self.semester, criteria=["Current criterion"], maximum_rating=8)
        assigned = Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, status="observation_scheduled")
        pending_cycle = EvaluationCycle.objects.create(faculty=self.other, semester=self.semester)
        pending = Assessment.objects.create(faculty=self.other, cycle=pending_cycle, status="signed_up")
        migration = import_module("evaluations.migrations.0013_assessment_observation_template_snapshot")
        migration.preserve_existing_templates(apps, connection.schema_editor())
        assigned.refresh_from_db()
        pending.refresh_from_db()
        self.assertEqual(observation_template(assigned), (["Current criterion"], 8))
        self.assertEqual(assigned.observation_template_snapshot["source"], "legacy_current_template")
        self.assertEqual(pending.observation_template_snapshot, {})
