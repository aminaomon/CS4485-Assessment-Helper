"""Academic eligibility checks against a separately labelled fictional dataset."""

import json
from datetime import date, datetime, timezone
from pathlib import Path

from django.apps import apps
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from courses.models import Course, Section, Semester, TeachingAssignment
from faculty.models import Faculty

from .eligibility import EligibilityPolicy, assess_observer_eligibility


DATASET = json.loads(
    (Path(__file__).parent / "fixtures" / "observer_eligibility_cases.json").read_text(encoding="utf-8")
)


class ObserverEligibilityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.contexts = {}
        for number, case in enumerate(DATASET["cases"], start=1):
            cls.contexts[case["id"]] = cls._create_case(number, case)

    @classmethod
    def _create_case(cls, number, case):
        defaults = DATASET["defaults"]
        observee = Faculty.objects.create(
            display_name=f"Fictional Observee {number}", rank="Assistant Professor",
            **(defaults["observee"] | case.get("observee", {})),
        )
        target = Course.objects.create(
            subject_prefix="TEST", course_number="3300", title=f"Fictional Target {number}",
            **(defaults["target"] | case.get("target", {})),
        )
        candidate = observee if case.get("self") else Faculty.objects.create(
            display_name=f"Fictional Candidate {number}", rank="Associate Professor",
            **(defaults["candidate"] | case.get("candidate", {})),
        )
        assignments = []
        for index, row in enumerate(case["history"], start=1):
            semester = Semester.objects.create(
                code=f"EL{number:03d}-{index:02d}",
                starts_on=date.fromisoformat(row.get("starts_on", "2026-08-17")),
                ends_on=date.fromisoformat(row.get("ends_on", "2026-12-11")),
            )
            course = Course.objects.create(
                subject_prefix="TEST", course_number="3300",
                title=f"Fictional History {number}-{index}",
                school=row.get("school", "ECS"),
                department=row.get("department", "Computer Science"),
                course_level=row.get("course_level", 3000),
            )
            section = Section.objects.create(course=course, semester=semester, number="001")
            assignments.append(TeachingAssignment.objects.create(faculty=candidate, section=section))
        return {
            "observee": observee, "target": target, "candidate": candidate,
            "assignments": assignments,
            "as_of": date.fromisoformat(case.get("as_of", defaults["as_of"])),
            "policy": EligibilityPolicy(organization=case.get("organization", defaults["organization"])),
        }

    def evaluate(self, context=None, candidates=None, **changes):
        context = context or self.contexts["recent_matching_history"]
        values = {
            "as_of": context["as_of"], "policy": context["policy"],
        } | changes
        return assess_observer_eligibility(
            context["observee"], context["target"],
            [context["candidate"]] if candidates is None else candidates,
            **values,
        )

    def _check_labelled_case(self, case):
        context = self.contexts[case["id"]]
        result = self.evaluate(context)
        self.assertEqual(len(result.decisions), 1)
        decision = result.decisions[0]
        self.assertEqual(decision.faculty_id, context["candidate"].pk)
        self.assertEqual(decision.status, case["expected"])
        self.assertEqual(decision.schedule_status, "not_checked")
        if "reason" in case:
            self.assertIn(case["reason"], decision.reasons)
        if case["expected"] == "eligible":
            self.assertEqual(decision.reasons, ())
            self.assertEqual(len(decision.evidence_assignment_ids), case["evidence_count"])
        else:
            self.assertEqual(decision.evidence_assignment_ids, ())
        self.assertEqual(
            result.cutoff,
            date.fromisoformat(case.get("expected_cutoff", "2024-11-04")),
        )
        self.assertEqual(result.observee_id, context["observee"].pk)
        self.assertEqual(result.course_id, context["target"].pk)
        self.assertEqual(result.as_of, context["as_of"])

    def test_empty_explicit_pool_returns_no_candidates(self):
        result = self.evaluate(candidates=[])
        self.assertEqual(result.decisions, ())
        self.assertEqual(result.eligible_ids, ())

    def test_only_the_supplied_candidate_pool_is_assessed(self):
        candidate = self.contexts["recent_matching_history"]["candidate"]
        result = self.evaluate(candidates=[candidate])
        self.assertEqual([row.faculty_id for row in result.decisions], [candidate.pk])

    def test_duplicate_instances_and_generator_do_not_duplicate_candidates(self):
        context = self.contexts["recent_matching_history"]
        candidate = context["candidate"]
        second_instance = Faculty.objects.get(pk=candidate.pk)
        result = self.evaluate(candidates=(row for row in [candidate, second_instance, candidate]))
        self.assertEqual(result.eligible_ids, (candidate.pk,))

    def test_input_order_is_preserved_after_deduplication(self):
        first = self.contexts["recent_matching_history"]["candidate"]
        second = self.contexts["same_school_other_department"]["candidate"]
        result = self.evaluate(candidates=[second, first, second])
        self.assertEqual([row.faculty_id for row in result.decisions], [second.pk, first.pk])

    def _matching_pool(self, count):
        context = self.contexts["recent_matching_history"]
        section = context["assignments"][0].section
        rows = []
        for index in range(count):
            candidate = Faculty.objects.create(
                display_name=f"Fictional Pool Candidate {index}", rank="Full Professor",
                school="ECS", department="Computer Science",
            )
            TeachingAssignment.objects.create(faculty=candidate, section=section)
            rows.append(candidate)
        return rows

    def test_small_pool_returns_every_proven_candidate(self):
        pool = self._matching_pool(3)
        self.assertEqual(self.evaluate(candidates=pool).eligible_ids, tuple(row.pk for row in pool))

    def test_large_pool_is_not_reduced_to_random_five(self):
        pool = self._matching_pool(8)
        result = self.evaluate(candidates=pool)
        self.assertEqual(result.eligible_ids, tuple(row.pk for row in pool))
        self.assertEqual(len(result.eligible), 8)

    def test_bulk_query_count_does_not_grow_with_candidate_count(self):
        pool = self._matching_pool(30)
        with CaptureQueriesContext(connection) as one:
            self.evaluate(candidates=pool[:1])
        with CaptureQueriesContext(connection) as many:
            self.evaluate(candidates=pool)
        self.assertEqual(len(one), len(many))
        self.assertLessEqual(len(many), 4)
        self.assertTrue(all(query["sql"].lstrip().upper().startswith("SELECT") for query in many))

    def test_queryset_input_uses_bounded_queries(self):
        pool = self._matching_pool(12)
        candidates = Faculty.objects.filter(pk__in=[row.pk for row in pool]).order_by("pk")
        with CaptureQueriesContext(connection) as queries:
            result = self.evaluate(candidates=candidates)
        self.assertEqual(result.eligible_ids, tuple(row.pk for row in pool))
        self.assertLessEqual(len(queries), 5)

    def test_evidence_ids_name_only_qualifying_assignments(self):
        context = self.contexts["known_match_overrides_unrelated_unknown"]
        decision = self.evaluate(context).decisions[0]
        self.assertEqual(decision.evidence_assignment_ids, (context["assignments"][1].pk,))

    def test_multiple_matching_sections_keep_one_candidate_and_all_evidence(self):
        context = self.contexts["two_matching_assignments_keep_evidence"]
        result = self.evaluate(context, candidates=[context["candidate"], context["candidate"]])
        self.assertEqual(len(result.decisions), 1)
        self.assertEqual(
            set(result.decisions[0].evidence_assignment_ids),
            {row.pk for row in context["assignments"]},
        )

    def test_repeated_calls_return_the_same_result(self):
        pool = [context["candidate"] for context in self.contexts.values()]
        self.assertEqual(self.evaluate(candidates=pool), self.evaluate(candidates=pool))

    def test_status_partitions_include_each_decision_once(self):
        keys = ["recent_matching_history", "different_school", "no_teaching_records"]
        pool = [self.contexts[key]["candidate"] for key in keys]
        result = self.evaluate(candidates=pool)
        self.assertEqual([row.faculty_id for row in result.eligible], [pool[0].pk])
        self.assertEqual([row.faculty_id for row in result.ineligible], [pool[1].pk])
        self.assertEqual([row.faculty_id for row in result.review_required], [pool[2].pk])

    def test_database_state_is_unchanged(self):
        models = list(apps.get_models())
        before = {model._meta.label: list(model.objects.order_by("pk").values()) for model in models}
        self.evaluate(candidates=[context["candidate"] for context in self.contexts.values()])
        after = {model._meta.label: list(model.objects.order_by("pk").values()) for model in models}
        self.assertEqual(before, after)

    def test_saved_faculty_values_override_unsaved_edits(self):
        context = self.contexts["different_school"]
        context["candidate"].school = "ECS"
        decision = self.evaluate(context).decisions[0]
        self.assertEqual(decision.status, "ineligible")
        self.assertIn("organization_mismatch", decision.reasons)

    def test_saved_target_values_override_unsaved_edits(self):
        context = self.contexts["unknown_target_level_not_inferred"]
        context["target"].course_level = 3000
        self.assertEqual(self.evaluate(context).decisions[0].status, "review_required")

    def test_policy_is_required(self):
        context = self.contexts["recent_matching_history"]
        with self.assertRaises(TypeError):
            assess_observer_eligibility(
                context["observee"], context["target"], [context["candidate"]], as_of=context["as_of"],
            )

    def test_invalid_policy_organization_is_rejected(self):
        for organization in ("faculty", "School", "", None):
            with self.subTest(organization=organization), self.assertRaises((TypeError, ValueError)):
                self.evaluate(policy=EligibilityPolicy(organization=organization))

    def test_history_window_requires_positive_integer_years(self):
        for years in (True, False, 0, -1, "2", 2.0, None):
            with self.subTest(years=years), self.assertRaises(ValueError):
                EligibilityPolicy(organization="school", history_years=years)

    def test_custom_history_window_changes_the_reference_cutoff(self):
        context = self.contexts["recent_experience_after_teaching_break"]
        self.assertEqual(self.evaluate(context).decisions[0].status, "eligible")
        result = self.evaluate(context, policy=EligibilityPolicy(organization="school", history_years=1))
        self.assertEqual(result.cutoff, date(2025, 11, 4))
        self.assertEqual(result.decisions[0].status, "ineligible")

    def test_reference_date_must_allow_the_complete_history_window(self):
        for value in (date(1, 1, 1), date(2, 12, 31)):
            with self.subTest(value=value), self.assertNumQueries(0), self.assertRaises(ValueError):
                self.evaluate(as_of=value)

    def test_reference_date_must_be_an_explicit_date(self):
        for value in (None, "2026-11-04", datetime(2026, 11, 4, tzinfo=timezone.utc), True):
            with self.subTest(value=value), self.assertRaises((TypeError, ValueError)):
                self.evaluate(as_of=value)

    def test_unsaved_candidate_is_rejected(self):
        with self.assertRaises((TypeError, ValueError)):
            self.evaluate(candidates=[Faculty(display_name="Fictional Unsaved")])

    def test_unsaved_observee_and_target_are_rejected(self):
        context = self.contexts["recent_matching_history"]
        values = (
            (Faculty(display_name="Fictional Unsaved Observee"), context["target"]),
            (context["observee"], Course(subject_prefix="TEST", course_number="3300", title="Fictional Unsaved Course")),
        )
        for observee, course in values:
            with self.subTest(model=type(observee).__name__), self.assertNumQueries(0), self.assertRaises(ValueError):
                assess_observer_eligibility(
                    observee, course, [context["candidate"]], as_of=context["as_of"], policy=context["policy"],
                )

    def test_deleted_observee_course_and_candidate_are_rejected(self):
        for number, key in enumerate(("observee", "target", "candidate"), start=900):
            context = self._create_case(number, {"history": []})
            record = context[key]
            type(record).objects.filter(pk=record.pk).delete()
            with self.subTest(record=key), self.assertRaises(ValueError):
                self.evaluate(context)

    def test_mixed_database_aliases_are_rejected_before_connecting(self):
        for key in ("observee", "target", "candidate"):
            context = self.contexts["recent_matching_history"]
            record = context[key]
            original = record._state.db
            record._state.db = "unconfigured_eligibility_alias"
            try:
                with self.subTest(record=key), self.assertNumQueries(0), self.assertRaises(ValueError):
                    self.evaluate(context)
            finally:
                record._state.db = original

    def test_candidate_ids_do_not_replace_faculty_records(self):
        candidate = self.contexts["recent_matching_history"]["candidate"]
        for value in (candidate.pk, str(candidate.pk), None, True):
            with self.subTest(value=value), self.assertRaises((TypeError, ValueError)):
                self.evaluate(candidates=[value])


def _labelled_test(case):
    def check(self):
        self._check_labelled_case(case)
    check.__doc__ = f"Fictional reference case: {case['id']}."
    return check


for _case in DATASET["cases"]:
    setattr(ObserverEligibilityTests, f"test_reference_{_case['id']}", _labelled_test(_case))
