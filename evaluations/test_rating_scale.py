"""Observation ratings use one 1–5 scale. The survey keeps its own words."""
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import WorkflowNotification
from evaluations.models import Assessment, ObservationReport
from evaluations.rating_scale import rating_label, rating_options
from evaluations.testing import WorkflowFixtures
from observations.models import ObserverRequest


class RatingScaleTests(TestCase):
    def test_five_point_scale_uses_every_word(self):
        self.assertEqual(rating_options(5), [
            (1, "1 - Very poor"), (2, "2 - Poor"), (3, "3 - Fair"), (4, "4 - Good"), (5, "5 - Excellent"),
        ])
        self.assertEqual(rating_label(4), "4 - Good")

    def test_other_maximums_label_only_the_ends(self):
        self.assertEqual(rating_options(7), [
            (1, "1 - Very poor"), (2, "2"), (3, "3"), (4, "4"), (5, "5"), (6, "6"), (7, "7 - Excellent"),
        ])
        self.assertEqual(rating_label(7, maximum=7), "7 - Excellent")
        self.assertEqual(rating_label(3, maximum=7), "3")


class RatingPageTests(WorkflowFixtures, TestCase):
    def test_observer_form_survey_and_reviews_show_the_words(self):
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            status=Assessment.Status.OBSERVATION_SCHEDULED, preferred_date=self.preferred_date,
        )
        ObserverRequest.objects.create(
            assessment=assessment, candidate=self.jordan, created_by=self.committee, status="accepted",
        )
        self.client.force_login(self.observer)
        form = self.client.get(reverse("accounts:observer_report", args=[assessment.pk]))
        self.assertContains(form, "1 - Very poor")
        self.assertContains(form, "5 - Excellent")
        self.assertContains(form, "1 is Very poor and 5 is Excellent.")

        ObservationReport.objects.create(
            assessment=assessment, observer=self.jordan, ratings={"Clarity of instruction": 4},
            comments="Clear examples.", observer_signature="Jordan Lee", observer_signed_at=timezone.now(),
        )
        submitted = self.client.get(reverse("accounts:observer_report", args=[assessment.pk]))
        self.assertContains(submitted, "4 - Good")

        self.client.force_login(self.committee)
        detail = self.client.get(reverse("accounts:committee_assessment_detail", args=[assessment.pk]))
        self.assertContains(detail, "4 - Good")

        assessment.status = Assessment.Status.SIGNATURE_PENDING
        assessment.save(update_fields=["status"])
        self.client.force_login(self.owner)
        review = self.client.get(reverse("accounts:evaluation_review"))
        self.assertContains(review, "4 - Good")

        assessment.status = Assessment.Status.COMPLETE
        assessment.save(update_fields=["status"])
        self.cycle.status = "complete"
        self.cycle.save(update_fields=["status"])
        survey = self.client.get(reverse("accounts:faculty_my_evaluations"))
        self.assertContains(survey, "1 · Very Difficult")
        self.assertContains(survey, "5 · Very Easy")
        self.assertContains(survey, "1 · Very poor")
        self.assertContains(survey, "5 · Excellent")
        self.assertContains(survey, "1 · Very Dissatisfied")
        self.assertContains(survey, "5 · Very Satisfied")
        self.assertContains(survey, ">N/A<")
        self.client.post(reverse("accounts:faculty_my_evaluations"), {
            "survey_key": f"observee-{self.cycle.pk}",
            "signup_ease": "4", "navigation_ease": "5", "document_access": "Yes",
            "notifications": "3", "forms_ease": "N/A", "status_tracking": "Yes",
            "technical_issues": "No", "satisfaction": "5",
        })
        self.assertFalse(WorkflowNotification.objects.filter(message__contains="not a valid choice").exists())
        from evaluations.models import SurveyResponse
        saved = SurveyResponse.objects.get(survey_key=f"observee-{self.cycle.pk}")
        self.assertEqual(saved.answers["notifications"], "3")
        self.assertEqual(saved.answers["forms_ease"], "N/A")

    def test_committee_can_rename_labels_for_the_semester(self):
        from evaluations.models import EvaluationTemplate, default_observation_criteria
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(reverse("accounts:committee_template", args=[self.semester.pk])).status_code, 403)
        self.client.force_login(self.committee)
        blank = self.client.post(reverse("accounts:committee_template", args=[self.semester.pk]), {
            "criteria_lines": "Clarity of instruction",
            "label_1": "", "label_2": "Poor", "label_3": "Fair", "label_4": "Good", "label_5": "Excellent",
        })
        self.assertEqual(blank.status_code, 200)
        self.assertFalse(EvaluationTemplate.objects.filter(semester=self.semester).exists())
        too_long = self.client.post(reverse("accounts:committee_template", args=[self.semester.pk]), {
            "criteria_lines": "Clarity of instruction",
            "label_1": "Very poor", "label_2": "Poor", "label_3": "x" * 41, "label_4": "Good", "label_5": "Excellent",
        })
        self.assertEqual(too_long.status_code, 200)
        saved = self.client.post(reverse("accounts:committee_template", args=[self.semester.pk]), {
            "criteria_lines": "\n".join(default_observation_criteria()),
            "label_1": "Very poor", "label_2": "Poor", "label_3": "Satisfactory", "label_4": "Good", "label_5": "Excellent",
        })
        self.assertEqual(saved.status_code, 302)
        template = EvaluationTemplate.objects.get(semester=self.semester)
        self.assertEqual(template.rating_labels["3"], "Satisfactory")
        self.assertEqual(template.maximum_rating, 5)
        assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course,
            status=Assessment.Status.OBSERVATION_SCHEDULED, preferred_date=self.preferred_date,
        )
        ObserverRequest.objects.create(
            assessment=assessment, candidate=self.jordan, created_by=self.committee, status="accepted",
        )
        self.client.force_login(self.observer)
        form = self.client.get(reverse("accounts:observer_report", args=[assessment.pk]))
        self.assertContains(form, "3 - Satisfactory")
