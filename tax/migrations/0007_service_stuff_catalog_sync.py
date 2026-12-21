from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("moadian", "0006_tax_key_storage_in_media")]

    operations = [
        migrations.AddField(
            model_name="taxproductcode",
            name="source",
            field=models.CharField(db_index=True, default="manual", max_length=20, verbose_name="منبع اطلاعات"),
        ),
        migrations.AddField(
            model_name="taxproductcode",
            name="last_synced_at",
            field=models.DateTimeField(blank=True, null=True, verbose_name="آخرین همگام‌سازی"),
        ),
    ]
