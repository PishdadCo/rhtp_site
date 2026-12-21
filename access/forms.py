from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.db.models import Q

from organization.models import Organization, Brand, Department
from .models import Role, UserRole


User = get_user_model()


class TailwindFormMixin:
    input_class = (
        "w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 "
        "text-sm text-slate-700 outline-none transition "
        "focus:border-amber-500 focus:ring-2 focus:ring-amber-100"
    )
    checkbox_class = (
        "h-4 w-4 rounded border-slate-300 text-amber-700 "
        "focus:ring-amber-500"
    )

    def apply_tailwind_classes(self):
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = self.checkbox_class
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                widget.attrs["class"] = self.input_class
                if isinstance(widget, forms.SelectMultiple):
                    widget.attrs["size"] = "8"
            elif isinstance(widget, forms.Textarea):
                widget.attrs["class"] = self.input_class
                widget.attrs.setdefault("rows", 4)
            else:
                widget.attrs["class"] = self.input_class


class RoleForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = Role
        fields = [
            "name", "code", "scope", "description", "permissions", "is_active",
        ]
        widgets = {
            "description": forms.Textarea(),
            "permissions": forms.SelectMultiple(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["permissions"].queryset = (
            Permission.objects.select_related("content_type")
            .order_by("content_type__app_label", "codename")
        )
        self.fields["permissions"].label_from_instance = (
            lambda permission: (
                f"{permission.content_type.app_label} | "
                f"{permission.name} ({permission.codename})"
            )
        )
        self.fields["permissions"].help_text = (
            "مجوزهای موردنیاز این نقش را انتخاب کنید."
        )
        self.fields["code"].help_text = (
            "شناسه یکتا و انگلیسی نقش؛ مانند organization-manager"
        )
        self.fields["scope"].help_text = (
            "محدوده اعتبار این نقش: کل سامانه، سازمان، برند یا واحد. نقش سراسری به همه داده‌های سامانه دسترسی می‌دهد و فقط برای مسئولان ارشد مناسب است."
        )
        self.fields["permissions"].help_text = (
            "تغییر مجوزهای این نقش بلافاصله روی تمام تخصیص‌های معتبر آن اثر می‌گذارد."
        )
        self.apply_tailwind_classes()

    def clean_code(self):
        code = self.cleaned_data["code"].strip().lower()
        queryset = Role.objects.filter(code=code)
        if self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise ValidationError("این شناسه نقش قبلاً ثبت شده است.")
        return code

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise ValidationError("نام نقش الزامی است.")
        return name

    def clean(self):
        cleaned_data = super().clean()
        if not self.instance.pk:
            return cleaned_data

        if self.instance.is_system:
            protected_fields = ("code", "scope", "permissions", "is_active")
            for field_name in protected_fields:
                if field_name in self.changed_data:
                    self.add_error(
                        field_name,
                        "این مشخصه برای نقش سیستمی قابل تغییر نیست.",
                    )

        new_scope = cleaned_data.get("scope")
        if (
            new_scope
            and new_scope != self.instance.scope
            and self.instance.assignments.exists()
        ):
            self.add_error(
                "scope",
                "محدوده نقشی که سابقه تخصیص دارد قابل تغییر نیست. یک نقش جدید بسازید.",
            )

        return cleaned_data


class UserRoleForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = UserRole
        fields = [
            "user", "role", "organization", "brand", "department",
            "is_active", "valid_from", "valid_until",
        ]
        widgets = {
            "valid_from": forms.DateTimeInput(
                attrs={"type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
            "valid_until": forms.DateTimeInput(
                attrs={"type": "datetime-local"},
                format="%Y-%m-%dT%H:%M",
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["user"].queryset = User.objects.filter(
            Q(is_active=True) | Q(pk=self.instance.user_id if self.instance.pk else None)
        ).order_by("email")
        self.fields["role"].queryset = Role.objects.filter(
            Q(is_active=True) | Q(pk=self.instance.role_id if self.instance.pk else None)
        ).order_by("name")
        self.fields["organization"].queryset = Organization.objects.filter(
            Q(is_active=True)
            | Q(pk=self.instance.organization_id if self.instance.pk else None)
        ).order_by("name")
        self.fields["brand"].queryset = (
            Brand.objects.filter(
                Q(is_active=True)
                | Q(pk=self.instance.brand_id if self.instance.pk else None)
            ).select_related("organization").order_by("name")
        )
        self.fields["department"].queryset = (
            Department.objects.filter(
                Q(is_active=True)
                | Q(pk=self.instance.department_id if self.instance.pk else None)
            ).select_related("organization", "brand").order_by("name")
        )

        self.fields["valid_from"].input_formats = ["%Y-%m-%dT%H:%M"]
        self.fields["valid_until"].input_formats = ["%Y-%m-%dT%H:%M"]
        self.fields["user"].label_from_instance = (
            lambda user: f"{user.get_full_name() or user.email} ({user.email})"
        )
        self.fields["role"].help_text = (
            "نقشی را انتخاب کنید که قرار است به کاربر تخصیص داده شود."
        )
        self.fields["valid_from"].help_text = (
            "در صورت خالی بودن، اعتبار از زمان تخصیص آغاز می‌شود."
        )
        self.fields["valid_until"].help_text = (
            "در صورت خالی بودن، تاریخ پایان اعتبار تعیین نمی‌شود."
        )
        if self.instance and self.instance.pk:
            # Keep assignment identity and scope immutable so edits do not erase history.
            for field_name in ("user", "role", "organization", "brand", "department", "valid_from"):
                self.fields[field_name].disabled = True
            self.fields["valid_until"].help_text = (
                "برای تغییر کاربر، نقش یا محدوده، تخصیص قبلی را غیرفعال و یک تخصیص جدید ایجاد کنید."
            )
        self.apply_tailwind_classes()

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get("role")
        organization = cleaned_data.get("organization")
        brand = cleaned_data.get("brand")
        department = cleaned_data.get("department")

        if not role:
            return cleaned_data

        if role.scope == Role.Scope.GLOBAL:
            cleaned_data["organization"] = None
            cleaned_data["brand"] = None
            cleaned_data["department"] = None

        elif role.scope == Role.Scope.ORGANIZATION:
            if not organization:
                self.add_error("organization", "برای نقش سازمانی، انتخاب سازمان الزامی است.")
            cleaned_data["brand"] = None
            cleaned_data["department"] = None

        elif role.scope == Role.Scope.BRAND:
            cleaned_data["department"] = None
            if not brand:
                self.add_error("brand", "برای نقش برند، انتخاب برند الزامی است.")
            elif not organization:
                cleaned_data["organization"] = brand.organization
            elif brand.organization_id != organization.pk:
                self.add_error("brand", "این برند متعلق به سازمان انتخاب‌شده نیست.")

        elif role.scope == Role.Scope.DEPARTMENT:
            if not department:
                self.add_error("department", "برای نقش واحد، انتخاب واحد سازمانی الزامی است.")
            else:
                if organization and organization.pk != department.organization_id:
                    self.add_error("department", "این واحد متعلق به سازمان انتخاب‌شده نیست.")
                cleaned_data["organization"] = department.organization
                if brand and brand.pk != department.brand_id:
                    self.add_error("brand", "برند انتخاب‌شده با برند تعریف‌شده برای واحد یکسان نیست.")
                cleaned_data["brand"] = department.brand

        valid_from = cleaned_data.get("valid_from")
        valid_until = cleaned_data.get("valid_until")
        if valid_from and valid_until and valid_until <= valid_from:
            self.add_error("valid_until", "پایان اعتبار باید بعد از شروع اعتبار باشد.")

        return cleaned_data
