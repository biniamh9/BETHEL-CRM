from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("events", "0007_announcement_submissions_and_acknowledgements")]

    operations = [
        migrations.AddField(
            model_name="sundayannouncementdigest",
            name="submission_deadline",
            field=models.DateTimeField(
                blank=True, null=True,
                help_text="Deadline for ministry submissions. If empty, Friday at 6:00 PM is used.",
            ),
        ),
        migrations.AddField(
            model_name="announcementsubmission",
            name="display_order",
            field=models.PositiveSmallIntegerField(default=0),
        ),
    ]
