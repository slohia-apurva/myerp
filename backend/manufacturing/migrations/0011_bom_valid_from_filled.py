from django.db import migrations
from django.utils import timezone


def fill_valid_from(apps, schema_editor):
    """BOMs saved without a "Valid From" take the day they were made (Sidharth, 2026-12-23)."""
    Bom = apps.get_model("manufacturing", "Bom")
    for bom in Bom.objects.filter(valid_from=None).only("id", "created_at"):
        bom.valid_from = timezone.localdate(bom.created_at)
        bom.save(update_fields=["valid_from"])


class Migration(migrations.Migration):
    dependencies = [
        ("manufacturing", "0010_usp_as_text"),
    ]

    operations = [
        migrations.RunPython(fill_valid_from, migrations.RunPython.noop),
    ]
