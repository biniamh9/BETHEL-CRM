from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0006_sunday_announcement_workflow"),
        ("ministries", "0015_remove_childprofile_sms_consent_delete_parentmessage"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AnnouncementSubmission",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("target_sunday", models.DateField(help_text="The Sunday when this should be announced.")),
                ("title", models.CharField(max_length=150)),
                ("message", models.TextField(help_text="Write the short message an elder can read to the congregation.")),
                ("priority", models.CharField(choices=[("normal", "Normal"), ("important", "Important"), ("urgent", "Urgent")], default="normal", max_length=12)),
                ("status", models.CharField(choices=[("pending", "Pending elder review"), ("approved", "Approved"), ("changes", "Changes requested"), ("rejected", "Not included")], db_index=True, default="pending", max_length=12)),
                ("reviewer_note", models.TextField(blank=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("ministry", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="announcement_submissions", to="ministries.ministry")),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="reviewed_announcement_submissions", to=settings.AUTH_USER_MODEL)),
                ("submitted_by", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="announcement_submissions", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["target_sunday", "priority", "ministry__name", "created_at"]},
        ),
        migrations.CreateModel(
            name="DigestAcknowledgement",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("acknowledged_at", models.DateTimeField(auto_now_add=True)),
                ("digest", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="acknowledgements", to="events.sundayannouncementdigest")),
                ("elder", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="digest_acknowledgements", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["acknowledged_at"]},
        ),
        migrations.AddConstraint(
            model_name="digestacknowledgement",
            constraint=models.UniqueConstraint(fields=("digest", "elder"), name="unique_digest_elder_ack"),
        ),
    ]
