
from django import forms

from .models import (
    Organization,
    Brand,
    Department,
    Position,
)


TAILWIND_INPUT = (
    "w-full rounded-xl border border-slate-200 bg-white "
    "px-4 py-3 text-sm text-slate-700 "
    "focus:border-blue-500 focus:outline-none focus:ring-2 "
    "focus:ring-blue-100"
)

TAILWIND_SELECT = (
    "w-full rounded-xl border border-slate-200 bg-white "
    "px-4 py-3 text-sm text-slate-700 "
    "focus:border-blue-500 focus:outline-none focus:ring-2 "
    "focus:ring-blue-100"
)

TAILWIND_TEXTAREA = (
    "w-full rounded-xl border border-slate-200 bg-white "
    "px-4 py-3 text-sm text-slate-700 "
    "focus:border-blue-500 focus:outline-none focus:ring-2 "
    "focus:ring-blue-100"
)


class OrganizationForm(forms.ModelForm):
    class Meta:
        model = Organization
        fields = [
            "name",
            "legal_name",
            "registration_number",
            "national_id",
            "economic_code",
            "is_active",
        ]

        labels = {
            "name": "نام سازمان",
            "legal_name": "نام رسمی شخصیت حقوقی",
            "registration_number": "شماره ثبت",
            "national_id": "شناسه ملی",
            "economic_code": "کد اقتصادی",
            "is_active": "سازمان فعال است",
        }

        widgets = {
            "name": forms.TextInput(attrs={"class": TAILWIND_INPUT}),
            "legal_name": forms.TextInput(attrs={"class": TAILWIND_INPUT}),
            "registration_number": forms.TextInput(attrs={"class": TAILWIND_INPUT}),
            "national_id": forms.TextInput(attrs={"class": TAILWIND_INPUT}),
            "economic_code": forms.TextInput(attrs={"class": TAILWIND_INPUT}),
            "is_active": forms.CheckboxInput(
                attrs={"class": "h-4 w-4 rounded border-slate-300"}
            ),
        }


class BrandForm(forms.ModelForm):
    class Meta:
        model = Brand
        fields = [
            "name",
            "code",
            "website",
            "description",
            "color",
            "is_active",
        ]

        labels = {
            "name": "نام برند",
            "code": "شناسه انگلیسی",
            "website": "وب‌سایت",
            "description": "توضیحات",
            "color": "رنگ سازمانی",
            "is_active": "برند فعال است",
        }

        widgets = {
            "name": forms.TextInput(attrs={"class": TAILWIND_INPUT}),
            "code": forms.TextInput(
                attrs={
                    "class": TAILWIND_INPUT,
                    "dir": "ltr",
                    "placeholder": "مثلاً sedro",
                }
            ),
            "website": forms.URLInput(
                attrs={
                    "class": TAILWIND_INPUT,
                    "dir": "ltr",
                    "placeholder": "https://example.com",
                }
            ),
            "description": forms.Textarea(
                attrs={"class": TAILWIND_TEXTAREA, "rows": 4}
            ),
            "color": forms.TextInput(
                attrs={
                    "type": "color",
                    "class": "h-11 w-20 rounded-lg border border-slate-200",
                }
            ),
            "is_active": forms.CheckboxInput(
                attrs={"class": "h-4 w-4 rounded border-slate-300"}
            ),
        }


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = [
            "name",
            "code",
            "brand",
            "parent",
            "description",
            "is_active",
        ]

        labels = {
            "name": "نام واحد سازمانی",
            "code": "شناسه انگلیسی",
            "brand": "برند مرتبط",
            "parent": "واحد بالادستی",
            "description": "توضیحات",
            "is_active": "واحد فعال است",
        }

        widgets = {
            "name": forms.TextInput(attrs={"class": TAILWIND_INPUT}),
            "code": forms.TextInput(
                attrs={
                    "class": TAILWIND_INPUT,
                    "dir": "ltr",
                    "placeholder": "مثلاً finance",
                }
            ),
            "brand": forms.Select(attrs={"class": TAILWIND_SELECT}),
            "parent": forms.Select(attrs={"class": TAILWIND_SELECT}),
            "description": forms.Textarea(
                attrs={"class": TAILWIND_TEXTAREA, "rows": 4}
            ),
            "is_active": forms.CheckboxInput(
                attrs={"class": "h-4 w-4 rounded border-slate-300"}
            ),
        }

    def __init__(self, *args, organization=None, **kwargs):
        super().__init__(*args, **kwargs)

        self.organization = organization or getattr(
            self.instance, "organization", None
        )

        self.fields["brand"].required = False
        self.fields["parent"].required = False

        self.fields["brand"].empty_label = "بدون اتصال به برند"
        self.fields["parent"].empty_label = "بدون واحد بالادستی"

        self.fields["brand"].queryset = Brand.objects.none()
        self.fields["parent"].queryset = Department.objects.none()

        if self.organization:
            self.fields["brand"].queryset = Brand.objects.filter(
                organization=self.organization
            ).order_by("name")

            departments = Department.objects.filter(
                organization=self.organization
            )

            if self.instance.pk:
                excluded_ids = {self.instance.pk}
                frontier = {self.instance.pk}

                while frontier:
                    children = set(
                        Department.objects.filter(
                            organization=self.organization,
                            parent_id__in=frontier,
                        ).values_list("pk", flat=True)
                    )

                    new_children = children - excluded_ids
                    excluded_ids.update(new_children)
                    frontier = new_children

                departments = departments.exclude(pk__in=excluded_ids)

            self.fields["parent"].queryset = departments.order_by("name")

    def clean(self):
        cleaned_data = super().clean()

        brand = cleaned_data.get("brand")
        parent = cleaned_data.get("parent")

        if brand and self.organization:
            if brand.organization_id != self.organization.pk:
                self.add_error(
                    "brand",
                    "برند انتخاب‌شده متعلق به این سازمان نیست."
                )

        if parent:
            if self.organization and parent.organization_id != self.organization.pk:
                self.add_error(
                    "parent",
                    "واحد بالادستی باید متعلق به همین سازمان باشد."
                )

            if self.instance.pk:
                current = parent
                visited = set()

                while current:
                    if current.pk == self.instance.pk:
                        self.add_error(
                            "parent",
                            "انتخاب این واحد باعث ایجاد چرخه در ساختار سازمانی می‌شود."
                        )
                        break

                    if current.pk in visited:
                        break

                    visited.add(current.pk)
                    current = current.parent

            if parent.brand_id and (
                not brand or parent.brand_id != brand.pk
            ):
                self.add_error(
                    "parent",
                    "واحد بالادستی دارای برند متفاوتی است."
                )
        code = cleaned_data.get("code")
            
        if code and self.organization:
            duplicate = Department.objects.filter(
                organization=self.organization,
                code=code,
            )
        
            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)
        
            if duplicate.exists():
                self.add_error(
                    "code",
                    "این شناسه قبلاً برای واحد دیگری در همین سازمان ثبت شده است."
                )        

        return cleaned_data


class PositionForm(forms.ModelForm):
    class Meta:
        model = Position
        fields = [
            "title",
            "code",
            "description",
            "is_managerial",
            "is_active",
        ]

        labels = {
            "title": "عنوان سمت",
            "code": "شناسه انگلیسی",
            "description": "شرح سمت",
            "is_managerial": "سمت مدیریتی است",
            "is_active": "سمت فعال است",
        }

        widgets = {
            "title": forms.TextInput(attrs={"class": TAILWIND_INPUT}),
            "code": forms.TextInput(
                attrs={
                    "class": TAILWIND_INPUT,
                    "dir": "ltr",
                    "placeholder": "مثلاً ceo",
                }
            ),
            "description": forms.Textarea(
                attrs={"class": TAILWIND_TEXTAREA, "rows": 4}
            ),
            "is_managerial": forms.CheckboxInput(
                attrs={"class": "h-4 w-4 rounded border-slate-300"}
            ),
            "is_active": forms.CheckboxInput(
                attrs={"class": "h-4 w-4 rounded border-slate-300"}
            ),
        }
    def __init__(self, *args, organization=None, **kwargs):
        super().__init__(*args, **kwargs)
    
        self.organization = organization or getattr(
            self.instance, "organization", None
        )


    def clean_code(self):
        code = self.cleaned_data.get("code")
    
        if code and self.organization:
            duplicate = Position.objects.filter(
                organization=self.organization,
                code=code,
            )
    
            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)
    
            if duplicate.exists():
                raise forms.ValidationError(
                    "این شناسه قبلاً برای سمت دیگری در همین سازمان ثبت شده است."
                )
    
        return code