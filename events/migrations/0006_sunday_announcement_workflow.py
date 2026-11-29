from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0005_event_livestream_url_event_meeting_url"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="event", name="include_in_announcements",
            field=models.BooleanField(default=True, help_text="Adds this event to the elders’ weekly announcement sheet while it is upcoming.", verbose_name="Include in Sunday announcements"),
        ),
        migrations.AddField(
            model_name="event", name="announcement_text",
            field=models.TextField(blank=True, help_text="Optional short wording for the elder to read. The event description is used when blank."),
        ),
        migrations.AddField(
            model_name="event", name="announcement_start",
            field=models.DateField(blank=True, help_text="Optional. Do not show this event on announcement sheets before this date.", null=True),
        ),
        migrations.AddField(
            model_name="event", name="announcement_end",
            field=models.DateField(blank=True, help_text="Optional. Stop including this event after this date.", null=True),
        ),
        migrations.CreateModel(
            name="SundayAnnouncementDigest",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("sunday_date", models.DateField(unique=True)),
                ("status", models.CharField(choices=[("draft", "Draft"), ("ready", "Ready for Sunday")], default="draft", max_length=10)),
                ("church_updates", models.TextField(blank=True, help_text="Pastoral notes, prayer reminders, and updates that are not calendar events.")),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("emailed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="reviewed_sunday_digests", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["-sunday_date"]},
        ),
    ]
