"""Adopt an earlier observer_request table after migrate --fake-initial."""

from copy import copy

from django.db import migrations
from django.db.models import Count, F


def reconcile_request_schema(apps, schema_editor):
    ObserverRequest = apps.get_model("observations", "ObserverRequest")
    rows = ObserverRequest.objects.using(schema_editor.connection.alias)
    if rows.filter(created_by_id__isnull=True).exists():
        raise RuntimeError("Observer requests without a creator require review before schema reconciliation.")
    if rows.filter(candidate_id=F("assessment__faculty_id")).exists():
        raise RuntimeError("A self-addressed observer request requires review before schema reconciliation.")
    active = rows.filter(status__in=["pending", "accepted"])
    if active.values("assessment_id").annotate(total=Count("pk")).filter(total__gt=1).exists():
        raise RuntimeError("Multiple active observer requests share an assessment. Resolve them before continuing.")

    table = ObserverRequest._meta.db_table
    with schema_editor.connection.cursor() as cursor:
        columns = {column.name: column for column in schema_editor.connection.introspection.get_table_description(cursor, table)}
        constraints = schema_editor.connection.introspection.get_constraints(cursor, table)

    # Preserve the old redundant observee column and its historical values.
    # New code derives the observee from the assessment, so new rows omit it.
    if "observee_id" in columns and not columns["observee_id"].null_ok:
        if schema_editor.connection.vendor != "postgresql":
            raise RuntimeError("The legacy observer-request schema requires PostgreSQL reconciliation.")
        quote = schema_editor.quote_name
        schema_editor.execute(f"ALTER TABLE {quote(table)} ALTER COLUMN {quote('observee_id')} DROP NOT NULL")

    if columns["created_by_id"].null_ok:
        current = ObserverRequest._meta.get_field("created_by")
        previous = copy(current)
        previous.null = True
        schema_editor.alter_field(ObserverRequest, previous, current, strict=True)

    if "one_active_observer_request" not in constraints:
        constraint = next(item for item in ObserverRequest._meta.constraints if item.name == "one_active_observer_request")
        schema_editor.add_constraint(ObserverRequest, constraint)


class Migration(migrations.Migration):
    dependencies = [
        ("observations", "0001_initial"),
        ("evaluations", "0004_reconcile_legacy_cycle_constraint"),
    ]
    operations = [migrations.RunPython(reconcile_request_schema, migrations.RunPython.noop)]
