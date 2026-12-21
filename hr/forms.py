from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from parties.models import (
    Party,
    PersonProfile,
    ContactPoint,
    Address,
)
from organization.models import Organization, Brand, Department, Position

from .models import Employee, Employment, Education, WorkExperience, WorkShift, ShiftAssignment, AttendanceRecord, LeaveRequest, MissionRequest
from access.scoping import scope_queryset, scope_selection_error


PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def apply_form_control_style(form):
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, forms.CheckboxInput):
            widget.attrs["class"] = (
                "h-4 w-4 rounded border-slate-300 text-amber-700 "
                "focus:ring-amber-600"
            )
        else:
            widget.attrs["class"] = (
                "w-full rounded-lg border border-slate-300 bg-white "
                "px-3 py-2.5 text-sm text-slate-800 "
                "focus:border-amber-600 focus:outline-none focus:ring-2 focus:ring-amber-100"
            )


class EmployeeForm(forms.ModelForm):
    # Contact information is stored as Party ContactPoint records, not in login fields.
    existing_person = forms.ModelChoiceField(
        queryset=PersonProfile.objects.none(),
        required=False,
        label="انتخاب پرونده هویتی موجود",
        help_text="اگر این شخص قبلاً در سامانه ثبت شده، انتخابش کنید؛ در غیر این صورت اطلاعات شخص جدید را وارد کنید.",
    )
    first_name = forms.CharField(max_length=100, required=False, label="نام")
    last_name = forms.CharField(max_length=100, required=False, label="نام خانوادگی")
    national_id = forms.CharField(max_length=10, required=False, label="کد ملی")
    birth_date = forms.DateField(
        required=False,
        label="تاریخ تولد",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    mobile = forms.CharField(max_length=30, required=False, label="شماره موبایل تماس", help_text="برای ثبت راه تماس؛ حساب ورود به سامانه ایجاد یا تغییر نمی‌کند. خالی گذاشتن در ویرایش، اطلاعات قبلی را تغییر نمی‌دهد.")
    phone = forms.CharField(max_length=30, required=False, label="تلفن ثابت", help_text="خالی گذاشتن در ویرایش، اطلاعات قبلی را تغییر نمی‌دهد.")
    email = forms.EmailField(required=False, label="ایمیل تماس", help_text="این ایمیل در پرونده شخص ذخیره می‌شود، نه به‌عنوان نام کاربری ورود. خالی گذاشتن در ویرایش، اطلاعات قبلی را تغییر نمی‌دهد.")
    province = forms.CharField(max_length=100, required=False, label="استان")
    city = forms.CharField(max_length=100, required=False, label="شهر")
    postal_code = forms.CharField(max_length=20, required=False, label="کد پستی")
    address_text = forms.CharField(
        required=False,
        label="نشانی کامل",
        help_text="خالی گذاشتن در ویرایش، نشانی قبلی را تغییر نمی‌دهد.",
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    class Meta:
        model = Employee
        fields = ["employee_code", "is_active", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}
        labels = {"is_active": "وضعیت پرونده پرسنلی", "notes": "توضیحات پرونده"}
        help_texts = {
            "employee_code": "کد پرسنلی باید یکتا باشد.",
            "is_active": "این وضعیت مربوط به پرونده پرسنلی است؛ وضعیت هر دوره همکاری جداگانه مدیریت می‌شود.",
        }

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)

        existing_people = PersonProfile.objects.select_related("party").filter(
            employee__isnull=True, party__status=Party.Status.ACTIVE
        )
        if self.user and self.user.is_authenticated and not self.user.is_superuser:
            existing_people = scope_queryset(existing_people, self.user, "hr.add_employee")
        self.fields["existing_person"].queryset = existing_people.order_by("first_name", "last_name")
        self.fields["existing_person"].label_from_instance = (
            lambda person: f"{person.first_name} {person.last_name} — {person.party.display_name}"
        )

        if self.instance and self.instance.pk:
            person = self.instance.person
            self.fields.pop("existing_person")
            self.initial.update({
                "first_name": person.first_name,
                "last_name": person.last_name,
                "national_id": person.national_id,
                "birth_date": person.birth_date,
            })
            contacts = list(person.party.contact_points.filter(is_active=True))
            for kind, field_name in (("mobile", "mobile"), ("phone", "phone"), ("email", "email")):
                match = next((c for c in contacts if c.contact_type == kind and c.is_primary), None)
                if not match:
                    match = next((c for c in contacts if c.contact_type == kind), None)
                if match:
                    self.initial[field_name] = match.value
            address = person.party.addresses.filter(is_primary=True, is_active=True).first()
            if address:
                self.initial.update({
                    "province": address.province,
                    "city": address.city,
                    "postal_code": address.postal_code,
                    "address_text": address.address,
                })
            elif person.user_id:
                # Display existing account contacts as a fallback; never alter login credentials here.
                self.initial.setdefault("email", person.user.email)
                self.initial.setdefault("mobile", person.user.mobile_number or "")
            if self.user and self.user.is_authenticated and not (
                self.user.is_superuser or self.user.has_perm("parties.change_personprofile")
            ):
                for field_name in (
                    "first_name", "last_name", "national_id", "birth_date",
                    "mobile", "phone", "email", "province", "city", "postal_code", "address_text",
                ):
                    self.fields[field_name].disabled = True
                    self.fields[field_name].help_text = "اطلاعات هویتی و تماس فقط توسط نقش مجاز پرونده شخص قابل تغییر است."
        apply_form_control_style(self)

    def clean_national_id(self):
        value = (self.cleaned_data.get("national_id") or "").translate(PERSIAN_DIGITS).strip()
        if value and (len(value) != 10 or not value.isdigit()):
            raise ValidationError("کد ملی باید دقیقاً ۱۰ رقم باشد.")
        current_person_id = self.instance.person_id if self.instance and self.instance.pk else None
        if not current_person_id and self.cleaned_data.get("existing_person"):
            current_person_id = self.cleaned_data["existing_person"].pk
        if value and PersonProfile.objects.filter(national_id=value).exclude(pk=current_person_id).exists():
            raise ValidationError("این کد ملی قبلاً در پرونده شخص دیگری ثبت شده است.")
        return value

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("existing_person"):
            if not cleaned.get("first_name"):
                self.add_error("first_name", "نام را وارد کنید.")
            if not cleaned.get("last_name"):
                self.add_error("last_name", "نام خانوادگی را وارد کنید.")
        if (
            self.instance and self.instance.pk and self.instance.is_active
            and cleaned.get("is_active") is False
            and Employment.objects.filter(
                employee=self.instance,
                is_active=True,
                status=Employment.Status.ACTIVE,
            ).exists()
        ):
            self.add_error("is_active", "ابتدا دوره همکاری فعال را پایان دهید یا بایگانی کنید؛ سپس پرونده را غیرفعال کنید.")
        return cleaned

    def _save_contact(self, party, contact_type, value):
        value = (value or "").strip()
        if not value:
            # Blank means "no change"; this form is also used when attaching an existing person.
            return
        contacts = party.contact_points.filter(contact_type=contact_type)
        contact = contacts.filter(is_active=True, is_primary=True).first()
        if not contact:
            contact = contacts.filter(is_active=True).first()
        if not contact:
            contact = contacts.order_by("id").first()

        if contact:
            if contact.value != value:
                contact.is_verified = False
            contact.value = value
            contact.is_primary = True
            contact.is_active = True
            contact.save(update_fields=["value", "is_primary", "is_active", "is_verified"])
            contacts.exclude(pk=contact.pk).filter(is_primary=True).update(is_primary=False)
        else:
            ContactPoint.objects.create(
                party=party,
                contact_type=contact_type,
                value=value,
                is_primary=True,
                is_active=True,
            )

    def save(self, commit=True):
        employee = super().save(commit=False)
        if not commit:
            return employee

        with transaction.atomic():
            if self.instance and self.instance.pk:
                person = employee.person
                person.first_name = self.cleaned_data["first_name"].strip()
                person.last_name = self.cleaned_data["last_name"].strip()
                person.national_id = self.cleaned_data.get("national_id", "")
                person.birth_date = self.cleaned_data.get("birth_date")
                person.save()
                person.party.display_name = f"{person.first_name} {person.last_name}".strip()
                person.party.save(update_fields=["display_name", "updated_at"])
            else:
                person = self.cleaned_data.get("existing_person")
                if person:
                    # If the user supplied identity details, update the selected unassigned profile.
                    person.first_name = (self.cleaned_data.get("first_name") or person.first_name).strip()
                    person.last_name = (self.cleaned_data.get("last_name") or person.last_name).strip()
                    person.national_id = self.cleaned_data.get("national_id") or person.national_id
                    person.birth_date = self.cleaned_data.get("birth_date") or person.birth_date
                    person.save()
                    person.party.display_name = f"{person.first_name} {person.last_name}".strip()
                    person.party.save(update_fields=["display_name", "updated_at"])
                else:
                    first_name = self.cleaned_data["first_name"].strip()
                    last_name = self.cleaned_data["last_name"].strip()
                    party = Party.objects.create(
                        party_type=Party.PartyType.PERSON,
                        display_name=f"{first_name} {last_name}",
                        status=Party.Status.ACTIVE,
                        created_by=self.user if getattr(self.user, "is_authenticated", False) else None,
                    )
                    person = PersonProfile.objects.create(
                        party=party,
                        first_name=first_name,
                        last_name=last_name,
                        national_id=self.cleaned_data.get("national_id", ""),
                        birth_date=self.cleaned_data.get("birth_date"),
                    )
                employee.person = person

            if not employee.pk and self.user and getattr(self.user, "is_authenticated", False):
                employee.created_by = self.user
            employee.save()
            self.save_m2m()

            party = employee.person.party
            self._save_contact(party, ContactPoint.ContactType.MOBILE, self.cleaned_data.get("mobile"))
            self._save_contact(party, ContactPoint.ContactType.PHONE, self.cleaned_data.get("phone"))
            self._save_contact(party, ContactPoint.ContactType.EMAIL, self.cleaned_data.get("email"))

            address_text = (self.cleaned_data.get("address_text") or "").strip()
            if address_text:
                primary_addresses = party.addresses.filter(is_primary=True)
                address = primary_addresses.filter(is_active=True).first()
                if not address:
                    address = primary_addresses.order_by("id").first()
                if not address:
                    address = Address(party=party, address_type=Address.AddressType.HOME)
                address.address_type = Address.AddressType.HOME
                address.province = self.cleaned_data.get("province", "").strip()
                address.city = self.cleaned_data.get("city", "").strip()
                address.postal_code = self.cleaned_data.get("postal_code", "").strip()
                address.address = address_text
                address.is_primary = True
                address.is_active = True
                address.save()
                party.addresses.filter(is_primary=True).exclude(pk=address.pk).update(is_primary=False)

        return employee


class EmploymentForm(forms.ModelForm):
    class Meta:
        model = Employment
        fields = [
            "employee", "organization", "brand", "department", "position", "manager",
            "employment_type", "work_mode", "compensation_type", "status",
            "start_date", "end_date", "is_primary", "notes",
        ]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }
        labels = {"is_primary": "همکاری اصلی", "notes": "توضیحات"}

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        employees = Employee.objects.select_related("person").all()
        if self.user and self.user.is_authenticated and not self.user.is_superuser:
            employee_permission = "hr.change_employment" if self.instance and self.instance.pk else "hr.add_employment"
            employees = scope_queryset(employees, self.user, employee_permission)
        self.fields["employee"].queryset = employees.order_by("employee_code")
        self.fields["employee"].label_from_instance = lambda e: (
            f"{e.employee_code} — {e.person.first_name} {e.person.last_name}"
            + (" (پرونده غیرفعال)" if not e.is_active else "")
        )

        organization_qs = Organization.objects.all()
        brand_qs = Brand.objects.select_related("organization").all()
        department_qs = Department.objects.select_related("organization", "brand").all()
        position_qs = Position.objects.select_related("organization").all()
        manager_qs = Employment.objects.filter(is_active=True, status=Employment.Status.ACTIVE, employee__is_active=True)
        if self.user and self.user.is_authenticated and not self.user.is_superuser:
            scope_permission = "hr.change_employment" if self.instance and self.instance.pk else "hr.add_employment"
            organization_qs = scope_queryset(organization_qs, self.user, scope_permission)
            brand_qs = scope_queryset(brand_qs, self.user, scope_permission)
            department_qs = scope_queryset(department_qs, self.user, scope_permission)
            allowed_org_ids = organization_qs.values_list("pk", flat=True)
            position_qs = position_qs.filter(organization_id__in=allowed_org_ids)
            manager_qs = scope_queryset(manager_qs, self.user, scope_permission)

        if self.instance and self.instance.pk:
            organization_qs = organization_qs.filter(Q(is_active=True) | Q(pk=self.instance.organization_id))
            if self.instance.brand_id:
                brand_qs = brand_qs.filter(Q(is_active=True) | Q(pk=self.instance.brand_id))
            else:
                brand_qs = brand_qs.filter(is_active=True)
            if self.instance.department_id:
                department_qs = department_qs.filter(Q(is_active=True) | Q(pk=self.instance.department_id))
            else:
                department_qs = department_qs.filter(is_active=True)
            position_qs = position_qs.filter(Q(is_active=True) | Q(pk=self.instance.position_id))
            if self.instance.manager_id:
                existing_manager = Employment.objects.filter(pk=self.instance.manager_id)
                if self.user and self.user.is_authenticated and not self.user.is_superuser:
                    existing_manager = scope_queryset(existing_manager, self.user, scope_permission)
                manager_qs = manager_qs | existing_manager
        else:
            organization_qs = organization_qs.filter(is_active=True)
            brand_qs = brand_qs.filter(is_active=True)
            department_qs = department_qs.filter(is_active=True)
            position_qs = position_qs.filter(is_active=True)

        self.fields["organization"].queryset = organization_qs.order_by("name")
        self.fields["brand"].queryset = brand_qs.order_by("name")
        self.fields["department"].queryset = department_qs.order_by("name")
        self.fields["position"].queryset = position_qs.order_by("title")
        self.fields["manager"].queryset = manager_qs.select_related(
            "employee", "employee__person", "position"
        ).order_by("employee__employee_code")
        self.fields["brand"].required = False
        self.fields["department"].required = False
        self.fields["manager"].required = False
        self.fields["end_date"].required = False
        self.fields["brand"].empty_label = "بدون برند"
        self.fields["department"].empty_label = "بدون واحد سازمانی"
        self.fields["manager"].empty_label = "بدون مدیر مستقیم"

        organization_id = self.data.get("organization") if self.is_bound else (
            self.instance.organization_id if self.instance and self.instance.pk else None
        )
        if organization_id:
            self.fields["brand"].queryset = self.fields["brand"].queryset.filter(organization_id=organization_id)
            self.fields["department"].queryset = self.fields["department"].queryset.filter(organization_id=organization_id)
            self.fields["position"].queryset = self.fields["position"].queryset.filter(organization_id=organization_id)
            self.fields["manager"].queryset = self.fields["manager"].queryset.filter(organization_id=organization_id)
        if self.instance and self.instance.pk:
            self.fields["manager"].queryset = self.fields["manager"].queryset.exclude(pk=self.instance.pk)
        apply_form_control_style(self)

    def clean(self):
        cleaned = super().clean()
        employee = cleaned.get("employee")
        organization = cleaned.get("organization")
        brand = cleaned.get("brand")
        department = cleaned.get("department")
        position = cleaned.get("position")
        manager = cleaned.get("manager")
        if self.user and self.user.is_authenticated:
            permission = "hr.change_employment" if self.instance and self.instance.pk else "hr.add_employment"
            scope_error = scope_selection_error(self.user, permission, organization, brand, department, allow_department=True)
            if scope_error:
                self.add_error(scope_error[0], scope_error[1])
        if employee and not employee.is_active and not (self.instance and self.instance.pk):
            self.add_error("employee", "برای ثبت دوره جدید ابتدا پرونده پرسنلی را فعال کنید.")
        if employee and not employee.is_active and cleaned.get("status") == Employment.Status.ACTIVE:
            self.add_error("status", "برای فعال‌کردن دوره همکاری، ابتدا پرونده پرسنلی را فعال کنید.")
        if organization:
            if brand and brand.organization_id != organization.pk:
                self.add_error("brand", "برند انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست.")
            if department and department.organization_id != organization.pk:
                self.add_error("department", "واحد انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست.")
            if position and position.organization_id != organization.pk:
                self.add_error("position", "سمت انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست.")
            if manager and manager.organization_id != organization.pk:
                self.add_error("manager", "مدیر مستقیم باید متعلق به همین سازمان باشد.")
        if department and department.brand_id:
            if brand and department.brand_id != brand.pk:
                self.add_error("department", "واحد انتخاب‌شده متعلق به برند انتخاب‌شده نیست.")
            elif not brand:
                cleaned["brand"] = department.brand
        if manager and employee and manager.employee_id == employee.pk:
            self.add_error("manager", "کارمند نمی‌تواند مدیر مستقیم خودش باشد.")
        if employee and cleaned.get("is_primary") and cleaned.get("is_active") and cleaned.get("status") == Employment.Status.ACTIVE:
            qs = Employment.objects.filter(employee=employee, is_primary=True, is_active=True, status=Employment.Status.ACTIVE)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("is_primary", "این کارمند از قبل یک همکاری اصلی فعال دارد.")
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        if not commit:
            return instance
        with transaction.atomic():
            # Lock the employee row and re-run model validation to avoid two
            # simultaneous requests creating two active primary employments.
            Employee.objects.select_for_update().get(pk=instance.employee_id)
            instance.full_clean()
            instance.save()
            self.save_m2m()
        return instance


class EmployeeBoundFormMixin:
    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        employees = Employee.objects.select_related("person").all()
        if self.user and self.user.is_authenticated and not self.user.is_superuser:
            model_name = self._meta.model._meta.model_name
            action = "change" if self.instance and self.instance.pk else "add"
            employees = scope_queryset(employees, self.user, f"hr.{action}_{model_name}")
        self.fields["employee"].queryset = employees.order_by("employee_code")
        self.fields["employee"].label_from_instance = lambda e: (
            f"{e.employee_code} — {e.person.first_name} {e.person.last_name}"
            + (" (پرونده غیرفعال)" if not e.is_active else "")
        )
        apply_form_control_style(self)

    def clean(self):
        cleaned = super().clean()
        employee = cleaned.get("employee")
        if employee and not employee.is_active and not (self.instance and self.instance.pk):
            self.add_error("employee", "برای ثبت سابقه جدید ابتدا پرونده پرسنلی را فعال کنید.")
        return cleaned


class EducationForm(EmployeeBoundFormMixin, forms.ModelForm):
    class Meta:
        model = Education
        fields = ["employee", "degree", "field_of_study", "institution", "graduation_year", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 3})}


class WorkExperienceForm(EmployeeBoundFormMixin, forms.ModelForm):
    class Meta:
        model = WorkExperience
        fields = ["employee", "company_name", "job_title", "start_date", "end_date", "description"]
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "end_date": forms.DateInput(attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def clean(self):
        cleaned = super().clean()
        start_date = cleaned.get("start_date")
        end_date = cleaned.get("end_date")
        if start_date and end_date and end_date < start_date:
            self.add_error("end_date", "تاریخ پایان نمی‌تواند قبل از تاریخ شروع باشد.")
        return cleaned


class WorkShiftForm(forms.ModelForm):
    class Meta:
        model = WorkShift
        fields = ["organization", "brand", "department", "name", "start_time", "end_time", "break_minutes", "grace_minutes", "is_active"]
        widgets = {"start_time": forms.TimeInput(attrs={"type": "time"}), "end_time": forms.TimeInput(attrs={"type": "time"})}

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        if self.user:
            permission = "hr.add_workshift" if not self.instance.pk else "hr.change_workshift"
            self.fields["organization"].queryset = scope_queryset(Organization.objects.filter(is_active=True), self.user, permission)
            self.fields["brand"].queryset = scope_queryset(Brand.objects.filter(is_active=True), self.user, permission)
            self.fields["department"].queryset = scope_queryset(Department.objects.filter(is_active=True), self.user, permission)
        apply_form_control_style(self)

    def clean(self):
        cleaned = super().clean()
        if self.user and self.user.is_authenticated:
            permission = "hr.change_workshift" if self.instance.pk else "hr.add_workshift"
            scope_error = scope_selection_error(self.user, permission, cleaned.get("organization"), cleaned.get("brand"), cleaned.get("department"), allow_department=True)
            if scope_error:
                self.add_error(scope_error[0], scope_error[1])
        return cleaned


class ShiftAssignmentForm(forms.ModelForm):
    class Meta:
        model = ShiftAssignment
        fields = ["employment", "shift", "weekday", "effective_from", "effective_until", "is_active"]
        widgets = {"effective_from": forms.DateInput(attrs={"type": "date"}), "effective_until": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        if self.user:
            permission = "hr.add_shiftassignment" if not self.instance.pk else "hr.change_shiftassignment"
            self.fields["employment"].queryset = scope_queryset(Employment.objects.filter(is_active=True, status=Employment.Status.ACTIVE).select_related("employee__person", "organization", "brand", "department"), self.user, permission)
            self.fields["shift"].queryset = scope_queryset(WorkShift.objects.filter(is_active=True), self.user, permission)
        self.fields["employment"].label_from_instance = lambda obj: f"{obj.employee.person.first_name} {obj.employee.person.last_name} — {obj.position}"
        apply_form_control_style(self)


class AttendanceRecordForm(forms.ModelForm):
    class Meta:
        model = AttendanceRecord
        fields = ["employment", "work_date", "check_in", "check_out", "status", "notes"]
        widgets = {"work_date": forms.DateInput(attrs={"type": "date"}), "check_in": forms.TimeInput(attrs={"type": "time"}), "check_out": forms.TimeInput(attrs={"type": "time"}), "notes": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        if self.user:
            permission = "hr.add_attendancerecord" if not self.instance.pk else "hr.change_attendancerecord"
            self.fields["employment"].queryset = scope_queryset(Employment.objects.filter(is_active=True), self.user, permission).select_related("employee__person", "position")
        self.fields["employment"].label_from_instance = lambda obj: f"{obj.employee.person.first_name} {obj.employee.person.last_name} — {obj.position}"
        apply_form_control_style(self)


class LeaveRequestForm(forms.ModelForm):
    class Meta:
        model = LeaveRequest
        fields = ["employment", "leave_type", "start_date", "end_date", "start_time", "end_time", "reason"]
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"}), "end_date": forms.DateInput(attrs={"type": "date"}), "start_time": forms.TimeInput(attrs={"type": "time"}), "end_time": forms.TimeInput(attrs={"type": "time"}), "reason": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        if self.user:
            self.fields["employment"].queryset = scope_queryset(Employment.objects.filter(is_active=True, status=Employment.Status.ACTIVE), self.user, "hr.add_leaverequest").select_related("employee__person", "position")
        self.fields["employment"].label_from_instance = lambda obj: f"{obj.employee.person.first_name} {obj.employee.person.last_name} — {obj.position}"
        apply_form_control_style(self)


class MissionRequestForm(forms.ModelForm):
    class Meta:
        model = MissionRequest
        fields = ["employment", "start_date", "end_date", "destination", "purpose", "estimated_cost", "currency"]
        widgets = {"start_date": forms.DateInput(attrs={"type": "date"}), "end_date": forms.DateInput(attrs={"type": "date"}), "purpose": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        self.user = kwargs.pop("user", None)
        super().__init__(*args, **kwargs)
        if self.user:
            self.fields["employment"].queryset = scope_queryset(Employment.objects.filter(is_active=True, status=Employment.Status.ACTIVE), self.user, "hr.add_missionrequest").select_related("employee__person", "position")
        self.fields["employment"].label_from_instance = lambda obj: f"{obj.employee.person.first_name} {obj.employee.person.last_name} — {obj.position}"
        apply_form_control_style(self)
