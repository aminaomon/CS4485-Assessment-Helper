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
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn(self.owner.email, mail.outbox[0].to)

        lonely = Faculty.objects.create(display_name="No Login", department="Computer Science", school="ECS", rank="Assistant Professor")
        other = EvaluationCycle.objects.create(faculty=lonely, semester=self.semester)
        before = len(mail.outbox)
        with self.captureOnCommitCallbacks(execute=True):
            notify_cycle_started(other)
        self.assertFalse(WorkflowNotification.objects.filter(dedupe_key=f"cycle:{other.pk}:started", audience="observee").exists())
        self.assertTrue(WorkflowNotification.objects.filter(dedupe_key=f"cycle:{other.pk}:started", audience="committee").exists())
        self.assertEqual(len(mail.outbox), before)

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
        for index in range(60):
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
        self.assertContains(home, 'class="notif-count">60<')
        with CaptureQueriesContext(connection) as ctx:
            page = self.client.get(reverse("accounts:notifications"))
        self.assertLessEqual(len(ctx), 40)
        self.assertEqual(page.content.count(b"inbox-card"), 50)
        self.assertContains(page, "Page 1 of 2")
        self.assertContains(page, "Step 0")
        self.assertContains(page, "Also new")
        self.assertContains(page, "Earlier updates (1)")
        self.assertContains(page, "Needs action")
        self.assertContains(page, "2 new")

        self.client.force_login(self.observer)
        self.client.post(reverse("accounts:notification_thread_read", args=[cycles[0].pk, "committee"]))
        self.assertEqual(WorkflowNotification.objects.filter(recipient=self.committee, cycle=cycles[0], read_at__isnull=True).count(), 2)
        self.client.force_login(self.committee)
        self.client.post(reverse("accounts:notification_thread_read", args=[cycles[0].pk, "committee"]))
        self.assertFalse(WorkflowNotification.objects.filter(recipient=self.committee, cycle=cycles[0], read_at__isnull=True).exists())

    def test_inbox_pages_keep_the_bell_count_and_mark_all_read(self):
        for index in range(120):
            faculty = Faculty.objects.create(
                display_name=f"Paged {index}", department="Computer Science", school="ECS", rank="Assistant Professor",
            )
            row = EvaluationCycle.objects.create(faculty=faculty, semester=self.semester)
            WorkflowNotification.objects.create(
                recipient=self.committee, title="Update", message=f"Row {index}",
                dedupe_key=f"page-{index}", cycle=row, audience="committee", kind="event",
            )
        self.client.force_login(self.committee)
        page1 = self.client.get(reverse("accounts:notifications"))
        self.assertEqual(page1.content.count(b"inbox-card"), 50)
        self.assertContains(page1, "Page 1 of 3")
        page3 = self.client.get(reverse("accounts:notifications"), {"page": 3})
        self.assertEqual(page3.content.count(b"inbox-card"), 20)
        self.assertContains(page3, 'class="notif-count">120<')
        self.client.post(reverse("accounts:notification_read_all"))
        self.assertFalse(WorkflowNotification.objects.filter(recipient=self.committee, read_at__isnull=True).exists())

    def test_bulk_sync_sends_one_digest_instead_of_one_email_per_cycle(self):
        from django.contrib.auth import get_user_model
        from django.contrib.auth.models import Group
        from accounts import roles
        second = get_user_model().objects.create_user("committee-two", email="c2@example.edu")
        second.groups.add(Group.objects.get_or_create(name=roles.ASSESSMENT_COMMITTEE)[0])
        self.committee.email = "c1@example.edu"
        self.committee.save(update_fields=["email"])
        for person in (self.taylor, self.jordan, self.other):
            person.last_completed_evaluation = self.semester.ends_on
            person.save(update_fields=["last_completed_evaluation"])
        for index in range(5):
            Faculty.objects.create(
                display_name=f"Due {index}", department="Computer Science", school="ECS", rank="Assistant Professor",
            )
        self.client.force_login(self.committee)
        self.client.post(reverse("accounts:committee_sync_cycles"), {"semester_id": self.semester.pk})
        self.assertEqual(WorkflowNotification.objects.filter(recipient=self.committee, audience="committee", kind="opener").count(), 5)
        self.assertEqual(WorkflowNotification.objects.filter(recipient=second, audience="committee", kind="opener").count(), 5)
        digest = [item for item in mail.outbox if item.subject == "Assessment Helper: Evaluation cycles started"]
        self.assertEqual(sorted(item.to[0] for item in digest), ["c1@example.edu", "c2@example.edu"])
        self.assertEqual(digest[0].body, "5 evaluation cycles started for Current term.")
        self.assertEqual(len(mail.outbox), 2)

    def test_history_runs_from_today_backward(self):
        from datetime import datetime, time, timedelta

        from django.utils import timezone

        from accounts.notification_threads import history_label

        today = timezone.localdate()
        noon = timezone.make_aware(datetime.combine(today, time(15, 0)))
        self.assertEqual(history_label(noon, today), "Today")
        self.assertEqual(history_label(noon - timedelta(days=1), today), "Yesterday")
        self.assertEqual(history_label(noon - timedelta(days=2), today), "Day before yesterday")
        week_start = today - timedelta(days=today.weekday())
        if (today - week_start).days > 2:
            monday = timezone.make_aware(datetime.combine(week_start, time(15, 0)))
            self.assertEqual(history_label(monday, today), "Earlier this week")
        last_week_day = week_start - timedelta(days=7)
        last_week = timezone.make_aware(datetime.combine(last_week_day, time(15, 0)))
        self.assertEqual(history_label(last_week, today), "Last week")
        older_in_month = week_start - timedelta(days=8)
        if older_in_month.year == today.year and older_in_month.month == today.month:
            month_day = timezone.make_aware(datetime.combine(older_in_month, time(15, 0)))
            self.assertEqual(history_label(month_day, today), "This month")

        older = self.make_faculty("Older Person")
        newer = self.make_faculty("Newer Person")
        old_cycle = EvaluationCycle.objects.create(faculty=older, semester=self.semester)
        new_cycle = EvaluationCycle.objects.create(faculty=newer, semester=self.semester)
        old = WorkflowNotification.objects.create(
            recipient=self.committee, title="Old update", message="From yesterday",
            dedupe_key="hist-old", cycle=old_cycle, audience="committee", kind="event",
        )
        new = WorkflowNotification.objects.create(
            recipient=self.committee, title="New update", message="From today",
            dedupe_key="hist-new", cycle=new_cycle, audience="committee", kind="event",
        )
        prior = WorkflowNotification.objects.create(
            recipient=self.committee, title="Prior update", message="From last week",
            dedupe_key="hist-prior", cycle=new_cycle, audience="committee", kind="event",
        )
        old.created_at = noon - timedelta(days=1)
        new.created_at = noon
        prior.created_at = last_week
        old.save(update_fields=["created_at"])
        new.save(update_fields=["created_at"])
        prior.save(update_fields=["created_at"])

        self.client.force_login(self.committee)
        body = self.client.get(reverse("accounts:notifications")).content.decode()
        self.assertLess(body.index(">Today<"), body.index(">Yesterday<"))
        self.assertLess(body.index("Newer Person"), body.index("Older Person"))
        self.assertLess(body.index(">Last week<"), body.index(">Yesterday<"))
        self.assertIn("From last week", body)
