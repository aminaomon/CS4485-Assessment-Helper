"""Parent rows group notices. The bell counts those rows, not every notice."""
from django.apps import apps
from django.core import mail
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import CommitteeAlert, WorkflowNotification
from accounts.notification_threads import backfill_threads, parse_dedupe_key
from accounts.notifications import notify_cycle_started, notify_observee
from evaluations.models import Assessment, EvaluationCycle, SurveyResponse
from evaluations.testing import WorkflowFixtures
from faculty.models import Faculty
from observations.models import ObserverRequest


class NoticeKeyTests(TestCase):
    def test_known_keys_name_a_lookup_and_unknown_keys_do_not(self):
        self.assertEqual(parse_dedupe_key("assessment:9:committee:ready")["audience"], "committee")
        self.assertEqual(parse_dedupe_key("assessment:9:observer:3:invited")["audience"], "observer")
        self.assertEqual(parse_dedupe_key("assessment:9:signed")["audience"], "observee")
        self.assertEqual(parse_dedupe_key("daily:1:4:2026-11-20:Sign-up reminder")["lookup"], "cycle")
        self.assertEqual(parse_dedupe_key("daily:1:observer-form:6:2026-11-20")["lookup"], "observer_request")
        self.assertEqual(parse_dedupe_key("daily:1:observee-4:2026-11-20:survey")["pk"], 4)
        self.assertEqual(parse_dedupe_key("daily:1:observer-6:2026-11-20:survey")["audience"], "observer")
        self.assertEqual(parse_dedupe_key("survey:12")["audience"], "committee")
        self.assertEqual(parse_dedupe_key("committee-alert:7")["audience"], "committee")
        self.assertEqual(parse_dedupe_key("committee-alert:7:resolved:20261120")["audience"], "observee")
        self.assertIsNone(parse_dedupe_key("browser-qa-1"))
        self.assertIsNone(parse_dedupe_key(""))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class NotificationThreadTests(WorkflowFixtures, TestCase):
    def test_helpers_store_the_cycle_and_do_not_duplicate_a_key(self):
        assessment = Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, status="signed_up")
        notify_observee(assessment, stage="ready", message="Candidates are ready.")
        notify_observee(assessment, stage="ready", message="Candidates are ready.")
        notice = WorkflowNotification.objects.get(dedupe_key=f"assessment:{assessment.pk}:ready")
        self.assertEqual(notice.cycle_id, self.cycle.pk)
        self.assertEqual(notice.audience, "observee")
        self.assertEqual(notice.kind, "event")

    def test_cycle_started_emails_faculty_and_committee_once(self):
        self.owner.email = "taylor@example.edu"
        self.owner.save(update_fields=["email"])
        self.committee.email = "committee@example.edu"
        self.committee.save(update_fields=["email"])
        with self.captureOnCommitCallbacks(execute=True):
            notify_cycle_started(self.cycle)
            notify_cycle_started(self.cycle)
        key = f"cycle:{self.cycle.pk}:started"
        rows = WorkflowNotification.objects.filter(dedupe_key=key)
        self.assertEqual(rows.count(), 2)
        self.assertEqual(set(rows.values_list("audience", flat=True)), {"observee", "committee"})
        self.assertTrue(all(row.kind == "opener" for row in rows))
        self.assertEqual(len(mail.outbox), 2)

        lonely = Faculty.objects.create(display_name="No Login", department="Computer Science", school="ECS", rank="Assistant Professor")
        other = EvaluationCycle.objects.create(faculty=lonely, semester=self.semester)
        before = len(mail.outbox)
        with self.captureOnCommitCallbacks(execute=True):
            notify_cycle_started(other)
        self.assertFalse(WorkflowNotification.objects.filter(dedupe_key=f"cycle:{other.pk}:started", audience="observee").exists())
        self.assertTrue(WorkflowNotification.objects.filter(dedupe_key=f"cycle:{other.pk}:started", audience="committee").exists())
        self.assertEqual(len(mail.outbox), before + 1)

    def test_backfill_places_old_keys_and_skips_missing_targets(self):
        assessment = Assessment.objects.create(faculty=self.taylor, cycle=self.cycle, status="signed_up")
        request = ObserverRequest.objects.create(
            assessment=assessment, candidate=self.jordan, created_by=self.committee, status="pending",
        )
        response = SurveyResponse.objects.create(
            submitted_by=self.owner, faculty=self.taylor, survey_key=f"observee-{self.cycle.pk}", role="observee", answers={},
        )
        alert = CommitteeAlert.objects.create(
            submitted_by=self.owner, faculty=self.taylor, assessment=assessment,
            category="other", subject="Question", message="Please take a look.",
        )
        samples = {
            f"assessment:{assessment.pk}:committee:ready": ("committee", "event"),
            f"assessment:{assessment.pk}:observer:{self.jordan.pk}:invited": ("observer", "event"),
            f"assessment:{assessment.pk}:signed": ("observee", "event"),
            f"daily:{self.semester.pk}:{self.cycle.pk}:2026-11-20:Sign-up reminder": ("observee", "reminder"),
            f"daily:{self.semester.pk}:observer-form:{request.pk}:2026-11-20": ("observer", "reminder"),
            f"daily:{self.semester.pk}:observee-{self.cycle.pk}:2026-11-20:survey": ("observee", "reminder"),
            f"daily:{self.semester.pk}:observer-{request.pk}:2026-11-20:survey": ("observer", "reminder"),
            f"survey:{response.pk}": ("committee", "event"),
            f"committee-alert:{alert.pk}": ("committee", "event"),
            f"committee-alert:{alert.pk}:resolved:20261120120000": ("observee", "event"),
            "not-a-real-key": None,
            "assessment:999999:committee:gone": None,
        }
        for index, key in enumerate(samples):
            WorkflowNotification.objects.create(
                recipient=self.committee, title="Old", message="Old notice", dedupe_key=key,
            )
        backfill_threads(apps)
        for key, expected in samples.items():
            notice = WorkflowNotification.objects.get(dedupe_key=key)
            if expected is None:
                self.assertIsNone(notice.cycle_id, key)
            else:
                self.assertEqual(notice.cycle_id, self.cycle.pk, key)
                self.assertEqual((notice.audience, notice.kind), expected, key)

    def test_bell_counts_cycles_and_the_inbox_lists_each_notice(self):
        cycles = []
        for index in range(50):
            faculty = Faculty.objects.create(
                display_name=f"Faculty {index}", department="Computer Science", school="ECS", rank="Assistant Professor",
            )
            row = EvaluationCycle.objects.create(faculty=faculty, semester=self.semester)
            if index == 0:
                Assessment.objects.create(faculty=faculty, cycle=row, status="signed_up")
            WorkflowNotification.objects.create(
                recipient=self.committee, title="Update", message=f"Step {index}",
                dedupe_key=f"row-{index}", cycle=row, audience="committee", kind="event",
            )
            cycles.append(row)
        WorkflowNotification.objects.create(
            recipient=self.committee, title="Another", message="Also new",
            dedupe_key="row-extra", cycle=cycles[0], audience="committee", kind="event",
        )
        self.client.force_login(self.committee)
        home = self.client.get(reverse("accounts:committee_dashboard"))
        self.assertContains(home, 'class="notif-count">50<')
        with CaptureQueriesContext(connection) as ctx:
            page = self.client.get(reverse("accounts:notifications"))
        self.assertLessEqual(len(ctx), 40)
        self.assertEqual(page.content.count(b"inbox-card"), 25)
        self.assertContains(page, "Page 1 of 2")
        self.assertContains(page, "Step 0")
        self.assertContains(page, "Also new")
        self.assertContains(page, "1 earlier")
        self.assertContains(page, "Needs action")
        self.assertContains(page, "2 new")

        self.client.force_login(self.observer)
        self.client.post(reverse("accounts:notification_thread_read", args=[cycles[0].pk, "committee"]))
        self.assertEqual(WorkflowNotification.objects.filter(recipient=self.committee, cycle=cycles[0], read_at__isnull=True).count(), 2)
        self.client.force_login(self.committee)
        self.client.post(reverse("accounts:notification_thread_read", args=[cycles[0].pk, "committee"]))
        self.assertFalse(WorkflowNotification.objects.filter(recipient=self.committee, cycle=cycles[0], read_at__isnull=True).exists())
