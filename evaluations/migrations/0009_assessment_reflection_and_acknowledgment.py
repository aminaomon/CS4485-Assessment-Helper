from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("evaluations", "0008_assessment_availability_options"),
    ]

    operations = [
        migrations.AddField(model_name="assessment", name="reflection_strengths", field=models.TextField(blank=True)),
        migrations.AddField(model_name="assessment", name="reflection_growth", field=models.TextField(blank=True)),
        migrations.AddField(model_name="assessment", name="reflection_additional", field=models.TextField(blank=True)),
        migrations.AddField(model_name="assessment", name="acknowledged_at", field=models.DateTimeField(blank=True, null=True)),
    ]
