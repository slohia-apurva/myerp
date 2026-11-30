"""Item units made without saying "whole numbers only" were all marked whole,
so every Kilogram line refused 2.5 kg although the Kilogram unit allows it
(staging, 2026-11-30: 5,848 items from the ERPNext import). Where the unit
master allows decimals, the item's row now does too."""

from django.db import migrations


def follow_unit(apps, schema_editor):
    ItemUnit = apps.get_model("core", "ItemUnit")
    ItemUnit.objects.using(schema_editor.connection.alias).filter(
        whole_numbers=True, unit__whole_numbers=False
    ).update(whole_numbers=False)


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0077_ledger_no_auto_reminders"),
    ]

    operations = [
        migrations.RunPython(follow_unit, migrations.RunPython.noop),
    ]
