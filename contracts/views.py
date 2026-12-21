from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse, reverse_lazy
from django.views.generic import (
    ListView,
    DetailView,
    CreateView,
    UpdateView,
    DeleteView,
)

from .models import Contract, ContractParty, ContractAmendment
from .forms import ContractForm, ContractPartyForm, ContractAmendmentForm
from organization.models import Organization


class ContractPermissionMixin(LoginRequiredMixin, PermissionRequiredMixin):
    """پشتیبانی از مجوز سراسری و نقش‌های محدود به سازمان/برند."""
    raise_exception = True

    def has_permission(self):
        user = self.request.user
        if not user.is_authenticated or not user.is_active:
            return False
        if user.is_superuser or user.has_perm(self.get_permission_required()):
            return True

        permission = self.get_permission_required()
        contract_pk = self.kwargs.get("contract_pk") or self.kwargs.get("pk")
        if contract_pk:
            contract = Contract.objects.filter(pk=contract_pk, is_active=True).first()
            return bool(contract and user.has_perm(permission, contract))

        # برای فهرست، وجود حداقل یک قرارداد قابل مشاهده کافی است.
        if permission == "contracts.view_contract":
            return any(
                user.has_perm(permission, item)
                for item in Contract.objects.filter(is_active=True).select_related("organization", "brand")
            )

        # برای ایجاد قرارداد، حداقل یک سازمان باید در دامنه دسترسی کاربر باشد.
        if permission == "contracts.add_contract":
            # Organization-scoped roles may create contracts for the whole
            # organization; brand-scoped roles may create only for their brand.
            if any(
                user.has_perm(permission, organization)
                for organization in Organization.objects.filter(is_active=True)
            ):
                return True
            from organization.models import Brand
            return any(
                user.has_perm(permission, brand)
                for brand in Brand.objects.filter(is_active=True).select_related("organization")
                if brand.organization.is_active
            )
        return False


# تغییر وضعیت فقط از مسیر گردش‌کار انجام می‌شود؛ ویرایش اطلاعات پایه
# قرارداد اجازه تغییر مستقیم وضعیت را نمی‌دهد.
CONTRACT_STATUS_TRANSITIONS = {
    Contract.Status.DRAFT: (Contract.Status.REVIEW, Contract.Status.CANCELLED),
    Contract.Status.REVIEW: (Contract.Status.DRAFT, Contract.Status.APPROVED, Contract.Status.CANCELLED),
    Contract.Status.APPROVED: (Contract.Status.ACTIVE, Contract.Status.CANCELLED),
    Contract.Status.ACTIVE: (Contract.Status.COMPLETED, Contract.Status.TERMINATED),
    Contract.Status.COMPLETED: (),
    Contract.Status.TERMINATED: (),
    Contract.Status.CANCELLED: (),
}


@login_required
@require_POST
def contract_change_status(request, pk):
    contract = get_object_or_404(Contract, pk=pk, is_active=True)
    if not request.user.has_perm("contracts.change_contract", contract):
        raise PermissionDenied
    target_status = request.POST.get("status", "").strip()
    allowed = CONTRACT_STATUS_TRANSITIONS.get(contract.status, ())

    if target_status not in allowed:
        messages.error(request, "این تغییر وضعیت در مرحله فعلی قرارداد مجاز نیست.")
        return redirect("contracts:contract_detail", pk=contract.pk)

    if target_status == Contract.Status.ACTIVE:
        if not contract.signed_date:
            messages.error(request, "برای فعال‌کردن قرارداد، ابتدا تاریخ امضا را ثبت کنید.")
            return redirect("contracts:contract_detail", pk=contract.pk)
        has_primary_party = contract.contract_parties.filter(
            is_active=True, is_primary=True
        ).exists()
        if not has_primary_party:
            messages.error(request, "برای فعال‌کردن قرارداد، حداقل یک طرف اصلی فعال ثبت کنید.")
            return redirect("contracts:contract_detail", pk=contract.pk)

    contract.status = target_status
    contract.save(update_fields=["status", "updated_at"])
    messages.success(request, "وضعیت قرارداد به‌روزرسانی شد.")
    return redirect("contracts:contract_detail", pk=contract.pk)


class ContractListView(ContractPermissionMixin, ListView):
    model = Contract
    template_name = "contracts/contract_list.html"
    context_object_name = "contracts"
    permission_required = "contracts.view_contract"
    paginate_by = 15

    def get_queryset(self):
        queryset = Contract.objects.filter(is_active=True).select_related(
            "organization", "brand", "created_by"
        ).prefetch_related("contract_parties__party")
        user = self.request.user
        if not user.is_superuser and not user.has_perm("contracts.view_contract"):
            visible_ids = [
                item.pk for item in queryset
                if user.has_perm("contracts.view_contract", item)
            ]
            queryset = queryset.filter(pk__in=visible_ids)

        search = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        contract_type = self.request.GET.get("type", "").strip()

        if search:
            queryset = queryset.filter(
                Q(contract_number__icontains=search)
                | Q(title__icontains=search)
                | Q(contract_parties__is_active=True, contract_parties__party__display_name__icontains=search)
            ).distinct()

        if status:
            queryset = queryset.filter(status=status)

        if contract_type:
            queryset = queryset.filter(contract_type=contract_type)

        return queryset.order_by("-created_at")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["status_choices"] = Contract.Status.choices
        context["contract_type_choices"] = Contract.ContractType.choices
        user = self.request.user
        if user.is_superuser or user.has_perm("contracts.add_contract"):
            context["can_add_contract"] = True
        else:
            from organization.models import Brand
            context["can_add_contract"] = any(
                user.has_perm("contracts.add_contract", org)
                for org in Organization.objects.filter(is_active=True)
            ) or any(
                user.has_perm("contracts.add_contract", brand)
                for brand in Brand.objects.filter(is_active=True).select_related("organization")
                if brand.organization.is_active
            )
        return context


class ContractDetailView(ContractPermissionMixin, DetailView):
    model = Contract
    template_name = "contracts/contract_detail.html"
    context_object_name = "contract"
    permission_required = "contracts.view_contract"

    def get_queryset(self):
        queryset = Contract.objects.filter(is_active=True).select_related(
            "organization", "brand", "opportunity", "created_by"
        ).prefetch_related(
            "contract_parties__party",
            "amendments",
        )
        user = self.request.user
        if not user.is_superuser and not user.has_perm("contracts.view_contract"):
            visible_ids = [item.pk for item in queryset if user.has_perm("contracts.view_contract", item)]
            queryset = queryset.filter(pk__in=visible_ids)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        contract = self.object

        context["contract_parties"] = contract.contract_parties.filter(
            is_active=True
        ).select_related("party")

        context["amendments"] = contract.amendments.filter(
            is_active=True
        ).select_related("created_by")

        user = self.request.user
        context["can_edit_contract"] = user.is_superuser or user.has_perm("contracts.change_contract", contract)
        context["can_delete_contract"] = user.is_superuser or user.has_perm("contracts.delete_contract", contract)
        context["can_add_parties"] = user.is_superuser or user.has_perm("contracts.add_contractparty", contract)
        context["can_change_parties"] = user.is_superuser or user.has_perm("contracts.change_contractparty", contract)
        context["can_delete_parties"] = user.is_superuser or user.has_perm("contracts.delete_contractparty", contract)
        context["can_add_amendments"] = user.is_superuser or user.has_perm("contracts.add_contractamendment", contract)
        context["can_change_amendments"] = user.is_superuser or user.has_perm("contracts.change_contractamendment", contract)
        context["can_delete_amendments"] = user.is_superuser or user.has_perm("contracts.delete_contractamendment", contract)
        context["can_manage_parties"] = context["can_add_parties"] or context["can_change_parties"]
        context["can_manage_amendments"] = context["can_add_amendments"] or context["can_change_amendments"]
        status_labels = dict(Contract.Status.choices)
        context["next_statuses"] = [
            (value, status_labels[value])
            for value in CONTRACT_STATUS_TRANSITIONS.get(contract.status, ())
        ]
        context["can_change_status"] = (
            user.is_superuser or user.has_perm("contracts.change_contract", contract)
        )
        context["can_create_project"] = (
            contract.status in (Contract.Status.APPROVED, Contract.Status.ACTIVE)
            and (user.is_superuser or user.has_perm("projects.add_project", contract))
        )
        context["can_create_invoice"] = (
            contract.status in (Contract.Status.APPROVED, Contract.Status.ACTIVE)
            and (user.is_superuser or user.has_perm("finance.add_invoice", contract))
        )

        return context


class ContractCreateView(ContractPermissionMixin, CreateView):
    model = Contract
    form_class = ContractForm
    template_name = "contracts/contract_form.html"
    permission_required = "contracts.add_contract"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        kwargs["permission_code"] = "contracts.add_contract"
        return kwargs

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        messages.success(self.request, "قرارداد با موفقیت ثبت شد.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("contracts:contract_detail", kwargs={"pk": self.object.pk})


class ContractUpdateView(ContractPermissionMixin, UpdateView):
    model = Contract
    form_class = ContractForm
    template_name = "contracts/contract_form.html"
    permission_required = "contracts.change_contract"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        kwargs["permission_code"] = "contracts.change_contract"
        return kwargs

    def form_valid(self, form):
        messages.success(self.request, "تغییرات قرارداد ذخیره شد.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("contracts:contract_detail", kwargs={"pk": self.object.pk})


class ContractDeleteView(ContractPermissionMixin, DeleteView):
    model = Contract
    template_name = "contracts/contract_confirm_delete.html"
    permission_required = "contracts.delete_contract"
    success_url = reverse_lazy("contracts:contract_list")

    def get_queryset(self):
        return Contract.objects.filter(is_active=True)

    def form_valid(self, form):
        self.object.is_active = False
        self.object.save(update_fields=["is_active", "updated_at"])
        messages.success(self.request, "قرارداد غیرفعال شد و سوابق آن حفظ شدند.")
        return redirect(self.get_success_url())


class ContractPartyCreateView(ContractPermissionMixin, CreateView):
    model = ContractParty
    form_class = ContractPartyForm
    template_name = "contracts/child_form.html"
    permission_required = "contracts.add_contractparty"

    def dispatch(self, request, *args, **kwargs):
        self.contract = get_object_or_404(Contract, pk=kwargs["contract_pk"], is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["contract"] = self.contract
        return kwargs

    def form_valid(self, form):
        form.instance.contract = self.contract
        messages.success(self.request, "طرف قرارداد اضافه شد.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "page_title": "افزودن طرف قرارداد",
            "contract": self.contract,
            "cancel_url": reverse(
                "contracts:contract_detail",
                kwargs={"pk": self.contract.pk},
            ),
        })
        return context

    def get_success_url(self):
        return reverse("contracts:contract_detail", kwargs={"pk": self.contract.pk})


class ContractPartyUpdateView(ContractPermissionMixin, UpdateView):
    model = ContractParty
    form_class = ContractPartyForm
    template_name = "contracts/child_form.html"
    permission_required = "contracts.change_contractparty"
    pk_url_kwarg = "party_pk"

    def dispatch(self, request, *args, **kwargs):
        self.contract = get_object_or_404(Contract, pk=kwargs["contract_pk"], is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return ContractParty.objects.filter(
            contract=self.contract, is_active=True
        ).select_related("party")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["contract"] = self.contract
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "page_title": "ویرایش طرف قرارداد",
            "contract": self.contract,
            "cancel_url": reverse(
                "contracts:contract_detail",
                kwargs={"pk": self.contract.pk},
            ),
        })
        return context

    def form_valid(self, form):
        messages.success(self.request, "اطلاعات طرف قرارداد ویرایش شد.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("contracts:contract_detail", kwargs={"pk": self.contract.pk})


class ContractPartyDeleteView(ContractPermissionMixin, DeleteView):
    model = ContractParty
    template_name = "contracts/child_confirm_delete.html"
    permission_required = "contracts.delete_contractparty"
    pk_url_kwarg = "party_pk"

    def dispatch(self, request, *args, **kwargs):
        self.contract = get_object_or_404(Contract, pk=kwargs["contract_pk"], is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return ContractParty.objects.filter(
            contract=self.contract, is_active=True
        ).select_related("party")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "page_title": "غیرفعال‌سازی طرف قرارداد",
            "cancel_url": reverse(
                "contracts:contract_detail",
                kwargs={"pk": self.contract.pk},
            ),
        })
        return context

    def form_valid(self, form):
        self.object.is_active = False
        self.object.save(update_fields=["is_active", "updated_at"])
        messages.success(self.request, "طرف قرارداد غیرفعال شد و سابقه آن حفظ شد.")
        return redirect(self.get_success_url())

    def get_success_url(self):
        return reverse("contracts:contract_detail", kwargs={"pk": self.contract.pk})


class ContractAmendmentCreateView(ContractPermissionMixin, CreateView):
    model = ContractAmendment
    form_class = ContractAmendmentForm
    template_name = "contracts/child_form.html"
    permission_required = "contracts.add_contractamendment"

    def dispatch(self, request, *args, **kwargs):
        self.contract = get_object_or_404(Contract, pk=kwargs["contract_pk"], is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.contract = self.contract
        form.instance.created_by = self.request.user
        messages.success(self.request, "الحاقیه قرارداد ثبت شد.")
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "page_title": "ثبت الحاقیه قرارداد",
            "contract": self.contract,
            "cancel_url": reverse(
                "contracts:contract_detail",
                kwargs={"pk": self.contract.pk},
            ),
        })
        return context

    def get_success_url(self):
        return reverse("contracts:contract_detail", kwargs={"pk": self.contract.pk})


class ContractAmendmentUpdateView(ContractPermissionMixin, UpdateView):
    model = ContractAmendment
    form_class = ContractAmendmentForm
    template_name = "contracts/child_form.html"
    permission_required = "contracts.change_contractamendment"
    pk_url_kwarg = "amendment_pk"

    def dispatch(self, request, *args, **kwargs):
        self.contract = get_object_or_404(Contract, pk=kwargs["contract_pk"], is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return ContractAmendment.objects.filter(
            contract=self.contract, is_active=True
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "page_title": "ویرایش الحاقیه قرارداد",
            "contract": self.contract,
            "cancel_url": reverse(
                "contracts:contract_detail",
                kwargs={"pk": self.contract.pk},
            ),
        })
        return context

    def form_valid(self, form):
        messages.success(self.request, "الحاقیه ویرایش شد.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("contracts:contract_detail", kwargs={"pk": self.contract.pk})


class ContractAmendmentDeleteView(ContractPermissionMixin, DeleteView):
    model = ContractAmendment
    template_name = "contracts/child_confirm_delete.html"
    permission_required = "contracts.delete_contractamendment"
    pk_url_kwarg = "amendment_pk"

    def dispatch(self, request, *args, **kwargs):
        self.contract = get_object_or_404(Contract, pk=kwargs["contract_pk"], is_active=True)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return ContractAmendment.objects.filter(
            contract=self.contract, is_active=True
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "page_title": "غیرفعال‌سازی الحاقیه",
            "cancel_url": reverse(
                "contracts:contract_detail",
                kwargs={"pk": self.contract.pk},
            ),
        })
        return context

    def form_valid(self, form):
        self.object.is_active = False
        self.object.save(update_fields=["is_active", "updated_at"])
        messages.success(self.request, "الحاقیه غیرفعال شد و سابقه آن حفظ شد.")
        return redirect(self.get_success_url())

    def get_success_url(self):
        return reverse("contracts:contract_detail", kwargs={"pk": self.contract.pk})
