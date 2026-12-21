
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ObjectDoesNotExist
from django.db import transaction
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.forms import HiddenInput
from django.views import View
from django.views.generic import (
    ListView,
    DetailView,
    CreateView,
    UpdateView,
    DeleteView,
    FormView,
)

from access.scoping import active_permission_assignments, has_permission_in_any_scope, has_global_permission, scope_queryset
from access.models import Role

from .models import (
    Party,
    PersonProfile,
    CompanyProfile,
    PartyRole,
    ContactPoint,
    Address,
    PartyRelationship,
)

from .forms import (
    PartyForm,
    PartyRegistrationForm,
    PersonProfileForm,
    CompanyProfileForm,
    PartyRoleForm,
    ContactPointForm,
    AddressForm,
    PartyRelationshipForm,
    PersonAccountCreateForm,
)


# =========================================================
# Base Permission Mixin
# =========================================================

class PartyPermissionMixin(LoginRequiredMixin, PermissionRequiredMixin):
    login_url = "account:login"
    raise_exception = True

    def has_permission(self):
        return has_permission_in_any_scope(self.request.user, self.get_permission_required())

    def get_queryset(self):
        queryset = super().get_queryset()
        if queryset.model._meta.label_lower == "parties.party":
            queryset = scope_queryset(queryset, self.request.user, self.get_permission_required())
        return queryset


def party_private_data_visible(user, party):
    """Do not expose shared contact/address data across unrelated brand scopes."""
    if user.is_superuser or user.has_perm("parties.view_party"):
        return True
    assignments = active_permission_assignments(user, "parties.view_party")
    if any(item.role.scope == Role.Scope.GLOBAL for item in assignments):
        return True
    organization_ids = {item.organization_id for item in assignments if item.role.scope == Role.Scope.ORGANIZATION and item.organization_id}
    brand_ids = {item.brand_id for item in assignments if item.role.scope == Role.Scope.BRAND and item.brand_id}
    department_ids = {item.department_id for item in assignments if item.role.scope == Role.Scope.DEPARTMENT and item.department_id}
    roles = list(party.roles.filter(is_active=True).values("organization_id", "brand_id"))
    if roles:
        for role in roles:
            if role["organization_id"] in organization_ids:
                continue
            if role["brand_id"] in brand_ids:
                continue
            return False
    employments = []
    try:
        employments = list(party.person_profile.employee.employments.filter(is_active=True).values("organization_id", "brand_id", "department_id"))
    except ObjectDoesNotExist:
        pass
    if employments:
        for employment in employments:
            if employment["organization_id"] in organization_ids:
                continue
            if employment["brand_id"] and employment["brand_id"] in brand_ids:
                continue
            if employment["department_id"] and employment["department_id"] in department_ids:
                continue
            return False
    return bool(roles or employments)


# =========================================================
# Party Child Mixin
# =========================================================

class PartyChildMixin:
    """
    مدیریت رکوردهایی که به یک Party مشخص وابسته‌اند.
    """

    party_url_kwarg = "party_pk"

    def get_party(self):
        if not hasattr(self, "_party"):
            visible_parties = scope_queryset(
                Party.objects.all(), self.request.user, "parties.view_party"
            )
            self._party = get_object_or_404(
                visible_parties,
                pk=self.kwargs.get(self.party_url_kwarg),
            )
            if getattr(self, "model", None) in (ContactPoint, Address, PartyRelationship) and not party_private_data_visible(self.request.user, self._party):
                raise PermissionDenied

        return self._party

    def get_queryset(self):
        queryset = super().get_queryset().filter(party=self.get_party())
        if queryset.model._meta.label_lower in {"parties.partyrole", "parties.partyrelationship"}:
            queryset = scope_queryset(queryset, self.request.user, self.get_permission_required())
        return queryset

    def get_form(self, form_class=None):
        form = super().get_form(form_class)

        if "party" in form.fields:
            field = form.fields["party"]
            field.queryset = Party.objects.filter(
                pk=self.get_party().pk
            )
            field.required = False
            field.initial = self.get_party()
            field.widget = HiddenInput()

        return form

    def form_valid(self, form):
        if hasattr(form, "instance") and hasattr(form.instance, "party"):
            form.instance.party = self.get_party()

        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["party"] = self.get_party()
        return context


class PartyChildCreateMixin(PartyChildMixin):

    def form_valid(self, form):
        response = super().form_valid(form)

        messages.success(
            self.request,
            "اطلاعات با موفقیت ثبت شد.",
        )

        return response

    def get_success_url(self):
        return reverse(
            "parties:party_detail",
            kwargs={"pk": self.get_party().pk},
        )


class PartyChildUpdateMixin(PartyChildMixin):

    def form_valid(self, form):
        response = super().form_valid(form)

        messages.success(
            self.request,
            "اطلاعات با موفقیت ویرایش شد.",
        )

        return response

    def get_success_url(self):
        return reverse(
            "parties:party_detail",
            kwargs={"pk": self.get_party().pk},
        )


class PartyChildDeleteMixin(PartyChildMixin):

    def form_valid(self, form):
        # All child records expose is_active; preserve the row and its history.
        self.object.is_active = False
        self.object.save(update_fields=["is_active"])

        messages.success(
            self.request,
            "مورد انتخاب‌شده غیرفعال شد و سوابق آن حفظ شد.",
        )

        return redirect(self.get_success_url())

    def get_success_url(self):
        return reverse(
            "parties:party_detail",
            kwargs={"pk": self.get_party().pk},
        )


# =========================================================
# Profile Party Mixin
# =========================================================

class ProfilePartyMixin:
    """Attach profile forms only to a party visible within the user's scope."""

    def dispatch(self, request, *args, **kwargs):
        visible_parties = scope_queryset(Party.objects.all(), request.user, "parties.view_party")
        self.party = get_object_or_404(visible_parties, pk=kwargs.get("party_pk"), party_type=Party.PartyType.PERSON if self.model is PersonProfile else Party.PartyType.COMPANY)
        if not party_private_data_visible(request.user, self.party):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_form(self, form_class=None):
        form = super().get_form(form_class)

        if "party" in form.fields:
            field = form.fields["party"]
            field.queryset = Party.objects.filter(
                pk=self.party.pk
            )
            field.required = False
            field.initial = self.party
            field.widget = HiddenInput()

        return form

    def form_valid(self, form):
        form.instance.party = self.party
        return super().form_valid(form)


# =========================================================
# Party List
# =========================================================

class PartyListView(PartyPermissionMixin, ListView):

    model = Party
    template_name = "parties/party_list.html"
    context_object_name = "parties"
    permission_required = "parties.view_party"
    paginate_by = 20

    def get_queryset(self):

        queryset = scope_queryset(
            Party.objects.all(), self.request.user, self.permission_required
        ).annotate(
            roles_count=Count("roles", distinct=True),
            contacts_count=Count(
                "contact_points",
                filter=Q(contact_points__is_active=True),
                distinct=True,
            ),
        ).order_by("display_name")

        query = self.request.GET.get("q", "").strip()
        party_type = self.request.GET.get(
            "party_type", ""
        ).strip()
        status = self.request.GET.get("status", "").strip()

        if query:
            queryset = queryset.filter(
                Q(display_name__icontains=query)
                | Q(person_profile__first_name__icontains=query)
                | Q(person_profile__last_name__icontains=query)
                | Q(person_profile__national_id__icontains=query)
                | Q(company_profile__legal_name__icontains=query)
                | Q(company_profile__national_id__icontains=query)
                | Q(company_profile__registration_number__icontains=query)
                | Q(contact_points__value__icontains=query)
            ).distinct()

        if party_type:
            queryset = queryset.filter(
                party_type=party_type
            )

        if status:
            queryset = queryset.filter(
                status=status
            )

        return queryset

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)

        context["search_query"] = self.request.GET.get("q", "")
        context["selected_party_type"] = self.request.GET.get(
            "party_type", ""
        )
        context["selected_status"] = self.request.GET.get(
            "status", ""
        )

        visible_parties = scope_queryset(Party.objects.all(), self.request.user, "parties.view_party")
        context["total_count"] = visible_parties.count()
        context["can_add_party"] = has_permission_in_any_scope(self.request.user, "parties.add_party")
        context["can_change_party"] = has_permission_in_any_scope(self.request.user, "parties.change_party")

        context["person_count"] = visible_parties.filter(
            party_type=Party.PartyType.PERSON
        ).count()

        context["company_count"] = Party.objects.filter(
            party_type=Party.PartyType.COMPANY
        ).count()

        context["active_count"] = visible_parties.filter(status=Party.Status.ACTIVE).count()

        return context


# =========================================================
# Party Detail
# =========================================================

class PartyDetailView(PartyPermissionMixin, DetailView):

    model = Party
    template_name = "parties/party_detail.html"
    context_object_name = "party"
    permission_required = "parties.view_party"

    def get_queryset(self):

        return scope_queryset(
            Party.objects.select_related(
                "person_profile",
                "person_profile__user",
                "company_profile",
                "created_by",
            ),
            self.request.user,
            self.permission_required,
        )

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)
        party = self.object

        context["roles"] = scope_queryset(
            party.roles.select_related("organization", "brand"),
            self.request.user,
            "parties.view_party",
        ).order_by("-is_active", "-created_at")

        private_visible = party_private_data_visible(self.request.user, party)
        context["private_party_data_visible"] = private_visible
        context["contact_points"] = party.contact_points.order_by("-is_active", "-is_primary", "contact_type") if private_visible else []
        context["addresses"] = party.addresses.order_by("-is_active", "-is_primary", "address_type") if private_visible else []
        visible_related_parties = scope_queryset(Party.objects.all(), self.request.user, "parties.view_party")
        context["relationships"] = party.relationships.filter(related_party__in=visible_related_parties).select_related("related_party", "organization", "brand").order_by("-is_active", "-created_at") if private_visible else []

        can_view_person_profile = private_visible and has_permission_in_any_scope(self.request.user, "parties.view_personprofile")
        can_view_company_profile = private_visible and has_permission_in_any_scope(self.request.user, "parties.view_companyprofile")
        context["person_profile"] = getattr(party, "person_profile", None) if can_view_person_profile else None
        context["company_profile"] = getattr(party, "company_profile", None) if can_view_company_profile else None
        can_view_contacts = private_visible and has_permission_in_any_scope(self.request.user, "parties.view_contactpoint")
        can_view_addresses = private_visible and has_permission_in_any_scope(self.request.user, "parties.view_address")
        can_view_relationships = private_visible and has_permission_in_any_scope(self.request.user, "parties.view_partyrelationship")
        context["contact_points"] = context["contact_points"] if can_view_contacts else []
        context["addresses"] = context["addresses"] if can_view_addresses else []
        if not can_view_relationships:
            context["relationships"] = []
        context["can_view_contact_points"] = can_view_contacts
        context["can_view_addresses"] = can_view_addresses
        context["can_view_relationships"] = can_view_relationships
        context["active_contact_count"] = party.contact_points.filter(is_active=True).count() if can_view_contacts else 0
        context["active_role_count"] = context["roles"].filter(is_active=True).count()
        context["active_relationship_count"] = party.relationships.filter(is_active=True).count() if can_view_relationships else 0
        context["can_view_personal_identifiers"] = private_visible
        context["has_profile"] = bool(context["person_profile"] or context["company_profile"])

        user = self.request.user
        context["can_create_account"] = bool(
            context["person_profile"]
            and private_visible
            and not context["person_profile"].user_id
            and has_permission_in_any_scope(user, "parties.view_personprofile")
            and user.has_perm("account.add_user")
            and user.has_perm("access.add_userrole")
        )
        permission_names = (
            "change_party", "delete_party",
            "add_personprofile", "change_personprofile",
            "add_companyprofile", "change_companyprofile",
            "add_partyrole", "change_partyrole", "delete_partyrole",
            "add_contactpoint", "change_contactpoint", "delete_contactpoint",
            "add_address", "change_address", "delete_address",
            "add_partyrelationship", "change_partyrelationship", "delete_partyrelationship",
        )
        for permission_name in permission_names:
            allowed = has_permission_in_any_scope(user, f"parties.{permission_name}")
            if permission_name in {
                "change_party", "delete_party", "add_personprofile", "change_personprofile",
                "add_companyprofile", "change_companyprofile", "add_contactpoint", "change_contactpoint",
                "delete_contactpoint", "add_address", "change_address", "delete_address",
                "add_partyrelationship", "change_partyrelationship", "delete_partyrelationship",
            } and not private_visible:
                allowed = False
            context[f"can_{permission_name}"] = allowed

        return context


class PersonAccountCreateView(LoginRequiredMixin, View):
    """Create a login account from an existing person profile and assign its first scoped role."""
    login_url = "account:login"

    def dispatch(self, request, *args, **kwargs):
        if (
            not request.user.is_active
            or not has_global_permission(request.user, "account.add_user")
            or not has_global_permission(request.user, "access.add_userrole")
            or not has_permission_in_any_scope(request.user, "parties.view_personprofile")
        ):
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get_person(self, for_update=False):
        people = PersonProfile.objects.select_related("party", "user")
        if for_update:
            people = people.select_for_update()
        visible = scope_queryset(
            people,
            self.request.user,
            "parties.view_personprofile",
        )
        person = get_object_or_404(visible, party_id=self.kwargs["party_pk"])
        if not party_private_data_visible(self.request.user, person.party):
            raise PermissionDenied
        return person

    def get_initial(self, person):
        initial = {}
        email = person.party.contact_points.filter(is_active=True, contact_type="email", is_primary=True).values_list("value", flat=True).first()
        mobile = person.party.contact_points.filter(is_active=True, contact_type="mobile", is_primary=True).values_list("value", flat=True).first()
        if email:
            initial["email"] = email
        if mobile:
            initial["mobile_number"] = mobile
        return initial

    def get(self, request, party_pk):
        person = self.get_person()
        if person.user_id:
            messages.info(request, "برای این پرونده قبلاً حساب کاربری ایجاد شده است.")
            return redirect("parties:party_detail", pk=party_pk)
        form = PersonAccountCreateForm(person=person, initial=self.get_initial(person))
        return render(request, "parties/person_account_form.html", {"form": form, "party": person.party, "person": person})

    def post(self, request, party_pk):
        with transaction.atomic():
            person = self.get_person(for_update=True)
            if person.user_id:
                messages.error(request, "این پرونده از قبل به حساب کاربری متصل است.")
                return redirect("parties:party_detail", pk=party_pk)
            form = PersonAccountCreateForm(request.POST, person=person)
            if form.is_valid():
                user = form.save()
                messages.success(request, f"حساب کاربری {user.email} ایجاد شد و نقش انتخاب‌شده به آن تخصیص یافت.")
                return redirect("parties:party_detail", pk=party_pk)
            return render(request, "parties/person_account_form.html", {"form": form, "party": person.party, "person": person})


# =========================================================
# Party Create
# =========================================================

class PartyCreateView(PartyPermissionMixin, FormView):

    form_class = PartyRegistrationForm
    template_name = "parties/party_form.html"
    permission_required = "parties.add_party"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        self.object = form.save(self.request.user)
        messages.success(
            self.request,
            "پرونده و اطلاعات پایه با موفقیت ثبت شد. در صفحه بعد می‌توانی نقش‌ها و روابط تکمیلی را اضافه کنی.",
        )
        return redirect("parties:party_detail", pk=self.object.pk)


# =========================================================
# Party Update
# =========================================================

class PartyUpdateView(PartyPermissionMixin, UpdateView):

    model = Party
    form_class = PartyForm
    template_name = "parties/party_edit_form.html"
    permission_required = "parties.change_party"

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        if not party_private_data_visible(self.request.user, obj):
            raise PermissionDenied
        return obj

    def form_valid(self, form):

        response = super().form_valid(form)

        messages.success(
            self.request,
            "اطلاعات طرف‌حساب با موفقیت ویرایش شد.",
        )

        return response

    def get_success_url(self):

        return reverse(
            "parties:party_detail",
            kwargs={"pk": self.object.pk},
        )


# =========================================================
# Party Delete
# =========================================================

class PartyDeleteView(PartyPermissionMixin, DeleteView):

    model = Party
    template_name = "parties/party_confirm_delete.html"
    permission_required = "parties.delete_party"
    success_url = reverse_lazy("parties:party_list")

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        if not party_private_data_visible(self.request.user, obj):
            raise PermissionDenied
        return obj

    def form_valid(self, form):
        party_name = self.object.display_name
        self.object.status = Party.Status.INACTIVE
        self.object.save(update_fields=["status", "updated_at"])

        messages.success(
            self.request,
            f"پرونده «{party_name}» غیرفعال شد و اطلاعات آن حفظ شد.",
        )

        return redirect(self.get_success_url())


# =========================================================
# Person Profile Create
# =========================================================

class PersonProfileCreateView(
    PartyPermissionMixin,
    ProfilePartyMixin,
    CreateView,
):

    model = PersonProfile
    form_class = PersonProfileForm
    template_name = "parties/profile_form.html"
    permission_required = "parties.add_personprofile"

    def dispatch(self, request, *args, **kwargs):

        self.party = get_object_or_404(
            scope_queryset(Party.objects.all(), request.user, "parties.view_party"),
            pk=kwargs["party_pk"],
            party_type=Party.PartyType.PERSON,
        )

        if hasattr(self.party, "person_profile"):
            return redirect(
                "parties:person_profile_update",
                party_pk=self.party.pk,
            )

        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):

        response = super().form_valid(form)

        messages.success(
            self.request,
            "پروفایل شخص حقیقی ایجاد شد.",
        )

        return response

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)
        context["party"] = self.party
        context["profile_type"] = "person"

        return context

    def get_success_url(self):

        return reverse(
            "parties:party_detail",
            kwargs={"pk": self.party.pk},
        )


# =========================================================
# Person Profile Update
# =========================================================

class PersonProfileUpdateView(
    PartyPermissionMixin,
    ProfilePartyMixin,
    UpdateView,
):

    model = PersonProfile
    form_class = PersonProfileForm
    template_name = "parties/profile_form.html"
    permission_required = "parties.change_personprofile"
    context_object_name = "profile"

    def get_object(self, queryset=None):

        self.party = get_object_or_404(
            scope_queryset(Party.objects.all(), self.request.user, "parties.view_party"),
            pk=self.kwargs["party_pk"],
            party_type=Party.PartyType.PERSON,
        )

        return get_object_or_404(
            PersonProfile,
            party=self.party,
        )

    def form_valid(self, form):

        response = super().form_valid(form)

        messages.success(
            self.request,
            "پروفایل شخص حقیقی ویرایش شد.",
        )

        return response

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)
        context["party"] = self.party
        context["profile_type"] = "person"

        return context

    def get_success_url(self):

        return reverse(
            "parties:party_detail",
            kwargs={"pk": self.party.pk},
        )


# =========================================================
# Company Profile Create
# =========================================================

class CompanyProfileCreateView(
    PartyPermissionMixin,
    ProfilePartyMixin,
    CreateView,
):

    model = CompanyProfile
    form_class = CompanyProfileForm
    template_name = "parties/profile_form.html"
    permission_required = "parties.add_companyprofile"

    def dispatch(self, request, *args, **kwargs):

        self.party = get_object_or_404(
            scope_queryset(Party.objects.all(), request.user, "parties.view_party"),
            pk=kwargs["party_pk"],
            party_type=Party.PartyType.COMPANY,
        )

        if hasattr(self.party, "company_profile"):
            return redirect(
                "parties:company_profile_update",
                party_pk=self.party.pk,
            )

        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):

        response = super().form_valid(form)

        messages.success(
            self.request,
            "پروفایل شخص حقوقی ایجاد شد.",
        )

        return response

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)
        context["party"] = self.party
        context["profile_type"] = "company"

        return context

    def get_success_url(self):

        return reverse(
            "parties:party_detail",
            kwargs={"pk": self.party.pk},
        )


# =========================================================
# Company Profile Update
# =========================================================

class CompanyProfileUpdateView(
    PartyPermissionMixin,
    ProfilePartyMixin,
    UpdateView,
):

    model = CompanyProfile
    form_class = CompanyProfileForm
    template_name = "parties/profile_form.html"
    permission_required = "parties.change_companyprofile"
    context_object_name = "profile"

    def get_object(self, queryset=None):

        self.party = get_object_or_404(
            scope_queryset(Party.objects.all(), self.request.user, "parties.view_party"),
            pk=self.kwargs["party_pk"],
            party_type=Party.PartyType.COMPANY,
        )

        return get_object_or_404(
            CompanyProfile,
            party=self.party,
        )

    def form_valid(self, form):

        response = super().form_valid(form)

        messages.success(
            self.request,
            "پروفایل شخص حقوقی ویرایش شد.",
        )

        return response

    def get_context_data(self, **kwargs):

        context = super().get_context_data(**kwargs)
        context["party"] = self.party
        context["profile_type"] = "company"

        return context

    def get_success_url(self):

        return reverse(
            "parties:party_detail",
            kwargs={"pk": self.party.pk},
        )


# =========================================================
# Party Roles
# =========================================================

class PartyRoleCreateView(
    PartyPermissionMixin,
    PartyChildCreateMixin,
    CreateView,
):

    model = PartyRole
    form_class = PartyRoleForm
    template_name = "parties/child_form.html"
    permission_required = "parties.add_partyrole"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs


class PartyRoleUpdateView(
    PartyPermissionMixin,
    PartyChildUpdateMixin,
    UpdateView,
):

    model = PartyRole
    form_class = PartyRoleForm
    template_name = "parties/child_form.html"
    permission_required = "parties.change_partyrole"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs


class PartyRoleDeleteView(
    PartyPermissionMixin,
    PartyChildDeleteMixin,
    DeleteView,
):

    model = PartyRole
    template_name = "parties/child_confirm_delete.html"
    permission_required = "parties.delete_partyrole"


# =========================================================
# Contact Points
# =========================================================

class ContactPointCreateView(
    PartyPermissionMixin,
    PartyChildCreateMixin,
    CreateView,
):

    model = ContactPoint
    form_class = ContactPointForm
    template_name = "parties/child_form.html"
    permission_required = "parties.add_contactpoint"


class ContactPointUpdateView(
    PartyPermissionMixin,
    PartyChildUpdateMixin,
    UpdateView,
):

    model = ContactPoint
    form_class = ContactPointForm
    template_name = "parties/child_form.html"
    permission_required = "parties.change_contactpoint"


class ContactPointDeleteView(
    PartyPermissionMixin,
    PartyChildDeleteMixin,
    DeleteView,
):

    model = ContactPoint
    template_name = "parties/child_confirm_delete.html"
    permission_required = "parties.delete_contactpoint"


# =========================================================
# Addresses
# =========================================================

class AddressCreateView(
    PartyPermissionMixin,
    PartyChildCreateMixin,
    CreateView,
):

    model = Address
    form_class = AddressForm
    template_name = "parties/child_form.html"
    permission_required = "parties.add_address"


class AddressUpdateView(
    PartyPermissionMixin,
    PartyChildUpdateMixin,
    UpdateView,
):

    model = Address
    form_class = AddressForm
    template_name = "parties/child_form.html"
    permission_required = "parties.change_address"


class AddressDeleteView(
    PartyPermissionMixin,
    PartyChildDeleteMixin,
    DeleteView,
):

    model = Address
    template_name = "parties/child_confirm_delete.html"
    permission_required = "parties.delete_address"


# =========================================================
# Party Relationships
# =========================================================

class PartyRelationshipCreateView(
    PartyPermissionMixin,
    PartyChildCreateMixin,
    CreateView,
):

    model = PartyRelationship
    form_class = PartyRelationshipForm
    template_name = "parties/child_form.html"
    permission_required = "parties.add_partyrelationship"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs


class PartyRelationshipUpdateView(
    PartyPermissionMixin,
    PartyChildUpdateMixin,
    UpdateView,
):

    model = PartyRelationship
    form_class = PartyRelationshipForm
    template_name = "parties/child_form.html"
    permission_required = "parties.change_partyrelationship"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs


class PartyRelationshipDeleteView(
    PartyPermissionMixin,
    PartyChildDeleteMixin,
    DeleteView,
):

    model = PartyRelationship
    template_name = "parties/child_confirm_delete.html"
    permission_required = "parties.delete_partyrelationship"
