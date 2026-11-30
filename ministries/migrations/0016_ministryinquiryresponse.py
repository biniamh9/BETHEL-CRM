from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("ministries", "0015_remove_childprofile_sms_consent_delete_parentmessage"),
    ]

    operations = [
        migrations.CreateModel(
            name="MinistryInquiryResponse",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("subject", models.CharField(max_length=200)),
                ("message", models.TextField()),
                ("sent_to", models.EmailField(max_length=254)),
                ("sent_at", models.DateTimeField(auto_now_add=True)),
                ("inquiry", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="responses", to="ministries.ministryinquiry")),
                ("sent_by", models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="ministry_inquiry_responses", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["sent_at"]},
        ),
    ]
