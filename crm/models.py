
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from parties.models import Party
from organization.models import Organization, Brand


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class CRMBaseModel(TimeStampedModel):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="%(class)s_records",
        verbose_name=_("سازمان"),
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="%(class)s_records",
        verbose_name=_("برند"),
    )

    class Meta:
        abstract = True

    def clean(self):
        super().clean()

        if self.brand_id and self.organization_id:
            if self.brand.organization_id != self.organization_id:
                raise ValidationError({
                    "brand": "برند انتخاب‌شده متعلق به این سازمان نیست."
                })
            if not self.brand.is_active:
                raise ValidationError({"brand": "برند غیرفعال قابل انتخاب نیست."})
        if self.organization_id and not self.organization.is_active:
            raise ValidationError({"organization": "سازمان غیرفعال قابل انتخاب نیست."})


class Lead(CRMBaseModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    class Source(models.TextChoices):
        WEBSITE = "website", _("وب‌سایت")
        INSTAGRAM = "instagram", _("اینستاگرام")
        TELEGRAM = "telegram", _("تلگرام")
        PHONE = "phone", _("تماس تلفنی")
        REFERRAL = "referral", _("معرفی")
        EVENT = "event", _("رویداد")
        ADVERTISING = "advertising", _("تبلیغات")
        OTHER = "other", _("سایر")

    class Status(models.TextChoices):
        NEW = "new", _("جدید")
        CONTACTED = "contacted", _("تماس گرفته‌شده")
        QUALIFIED = "qualified", _("واجد شرایط")
        CONVERTED = "converted", _("تبدیل‌شده به مشتری")
        LOST = "lost", _("از دست‌رفته")

    party = models.OneToOneField(
        Party,
        on_delete=models.PROTECT,
        related_name="lead",
        verbose_name=_("شخص یا سازمان"),
    )

    source = models.CharField(
        _("منبع جذب"),
        max_length=20,
        choices=Source.choices,
        default=Source.OTHER,
    )

    status = models.CharField(
        _("وضعیت سرنخ"),
        max_length=20,
        choices=Status.choices,
        default=Status.NEW,
    )

    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_leads",
        verbose_name=_("مسئول پیگیری"),
    )

    description = models.TextField(_("توضیحات"), blank=True)

    converted_at = models.DateTimeField(
        _("زمان تبدیل به مشتری"),
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = _("سرنخ فروش")
        verbose_name_plural = _("سرنخ‌های فروش")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["assigned_to", "status"]),
            models.Index(fields=["organization", "brand"]),
        ]

    def __str__(self):
        return str(self.party)


class Interaction(CRMBaseModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    class Channel(models.TextChoices):
        PHONE = "phone", _("تلفن")
        EMAIL = "email", _("ایمیل")
        MEETING = "meeting", _("جلسه حضوری")
        ONLINE_MEETING = "online_meeting", _("جلسه آنلاین")
        WHATSAPP = "whatsapp", _("واتساپ")
        TELEGRAM = "telegram", _("تلگرام")
        INSTAGRAM = "instagram", _("اینستاگرام")
        OTHER = "other", _("سایر")

    class Direction(models.TextChoices):
        INBOUND = "inbound", _("دریافتی")
        OUTBOUND = "outbound", _("ارسالی")

    class Status(models.TextChoices):
        COMPLETED = "completed", _("انجام‌شده")
        PLANNED = "planned", _("برنامه‌ریزی‌شده")
        CANCELLED = "cancelled", _("لغوشده")

    party = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        related_name="interactions",
        verbose_name=_("شخص یا سازمان"),
    )

    lead = models.ForeignKey(
        Lead,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="interactions",
        verbose_name=_("سرنخ مرتبط"),
    )

    channel = models.CharField(
        _("روش ارتباط"),
        max_length=20,
        choices=Channel.choices,
    )

    direction = models.CharField(
        _("جهت ارتباط"),
        max_length=10,
        choices=Direction.choices,
        default=Direction.OUTBOUND,
    )

    status = models.CharField(
        _("وضعیت"),
        max_length=15,
        choices=Status.choices,
        default=Status.COMPLETED,
    )

    subject = models.CharField(
        _("موضوع"),
        max_length=200,
    )

    description = models.TextField(_("شرح تعامل"), blank=True)

    responsible_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="crm_interactions",
        verbose_name=_("مسئول ارتباط"),
    )

    occurred_at = models.DateTimeField(_("زمان ارتباط"))

    follow_up_at = models.DateTimeField(
        _("زمان پیگیری بعدی"),
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = _("تعامل با مشتری")
        verbose_name_plural = _("تعاملات با مشتریان")
        ordering = ["-occurred_at"]
        indexes = [
            models.Index(fields=["party", "occurred_at"]),
            models.Index(fields=["responsible_user", "status"]),
            models.Index(fields=["follow_up_at", "status"]),
        ]

    def clean(self):
        super().clean()

        if self.lead_id and self.party_id:
            if self.lead.party_id != self.party_id:
                raise ValidationError({"lead": "سرنخ انتخاب‌شده متعلق به این شخص یا سازمان نیست."})
            if self.lead.organization_id != self.organization_id or self.lead.brand_id != self.brand_id:
                raise ValidationError({"lead": "سازمان و برند سرنخ با تعامل مطابقت ندارند."})

        if self.follow_up_at and self.occurred_at:
            if self.follow_up_at < self.occurred_at:
                raise ValidationError({
                    "follow_up_at": "زمان پیگیری نمی‌تواند قبل از زمان ارتباط باشد."
                })

    def __str__(self):
        return self.subject


class Opportunity(CRMBaseModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    class Stage(models.TextChoices):
        DISCOVERY = "discovery", _("شناسایی نیاز")
        PROPOSAL = "proposal", _("ارائه پیشنهاد")
        NEGOTIATION = "negotiation", _("مذاکره")
        WON = "won", _("موفق")
        LOST = "lost", _("ناموفق")

    party = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        related_name="opportunities",
        verbose_name=_("مشتری یا طرف تجاری"),
    )

    lead = models.ForeignKey(
        Lead,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="opportunities",
        verbose_name=_("سرنخ مرتبط"),
    )

    title = models.CharField(
        _("عنوان فرصت فروش"),
        max_length=200,
    )

    stage = models.CharField(
        _("مرحله فروش"),
        max_length=20,
        choices=Stage.choices,
        default=Stage.DISCOVERY,
    )

    estimated_value = models.DecimalField(
        _("ارزش تخمینی"),
        max_digits=18,
        decimal_places=2,
        default=0,
    )

    probability = models.PositiveSmallIntegerField(
        _("احتمال موفقیت (درصد)"),
        default=0,
    )

    expected_close_date = models.DateField(
        _("تاریخ احتمالی نهایی‌شدن"),
        null=True,
        blank=True,
    )

    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="assigned_opportunities",
        verbose_name=_("مسئول فروش"),
    )

    description = models.TextField(_("توضیحات"), blank=True)

    closed_at = models.DateTimeField(
        _("زمان نهایی‌شدن"),
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = _("فرصت فروش")
        verbose_name_plural = _("فرصت‌های فروش")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["stage", "expected_close_date"]),
            models.Index(fields=["assigned_to", "stage"]),
            models.Index(fields=["organization", "brand"]),
        ]

    def clean(self):
        super().clean()

        if self.probability > 100:
            raise ValidationError({
                "probability": "احتمال موفقیت باید بین صفر تا صد باشد."
            })

        if self.estimated_value < 0:
            raise ValidationError({
                "estimated_value": "ارزش تخمینی نمی‌تواند منفی باشد."
            })

        if self.lead_id and self.party_id:
            if self.lead.party_id != self.party_id:
                raise ValidationError({"lead": "سرنخ انتخاب‌شده متعلق به این شخص یا سازمان نیست."})
            if self.lead.organization_id != self.organization_id or self.lead.brand_id != self.brand_id:
                raise ValidationError({"lead": "سازمان و برند سرنخ با فرصت فروش مطابقت ندارند."})

        if self.stage in (self.Stage.WON, self.Stage.LOST) and not self.closed_at:
            # زمان نهایی‌شدن در صورت تغییر وضعیت نهایی می‌تواند توسط کاربر تکمیل شود.
            pass

    def __str__(self):
        return self.title
