from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("moadian", "0003_legacy_tax_history")]

    operations = [
        migrations.AddField(
            model_name="taxprofile",
            name="seller_type",
            field=models.CharField(blank=True, choices=[("natural", "شخص حقیقی"), ("legal", "شخص حقوقی")], default="", max_length=10, verbose_name="نوع مؤدی"),
        ),
        migrations.AddField(
            model_name="taxprofile",
            name="seller_name",
            field=models.CharField(blank=True, max_length=255, verbose_name="نام رسمی فروشنده"),
        ),
        migrations.AddField(
            model_name="taxprofile",
            name="brand_name",
            field=models.CharField(blank=True, max_length=255, verbose_name="نام تجاری"),
        ),
        migrations.AddField(
            model_name="taxprofile",
            name="national_id",
            field=models.CharField(blank=True, max_length=20, verbose_name="شناسه ملی / کد ملی"),
        ),
        migrations.AddField(
            model_name="taxprofile",
            name="postal_code",
            field=models.CharField(blank=True, max_length=10, verbose_name="کد پستی"),
        ),
        migrations.AddField(
            model_name="taxprofile",
            name="email",
            field=models.EmailField(blank=True, max_length=254, verbose_name="ایمیل رسمی"),
        ),
    ]
