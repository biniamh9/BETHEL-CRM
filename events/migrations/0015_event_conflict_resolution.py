from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0014_flexible_weekday_recurrence"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EventConflictResolution",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("occurrence_date", models.DateField()),
                ("status", models.CharField(choices=[("handled", "Handled by leadership"), ("allowed", "Overlap approved")], max_length=10)),
                ("note", models.CharField(blank=True, max_length=300)),
                ("resolved_at", models.DateTimeField(auto_now=True)),
                ("event_a", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="conflict_resolutions_as_a", to="events.event")),
                ("event_b", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="conflict_resolutions_as_b", to="events.event")),
                ("resolved_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["occurrence_date", "event_a_id", "event_b_id"]},
        ),
        migrations.AddConstraint(
            model_name="eventconflictresolution",
            constraint=models.UniqueConstraint(fields=("event_a", "event_b", "occurrence_date"), name="unique_event_occurrence_conflict"),
        ),
    ]
