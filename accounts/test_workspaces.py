import re
from urllib.parse import urlparse

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from evaluations.models import Assessment, SurveyConfiguration
from evaluations.services import enroll
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty

from . import roles
from .models import FacultyAccountLink


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class WorkspaceTests(WorkflowFixtures, TestCase):
    def setUp(self):
        self.admin_pages = [reverse("accounts:" + name) for name in (
            "admin_dashboard", "admin_faculty", "admin_faculty_create", "admin_accounts", "admin_account_create", "admin_courses", "admin_course_create", "admin_imports",
        )]
        self.committee_pages = [reverse("accounts:" + name) for name in (
            "committee_dashboard", "committee_cycles", "committee_cycle_create", "committee_assignments", "committee_reports",
        )]

    def test_administrator_pages_render_live_records(self):
        self.client.force_login(self.admin)
        for url in self.admin_pages:
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertEqual(page.status_code, 200)
                self.assertNotContains(page, "Alex Morgan")
        page = self.client.get(reverse("accounts:admin_dashboard"))
        self.assertEqual(page.context["faculty_count"], Faculty.objects.count())
        self.assertContains(page, self.taylor.display_name)

    def test_committee_pages_do_not_require_a_faculty_link(self):
        self.client.force_login(self.committee)
        self.assertFalse(FacultyAccountLink.objects.filter(account=self.committee).exists())
        for url in self.committee_pages:
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertEqual(page.status_code, 200)
        overview = self.client.get(reverse("accounts:committee_dashboard"))
        self.assertEqual(overview.context["awaiting_count"], 1)
        self.assertContains(overview, self.taylor.display_name)
        self.assertNotContains(overview, "6 faculty in this sample cycle")

    def test_management_routes_enforce_roles_and_login(self):
        for actor, denied in ((self.owner, self.admin_pages + self.committee_pages), (self.admin, self.committee_pages), (self.committee, self.admin_pages)):
            self.client.force_login(actor)
            for url in denied:
                with self.subTest(actor=actor, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
                    self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.client.logout()
        for url in self.admin_pages + self.committee_pages:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_add_faculty_persists_record_and_explicit_account_link(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("accounts:admin_faculty_create"), {
            "display_name": "New Faculty", "department": "Math", "school": "Science", "rank": "Lecturer",
            "last_completed_evaluation": "", "linked_account": self.unlinked.pk,
        })
        self.assertEqual(response.status_code, 302)
        faculty = Faculty.objects.get(display_name="New Faculty")
        self.assertEqual(FacultyAccountLink.objects.get(account=self.unlinked).faculty, faculty)
        self.assertContains(self.client.get(reverse("accounts:admin_faculty_detail", args=[faculty.pk])), "New Faculty")

    def test_add_faculty_cannot_reassign_an_already_linked_account(self):
        self.client.force_login(self.admin)
        before = Faculty.objects.count()
        response = self.client.post(reverse("accounts:admin_faculty_create"), {
            "display_name": "Wrong Link", "department": "Math", "rank": "Lecturer", "linked_account": self.owner.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertEqual(Faculty.objects.count(), before)
        self.assertEqual(FacultyAccountLink.objects.get(account=self.owner).faculty, self.taylor)

    def test_faculty_search_filters_saved_data(self):
        self.client.force_login(self.admin)
        page = self.client.get(reverse("accounts:admin_faculty"), {"q": "Taylor"})
        self.assertContains(page, self.taylor.display_name)
        self.assertNotContains(page, self.jordan.display_name)

    def test_account_creation_hashes_password_and_assigns_backend_roles(self):
        self.client.force_login(self.admin)
        password = "Test-only-created-user-4485!"
        response = self.client.post(reverse("accounts:admin_account_create"), {
            "username": "new.faculty", "email": "new@example.edu", "first_name": "New", "last_name": "Faculty",
            "password1": password, "password2": password, "account_roles": [roles.FACULTY],
        })
        self.assertEqual(response.status_code, 302)
        user = get_user_model().objects.get(username="new.faculty")
        self.assertTrue(user.check_password(password))
        self.assertFalse(user.is_staff)
        self.assertTrue(user.groups.filter(name=roles.FACULTY).exists())

    def test_account_edit_cannot_lock_out_current_administrator(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("accounts:admin_account_edit", args=[self.admin.pk]), {
            "username": self.admin.username, "is_active": "on", "account_roles": [roles.FACULTY],
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.groups.filter(name=roles.ADMINISTRATOR).exists())

    def test_course_editor_persists_real_catalog_changes(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("accounts:admin_course_edit", args=[self.course.pk]), {
            "subject_prefix": "CS", "course_number": "3300", "title": "Updated Catalog Title", "department": "CS", "school": "ECS", "course_level": "3000",
        })
        self.assertEqual(response.status_code, 302)
        self.course.refresh_from_db()
        self.assertEqual(self.course.title, "Updated Catalog Title")

    def test_survey_configuration_persists_and_updates_same_record(self):
        self.client.force_login(self.committee)
        url = reverse("accounts:committee_survey", args=[self.semester.pk])
        for question in ("First approved question?", "Revised approved question?"):
            response = self.client.post(url, {"system_experience": question, "overall_feedback": "What should improve?"})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(SurveyConfiguration.objects.count(), 1)
        survey = SurveyConfiguration.objects.get(semester=self.semester)
        self.assertEqual(survey.system_experience, "Revised approved question?")
        self.assertEqual(survey.updated_by, self.committee)
        self.assertEqual(response.url, url)  # saving returns to Manage survey to show the result
        overview = self.client.get(reverse("accounts:committee_dashboard"), {"semester": self.semester.pk})
        self.assertContains(overview, "Configured")
        self.assertContains(overview, "Manage Survey")
        edit_page = self.client.get(url)
        self.assertContains(edit_page, "Revised approved question?")

    def test_reports_csv_contains_current_backend_records(self):
        self.client.force_login(self.committee)
        response = self.client.get(reverse("accounts:committee_reports"), {"semester": self.semester.pk, "format": "csv"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertIn(self.taylor.display_name, response.content.decode())
        self.assertNotIn("Alex Morgan", response.content.decode())

    def test_evaluation_form_and_review_are_gated_by_actual_backend_phase(self):
        assessment = enroll(self.owner, self.course.pk, self.preferred_date, at=self.now)
        self.client.force_login(self.owner)
        for route in ("evaluation_form", "evaluation_review"):
            url = reverse("accounts:" + route)
            self.assertContains(self.client.get(url), "not available in the current workflow")
            self.assertEqual(self.client.post(url, {"status": "complete"}).status_code, 409)
        assessment.refresh_from_db()
        self.assertEqual(assessment.status, Assessment.Status.SIGNED_UP)

    def test_help_works_for_all_authenticated_roles(self):
        for actor in (self.owner, self.committee, self.admin):
            self.client.force_login(actor)
            self.assertContains(self.client.get(reverse("accounts:help")), "Help &amp; guidance")

    def test_password_recovery_uses_django_tokens_and_updates_password(self):
        self.owner.email = "taylor@example.edu"
        self.owner.set_password("Old-only-test-password-4485!")
        self.owner.save()
        response = self.client.post(reverse("accounts:password_reset"), {"email": self.owner.email})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 1)
        link = re.search(r'https?://[^\s]+', mail.outbox[0].body).group(0)
        page = self.client.get(urlparse(link).path, follow=True)
        self.assertContains(page, "Choose a new password")
        new_password = "New-only-test-password-4485!"
        response = self.client.post(page.request["PATH_INFO"], {"new_password1": new_password, "new_password2": new_password})
        self.assertEqual(response.status_code, 302)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.check_password(new_password))

    def test_unknown_email_does_not_disclose_accounts_or_send_mail(self):
        response = self.client.post(reverse("accounts:password_reset"), {"email": "unknown@example.edu"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 0)
