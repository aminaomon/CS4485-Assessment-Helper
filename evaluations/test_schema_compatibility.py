"""Regression checks for databases created by the earlier enrollment branch."""

from copy import copy
from importlib import import_module
from unittest import skipUnless

from django.apps import apps
from django.db import IntegrityError, connection, models, transaction
from django.test import TransactionTestCase

from observations.models import ObserverRequest

from .models import Assessment, EvaluationCycle
from .services import enroll
from .testing import WorkflowFixtures


reconcile_cycles = import_module(
    "evaluations.migrations.0004_reconcile_legacy_cycle_constraint",
).reconcile_cycle_constraint
reconcile_requests = import_module(
    "observations.migrations.0002_reconcile_legacy_request_schema",
).reconcile_request_schema


@skipUnless(connection.vendor == "postgresql", "Legacy schema reconciliation targets PostgreSQL.")
class LegacySchemaTests(WorkflowFixtures, TransactionTestCase):
    def setUp(self):
        self.setUpTestData()
        self.assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)

    @staticmethod
    def constraints(table):
        with connection.cursor() as cursor:
            return connection.introspection.get_constraints(cursor, table)

    def legacy_cycle_constraint(self, editor):
        for name, detail in self.constraints("assessment").items():
            if detail["unique"] and detail["columns"] == ["cycle_id"]:
                editor.remove_constraint(Assessment, models.UniqueConstraint(fields=["cycle"], name=name))
        editor.add_constraint(Assessment, models.UniqueConstraint(
            fields=["faculty", "cycle"], name="assessment_unique_faculty_cycle",
        ))

    def legacy_request_constraints(self, editor):
        combined = next(item for item in ObserverRequest._meta.constraints if item.name == "one_active_observer_request")
        editor.remove_constraint(ObserverRequest, combined)
        for status in ("pending", "accepted"):
            editor.add_constraint(ObserverRequest, models.UniqueConstraint(
                fields=["assessment"], condition=models.Q(status=status), name=f"one_{status}_observer_request",
            ))

    def test_legacy_cycle_constraint_is_strengthened_idempotently(self):
        with transaction.atomic():
            with connection.schema_editor() as editor:
                self.legacy_cycle_constraint(editor)
                reconcile_cycles(apps, editor)
                reconcile_cycles(apps, editor)
            with self.assertRaises(IntegrityError), transaction.atomic():
                Assessment.objects.create(faculty=self.jordan, cycle=self.cycle)
            self.assertEqual(Assessment.objects.count(), 1)
            transaction.set_rollback(True)

    def test_duplicate_legacy_cycles_are_preserved_for_review(self):
        with transaction.atomic():
            with connection.schema_editor() as editor:
                self.legacy_cycle_constraint(editor)
                Assessment.objects.create(faculty=self.jordan, cycle=self.cycle)
                with self.assertRaisesMessage(RuntimeError, "Multiple assessments"):
                    reconcile_cycles(apps, editor)
            self.assertEqual(Assessment.objects.count(), 2)
            transaction.set_rollback(True)

    def test_request_reconciliation_preserves_history_and_allows_new_writes(self):
        original = ObserverRequest.objects.create(assessment=self.assessment, candidate=self.jordan, created_by=self.owner)
        with transaction.atomic():
            with connection.schema_editor() as editor:
                self.legacy_request_constraints(editor)
                editor.execute('ALTER TABLE "observer_request" ADD COLUMN "observee_id" bigint')
                with connection.cursor() as cursor:
                    cursor.execute('UPDATE observer_request SET observee_id = %s', [self.taylor.pk])
                editor.execute('ALTER TABLE "observer_request" ALTER COLUMN "observee_id" SET NOT NULL')
                current = ObserverRequest._meta.get_field("created_by")
                nullable = copy(current)
                nullable.null = True
                editor.alter_field(ObserverRequest, current, nullable, strict=True)
                reconcile_requests(apps, editor)
                reconcile_requests(apps, editor)
            original.refresh_from_db()
            self.assertEqual(original.created_by_id, self.owner.pk)
            with connection.cursor() as cursor:
                cursor.execute('SELECT observee_id FROM observer_request WHERE request_id = %s', [original.pk])
                self.assertEqual(cursor.fetchone()[0], self.taylor.pk)
            cycle = EvaluationCycle.objects.create(faculty=self.jordan, semester=self.semester)
            assessment = Assessment.objects.create(faculty=self.jordan, cycle=cycle)
            row = ObserverRequest.objects.create(assessment=assessment, candidate=self.taylor, created_by=self.observer)
            self.assertIsNotNone(row.pk)
            with self.assertRaises(IntegrityError), transaction.atomic():
                ObserverRequest.objects.create(
                    assessment=self.assessment, candidate=self.other, created_by=self.owner, status="accepted",
                )
            transaction.set_rollback(True)

    def test_conflicting_active_request_history_is_preserved_for_review(self):
        with transaction.atomic():
            with connection.schema_editor() as editor:
                self.legacy_request_constraints(editor)
                for candidate, status in ((self.jordan, "pending"), (self.other, "accepted")):
                    ObserverRequest.objects.create(
                        assessment=self.assessment, candidate=candidate, created_by=self.owner, status=status,
                    )
                with self.assertRaisesMessage(RuntimeError, "Multiple active"):
                    reconcile_requests(apps, editor)
            self.assertEqual(ObserverRequest.objects.count(), 2)
            transaction.set_rollback(True)

    def test_missing_creator_is_preserved_instead_of_inventing_an_actor(self):
        with transaction.atomic():
            with connection.schema_editor() as editor:
                current = ObserverRequest._meta.get_field("created_by")
                nullable = copy(current)
                nullable.null = True
                editor.alter_field(ObserverRequest, current, nullable, strict=True)
                row = ObserverRequest.objects.create(assessment=self.assessment, candidate=self.jordan, created_by=None)
                with self.assertRaisesMessage(RuntimeError, "without a creator"):
                    reconcile_requests(apps, editor)
            row.refresh_from_db()
            self.assertIsNone(row.created_by_id)
            transaction.set_rollback(True)
