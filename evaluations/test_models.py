from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase

from courses.models import Semester
from faculty.models import Faculty

from .models import EvaluationCycle, EvaluationSignup


class EvaluationCycleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.taylor = Faculty.objects.create(display_name="Taylor Morgan", department="CS", rank="Assistant Professor")
        cls.jordan = Faculty.objects.create(display_name="Jordan Lee", department="CS", rank="Associate Professor")
        cls.fall = Semester.objects.create(code="26f", starts_on=date(2026, 8, 17), ends_on=date(2026, 12, 11))
        cls.spring = Semester.objects.create(code="26s", starts_on=date(2026, 1, 12), ends_on=date(2026, 5, 8))

    def test_cycles_are_per_faculty_and_semester(self):
        EvaluationCycle.objects.create(faculty=self.taylor, semester=self.fall)
        EvaluationCycle.objects.create(faculty=self.jordan, semester=self.fall)
        EvaluationCycle.objects.create(faculty=self.taylor, semester=self.spring)
        with self.assertRaises(IntegrityError), transaction.atomic():
            EvaluationCycle.objects.create(faculty=self.taylor, semester=self.fall)
        self.assertEqual(EvaluationCycle.objects.count(), 3)

    def test_unknown_due_date_stays_null_and_status_is_explicit(self):
        cycle = EvaluationCycle.objects.create(faculty=self.taylor, semester=self.fall)
        cycle.refresh_from_db()
        self.assertIsNone(cycle.due_date)
        self.assertEqual(cycle.status, EvaluationCycle.Status.SIGNUP_DUE)
        cycle.due_date = date(2020, 1, 1)
        cycle.save()
        cycle.refresh_from_db()
        self.assertEqual(cycle.status, EvaluationCycle.Status.SIGNUP_DUE)

    def test_only_agreed_statuses_are_stored(self):
        for status in ("", "due", "active", "unknown"):
            with self.subTest(status=status), self.assertRaises(IntegrityError), transaction.atomic():
                EvaluationCycle.objects.create(faculty=self.taylor, semester=self.fall, status=status)
        for status in EvaluationCycle.Status.values:
            cycle = EvaluationCycle(faculty=self.taylor, semester=self.fall, status=status)
            cycle.full_clean()

    def test_signup_belongs_to_exactly_one_cycle(self):
        cycle = EvaluationCycle.objects.create(faculty=self.taylor, semester=self.fall)
        EvaluationSignup.objects.create(evaluation_cycle=cycle)
        with self.assertRaises(IntegrityError), transaction.atomic():
            EvaluationSignup.objects.create(evaluation_cycle=cycle)

    def test_referenced_faculty_and_semester_are_protected(self):
        EvaluationCycle.objects.create(faculty=self.taylor, semester=self.fall)
        for record in (self.taylor, self.fall):
            with self.subTest(model=type(record).__name__), self.assertRaises(ProtectedError):
                record.delete()

    def test_missing_parent_is_rejected_by_validation(self):
        cycle = EvaluationCycle(faculty=self.taylor, semester_id=999999)
        with self.assertRaises(ValidationError) as raised:
            cycle.full_clean()
        self.assertIn("semester", raised.exception.message_dict)
