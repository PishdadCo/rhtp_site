from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.utils import timezone

from organization.models import Organization, Brand, Department


class Role(models.Model):

    class Scope(models.TextChoices):
        GLOBAL = "global", _("کل سامانه")
        ORGANIZATION = "organization", _("سازمان")
        BRAND = "brand", _("برند")
        DEPARTMENT = "department", _("واحد سازمانی")

    name = models.CharField(_("نام نقش"), max_length=100)
    code = models.SlugField(_("شناسه نقش"), max_length=100, unique=True)
    scope = models.CharField(
        _("محدوده نقش"), max_length=20,
        choices=Scope.choices, default=Scope.BRAND,
    )
    description = models.TextField(_("توضیحات"), blank=True)
    permissions = models.ManyToManyField(
        "auth.Permission", blank=True,
        related_name="access_roles", verbose_name=_("مجوزها"),
    )
    is_system = models.BooleanField(_("نقش سیستمی"), default=False)
    is_active = models.BooleanField(_("فعال"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("نقش")
        verbose_name_plural = _("نقش‌ها")
        ordering = ["name"]

    def __str__(self):
        return self.name


class UserRole(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="role_assignments",
        verbose_name=_("کاربر"),
    )
    role = models.ForeignKey(
        Role,
        on_delete=models.PROTECT,
        related_name="assignments",
        verbose_name=_("نقش"),
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="user_role_assignments",
        verbose_name=_("سازمان"),
    )
    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="user_role_assignments",
        verbose_name=_("برند"),
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="user_role_assignments",
        verbose_name=_("واحد سازمانی"),
    )
    is_active = models.BooleanField(_("فعال"), default=True)
    valid_from = models.DateTimeField(_("شروع اعتبار"), null=True, blank=True)
    valid_until = models.DateTimeField(_("پایان اعتبار"), null=True, blank=True)
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("تخصیص نقش")
        verbose_name_plural = _("تخصیص نقش‌ها")
        ordering = ["-assigned_at"]
        indexes = [
            models.Index(fields=["user", "is_active"]),
            models.Index(fields=["organization", "brand"]),
            models.Index(fields=["role", "is_active"]),
        ]

    def clean(self):
        super().clean()

        if not self.role_id:
            return

        scope = self.role.scope

        if scope == Role.Scope.GLOBAL:
            if any((self.organization_id, self.brand_id, self.department_id)):
                raise ValidationError(
                    "نقش سراسری نباید به سازمان، برند یا واحد محدود شود."
                )

        elif scope == Role.Scope.ORGANIZATION:
            if not self.organization_id:
                raise ValidationError("برای نقش سازمانی باید سازمان مشخص شود.")
            if self.brand_id or self.department_id:
                raise ValidationError(
                    "نقش سازمانی نباید به برند یا واحد محدود شود."
                )

        elif scope == Role.Scope.BRAND:
            if not self.brand_id or not self.organization_id:
                raise ValidationError(
                    "برای نقش برند باید هم سازمان و هم برند مشخص شوند."
                )
            if self.department_id:
                raise ValidationError("نقش برند نباید به واحد محدود شود.")
            if self.brand.organization_id != self.organization_id:
                raise ValidationError(
                    "برند انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست."
                )

        elif scope == Role.Scope.DEPARTMENT:
            if not self.department_id or not self.organization_id:
                raise ValidationError(
                    "برای نقش واحد سازمانی باید سازمان و واحد مشخص شوند."
                )
            if self.department.organization_id != self.organization_id:
                raise ValidationError(
                    "واحد انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست."
                )
            if self.department.brand_id != self.brand_id:
                raise ValidationError(
                    "برند تخصیص باید با برند تعریف‌شده برای واحد یکسان باشد."
                )
            if self.department.brand_id and self.department.brand.organization_id != self.department.organization_id:
                raise ValidationError("برند واحد سازمانی باید متعلق به همان سازمان واحد باشد.")

        if (
            self.valid_from
            and self.valid_until
            and self.valid_until <= self.valid_from
        ):
            raise ValidationError(
                {"valid_until": "پایان اعتبار باید بعد از شروع اعتبار باشد."}
            )

    def save(self, *args, **kwargs):
        # Enforce scope/date consistency for every normal save path,
        # not only when the object is submitted through a ModelForm.
        self.full_clean()
        return super().save(*args, **kwargs)

    @property
    def is_currently_valid(self):
        now = timezone.now()
        if not self.is_active or not self.role.is_active or not self.user.is_active:
            return False
        if self.valid_from and self.valid_from > now:
            return False
        if self.valid_until and self.valid_until <= now:
            return False
        if self.role.scope == Role.Scope.GLOBAL:
            return True
        if self.role.scope == Role.Scope.ORGANIZATION:
            return bool(self.organization_id and self.organization.is_active)
        if self.role.scope == Role.Scope.BRAND:
            return bool(
                self.brand_id and self.brand.is_active
                and self.brand.organization.is_active
                and self.organization_id == self.brand.organization_id
            )
        if self.role.scope == Role.Scope.DEPARTMENT:
            department = self.department
            return bool(
                department and department.is_active
                and department.organization.is_active
                and (not department.brand_id or department.brand.is_active)
                and self.organization_id == department.organization_id
                and self.brand_id == department.brand_id
                and (not department.brand_id or department.brand.organization_id == department.organization_id)
            )
        return False

    def __str__(self):
        return f"{self.user} - {self.role}"


class AuditEvent(models.Model):
    """Append-only audit trail for sensitive business and access records."""
    class Action(models.TextChoices):
        CREATED = "created", "ایجاد"
        UPDATED = "updated", "ویرایش"
        DELETED = "deleted", "حذف"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_events",
        verbose_name="عامل تغییر",
    )
    action = models.CharField("نوع اقدام", max_length=12, choices=Action.choices)
    app_label = models.CharField("اپلیکیشن", max_length=80)
    model_name = models.CharField("مدل", max_length=100)
    object_id = models.CharField("شناسه رکورد", max_length=64)
    object_repr = models.CharField("عنوان رکورد", max_length=255, blank=True)
    changed_fields = models.JSONField("فیلدهای تغییرکرده", default=list, blank=True)
    request_path = models.CharField("مسیر درخواست", max_length=500, blank=True)
    ip_address = models.GenericIPAddressField("IP", null=True, blank=True)
    created_at = models.DateTimeField("زمان ثبت", auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "رویداد حسابرسی"
        verbose_name_plural = "سوابق حسابرسی"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["app_label", "model_name", "object_id"], name="access_audit_target_idx"),
            models.Index(fields=["actor", "created_at"], name="access_audit_actor_time_idx"),
        ]

    def __str__(self):
        return f"{self.get_action_display()} {self.app_label}.{self.model_name}#{self.object_id}"
