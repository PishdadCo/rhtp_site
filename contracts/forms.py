from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from organization.models import Organization, Brand
from parties.models import Party, PartyRole
from crm.models import Opportunity

from .models import Contract, ContractParty, ContractAmendment


class TailwindFormMixin:
    """یکسان‌سازی ظاهر فیلدهای فرم با قالب پنل."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        for name, field in self.fields.items():
            widget = field.widget

            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.update({
                    "class": "h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                })
            elif isinstance(widget, forms.Select):
                widget.attrs.update({
                    "class": (
                        "w-full rounded-xl border border-slate-200 bg-white "
                        "px-4 py-3 text-sm text-slate-700 outline-none "
                        "focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    )
                })
            elif isinstance(widget, forms.Textarea):
                widget.attrs.update({
                    "class": (
                        "w-full rounded-xl border border-slate-200 bg-white "
                        "px-4 py-3 text-sm text-slate-700 outline-none "
                        "focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    ),
                    "rows": 4,
                })
            else:
                widget.attrs.update({
                    "class": (
                        "w-full rounded-xl border border-slate-200 bg-white "
                        "px-4 py-3 text-sm text-slate-700 outline-none "
                        "focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
                    )
                })


class ContractForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = Contract
        fields = [
            "organization",
            "brand",
            "contract_number",
            "title",
            "contract_type",
            "opportunity",
            "start_date",
            "end_date",
            "signed_date",
            "total_amount",
            "currency",
            "payment_terms",
            "description",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "signed_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "total_amount": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
            "payment_terms": forms.Textarea(attrs={"rows": 3}),
            "description": forms.Textarea(attrs={"rows": 5}),
        }

    def __init__(self, *args, user=None, permission_code="contracts.add_contract", **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.permission_code = permission_code

        organizations = Organization.objects.filter(is_active=True).order_by("name")
        if user and not user.is_superuser and not user.has_perm(permission_code):
            from organization.models import Brand
            allowed_org_ids = {
                org.pk for org in organizations if user.has_perm(permission_code, org)
            }
            allowed_brand_org_ids = {
                brand.organization_id
                for brand in Brand.objects.filter(is_active=True).select_related("organization")
                if brand.organization.is_active and user.has_perm(permission_code, brand)
            }
            organizations = organizations.filter(
                pk__in=allowed_org_ids | allowed_brand_org_ids
            )
        self.fields["organization"].queryset = organizations

        self.fields["brand"].queryset = Brand.objects.filter(
            is_active=True
        ).select_related("organization").order_by("name")
        selected_org_id = self.data.get("organization") or getattr(self.instance, "organization_id", None)
        if selected_org_id:
            self.fields["brand"].queryset = self.fields["brand"].queryset.filter(organization_id=selected_org_id)
        if user and not user.is_superuser and not user.has_perm(permission_code):
            allowed_brand_ids = [brand.pk for brand in self.fields["brand"].queryset if user.has_perm(permission_code, brand)]
            self.fields["brand"].queryset = self.fields["brand"].queryset.filter(pk__in=allowed_brand_ids)

        opportunities = Opportunity.objects.filter(
            is_active=True
        ).select_related("organization", "brand", "party").order_by("-created_at")
        if selected_org_id:
            opportunities = opportunities.filter(organization_id=selected_org_id)
        if user and not user.is_superuser and not user.has_perm(permission_code):
            allowed_opportunity_ids = [item.pk for item in opportunities if user.has_perm(permission_code, item)]
            opportunities = opportunities.filter(pk__in=allowed_opportunity_ids)
        self.fields["opportunity"].queryset = opportunities
        self.fields["opportunity"].required = False
        self.fields["opportunity"].help_text = "در صورت ایجاد قرارداد از یک فرصت فروش، آن را انتخاب کنید."
        self.fields["brand"].required = False

        # در ویرایش، مقادیر قبلی حتی اگر غیرفعال شده باشند قابل حفظ باشند.
        if self.instance and self.instance.pk:
            if self.instance.organization_id:
                self.fields["organization"].queryset = (
                    self.fields["organization"].queryset
                    | Organization.objects.filter(pk=self.instance.organization_id)
                ).order_by("name")

            if self.instance.brand_id:
                self.fields["brand"].queryset = (
                    self.fields["brand"].queryset
                    | Brand.objects.filter(pk=self.instance.brand_id)
                ).select_related("organization").order_by("name")

            if self.instance.opportunity_id:
                self.fields["opportunity"].queryset = (
                    self.fields["opportunity"].queryset
                    | Opportunity.objects.filter(pk=self.instance.opportunity_id)
                ).select_related("organization", "brand", "party").order_by("-created_at")

        for field_name in ("start_date", "end_date", "signed_date"):
            self.fields[field_name].input_formats = ["%Y-%m-%d"]

    def clean(self):
        cleaned_data = super().clean()

        organization = cleaned_data.get("organization")
        brand = cleaned_data.get("brand")
        opportunity = cleaned_data.get("opportunity")

        if brand and organization and brand.organization_id != organization.pk:
            self.add_error("brand", "برند انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست.")

        # Validate the selected target scope, not merely whether the user has
        # permission somewhere. Brand-scoped users must select their brand.
        if self.user and self.user.is_authenticated and not self.user.is_superuser:
            if not self.user.has_perm(self.permission_code):
                permission_target = brand or organization
                if permission_target is None or not self.user.has_perm(
                    self.permission_code, permission_target
                ):
                    self.add_error(
                        "organization",
                        "در محدوده سازمان یا برند انتخاب‌شده مجوز انجام این عملیات را ندارید.",
                    )

        if opportunity and organization:
            if opportunity.organization_id != organization.pk:
                self.add_error(
                    "opportunity",
                    "فرصت فروش انتخاب‌شده متعلق به این سازمان نیست.",
                )

            if brand and opportunity.brand_id and opportunity.brand_id != brand.pk:
                self.add_error(
                    "opportunity",
                    "فرصت فروش انتخاب‌شده متعلق به این برند نیست.",
                )

        return cleaned_data


class ContractPartyForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = ContractParty
        fields = ["party", "role", "is_primary", "description"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, contract=None, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = Party.objects.filter(status=Party.Status.ACTIVE)
        if contract is not None:
            # A contract may only select parties already associated with its
            # organization/brand. This prevents cross-organization party links.
            role_filter = Q(
                roles__is_active=True,
                roles__organization_id=contract.organization_id,
            )
            if contract.brand_id:
                role_filter &= Q(roles__brand_id=contract.brand_id) | Q(roles__brand__isnull=True)
            else:
                role_filter &= Q(roles__brand__isnull=True)
            queryset = queryset.filter(role_filter).distinct()
        if self.instance.pk and self.instance.party_id:
            queryset = queryset | Party.objects.filter(pk=self.instance.party_id)
        self.fields["party"].queryset = queryset.order_by("display_name")


class ContractAmendmentForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = ContractAmendment
        fields = [
            "amendment_number",
            "title",
            "amendment_date",
            "description",
            "previous_amount",
            "new_amount",
        ]
        widgets = {
            "amendment_date": forms.DateInput(
                attrs={"type": "date"},
                format="%Y-%m-%d",
            ),
            "description": forms.Textarea(attrs={"rows": 5}),
            "previous_amount": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
            "new_amount": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["amendment_date"].input_formats = ["%Y-%m-%d"]

    def clean(self):
        cleaned_data = super().clean()

        previous_amount = cleaned_data.get("previous_amount")
        new_amount = cleaned_data.get("new_amount")

        if previous_amount is not None and previous_amount < 0:
            self.add_error("previous_amount", "مبلغ نمی‌تواند منفی باشد.")

        if new_amount is not None and new_amount < 0:
            self.add_error("new_amount", "مبلغ نمی‌تواند منفی باشد.")

        return cleaned_data

