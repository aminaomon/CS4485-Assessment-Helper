from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("evaluations", "0007_fold_main_workflow_into_assessment"),
    ]

    operations = [
        migrations.AddField(
            model_name="assessment",
            name="availability_options",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
