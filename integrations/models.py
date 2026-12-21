
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from organization.models import Organization, Brand


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Integration(TimeStampedModel):

    class Status(models.TextChoices):
        ACTIVE = "active", _("فعال")
        INACTIVE = "inactive", _("غیرفعال")
        ERROR = "error", _("دارای خطا")

    class AuthType(models.TextChoices):
        NONE = "none", _("بدون احراز هویت")
        API_KEY = "api_key", _("کلید API")
        BEARER = "bearer", _("توکن Bearer")
        OAUTH2 = "oauth2", _("OAuth 2.0")

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="integrations",
        verbose_name=_("سازمان"),
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="integrations",
        verbose_name=_("برند"),
    )

    name = models.CharField(_("نام اتصال"), max_length=150)

    code = models.SlugField(_("شناسه اتصال"), max_length=60)

    system_name = models.CharField(
        _("نام سامانه خارجی"),
        max_length=150,
    )

    base_url = models.URLField(
        _("آدرس پایه API"),
        blank=True,
    )

    auth_type = models.CharField(
        _("روش احراز هویت"),
        max_length=20,
        choices=AuthType.choices,
        default=AuthType.API_KEY,
    )

    status = models.CharField(
        _("وضعیت اتصال"),
        max_length=15,
        choices=Status.choices,
        default=Status.INACTIVE,
    )

    config = models.JSONField(
        _("تنظیمات اتصال"),
        default=dict,
        blank=True,
    )

    description = models.TextField(_("توضیحات"), blank=True)

    last_connected_at = models.DateTimeField(
        _("آخرین ارتباط موفق"),
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = _("یکپارچه‌سازی")
        verbose_name_plural = _("یکپارچه‌سازی‌ها")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                name="unique_integration_code_per_org",
            ),
        ]

    def clean(self):
        super().clean()

        if self.brand_id and self.organization_id:
            if self.brand.organization_id != self.organization_id:
                raise ValidationError({
                    "brand": "برند انتخاب‌شده متعلق به این سازمان نیست."
                })

    def __str__(self):
        return self.name


class IntegrationCredential(TimeStampedModel):

    integration = models.ForeignKey(
        Integration,
        on_delete=models.PROTECT,
        related_name="credentials",
        verbose_name=_("اتصال"),
    )

    name = models.CharField(
        _("عنوان کلید"),
        max_length=150,
    )

    key_prefix = models.CharField(
        _("پیشوند کلید"),
        max_length=20,
        db_index=True,
    )

    secret_hash = models.CharField(
        _("هش کلید"),
        max_length=255,
    )

    expires_at = models.DateTimeField(
        _("تاریخ انقضا"),
        null=True,
        blank=True,
    )

    revoked_at = models.DateTimeField(
        _("زمان لغو"),
        null=True,
        blank=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_integration_credentials",
        verbose_name=_("ایجادکننده"),
    )

    last_used_at = models.DateTimeField(
        _("آخرین استفاده"),
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = _("اعتبارنامه اتصال")
        verbose_name_plural = _("اعتبارنامه‌های اتصال")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["integration", "revoked_at"]),
        ]

    def __str__(self):
        return f"{self.integration.name} - {self.name}"


class WebhookEvent(TimeStampedModel):

    class Status(models.TextChoices):
        RECEIVED = "received", _("دریافت‌شده")
        PROCESSING = "processing", _("در حال پردازش")
        PROCESSED = "processed", _("پردازش‌شده")
        FAILED = "failed", _("ناموفق")
        IGNORED = "ignored", _("نادیده‌گرفته‌شده")

    integration = models.ForeignKey(
        Integration,
        on_delete=models.PROTECT,
        related_name="webhook_events",
        verbose_name=_("اتصال"),
    )

    external_event_id = models.CharField(
        _("شناسه رویداد خارجی"),
        max_length=200,
    )

    event_type = models.CharField(
        _("نوع رویداد"),
        max_length=150,
    )

    payload = models.JSONField(
        _("اطلاعات دریافتی"),
        default=dict,
    )

    status = models.CharField(
        _("وضعیت پردازش"),
        max_length=15,
        choices=Status.choices,
        default=Status.RECEIVED,
    )

    attempts = models.PositiveSmallIntegerField(
        _("تعداد تلاش"),
        default=0,
    )

    received_at = models.DateTimeField(
        _("زمان دریافت"),
        auto_now_add=True,
    )

    processed_at = models.DateTimeField(
        _("زمان پردازش"),
        null=True,
        blank=True,
    )

    error_message = models.TextField(
        _("شرح خطا"),
        blank=True,
    )

    class Meta:
        verbose_name = _("رویداد دریافتی")
        verbose_name_plural = _("رویدادهای دریافتی")
        ordering = ["-received_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["integration", "external_event_id"],
                name="unique_webhook_event_per_integration",
            ),
        ]
        indexes = [
            models.Index(fields=["integration", "status"]),
            models.Index(fields=["event_type", "received_at"]),
        ]

    def __str__(self):
        return f"{self.integration.name} - {self.event_type}"


class ExternalReference(TimeStampedModel):

    integration = models.ForeignKey(
        Integration,
        on_delete=models.PROTECT,
        related_name="external_references",
        verbose_name=_("اتصال"),
    )

    entity_type = models.CharField(
        _("نوع موجودیت"),
        max_length=100,
    )

    external_id = models.CharField(
        _("شناسه در سامانه خارجی"),
        max_length=200,
    )

    local_app = models.CharField(
        _("نام اپلیکیشن داخلی"),
        max_length=100,
    )

    local_model = models.CharField(
        _("نام مدل داخلی"),
        max_length=100,
    )

    local_object_id = models.CharField(
        _("شناسه رکورد داخلی"),
        max_length=100,
    )

    external_updated_at = models.DateTimeField(
        _("آخرین تغییر در سامانه خارجی"),
        null=True,
        blank=True,
    )

    is_active = models.BooleanField(
        _("فعال"),
        default=True,
        db_index=True,
    )

    class Meta:
        verbose_name = _("شناسه متناظر خارجی")
        verbose_name_plural = _("شناسه‌های متناظر خارجی")
        constraints = [
            models.UniqueConstraint(
                fields=["integration", "entity_type", "external_id"],
                name="unique_external_reference",
            ),
            models.UniqueConstraint(
                fields=[
                    "integration",
                    "local_app",
                    "local_model",
                    "local_object_id",
                ],
                name="unique_local_reference_per_integration",
            ),
        ]
        indexes = [
            models.Index(fields=["local_app", "local_model", "local_object_id"]),
        ]

    def __str__(self):
        return f"{self.entity_type} - {self.external_id}"


class SyncLog(models.Model):

    class Direction(models.TextChoices):
        INBOUND = "inbound", _("دریافتی")
        OUTBOUND = "outbound", _("ارسالی")

    class Status(models.TextChoices):
        STARTED = "started", _("شروع‌شده")
        SUCCESS = "success", _("موفق")
        FAILED = "failed", _("ناموفق")
        PARTIAL = "partial", _("نیمه‌موفق")

    integration = models.ForeignKey(
        Integration,
        on_delete=models.PROTECT,
        related_name="sync_logs",
        verbose_name=_("اتصال"),
    )

    direction = models.CharField(
        _("جهت انتقال"),
        max_length=10,
        choices=Direction.choices,
    )

    entity_type = models.CharField(
        _("نوع داده"),
        max_length=100,
    )

    external_id = models.CharField(
        _("شناسه خارجی"),
        max_length=200,
        blank=True,
    )

    status = models.CharField(
        _("وضعیت"),
        max_length=15,
        choices=Status.choices,
        default=Status.STARTED,
    )

    records_processed = models.PositiveIntegerField(
        _("تعداد رکورد پردازش‌شده"),
        default=0,
    )

    records_failed = models.PositiveIntegerField(
        _("تعداد رکورد ناموفق"),
        default=0,
    )

    request_data = models.JSONField(
        _("اطلاعات درخواست"),
        default=dict,
        blank=True,
    )

    response_data = models.JSONField(
        _("اطلاعات پاسخ"),
        default=dict,
        blank=True,
    )

    error_message = models.TextField(
        _("شرح خطا"),
        blank=True,
    )

    started_at = models.DateTimeField(
        _("زمان شروع"),
        auto_now_add=True,
    )

    finished_at = models.DateTimeField(
        _("زمان پایان"),
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = _("گزارش همگام‌سازی")
        verbose_name_plural = _("گزارش‌های همگام‌سازی")
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["integration", "status"]),
            models.Index(fields=["direction", "started_at"]),
        ]

    def __str__(self):
        return f"{self.integration.name} - {self.entity_type}"
