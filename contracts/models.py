
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.core.validators import MinValueValidator
from django.utils.translation import gettext_lazy as _

from parties.models import Party
from organization.models import Organization, Brand


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Contract(TimeStampedModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    class ContractType(models.TextChoices):
        SERVICE = "service", _("ارائه خدمات")
        PURCHASE = "purchase", _("خرید")
        SALES = "sales", _("فروش")
        PARTNERSHIP = "partnership", _("مشارکت")
        EMPLOYMENT = "employment", _("استخدام")
        CONSULTING = "consulting", _("مشاوره")
        OTHER = "other", _("سایر")

    class Status(models.TextChoices):
        DRAFT = "draft", _("پیش‌نویس")
        REVIEW = "review", _("در حال بررسی")
        APPROVED = "approved", _("تأییدشده")
        ACTIVE = "active", _("فعال")
        COMPLETED = "completed", _("اتمام‌یافته")
        TERMINATED = "terminated", _("فسخ‌شده")
        CANCELLED = "cancelled", _("لغوشده")

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="contracts",
        verbose_name=_("سازمان"),
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="contracts",
        verbose_name=_("برند"),
    )

    contract_number = models.CharField(
        _("شماره قرارداد"),
        max_length=50,
    )

    title = models.CharField(
        _("عنوان قرارداد"),
        max_length=250,
    )

    contract_type = models.CharField(
        _("نوع قرارداد"),
        max_length=20,
        choices=ContractType.choices,
    )

    status = models.CharField(
        _("وضعیت قرارداد"),
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )

    parties = models.ManyToManyField(
        Party,
        through="ContractParty",
        related_name="contracts",
        verbose_name=_("طرفین قرارداد"),
    )

    opportunity = models.ForeignKey(
        "crm.Opportunity",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="contracts",
        verbose_name=_("فرصت فروش مرتبط"),
    )

    start_date = models.DateField(_("تاریخ شروع"), null=True, blank=True)
    end_date = models.DateField(_("تاریخ پایان"), null=True, blank=True)
    signed_date = models.DateField(_("تاریخ امضا"), null=True, blank=True)

    total_amount = models.DecimalField(
        _("مبلغ قرارداد"),
        max_digits=18,
        decimal_places=2,
        default=0,
    )

    currency = models.CharField(
        _("واحد پول"),
        max_length=3,
        default="IRR",
    )

    payment_terms = models.TextField(
        _("شرایط پرداخت"),
        blank=True,
    )

    description = models.TextField(_("شرح قرارداد"), blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_contracts",
        verbose_name=_("ایجادکننده"),
    )

    class Meta:
        verbose_name = _("قرارداد")
        verbose_name_plural = _("قراردادها")
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "contract_number"],
                name="unique_contract_number_per_org",
            ),
            models.CheckConstraint(
                condition=Q(total_amount__gte=0),
                name="contract_amount_nonnegative",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["brand", "status"]),
            models.Index(fields=["start_date", "end_date"]),
        ]

    def clean(self):
        super().clean()

        if self.brand_id and self.organization_id:
            if self.brand.organization_id != self.organization_id:
                raise ValidationError({
                    "brand": "برند انتخاب‌شده متعلق به این سازمان نیست."
                })

        if self.start_date and self.end_date:
            if self.end_date < self.start_date:
                raise ValidationError({
                    "end_date": "تاریخ پایان نمی‌تواند قبل از تاریخ شروع باشد."
                })

        if self.signed_date and self.start_date:
            if self.signed_date > self.start_date:
                raise ValidationError({
                    "signed_date": "تاریخ امضا نمی‌تواند بعد از تاریخ شروع باشد."
                })

        if self.contract_number:
            self.contract_number = self.contract_number.strip()
            if not self.contract_number:
                raise ValidationError({
                    "contract_number": "شماره قرارداد الزامی است."
                })

        if self.opportunity_id:
            if self.opportunity.organization_id != self.organization_id:
                raise ValidationError({
                    "opportunity": "فرصت فروش متعلق به این سازمان نیست."
                })

            if self.brand_id and self.opportunity.brand_id:
                if self.opportunity.brand_id != self.brand_id:
                    raise ValidationError({
                        "opportunity": "فرصت فروش متعلق به این برند نیست."
                    })

    def __str__(self):
        return f"{self.contract_number} - {self.title}"


class ContractParty(TimeStampedModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    class Role(models.TextChoices):
        CLIENT = "client", _("کارفرما / مشتری")
        CONTRACTOR = "contractor", _("پیمانکار")
        SELLER = "seller", _("فروشنده")
        BUYER = "buyer", _("خریدار")
        PARTNER = "partner", _("شریک")
        GUARANTOR = "guarantor", _("ضامن")
        OTHER = "other", _("سایر")

    contract = models.ForeignKey(
        Contract,
        on_delete=models.CASCADE,
        related_name="contract_parties",
        verbose_name=_("قرارداد"),
    )

    party = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        related_name="contract_roles",
        verbose_name=_("شخص یا سازمان"),
    )

    role = models.CharField(
        _("نقش در قرارداد"),
        max_length=20,
        choices=Role.choices,
    )

    is_primary = models.BooleanField(
        _("طرف اصلی قرارداد"),
        default=False,
    )

    description = models.TextField(_("توضیحات"), blank=True)

    class Meta:
        verbose_name = _("طرف قرارداد")
        verbose_name_plural = _("طرفین قرارداد")
        constraints = [
            models.UniqueConstraint(
                fields=["contract", "party", "role"],
                name="unique_party_role_per_contract",
            ),
        ]

    def __str__(self):
        return f"{self.party} - {self.get_role_display()}"


class ContractAmendment(TimeStampedModel):

    is_active = models.BooleanField("فعال", default=True, db_index=True)

    contract = models.ForeignKey(
        Contract,
        on_delete=models.PROTECT,
        related_name="amendments",
        verbose_name=_("قرارداد اصلی"),
    )

    amendment_number = models.PositiveSmallIntegerField(
        _("شماره الحاقیه"),
        validators=[MinValueValidator(1)],
    )

    title = models.CharField(
        _("عنوان الحاقیه"),
        max_length=200,
    )

    amendment_date = models.DateField(_("تاریخ الحاقیه"))

    description = models.TextField(_("شرح تغییرات"))

    previous_amount = models.DecimalField(
        _("مبلغ قبل از الحاقیه"),
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
    )

    new_amount = models.DecimalField(
        _("مبلغ جدید"),
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_contract_amendments",
        verbose_name=_("ایجادکننده"),
    )

    class Meta:
        verbose_name = _("الحاقیه قرارداد")
        verbose_name_plural = _("الحاقیه‌های قرارداد")
        ordering = ["amendment_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["contract", "amendment_number"],
                name="unique_amendment_number_per_contract",
            ),
        ]

    def clean(self):
        super().clean()

        if self.previous_amount is not None and self.previous_amount < 0:
            raise ValidationError({
                "previous_amount": "مبلغ نمی‌تواند منفی باشد."
            })

        if self.new_amount is not None and self.new_amount < 0:
            raise ValidationError({
                "new_amount": "مبلغ نمی‌تواند منفی باشد."
            })

    def __str__(self):
        return f"{self.contract.contract_number} - الحاقیه {self.amendment_number}"
