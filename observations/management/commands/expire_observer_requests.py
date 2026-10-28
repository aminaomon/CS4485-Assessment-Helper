from django.core.management.base import BaseCommand

from observations.services import expire_due_requests


class Command(BaseCommand):
    help = "Expire unanswered observer requests whose response deadline has passed."

    def handle(self, *args, **options):
        count = expire_due_requests()
        self.stdout.write(self.style.SUCCESS(f"Expired {count} observer request(s)."))
