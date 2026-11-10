from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [
        ("observations", "0003_observer_request_selected_option"),
        ("evaluations", "0010_mvp_surveys_and_missed_observation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="ObserverOffer",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("status", models.CharField(max_length=16, default="pending", choices=[("pending", "Awaiting response"), ("accepted", "Available"), ("declined", "Declined"), ("withdrawn", "Not selected"), ("selected", "Selected observer")])),
                ("selected_option", models.JSONField(blank=True, null=True)),
                ("sent_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("answered_at", models.DateTimeField(blank=True, null=True)),
                ("assessment", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="observer_offers", to="evaluations.assessment")),
                ("candidate", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="observation_offers", to="faculty.faculty")),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="observer_offers_created", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table":"observer_offer"},
        ),
        migrations.AddConstraint(model_name="observeroffer", constraint=models.UniqueConstraint(fields=("assessment","candidate"), name="one_offer_per_candidate")),
        migrations.AddConstraint(model_name="observeroffer", constraint=models.UniqueConstraint(fields=("assessment",), condition=models.Q(status="selected"), name="one_selected_offer")),
    ]
