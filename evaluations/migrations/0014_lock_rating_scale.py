from django.db import migrations


def lock_ratings(apps, schema_editor):
    Template = apps.get_model("evaluations", "EvaluationTemplate")
    Template.objects.exclude(maximum_rating=5).update(maximum_rating=5)


class Migration(migrations.Migration):

    dependencies = [
        ("evaluations", "0013_cycle_early_approval"),
    ]

    operations = [
        migrations.RunPython(lock_ratings, migrations.RunPython.noop),
    ]
