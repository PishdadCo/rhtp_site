
from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db.models import Q

from organization.models import Organization, Brand
from parties.models import Party
from contracts.models import Contract
from hr.models import Employment
from access.scoping import scope_queryset, scope_selection_error

from .models import (
    Project,
    ProjectMember,
    ProjectBoard,
    BoardColumn,
    Task,
    TaskAssignment,
    TaskComment,
    ProjectMilestone,
    ProjectTemplate,
    TaskDependency,
    ProjectClosureCheck,
    ProjectDocumentLink,
    ProjectInvoiceLink,
    TaskDocumentLink,
)


User = get_user_model()


class TailwindFormMixin:
    input_class = (
        "w-full rounded-xl border border-slate-200 bg-white px-3 py-2.5 "
        "text-sm text-slate-700 outline-none transition "
        "focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
    )

    checkbox_class = (
        "h-4 w-4 rounded border-slate-300 text-blue-600 "
        "focus:ring-blue-500"
    )

    def apply_tailwind_classes(self):
        for field in self.fields.values():
            widget = field.widget

            if isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = self.checkbox_class
            elif isinstance(widget, forms.SelectMultiple):
                widget.attrs["class"] = self.input_class
                widget.attrs["size"] = "6"
            else:
                widget.attrs["class"] = self.input_class

            if isinstance(widget, forms.Textarea):
                widget.attrs.setdefault("rows", 4)


class ProjectForm(TailwindFormMixin, forms.ModelForm):
    template = forms.ModelChoiceField(
        queryset=ProjectTemplate.objects.none(), required=False,
        label="الگوی شروع پروژه", help_text="در صورت انتخاب، مراحل و وظایف پیشنهادی پس از ایجاد پروژه ساخته می‌شوند."
    )

    class Meta:
        model = Project
        fields = [
            "organization",
            "brand",
            "project_type",
            "customer",
            "contract",
            "code",
            "title",
            "description",
            "status",
            "priority",
            "manager",
            "start_date",
            "due_date",
            "budget",
            "currency",
        ]

        widgets = {
            "description": forms.Textarea(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "due_date": forms.DateInput(attrs={"type": "date"}),
            "budget": forms.NumberInput(attrs={"step": "0.01"}),
        }

    def __init__(self, *args, **kwargs):
        self.current_user = kwargs.pop("current_user", None)
        super().__init__(*args, **kwargs)
        self.permission_code = "projects.change_project" if self.instance.pk else "projects.add_project"

        organization_qs = Organization.objects.filter(is_active=True)
        brand_qs = Brand.objects.filter(is_active=True)
        customer_qs = Party.objects.filter(status=Party.Status.ACTIVE, roles__role="customer", roles__is_active=True)

        # Keep existing inactive links selectable while editing historical records.
        if self.instance.pk:
            if self.instance.organization_id:
                organization_qs = Organization.objects.filter(
                    Q(is_active=True) | Q(pk=self.instance.organization_id)
                )
            if self.instance.brand_id:
                brand_qs = Brand.objects.filter(
                    Q(is_active=True) | Q(pk=self.instance.brand_id)
                )
            if self.instance.customer_id:
                customer_qs = Party.objects.filter(
                    (Q(status=Party.Status.ACTIVE, roles__role="customer", roles__is_active=True))
                    | Q(pk=self.instance.customer_id)
                )

        if self.current_user and self.current_user.is_authenticated:
            organization_qs = scope_queryset(organization_qs, self.current_user, "projects.add_project")
            brand_qs = scope_queryset(brand_qs, self.current_user, "projects.add_project")
            customer_qs = scope_queryset(customer_qs, self.current_user, "parties.view_party")

        self.fields["organization"].queryset = organization_qs.order_by("name")
        self.fields["brand"].queryset = brand_qs.select_related("organization").order_by("name")
        self.fields["customer"].queryset = customer_qs.distinct().order_by("id")

        contract_filter = Q(is_active=True) & ~Q(
            status__in=["terminated", "cancelled"]
        )
        if self.instance.pk and self.instance.contract_id:
            contract_filter |= Q(pk=self.instance.contract_id)
        contract_qs = Contract.objects.filter(contract_filter).select_related("organization", "brand")
        if self.current_user and self.current_user.is_authenticated:
            contract_qs = scope_queryset(contract_qs, self.current_user, "contracts.view_contract")
        self.fields["contract"].queryset = contract_qs
        selected_contract_id = self.data.get("contract") or self.initial.get("contract") or getattr(self.instance, "contract_id", None)
        if selected_contract_id:
            selected_contract = contract_qs.filter(pk=selected_contract_id).first()
            if selected_contract:
                client_party_ids = selected_contract.contract_parties.filter(
                    is_active=True, role="client"
                ).values_list("party_id", flat=True)
                self.fields["customer"].queryset = (
                    self.fields["customer"].queryset
                    | Party.objects.filter(pk__in=client_party_ids)
                ).distinct()

        manager_qs = User.objects.filter(is_active=True)
        if self.current_user and self.current_user.is_authenticated and not self.current_user.is_superuser:
            visible_employments = scope_queryset(
                Employment.objects.filter(is_active=True, status=Employment.Status.ACTIVE),
                self.current_user,
                "hr.view_employee",
            )
            manager_ids = visible_employments.values_list("employee__person__user_id", flat=True).exclude(employee__person__user_id__isnull=True)
            manager_qs = manager_qs.filter(pk__in=manager_ids)
            if self.instance.pk and self.instance.manager_id:
                manager_qs = manager_qs | User.objects.filter(pk=self.instance.manager_id)
        self.fields["manager"].queryset = manager_qs.order_by("email")

        self.fields["currency"].initial = "IRR"
        template_qs = ProjectTemplate.objects.filter(is_active=True)
        if self.current_user and self.current_user.is_authenticated and not self.current_user.is_superuser and not self.current_user.has_perm("projects.add_project"):
            allowed_brand_ids = scope_queryset(Brand.objects.filter(is_active=True), self.current_user, "projects.add_project").values_list("pk", flat=True)
            template_qs = template_qs.filter(Q(brand__isnull=True) | Q(brand_id__in=allowed_brand_ids))
        self.fields["template"].queryset = template_qs.order_by("name")
        if self.instance.pk:
            self.fields["template"].widget = forms.HiddenInput()

        self.fields["project_type"].help_text = (
            "پروژه داخلی برای فعالیت‌های پیشداد و پروژه مشتری برای خدمات قابل ارائه به مشتری است."
        )

        self.apply_tailwind_classes()

    def clean(self):
        cleaned = super().clean()

        project_type = cleaned.get("project_type")
        customer = cleaned.get("customer")
        organization = cleaned.get("organization")
        brand = cleaned.get("brand")
        contract = cleaned.get("contract")
        start_date = cleaned.get("start_date")
        due_date = cleaned.get("due_date")
        template = cleaned.get("template")

        if self.current_user and self.current_user.is_authenticated:
            scope_error = scope_selection_error(self.current_user, self.permission_code, organization, brand)
            if scope_error:
                self.add_error(scope_error[0], scope_error[1])

        if project_type == Project.Type.INTERNAL and customer:
            self.add_error(
                "customer",
                "پروژه داخلی نباید مشتری خارجی داشته باشد.",
            )

        if project_type == Project.Type.CLIENT and not customer:
            self.add_error(
                "customer",
                "برای پروژه مشتری، انتخاب مشتری الزامی است.",
            )

        if brand and organization:
            if brand.organization_id != organization.pk:
                self.add_error("brand", "این برند متعلق به سازمان انتخاب‌شده نیست.")

        if contract and organization:
            if contract.organization_id != organization.pk:
                self.add_error("contract", "قرارداد متعلق به این سازمان نیست.")

        if contract and contract.brand_id and contract.brand_id != (brand.pk if brand else None):
            self.add_error("contract", "برند قرارداد با برند پروژه متفاوت است.")
        if contract and customer and not contract.contract_parties.filter(
            party=customer, role="client", is_active=True
        ).exists():
            self.add_error("customer", "مشتری پروژه باید به‌عنوان کارفرما / مشتری در طرفین قرارداد ثبت شده باشد.")

        if start_date and due_date and due_date < start_date:
            self.add_error("due_date", "مهلت پروژه نمی‌تواند قبل از تاریخ شروع باشد.")

        if template and project_type and template.project_type != project_type:
            self.add_error("template", "نوع الگوی انتخاب‌شده با نوع پروژه مطابقت ندارد.")

        return cleaned


class ProjectMemberForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = ProjectMember
        fields = ["user", "role", "is_active"]

    def __init__(self, *args, **kwargs):
        self.project = kwargs.pop("project", None)
        super().__init__(*args, **kwargs)

        self.fields["user"].queryset = User.objects.filter(
            is_active=True
        ).order_by("email")

        if self.project:
            # Only active memberships should block a new selection. Inactive
            # memberships must remain selectable so the view can reactivate
            # the existing row instead of violating the unique constraint.
            existing = self.project.members.filter(
                is_active=True
            ).values_list("user_id", flat=True)
            if self.instance.pk:
                existing = existing.exclude(user_id=self.instance.user_id)
            self.fields["user"].queryset = self.fields["user"].queryset.exclude(
                pk__in=existing
            )

        self.apply_tailwind_classes()


class ProjectBoardForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = ProjectBoard
        fields = ["title", "description", "sort_order", "is_default", "is_active"]
        widgets = {"description": forms.Textarea()}

    def __init__(self, *args, **kwargs):
        self.project = kwargs.pop("project", None)
        super().__init__(*args, **kwargs)
        self.apply_tailwind_classes()


class BoardColumnForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = BoardColumn
        fields = ["title", "color", "task_status", "sort_order", "is_done", "is_active"]

    def __init__(self, *args, **kwargs):
        self.board = kwargs.pop("board", None)
        super().__init__(*args, **kwargs)
        self.fields["task_status"].required = True
        self.apply_tailwind_classes()

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("task_status")
        if self.board and status:
            duplicate = BoardColumn.objects.filter(board=self.board, task_status=status, is_active=True)
            if self.instance.pk:
                duplicate = duplicate.exclude(pk=self.instance.pk)
            if duplicate.exists():
                self.add_error("task_status", "برای هر وضعیت در یک برد فقط یک ستون فعال تعریف کنید.")
        return cleaned


class TaskForm(TailwindFormMixin, forms.ModelForm):

    assignees = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(), required=False,
        widget=forms.SelectMultiple(), label="مسئولان اصلی",
    )
    contributors = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(), required=False,
        widget=forms.SelectMultiple(), label="همکاران اجرایی",
    )
    reviewers = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(), required=False,
        widget=forms.SelectMultiple(), label="بازبینان / تأییدکنندگان",
    )

    class Meta:
        model = Task
        fields = [
            "board",
            "column",
            "parent",
            "milestone",
            "title",
            "description",
            "completion_criteria",
            "blocked_reason",
            "status",
            "priority",
            "start_date",
            "due_date",
            "estimated_hours",
            "actual_hours",
            "sort_order",
        ]

        widgets = {
            "description": forms.Textarea(),
            "start_date": forms.DateInput(attrs={"type": "date"}),
            "due_date": forms.DateInput(attrs={"type": "date"}),
            "estimated_hours": forms.NumberInput(attrs={"step": "0.25"}),
            "actual_hours": forms.NumberInput(attrs={"step": "0.25"}),
        }

    def __init__(self, *args, **kwargs):
        self.project = kwargs.pop("project")
        super().__init__(*args, **kwargs)

        # ModelForm runs model validation before the view calls save(commit=False).
        # Set the owning project now so Task.clean() can validate the selected
        # board and milestone against the correct project during form.is_valid().
        self.instance.project = self.project

        board_filter = Q(is_active=True)
        if self.instance.pk and self.instance.board_id:
            board_filter |= Q(pk=self.instance.board_id)
        self.fields["board"].queryset = self.project.boards.filter(board_filter)

        column_filter = Q(is_active=True)
        if self.instance.pk and self.instance.column_id:
            column_filter |= Q(pk=self.instance.column_id)
        self.fields["column"].queryset = BoardColumn.objects.filter(
            Q(board__project=self.project) & column_filter
        )

        self.fields["parent"].queryset = self.project.tasks.exclude(
            status=Task.Status.CANCELLED
        ).exclude(pk=self.instance.pk)
        milestone_qs = self.project.milestones.exclude(status=ProjectMilestone.Status.CANCELLED)
        if self.instance.pk and self.instance.milestone_id:
            milestone_qs = self.project.milestones.filter(Q(status=ProjectMilestone.Status.CANCELLED) | Q(pk=self.instance.milestone_id))
        self.fields["milestone"].queryset = milestone_qs

        member_ids = self.project.members.filter(
            is_active=True
        ).values_list("user_id", flat=True)

        assignee_filter = Q(pk__in=member_ids, is_active=True)
        if self.instance.pk:
            # Keep historical assignees selectable while editing. Otherwise,
            # merely saving a task could silently deactivate assignments for
            # users who later became inactive or left the project.
            existing_assignee_ids = self.instance.assignments.filter(
                is_active=True
            ).values_list("user_id", flat=True)
            assignee_filter |= Q(pk__in=existing_assignee_ids)
            self.fields["assignees"].initial = self.instance.assignments.filter(is_active=True, role=TaskAssignment.Role.RESPONSIBLE).values_list("user_id", flat=True)
            self.fields["contributors"].initial = self.instance.assignments.filter(is_active=True, role=TaskAssignment.Role.CONTRIBUTOR).values_list("user_id", flat=True)
            self.fields["reviewers"].initial = self.instance.assignments.filter(is_active=True, role=TaskAssignment.Role.REVIEWER).values_list("user_id", flat=True)

        available_users = User.objects.filter(assignee_filter).order_by("email")
        self.fields["assignees"].queryset = available_users
        self.fields["contributors"].queryset = available_users
        self.fields["reviewers"].queryset = available_users

        self.apply_tailwind_classes()

    def clean(self):
        cleaned = super().clean()

        board = cleaned.get("board")
        column = cleaned.get("column")
        parent = cleaned.get("parent")
        milestone = cleaned.get("milestone")
        status = cleaned.get("status")
        blocked_reason = cleaned.get("blocked_reason", "")
        responsible_ids = {user.pk for user in cleaned.get("assignees", [])}
        contributor_ids = {user.pk for user in cleaned.get("contributors", [])}
        reviewer_ids = {user.pk for user in cleaned.get("reviewers", [])}
        if responsible_ids & contributor_ids or responsible_ids & reviewer_ids or contributor_ids & reviewer_ids:
            self.add_error(None, "هر کاربر در یک وظیفه فقط می‌تواند یک نقش تخصیص داشته باشد.")
        if column and column.task_status:
            status = column.task_status
            cleaned["status"] = status

        if board and board.project_id != self.project.pk:
            self.add_error("board", "برد انتخاب‌شده متعلق به این پروژه نیست.")

        if column and (not board or column.board_id != board.pk):
            self.add_error("column", "ستون انتخاب‌شده متعلق به برد نیست.")

        if parent and parent.project_id != self.project.pk:
            self.add_error("parent", "وظیفه والد باید متعلق به همین پروژه باشد.")

        if milestone and milestone.project_id != self.project.pk:
            self.add_error("milestone", "مرحله باید متعلق به همین پروژه باشد.")

        if status == Task.Status.BLOCKED and not blocked_reason.strip():
            self.add_error("blocked_reason", "برای وظیفه مسدود، دلیل توقف الزامی است.")
        elif status != Task.Status.BLOCKED:
            cleaned["blocked_reason"] = ""

        if parent and self.instance.pk:
            current = parent
            while current:
                if current.pk == self.instance.pk:
                    self.add_error("parent", "ساختار تسک‌ها نمی‌تواند حلقه ایجاد کند.")
                    break
                current = current.parent

        return cleaned


class TaskCommentForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = TaskComment
        fields = ["content"]
        widgets = {"content": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_tailwind_classes()


class TaskAssignmentForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = TaskAssignment
        fields = ["user", "role", "is_active"]

    def __init__(self, *args, **kwargs):
        self.task = kwargs.pop("task", None)
        super().__init__(*args, **kwargs)

        if self.task:
            member_ids = self.task.project.members.filter(
                is_active=True
            ).values_list("user_id", flat=True)

            self.fields["user"].queryset = User.objects.filter(
                pk__in=member_ids,
                is_active=True,
            )

        self.apply_tailwind_classes()


class ProjectMilestoneForm(TailwindFormMixin, forms.ModelForm):

    class Meta:
        model = ProjectMilestone
        fields = [
            "title",
            "description",
            "client_description",
            "status",
            "sort_order",
            "planned_start",
            "planned_end",
            "is_visible_to_client",
        ]

        widgets = {
            "description": forms.Textarea(),
            "client_description": forms.Textarea(),
            "planned_start": forms.DateInput(attrs={"type": "date"}),
            "planned_end": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        self.project = kwargs.pop("project")
        super().__init__(*args, **kwargs)

        if self.project.project_type != Project.Type.CLIENT:
            self.fields["is_visible_to_client"].disabled = True

        self.apply_tailwind_classes()

    def clean(self):
        cleaned = super().clean()

        start = cleaned.get("planned_start")
        end = cleaned.get("planned_end")

        if start and end and end < start:
            self.add_error("planned_end", "تاریخ پایان نمی‌تواند قبل از شروع باشد.")

        if (
            cleaned.get("is_visible_to_client")
            and self.project.project_type != Project.Type.CLIENT
        ):
            self.add_error(
                "is_visible_to_client",
                "انتشار مرحله فقط برای پروژه مشتری امکان‌پذیر است.",
            )

        return cleaned


class TaskDependencyForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = TaskDependency
        fields = ["depends_on"]
        labels = {"depends_on": "این وظیفه وابسته به انجام کدام وظیفه است؟"}

    def __init__(self, *args, **kwargs):
        self.task = kwargs.pop("task")
        super().__init__(*args, **kwargs)
        self.fields["depends_on"].queryset = self.task.project.tasks.exclude(
            pk=self.task.pk
        ).exclude(status=Task.Status.CANCELLED).order_by("title")
        self.apply_tailwind_classes()

    def clean_depends_on(self):
        other = self.cleaned_data["depends_on"]
        if other.project_id != self.task.project_id:
            raise ValidationError("وظایف وابسته باید متعلق به همین پروژه باشند.")
        if other.pk == self.task.pk:
            raise ValidationError("یک وظیفه نمی‌تواند به خودش وابسته باشد.")
        return other


class ProjectClosureCheckForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = ProjectClosureCheck
        fields = ["title", "description", "sort_order", "is_required"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.apply_tailwind_classes()


class ProjectDocumentLinkForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = ProjectDocumentLink
        fields = ["document", "description"]

    def __init__(self, *args, **kwargs):
        self.project = kwargs.pop("project")
        super().__init__(*args, **kwargs)
        from documents.models import Document
        self.fields["document"].queryset = Document.objects.filter(
            organization_id=self.project.organization_id, is_active=True
        ).exclude(status=Document.Status.ARCHIVED).order_by("-created_at")
        self.apply_tailwind_classes()


class ProjectInvoiceLinkForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = ProjectInvoiceLink
        fields = ["invoice", "description"]

    def __init__(self, *args, **kwargs):
        self.project = kwargs.pop("project")
        super().__init__(*args, **kwargs)
        from finance.models import Invoice
        self.fields["invoice"].queryset = Invoice.objects.filter(
            organization_id=self.project.organization_id
        ).order_by("-created_at")
        self.apply_tailwind_classes()


class TaskDocumentLinkForm(TailwindFormMixin, forms.ModelForm):
    class Meta:
        model = TaskDocumentLink
        fields = ["document", "description"]

    def __init__(self, *args, **kwargs):
        self.task = kwargs.pop("task")
        super().__init__(*args, **kwargs)
        from documents.models import Document
        self.fields["document"].queryset = Document.objects.filter(
            organization_id=self.task.project.organization_id, is_active=True
        ).exclude(status=Document.Status.ARCHIVED).order_by("-created_at")
        self.apply_tailwind_classes()
