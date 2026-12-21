
import json

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from organization.models import Organization, Brand

from .models import (
    Integration,
    IntegrationCredential,
    ExternalReference,
)


SENSITIVE_CONFIG_KEYS = {
    "apikey", "apisecret", "accesstoken", "refreshtoken", "secret",
    "secretkey", "password", "clientsecret", "privatekey", "authorization",
    "bearertoken", "credential", "credentials", "token",
}


def _normalized_config_key(key):
    return "".join(ch for ch in str(key).lower() if ch.isalnum())


def _find_sensitive_config_keys(value, path=""):
    found = []
    if isinstance(value, dict):
        for key, child in value.items():
            current = f"{path}.{key}" if path else str(key)
            normalized = _normalized_config_key(key)
            if (
                normalized in SENSITIVE_CONFIG_KEYS
                or any(marker in normalized for marker in ("secret", "password", "apikey", "privatekey", "credential"))
                or normalized.endswith("token")
                or normalized == "authheader"
            ):
                found.append(current)
            found.extend(_find_sensitive_config_keys(child, current))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_find_sensitive_config_keys(child, f"{path}[{index}]"))
    return found


def _remove_sensitive_config_keys(value):
    if isinstance(value, dict):
        return {
            key: _remove_sensitive_config_keys(child)
            for key, child in value.items()
            if not (
                _normalized_config_key(key) in SENSITIVE_CONFIG_KEYS
                or any(marker in _normalized_config_key(key) for marker in ("secret", "password", "apikey", "privatekey", "credential"))
                or _normalized_config_key(key).endswith("token")
                or _normalized_config_key(key) == "authheader"
            )
        }
    if isinstance(value, list):
        return [_remove_sensitive_config_keys(child) for child in value]
    return value


class IntegrationForm(forms.ModelForm):

    class Meta:
        model = Integration
        fields = [
            "organization",
            "brand",
            "name",
            "code",
            "system_name",
            "base_url",
            "auth_type",
            "status",
            "config",
            "description",
        ]

        widgets = {
            "config": forms.Textarea(attrs={
                "rows": 6,
                "dir": "ltr",
                "class": "font-mono text-sm",
                "placeholder": '{\n  "timeout": 30\n}',
            }),
            "description": forms.Textarea(attrs={
                "rows": 3,
            }),
            "base_url": forms.URLInput(attrs={
                "dir": "ltr",
                "placeholder": "https://api.example.com",
            }),
            "code": forms.TextInput(attrs={
                "dir": "ltr",
                "placeholder": "example-service",
            }),
        }

    def __init__(self, *args, organization=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["organization"].queryset = Organization.objects.filter(
            is_active=True
        ).order_by("name")

        self.fields["brand"].queryset = Brand.objects.filter(
            is_active=True
        ).select_related("organization").order_by("name")
        self.fields["config"].help_text = (
            "فقط تنظیمات غیرمحرمانه را وارد کنید. رمز، API Key، Token و Client Secret در این فیلد ذخیره نکنید؛ ذخیره رمزنگاری‌شده اعتبارنامه خروجی هنوز پیاده‌سازی نشده است."
        )
        self.fields["auth_type"].help_text = (
            "در وب‌هوک ورودی فعلاً فقط API Key و Bearer پشتیبانی می‌شوند. OAuth2 و احراز هویت خروجی هنوز سرویس و محل نگهداری رمزنگاری‌شده جداگانه می‌خواهند."
        )
        self.fields["status"].help_text = (
            "فعال‌بودن اتصال، دریافت وب‌هوک را برای API Key/Bearer مجاز می‌کند؛ همگام‌سازی خروجی و آزمون اتصال هنوز پیاده‌سازی نشده‌اند."
        )
        self.has_legacy_sensitive_config = False
        if self.instance.pk and isinstance(self.instance.config, dict):
            if _find_sensitive_config_keys(self.instance.config):
                self.has_legacy_sensitive_config = True
                self.initial["config"] = _remove_sensitive_config_keys(self.instance.config)
                self.fields["config"].help_text += (
                    " مقادیر محرمانه قدیمی از نمایش حذف شده‌اند؛ با ذخیره فرم، کلیدهای محرمانه قدیمی نیز از تنظیمات حذف می‌شوند."
                )

        if organization is not None:
            self.fields["organization"].queryset = (
                Organization.objects.filter(pk=organization.pk)
            )

            self.fields["brand"].queryset = Brand.objects.filter(
                organization=organization,
                is_active=True,
            ).order_by("name")

            if not self.instance.pk:
                self.initial["organization"] = organization

        if self.instance.pk:
            self.fields["organization"].queryset = Organization.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.organization_id)
            ).order_by("name")
            self.fields["organization"].disabled = True

            self.fields["brand"].queryset = Brand.objects.filter(
                organization=self.instance.organization
            ).filter(
                Q(is_active=True) | Q(pk=self.instance.brand_id)
            ).order_by("name")

        self._apply_styles()

    def _apply_styles(self):
        for name, field in self.fields.items():
            widget = field.widget

            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.update({
                    "class": "rounded border-slate-300 text-amber-700 focus:ring-amber-500",
                })
            elif isinstance(widget, forms.Select):
                widget.attrs.update({
                    "class": (
                        "w-full rounded-lg border border-slate-300 "
                        "bg-white px-3 py-2 text-sm "
                        "focus:border-amber-500 focus:ring-2 "
                        "focus:ring-amber-100"
                    ),
                })
            else:
                widget.attrs.update({
                    "class": (
                        "w-full rounded-lg border border-slate-300 "
                        "bg-white px-3 py-2 text-sm "
                        "focus:border-amber-500 focus:ring-2 "
                        "focus:ring-amber-100"
                    ),
                })

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("config") is None:
            cleaned_data["config"] = {}

        organization = cleaned_data.get("organization")
        brand = cleaned_data.get("brand")
        config = cleaned_data.get("config")

        if brand and organization:
            if brand.organization_id != organization.pk:
                self.add_error(
                    "brand",
                    "برند انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست.",
                )

        if config is not None and not isinstance(config, dict):
            self.add_error(
                "config",
                "تنظیمات اتصال باید یک ساختار JSON از نوع شیء باشد.",
            )
        elif isinstance(config, dict):
            if _find_sensitive_config_keys(config):
                self.add_error(
                    "config",
                    "کلیدهای محرمانه در تنظیمات JSON مجاز نیستند؛ ذخیره رمزنگاری‌شده اعتبارنامه خروجی هنوز در این اپ پیاده‌سازی نشده است.",
                )
            try:
                config_size = len(json.dumps(config, ensure_ascii=False, allow_nan=False).encode("utf-8"))
            except (TypeError, ValueError):
                self.add_error("config", "تنظیمات اتصال JSON معتبر نیست.")
            else:
                if config_size > 64 * 1024:
                    self.add_error("config", "حجم تنظیمات اتصال نباید بیشتر از ۶۴ کیلوبایت باشد.")

        return cleaned_data



class IntegrationCredentialForm(forms.ModelForm):

    expires_at = forms.DateTimeField(
        required=False,
        label="تاریخ انقضا",
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={
                "type": "datetime-local",
                "dir": "ltr",
            },
        ),
    )

    class Meta:
        model = IntegrationCredential
        fields = [
            "name",
            "expires_at",
        ]
        help_texts = {
            "name": "این کلید برای احراز هویت درخواست‌های ورودی به وب‌هوک پیشداد صادر می‌شود.",
        }

    def clean_expires_at(self):
        expires_at = self.cleaned_data.get("expires_at")
        if expires_at is not None:
            from django.utils import timezone
            if expires_at <= timezone.now():
                raise ValidationError("تاریخ انقضای اعتبارنامه باید در آینده باشد.")
        return expires_at


class ExternalReferenceForm(forms.ModelForm):

    class Meta:
        model = ExternalReference
        fields = [
            "integration",
            "entity_type",
            "external_id",
            "local_app",
            "local_model",
            "local_object_id",
            "external_updated_at",
        ]

        widgets = {
            "external_id": forms.TextInput(attrs={
                "dir": "ltr",
            }),
            "local_app": forms.TextInput(attrs={
                "dir": "ltr",
            }),
            "local_model": forms.TextInput(attrs={
                "dir": "ltr",
            }),
            "local_object_id": forms.TextInput(attrs={
                "dir": "ltr",
            }),
            "external_updated_at": forms.DateTimeInput(attrs={
                "type": "datetime-local",
                "dir": "ltr",
            }),
        }

    def __init__(self, *args, organization=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["integration"].queryset = (
            Integration.objects.filter(status=Integration.Status.ACTIVE).select_related(
                "organization",
                "brand",
            ).order_by("name")
        )
        if self.instance.pk:
            self.fields["integration"].queryset = Integration.objects.filter(
                Q(status=Integration.Status.ACTIVE) | Q(pk=self.instance.integration_id)
            ).select_related("organization", "brand").order_by("name")

        if organization is not None:
            self.fields["integration"].queryset = (
                self.fields["integration"].queryset.filter(
                    organization=organization
                )
            )

        for field in self.fields.values():
            field.widget.attrs.update({
                "class": (
                    "w-full rounded-lg border border-slate-300 "
                    "bg-white px-3 py-2 text-sm "
                    "focus:border-amber-500 focus:ring-2 "
                    "focus:ring-amber-100"
                ),
            })


class IntegrationFilterForm(forms.Form):

    status = forms.ChoiceField(
        label="وضعیت اتصال",
        required=False,
        choices=[
            ("", "همه وضعیت‌ها"),
            *Integration.Status.choices,
        ],
    )

    auth_type = forms.ChoiceField(
        label="روش احراز هویت",
        required=False,
        choices=[
            ("", "همه روش‌ها"),
            *Integration.AuthType.choices,
        ],
    )

    organization = forms.ModelChoiceField(
        label="سازمان",
        required=False,
        queryset=Organization.objects.none(),
        empty_label="همه سازمان‌ها",
    )

    def __init__(self, *args, organization=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["organization"].queryset = (
            Organization.objects.filter(is_active=True).order_by("name")
        )

        if organization is not None:
            self.fields["organization"].queryset = (
                Organization.objects.filter(pk=organization.pk)
            )

        for field in self.fields.values():
            field.widget.attrs.update({
                "class": (
                    "w-full rounded-lg border border-slate-300 "
                    "bg-white px-3 py-2 text-sm"
                ),
            })
