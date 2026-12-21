from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("moadian", "0002_taxinvoice_protocol_snapshots")]

    operations = [
        migrations.AlterField(
            model_name="taxinvoice",
            name="status",
            field=models.CharField(
                choices=[
                    ("draft", "آماده ارسال"),
                    ("sent", "ارسال‌شده / در انتظار پاسخ"),
                    ("success", "تأییدشده"),
                    ("failed", "دارای خطا"),
                    ("cancel_pending", "در انتظار تأیید ابطال"),
                    ("cancelled", "ابطال‌شده"),
                    ("legacy", "سابقه منتقل‌شده (وضعیت نیازمند بررسی)"),
                ],
                db_index=True,
                default="draft",
                max_length=20,
                verbose_name="وضعیت مالیاتی",
            ),
        ),
        migrations.AddField(
            model_name="taxinvoice",
            name="legacy_source_id",
            field=models.PositiveBigIntegerField(blank=True, null=True, unique=True, verbose_name="شناسه صورتحساب در سامانه قبلی"),
        ),
        migrations.AddField(
            model_name="taxinvoice",
            name="legacy_status_raw",
            field=models.CharField(blank=True, max_length=8, verbose_name="وضعیت خام سامانه قبلی"),
        ),
        migrations.AddField(
            model_name="taxinvoice",
            name="legacy_header_raw",
            field=models.JSONField(blank=True, null=True, verbose_name="هدر خام سامانه قبلی"),
        ),
    ]
