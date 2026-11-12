"""Reconcile semester KPIs and CSV output with fixed fictional saved records."""
import csv
from datetime import date
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from accounts import roles
from courses.models import Course, Semester
from faculty.models import Faculty
from observations.models import ObserverOffer, ObserverRequest

from .metrics import semester_kpis
from .models import Assessment, EvaluationCycle, SurveyResponse


class SemesterReportingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.semester = Semester.objects.create(
            code="26F", starts_on=date(2026, 8, 17), ends_on=date(2026, 12, 18),
        )
        cls.other_semester = Semester.objects.create(
            code="27S", starts_on=date(2027, 1, 11), ends_on=date(2027, 5, 14),
        )
        cls.committee = get_user_model().objects.create_user(username="report-committee")
        cls.committee.groups.add(Group.objects.get_or_create(name=roles.ASSESSMENT_COMMITTEE)[0])
        cls.respondent = get_user_model().objects.create_user(username="report-observee")
        cls.observer_account = get_user_model().objects.create_user(username="report-observer")
        cls.course = Course.objects.create(
            subject_prefix="CS", course_number="3300", title="Fictional reporting course",
            course_level=3, department="Computer Science",
        )
        cls.faculty = [
            Faculty.objects.create(display_name=name, department="Computer Science", rank=rank)
            for name, rank in (
                ("Fictional Assistant", "Assistant Professor"),
                ("Fictional Associate", "Associate Professor"),
                ("Fictional Professor", "Professor"),
                ("Fictional Lecturer", "Lecturer"),
            )
        ]
        cls.cycles = [
            EvaluationCycle.objects.create(
                faculty=faculty, semester=cls.semester, due_date=date(2026, 12, 18),
                status=status,
            )
            for faculty, status in zip(cls.faculty, ("active", "complete", "active", "due"))
        ]
        cls.assessments = [
            Assessment.objects.create(
                faculty=faculty, cycle=cycle, course=cls.course,
                preferred_date=date(2026, 11, 16), status=status,
                observation_missed=(index == 2),
            )
            for index, (faculty, cycle, status) in enumerate(zip(
                cls.faculty, cls.cycles, ("observer_assigned", "complete", "overdue"),
            ))
        ]
        cls.observer = Faculty.objects.create(
            display_name="Fictional Shared Observer", department="Computer Science", rank="Professor",
        )
        cls.confirmations = [
            ObserverRequest.objects.create(
                assessment=assessment, candidate=cls.observer,
                status="accepted", created_by=cls.committee,
            )
            for assessment in cls.assessments[:2]
        ]
        # Availability is an offer, not the observee's final observer selection.
        ObserverOffer.objects.create(
            assessment=cls.assessments[2], candidate=cls.observer,
            status="accepted", created_by=cls.committee,
        )
        SurveyResponse.objects.create(
            submitted_by=cls.respondent, faculty=cls.faculty[1],
            survey_key=f"observee-{cls.cycles[1].pk}", role="observee", answers={"satisfaction": "4"},
        )
        SurveyResponse.objects.create(
            submitted_by=cls.observer_account, faculty=cls.observer,
            survey_key=f"observer-{cls.confirmations[1].pk}", role="observer", answers={"satisfaction": "5"},
        )
        cls.other_faculty = Faculty.objects.create(
            display_name="Other semester only", department="Computer Science", rank="Professor",
        )
        other_cycle = EvaluationCycle.objects.create(
            faculty=cls.other_faculty, semester=cls.other_semester, status="complete",
        )
        other_assessment = Assessment.objects.create(
            faculty=cls.other_faculty, cycle=other_cycle, course=cls.course,
            status="complete", observation_missed=True,
        )
        ObserverRequest.objects.create(
            assessment=other_assessment, candidate=cls.faculty[0],
            status="accepted", created_by=cls.committee,
        )
        SurveyResponse.objects.create(
            submitted_by=cls.respondent, faculty=cls.other_faculty,
            survey_key=f"observee-{other_cycle.pk}", role="observee", answers={"satisfaction": "3"},
        )

    def test_saved_counts_and_rates_exclude_other_semesters_and_observer_surveys(self):
        kpis = semester_kpis(self.semester)
        expected = {
            "due": 4, "signed_up": 3, "participation_rate": 75.0,
            "observer_count": 1, "observer_utilization_rate": 33.3,
            "unmatched": 1, "missing_observations": 1,
            "survey_count": 1, "survey_completion_rate": 33.3,
            "recommendation_sufficiency_rate": 0.0, "eligibility_accuracy": None,
        }
        self.assertEqual({key: kpis[key] for key in expected}, expected)

    def test_available_offers_do_not_count_as_confirmed_observers(self):
        ObserverRequest.objects.filter(assessment__cycle__semester=self.semester).update(status="declined")
        self.assertTrue(ObserverOffer.objects.filter(status="accepted").exists())
        kpis = semester_kpis(self.semester)
        self.assertEqual((kpis["observer_count"], kpis["observer_utilization_rate"], kpis["unmatched"]), (0, 0.0, 3))

    def test_no_semester_or_empty_semester_returns_zero_rates(self):
        empty = Semester.objects.create(
            code="Empty 2028", starts_on=date(2028, 1, 10), ends_on=date(2028, 5, 12),
        )
        for semester in (None, empty):
            with self.subTest(semester=semester):
                kpis = semester_kpis(semester)
                self.assertEqual(kpis["rank_breakdown"], [])
                self.assertIsNone(kpis["eligibility_accuracy"])
                for key, value in kpis.items():
                    if key not in ("rank_breakdown", "eligibility_accuracy"):
                        self.assertEqual(value, 0, key)

    def test_due_cycles_without_signups_have_zero_rates(self):
        # A due population can exist without any assessment or survey denominator.
        empty = Semester.objects.create(
            code="Unenrolled 2028", starts_on=date(2028, 8, 21), ends_on=date(2028, 12, 15),
        )
        EvaluationCycle.objects.create(faculty=self.faculty[0], semester=empty)
        kpis = semester_kpis(empty)
        self.assertEqual((kpis["due"], kpis["signed_up"]), (1, 0))
        for key in ("participation_rate", "observer_utilization_rate", "survey_completion_rate", "recommendation_sufficiency_rate"):
            self.assertEqual(kpis[key], 0.0)

    def test_recommendation_sufficiency_caps_each_signup_at_five(self):
        counts = dict(zip((assessment.pk for assessment in self.assessments), (0, 3, 8)))
        # Eligibility itself has separate integration tests; isolate this formula's input counts.
        with patch("observations.matching.strict_recommendations", side_effect=lambda assessment: ([], counts[assessment.pk])):
            kpis = semester_kpis(self.semester)
        self.assertEqual(kpis["recommendation_sufficiency_rate"], 53.3)

    def test_rank_totals_reconcile_due_and_noncomplete_cycles(self):
        groups = {row["rank"]: row for row in semester_kpis(self.semester)["rank_breakdown"]}
        self.assertEqual(groups, {
            "Assistant Professor": {"rank": "Assistant Professor", "due": 1, "outstanding": 1, "outstanding_rate": 100.0},
            "Associate Professor": {"rank": "Associate Professor", "due": 1, "outstanding": 0, "outstanding_rate": 0.0},
            "Full Professor": {"rank": "Full Professor", "due": 1, "outstanding": 1, "outstanding_rate": 100.0},
            "Other faculty": {"rank": "Other faculty", "due": 1, "outstanding": 1, "outstanding_rate": 100.0},
        })

    def test_overview_and_reports_reconcile_the_selected_semester(self):
        self.client.force_login(self.committee)
        expected = semester_kpis(self.semester)
        for route in ("committee_dashboard", "committee_reports"):
            with self.subTest(route=route):
                page = self.client.get(reverse(f"accounts:{route}"), {"semester": self.semester.pk})
                self.assertEqual(page.status_code, 200)
                self.assertEqual(page.context["selected_semester"], self.semester)
                self.assertEqual(page.context["kpis"], expected)
                self.assertEqual(len(page.context["cycle_rows"]), 4)
                self.assertContains(page, "75.0")
                self.assertNotContains(page, self.other_faculty.display_name)

    def csv_rows(self):
        self.client.force_login(self.committee)
        response = self.client.get(reverse("accounts:committee_reports"), {
            "semester": self.semester.pk, "format": "csv",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        return list(csv.reader(StringIO(response.content.decode())))

    def test_csv_contains_all_selected_semester_records_and_saved_status(self):
        rows = self.csv_rows()
        self.assertEqual(rows[0], ["Faculty", "Semester", "Course", "Preferred day", "Status", "Next action"])
        self.assertEqual(len(rows), 5)
        by_name = {row[0]: row for row in rows[1:]}
        self.assertEqual(set(by_name), {faculty.display_name for faculty in self.faculty})
        self.assertTrue(all(len(row) == 6 and row[1] == "Fall 2026" for row in rows[1:]))
        self.assertEqual(by_name[self.faculty[1].display_name][2:], ["CS 3300", "2026-11-16", "Complete", "No action required"])
        self.assertEqual(by_name[self.faculty[3].display_name][2:], ["", "", "Not signed up", "Complete evaluation sign-up"])

    def test_csv_escapes_formula_prefixes_and_exports_beyond_one_page(self):
        dangerous_names = [prefix + "Fictional CSV" for prefix in ("=", "+", "-", "@", "\t", "\r", "\n")]
        for name in dangerous_names + [f"Extra fictional faculty {index}" for index in range(14)]:
            faculty = Faculty.objects.create(display_name=name, department="Computer Science", rank="Lecturer")
            EvaluationCycle.objects.create(faculty=faculty, semester=self.semester)
        rows = self.csv_rows()
        self.assertEqual(len(rows), 26)
        exported_names = {row[0] for row in rows[1:]}
        self.assertTrue(all("'" + name in exported_names for name in dangerous_names))
        self.assertNotIn(self.other_faculty.display_name, exported_names)
