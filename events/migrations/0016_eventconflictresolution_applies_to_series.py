from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("events", "0015_event_conflict_resolution")]

    operations = [
        migrations.AddField(
            model_name="eventconflictresolution",
            name="applies_to_series",
            field=models.BooleanField(
                default=False,
                help_text="Apply this decision to every overlapping occurrence of these two recurring events.",
            ),
        ),
    ]
