from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0004_seed_2027_kids_youth_program"),
    ]

    operations = [
        migrations.AddField(
            model_name="event",
            name="livestream_url",
            field=models.URLField(
                blank=True,
                help_text="Paste the full YouTube Live or other livestream URL. Visitors will see a Watch livestream button.",
                verbose_name="YouTube or livestream link",
            ),
        ),
        migrations.AddField(
            model_name="event",
            name="meeting_url",
            field=models.URLField(
                blank=True,
                help_text="Paste the full Zoom or online meeting URL. Visitors will see a Join online button.",
                verbose_name="Zoom or online meeting link",
            ),
        ),
    ]
