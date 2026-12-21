from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import (
    TemplateView, ListView, CreateView, UpdateView, DeleteView, DetailView,
)

from parties.models import Party, PartyRole
from access.models import Role, UserRole
from access.scoping import has_permission_in_any_scope, scope_queryset

from .models import Lead, Interaction, Opportunity
from .forms import LeadForm, InteractionForm, OpportunityForm


def get_crm_scope_ids(user, permission):
    """Return active organization/brand scopes; department roles do not map to CRM records."""
    if not user or not user.is_authenticated or not user.is_active:
        return set(), set()
    if user.is_superuser or user.has_perm(permission):
        return None, None
    app_label, codename = permission.split(".", 1)
    now = timezone.now()
    assignments = UserRole.objects.filter(
        user=user, is_active=True, role__is_active=True,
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
        elif (assignment.role.scope == Role.Scope.BRAND and assignment.brand_id
              and assignment.brand.is_active and assignment.brand.organization.is_active
              and assignment.organization_id == assignment.brand.organization_id):
            brand_ids.add(assignment.brand_id)
    return organization_ids, brand_ids


def has_any_crm_permission(user, permission):
    """Whether the user has a global, organization, or brand CRM permission."""
    organization_ids, brand_ids = get_crm_scope_ids(user, permission)
    return organization_ids is None or bool(organization_ids or brand_ids)


def get_crm_visible_queryset(user, model, permission):
    """Limit CRM records to global, organization, or brand permission scopes."""
    queryset = model.objects.all()
    organization_ids, brand_ids = get_crm_scope_ids(user, permission)
    if organization_ids is None:
        return queryset
    visibility = Q(pk__in=[])
    if organization_ids:
        visibility |= Q(organization_id__in=organization_ids)
    if brand_ids:
        visibility |= Q(brand_id__in=brand_ids)
    return queryset.filter(visibility).distinct()


class CRMBasePermissionMixin(LoginRequiredMixin):
    raise_exception = True

    def dispatch(self, request, *args, **kwargs):
        if not has_any_crm_permission(request.user, self.permission_required):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = super().get_queryset()
        visible_ids = get_crm_visible_queryset(
            self.request.user, self.model, self.permission_required
        ).values("pk")
        queryset = queryset.filter(pk__in=visible_ids)
        if any(field.name == "is_active" for field in self.model._meta.fields):
            queryset = queryset.filter(is_active=True)
        return queryset


class CRMListMixin:
    paginate_by = 20
    search_fields = ()
    filter_field = None
    filter_param = "status"

    def get_queryset(self):
        queryset = super().get_queryset()
        search_query = self.request.GET.get("q", "").strip()
        if search_query:
            search_filter = Q()
            for field in self.search_fields:
                search_filter |= Q(**{f"{field}__icontains": search_query})
            queryset = queryset.filter(search_filter)

        selected_filter = self.request.GET.get(self.filter_param, "").strip()
        if selected_filter and self.filter_field:
            queryset = queryset.filter(**{self.filter_field: selected_filter})
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["search_query"] = self.request.GET.get("q", "")
        context["selected_filter"] = self.request.GET.get(self.filter_param, "")
        context["filter_param"] = self.filter_param
        model_name = self.model._meta.model_name
        context["can_add_record"] = has_any_crm_permission(self.request.user, f"crm.add_{model_name}")
        context["can_change_record"] = has_any_crm_permission(self.request.user, f"crm.change_{model_name}")
        context["can_delete_record"] = has_any_crm_permission(self.request.user, f"crm.delete_{model_name}")
        return context


class CRMFormPageMixin:
    template_name = "crm/object_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        kwargs["permission_code"] = self.permission_required
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = self.page_title
        context["cancel_url"] = self.cancel_url
        context["submit_label"] = "ذخیره اطلاعات"
        return context

    def form_valid(self, form):
        if not self.request.user.has_perm(self.permission_required, form.instance):
            raise PermissionDenied
        response = super().form_valid(form)
        messages.success(self.request, "اطلاعات با موفقیت ذخیره شد.")
        return response


class CRMDeletePageMixin:
    template_name = "crm/object_confirm_delete.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = self.page_title
        context["cancel_url"] = self.cancel_url
        return context

    def form_valid(self, form):
        self.object = self.get_object()
        self.object.is_active = False
        self.object.save(update_fields=["is_active", "updated_at"])
        messages.success(self.request, "رکورد غیرفعال شد و سوابق آن حفظ گردید.")
        return redirect(self.get_success_url())


class CRMDashboardView(LoginRequiredMixin, TemplateView):
    template_name = "crm/dashboard.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        for model_name in ("lead", "interaction", "opportunity"):
            context[f"can_view_{model_name}"] = has_any_crm_permission(user, f"crm.view_{model_name}")
            context[f"can_add_{model_name}"] = has_any_crm_permission(user, f"crm.add_{model_name}")

        if has_any_crm_permission(user, "crm.view_lead"):
            leads = get_crm_visible_queryset(user, Lead, "crm.view_lead").filter(is_active=True)
            context.update(
                lead_count=leads.count(),
                new_lead_count=leads.filter(status=Lead.Status.NEW).count(),
                qualified_lead_count=leads.filter(status=Lead.Status.QUALIFIED).count(),
                recent_leads=leads.select_related("party", "assigned_to").order_by("-created_at")[:6],
            )

        if has_any_crm_permission(user, "crm.view_interaction"):
            interactions = get_crm_visible_queryset(user, Interaction, "crm.view_interaction").filter(is_active=True)
            context["interaction_count"] = interactions.count()
            context["planned_interaction_count"] = interactions.filter(
                status=Interaction.Status.PLANNED
            ).count()
            context["due_followups"] = interactions.filter(
                status=Interaction.Status.PLANNED,
                follow_up_at__isnull=False,
                follow_up_at__lte=timezone.now(),
            ).select_related("party", "responsible_user").order_by("follow_up_at")[:8]

        if has_any_crm_permission(user, "crm.view_opportunity"):
            opportunities = get_crm_visible_queryset(user, Opportunity, "crm.view_opportunity").filter(is_active=True)
            context["opportunity_count"] = opportunities.count()
            context["open_opportunity_count"] = opportunities.exclude(
                stage__in=[Opportunity.Stage.WON, Opportunity.Stage.LOST]
            ).count()
            context["weighted_pipeline"] = sum(
                (item.estimated_value * item.probability / 100 for item in opportunities.exclude(
                    stage__in=[Opportunity.Stage.WON, Opportunity.Stage.LOST]
                )),
                0,
            )
        context["can_view_customers"] = has_permission_in_any_scope(user, "parties.view_party")
        context["can_add_party"] = has_permission_in_any_scope(user, "parties.add_party")
        if context["can_view_customers"]:
            customers = scope_queryset(
                PartyRole.objects.filter(
                    role=PartyRole.RoleType.CUSTOMER,
                    is_active=True,
                    party__status=Party.Status.ACTIVE,
                ),
                user,
                "parties.view_party",
            ).select_related("party", "organization", "brand")
            context["customer_count"] = customers.values("party_id").distinct().count()
            context["recent_customers"] = customers.order_by("-created_at")[:6]
        return context


class CustomerListView(LoginRequiredMixin, ListView):
    model = PartyRole
    template_name = "crm/customer_list.html"
    context_object_name = "customer_roles"
    paginate_by = 20

    def dispatch(self, request, *args, **kwargs):
        if not has_permission_in_any_scope(request.user, "parties.view_party"):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = scope_queryset(
            PartyRole.objects.filter(
                role=PartyRole.RoleType.CUSTOMER,
                is_active=True,
                party__status=Party.Status.ACTIVE,
            ),
            self.request.user,
            "parties.view_party",
        ).select_related("party", "organization", "brand").order_by("party__display_name")
        query = self.request.GET.get("q", "").strip()
        if query:
            queryset = queryset.filter(
                Q(party__display_name__icontains=query)
                | Q(party__person_profile__first_name__icontains=query)
                | Q(party__person_profile__last_name__icontains=query)
                | Q(party__company_profile__legal_name__icontains=query)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["search_query"] = self.request.GET.get("q", "")
        context["can_add_party"] = has_permission_in_any_scope(self.request.user, "parties.add_party")
        return context


class LeadListView(CRMBasePermissionMixin, CRMListMixin, ListView):
    model = Lead
    permission_required = "crm.view_lead"
    template_name = "crm/lead_list.html"
    context_object_name = "leads"
    search_fields = ("party__display_name", "description")
    filter_field = "status"
    filter_param = "status"

    def get_queryset(self):
        return super().get_queryset().select_related(
            "party", "organization", "brand", "assigned_to"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["status_choices"] = Lead.Status.choices
        return context


class LeadDetailView(CRMBasePermissionMixin, DetailView):
    model = Lead
    permission_required = "crm.view_lead"
    template_name = "crm/lead_detail.html"
    context_object_name = "lead"

    def get_queryset(self):
        return super().get_queryset().select_related(
            "party", "organization", "brand", "assigned_to"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        lead = self.object
        if has_any_crm_permission(self.request.user, "crm.view_interaction"):
            visible_interactions = get_crm_visible_queryset(
                self.request.user, Interaction, "crm.view_interaction"
            )
            context["interactions"] = visible_interactions.filter(
                lead=lead, is_active=True
            ).select_related("responsible_user").order_by("-occurred_at")[:15]
        else:
            context["interactions"] = Interaction.objects.none()

        if has_any_crm_permission(self.request.user, "crm.view_opportunity"):
            visible_opportunities = get_crm_visible_queryset(
                self.request.user, Opportunity, "crm.view_opportunity"
            )
            context["opportunities"] = visible_opportunities.filter(
                lead=lead, is_active=True
            ).select_related("assigned_to").order_by("-created_at")[:10]
        else:
            context["opportunities"] = Opportunity.objects.none()
        context["can_change_lead"] = self.request.user.has_perm("crm.change_lead", lead)
        context["can_add_interaction"] = has_any_crm_permission(self.request.user, "crm.add_interaction")
        context["can_add_opportunity"] = has_any_crm_permission(self.request.user, "crm.add_opportunity")
        context["can_convert"] = (
            context["can_change_lead"]
            and lead.status not in (Lead.Status.CONVERTED, Lead.Status.LOST)
        )
        return context


class LeadConvertView(LoginRequiredMixin, View):
    permission_required = "crm.change_lead"

    def post(self, request, pk):
        lead = get_object_or_404(Lead.objects.select_related("party", "organization", "brand"), pk=pk, is_active=True)
        if not request.user.has_perm(self.permission_required, lead):
            raise PermissionDenied
        if lead.status == Lead.Status.LOST:
            messages.error(request, "سرنخ از دست‌رفته را نمی‌توان به مشتری تبدیل کرد.")
            return redirect("crm:lead_detail", pk=lead.pk)
        if lead.status == Lead.Status.CONVERTED:
            messages.info(request, "این سرنخ قبلاً به مشتری تبدیل شده است.")
            return redirect("crm:lead_detail", pk=lead.pk)

        with transaction.atomic():
            customer_role = PartyRole.objects.filter(
                party=lead.party,
                role=PartyRole.RoleType.CUSTOMER,
                organization=lead.organization,
                brand=lead.brand,
            ).order_by("pk").first()
            if customer_role:
                if not customer_role.is_active:
                    customer_role.is_active = True
                    customer_role.save(update_fields=["is_active"])
            else:
                PartyRole.objects.create(
                    party=lead.party,
                    role=PartyRole.RoleType.CUSTOMER,
                    organization=lead.organization,
                    brand=lead.brand,
                    is_active=True,
                )

            PartyRole.objects.filter(
                party=lead.party,
                role=PartyRole.RoleType.LEAD,
                organization=lead.organization,
                brand=lead.brand,
                is_active=True,
            ).update(is_active=False)

            lead.status = Lead.Status.CONVERTED
            lead.converted_at = timezone.now()
            lead.save(update_fields=["status", "converted_at", "updated_at"])

        messages.success(request, "سرنخ با موفقیت به مشتری تبدیل شد. پرونده طرف‌حساب قبلی حفظ شده است.")
        return redirect("crm:lead_detail", pk=lead.pk)


class LeadCreateView(CRMBasePermissionMixin, CRMFormPageMixin, CreateView):
    model = Lead
    form_class = LeadForm
    permission_required = "crm.add_lead"
    page_title = "ثبت سرنخ جدید"
    cancel_url = reverse_lazy("crm:lead_list")
    success_url = reverse_lazy("crm:lead_list")

    def form_valid(self, form):
        response = super().form_valid(form)
        role = PartyRole.objects.filter(
            party=self.object.party,
            role=PartyRole.RoleType.LEAD,
            organization=self.object.organization,
            brand=self.object.brand,
        ).order_by("pk").first()
        if role:
            if not role.is_active:
                role.is_active = True
                role.save(update_fields=["is_active"])
        else:
            PartyRole.objects.create(
                party=self.object.party,
                role=PartyRole.RoleType.LEAD,
                organization=self.object.organization,
                brand=self.object.brand,
                is_active=True,
            )
        return response


class LeadUpdateView(CRMBasePermissionMixin, CRMFormPageMixin, UpdateView):
    model = Lead
    form_class = LeadForm
    permission_required = "crm.change_lead"
    page_title = "ویرایش سرنخ"
    cancel_url = reverse_lazy("crm:lead_list")
    success_url = reverse_lazy("crm:lead_list")


class LeadDeleteView(CRMBasePermissionMixin, CRMDeletePageMixin, DeleteView):
    model = Lead
    permission_required = "crm.delete_lead"
    page_title = "غیرفعال‌سازی سرنخ"
    cancel_url = reverse_lazy("crm:lead_list")
    success_url = reverse_lazy("crm:lead_list")


class InteractionListView(CRMBasePermissionMixin, CRMListMixin, ListView):
    model = Interaction
    permission_required = "crm.view_interaction"
    template_name = "crm/interaction_list.html"
    context_object_name = "interactions"
    search_fields = ("subject", "party__display_name", "description")
    filter_field = "status"
    filter_param = "status"

    def get_queryset(self):
        return super().get_queryset().select_related(
            "party", "lead", "organization", "brand", "responsible_user"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["status_choices"] = Interaction.Status.choices
        return context


class InteractionCreateView(CRMBasePermissionMixin, CRMFormPageMixin, CreateView):
    model = Interaction
    form_class = InteractionForm
    permission_required = "crm.add_interaction"
    page_title = "ثبت تعامل جدید"
    cancel_url = reverse_lazy("crm:interaction_list")
    success_url = reverse_lazy("crm:interaction_list")

    def get_initial(self):
        initial = super().get_initial()
        lead_id = self.request.GET.get("lead")
        if lead_id:
            lead = get_crm_visible_queryset(self.request.user, Lead, "crm.view_lead").filter(pk=lead_id, is_active=True).first()
            if lead:
                initial.update(party=lead.party_id, lead=lead.pk,
                               organization=lead.organization_id, brand=lead.brand_id,
                               responsible_user=lead.assigned_to_id)
        return initial


class InteractionUpdateView(CRMBasePermissionMixin, CRMFormPageMixin, UpdateView):
    model = Interaction
    form_class = InteractionForm
    permission_required = "crm.change_interaction"
    page_title = "ویرایش تعامل"
    cancel_url = reverse_lazy("crm:interaction_list")
    success_url = reverse_lazy("crm:interaction_list")


class InteractionDeleteView(CRMBasePermissionMixin, CRMDeletePageMixin, DeleteView):
    model = Interaction
    permission_required = "crm.delete_interaction"
    page_title = "غیرفعال‌سازی تعامل"
    cancel_url = reverse_lazy("crm:interaction_list")
    success_url = reverse_lazy("crm:interaction_list")


class OpportunityListView(CRMBasePermissionMixin, CRMListMixin, ListView):
    model = Opportunity
    permission_required = "crm.view_opportunity"
    template_name = "crm/opportunity_list.html"
    context_object_name = "opportunities"
    search_fields = ("title", "party__display_name", "description")
    filter_field = "stage"
    filter_param = "stage"

    def get_queryset(self):
        return super().get_queryset().select_related(
            "party", "lead", "organization", "brand", "assigned_to"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["status_choices"] = Opportunity.Stage.choices
        return context


class OpportunityCreateView(CRMBasePermissionMixin, CRMFormPageMixin, CreateView):
    model = Opportunity
    form_class = OpportunityForm
    permission_required = "crm.add_opportunity"
    page_title = "ثبت فرصت فروش جدید"
    cancel_url = reverse_lazy("crm:opportunity_list")
    success_url = reverse_lazy("crm:opportunity_list")

    def get_initial(self):
        initial = super().get_initial()
        lead_id = self.request.GET.get("lead")
        if lead_id:
            lead = get_crm_visible_queryset(self.request.user, Lead, "crm.view_lead").filter(pk=lead_id, is_active=True).first()
            if lead:
                initial.update(party=lead.party_id, lead=lead.pk,
                               organization=lead.organization_id, brand=lead.brand_id,
                               assigned_to=lead.assigned_to_id)
        return initial

class OpportunityDetailView(CRMBasePermissionMixin, DetailView):
    model = Opportunity
    permission_required = "crm.view_opportunity"
    template_name = "crm/opportunity_detail.html"
    context_object_name = "opportunity"

    def get_queryset(self):
        return super().get_queryset().select_related(
            "party", "lead", "organization", "brand", "assigned_to"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        opportunity = self.object
        context["can_change_opportunity"] = self.request.user.has_perm(
            "crm.change_opportunity", opportunity
        )
        context["can_add_interaction"] = has_any_crm_permission(
            self.request.user, "crm.add_interaction"
        )
        return context


class OpportunityUpdateView(CRMBasePermissionMixin, CRMFormPageMixin, UpdateView):
    model = Opportunity
    form_class = OpportunityForm
    permission_required = "crm.change_opportunity"
    page_title = "ویرایش فرصت فروش"
    cancel_url = reverse_lazy("crm:opportunity_list")
    success_url = reverse_lazy("crm:opportunity_list")
    
class OpportunityDeleteView(CRMBasePermissionMixin, CRMDeletePageMixin, DeleteView):
    model = Opportunity
    permission_required = "crm.delete_opportunity"
    page_title = "غیرفعال‌سازی فرصت فروش"
    cancel_url = reverse_lazy("crm:opportunity_list")
    success_url = reverse_lazy("crm:opportunity_list")