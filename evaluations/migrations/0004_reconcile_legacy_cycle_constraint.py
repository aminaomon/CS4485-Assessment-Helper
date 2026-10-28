"""Older branches used the same 0002 name with a different cycle constraint."""

from django.db import migrations, models
from django.db.models import Count


def reconcile_cycle_constraint(apps, schema_editor):
    Assessment = apps.get_model("evaluations", "Assessment")
    with schema_editor.connection.cursor() as cursor:
        constraints = schema_editor.connection.introspection.get_constraints(cursor, Assessment._meta.db_table)
    if any(detail["unique"] and detail["columns"] == ["cycle_id"] for detail in constraints.values()):
        return
    duplicates = (
        Assessment.objects.using(schema_editor.connection.alias).values("cycle_id")
        .annotate(total=Count("pk")).filter(total__gt=1)
    )
    if duplicates.exists():
        raise RuntimeError("Multiple assessments share a cycle. Resolve these records before applying the unique-cycle constraint.")
    schema_editor.add_constraint(
        Assessment, models.UniqueConstraint(fields=["cycle"], name="assessment_unique_cycle"),
    )


class Migration(migrations.Migration):
    dependencies = [("evaluations", "0003_assessment_course_assessment_preferred_date_and_more")]
    operations = [migrations.RunPython(reconcile_cycle_constraint, migrations.RunPython.noop)]
