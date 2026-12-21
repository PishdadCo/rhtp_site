
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from organization.models import Organization, Brand


class Party(models.Model):

    class PartyType(models.TextChoices):
        PERSON = "person", _("شخص حقیقی")
        COMPANY = "company", _("شخص حقوقی")

    class Status(models.TextChoices):
        ACTIVE = "active", _("فعال")
        INACTIVE = "inactive", _("غیرفعال")
        BLOCKED = "blocked", _("مسدود")

    party_type = models.CharField(
        _("نوع طرف حساب"),
        max_length=20,
        choices=PartyType.choices,
    )

    display_name = models.CharField(
        _("نام نمایشی"),
        max_length=255,
    )

    status = models.CharField(
        _("وضعیت"),
        max_length=20,
        choices=Status.choices,
        default=Status.ACTIVE,
    )

    notes = models.TextField(
        _("یادداشت‌ها"),
        blank=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_parties",
        verbose_name=_("ایجادکننده پرونده"),
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("طرف حساب")
        verbose_name_plural = _("طرف‌های حساب")
        ordering = ["display_name"]
        indexes = [
            models.Index(fields=["party_type", "status"]),
            models.Index(fields=["display_name"]),
        ]

    def clean(self):
        super().clean()

        if self.party_type == self.PartyType.PERSON and self.pk:
            if hasattr(self, "company_profile"):
                raise ValidationError(
                    "شخص حقیقی نمی‌تواند پروفایل شرکتی داشته باشد."
                )

        if self.party_type == self.PartyType.COMPANY and self.pk:
            if hasattr(self, "person_profile"):
                raise ValidationError(
                    "شخص حقوقی نمی‌تواند پروفایل شخصی داشته باشد."
                )

    def __str__(self):
        return self.display_name


class PersonProfile(models.Model):

    party = models.OneToOneField(
        Party,
        on_delete=models.PROTECT,
        related_name="person_profile",
        verbose_name=_("پرونده طرف حساب"),
    )
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="party_profile",
        verbose_name=_("حساب کاربری"),
    )

    first_name = models.CharField(
        _("نام"),
        max_length=100,
    )

    last_name = models.CharField(
        _("نام خانوادگی"),
        max_length=100,
    )

    national_id = models.CharField(
        _("کد ملی"),
        max_length=10,
        blank=True,
        db_index=True,
    )

    birth_date = models.DateField(
        _("تاریخ تولد"),
        null=True,
        blank=True,
    )
    

    class Meta:
        verbose_name = _("اطلاعات شخص حقیقی")
        verbose_name_plural = _("اطلاعات اشخاص حقیقی")

    def __str__(self):
        return f"{self.first_name} {self.last_name}"


class CompanyProfile(models.Model):

    party = models.OneToOneField(
        Party,
        on_delete=models.PROTECT,
        related_name="company_profile",
        verbose_name=_("پرونده طرف حساب"),
    )

    legal_name = models.CharField(
        _("نام رسمی شرکت"),
        max_length=255,
        blank=True,
    )

    national_id = models.CharField(
        _("شناسه ملی"),
        max_length=20,
        blank=True,
        db_index=True,
    )

    registration_number = models.CharField(
        _("شماره ثبت"),
        max_length=50,
        blank=True,
    )

    economic_code = models.CharField(
        _("کد اقتصادی"),
        max_length=50,
        blank=True,
    )

    website = models.URLField(
        _("وب‌سایت"),
        blank=True,
    )

    class Meta:
        verbose_name = _("اطلاعات شخص حقوقی")
        verbose_name_plural = _("اطلاعات اشخاص حقوقی")

    def __str__(self):
        return self.legal_name or self.party.display_name


class PartyRole(models.Model):

    class RoleType(models.TextChoices):
        CUSTOMER = "customer", _("مشتری")
        SUPPLIER = "supplier", _("تأمین‌کننده")
        PARTNER = "partner", _("شریک تجاری")
        CONTRACTOR = "contractor", _("پیمانکار")
        LEAD = "lead", _("سرنخ فروش")

    party = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        related_name="roles",
        verbose_name=_("طرف حساب"),
    )

    role = models.CharField(
        _("نوع ارتباط"),
        max_length=20,
        choices=RoleType.choices,
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="party_roles",
        verbose_name=_("سازمان"),
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="party_roles",
        verbose_name=_("برند"),
    )

    is_active = models.BooleanField(
        _("فعال"),
        default=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("نقش طرف حساب")
        verbose_name_plural = _("نقش‌های طرف حساب")
        indexes = [
            models.Index(fields=["party", "role"]),
            models.Index(fields=["organization", "brand"]),
        ]

    def clean(self):
        super().clean()

        if self.brand_id:
            if not self.organization_id:
                self.organization = self.brand.organization
            elif self.brand.organization_id != self.organization_id:
                raise ValidationError(
                    "برند انتخاب‌شده متعلق به سازمان مشخص‌شده نیست."
                )

    def __str__(self):
        return f"{self.party} - {self.get_role_display()}"


class ContactPoint(models.Model):

    class ContactType(models.TextChoices):
        MOBILE = "mobile", _("موبایل")
        PHONE = "phone", _("تلفن ثابت")
        EMAIL = "email", _("ایمیل")
        WEBSITE = "website", _("وب‌سایت")

    party = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        related_name="contact_points",
        verbose_name=_("طرف حساب"),
    )

    contact_type = models.CharField(
        _("نوع راه ارتباطی"),
        max_length=20,
        choices=ContactType.choices,
    )

    value = models.CharField(
        _("مقدار"),
        max_length=255,
    )

    label = models.CharField(
        _("عنوان"),
        max_length=100,
        blank=True,
    )

    is_primary = models.BooleanField(
        _("راه ارتباطی اصلی"),
        default=False,
    )

    is_verified = models.BooleanField(
        _("تأییدشده"),
        default=False,
    )

    is_active = models.BooleanField(
        _("فعال"),
        default=True,
    )

    class Meta:
        verbose_name = _("راه ارتباطی")
        verbose_name_plural = _("راه‌های ارتباطی")
        indexes = [
            models.Index(fields=["party", "contact_type"]),
        ]

    def __str__(self):
        return f"{self.get_contact_type_display()}: {self.value}"


class Address(models.Model):

    class AddressType(models.TextChoices):
        HOME = "home", _("منزل")
        OFFICE = "office", _("محل کار")
        BILLING = "billing", _("صورتحساب")
        SHIPPING = "shipping", _("ارسال")

    party = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        related_name="addresses",
        verbose_name=_("طرف حساب"),
    )

    address_type = models.CharField(
        _("نوع نشانی"),
        max_length=20,
        choices=AddressType.choices,
        default=AddressType.OFFICE,
    )

    title = models.CharField(
        _("عنوان نشانی"),
        max_length=100,
        blank=True,
    )

    province = models.CharField(
        _("استان"),
        max_length=100,
        blank=True,
    )

    city = models.CharField(
        _("شهر"),
        max_length=100,
        blank=True,
    )

    postal_code = models.CharField(
        _("کد پستی"),
        max_length=20,
        blank=True,
    )

    address = models.TextField(
        _("نشانی کامل"),
    )

    is_primary = models.BooleanField(
        _("نشانی اصلی"),
        default=False,
    )

    is_active = models.BooleanField(
        _("فعال"),
        default=True,
    )

    class Meta:
        verbose_name = _("نشانی")
        verbose_name_plural = _("نشانی‌ها")

    def __str__(self):
        return self.title or self.address[:60]
        

class PartyRelationship(models.Model):

    class RelationshipType(models.TextChoices):
        EMPLOYEE = "employee", _("کارمند")
        INSTRUCTOR = "instructor", _("مدرس")
        STUDENT = "student", _("هنرجو")
        REPRESENTATIVE = "representative", _("نماینده")
        CONTACT_PERSON = "contact_person", _("شخص رابط")
        PARTNER = "partner", _("شریک")
        CONTRACTOR = "contractor", _("پیمانکار")
        CUSTOMER = "customer", _("مشتری")
        SUPPLIER = "supplier", _("تأمین‌کننده")
        OWNER = "owner", _("مالک")
        OTHER = "other", _("سایر")

    party = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        related_name="relationships",
        verbose_name=_("شخص یا طرف حساب اصلی"),
    )

    related_party = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="related_relationships",
        verbose_name=_("طرف حساب مرتبط"),
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="party_relationships",
        verbose_name=_("سازمان مرتبط"),
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="party_relationships",
        verbose_name=_("برند مرتبط"),
    )

    relationship_type = models.CharField(
        _("نوع ارتباط"),
        max_length=30,
        choices=RelationshipType.choices,
    )

    title = models.CharField(
        _("عنوان یا سمت"),
        max_length=150,
        blank=True,
    )

    is_primary = models.BooleanField(
        _("ارتباط اصلی"),
        default=False,
    )

    is_active = models.BooleanField(
        _("فعال"),
        default=True,
    )

    valid_from = models.DateField(
        _("شروع ارتباط"),
        null=True,
        blank=True,
    )

    valid_until = models.DateField(
        _("پایان ارتباط"),
        null=True,
        blank=True,
    )

    notes = models.TextField(
        _("توضیحات"),
        blank=True,
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("ارتباط طرف حساب")
        verbose_name_plural = _("ارتباطات طرف حساب")
        ordering = ["-created_at"]

        indexes = [
            models.Index(fields=["party", "relationship_type"]),
            models.Index(fields=["organization", "brand"]),
            models.Index(fields=["is_active"]),
        ]

    def clean(self):
        super().clean()

        has_org_target = bool(self.organization_id or self.brand_id)
        targets = int(bool(self.related_party_id)) + int(has_org_target)

        if targets != 1:
            raise ValidationError(
                "باید یک مقصد ارتباطی از نوع طرف‌حساب، سازمان یا برند مشخص شود."
            )

        if self.related_party_id == self.party_id and self.party_id:
            raise ValidationError(
                "یک طرف حساب نمی‌تواند با خودش ارتباط داشته باشد."
            )

        if self.brand_id:
            if not self.organization_id:
                self.organization = self.brand.organization
            elif self.brand.organization_id != self.organization_id:
                raise ValidationError(
                    "برند انتخاب‌شده متعلق به سازمان مشخص‌شده نیست."
                )

        if (
            self.valid_from
            and self.valid_until
            and self.valid_until < self.valid_from
        ):
            raise ValidationError(
                "تاریخ پایان نمی‌تواند قبل از تاریخ شروع باشد."
            )

    def __str__(self):
        return (
            f"{self.party} - "
            f"{self.get_relationship_type_display()}"
        )

