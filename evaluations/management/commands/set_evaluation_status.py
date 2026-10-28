"""Apply an authorized workflow transition for one evaluation cycle."""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from evaluations.authorization import WorkflowDenied
from evaluations.models import Assessment, EvaluationCycle
from evaluations.services import StatusTransitionError, change_assessment_status


class Command(BaseCommand):
    help = "Change an Assessment status using the account and workflow permission checks."

    def add_arguments(self, parser):
        parser.add_argument("--cycle-id", type=int, required=True)
        parser.add_argument("--actor", required=True, help="Username of the account making this change.")
        parser.add_argument("--expected-status", choices=Assessment.Status.values, required=True)
        parser.add_argument(
            "--status",
            choices=Assessment.Status.values,
            required=True,
            help="Next workflow status; normal transition and observer-request checks apply.",
        )

    def handle(self, *args, **options):
        user_model = get_user_model()
        try:
            actor = user_model.objects.get(**{user_model.USERNAME_FIELD: options["actor"]})
        except user_model.DoesNotExist as exc:
            raise CommandError("The actor account does not exist.") from exc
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

        try:
            assessment = change_assessment_status(
                actor, assessment, options["status"], expected_status=options["expected_status"],
            )
        except (WorkflowDenied, StatusTransitionError) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Updated {cycle.faculty} / {cycle.semester} to {assessment.get_status_display()}."
            )
        )
