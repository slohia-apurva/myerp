from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("fixed_assets", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="fixedasset",
            name="gst_not_eligible",
            field=models.BooleanField(default=False, verbose_name="not eligible for GST input"),
        ),
    ]
