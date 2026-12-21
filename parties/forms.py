
from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model, password_validation
from django.db import transaction
from django.db.models import Q

from organization.models import Organization, Brand, Department
from access.models import Role, UserRole
from access.scoping import active_permission_assignments, scope_queryset

User = get_user_model()
PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

from .models import (
    Party,
    PersonProfile,
    CompanyProfile,
    PartyRole,
    ContactPoint,
    Address,
    PartyRelationship,
)


class TailwindFormMixin:
    """
    اعمال استایل یکپارچه Tailwind به فرم‌ها.
    """

    input_class = (
        "w-full rounded-xl border border-slate-300 bg-white px-4 py-2.5 "
        "text-sm text-slate-800 outline-none transition "
        "focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
    )

    checkbox_class = (
        "h-4 w-4 rounded border-slate-300 text-blue-600 "
        "focus:ring-blue-500"
    )

    select_class = input_class

    textarea_class = input_class + " min-h-28"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for name, field in self.fields.items():
            widget = field.widget

            if isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = self.checkbox_class

            elif isinstance(widget, forms.Select):
                widget.attrs["class"] = self.select_class

            elif isinstance(widget, forms.Textarea):
                widget.attrs["class"] = self.textarea_class

            else:
                widget.attrs["class"] = self.input_class

            if field.required:
                widget.attrs["required"] = True


class PartyForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = Party
        fields = [
            "party_type",
            "display_name",
            "status",
            "notes",
        ]

        widgets = {
            "notes": forms.Textarea(attrs={"rows": 4}),
        }

    def clean_display_name(self):
        value = self.cleaned_data["display_name"].strip()

        if not value:
            raise ValidationError("نام نمایشی الزامی است.")

        return value

    def clean(self):
        cleaned_data = super().clean()

        party_type = cleaned_data.get("party_type")

        if self.instance.pk and party_type:
            if (
                party_type == Party.PartyType.PERSON
                and hasattr(self.instance, "company_profile")
            ):
                self.add_error(
                    "party_type",
                    "این طرف حساب دارای پروفایل حقوقی است.",
                )

            if (
                party_type == Party.PartyType.COMPANY
                and hasattr(self.instance, "person_profile")
            ):
                self.add_error(
                    "party_type",
                    "این طرف حساب دارای پروفایل حقیقی است.",
                )

        return cleaned_data


class PersonProfileForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = PersonProfile
        fields = [
            "party",
            "first_name",
            "last_name",
            "national_id",
            "birth_date",
        ]

        widgets = {
            "birth_date": forms.DateInput(
                attrs={"type": "date"},
                format="%Y-%m-%d",
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["party"].queryset = Party.objects.filter(
            party_type=Party.PartyType.PERSON
        ).order_by("display_name")

        self.fields["party"].label_from_instance = (
            lambda obj: obj.display_name
        )

        self.fields["birth_date"].input_formats = ["%Y-%m-%d"]

    def clean_national_id(self):
        value = self.cleaned_data.get("national_id", "").strip()

        if value and (
            len(value) != 10 or not value.isdigit()
        ):
            raise ValidationError(
                "کد ملی باید شامل ۱۰ رقم باشد."
            )

        duplicate = PersonProfile.objects.filter(national_id=value).exclude(national_id="")
        if self.instance.pk:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if value and duplicate.exists():
            raise ValidationError(
                "این کد ملی قبلاً در پرونده دیگری ثبت شده است؛ ابتدا پرونده قبلی را بررسی کن."
            )

        return value

    def clean(self):
        cleaned_data = super().clean()
        party = cleaned_data.get("party")

        if party and party.party_type != Party.PartyType.PERSON:
            self.add_error(
                "party",
                "فقط می‌توان برای شخص حقیقی پروفایل شخصی ساخت.",
            )

        return cleaned_data


class CompanyProfileForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = CompanyProfile
        fields = [
            "party",
            "legal_name",
            "national_id",
            "registration_number",
            "economic_code",
            "website",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["party"].queryset = Party.objects.filter(
            party_type=Party.PartyType.COMPANY
        ).order_by("display_name")

        self.fields["party"].label_from_instance = (
            lambda obj: obj.display_name
        )

    def clean_national_id(self):
        value = (self.cleaned_data.get("national_id") or "").strip()
        duplicate = CompanyProfile.objects.filter(national_id=value).exclude(national_id="")
        if self.instance.pk:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if value and duplicate.exists():
            raise ValidationError(
                "این شناسه ملی قبلاً برای شرکت دیگری ثبت شده است؛ پرونده قبلی را بررسی کن."
            )
        return value

    def clean(self):
        cleaned_data = super().clean()
        party = cleaned_data.get("party")

        if party and party.party_type != Party.PartyType.COMPANY:
            self.add_error(
                "party",
                "فقط می‌توان برای شخص حقوقی پروفایل شرکتی ساخت.",
            )

        return cleaned_data


class PartyRoleForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = PartyRole
        fields = [
            "party",
            "role",
            "organization",
            "brand",
            "is_active",
        ]

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)

        party_queryset = Party.objects.order_by("display_name")
        organization_queryset = self.fields["organization"].queryset.filter(
            Q(is_active=True)
            | Q(pk=self.instance.organization_id if self.instance.pk else None)
        )
        self.fields["organization"].queryset = organization_queryset.order_by("name")

        brand_queryset = self.fields["brand"].queryset.filter(
            Q(is_active=True)
            | Q(pk=self.instance.brand_id if self.instance.pk else None)
        )
        self.fields["brand"].queryset = (
            brand_queryset.select_related("organization").order_by("name")
        )
        if self.user:
            permission = "parties.add_partyrole" if not self.instance.pk else "parties.change_partyrole"
            self.fields["party"].queryset = scope_queryset(party_queryset, self.user, "parties.view_party")
            self.fields["organization"].queryset = scope_queryset(self.fields["organization"].queryset, self.user, permission)
            self.fields["brand"].queryset = scope_queryset(self.fields["brand"].queryset, self.user, permission)

    def clean(self):
        cleaned_data = super().clean()

        party = cleaned_data.get("party")
        role = cleaned_data.get("role")
        organization = cleaned_data.get("organization")
        brand = cleaned_data.get("brand")

        if brand and not organization:
            organization = brand.organization
            cleaned_data["organization"] = organization
        elif organization and brand and brand.organization_id != organization.pk:
            self.add_error(
                "brand",
                "برند انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست.",
            )

        if self.user and self.user.is_authenticated and not (self.user.is_superuser or self.user.has_perm("parties.add_partyrole")):
            permission = "parties.add_partyrole" if not self.instance.pk else "parties.change_partyrole"
            assignments = active_permission_assignments(self.user, permission)
            scopes = {item.role.scope for item in assignments}
            if scopes and scopes.issubset({Role.Scope.DEPARTMENT}):
                self.add_error("organization", "نقش واحد سازمانی برای ثبت نقش تجاری کافی نیست؛ مجوز سازمانی یا برند لازم است.")
            org_ids = {item.organization_id for item in assignments if item.role.scope == Role.Scope.ORGANIZATION and item.organization_id}
            brand_ids = {item.brand_id for item in assignments if item.role.scope == Role.Scope.BRAND and item.brand_id}
            if org_ids and organization and organization.pk not in org_ids:
                self.add_error("organization", "این سازمان خارج از محدوده دسترسی شماست.")
            if not org_ids and brand_ids and (not brand or brand.pk not in brand_ids):
                self.add_error("brand", "برای نقش محدود به برند، باید یکی از برندهای مجاز خود را انتخاب کنی.")

        if party and role and cleaned_data.get("is_active", True):
            duplicate = PartyRole.objects.filter(
                party=party,
                role=role,
                organization=organization,
                brand=brand,
                is_active=True,
            )

            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)

            if duplicate.exists():
                self.add_error(
                    "role",
                    "این نقش قبلاً برای این طرف حساب و محدوده ثبت شده است.",
                )

        return cleaned_data


class ContactPointForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = ContactPoint
        fields = [
            "party",
            "contact_type",
            "value",
            "label",
            "is_primary",
            "is_verified",
            "is_active",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["party"].queryset = Party.objects.order_by(
            "display_name"
        )

    def clean_value(self):
        value = self.cleaned_data["value"].strip()

        if not value:
            raise ValidationError(
                "مقدار راه ارتباطی الزامی است."
            )

        return value

    def clean(self):
        cleaned_data = super().clean()

        party = cleaned_data.get("party")
        contact_type = cleaned_data.get("contact_type")
        is_primary = cleaned_data.get("is_primary")

        if party and contact_type and is_primary:
            duplicate = ContactPoint.objects.filter(
                party=party,
                contact_type=contact_type,
                is_primary=True,
                is_active=True,
            )

            if self.instance.pk:
                duplicate = duplicate.exclude(
                    pk=self.instance.pk
                )

            if duplicate.exists():
                self.add_error(
                    "is_primary",
                    "برای این نوع راه ارتباطی، مورد اصلی دیگری ثبت شده است.",
                )

        return cleaned_data


class AddressForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = Address
        fields = [
            "party",
            "address_type",
            "title",
            "province",
            "city",
            "postal_code",
            "address",
            "is_primary",
            "is_active",
        ]

        widgets = {
            "address": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["party"].queryset = Party.objects.order_by(
            "display_name"
        )

    def clean(self):
        cleaned_data = super().clean()

        party = cleaned_data.get("party")
        is_primary = cleaned_data.get("is_primary")

        if party and is_primary:
            duplicate = Address.objects.filter(
                party=party,
                is_primary=True,
                is_active=True,
            )

            if self.instance.pk:
                duplicate = duplicate.exclude(
                    pk=self.instance.pk
                )

            if duplicate.exists():
                self.add_error(
                    "is_primary",
                    "این طرف حساب قبلاً یک نشانی اصلی دارد.",
                )

        return cleaned_data


class PartyRelationshipForm(
    TailwindFormMixin,
    forms.ModelForm,
):

    class Meta:
        model = PartyRelationship
        fields = [
            "party",
            "related_party",
            "organization",
            "brand",
            "relationship_type",
            "title",
            "is_primary",
            "is_active",
            "valid_from",
            "valid_until",
            "notes",
        ]

        widgets = {
            "valid_from": forms.DateInput(
                attrs={"type": "date"},
                format="%Y-%m-%d",
            ),
            "valid_until": forms.DateInput(
                attrs={"type": "date"},
                format="%Y-%m-%d",
            ),
            "notes": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)

        party_queryset = Party.objects.order_by("display_name")
        self.fields["party"].queryset = party_queryset
        self.fields["related_party"].queryset = party_queryset

        organization_queryset = self.fields["organization"].queryset.filter(
            Q(is_active=True)
            | Q(pk=self.instance.organization_id if self.instance.pk else None)
        )
        self.fields["organization"].queryset = organization_queryset.order_by("name")

        brand_queryset = self.fields["brand"].queryset.filter(
            Q(is_active=True)
            | Q(pk=self.instance.brand_id if self.instance.pk else None)
        )
        self.fields["brand"].queryset = (
            brand_queryset.select_related("organization").order_by("name")
        )
        if self.user:
            permission = "parties.add_partyrelationship" if not self.instance.pk else "parties.change_partyrelationship"
            self.fields["party"].queryset = scope_queryset(self.fields["party"].queryset, self.user, "parties.view_party")
            self.fields["related_party"].queryset = scope_queryset(self.fields["related_party"].queryset, self.user, "parties.view_party")
            self.fields["organization"].queryset = scope_queryset(self.fields["organization"].queryset, self.user, permission)
            self.fields["brand"].queryset = scope_queryset(self.fields["brand"].queryset, self.user, permission)

        # مقصد رابطه باید دقیقاً یکی از طرف‌حساب، سازمان یا برند باشد.
        # این قاعده در PartyRelationship.clean نیز کنترل می‌شود؛
        # اینجا فقط راهنمای واضح‌تری برای انتخاب مقصد نمایش می‌دهیم تا
        # خطای اعتبارسنجی یکسان در فرم و مدل دوبار تکرار نشود.
        self.fields["related_party"].help_text = (
            "اگر ارتباط با یک شخص یا شرکت دیگر است، این گزینه را انتخاب کن."
        )
        self.fields["organization"].help_text = (
            "اگر ارتباط با خود سازمان است، سازمان را انتخاب کن."
        )
        self.fields["brand"].help_text = (
            "با انتخاب برند، سازمان مالک آن به‌صورت خودکار ثبت می‌شود."
        )

        self.fields["valid_from"].input_formats = ["%Y-%m-%d"]
        self.fields["valid_until"].input_formats = ["%Y-%m-%d"]

    def clean(self):
        cleaned_data = super().clean()

        party = cleaned_data.get("party")
        related_party = cleaned_data.get("related_party")
        organization = cleaned_data.get("organization")
        brand = cleaned_data.get("brand")

        if party and related_party and party.pk == related_party.pk:
            self.add_error(
                "related_party",
                "یک طرف حساب نمی‌تواند با خودش ارتباط داشته باشد.",
            )

        if brand and not organization:
            organization = brand.organization
            cleaned_data["organization"] = organization
        elif organization and brand and brand.organization_id != organization.pk:
            self.add_error(
                "brand",
                "برند انتخاب‌شده متعلق به سازمان مشخص‌شده نیست.",
            )

        valid_from = cleaned_data.get("valid_from")
        valid_until = cleaned_data.get("valid_until")

        if valid_from and valid_until and valid_until < valid_from:
            self.add_error(
                "valid_until",
                "تاریخ پایان نمی‌تواند قبل از تاریخ شروع باشد.",
            )

        return cleaned_data


class PartyRegistrationForm(TailwindFormMixin, forms.Form):
    """فرم ثبت اولیه یکپارچه؛ بدون نیاز به ساخت جداگانه پروفایل و تماس."""

    party_type = forms.ChoiceField(
        label="نوع پرونده", choices=Party.PartyType.choices,
        initial=Party.PartyType.PERSON,
    )
    first_name = forms.CharField(label="نام", max_length=100, required=False)
    last_name = forms.CharField(label="نام خانوادگی", max_length=100, required=False)
    national_id = forms.CharField(label="کد ملی / شناسه ملی", max_length=20, required=False)
    birth_date = forms.DateField(
        label="تاریخ تولد", required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        input_formats=["%Y-%m-%d"],
    )
    company_name = forms.CharField(label="نام شرکت / عنوان تجاری", max_length=255, required=False)
    company_national_id = forms.CharField(label="شناسه ملی", max_length=20, required=False)
    legal_name = forms.CharField(label="نام رسمی شخصیت حقوقی", max_length=255, required=False)
    registration_number = forms.CharField(label="شماره ثبت", max_length=50, required=False)
    economic_code = forms.CharField(label="کد اقتصادی", max_length=50, required=False)
    website = forms.URLField(label="وب‌سایت", required=False)
    mobile = forms.CharField(label="شماره موبایل", max_length=255, required=False)
    email = forms.EmailField(label="ایمیل", required=False)
    role = forms.ChoiceField(
        label="نقش تجاری", required=False,
        choices=[("", "— فعلاً تعیین نمی‌کنم —")] + list(PartyRole.RoleType.choices),
    )
    organization = forms.ModelChoiceField(
        label="سازمان مرتبط", required=False, queryset=Organization.objects.none(),
    )
    brand = forms.ModelChoiceField(
        label="برند مرتبط", required=False, queryset=Brand.objects.none(),
    )
    notes = forms.CharField(label="یادداشت", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        organizations = Organization.objects.filter(is_active=True).order_by("name")
        brands = Brand.objects.filter(is_active=True).select_related("organization").order_by("name")
        if self.user:
            organizations = scope_queryset(organizations, self.user, "parties.add_party")
            brands = scope_queryset(brands, self.user, "parties.add_party")
        self.fields["organization"].queryset = organizations
        self.fields["brand"].queryset = brands
        self.fields["brand"].help_text = "در صورت انتخاب برند، سازمان مالک آن را نیز انتخاب کن."

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("party_type") == Party.PartyType.PERSON:
            if not cleaned.get("first_name") or not cleaned.get("last_name"):
                raise ValidationError("برای شخص حقیقی، نام و نام خانوادگی الزامی است.")
            national_id = (cleaned.get("national_id") or "").strip()
            if national_id and (len(national_id) != 10 or not national_id.isdigit()):
                self.add_error("national_id", "کد ملی باید ۱۰ رقم باشد.")
            elif national_id and PersonProfile.objects.filter(national_id=national_id).exists():
                self.add_error("national_id", "این کد ملی قبلاً در سامانه ثبت شده است؛ پرونده قبلی را بررسی کن.")
        else:
            if not cleaned.get("company_name"):
                raise ValidationError("برای شخص حقوقی، نام شرکت یا عنوان تجاری الزامی است.")
            company_national_id = (cleaned.get("company_national_id") or "").strip()
            if company_national_id and CompanyProfile.objects.filter(national_id=company_national_id).exists():
                self.add_error("company_national_id", "این شناسه ملی قبلاً برای یک شرکت ثبت شده است؛ پرونده قبلی را بررسی کن.")
        organization = cleaned.get("organization")
        brand = cleaned.get("brand")
        if self.user and self.user.is_authenticated and not (self.user.is_superuser or self.user.has_perm("parties.add_party")):
            scopes = {assignment.role.scope for assignment in active_permission_assignments(self.user, "parties.add_party")}
            if not scopes.intersection({Role.Scope.ORGANIZATION, Role.Scope.BRAND, Role.Scope.GLOBAL}):
                self.add_error("organization", "نقش محدود به واحد سازمانی برای ایجاد پرونده تجاری قابل استفاده نیست؛ مجوز سازمانی یا برند لازم است.")
            if not cleaned.get("role"):
                self.add_error("role", "برای ثبت پرونده در محدوده دسترسی خود، نوع ارتباط تجاری را مشخص کن.")
            if not organization:
                self.add_error("organization", "برای ثبت پرونده در محدوده دسترسی خود، سازمان را مشخص کن.")
            assignments = active_permission_assignments(self.user, "parties.add_party")
            has_org_scope = any(item.role.scope == Role.Scope.ORGANIZATION for item in assignments)
            allowed_brand_ids = {item.brand_id for item in assignments if item.role.scope == Role.Scope.BRAND and item.brand_id}
            if not has_org_scope and allowed_brand_ids and (not brand or brand.pk not in allowed_brand_ids):
                self.add_error("brand", "برای نقش محدود به برند، باید یکی از برندهای مجاز خود را انتخاب کنی.")
        if brand and organization and brand.organization_id != organization.pk:
            self.add_error("brand", "برند انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست.")
        elif brand and not organization:
            self.add_error("organization", "برای ثبت برند، سازمان مالک آن را نیز انتخاب کن.")
        return cleaned

    def save(self, user):
        from django.db import transaction
        data = self.cleaned_data
        with transaction.atomic():
            is_person = data["party_type"] == Party.PartyType.PERSON
            display_name = (
                f"{data['first_name'].strip()} {data['last_name'].strip()}"
                if is_person else data["company_name"].strip()
            )
            party = Party.objects.create(
                party_type=data["party_type"], display_name=display_name,
                notes=data.get("notes", ""), created_by=user,
            )
            if is_person:
                PersonProfile.objects.create(
                    party=party, first_name=data["first_name"].strip(),
                    last_name=data["last_name"].strip(),
                    national_id=data.get("national_id", "").strip(),
                    birth_date=data.get("birth_date"),
                )
            else:
                CompanyProfile.objects.create(
                    party=party, legal_name=(data.get("legal_name") or data["company_name"]).strip(),
                    national_id=data.get("company_national_id", "").strip(),
                    registration_number=data.get("registration_number", "").strip(),
                    economic_code=data.get("economic_code", "").strip(),
                    website=data.get("website", ""),
                )
            for kind, value in ((ContactPoint.ContactType.MOBILE, data.get("mobile")), (ContactPoint.ContactType.EMAIL, data.get("email"))):
                if value:
                    ContactPoint.objects.create(
                        party=party, contact_type=kind, value=value.strip(),
                        is_primary=True, is_active=True,
                    )
            if data.get("role"):
                PartyRole.objects.create(
                    party=party, role=data["role"],
                    organization=data.get("organization"), brand=data.get("brand"),
                )
        return party


class PersonAccountCreateForm(forms.Form):
    """Create a login for an existing person and attach one scoped access role."""
    email = forms.EmailField(label="ایمیل ورود")
    mobile_number = forms.CharField(label="شماره همراه ورود", max_length=15, required=False)
    password1 = forms.CharField(label="رمز عبور موقت", widget=forms.PasswordInput)
    password2 = forms.CharField(label="تکرار رمز عبور", widget=forms.PasswordInput)
    role = forms.ModelChoiceField(queryset=Role.objects.none(), label="نقش دسترسی")
    organization = forms.ModelChoiceField(queryset=Organization.objects.none(), required=False, label="سازمان")
    brand = forms.ModelChoiceField(queryset=Brand.objects.none(), required=False, label="برند")
    department = forms.ModelChoiceField(queryset=Department.objects.none(), required=False, label="واحد سازمانی")

    def __init__(self, *args, **kwargs):
        self.person = kwargs.pop("person")
        super().__init__(*args, **kwargs)
        self.fields["role"].queryset = Role.objects.filter(is_active=True).order_by("name")
        self.fields["organization"].queryset = Organization.objects.filter(is_active=True).order_by("name")
        self.fields["brand"].queryset = Brand.objects.filter(is_active=True).select_related("organization").order_by("name")
        self.fields["department"].queryset = Department.objects.filter(is_active=True).select_related("organization", "brand").order_by("name")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("این ایمیل قبلاً برای حساب کاربری دیگری ثبت شده است.")
        return email

    def clean_mobile_number(self):
        value = (self.cleaned_data.get("mobile_number") or "").translate(PERSIAN_DIGITS).strip()
        if value and User.objects.filter(mobile_number=value).exists():
            raise ValidationError("این شماره همراه قبلاً برای حساب دیگری ثبت شده است.")
        return value or None

    def clean(self):
        cleaned = super().clean()
        password1, password2 = cleaned.get("password1"), cleaned.get("password2")
        if password1 and password1 != password2:
            self.add_error("password2", "تکرار رمز عبور با رمز اصلی یکسان نیست.")
        if password1:
            candidate = User(email=cleaned.get("email", ""), first_name=self.person.first_name, last_name=self.person.last_name)
            try:
                password_validation.validate_password(password1, user=candidate)
            except ValidationError as exc:
                self.add_error("password1", exc)
        role = cleaned.get("role")
        organization, brand, department = cleaned.get("organization"), cleaned.get("brand"), cleaned.get("department")
        if role:
            if role.scope == Role.Scope.GLOBAL and any((organization, brand, department)):
                self.add_error("role", "برای نقش سراسری، محدوده سازمانی انتخاب نکنید.")
            elif role.scope == Role.Scope.ORGANIZATION and (not organization or brand or department):
                self.add_error("organization", "برای این نقش فقط انتخاب سازمان الزامی است.")
            elif role.scope == Role.Scope.BRAND and (not organization or not brand or department):
                self.add_error("brand", "برای این نقش، سازمان و برند الزامی است.")
            elif role.scope == Role.Scope.DEPARTMENT and (not organization or not department):
                self.add_error("department", "برای این نقش، سازمان و واحد الزامی است.")
            if brand and organization and brand.organization_id != organization.pk:
                self.add_error("brand", "برند متعلق به سازمان انتخاب‌شده نیست.")
            if department and organization and department.organization_id != organization.pk:
                self.add_error("department", "واحد متعلق به سازمان انتخاب‌شده نیست.")
            if department and department.brand_id != (brand.pk if brand else None):
                self.add_error("brand", "برند باید با برند تعریف‌شده برای واحد یکسان باشد.")
        return cleaned

    def save(self):
        if not self.is_valid():
            raise ValueError("فرم حساب کاربری معتبر نیست.")
        with transaction.atomic():
            user = User.objects.create_user(
                email=self.cleaned_data["email"],
                password=self.cleaned_data["password1"],
                first_name=self.person.first_name,
                last_name=self.person.last_name,
                mobile_number=self.cleaned_data.get("mobile_number"),
                is_active=True,
            )
            role = self.cleaned_data["role"]
            UserRole.objects.create(
                user=user,
                role=role,
                organization=self.cleaned_data.get("organization"),
                brand=self.cleaned_data.get("brand"),
                department=self.cleaned_data.get("department"),
            )
            self.person.user = user
            self.person.save(update_fields=["user"])
        return user
