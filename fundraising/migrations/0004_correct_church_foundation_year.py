from django.db import migrations


def correct_foundation_year(apps, schema_editor):
    Campaign = apps.get_model("fundraising", "Campaign")
    replacements = (
        ("Since 2011", "Since 2001"),
        (
            "For more than 15 years, our church has been more than a place of Sunday worship.",
            "For 25 years, our church has been more than a place of Sunday worship. In mid-June 2026, we joyfully celebrated our 25th anniversary and God’s faithfulness across generations.",
        ),
        ("Saved by our members since 2011", "Saved by our members since 2001"),
    )
    for campaign in Campaign.objects.all():
        changed_fields = []
        for field_name in ("story", "opening_balance_label"):
            original = getattr(campaign, field_name, "") or ""
            updated = original
            for old, new in replacements:
                updated = updated.replace(old, new)
            if updated != original:
                setattr(campaign, field_name, updated)
                changed_fields.append(field_name)
        if changed_fields:
            campaign.save(update_fields=changed_fields)


class Migration(migrations.Migration):
    dependencies = [("fundraising", "0003_update_church_brand_wording")]

    operations = [migrations.RunPython(correct_foundation_year, migrations.RunPython.noop)]
