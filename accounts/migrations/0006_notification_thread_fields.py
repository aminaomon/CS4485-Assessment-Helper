import django.db.models.deletion
from django.db import migrations, models


def backfill(apps, schema_editor):
    from accounts.notification_threads import backfill_threads
    backfill_threads(apps)


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0005_committee_alert"),
        ("evaluations", "0013_cycle_early_approval"),
        ("observations", "0004_observer_offer"),
    ]

    operations = [
        migrations.AddField(
            model_name="workflownotification",
            name="audience",
            field=models.CharField(
                blank=True, max_length=12,
                choices=[("committee", "Committee"), ("observee", "Faculty"), ("observer", "Observer")],
            ),
        ),
        migrations.AddField(
            model_name="workflownotification",
            name="kind",
            field=models.CharField(
                choices=[("opener", "Cycle started"), ("event", "Update"), ("reminder", "Reminder")],
                default="event", max_length=12,
            ),
        ),
        migrations.AddField(
            model_name="workflownotification",
            name="cycle",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                related_name="notifications", to="evaluations.evaluationcycle",
            ),
        ),
        migrations.AddIndex(
            model_name="workflownotification",
            index=models.Index(fields=["recipient", "cycle", "-created_at"], name="notice_by_cycle"),
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
