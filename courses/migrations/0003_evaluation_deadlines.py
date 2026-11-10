from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("courses", "0002_course_department_section_delivery_metadata")]
    operations = [
        migrations.AddField(model_name="semester", name="observation_deadline", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="semester", name="feedback_deadline", field=models.DateTimeField(blank=True, null=True)),
    ]
