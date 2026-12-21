from django import forms
from django.db.models import Q
from django.contrib.auth import get_user_model
from django.utils import timezone

from parties.models import Party, PartyRole
from access.models import Role, UserRole
from access.scoping import scope_queryset, scope_selection_error
from hr.models import Employment
from organization.models import Organization, Brand

from .models import Lead, Interaction, Opportunity


User = get_user_model()


class CRMFormMixin:
    """تنظیمات مشترک فرم‌های CRM"""

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        self.permission_code = kwargs.pop("permission_code", "crm.add_lead")
        super().__init__(*args, **kwargs)

        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.update({"class": "rounded border-gray-300 text-green-600 focus:ring-green-500"})
            elif isinstance(widget, forms.Textarea):
                widget.attrs.update({"class": "w-full rounded-xl border border-gray-300 px-3 py-2 focus:border-green-500 focus:ring-2 focus:ring-green-100", "rows": 4})
            else:
                widget.attrs.update({"class": "w-full rounded-xl border border-gray-300 px-3 py-2 focus:border-green-500 focus:ring-2 focus:ring-green-100"})

        organization_ids, brand_ids = self._permission_scopes()
        if "organization" in self.fields:
            organization_qs = Organization.objects.filter(is_active=True)
            if organization_ids is not None:
                organization_qs = organization_qs.filter(
                    Q(pk__in=organization_ids) | Q(brands__pk__in=brand_ids or set())
                ).distinct()
            self.fields["organization"].queryset = organization_qs.order_by("name")

        if "brand" in self.fields:
            brand_qs = Brand.objects.filter(is_active=True, organization__is_active=True)
            if brand_ids is not None:
                allowed = Q(pk__in=brand_ids)
                if organization_ids:
                    allowed |= Q(organization_id__in=organization_ids)
                brand_qs = brand_qs.filter(allowed)
            self.fields["brand"].queryset = brand_qs.select_related("organization").order_by("name")
            self.fields["brand"].required = False

        if "party" in self.fields:
            party_qs = Party.objects.filter(status=Party.Status.ACTIVE)
            if organization_ids is not None:
                role_filter = Q(organization_id__in=organization_ids, is_active=True)
                if brand_ids:
                    role_filter |= Q(brand_id__in=brand_ids, is_active=True)
                party_qs = party_qs.filter(roles__in=PartyRole.objects.filter(role_filter))
            if getattr(self, "instance", None) and self.instance.pk and self.instance.party_id:
                party_qs = party_qs | Party.objects.filter(pk=self.instance.party_id)
            elif self._meta.model is Lead:
                party_qs = party_qs.exclude(lead__isnull=False)
            self.fields["party"].queryset = party_qs.distinct().order_by("display_name")

        if "lead" in self.fields:
            lead_qs = Lead.objects.filter(is_active=True)
            if organization_ids is not None:
                lead_scope = Q(organization_id__in=organization_ids) if organization_ids else Q(pk__in=[])
                if brand_ids:
                    lead_scope |= Q(brand_id__in=brand_ids)
                lead_qs = lead_qs.filter(lead_scope)
            if getattr(self, "instance", None) and self.instance.pk and self.instance.lead_id:
                lead_qs = lead_qs | Lead.objects.filter(pk=self.instance.lead_id)
            self.fields["lead"].queryset = lead_qs.select_related("party", "organization", "brand").distinct().order_by("-created_at")
            self.fields["lead"].required = False

        if self.user and self.user.is_authenticated and not self.user.is_superuser:
            visible_employments = scope_queryset(
                Employment.objects.filter(is_active=True, status=Employment.Status.ACTIVE),
                self.user,
                self.permission_code,
            )
            selected_org = self.data.get("organization") or self.initial.get("organization") or getattr(self.instance, "organization_id", None)
            selected_brand = self.data.get("brand") or self.initial.get("brand") or getattr(self.instance, "brand_id", None)
            selected_org = getattr(selected_org, "pk", selected_org)
            selected_brand = getattr(selected_brand, "pk", selected_brand)
            if selected_org:
                visible_employments = visible_employments.filter(organization_id=selected_org)
            if selected_brand:
                visible_employments = visible_employments.filter(brand_id=selected_brand)
            user_ids = visible_employments.values_list("employee__person__user_id", flat=True).exclude(employee__person__user_id__isnull=True)
            assigned_users = User.objects.filter(is_active=True, pk__in=user_ids)
            for field_name in ("assigned_to", "responsible_user"):
                if field_name in self.fields:
                    self.fields[field_name].queryset = assigned_users.order_by("first_name", "last_name", "email")
                    self.fields[field_name].required = False
        else:
            for field_name in ("assigned_to", "responsible_user"):
                if field_name in self.fields:
                    self.fields[field_name].queryset = User.objects.filter(is_active=True).order_by("first_name", "last_name", "email")
                    self.fields[field_name].required = False

    def clean(self):
        cleaned = super().clean()
        if self.user and self.user.is_authenticated:
            organization = cleaned.get("organization")
            brand = cleaned.get("brand")
            scope_error = scope_selection_error(self.user, self.permission_code, organization, brand)
            if scope_error:
                self.add_error(scope_error[0], scope_error[1])
        return cleaned

    def _permission_scopes(self):
        if not self.user or not self.user.is_authenticated or self.user.is_superuser or self.user.has_perm(self.permission_code):
            return None, None
        app_label, codename = self.permission_code.split(".", 1)
        now = timezone.now()
        assignments = UserRole.objects.filter(
            user=self.user, is_active=True, role__is_active=True,
            role__permissions__content_type__app_label=app_label,
            role__permissions__codename=codename,
        ).filter(
            Q(valid_from__isnull=True) | Q(valid_from__lte=now),
            Q(valid_until__isnull=True) | Q(valid_until__gt=now),
        ).select_related("role", "organization", "brand", "brand__organization")
        organization_ids, brand_ids = set(), set()
        for assignment in assignments:
            if assignment.role.scope == Role.Scope.GLOBAL:
                return None, None
            if assignment.role.scope == Role.Scope.ORGANIZATION and assignment.organization_id and assignment.organization.is_active:
                organization_ids.add(assignment.organization_id)
            elif assignment.role.scope == Role.Scope.BRAND and assignment.brand_id and assignment.brand.is_active and assignment.brand.organization.is_active:
                brand_ids.add(assignment.brand_id)
        return organization_ids, brand_ids



class LeadForm(CRMFormMixin, forms.ModelForm):

    class Meta:
        model = Lead
        fields = [
            "organization",
            "brand",
            "party",
            "source",
            "status",
            "assigned_to",
            "description",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 4}),
        }
        help_texts = {
            "party": "شخص یا شرکتی را انتخاب کنید که این سرنخ به آن مربوط است.",
            "brand": "در صورت تعلق سرنخ به یک برند مشخص، آن را انتخاب کنید.",
        }

    def clean_status(self):
        status = self.cleaned_data.get("status")
        if status == Lead.Status.CONVERTED and not (
            self.instance.pk and self.instance.status == Lead.Status.CONVERTED
        ):
            raise forms.ValidationError(
                "تبدیل سرنخ به مشتری باید از صفحه جزئیات سرنخ انجام شود."
            )
        return status


class InteractionForm(CRMFormMixin, forms.ModelForm):

    class Meta:
        model = Interaction
        fields = [
            "organization",
            "brand",
            "party",
            "lead",
            "channel",
            "direction",
            "status",
            "subject",
            "description",
            "responsible_user",
            "occurred_at",
            "follow_up_at",
        ]
        widgets = {
            "occurred_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M",
                attrs={"type": "datetime-local"},
            ),
            "follow_up_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M",
                attrs={"type": "datetime-local"},
            ),
            "description": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        datetime_format = "%Y-%m-%dT%H:%M"

        for field_name in ("occurred_at", "follow_up_at"):
            self.fields[field_name].input_formats = [datetime_format]

        self.fields["follow_up_at"].required = False

    def clean(self):
        cleaned_data = super().clean()

        party = cleaned_data.get("party")
        lead = cleaned_data.get("lead")
        organization = cleaned_data.get("organization")
        brand = cleaned_data.get("brand")

        if lead and party and lead.party_id != party.pk:
            self.add_error(
                "lead",
                "سرنخ انتخاب‌شده متعلق به شخص یا شرکت انتخاب‌شده نیست.",
            )

        if lead and organization and lead.organization_id != organization.pk:
            self.add_error(
                "lead",
                "سازمان سرنخ با سازمان تعامل مطابقت ندارد.",
            )

        if lead and brand and lead.brand_id != brand.pk:
            self.add_error(
                "lead",
                "برند سرنخ با برند تعامل مطابقت ندارد.",
            )

        return cleaned_data


class OpportunityForm(CRMFormMixin, forms.ModelForm):

    class Meta:
        model = Opportunity
        fields = [
            "organization",
            "brand",
            "party",
            "lead",
            "title",
            "stage",
            "estimated_value",
            "probability",
            "expected_close_date",
            "assigned_to",
            "description",
            "closed_at",
        ]
        widgets = {
            "expected_close_date": forms.DateInput(
                format="%Y-%m-%d",
                attrs={"type": "date"},
            ),
            "closed_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M",
                attrs={"type": "datetime-local"},
            ),
            "description": forms.Textarea(attrs={"rows": 4}),
            "estimated_value": forms.NumberInput(attrs={"min": "0", "step": "0.01"}),
            "probability": forms.NumberInput(attrs={"min": "0", "max": "100"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.fields["expected_close_date"].input_formats = ["%Y-%m-%d"]
        self.fields["closed_at"].input_formats = ["%Y-%m-%dT%H:%M"]
        self.fields["closed_at"].required = False

    def clean(self):
        cleaned_data = super().clean()

        party = cleaned_data.get("party")
        lead = cleaned_data.get("lead")
        organization = cleaned_data.get("organization")
        brand = cleaned_data.get("brand")
        probability = cleaned_data.get("probability")
        estimated_value = cleaned_data.get("estimated_value")
        stage = cleaned_data.get("stage")
        closed_at = cleaned_data.get("closed_at")

        if stage in (Opportunity.Stage.WON, Opportunity.Stage.LOST) and not closed_at:
            cleaned_data["closed_at"] = timezone.now()
        elif stage not in (Opportunity.Stage.WON, Opportunity.Stage.LOST):
            cleaned_data["closed_at"] = None

        if lead and party and lead.party_id != party.pk:
            self.add_error(
                "lead",
                "سرنخ انتخاب‌شده متعلق به شخص یا شرکت انتخاب‌شده نیست.",
            )

        if lead and organization and lead.organization_id != organization.pk:
            self.add_error(
                "lead",
                "سازمان سرنخ با سازمان فرصت فروش مطابقت ندارد.",
            )

        if lead and brand and lead.brand_id != brand.pk:
            self.add_error(
                "lead",
                "برند سرنخ با برند فرصت فروش مطابقت ندارد.",
            )

        if probability is not None and not 0 <= probability <= 100:
            self.add_error(
                "probability",
                "احتمال موفقیت باید بین صفر تا صد باشد.",
            )

        if estimated_value is not None and estimated_value < 0:
            self.add_error(
                "estimated_value",
                "ارزش تخمینی نمی‌تواند منفی باشد.",
            )

        return cleaned_data
