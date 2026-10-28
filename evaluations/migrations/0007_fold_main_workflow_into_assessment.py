"""Fold the main-branch signup table into Assessment.

origin/main stored section choices on EvaluationSignup and replaced the cycle
statuses due/active/complete. This branch keeps those cycle statuses and stores
the workflow on Assessment. Any signup saved on main becomes an Assessment when
that cycle does not already have one.
"""

from django.db import migrations, models
from django.db.models import Q


CYCLE_TO_LEGACY = {
    "signup_due": "due",
    "overdue": "due",
    "signup_complete": "active",
    "observer_requested": "active",
    "scheduled": "active",
    "form_pending": "active",
    "signature_pending": "active",
    "complete": "complete",
    "due": "due",
    "active": "active",
}

ASSESSMENT_FROM_CYCLE = {
    "signup_due": "signed_up",
    "signup_complete": "signed_up",
    "observer_requested": "requested",
    "scheduled": "observation_scheduled",
    "form_pending": "form_pending",
    "signature_pending": "signature_pending",
    "complete": "complete",
    "overdue": "overdue",
    "due": "signed_up",
    "active": "signed_up",
}


def fold_main_workflow(apps, schema_editor):
    EvaluationCycle = apps.get_model("evaluations", "EvaluationCycle")
    EvaluationSignup = apps.get_model("evaluations", "EvaluationSignup")
    Assessment = apps.get_model("evaluations", "Assessment")
    Section = apps.get_model("courses", "Section")
    TeachingAssignment = apps.get_model("courses", "TeachingAssignment")

    for signup in EvaluationSignup.objects.select_related("evaluation_cycle"):
        cycle = signup.evaluation_cycle
        if Assessment.objects.filter(cycle_id=cycle.pk).exists():
            continue
        section_ids = list(signup.sections.values_list("pk", flat=True))
        course_id = None
        if section_ids:
            course_id = Section.objects.filter(pk=section_ids[0]).values_list("course_id", flat=True).first()
        assessment = Assessment.objects.create(
            faculty_id=cycle.faculty_id,
            cycle_id=cycle.pk,
            course_id=course_id,
            status=ASSESSMENT_FROM_CYCLE.get(cycle.status, "signed_up"),
        )
        if section_ids:
            assignment_ids = TeachingAssignment.objects.filter(
                faculty_id=cycle.faculty_id, section_id__in=section_ids,
            ).values_list("pk", flat=True)
            assessment.teaching_assignments.set(assignment_ids)

    unknown = set(EvaluationCycle.objects.values_list("status", flat=True)) - set(CYCLE_TO_LEGACY)
    if unknown:
        raise RuntimeError(
            "Unrecognized evaluation cycle status: " + ", ".join(sorted(unknown)) + "."
        )
    for current, legacy in CYCLE_TO_LEGACY.items():
        if current != legacy:
            EvaluationCycle.objects.filter(status=current).update(status=legacy)


def unfold_main_workflow(apps, schema_editor):
    EvaluationCycle = apps.get_model("evaluations", "EvaluationCycle")
    EvaluationCycle.objects.filter(status="due").update(status="signup_due")
    EvaluationCycle.objects.filter(status="active").update(status="observer_requested")


class Migration(migrations.Migration):
    dependencies = [
        ("evaluations", "0006_assessment_workflow_statuses"),
        ("evaluations", "0002_evaluation_workflow"),
    ]

    operations = [
        migrations.RemoveConstraint(model_name="evaluationcycle", name="cycle_valid_status"),
        migrations.RunPython(fold_main_workflow, unfold_main_workflow),
        migrations.AlterField(
            model_name="evaluationcycle",
            name="status",
            field=models.CharField(
                choices=[("due", "Due"), ("active", "Active"), ("complete", "Complete")],
                default="due",
                max_length=30,
            ),
        ),
        migrations.AddConstraint(
            model_name="evaluationcycle",
            constraint=models.CheckConstraint(
                condition=Q(status__in=["due", "active", "complete"]),
                name="cycle_valid_status",
            ),
        ),
        migrations.DeleteModel(name="EvaluationSignup"),
    ]
