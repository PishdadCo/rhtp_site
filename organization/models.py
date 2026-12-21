
from django.db import models
from django.utils.translation import gettext_lazy as _


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Organization(TimeStampedModel):
    name = models.CharField(
        _("نام سازمان"),
        max_length=200,
    )

    legal_name = models.CharField(
        _("نام رسمی شخصیت حقوقی"),
        max_length=255,
        blank=True,
    )

    registration_number = models.CharField(
        _("شماره ثبت"),
        max_length=50,
        blank=True,
    )

    national_id = models.CharField(
        _("شناسه ملی"),
        max_length=20,
        blank=True,
    )

    economic_code = models.CharField(
        _("کد اقتصادی"),
        max_length=50,
        blank=True,
    )

    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("سازمان")
        verbose_name_plural = _("سازمان‌ها")
        ordering = ["name"]

    def __str__(self):
        return self.name


class Brand(TimeStampedModel):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="brands",
        verbose_name=_("سازمان مالک"),
    )

    name = models.CharField(
        _("نام برند"),
        max_length=150,
    )

    code = models.SlugField(
        _("شناسه انگلیسی"),
        max_length=50,
        unique=True,
    )

    website = models.URLField(
        _("وب‌سایت"),
        blank=True,
    )

    description = models.TextField(
        _("توضیحات"),
        blank=True,
    )

    color = models.CharField(
        _("رنگ سازمانی"),
        max_length=7,
        blank=True,
    )

    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("برند")
        verbose_name_plural = _("برندها")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="unique_brand_name_per_organization",
            ),
        ]

    def __str__(self):
        return self.name


class Department(TimeStampedModel):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="departments",
        verbose_name=_("سازمان"),
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        related_name="departments",
        null=True,
        blank=True,
        verbose_name=_("برند"),
    )

    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        related_name="children",
        null=True,
        blank=True,
        verbose_name=_("واحد بالادستی"),
    )

    name = models.CharField(
        _("نام واحد"),
        max_length=150,
    )

    code = models.SlugField(
        _("شناسه انگلیسی"),
        max_length=50,
    )

    description = models.TextField(
        _("توضیحات"),
        blank=True,
    )

    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("واحد سازمانی")
        verbose_name_plural = _("واحدهای سازمانی")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                name="unique_department_code_per_organization",
            ),
        ]

    def __str__(self):
        return self.name


class Position(TimeStampedModel):
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="positions",
        verbose_name=_("سازمان"),
    )

    title = models.CharField(
        _("عنوان سمت"),
        max_length=150,
    )

    code = models.SlugField(
        _("شناسه انگلیسی"),
        max_length=50,
    )

    description = models.TextField(
        _("شرح سمت"),
        blank=True,
    )

    is_managerial = models.BooleanField(
        _("سمت مدیریتی"),
        default=False,
    )

    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("سمت سازمانی")
        verbose_name_plural = _("سمت‌های سازمانی")
        ordering = ["title"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                name="unique_position_code_per_organization",
            ),
        ]

    def __str__(self):
        return self.title
