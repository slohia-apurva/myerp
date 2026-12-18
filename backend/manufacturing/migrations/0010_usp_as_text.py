# USP becomes text printed as typed, such as "Rs. 1.65/g" (Sidharth, 2026-12-18).
# Old amounts keep their unit: 1.25 per Gram becomes "Rs. 1.25/g".
from decimal import Decimal

from django.db import migrations, models


def to_text(apps, schema_editor):
    Model = apps.get_model("manufacturing", "ManufacturingOrder")
    for row in Model.objects.select_related("usp_per").only("usp", "usp_per"):
        if row.usp in (None, ""):
            text = ""
        else:
            text = f"Rs. {Decimal(row.usp):.2f}"
            if row.usp_per_id:
                text += f"/{row.usp_per.short_name or row.usp_per.name}"
        Model.objects.filter(pk=row.pk).update(usp=text)


class Migration(migrations.Migration):
    dependencies = [
        ("manufacturing", "0009_production_plans"),
        ("core", "0119_usp_as_text"),
    ]

    operations = [
        migrations.AlterField(
            model_name="manufacturingorder",
            name="usp",
            field=models.CharField(blank=True, null=True, max_length=60),
        ),
        migrations.RunPython(to_text, migrations.RunPython.noop),
        migrations.RunSQL("SET CONSTRAINTS ALL IMMEDIATE", migrations.RunSQL.noop),
        migrations.RemoveField(model_name="manufacturingorder", name="usp_per"),
        migrations.AlterField(
            model_name="manufacturingorder",
            name="usp",
            field=models.CharField(blank=True, default="", max_length=60),
        ),
    ]
