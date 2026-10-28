from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import AnonymousUser
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse

from courses.models import Course, Semester

from .authorization import WorkflowDenied
from .models import Assessment, EvaluationCycle
from .services import EnrollmentError, enroll
from .testing import WorkflowFixtures


class EnrollmentTests(WorkflowFixtures, TestCase):
    def signup(self, **changes):
        values = dict(user=self.owner, course_id=self.course.pk, section_ids=[self.assignment.section_id], at=self.now)
        values.update(changes)
        return enroll(**values)

    def test_creates_one_assessment_and_its_assignments(self):
        assessment = self.signup()
        self.assertEqual(assessment.faculty, self.taylor)
        self.assertEqual(assessment.cycle, self.cycle)
        self.assertEqual(assessment.status, Assessment.Status.SIGNED_UP)
        self.assertEqual(list(assessment.teaching_assignments.all()), [self.assignment])
        self.assertIsNotNone(assessment.created_at)

    def test_duplicate_create_is_rejected_but_explicit_edit_replaces_sections(self):
        assessment = self.signup()
        with self.assertRaises(EnrollmentError):
            self.signup()
        edited = self.signup(assessment_id=assessment.pk, section_ids=[self.second.section_id])
        self.assertEqual(assessment.pk, edited.pk)
        self.assertEqual(Assessment.objects.count(), 1)
        self.assertEqual(list(edited.teaching_assignments.all()), [self.second])

    def test_one_to_three_owned_sections_are_allowed(self):
        third = self.teach(self.taylor, "004")
        assessment = self.signup(section_ids=[self.assignment.section_id, self.second.section_id, third.section_id])
        self.assertEqual(assessment.teaching_assignments.count(), 3)

    def test_bad_sections_and_course_never_leave_partial_writes(self):
        fourth = self.teach(self.taylor, "004")
        fifth = self.teach(self.taylor, "005")
        for changes in (
            {"course_id": None}, {"course_id": "CS 3300"}, {"course_id": True}, {"course_id": 1.5},
            {"section_ids": []}, {"section_ids": "1"}, {"section_ids": {}},
            {"section_ids": [self.assignment.section_id, self.assignment.section_id]},
            {"section_ids": [self.assignment.section_id, self.second.section_id, fourth.section_id, fifth.section_id]},
            {"section_ids": [self.jordans.section_id]}, {"section_ids": [999999]},
            {"section_ids": [None]}, {"section_ids": [True]}, {"section_ids": ["99999999999999999999999999"]},
            {"course_id": 999999},
        ):
            with self.subTest(changes=changes), self.assertRaises(EnrollmentError):
                self.signup(**changes)
            self.assertFalse(Assessment.objects.exists())
            self.assertFalse(Assessment.teaching_assignments.through.objects.exists())

    def test_mixed_courses_and_wrong_semester_are_rejected(self):
        other_course = Course.objects.create(subject_prefix="CS", course_number="4400", title="Another Course")
        mixed = self.teach(self.taylor, "001", course=other_course)
        old_semester = Semester.objects.create(
            code="Old term", starts_on=self.semester.starts_on - timedelta(days=200),
            ends_on=self.semester.starts_on - timedelta(days=100),
        )
        old = self.teach(self.taylor, "001", semester=old_semester)
        for ids in ([self.assignment.section_id, mixed.section_id], [old.section_id]):
            with self.subTest(ids=ids), self.assertRaises(EnrollmentError):
                self.signup(section_ids=ids)
        self.assertFalse(Assessment.objects.exists())

    def test_invalid_edit_preserves_the_original_selection(self):
        assessment = self.signup()
        with self.assertRaises(EnrollmentError):
            self.signup(assessment_id=assessment.pk, section_ids=[self.jordans.section_id])
        self.assertEqual(list(assessment.teaching_assignments.all()), [self.assignment])

    def test_edit_is_blocked_after_deadline_or_status_change(self):
        assessment = self.signup()
        self.semester.signup_deadline = self.now - timedelta(seconds=1)
        self.semester.save()
        with self.assertRaises(EnrollmentError):
            self.signup(assessment_id=assessment.pk)
        self.semester.signup_deadline = None
        self.semester.save()
        for status in Assessment.Status.values:
            if status == Assessment.Status.SIGNED_UP:
                continue
            Assessment.objects.filter(pk=assessment.pk).update(status=status)
            with self.subTest(status=status), self.assertRaises(EnrollmentError):
                self.signup(assessment_id=assessment.pk)

    def test_service_rejects_unauthorized_actors(self):
        for user in (AnonymousUser(), None, self.unlinked, self.committee, self.admin):
            with self.subTest(user=user), self.assertRaises(WorkflowDenied):
                self.signup(user=user)
        self.assertFalse(Assessment.objects.exists())

    def test_other_faculty_cannot_edit_even_with_their_own_valid_sections(self):
        assessment = self.signup()
        EvaluationCycle.objects.create(faculty=self.jordan, semester=self.semester)
        with self.assertRaises(WorkflowDenied):
            self.signup(user=self.observer, assessment_id=assessment.pk, section_ids=[self.jordans.section_id])
        self.assertEqual(list(assessment.teaching_assignments.all()), [self.assignment])

    def test_model_validation_rejects_mismatched_faculty_and_cycle(self):
        with self.assertRaises(ValidationError):
            Assessment(faculty=self.jordan, cycle=self.cycle).full_clean()

    def test_database_allows_only_one_assessment_per_cycle_even_with_another_faculty(self):
        self.signup()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Assessment.objects.create(faculty=self.jordan, cycle=self.cycle)

    def test_invalid_status_is_rejected_by_database(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, status="complete")

    def test_assignment_failure_rolls_back_assessment_creation(self):
        manager = Assessment.teaching_assignments.related_manager_cls
        with patch.object(manager, "set", side_effect=RuntimeError("simulated storage failure")):
            with self.assertRaises(RuntimeError):
                self.signup()
        self.assertFalse(Assessment.objects.exists())

    def test_existing_form_saves_then_reloads_for_editing(self):
        self.client.force_login(self.owner)
        url = reverse("accounts:faculty_evaluation_signup")
        with patch("evaluations.services.timezone.now", return_value=self.now):
            response = self.client.post(url, {"course": self.course.pk, "sections": [self.assignment.section_id]})
            self.assertTrue(response.context["signup_submitted"])
            assessment = Assessment.objects.get()
            page = self.client.get(url)
            self.assertEqual(page.context["signup_assessment_id"], assessment.pk)
            self.assertEqual(page.context["selected_course"], str(self.course.pk))
            self.assertEqual(page.context["selected_sections"], [str(self.assignment.section_id)])
            self.assertContains(page, f'value="{self.course.pk}" selected')
            response = self.client.post(url, {
                "assessment_id": assessment.pk, "course": self.course.pk, "sections": [self.second.section_id],
            })
            self.assertTrue(response.context["signup_submitted"])
        self.assertEqual(Assessment.objects.count(), 1)
        self.assertEqual(list(assessment.teaching_assignments.all()), [self.second])
