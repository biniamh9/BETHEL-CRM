from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0013_alter_event_repeat"),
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
                    ("month_day", "Every month (chosen weekday)"),
                ],
                default="none",
                max_length=10,
            ),
        ),
        migrations.AddField(
            model_name="event",
            name="repeat_monthly_week",
            field=models.CharField(
                blank=True,
                choices=[
                    ("first", "First"), ("second", "Second"), ("third", "Third"),
                    ("fourth", "Fourth"), ("last", "Last"),
                ],
                help_text="For monthly-by-weekday schedules, choose first, second, third, fourth, or last.",
                max_length=6,
                verbose_name="Week of month",
            ),
        ),
        migrations.AddField(
            model_name="event",
            name="repeat_weekday",
            field=models.PositiveSmallIntegerField(
                blank=True,
                choices=[
                    (0, "Monday"), (1, "Tuesday"), (2, "Wednesday"), (3, "Thursday"),
                    (4, "Friday"), (5, "Saturday"), (6, "Sunday"),
                ],
                help_text="Choose a day for weekly or monthly-by-weekday schedules.",
                null=True,
                verbose_name="Day of week",
            ),
        ),
    ]
