# Generated for RHTP Core Mo’adian structured invoice payloads.
import django.db.models.deletion
from django.db import migrations, models

def seed_legacy_measurement_units(apps, schema_editor):
    Unit = apps.get_model("moadian", "TaxMeasurementUnit")
    Unit.objects.update_or_create(legacy_id=1, defaults={"code":"1627", "title":"عدد", "source":"legacy:tax_metric"})
    Unit.objects.update_or_create(legacy_id=2, defaults={"code":"16112", "title":"ماه", "source":"legacy:tax_metric"})

class Migration(migrations.Migration):
    dependencies = [("moadian", "0001_initial")]
    operations = [
        migrations.AddField(model_name="taxinvoice", name="header_data", field=models.JSONField(blank=True, default=dict, verbose_name="اطلاعات هدر صورتحساب")),
        migrations.AddField(model_name="taxinvoice", name="protocol_version", field=models.CharField(default="01", max_length=8, verbose_name="نسخه پروتکل")),
        migrations.CreateModel(name="TaxMeasurementUnit", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("code", models.CharField(max_length=12, unique=True, verbose_name="کد واحد")),
            ("title", models.CharField(max_length=150, verbose_name="عنوان واحد")),
            ("is_active", models.BooleanField(db_index=True, default=True, verbose_name="فعال")),
            ("source", models.CharField(default="manual", max_length=30, verbose_name="منبع ثبت")),
            ("legacy_id", models.PositiveBigIntegerField(blank=True, null=True, unique=True, verbose_name="شناسه رکورد قدیمی")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
        ], options={"verbose_name":"واحد اندازه‌گیری مؤدیان", "verbose_name_plural":"واحدهای اندازه‌گیری مؤدیان", "ordering":["code"]}),
        migrations.CreateModel(name="TaxInvoiceItem", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("row_number", models.PositiveSmallIntegerField(verbose_name="ردیف")),
            ("product_identifier", models.CharField(blank=True, max_length=20, verbose_name="شناسه کالا/خدمت ارسالی")),
            ("description", models.CharField(blank=True, max_length=400, verbose_name="شرح کالا/خدمت")),
            ("quantity", models.DecimalField(blank=True, decimal_places=8, max_digits=20, null=True, verbose_name="مقدار")),
            ("unit_price", models.DecimalField(blank=True, decimal_places=4, max_digits=20, null=True, verbose_name="مبلغ واحد")),
            ("total_amount", models.DecimalField(blank=True, decimal_places=2, max_digits=20, null=True, verbose_name="مبلغ کل ردیف")),
            ("payload", models.JSONField(blank=True, default=dict, verbose_name="تمام فیلدهای بادی مؤدیان")),
            ("measurement_unit", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="invoice_items", to="moadian.taxmeasurementunit", verbose_name="واحد اندازه‌گیری")),
            ("product_code", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="tax_invoice_items", to="moadian.taxproductcode", verbose_name="شناسه کالا/خدمت")),
            ("tax_invoice", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="items", to="moadian.taxinvoice", verbose_name="صورتحساب")),
        ], options={"verbose_name":"ردیف صورتحساب مؤدیان", "verbose_name_plural":"ردیف‌های صورتحساب مؤدیان", "ordering":["row_number"]}),
        migrations.CreateModel(name="TaxInvoicePayment", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("row_number", models.PositiveSmallIntegerField(verbose_name="ردیف")),
            ("amount", models.DecimalField(blank=True, decimal_places=2, max_digits=20, null=True, verbose_name="مبلغ پرداخت")),
            ("paid_at", models.BigIntegerField(blank=True, null=True, verbose_name="زمان پرداخت (timestamp)")),
            ("payload", models.JSONField(blank=True, default=dict, verbose_name="تمام فیلدهای پرداخت مؤدیان")),
            ("tax_invoice", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payment_details", to="moadian.taxinvoice", verbose_name="صورتحساب")),
        ], options={"verbose_name":"جزئیات پرداخت صورتحساب مؤدیان", "verbose_name_plural":"جزئیات پرداخت صورتحساب‌های مؤدیان", "ordering":["row_number"]}),
        migrations.AddConstraint(model_name="taxinvoiceitem", constraint=models.UniqueConstraint(fields=("tax_invoice", "row_number"), name="moadian_taxitem_row_uniq")),
        migrations.AddConstraint(model_name="taxinvoicepayment", constraint=models.UniqueConstraint(fields=("tax_invoice", "row_number"), name="moadian_taxpayment_row_uniq")),
        migrations.RunPython(seed_legacy_measurement_units, migrations.RunPython.noop),
    ]
