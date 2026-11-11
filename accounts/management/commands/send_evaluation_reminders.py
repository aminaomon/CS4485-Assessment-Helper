"""Run daily via a cron job or Task Scheduler, or use AC's Send Reminders button."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.notifications import send_semester_reminders
from courses.models import Semester


class Command(BaseCommand):
    help = "Send idempotent faculty reminders on deadline checkpoints."

    def handle(self, *args, **options):
        today = timezone.localdate()
        count = 0
        for semester in Semester.objects.filter(ends_on__gte=today):
            count += send_semester_reminders(semester, today=today)
        self.stdout.write(f"Processed {count} faculty reminder(s).")
