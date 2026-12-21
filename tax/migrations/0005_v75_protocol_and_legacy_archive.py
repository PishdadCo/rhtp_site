from django.db import migrations, models
import django.db.models.deletion
import tax.storage


class Migration(migrations.Migration):
    dependencies = [("moadian", "0004_taxprofile_seller_identity")]

    operations = [
        migrations.AlterField(model_name="taxprofile", name="economic_code", field=models.CharField(blank=True, max_length=20, verbose_name="کد اقتصادی")),
        migrations.AlterField(model_name="taxprofile", name="private_key_file", field=models.FileField(blank=True, storage=tax.storage.PrivateTaxKeyStorage(), upload_to="", verbose_name="کلید خصوصی")),
        migrations.AddField(model_name="taxprofile", name="legacy_data", field=models.JSONField(blank=True, null=True, verbose_name="اطلاعات خام فروشنده در سامانه قبلی")),
        migrations.AddField(model_name="taxinvoice", name="legacy_buyer_raw", field=models.JSONField(blank=True, null=True, verbose_name="اطلاعات خریدار در سامانه قبلی")),
        migrations.AlterField(model_name="taxinvoice", name="protocol_version", field=models.CharField(default="7.5", max_length=8, verbose_name="نسخه پروتکل")),
        migrations.CreateModel(name="TaxLegacyRecord", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("source_table", models.CharField(db_index=True, max_length=64, verbose_name="جدول مبدأ")),
            ("source_id", models.PositiveBigIntegerField(verbose_name="شناسه مبدأ")),
            ("payload", models.JSONField(verbose_name="داده خام")),
            ("imported_at", models.DateTimeField(auto_now_add=True)),
            ("tax_invoice", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="legacy_records", to="moadian.taxinvoice", verbose_name="صورتحساب مرتبط")),
        ], options={"verbose_name": "سابقه خام سامانه مالیاتی قبلی", "verbose_name_plural": "سوابق خام سامانه مالیاتی قبلی", "ordering": ["source_table", "source_id"]}),
        migrations.AddConstraint(model_name="taxlegacyrecord", constraint=models.UniqueConstraint(fields=("source_table", "source_id"), name="moadian_legacy_src_uniq")),
    ]
