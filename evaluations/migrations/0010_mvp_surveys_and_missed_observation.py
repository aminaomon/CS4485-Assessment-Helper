from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("evaluations", "0009_assessment_reflection_and_acknowledgment"),
                    migrations.swappable_dependency(settings.AUTH_USER_MODEL), ("faculty", "0002_alter_faculty_last_completed_evaluation")]
    operations = [
        migrations.AddField(model_name="assessment", name="observation_missed", field=models.BooleanField(default=False)),
        migrations.CreateModel(
            name="SurveyResponse",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("survey_key", models.CharField(max_length=100)),
                ("role", models.CharField(max_length=16, choices=[("observee", "Observee"), ("observer", "Observer")])),
                ("answers", models.JSONField(default=dict)),
                ("submitted_at", models.DateTimeField(auto_now_add=True)),
                ("faculty", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="assessment_surveys", to="faculty.faculty")),
                ("submitted_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="assessment_surveys", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "evaluation_survey_response", "ordering": ["-submitted_at"]},
        ),
        migrations.AddConstraint(model_name="surveyresponse", constraint=models.UniqueConstraint(fields=("submitted_by", "survey_key"), name="survey_once_per_account_record")),
    ]
