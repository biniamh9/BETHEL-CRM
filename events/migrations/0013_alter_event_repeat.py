from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0012_update_2027_kids_youth_monthly_calendar"),
    ]

    operations = [
        migrations.AlterField(
            model_name="event",
            name="repeat",
            field=models.CharField(
                choices=[
                    ("none", "Does not repeat"),
                    ("weekly", "Every week"),
                    ("biweekly", "Every 2 weeks"),
                    ("monthly", "Every month (same date)"),
                    ("first_sat", "First Saturday of every month"),
                    ("second_sat", "Second Saturday of every month"),
                    ("third_sat", "Third Saturday of every month"),
                    ("last_sat", "Last Saturday of every month"),
                ],
                default="none",
                max_length=10,
            ),
        ),
    ]
