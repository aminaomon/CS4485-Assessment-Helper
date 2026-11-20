"""An observee can attach a PDF to the end-of-process survey."""
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from evaluations.models import Assessment, SurveyResponse
from evaluations.testing import WorkflowFixtures


def _answers():
    return {
        "survey_key": "",
        "signup_ease": "4", "navigation_ease": "5", "document_access": "Yes",
        "notifications": "3", "forms_ease": "N/A", "status_tracking": "Yes",
        "technical_issues": "No", "satisfaction": "5",
    }


class SurveyAttachmentTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.cycle.status = "complete"
        self.cycle.save(update_fields=["status"])
        self.assessment = Assessment.objects.create(
            faculty=self.taylor, cycle=self.cycle, course=self.course, status=Assessment.Status.COMPLETE,
        )

    def post(self, upload=None, user=None):
        self.client.force_login(user or self.owner)
        data = _answers()
        data["survey_key"] = f"observee-{self.cycle.pk}"
        if upload is not None:
            data["attachment"] = upload
        return self.client.post(reverse("accounts:faculty_my_evaluations"), data)

    def test_a_pdf_is_stored_and_the_committee_can_download_it(self):
        upload = SimpleUploadedFile("trouble.pdf", b"%PDF-1.4 trouble", content_type="application/pdf")
        self.post(upload)
        saved = SurveyResponse.objects.get(survey_key=f"observee-{self.cycle.pk}")
        self.assertTrue(saved.attachment.name.endswith(".pdf"))
        self.client.force_login(self.committee)
        page = self.client.get(reverse("accounts:committee_survey_response", args=[saved.pk]))
        self.assertContains(page, "Download attachment")
        download = self.client.get(reverse("accounts:committee_survey_attachment", args=[saved.pk]))
        self.assertEqual(download.status_code, 200)
        self.assertTrue(b"".join(download.streaming_content).startswith(b"%PDF-"))
        self.client.force_login(self.observer)
        self.assertEqual(self.client.get(reverse("accounts:committee_survey_attachment", args=[saved.pk])).status_code, 403)

    def test_a_non_pdf_is_rejected_and_a_blank_survey_still_saves(self):
        bad = SimpleUploadedFile("notes.txt", b"hello", content_type="text/plain")
        self.post(bad)
        self.assertFalse(SurveyResponse.objects.exists())
        huge = SimpleUploadedFile("big.pdf", b"%PDF-" + b"0" * (10 * 1024 * 1024), content_type="application/pdf")
        self.post(huge)
        self.assertFalse(SurveyResponse.objects.exists())
        self.post()
        saved = SurveyResponse.objects.get(survey_key=f"observee-{self.cycle.pk}")
        self.assertFalse(saved.attachment)
