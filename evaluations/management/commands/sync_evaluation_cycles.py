from django.core.management.base import BaseCommand, CommandError
from courses.models import Semester
from evaluations.cycles import sync_cycles

class Command(BaseCommand):
    help = "Create rank-aware due evaluation cycles for a semester, without duplicating existing cycles."

    def add_arguments(self, parser):
        parser.add_argument("--semester", required=True, help="Semester code, e.g. 26f")

    def handle(self, *args, **options):
        try:
            semester = Semester.objects.get(code=options["semester"])
        except Semester.DoesNotExist:
            raise CommandError("Unknown semester code.") from None
        self.stdout.write(f"Created {sync_cycles(semester)} due cycle records.")
