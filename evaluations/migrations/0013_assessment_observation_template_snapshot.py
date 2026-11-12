from django.db import migrations, models
from django.utils import timezone


DEFAULT_CRITERIA = [
    "Lesson preparation and organization",
    "Clarity of instruction",
    "Student engagement",
    "Learning environment",
    "Feedback and assessment",
]
ASSIGNED_STATUSES = [
    "observer_assigned", "observation_scheduled", "form_pending",
    "signature_pending", "complete", "overdue",
]


def preserve_existing_templates(apps, schema_editor):
    Assessment = apps.get_model("evaluations", "Assessment")
    EvaluationTemplate = apps.get_model("evaluations", "EvaluationTemplate")
    ObservationReport = apps.get_model("evaluations", "ObservationReport")
    alias = schema_editor.connection.alias
    captured_at = timezone.now().isoformat()
    templates = {
        row.semester_id: row
        for row in EvaluationTemplate.objects.using(alias).all()
    }
    reports = {
        row.assessment_id: row
        for row in ObservationReport.objects.using(alias).all()
    }
    for assessment in Assessment.objects.using(alias).select_related("cycle").iterator():
        report = reports.get(assessment.pk)
        if report is not None:
            snapshot = {
                "criteria": list(report.ratings),
                "maximum_rating": None,
                "template_id": None,
                "template_updated_at": None,
                "captured_at": captured_at,
                "source": "legacy_report",
            }
        elif assessment.status in ASSIGNED_STATUSES:
            template = templates.get(assessment.cycle.semester_id)
            snapshot = {
                "criteria": list(template.criteria) if template else list(DEFAULT_CRITERIA),
                "maximum_rating": template.maximum_rating if template else 5,
                "template_id": template.pk if template else None,
                "template_updated_at": template.updated_at.isoformat() if template else None,
                "captured_at": captured_at,
                "source": "legacy_current_template",
            }
        else:
            continue
        Assessment.objects.using(alias).filter(pk=assessment.pk).update(observation_template_snapshot=snapshot)


class Migration(migrations.Migration):
    dependencies = [("evaluations", "0012_observation_issue_fields")]
    operations = [
        migrations.AddField(
            model_name="assessment",
            name="observation_template_snapshot",
            field=models.JSONField(blank=True, default=dict, editable=False),
        ),
        migrations.RunPython(preserve_existing_templates, migrations.RunPython.noop),
    ]
