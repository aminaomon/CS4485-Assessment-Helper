from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_security_event"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="WorkflowNotification",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("title", models.CharField(max_length=160)),
                ("message", models.TextField()),
                ("action_url", models.CharField(blank=True, max_length=250)),
                ("dedupe_key", models.CharField(max_length=160)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("read_at", models.DateTimeField(blank=True, null=True)),
                ("email_attempted_at", models.DateTimeField(blank=True, null=True)),
                ("recipient", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="assessment_notifications", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table":"workflow_notification", "ordering":["-created_at"]},
        ),
        migrations.AddConstraint(model_name="workflownotification", constraint=models.UniqueConstraint(fields=("recipient","dedupe_key"), name="one_notice_per_user_key")),
    ]
