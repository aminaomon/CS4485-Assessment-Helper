"""Set an evaluation workflow status for a reviewed cycle."""

from django.core.management.base import BaseCommand, CommandError

from evaluations.models import EvaluationCycle


class Command(BaseCommand):
    help = "Set one EvaluationCycle to a supported workflow status."

    def add_arguments(self, parser):
        parser.add_argument("--cycle-id", type=int, required=True)
        parser.add_argument(
            "--status",
            choices=EvaluationCycle.Status.values,
            required=True,
            help="The reviewed status to display in the Faculty workspace.",
        )

    def handle(self, *args, **options):
        try:
            cycle = EvaluationCycle.objects.select_related("faculty", "semester").get(
                cycle_id=options["cycle_id"]
            )
        except EvaluationCycle.DoesNotExist as exc:
            raise CommandError(f"No evaluation cycle exists with id {options['cycle_id']}.") from exc

        cycle.status = options["status"]
        cycle.save(update_fields=["status"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Updated {cycle.faculty} / {cycle.semester} to {cycle.get_status_display()}."
            )
        )
