from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("selling", "0022_gstr1_filing"),
    ]

    operations = [
        migrations.AddField(
            model_name="deliverynote",
            name="made_by_invoice",
            field=models.BooleanField(default=False),
        ),
    ]
