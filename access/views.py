from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.db.models import Q, Count, F
from django.http import HttpResponseRedirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import ListView, CreateView, UpdateView, DeleteView

from .models import Role, UserRole, AuditEvent
from .forms import RoleForm, UserRoleForm
from .scoping import has_global_permission


class GlobalAccessMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Only superusers or users with the required global access permission."""

    login_url = "account:login"
    permission_required = None

    def test_func(self):
        user = self.request.user
        if not user.is_authenticated or not user.is_active:
            return False
        if user.is_superuser:
            return True
        if not self.permission_required:
            return False
        return has_global_permission(user, self.permission_required)


class RoleListView(GlobalAccessMixin, ListView):
    permission_required = "access.view_role"
    model = Role
    template_name = "access/role_list.html"
    context_object_name = "roles"
    paginate_by = 15

    def get_queryset(self):
        queryset = Role.objects.annotate(
            assignments_count=Count("assignments")
        ).order_by("name")
        search = self.request.GET.get("q", "").strip()
        scope = self.request.GET.get("scope", "").strip()
        status = self.request.GET.get("status", "").strip()
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(code__icontains=search)
                | Q(description__icontains=search)
            )
        if scope in Role.Scope.values:
            queryset = queryset.filter(scope=scope)
        if status == "active":
            queryset = queryset.filter(is_active=True)
        elif status == "inactive":
            queryset = queryset.filter(is_active=False)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "search_query": self.request.GET.get("q", ""),
            "selected_scope": self.request.GET.get("scope", ""),
            "selected_status": self.request.GET.get("status", ""),
            "total_roles": Role.objects.count(),
            "active_roles": Role.objects.filter(is_active=True).count(),
            "system_roles": Role.objects.filter(is_system=True).count(),
            "scope_choices": Role.Scope.choices,
            "can_add_role": self.request.user.has_perm("access.add_role"),
            "can_change_role": self.request.user.has_perm("access.change_role"),
        })
        return context


class RoleCreateView(GlobalAccessMixin, CreateView):
    permission_required = "access.add_role"
    model = Role
    form_class = RoleForm
    template_name = "access/role_form.html"
    success_url = reverse_lazy("access:role_list")

    def form_valid(self, form):
        messages.success(self.request, "نقش جدید با موفقیت ایجاد شد.")
        return super().form_valid(form)


class RoleUpdateView(GlobalAccessMixin, UpdateView):
    permission_required = "access.change_role"
    model = Role
    form_class = RoleForm
    template_name = "access/role_form.html"
    success_url = reverse_lazy("access:role_list")

    def form_valid(self, form):
        messages.success(self.request, "اطلاعات نقش با موفقیت به‌روزرسانی شد.")
        return super().form_valid(form)


class RoleDeleteView(GlobalAccessMixin, DeleteView):
    """Legacy delete route; it deactivates the role and preserves its history."""

    permission_required = "access.change_role"
    model = Role
    template_name = "access/role_confirm_delete.html"
    success_url = reverse_lazy("access:role_list")

    def get_queryset(self):
        return Role.objects.filter(is_system=False, is_active=True)

    def form_valid(self, form):
        self.object.is_active = False
        self.object.save(update_fields=["is_active", "updated_at"])
        messages.success(self.request, "نقش غیرفعال شد و سوابق آن حفظ شد.")
        return HttpResponseRedirect(self.get_success_url())


class UserRoleListView(GlobalAccessMixin, ListView):
    permission_required = "access.view_userrole"
    model = UserRole
    template_name = "access/userrole_list.html"
    context_object_name = "assignments"
    paginate_by = 15

    def get_queryset(self):
        queryset = UserRole.objects.select_related(
            "user", "role", "organization", "brand", "department"
        ).order_by("-assigned_at")
        search = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        role_id = self.request.GET.get("role", "").strip()
        if search:
            queryset = queryset.filter(
                Q(user__email__icontains=search)
                | Q(user__first_name__icontains=search)
                | Q(user__last_name__icontains=search)
                | Q(role__name__icontains=search)
                | Q(organization__name__icontains=search)
                | Q(brand__name__icontains=search)
                | Q(department__name__icontains=search)
            )
        if status == "active":
            queryset = queryset.filter(is_active=True)
        elif status == "inactive":
            queryset = queryset.filter(is_active=False)
        if role_id.isdigit():
            queryset = queryset.filter(role_id=int(role_id))
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        now = timezone.now()
        context.update({
            "now": now,
            "search_query": self.request.GET.get("q", ""),
            "selected_status": self.request.GET.get("status", ""),
            "selected_role": self.request.GET.get("role", ""),
            "roles": Role.objects.filter(is_active=True).order_by("name"),
            "total_assignments": UserRole.objects.count(),
            "active_assignments": UserRole.objects.filter(is_active=True).count(),
            "can_add_userrole": self.request.user.has_perm("access.add_userrole"),
            "can_change_userrole": self.request.user.has_perm("access.change_userrole"),
            "currently_valid_assignments": UserRole.objects.filter(
                is_active=True, role__is_active=True, user__is_active=True,
            ).filter(
                Q(valid_from__isnull=True) | Q(valid_from__lte=now),
                Q(valid_until__isnull=True) | Q(valid_until__gt=now),
            ).filter(
                Q(role__scope=Role.Scope.GLOBAL)
                | Q(role__scope=Role.Scope.ORGANIZATION, organization__is_active=True)
                | Q(role__scope=Role.Scope.BRAND, brand__is_active=True,
                    brand__organization__is_active=True, brand__organization_id=F("organization_id"))
                | Q(role__scope=Role.Scope.DEPARTMENT, department__is_active=True,
                    department__organization__is_active=True,
                    department__organization_id=F("organization_id"),
                    department__brand_id=F("brand_id")) & (
                        Q(department__brand__isnull=True) | Q(department__brand__is_active=True,
                            department__brand__organization_id=F("department__organization_id"))
                    )
            ).count(),
        })
        return context


class UserRoleCreateView(GlobalAccessMixin, CreateView):
    permission_required = "access.add_userrole"
    model = UserRole
    form_class = UserRoleForm
    template_name = "access/userrole_form.html"
    success_url = reverse_lazy("access:userrole_list")

    def form_valid(self, form):
        messages.success(self.request, "نقش با موفقیت به کاربر تخصیص داده شد.")
        return super().form_valid(form)


class UserRoleUpdateView(GlobalAccessMixin, UpdateView):
    permission_required = "access.change_userrole"
    model = UserRole
    form_class = UserRoleForm
    template_name = "access/userrole_form.html"
    success_url = reverse_lazy("access:userrole_list")

    def form_valid(self, form):
        messages.success(self.request, "تخصیص نقش با موفقیت به‌روزرسانی شد.")
        return super().form_valid(form)


class UserRoleDeleteView(GlobalAccessMixin, DeleteView):
    """Legacy delete route; it deactivates the assignment and keeps its history."""

    permission_required = "access.change_userrole"
    model = UserRole
    template_name = "access/userrole_confirm_delete.html"
    success_url = reverse_lazy("access:userrole_list")

    def get_queryset(self):
        return UserRole.objects.filter(is_active=True)

    def form_valid(self, form):
        self.object.is_active = False
        self.object.save(update_fields=["is_active"])
        messages.success(self.request, "تخصیص نقش غیرفعال شد و سابقه آن حفظ شد.")
        return HttpResponseRedirect(self.get_success_url())


class AuditEventListView(GlobalAccessMixin, ListView):
    permission_required = "access.view_auditevent"
    model = AuditEvent
    template_name = "access/audit_event_list.html"
    context_object_name = "events"
    paginate_by = 50

    def get_queryset(self):
        queryset = self.model.objects.select_related("actor").order_by("-created_at")
        app_label = self.request.GET.get("app", "").strip()
        action = self.request.GET.get("action", "").strip()
        query = self.request.GET.get("q", "").strip()
        if app_label:
            queryset = queryset.filter(app_label=app_label)
        if action in self.model.Action.values:
            queryset = queryset.filter(action=action)
        if query:
            queryset = queryset.filter(
                Q(object_repr__icontains=query)
                | Q(object_id__icontains=query)
                | Q(actor__email__icontains=query)
                | Q(model_name__icontains=query)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "selected_app": self.request.GET.get("app", ""),
            "selected_action": self.request.GET.get("action", ""),
            "search_query": self.request.GET.get("q", ""),
            "app_choices": self.model.objects.order_by().values_list("app_label", flat=True).distinct(),
            "action_choices": self.model.Action.choices,
        })
        return context
