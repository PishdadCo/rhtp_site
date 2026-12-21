from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from organization.models import Organization, Brand
from finance.models import Invoice
from .storage import PrivateTaxKeyStorage


class TaxProfile(models.Model):
    class SellerType(models.TextChoices):
        NATURAL = "natural", "شخص حقیقی"
        LEGAL = "legal", "شخص حقوقی"

    class Environment(models.TextChoices):
        SANDBOX = "sandbox", "آزمایشی"
        PRODUCTION = "production", "اصلی"

    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="tax_profiles", verbose_name="سازمان")
    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, null=True, blank=True, related_name="tax_profiles", verbose_name="برند")
    title = models.CharField(max_length=150, verbose_name="عنوان پرونده مالیاتی")
    seller_type = models.CharField(max_length=10, choices=SellerType.choices, blank=True, default="", verbose_name="نوع مؤدی")
    seller_name = models.CharField(max_length=255, blank=True, verbose_name="نام رسمی فروشنده")
    brand_name = models.CharField(max_length=255, blank=True, verbose_name="نام تجاری")
    national_id = models.CharField(max_length=20, blank=True, verbose_name="شناسه ملی / کد ملی")
    postal_code = models.CharField(max_length=10, blank=True, verbose_name="کد پستی")
    email = models.EmailField(blank=True, verbose_name="ایمیل رسمی")
    legacy_data = models.JSONField(null=True, blank=True, verbose_name="اطلاعات خام فروشنده در سامانه قبلی")
    economic_code = models.CharField(max_length=20, blank=True, verbose_name="کد اقتصادی")
    fiscal_id = models.CharField(max_length=6, verbose_name="شناسه حافظه مالیاتی")
    branch_code = models.CharField(max_length=10, blank=True, verbose_name="کد شعبه")
    environment = models.CharField(max_length=12, choices=Environment.choices, default=Environment.SANDBOX, verbose_name="محیط اتصال")
    private_key_file = models.FileField(storage=PrivateTaxKeyStorage(), upload_to="", blank=True, verbose_name="کلید خصوصی")
    public_key_file = models.FileField(storage=PrivateTaxKeyStorage(), upload_to="", null=True, blank=True, verbose_name="کلید عمومی (اختیاری)")
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="فعال")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="created_tax_profiles")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "پرونده مالیاتی"
        verbose_name_plural = "پرونده‌های مالیاتی"
        ordering = ["organization__name", "title"]
        permissions = [("send_taxinvoice", "امکان ارسال صورتحساب به سامانه مودیان"), ("inquiry_taxinvoice", "امکان استعلام صورتحساب از سامانه مودیان")]

    def clean(self):
        super().clean()
        if self.brand_id and self.organization_id and self.brand.organization_id != self.organization_id:
            raise ValidationError({"brand": "برند انتخاب‌شده متعلق به این سازمان نیست."})
        if self.fiscal_id and (len(self.fiscal_id) != 6 or not self.fiscal_id.isascii() or not self.fiscal_id.isalnum()):
            raise ValidationError({"fiscal_id": "شناسه حافظه مالیاتی باید دقیقاً ۶ نویسه حرفی یا عددی باشد."})
        if self.national_id and (not self.national_id.isascii() or not self.national_id.isdigit() or not 8 <= len(self.national_id) <= 14):
            raise ValidationError({"national_id": "شناسه ملی/کد ملی باید ۸ تا ۱۴ رقم لاتین باشد."})
        if self.postal_code and (not self.postal_code.isascii() or not self.postal_code.isdigit() or len(self.postal_code) != 10):
            raise ValidationError({"postal_code": "کد پستی باید دقیقاً ۱۰ رقم لاتین باشد."})
        if self.pk and self.tax_invoices.exists():
            previous = TaxProfile.objects.filter(pk=self.pk).values("organization_id", "brand_id").first()
            if previous and (previous["organization_id"] != self.organization_id or previous["brand_id"] != self.brand_id):
                raise ValidationError("پس از ثبت صورتحساب، سازمان و برند پرونده مالیاتی قابل تغییر نیستند.")

    def __str__(self):
        return f"{self.title} - {self.organization}"


class TaxProductCode(models.Model):
    product_code = models.CharField(max_length=20, unique=True, verbose_name="شناسه کالا/خدمت")
    title = models.CharField(max_length=255, verbose_name="عنوان")
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0, verbose_name="نرخ مالیات بر ارزش افزوده")
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="فعال")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "شناسه کالا و خدمت مالیاتی"
        verbose_name_plural = "شناسه‌های کالا و خدمت مالیاتی"
        ordering = ["product_code"]

    def __str__(self):
        return f"{self.product_code} - {self.title}"


class TaxInvoice(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "آماده ارسال"
        SENT = "sent", "ارسال‌شده / در انتظار پاسخ"
        SUCCESS = "success", "تأییدشده"
        FAILED = "failed", "دارای خطا"
        CANCEL_PENDING = "cancel_pending", "در انتظار تأیید ابطال"
        CANCELLED = "cancelled", "ابطال‌شده"
        LEGACY = "legacy", "سابقه منتقل‌شده (وضعیت نیازمند بررسی)"

    invoice = models.OneToOneField(Invoice, on_delete=models.PROTECT, related_name="tax_record", verbose_name="فاکتور مالی")
    tax_profile = models.ForeignKey(TaxProfile, on_delete=models.PROTECT, related_name="tax_invoices", verbose_name="پرونده مالیاتی")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True, verbose_name="وضعیت مالیاتی")
    tax_id = models.CharField(max_length=22, blank=True, db_index=True, verbose_name="شناسه یکتای مالیاتی")
    # Independent Moadian invoice serial; never derived from finance.Invoice.pk.
    protocol_serial = models.PositiveBigIntegerField(null=True, blank=True, db_index=True, verbose_name="سریال مستقل صورتحساب مؤدیان")
    protocol_fiscal_year = models.CharField(max_length=4, blank=True, db_index=True, verbose_name="سال شمسی سریال مؤدیان")
    uid = models.CharField(max_length=64, blank=True, db_index=True, verbose_name="UID ارسال")
    reference_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="شماره مرجع")
    cancel_uid = models.CharField(max_length=64, blank=True, db_index=True, verbose_name="UID درخواست ابطال")
    cancel_tax_id = models.CharField(max_length=22, blank=True, verbose_name="شناسه مالیاتی درخواست ابطال")
    # Immutable-at-send protocol snapshot; keeps all upstream header keys, including optional pattern-specific fields.
    header_data = models.JSONField(default=dict, blank=True, verbose_name="اطلاعات هدر صورتحساب")
    protocol_version = models.CharField(max_length=8, default="7.5", verbose_name="نسخه پروتکل")
    legacy_source_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True, verbose_name="شناسه صورتحساب در سامانه قبلی")
    legacy_status_raw = models.CharField(max_length=8, blank=True, verbose_name="وضعیت خام سامانه قبلی")
    legacy_header_raw = models.JSONField(null=True, blank=True, verbose_name="هدر خام سامانه قبلی")
    legacy_buyer_raw = models.JSONField(null=True, blank=True, verbose_name="اطلاعات خریدار در سامانه قبلی")
    last_response = models.JSONField(null=True, blank=True, verbose_name="آخرین پاسخ سامانه")
    errors = models.JSONField(null=True, blank=True, verbose_name="خطاها")
    warnings = models.JSONField(null=True, blank=True, verbose_name="هشدارها")
    sent_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="created_tax_invoices")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "صورتحساب مودیان"
        verbose_name_plural = "صورتحساب‌های مودیان"
        ordering = ["-created_at"]

    def __str__(self):
        return f"مودیان - {self.invoice}"

    def clean(self):
        super().clean()
        if self.invoice_id and self.tax_profile_id:
            if self.invoice.organization_id != self.tax_profile.organization_id:
                raise ValidationError({"tax_profile": "پرونده مالیاتی و فاکتور باید متعلق به یک سازمان باشند."})
            if self.tax_profile.brand_id and self.invoice.brand_id != self.tax_profile.brand_id:
                raise ValidationError({"tax_profile": "برند پرونده مالیاتی با برند فاکتور مطابقت ندارد."})
        if self.invoice_id and self.invoice.status in (Invoice.Status.DRAFT, Invoice.Status.VOID):
            raise ValidationError("فقط فاکتور صادرشده و معتبر قابل ارسال به سامانه مودیان است.")
        if self.invoice_id and self.invoice.invoice_type == Invoice.InvoiceType.PURCHASE:
            raise ValidationError("ارسال فاکتور خرید به‌عنوان صورتحساب فروشنده در این نسخه پشتیبانی نمی‌شود.")


class MoadianSerialSequence(models.Model):
    """Atomic serial counter scoped to a tax profile (fiscal memory) and Jalali year."""
    tax_profile = models.ForeignKey(
        TaxProfile, on_delete=models.PROTECT,
        related_name="moadian_serial_sequences", verbose_name="پرونده مالیاتی",
    )
    fiscal_year = models.CharField(max_length=4, verbose_name="سال شمسی")
    last_number = models.PositiveBigIntegerField(default=0, verbose_name="آخرین شماره تخصیص‌یافته")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "شمارنده سریال مؤدیان"
        verbose_name_plural = "شمارنده‌های سریال مؤدیان"
        constraints = [
            models.UniqueConstraint(fields=("tax_profile", "fiscal_year"), name="uniq_moadian_serial_profile_year"),
        ]
        ordering = ("tax_profile_id", "fiscal_year")

    def __str__(self):
        return f"{self.tax_profile_id}-{self.fiscal_year}: {self.last_number}"


class TaxSubmissionLog(models.Model):
    class Action(models.TextChoices):
        SEND = "send", "ارسال"
        INQUIRY = "inquiry", "استعلام"
        CANCEL = "cancel", "ابطال"

    tax_invoice = models.ForeignKey(TaxInvoice, on_delete=models.PROTECT, related_name="logs", verbose_name="صورتحساب")
    action = models.CharField(max_length=20, choices=Action.choices)
    request_data = models.JSONField(null=True, blank=True)
    response_data = models.JSONField(null=True, blank=True)
    succeeded = models.BooleanField(default=False)
    error_message = models.TextField(blank=True)
    performed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "گزارش عملیات مودیان"
        verbose_name_plural = "گزارش عملیات مودیان"
        ordering = ["-created_at"]


class TaxMeasurementUnit(models.Model):
    """Official Mo'adian measurement unit dictionary (legacy tax_metric equivalent)."""
    code = models.CharField(max_length=12, unique=True, verbose_name="کد واحد")
    title = models.CharField(max_length=150, verbose_name="عنوان واحد")
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="فعال")
    source = models.CharField(max_length=30, default="manual", verbose_name="منبع ثبت")
    legacy_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True, verbose_name="شناسه رکورد قدیمی")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "واحد اندازه‌گیری مؤدیان"
        verbose_name_plural = "واحدهای اندازه‌گیری مؤدیان"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} - {self.title}"


class TaxInvoiceItem(models.Model):
    """One body row. payload stores the exact Mo'adian API keys without lossy mapping."""
    tax_invoice = models.ForeignKey(TaxInvoice, on_delete=models.PROTECT, related_name="items", verbose_name="صورتحساب")
    row_number = models.PositiveSmallIntegerField(verbose_name="ردیف")
    product_code = models.ForeignKey(TaxProductCode, on_delete=models.PROTECT, null=True, blank=True, related_name="tax_invoice_items", verbose_name="شناسه کالا/خدمت")
    measurement_unit = models.ForeignKey(TaxMeasurementUnit, on_delete=models.PROTECT, null=True, blank=True, related_name="invoice_items", verbose_name="واحد اندازه‌گیری")
    product_identifier = models.CharField(max_length=20, blank=True, verbose_name="شناسه کالا/خدمت ارسالی")
    description = models.CharField(max_length=400, blank=True, verbose_name="شرح کالا/خدمت")
    quantity = models.DecimalField(max_digits=20, decimal_places=8, null=True, blank=True, verbose_name="مقدار")
    unit_price = models.DecimalField(max_digits=20, decimal_places=4, null=True, blank=True, verbose_name="مبلغ واحد")
    total_amount = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True, verbose_name="مبلغ کل ردیف")
    payload = models.JSONField(default=dict, blank=True, verbose_name="تمام فیلدهای بادی مؤدیان")

    class Meta:
        verbose_name = "ردیف صورتحساب مؤدیان"
        verbose_name_plural = "ردیف‌های صورتحساب مؤدیان"
        ordering = ["row_number"]
        constraints = [models.UniqueConstraint(fields=["tax_invoice", "row_number"], name="moadian_taxitem_row_uniq")]

    def __str__(self):
        return f"{self.tax_invoice_id} / {self.row_number} - {self.description}"


class TaxInvoicePayment(models.Model):
    """Payment/settlement detail sent in the Mo'adian payments array."""
    tax_invoice = models.ForeignKey(TaxInvoice, on_delete=models.PROTECT, related_name="payment_details", verbose_name="صورتحساب")
    row_number = models.PositiveSmallIntegerField(verbose_name="ردیف")
    amount = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True, verbose_name="مبلغ پرداخت")
    paid_at = models.BigIntegerField(null=True, blank=True, verbose_name="زمان پرداخت (timestamp)")
    payload = models.JSONField(default=dict, blank=True, verbose_name="تمام فیلدهای پرداخت مؤدیان")

    class Meta:
        verbose_name = "جزئیات پرداخت صورتحساب مؤدیان"
        verbose_name_plural = "جزئیات پرداخت صورتحساب‌های مؤدیان"
        ordering = ["row_number"]
        constraints = [models.UniqueConstraint(fields=["tax_invoice", "row_number"], name="moadian_taxpayment_row_uniq")]


class TaxLegacyRecord(models.Model):
    """Lossless, queryable archive of source Mo'adian/CRM tax records."""
    source_table = models.CharField(max_length=64, db_index=True, verbose_name="جدول مبدأ")
    source_id = models.PositiveBigIntegerField(verbose_name="شناسه مبدأ")
    payload = models.JSONField(verbose_name="داده خام")
    tax_invoice = models.ForeignKey(TaxInvoice, on_delete=models.PROTECT, null=True, blank=True, related_name="legacy_records", verbose_name="صورتحساب مرتبط")
    imported_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "سابقه خام سامانه مالیاتی قبلی"
        verbose_name_plural = "سوابق خام سامانه مالیاتی قبلی"
        constraints = [models.UniqueConstraint(fields=["source_table", "source_id"], name="moadian_legacy_src_uniq")]
        ordering = ["source_table", "source_id"]

    def __str__(self):
        return f"{self.source_table} #{self.source_id}"
