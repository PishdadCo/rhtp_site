
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import (
    ListView,
    CreateView,
    UpdateView,
    DeleteView,
)

from access.models import Role, UserRole
from .models import Organization, Brand, Department, Position
from .forms import (
    OrganizationForm,
    BrandForm,
    DepartmentForm,
    PositionForm,
)


class GlobalAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = "account:login"

    def test_func(self):
        user = self.request.user

        if user.is_superuser:
            return True

        now = timezone.now()

        return UserRole.objects.filter(
            user=user,
            is_active=True,
            role__is_active=True,
            role__scope=Role.Scope.GLOBAL,
        ).filter(
            Q(valid_from__isnull=True) | Q(valid_from__lte=now),
            Q(valid_until__isnull=True) | Q(valid_until__gt=now),
        ).exists()


# ============================================================
# Organizations
# ============================================================

class OrganizationListView(GlobalAccessMixin, ListView):
    model = Organization
    template_name = "organization/organization_list.html"
    context_object_name = "organizations"
    paginate_by = 20

    def get_queryset(self):
        queryset = Organization.objects.all()
        search_query = self.request.GET.get("q", "").strip()

        if search_query:
            queryset = queryset.filter(
                Q(name__icontains=search_query)
                | Q(legal_name__icontains=search_query)
                | Q(national_id__icontains=search_query)
                | Q(registration_number__icontains=search_query)
            )

        return queryset.order_by("name")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context["search_query"] = self.request.GET.get("q", "").strip()
        context["organization_total"] = Organization.objects.count()
        context["organization_active"] = Organization.objects.filter(
            is_active=True
        ).count()
        context["organization_inactive"] = Organization.objects.filter(
            is_active=False
        ).count()

        return context


class OrganizationCreateView(GlobalAccessMixin, CreateView):
    model = Organization
    form_class = OrganizationForm
    template_name = "organization/organization_form.html"
    success_url = reverse_lazy("organization:list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "سازمان با موفقیت ایجاد شد.")
        return response


class OrganizationUpdateView(GlobalAccessMixin, UpdateView):
    model = Organization
    form_class = OrganizationForm
    template_name = "organization/organization_form.html"
    success_url = reverse_lazy("organization:list")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "اطلاعات سازمان به‌روزرسانی شد.")
        return response


class OrganizationDeleteView(GlobalAccessMixin, DeleteView):
    model = Organization
    template_name = "organization/organization_confirm_delete.html"
    success_url = reverse_lazy("organization:list")

    def form_valid(self, form):
        self.object.is_active = False
        self.object.save(update_fields=["is_active", "updated_at"])
        messages.success(
            self.request,
            "سازمان غیرفعال شد. اطلاعات و سوابق آن حفظ شده‌اند.",
        )
        return redirect(self.get_success_url())


# ============================================================
# Brands
# ============================================================

class BrandListView(GlobalAccessMixin, ListView):
    model = Brand
    template_name = "organization/brand_list.html"
    context_object_name = "brands"
    paginate_by = 20

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = Brand.objects.filter(
            organization=self.organization
        )

        search_query = self.request.GET.get("q", "").strip()

        if search_query:
            queryset = queryset.filter(
                Q(name__icontains=search_query)
                | Q(code__icontains=search_query)
                | Q(description__icontains=search_query)
            )

        return queryset.order_by("name")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        context["search_query"] = self.request.GET.get("q", "").strip()
        context["brand_total"] = Brand.objects.filter(
            organization=self.organization
        ).count()
        context["brand_active"] = Brand.objects.filter(
            organization=self.organization,
            is_active=True,
        ).count()
        context["brand_inactive"] = Brand.objects.filter(
            organization=self.organization,
            is_active=False,
        ).count()
        return context


class BrandCreateView(GlobalAccessMixin, CreateView):
    model = Brand
    form_class = BrandForm
    template_name = "organization/brand_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.organization = self.organization
        response = super().form_valid(form)
        messages.success(self.request, "برند با موفقیت ایجاد شد.")
        return response

    def get_success_url(self):
        return reverse_lazy(
            "organization:brand-list",
            kwargs={"organization_pk": self.organization.pk},
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class BrandUpdateView(GlobalAccessMixin, UpdateView):
    model = Brand
    form_class = BrandForm
    template_name = "organization/brand_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Brand.objects.filter(organization=self.organization)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "اطلاعات برند به‌روزرسانی شد.")
        return response

    def get_success_url(self):
        return reverse_lazy(
            "organization:brand-list",
            kwargs={"organization_pk": self.organization.pk},
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class BrandDeleteView(GlobalAccessMixin, DeleteView):
    model = Brand
    template_name = "organization/brand_confirm_delete.html"

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Brand.objects.filter(organization=self.organization)

    def get_success_url(self):
        return reverse_lazy(
            "organization:brand-list",
            kwargs={"organization_pk": self.organization.pk},
        )

    def form_valid(self, form):
        self.object.is_active = False
        self.object.save(update_fields=["is_active", "updated_at"])
        messages.success(
            self.request,
            "برند غیرفعال شد. اطلاعات و سوابق آن حفظ شده‌اند.",
        )
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


# ============================================================
# Departments
# ============================================================

class DepartmentListView(GlobalAccessMixin, ListView):
    model = Department
    template_name = "organization/department_list.html"
    context_object_name = "departments"
    paginate_by = 20

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = Department.objects.filter(
            organization=self.organization
        ).select_related("brand", "parent")

        search_query = self.request.GET.get("q", "").strip()

        if search_query:
            queryset = queryset.filter(
                Q(name__icontains=search_query)
                | Q(code__icontains=search_query)
                | Q(description__icontains=search_query)
                | Q(brand__name__icontains=search_query)
                | Q(parent__name__icontains=search_query)
            )

        return queryset.order_by("name")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        departments = Department.objects.filter(
            organization=self.organization
        )

        context["organization"] = self.organization
        context["search_query"] = self.request.GET.get("q", "").strip()
        context["department_total"] = departments.count()
        context["department_active"] = departments.filter(
            is_active=True
        ).count()
        context["department_inactive"] = departments.filter(
            is_active=False
        ).count()

        return context


class DepartmentCreateView(GlobalAccessMixin, CreateView):
    model = Department
    form_class = DepartmentForm
    template_name = "organization/department_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        form.instance.organization = self.organization
        response = super().form_valid(form)
        messages.success(self.request, "واحد سازمانی با موفقیت ایجاد شد.")
        return response

    def get_success_url(self):
        return reverse_lazy(
            "organization:department-list",
            kwargs={"organization_pk": self.organization.pk},
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class DepartmentUpdateView(GlobalAccessMixin, UpdateView):
    model = Department
    form_class = DepartmentForm
    template_name = "organization/department_form.html"

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Department.objects.filter(
            organization=self.organization
        )

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "اطلاعات واحد سازمانی به‌روزرسانی شد.")
        return response

    def get_success_url(self):
        return reverse_lazy(
            "organization:department-list",
            kwargs={"organization_pk": self.organization.pk},
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class DepartmentDeleteView(GlobalAccessMixin, DeleteView):
    model = Department
    template_name = "organization/department_confirm_delete.html"

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Department.objects.filter(
            organization=self.organization
        )

    def get_success_url(self):
        return reverse_lazy(
            "organization:department-list",
            kwargs={"organization_pk": self.organization.pk},
        )

    def form_valid(self, form):
        self.object.is_active = False
        self.object.save(update_fields=["is_active", "updated_at"])
        messages.success(
            self.request,
            "واحد سازمانی غیرفعال شد. اطلاعات و سوابق آن حفظ شده‌اند.",
        )
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


# ============================================================
# Positions
# ============================================================

class PositionListView(GlobalAccessMixin, ListView):
    model = Position
    template_name = "organization/position_list.html"
    context_object_name = "positions"
    paginate_by = 20

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = Position.objects.filter(
            organization=self.organization
        )

        search_query = self.request.GET.get("q", "").strip()

        if search_query:
            queryset = queryset.filter(
                Q(title__icontains=search_query)
                | Q(code__icontains=search_query)
                | Q(description__icontains=search_query)
            )

        return queryset.order_by("title")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        positions = Position.objects.filter(
            organization=self.organization
        )

        context["organization"] = self.organization
        context["search_query"] = self.request.GET.get("q", "").strip()
        context["position_total"] = positions.count()
        context["position_active"] = positions.filter(
            is_active=True
        ).count()
        context["position_inactive"] = positions.filter(
            is_active=False
        ).count()
        context["position_managerial"] = positions.filter(
            is_managerial=True
        ).count()

        return context


class PositionCreateView(GlobalAccessMixin, CreateView):
    model = Position
    form_class = PositionForm
    template_name = "organization/position_form.html"
    
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs  
    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        form.instance.organization = self.organization
        response = super().form_valid(form)
        messages.success(self.request, "سمت سازمانی با موفقیت ایجاد شد.")
        return response

    def get_success_url(self):
        return reverse_lazy(
            "organization:position-list",
            kwargs={"organization_pk": self.organization.pk},
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class PositionUpdateView(GlobalAccessMixin, UpdateView):
    model = Position
    form_class = PositionForm
    template_name = "organization/position_form.html"
    
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["organization"] = self.organization
        return kwargs    

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Position.objects.filter(
            organization=self.organization
        )

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "اطلاعات سمت به‌روزرسانی شد.")
        return response

    def get_success_url(self):
        return reverse_lazy(
            "organization:position-list",
            kwargs={"organization_pk": self.organization.pk},
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context


class PositionDeleteView(GlobalAccessMixin, DeleteView):
    model = Position
    template_name = "organization/position_confirm_delete.html"

    def dispatch(self, request, *args, **kwargs):
        self.organization = get_object_or_404(
            Organization,
            pk=kwargs["organization_pk"]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return Position.objects.filter(
            organization=self.organization
        )

    def get_success_url(self):
        return reverse_lazy(
            "organization:position-list",
            kwargs={"organization_pk": self.organization.pk},
        )

    def form_valid(self, form):
        self.object.is_active = False
        self.object.save(update_fields=["is_active", "updated_at"])
        messages.success(
            self.request,
            "سمت سازمانی غیرفعال شد. اطلاعات و سوابق آن حفظ شده‌اند.",
        )
        return redirect(self.get_success_url())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["organization"] = self.organization
        return context
