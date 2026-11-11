from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone
import evaluations.models


class Migration(migrations.Migration):
    dependencies = [
        ("evaluations", "0010_mvp_surveys_and_missed_observation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="EvaluationTemplate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("criteria", models.JSONField(default=evaluations.models.default_observation_criteria)),
                ("maximum_rating", models.PositiveSmallIntegerField(default=5)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("semester", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="evaluation_template", to="courses.semester")),
                ("updated_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "evaluation_template"},
        ),
        migrations.CreateModel(
            name="ObservationReport",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ratings", models.JSONField(default=dict)),
                ("comments", models.TextField()),
                ("evidence", models.FileField(blank=True, null=True, upload_to="observation_documents/%Y/%m/")),
                ("observer_signature", models.CharField(max_length=200)),
                ("observer_signed_at", models.DateTimeField()),
                ("observee_signature", models.CharField(blank=True, max_length=200)),
                ("observee_signed_at", models.DateTimeField(blank=True, null=True)),
                ("submitted_at", models.DateTimeField(auto_now_add=True)),
                ("assessment", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="observation_report", to="evaluations.assessment")),
                ("observer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="authored_observations", to="faculty.faculty")),
            ],
            options={"db_table": "observation_report"},
        ),
    ]
