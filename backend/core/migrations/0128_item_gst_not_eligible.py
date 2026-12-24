from django.db import migrations, models


def carry_over(apps, schema_editor):
    """Items whose reverse charge input credit could not be claimed get the new
    "Not Eligible for GST Input" tick (Sidharth, 2026-12-24)."""
    Item = apps.get_model("core", "Item")
    Item.objects.filter(rcm_input_credit=False).update(gst_not_eligible=True)


def carry_back(apps, schema_editor):
    Item = apps.get_model("core", "Item")
    Item.objects.filter(gst_not_eligible=True).update(rcm_input_credit=False)


class Migration(migrations.Migration):
    dependencies = [("core", "0127_item_origin_certifications")]

    operations = [
        migrations.AddField(
            model_name="item",
            name="gst_not_eligible",
            field=models.BooleanField(default=False, verbose_name="not eligible for GST input"),
        ),
        migrations.RunPython(carry_over, carry_back),
        migrations.RemoveField(model_name="item", name="rcm_input_credit"),
    ]
