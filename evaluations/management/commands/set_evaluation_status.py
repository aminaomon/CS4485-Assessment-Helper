"""Set the saved assessment status for one evaluation cycle."""

from django.core.management.base import BaseCommand, CommandError

from evaluations.models import Assessment, EvaluationCycle


class Command(BaseCommand):
    help = "Set the Assessment status for one evaluation cycle."

    def add_arguments(self, parser):
        parser.add_argument("--cycle-id", type=int, required=True)
        parser.add_argument(
            "--status",
            choices=Assessment.Status.values,
            required=True,
            help="Assessment status to show in the faculty and committee workspaces.",
        )

    def handle(self, *args, **options):
        try:
            cycle = EvaluationCycle.objects.select_related("faculty", "semester").get(
                cycle_id=options["cycle_id"]
            )
        except EvaluationCycle.DoesNotExist as exc:
            raise CommandError(f"No evaluation cycle exists with id {options['cycle_id']}.") from exc
        try:
            assessment = cycle.assessment
        except Assessment.DoesNotExist as exc:
            raise CommandError("This cycle has no saved sign-up yet.") from exc

        assessment.status = options["status"]
        assessment.save(update_fields=["status", "updated_at"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Updated {cycle.faculty} / {cycle.semester} to {assessment.get_status_display()}."
            )
        )
