from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.db.models import Q, Count
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.urls import reverse, reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.generic import ListView, DetailView, CreateView, UpdateView

from .models import Employee, Employment, Education, WorkExperience, WorkShift, ShiftAssignment, AttendanceRecord, LeaveRequest, MissionRequest
from organization.models import Organization, Brand
from .forms import EmployeeForm, EmploymentForm, EducationForm, WorkExperienceForm, WorkShiftForm, ShiftAssignmentForm, AttendanceRecordForm, LeaveRequestForm, MissionRequestForm
from access.scoping import has_permission_in_any_scope, scope_queryset


class HRAccessRequiredMixin(LoginRequiredMixin, UserPassesTestMixin):
    login_url = "account:login"
    permission_required = None

    def test_func(self):
        user = self.request.user
        if user.is_superuser:
            return True
        return bool(
            self.permission_required
            and has_permission_in_any_scope(user, self.permission_required)
        )

    def scoped(self, queryset, permission=None):
        return scope_queryset(
            queryset,
            self.request.user,
            permission or self.permission_required,
        )

    def get_queryset(self):
        queryset = super().get_queryset()
        return self.scoped(queryset, self.permission_required)


class EmployeeReturnMixin:
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if "employee" in form.fields and (
            (getattr(self, "object", None) and getattr(self.object, "pk", None))
            or self.request.GET.get("employee")
        ):
            # A history record opened from a specific employee file must stay attached to it.
            form.fields["employee"].disabled = True
        return form

    def get_employee_id(self):
        if getattr(self, "object", None) and getattr(self.object, "employee_id", None):
            return self.object.employee_id
        return self.request.GET.get("employee") or self.request.POST.get("employee")

    def get_success_url(self):
        employee_id = self.get_employee_id()
        if employee_id and Employee.objects.filter(pk=employee_id).exists():
            return reverse("hr:employee_detail", kwargs={"pk": employee_id})
        return reverse("hr:employee_list")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        employee_id = self.get_employee_id()
        context["cancel_href"] = (
            reverse("hr:employee_detail", kwargs={"pk": employee_id})
            if employee_id and Employee.objects.filter(pk=employee_id).exists()
            else reverse("hr:employee_list")
        )
        return context


# ---------------------------------------------------------------------
# Employee list and profile
# ---------------------------------------------------------------------


class HRDashboardView(HRAccessRequiredMixin, View):
    """Organization and brand overview for the HR workspace."""
    permission_required = "hr.view_employee"

    def get(self, request):
        organizations = self.scoped(
            Organization.objects.filter(is_active=True).prefetch_related("brands"),
            "hr.view_employee",
        )
        brands = self.scoped(
            Brand.objects.select_related("organization"), "hr.view_employee"
        ).annotate(
            employee_total=Count("employments__employee", distinct=True),
            employee_active=Count(
                "employments__employee",
                filter=Q(employments__is_active=True, employments__status=Employment.Status.ACTIVE, employments__employee__is_active=True),
                distinct=True,
            ),
        ).order_by("organization__name", "name")
        context = {
            "organizations": organizations,
            "brands": brands,
            "total_employees": self.scoped(Employee.objects.all(), "hr.view_employee").distinct().count(),
            "active_employees": self.scoped(Employee.objects.filter(is_active=True), "hr.view_employee").distinct().count(),
            "active_employments": self.scoped(Employment.objects.filter(is_active=True, status=Employment.Status.ACTIVE), "hr.view_employee").count(),
            "pending_employments": self.scoped(Employment.objects.filter(is_active=True, status=Employment.Status.PLANNED), "hr.view_employee").count(),
        }
        from django.shortcuts import render
        return render(request, "hr/dashboard.html", context)


class BrandEmployeeListView(HRAccessRequiredMixin, ListView):
    permission_required = "hr.view_employee"
    model = Employee
    template_name = "hr/brand_employees.html"
    context_object_name = "employees"
    paginate_by = 25

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        visible_brands = scope_queryset(
            Brand.objects.select_related("organization"),
            request.user,
            self.permission_required,
        )
        self.brand = get_object_or_404(visible_brands, pk=kwargs["brand_pk"])
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        queryset = self.scoped(
            Employee.objects.filter(employments__brand=self.brand),
            "hr.view_employee",
        ).select_related(
            "person", "person__party"
        ).annotate(
            brand_employment_count=Count(
                "employments", filter=Q(employments__brand=self.brand), distinct=True
            )
        ).prefetch_related("employments__position").distinct().order_by("employee_code")
        status = self.request.GET.get("status", "all")
        if status == "active":
            queryset = queryset.filter(is_active=True, employments__brand=self.brand, employments__is_active=True, employments__status=Employment.Status.ACTIVE)
        elif status == "inactive":
            queryset = queryset.filter(Q(is_active=False) | Q(employments__brand=self.brand, employments__status=Employment.Status.ENDED))
        query = self.request.GET.get("q", "").strip()
        if query:
            queryset = queryset.filter(
                Q(employee_code__icontains=query)
                | Q(person__first_name__icontains=query)
                | Q(person__last_name__icontains=query)
                | Q(person__party__display_name__icontains=query)
            )
        return queryset.distinct()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "brand": self.brand,
            "search_query": self.request.GET.get("q", ""),
            "selected_status": self.request.GET.get("status", "all"),
            "brand_employee_total": Employee.objects.filter(employments__brand=self.brand).distinct().count(),
            "brand_employee_active": Employee.objects.filter(
                is_active=True, employments__brand=self.brand, employments__is_active=True, employments__status=Employment.Status.ACTIVE
            ).distinct().count(),
        })
        return context


class EmployeeListView(HRAccessRequiredMixin, ListView):
    permission_required = "hr.view_employee"
    model = Employee
    template_name = "hr/employee_list.html"
    context_object_name = "employees"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.scoped(
            Employee.objects.select_related("person", "person__party", "person__user"),
            "hr.view_employee",
        ).prefetch_related(
            "person__party__contact_points"
        ).annotate(employment_count=Count("employments", distinct=True)).order_by("employee_code")
        status = self.request.GET.get("status", "all").strip()
        if status == "active":
            queryset = queryset.filter(is_active=True)
        elif status == "inactive":
            queryset = queryset.filter(is_active=False)
        query = self.request.GET.get("q", "").strip()
        if query:
            search_filter = (
                Q(employee_code__icontains=query)
                | Q(person__first_name__icontains=query)
                | Q(person__last_name__icontains=query)
                | Q(person__party__display_name__icontains=query)
            )
            can_search_private = (
                self.request.user.is_superuser
                or (self.request.user.has_perm("parties.view_party")
                    and self.request.user.has_perm("parties.view_personprofile")
                    and self.request.user.has_perm("parties.view_contactpoint"))
            )
            if can_search_private:
                search_filter |= Q(person__national_id__icontains=query) | Q(person__party__contact_points__value__icontains=query)
            queryset = queryset.filter(search_filter).distinct()
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "search_query": self.request.GET.get("q", ""),
            "selected_status": self.request.GET.get("status", "all") or "all",
            "total_employees": self.scoped(Employee.objects.all(), "hr.view_employee").distinct().count(),
            "active_employees": self.scoped(Employee.objects.filter(is_active=True), "hr.view_employee").distinct().count(),
            "inactive_employees": self.scoped(Employee.objects.filter(is_active=False), "hr.view_employee").distinct().count(),
            "total_employments": self.scoped(Employment.objects.all(), "hr.view_employment").count(),
            "active_employments": self.scoped(Employment.objects.filter(
                is_active=True, status=Employment.Status.ACTIVE
            ), "hr.view_employment").count(),
            "inactive_employments": self.scoped(Employment.objects.filter(is_active=False), "hr.view_employment").count(),
            "can_view_private_contacts": (
                self.request.user.is_superuser
                or (self.request.user.has_perm("parties.view_party")
                    and self.request.user.has_perm("parties.view_personprofile")
                    and self.request.user.has_perm("parties.view_contactpoint"))
            ),
        })
        return context


class EmployeeDetailView(HRAccessRequiredMixin, DetailView):
    permission_required = "hr.view_employee"
    model = Employee
    template_name = "hr/employee_detail.html"
    context_object_name = "employee"

    def get_queryset(self):
        return self.scoped(
            Employee.objects.select_related("person", "person__party", "person__user").prefetch_related(
                "person__party__contact_points", "person__party__addresses"
            ),
            "hr.view_employee",
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        employee = self.object
        context["employments"] = scope_queryset(
            employee.employments.select_related(
                "organization", "brand", "department", "position", "manager"
            ).order_by("-start_date", "-id"),
            self.request.user,
            "hr.view_employment",
        )
        context["educations"] = scope_queryset(
            employee.educations.order_by("-graduation_year", "-id"),
            self.request.user,
            "hr.view_education",
        )
        context["work_experiences"] = scope_queryset(
            employee.work_experiences.order_by("-start_date", "-id"),
            self.request.user,
            "hr.view_workexperience",
        )
        context["employment_count"] = context["employments"].count()
        context["education_count"] = context["educations"].count()
        context["work_experience_count"] = context["work_experiences"].count()
        party = employee.person.party
        context["can_view_private_contacts"] = (
            self.request.user.is_superuser
            or (self.request.user.has_perm("parties.view_party")
                and self.request.user.has_perm("parties.view_personprofile")
                and self.request.user.has_perm("parties.view_contactpoint"))
        )
        context["can_view_private_addresses"] = (
            self.request.user.is_superuser
            or (self.request.user.has_perm("parties.view_party")
                and self.request.user.has_perm("parties.view_personprofile")
                and self.request.user.has_perm("parties.view_address"))
        )
        context["contact_points"] = party.contact_points.all().order_by("-is_primary", "contact_type") if context["can_view_private_contacts"] else []
        context["addresses"] = party.addresses.all().order_by("-is_primary", "id") if context["can_view_private_addresses"] else []
        context["can_add_employment"] = has_permission_in_any_scope(self.request.user, "hr.add_employment")
        context["active_employment_conflict"] = (
            not employee.is_active
            and employee.employments.filter(is_active=True, status=Employment.Status.ACTIVE).exists()
        )
        return context


class EmployeeCreateView(HRAccessRequiredMixin, CreateView):
    permission_required = "hr.add_employee"
    model = Employee
    form_class = EmployeeForm
    template_name = "hr/form.html"
    extra_context = {
        "page_title": "ثبت کارمند جدید",
        "submit_label": "ثبت پرونده کارمند",
        "form_kind": "employee",
    }

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_success_url(self):
        return reverse("hr:employee_detail", kwargs={"pk": self.object.pk})

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cancel_href"] = reverse("hr:employee_list")
        return context

    def form_valid(self, form):
        messages.success(self.request, "پرونده پرسنلی با موفقیت ایجاد شد.")
        return super().form_valid(form)


class EmployeeUpdateView(HRAccessRequiredMixin, UpdateView):
    permission_required = "hr.change_employee"
    model = Employee
    form_class = EmployeeForm
    template_name = "hr/form.html"
    extra_context = {
        "page_title": "ویرایش پرونده پرسنلی",
        "submit_label": "ذخیره تغییرات",
        "form_kind": "employee",
    }

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_success_url(self):
        return reverse("hr:employee_detail", kwargs={"pk": self.object.pk})

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["cancel_href"] = reverse("hr:employee_detail", kwargs={"pk": self.object.pk})
        return context

    def form_valid(self, form):
        messages.success(self.request, "اطلاعات پرونده پرسنلی به‌روزرسانی شد.")
        return super().form_valid(form)


# ---------------------------------------------------------------------
# Safe status toggles: POST only, never physically delete HR history.
# ---------------------------------------------------------------------
class BaseStatusToggleView(HRAccessRequiredMixin, View):
    model = None
    permission_required = None
    label = "رکورد"
    detail_route = None
    list_route = None

    def get_return_url(self, request, obj):
        next_url = request.POST.get("next", "")
        if next_url and url_has_allowed_host_and_scheme(
            next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        ):
            return next_url
        if self.detail_route:
            employee_id = getattr(obj, "employee_id", None)
            if employee_id:
                return reverse(self.detail_route, kwargs={"pk": employee_id})
            if isinstance(obj, Employee):
                return reverse(self.detail_route, kwargs={"pk": obj.pk})
        return reverse(self.list_route)

    def post(self, request, pk):
        obj = get_object_or_404(
            scope_queryset(self.model.objects.all(), request.user, self.permission_required),
            pk=pk,
        )
        activate = not obj.is_active
        if isinstance(obj, Employee) and not activate:
            if obj.employments.filter(is_active=True, status=Employment.Status.ACTIVE).exists():
                messages.error(request, "ابتدا دوره همکاری فعال را پایان دهید یا بایگانی کنید؛ سپس پرونده را غیرفعال کنید.")
                return HttpResponseRedirect(self.get_return_url(request, obj))
        if isinstance(obj, Employment) and not activate and obj.status == Employment.Status.ACTIVE:
            messages.error(request, "برای بایگانی دوره، ابتدا وضعیت همکاری را به پایان‌یافته یا تعلیق‌شده تغییر دهید.")
            return HttpResponseRedirect(self.get_return_url(request, obj))
        if isinstance(obj, Employment) and activate and obj.status == Employment.Status.ACTIVE and not obj.employee.is_active:
            messages.error(request, "ابتدا پرونده پرسنلی کارمند را فعال کنید؛ سپس دوره همکاری را بازیابی کنید.")
            return HttpResponseRedirect(self.get_return_url(request, obj))
        obj.is_active = activate
        obj.save(update_fields=["is_active", "updated_at"])
        messages.success(
            request,
            f"{self.label} با موفقیت {'فعال' if activate else 'غیرفعال'} شد. سوابق حذف نشده‌اند.",
        )
        return HttpResponseRedirect(self.get_return_url(request, obj))


class EmployeeStatusToggleView(BaseStatusToggleView):
    model = Employee
    permission_required = "hr.change_employee"
    label = "پرونده پرسنلی"
    detail_route = "hr:employee_detail"
    list_route = "hr:employee_list"


class EmploymentStatusToggleView(BaseStatusToggleView):
    model = Employment
    permission_required = "hr.change_employment"
    label = "رکورد دوره همکاری"
    detail_route = "hr:employee_detail"
    list_route = "hr:employment_list"


class EducationStatusToggleView(BaseStatusToggleView):
    model = Education
    permission_required = "hr.change_education"
    label = "سابقه تحصیلی"
    detail_route = "hr:employee_detail"
    list_route = "hr:education_list"


class WorkExperienceStatusToggleView(BaseStatusToggleView):
    model = WorkExperience
    permission_required = "hr.change_workexperience"
    label = "سابقه شغلی"
    detail_route = "hr:employee_detail"
    list_route = "hr:workexperience_list"


# ---------------------------------------------------------------------
# Common list behavior
# ---------------------------------------------------------------------
class RecordStatusFilterMixin:
    def apply_record_status(self, queryset):
        value = self.request.GET.get("record_status", "all")
        if value == "active":
            queryset = queryset.filter(is_active=True)
        elif value == "inactive":
            queryset = queryset.filter(is_active=False)
        self.record_status = value if value in ("all", "active", "inactive") else "all"
        return queryset

    def add_record_status_context(self, context):
        context["selected_record_status"] = getattr(self, "record_status", self.request.GET.get("record_status", "all"))
        return context


class EmploymentListView(HRAccessRequiredMixin, RecordStatusFilterMixin, ListView):
    permission_required = "hr.view_employment"
    model = Employment
    template_name = "hr/employment_list.html"
    context_object_name = "employments"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.scoped(Employment.objects.select_related(
            "employee", "employee__person", "employee__person__party",
            "organization", "brand", "department", "position", "manager",
        ), "hr.view_employment").order_by("-start_date", "-id")
        queryset = self.apply_record_status(queryset)
        query = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "").strip()
        if query:
            queryset = queryset.filter(
                Q(employee__employee_code__icontains=query)
                | Q(employee__person__first_name__icontains=query)
                | Q(employee__person__last_name__icontains=query)
                | Q(organization__name__icontains=query)
                | Q(brand__name__icontains=query)
                | Q(department__name__icontains=query)
                | Q(position__title__icontains=query)
            )
        if status in dict(Employment.Status.choices):
            queryset = queryset.filter(status=status)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({
            "search_query": self.request.GET.get("q", ""),
            "selected_status": self.request.GET.get("status", ""),
            "status_choices": Employment.Status.choices,
            "total_employments": self.scoped(Employment.objects.all(), "hr.view_employment").count(),
            "active_employments": self.scoped(Employment.objects.filter(is_active=True, status=Employment.Status.ACTIVE), "hr.view_employment").count(),
            "inactive_employments": self.scoped(Employment.objects.filter(is_active=False), "hr.view_employment").count(),
            "planned_employments": self.scoped(Employment.objects.filter(is_active=True, status=Employment.Status.PLANNED), "hr.view_employment").count(),
        })
        return self.add_record_status_context(context)


class EmploymentCreateView(HRAccessRequiredMixin, EmployeeReturnMixin, CreateView):
    permission_required = "hr.add_employment"
    model = Employment
    form_class = EmploymentForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "ثبت دوره همکاری", "submit_label": "ثبت دوره همکاری", "form_kind": "employment"}

    def get_initial(self):
        initial = super().get_initial()
        employee_id = self.request.GET.get("employee")
        if employee_id and self.scoped(Employee.objects.all(), "hr.add_employment").filter(pk=employee_id).exists():
            initial["employee"] = employee_id
        return initial

    def form_valid(self, form):
        messages.success(self.request, "دوره همکاری ثبت شد.")
        return super().form_valid(form)


class EmploymentUpdateView(HRAccessRequiredMixin, EmployeeReturnMixin, UpdateView):
    permission_required = "hr.change_employment"
    model = Employment
    form_class = EmploymentForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "ویرایش دوره همکاری", "submit_label": "ذخیره تغییرات", "form_kind": "employment"}

    def form_valid(self, form):
        messages.success(self.request, "دوره همکاری به‌روزرسانی شد.")
        return super().form_valid(form)


class EducationListView(HRAccessRequiredMixin, RecordStatusFilterMixin, ListView):
    permission_required = "hr.view_education"
    model = Education
    template_name = "hr/education_list.html"
    context_object_name = "educations"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.scoped(Education.objects.select_related("employee", "employee__person", "employee__person__party"), "hr.view_education").order_by(
            "employee__employee_code", "-graduation_year", "-id"
        )
        queryset = self.apply_record_status(queryset)
        query = self.request.GET.get("q", "").strip()
        if query:
            queryset = queryset.filter(
                Q(employee__employee_code__icontains=query)
                | Q(employee__person__first_name__icontains=query)
                | Q(employee__person__last_name__icontains=query)
                | Q(field_of_study__icontains=query)
                | Q(institution__icontains=query)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"search_query": self.request.GET.get("q", ""), "total_educations": self.scoped(Education.objects.all(), "hr.view_education").count()})
        return self.add_record_status_context(context)


class EducationCreateView(HRAccessRequiredMixin, EmployeeReturnMixin, CreateView):
    permission_required = "hr.add_education"
    model = Education
    form_class = EducationForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "ثبت سابقه تحصیلی", "submit_label": "ثبت سابقه تحصیلی", "form_kind": "education"}

    def get_initial(self):
        initial = super().get_initial()
        employee_id = self.request.GET.get("employee")
        if employee_id and Employee.objects.filter(pk=employee_id).exists():
            initial["employee"] = employee_id
        return initial

    def form_valid(self, form):
        messages.success(self.request, "سابقه تحصیلی ثبت شد.")
        return super().form_valid(form)


class EducationUpdateView(HRAccessRequiredMixin, EmployeeReturnMixin, UpdateView):
    permission_required = "hr.change_education"
    model = Education
    form_class = EducationForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "ویرایش سابقه تحصیلی", "submit_label": "ذخیره تغییرات", "form_kind": "education"}

    def form_valid(self, form):
        messages.success(self.request, "سابقه تحصیلی به‌روزرسانی شد.")
        return super().form_valid(form)


class WorkExperienceListView(HRAccessRequiredMixin, RecordStatusFilterMixin, ListView):
    permission_required = "hr.view_workexperience"
    model = WorkExperience
    template_name = "hr/workexperience_list.html"
    context_object_name = "experiences"
    paginate_by = 25

    def get_queryset(self):
        queryset = self.scoped(WorkExperience.objects.select_related("employee", "employee__person", "employee__person__party"), "hr.view_workexperience").order_by(
            "employee__employee_code", "-start_date", "-id"
        )
        queryset = self.apply_record_status(queryset)
        query = self.request.GET.get("q", "").strip()
        if query:
            queryset = queryset.filter(
                Q(employee__employee_code__icontains=query)
                | Q(employee__person__first_name__icontains=query)
                | Q(employee__person__last_name__icontains=query)
                | Q(company_name__icontains=query)
                | Q(job_title__icontains=query)
            )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"search_query": self.request.GET.get("q", ""), "total_experiences": self.scoped(WorkExperience.objects.all(), "hr.view_workexperience").count()})
        return self.add_record_status_context(context)


class WorkExperienceCreateView(HRAccessRequiredMixin, EmployeeReturnMixin, CreateView):
    permission_required = "hr.add_workexperience"
    model = WorkExperience
    form_class = WorkExperienceForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "ثبت سابقه شغلی", "submit_label": "ثبت سابقه شغلی", "form_kind": "workexperience"}

    def get_initial(self):
        initial = super().get_initial()
        employee_id = self.request.GET.get("employee")
        if employee_id and Employee.objects.filter(pk=employee_id).exists():
            initial["employee"] = employee_id
        return initial

    def form_valid(self, form):
        messages.success(self.request, "سابقه شغلی ثبت شد.")
        return super().form_valid(form)


class WorkExperienceUpdateView(HRAccessRequiredMixin, EmployeeReturnMixin, UpdateView):
    permission_required = "hr.change_workexperience"
    model = WorkExperience
    form_class = WorkExperienceForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "ویرایش سابقه شغلی", "submit_label": "ذخیره تغییرات", "form_kind": "workexperience"}

    def form_valid(self, form):
        messages.success(self.request, "سابقه شغلی به‌روزرسانی شد.")
        return super().form_valid(form)


# ---------------------------------------------------------------------
# Workforce operations: shifts, attendance, leave and missions
# ---------------------------------------------------------------------

class OperationFormMixin:
    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            context.setdefault("cancel_href", self.get_success_url())
        except Exception:
            context.setdefault("cancel_href", reverse("hr:dashboard"))
        return context


class OperationListMixin:
    paginate_by = 30

    def get_queryset(self):
        queryset = self.model.objects.select_related("employment__employee__person", "employment__position")
        return scope_queryset(queryset, self.request.user, self.permission_required).order_by("-created_at")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["page_title"] = self.page_title
        context["create_url"] = self.create_url
        context["can_review"] = has_permission_in_any_scope(self.request.user, self.review_permission) if getattr(self, "review_permission", None) else False
        return context


class WorkShiftListView(HRAccessRequiredMixin, ListView):
    permission_required = "hr.view_workshift"
    model = WorkShift
    template_name = "hr/workshift_list.html"
    context_object_name = "items"

    def get_queryset(self):
        return scope_queryset(WorkShift.objects.select_related("organization", "brand", "department"), self.request.user, self.permission_required).order_by("organization__name", "name")


class WorkShiftCreateView(HRAccessRequiredMixin, OperationFormMixin, CreateView):
    permission_required = "hr.add_workshift"
    model = WorkShift
    form_class = WorkShiftForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "تعریف شیفت کاری", "submit_label": "ثبت شیفت"}

    def form_valid(self, form):
        messages.success(self.request, "شیفت کاری ثبت شد.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("hr:workshift_list")


class ShiftAssignmentListView(HRAccessRequiredMixin, ListView):
    permission_required = "hr.view_shiftassignment"
    model = ShiftAssignment
    template_name = "hr/operations_list.html"
    context_object_name = "items"
    extra_context = {"page_title": "برنامه شیفت کارکنان", "create_url": reverse_lazy("hr:shiftassignment_create"), "operation_kind": "shift"}

    def get_queryset(self):
        return scope_queryset(ShiftAssignment.objects.select_related("employment__employee__person", "employment__position", "shift"), self.request.user, self.permission_required).order_by("weekday", "effective_from")


class ShiftAssignmentCreateView(HRAccessRequiredMixin, OperationFormMixin, CreateView):
    permission_required = "hr.add_shiftassignment"
    model = ShiftAssignment
    form_class = ShiftAssignmentForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "تخصیص شیفت به کارمند", "submit_label": "ثبت برنامه شیفت"}

    def form_valid(self, form):
        messages.success(self.request, "برنامه شیفت ثبت شد.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("hr:shiftassignment_list")


class AttendanceListView(HRAccessRequiredMixin, ListView):
    permission_required = "hr.view_attendancerecord"
    model = AttendanceRecord
    template_name = "hr/operations_list.html"
    context_object_name = "items"
    extra_context = {"page_title": "حضور و غیاب", "create_url": reverse_lazy("hr:attendance_create"), "operation_kind": "attendance"}
    paginate_by = 40

    def get_queryset(self):
        queryset = scope_queryset(AttendanceRecord.objects.select_related("employment__employee__person", "employment__position", "created_by", "approved_by"), self.request.user, self.permission_required)
        date_value = self.request.GET.get("date", "").strip()
        if date_value:
            queryset = queryset.filter(work_date=date_value)
        return queryset.order_by("-work_date", "employment__employee__employee_code")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_review"] = has_permission_in_any_scope(self.request.user, "hr.change_attendancerecord")
        return context


class AttendanceCreateView(HRAccessRequiredMixin, OperationFormMixin, CreateView):
    permission_required = "hr.add_attendancerecord"
    model = AttendanceRecord
    form_class = AttendanceRecordForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "ثبت حضور و غیاب", "submit_label": "ثبت اطلاعات حضور"}

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        messages.success(self.request, "رکورد حضور و غیاب ثبت شد.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("hr:attendance_list")


class LeaveRequestListView(HRAccessRequiredMixin, OperationListMixin, ListView):
    permission_required = "hr.view_leaverequest"
    review_permission = "hr.change_leaverequest"
    model = LeaveRequest
    template_name = "hr/operations_list.html"
    context_object_name = "items"
    page_title = "درخواست‌های مرخصی"
    create_url = reverse_lazy("hr:leave_create")
    extra_context = {"operation_kind": "leave"}


class LeaveRequestCreateView(HRAccessRequiredMixin, OperationFormMixin, CreateView):
    permission_required = "hr.add_leaverequest"
    model = LeaveRequest
    form_class = LeaveRequestForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "ثبت درخواست مرخصی", "submit_label": "ارسال درخواست"}

    def form_valid(self, form):
        form.instance.requested_by = self.request.user
        form.instance.status = LeaveRequest.Status.SUBMITTED
        messages.success(self.request, "درخواست مرخصی برای بررسی ثبت شد.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("hr:leave_list")


class MissionRequestListView(HRAccessRequiredMixin, OperationListMixin, ListView):
    permission_required = "hr.view_missionrequest"
    review_permission = "hr.change_missionrequest"
    model = MissionRequest
    template_name = "hr/operations_list.html"
    context_object_name = "items"
    page_title = "درخواست‌های مأموریت"
    create_url = reverse_lazy("hr:mission_create")
    extra_context = {"operation_kind": "mission"}


class MissionRequestCreateView(HRAccessRequiredMixin, OperationFormMixin, CreateView):
    permission_required = "hr.add_missionrequest"
    model = MissionRequest
    form_class = MissionRequestForm
    template_name = "hr/form.html"
    extra_context = {"page_title": "ثبت درخواست مأموریت", "submit_label": "ارسال درخواست"}

    def form_valid(self, form):
        form.instance.requested_by = self.request.user
        form.instance.status = MissionRequest.Status.SUBMITTED
        messages.success(self.request, "درخواست مأموریت برای بررسی ثبت شد.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("hr:mission_list")


class WorkforceReviewView(HRAccessRequiredMixin, View):
    """POST-only approval/rejection endpoint for leave and mission requests."""
    model = None
    permission_required = None
    success_url_name = None

    def post(self, request, pk, decision):
        if decision not in ("approve", "reject"):
            raise Http404
        obj = get_object_or_404(scope_queryset(self.model.objects.all(), request.user, self.permission_required), pk=pk)
        if not request.user.has_perm(self.permission_required, obj):
            raise PermissionDenied
        if obj.status != obj.Status.SUBMITTED:
            messages.error(request, "فقط درخواست‌های در انتظار بررسی قابل تصمیم‌گیری هستند.")
            return HttpResponseRedirect(reverse(self.success_url_name))
        obj.status = obj.Status.APPROVED if decision == "approve" else obj.Status.REJECTED
        obj.reviewed_by = request.user
        obj.reviewed_at = timezone.now()
        obj.save(update_fields=["status", "reviewed_by", "reviewed_at", "updated_at"])
        messages.success(request, "درخواست تأیید شد." if decision == "approve" else "درخواست رد شد.")
        return HttpResponseRedirect(reverse(self.success_url_name))


class LeaveReviewView(WorkforceReviewView):
    model = LeaveRequest
    permission_required = "hr.change_leaverequest"
    success_url_name = "hr:leave_list"


class MissionReviewView(WorkforceReviewView):
    model = MissionRequest
    permission_required = "hr.change_missionrequest"
    success_url_name = "hr:mission_list"


class AttendanceReviewView(HRAccessRequiredMixin, View):
    permission_required = "hr.change_attendancerecord"

    def post(self, request, pk):
        record = get_object_or_404(
            scope_queryset(AttendanceRecord.objects.all(), request.user, self.permission_required),
            pk=pk,
        )
        if not request.user.has_perm(self.permission_required, record):
            raise PermissionDenied
        if record.approved_at:
            messages.info(request, "این رکورد قبلاً تأیید شده است.")
        else:
            record.approved_by = request.user
            record.approved_at = timezone.now()
            record.save(update_fields=["approved_by", "approved_at", "updated_at"])
            messages.success(request, "رکورد حضور و غیاب تأیید شد.")
        return HttpResponseRedirect(reverse("hr:attendance_list"))


class MissionCompleteView(HRAccessRequiredMixin, View):
    permission_required = "hr.change_missionrequest"

    def post(self, request, pk):
        from decimal import Decimal, InvalidOperation
        mission = get_object_or_404(
            scope_queryset(MissionRequest.objects.all(), request.user, self.permission_required),
            pk=pk,
        )
        if not request.user.has_perm(self.permission_required, mission):
            raise PermissionDenied
        if mission.status != MissionRequest.Status.APPROVED:
            messages.error(request, "فقط مأموریت تأییدشده قابل بستن است.")
            return HttpResponseRedirect(reverse("hr:mission_list"))
        raw_cost = request.POST.get("actual_cost", "").strip()
        if raw_cost:
            try:
                actual_cost = Decimal(raw_cost)
                if actual_cost < 0:
                    raise InvalidOperation
            except (InvalidOperation, ValueError):
                messages.error(request, "هزینه واقعی معتبر نیست.")
                return HttpResponseRedirect(reverse("hr:mission_list"))
            mission.actual_cost = actual_cost
        mission.status = MissionRequest.Status.COMPLETED
        mission.reviewed_by = mission.reviewed_by or request.user
        mission.reviewed_at = mission.reviewed_at or timezone.now()
        mission.save(update_fields=["status", "actual_cost", "reviewed_by", "reviewed_at", "updated_at"])
        messages.success(request, "مأموریت بسته شد و هزینه واقعی ثبت شد.")
        return HttpResponseRedirect(reverse("hr:mission_list"))
