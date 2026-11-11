from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("evaluations", "0011_template_and_observation_report")]
    operations = [
        migrations.AddField(model_name="assessment", name="observation_missed_reason", field=models.TextField(blank=True)),
        migrations.AddField(model_name="assessment", name="issue_document", field=models.FileField(blank=True, null=True, upload_to="observation_issues/%Y/%m/")),
    ]
