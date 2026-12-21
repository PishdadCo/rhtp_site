
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from organization.models import Organization, Brand
from parties.models import Party
from contracts.models import Contract


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Project(TimeStampedModel):

    class Type(models.TextChoices):
        INTERNAL = "internal", _("پروژه داخلی")
        CLIENT = "client", _("پروژه مشتری")

    class Status(models.TextChoices):
        PLANNED = "planned", _("پیش‌نویس / برنامه‌ریزی‌شده")
        PENDING_APPROVAL = "pending_approval", _("در انتظار تأیید")
        READY = "ready", _("آماده شروع")
        ACTIVE = "active", _("در حال اجرا")
        ON_HOLD = "on_hold", _("متوقف")
        REVIEW = "review", _("در حال بازبینی")
        AWAITING_DELIVERY = "awaiting_delivery", _("آماده تحویل")
        COMPLETED = "completed", _("انجام کار")
        CLOSED = "closed", _("مختومه")
        CANCELLED = "cancelled", _("لغوشده")

    class Priority(models.TextChoices):
        LOW = "low", _("کم")
        NORMAL = "normal", _("عادی")
        HIGH = "high", _("زیاد")
        CRITICAL = "critical", _("بحرانی")

    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        related_name="projects",
        verbose_name=_("سازمان"),
    )

    brand = models.ForeignKey(
        Brand,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="projects",
        verbose_name=_("برند"),
    )

    customer = models.ForeignKey(
        Party,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="projects",
        verbose_name=_("مشتری"),
    )

    contract = models.ForeignKey(
        Contract,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="projects",
        verbose_name=_("قرارداد"),
    )

    project_type = models.CharField(
        _("نوع پروژه"),
        max_length=20,
        choices=Type.choices,
        default=Type.INTERNAL,
        db_index=True,
    )

    code = models.CharField(_("کد پروژه"), max_length=50)
    title = models.CharField(_("عنوان پروژه"), max_length=200)
    description = models.TextField(_("شرح پروژه"), blank=True)

    status = models.CharField(
        _("وضعیت"),
        max_length=20,
        choices=Status.choices,
        default=Status.PLANNED,
        db_index=True,
    )

    priority = models.CharField(
        _("اولویت"),
        max_length=20,
        choices=Priority.choices,
        default=Priority.NORMAL,
        db_index=True,
    )

    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="managed_projects",
        verbose_name=_("مدیر پروژه"),
    )

    start_date = models.DateField(_("تاریخ شروع"), null=True, blank=True)
    due_date = models.DateField(_("مهلت پروژه"), null=True, blank=True)
    completed_at = models.DateTimeField(_("زمان تکمیل"), null=True, blank=True)

    budget = models.DecimalField(
        _("بودجه"),
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
    )

    currency = models.CharField(
        _("واحد پول"),
        max_length=10,
        default="IRR",
    )

    progress = models.PositiveSmallIntegerField(
        _("پیشرفت داخلی"),
        default=0,
        help_text=_("درصد پیشرفت محاسبه‌شده از وظایف فعال پروژه."),
    )

    is_archived = models.BooleanField(_("بایگانی‌شده"), default=False, db_index=True)
    archived_at = models.DateTimeField(_("زمان بایگانی"), null=True, blank=True)
    closed_at = models.DateTimeField(_("زمان مختومه‌شدن"), null=True, blank=True)
    closure_notes = models.TextField(_("یادداشت خاتمه پروژه"), blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_projects",
        verbose_name=_("ایجادکننده"),
    )

    class Meta:
        verbose_name = _("پروژه")
        verbose_name_plural = _("پروژه‌ها")
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "code"],
                name="unique_project_code_per_org",
            ),
            models.CheckConstraint(
                condition=Q(budget__isnull=True) | Q(budget__gte=0),
                name="project_budget_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(progress__gte=0) & Q(progress__lte=100),
                name="project_progress_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["brand", "status"]),
            models.Index(fields=["manager", "status"]),
            models.Index(fields=["due_date", "status"]),
            models.Index(fields=["project_type", "status"]),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if self.brand_id and self.organization_id:
            if self.brand.organization_id != self.organization_id:
                errors["brand"] = _("برند متعلق به سازمان انتخاب‌شده نیست.")

        if self.due_date and self.start_date:
            if self.due_date < self.start_date:
                errors["due_date"] = _("مهلت پروژه نمی‌تواند قبل از شروع باشد.")

        if self.contract_id:
            if self.contract.organization_id != self.organization_id:
                errors["contract"] = _("قرارداد متعلق به این سازمان نیست.")

            if self.contract.brand_id and self.contract.brand_id != self.brand_id:
                errors["contract"] = _("برند قرارداد با برند پروژه متفاوت است.")

        if self.project_type == self.Type.INTERNAL and self.customer_id:
            errors["customer"] = _("پروژه داخلی نباید مشتری خارجی داشته باشد.")

        if self.project_type == self.Type.CLIENT and not self.customer_id:
            errors["customer"] = _("برای پروژه مشتری، انتخاب مشتری الزامی است.")

        if errors:
            raise ValidationError(errors)

    def calculate_progress(self):
        """Calculate progress from task records, never from a manually set status.

        A completed/closed project is 100% only when it has no open tasks.
        This prevents legacy or incorrectly transitioned projects from showing
        100% while work is still outstanding.
        """
        tasks = self.tasks.exclude(status=Task.Status.CANCELLED)
        total = tasks.count()
        completed = tasks.filter(status=Task.Status.DONE).count()
        if total == 0:
            return 100 if self.status in (self.Status.COMPLETED, self.Status.CLOSED) else 0
        return round((completed / total) * 100)

    def refresh_progress(self, save=True):
        self.progress = self.calculate_progress()
        if save and self.pk:
            self.save(update_fields=["progress", "updated_at"])
        return self.progress

    def get_next_action(self):
        if self.status == self.Status.PLANNED:
            return "تکمیل شرح و برنامه‌ریزی پروژه"
        if not self.milestones.exclude(status=ProjectMilestone.Status.CANCELLED).exists():
            return "تعریف مراحل پروژه"
        if not self.tasks.exists():
            return "ایجاد وظایف و تعیین مسئولان"
        if self.tasks.filter(status=Task.Status.BLOCKED).exists():
            return "پیگیری وظایف متوقف‌شده"
        if self.tasks.exclude(status__in=[Task.Status.DONE, Task.Status.CANCELLED]).exists():
            return "پیگیری و تکمیل وظایف باز"
        if self.status not in [self.Status.COMPLETED, self.Status.CLOSED]:
            return "بازبینی خروجی‌ها و آماده‌سازی تحویل"
        if self.status == self.Status.COMPLETED:
            return "تکمیل چک‌لیست مالی و اسناد و بستن پروژه"
        return "پروژه مختومه شده است"

    def __str__(self):
        return f"{self.code} - {self.title}"


class ProjectMember(TimeStampedModel):

    class Role(models.TextChoices):
        MANAGER = "manager", _("مدیر")
        MEMBER = "member", _("عضو")
        SUPERVISOR = "supervisor", _("ناظر")
        CONSULTANT = "consultant", _("مشاور")

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="members",
        verbose_name=_("پروژه"),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="project_memberships",
        verbose_name=_("کاربر"),
    )

    role = models.CharField(
        _("نقش در پروژه"),
        max_length=20,
        choices=Role.choices,
        default=Role.MEMBER,
    )

    joined_at = models.DateTimeField(default=timezone.now)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("عضو پروژه")
        verbose_name_plural = _("اعضای پروژه")
        constraints = [
            models.UniqueConstraint(
                fields=["project", "user"],
                name="unique_project_member",
            )
        ]

    def __str__(self):
        return f"{self.user} - {self.project}"


class ProjectBoard(TimeStampedModel):
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="boards",
        verbose_name=_("پروژه"),
    )

    title = models.CharField(_("عنوان برد"), max_length=150)
    description = models.TextField(_("توضیحات"), blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_default = models.BooleanField(_("برد پیش‌فرض"), default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("برد پروژه")
        verbose_name_plural = _("بردهای پروژه")
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.project.code} - {self.title}"


class BoardColumn(TimeStampedModel):
    board = models.ForeignKey(
        ProjectBoard,
        on_delete=models.CASCADE,
        related_name="columns",
        verbose_name=_("برد"),
    )

    title = models.CharField(_("عنوان ستون"), max_length=100)
    color = models.CharField(_("رنگ"), max_length=20, default="slate")
    sort_order = models.PositiveIntegerField(default=0)
    is_done = models.BooleanField(_("ستون تکمیل‌شده"), default=False)
    task_status = models.CharField(
        _("وضعیت وظیفه"), max_length=20, choices=[("backlog", "در صف"), ("todo", "برای انجام"), ("in_progress", "در حال انجام"), ("review", "در انتظار بررسی"), ("blocked", "مسدود"), ("done", "انجام‌شده"), ("cancelled", "لغوشده")],
        blank=True, db_index=True,
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("ستون برد")
        verbose_name_plural = _("ستون‌های برد")
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.board.title} - {self.title}"


class Task(TimeStampedModel):

    class Status(models.TextChoices):
        BACKLOG = "backlog", _("در صف")
        TODO = "todo", _("برای انجام")
        IN_PROGRESS = "in_progress", _("در حال انجام")
        REVIEW = "review", _("در حال بررسی")
        BLOCKED = "blocked", _("مسدود")
        DONE = "done", _("انجام‌شده")
        CANCELLED = "cancelled", _("لغوشده")

    class Priority(models.TextChoices):
        LOW = "low", _("کم")
        NORMAL = "normal", _("عادی")
        HIGH = "high", _("زیاد")
        URGENT = "urgent", _("فوری")

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="tasks",
        verbose_name=_("پروژه"),
    )

    board = models.ForeignKey(
        ProjectBoard,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tasks",
        verbose_name=_("برد"),
    )

    column = models.ForeignKey(
        BoardColumn,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="tasks",
        verbose_name=_("ستون"),
    )

    parent = models.ForeignKey(
        "self", on_delete=models.CASCADE, null=True, blank=True,
        related_name="subtasks", verbose_name=_("تسک والد"),
    )
    milestone = models.ForeignKey(
        "ProjectMilestone", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="tasks", verbose_name=_("مرحله پروژه"),
    )
    completion_criteria = models.TextField(_("معیار تکمیل"), blank=True)
    blocked_reason = models.TextField(_("دلیل توقف"), blank=True)

    title = models.CharField(_("عنوان"), max_length=200)
    description = models.TextField(_("شرح"), blank=True)

    status = models.CharField(
        _("وضعیت"),
        max_length=20,
        choices=Status.choices,
        default=Status.TODO,
    )

    priority = models.CharField(
        _("اولویت"),
        max_length=20,
        choices=Priority.choices,
        default=Priority.NORMAL,
    )

    assignees = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through="TaskAssignment",
        through_fields=("task", "user"),
        related_name="assigned_tasks",
        verbose_name=_("مسئولان تسک"),
        blank=True,
    )

    start_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)

    estimated_hours = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
    )

    actual_hours = models.DecimalField(
        max_digits=8,
        decimal_places=2,
        null=True,
        blank=True,
    )

    completed_at = models.DateTimeField(null=True, blank=True)
    sort_order = models.PositiveIntegerField(default=0)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_tasks",
        verbose_name=_("ایجادکننده"),
    )

    class Meta:
        verbose_name = _("تسک")
        verbose_name_plural = _("تسک‌ها")
        ordering = ["sort_order", "-created_at"]
        indexes = [
            models.Index(fields=["project", "status"]),
            models.Index(fields=["project", "priority"]),
            models.Index(fields=["due_date", "status"]),
            models.Index(fields=["board", "column", "sort_order"]),
        ]

    def clean(self):
        super().clean()
        errors = {}

        if self.parent_id:
            if self.parent.project_id != self.project_id:
                errors["parent"] = _("تسک والد باید متعلق به همین پروژه باشد.")
            if self.parent_id == self.pk:
                errors["parent"] = _("یک تسک نمی‌تواند والد خودش باشد.")

        if self.milestone_id and self.milestone.project_id != self.project_id:
            errors["milestone"] = _("مرحله انتخاب‌شده متعلق به این پروژه نیست.")

        if self.status == self.Status.BLOCKED and not self.blocked_reason.strip():
            errors["blocked_reason"] = _("برای وظیفه مسدود، ذکر دلیل الزامی است.")

        if self.board_id and self.board.project_id != self.project_id:
            errors["board"] = _("برد انتخاب‌شده متعلق به این پروژه نیست.")

        if self.column_id:
            if not self.board_id or self.column.board_id != self.board_id:
                errors["column"] = _("ستون باید متعلق به برد انتخاب‌شده باشد.")

        if self.start_date and self.due_date and self.due_date < self.start_date:
            errors["due_date"] = _("مهلت تسک نمی‌تواند قبل از شروع باشد.")

        if self.estimated_hours is not None and self.estimated_hours < 0:
            errors["estimated_hours"] = _("زمان تخمینی نمی‌تواند منفی باشد.")

        if self.actual_hours is not None and self.actual_hours < 0:
            errors["actual_hours"] = _("زمان واقعی نمی‌تواند منفی باشد.")

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.title


class TaskAssignment(TimeStampedModel):

    class Role(models.TextChoices):
        RESPONSIBLE = "responsible", _("مسئول")
        CONTRIBUTOR = "contributor", _("همکار")
        REVIEWER = "reviewer", _("بازبین")

    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name="assignments",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="task_assignments",
    )

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.RESPONSIBLE,
    )

    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_task_assignments",
        null=True,
        blank=True,
    )

    assigned_at = models.DateTimeField(default=timezone.now)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("تخصیص تسک")
        verbose_name_plural = _("تخصیص‌های تسک")
        constraints = [
            models.UniqueConstraint(
                fields=["task", "user"],
                name="unique_task_assignment",
            )
        ]

    def __str__(self):
        return f"{self.user} - {self.task}"


class TaskComment(TimeStampedModel):
    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name="comments",
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="task_comments",
    )

    content = models.TextField(_("متن یادداشت"))
    is_internal = models.BooleanField(_("یادداشت داخلی"), default=True)

    class Meta:
        verbose_name = _("یادداشت تسک")
        verbose_name_plural = _("یادداشت‌های تسک")
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.task} - {self.user}"


class TaskStatusHistory(models.Model):
    task = models.ForeignKey(
        Task,
        on_delete=models.CASCADE,
        related_name="status_history",
    )

    previous_status = models.CharField(max_length=20, choices=Task.Status.choices)
    new_status = models.CharField(max_length=20, choices=Task.Status.choices)

    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="task_status_changes",
        verbose_name=_("تغییردهنده"),
    )

    changed_at = models.DateTimeField(auto_now_add=True)
    description = models.TextField(blank=True)

    class Meta:
        verbose_name = _("تاریخچه وضعیت تسک")
        verbose_name_plural = _("تاریخچه وضعیت تسک‌ها")
        ordering = ["-changed_at"]


class ProjectMilestone(TimeStampedModel):

    class Status(models.TextChoices):
        PENDING = "pending", _("در انتظار")
        IN_PROGRESS = "in_progress", _("در حال انجام")
        COMPLETED = "completed", _("تکمیل‌شده")
        DELAYED = "delayed", _("با تأخیر")
        CANCELLED = "cancelled", _("لغوشده")

    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="milestones",
        verbose_name=_("پروژه"),
    )

    title = models.CharField(_("عنوان مرحله"), max_length=150)
    description = models.TextField(_("شرح داخلی"), blank=True)
    client_description = models.TextField(_("شرح قابل مشاهده مشتری"), blank=True)

    status = models.CharField(
        _("وضعیت مرحله"),
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )

    sort_order = models.PositiveIntegerField(default=0)

    planned_start = models.DateField(null=True, blank=True)
    planned_end = models.DateField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    is_visible_to_client = models.BooleanField(
        _("قابل مشاهده برای مشتری"),
        default=False,
    )

    published_at = models.DateTimeField(null=True, blank=True)

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="updated_project_milestones",
    )

    class Meta:
        verbose_name = _("مرحله پروژه")
        verbose_name_plural = _("مراحل پروژه")
        ordering = ["sort_order", "id"]
        indexes = [
            models.Index(fields=["project", "status"]),
            models.Index(fields=["project", "is_visible_to_client"]),
        ]

    def clean(self):
        super().clean()

        if self.planned_start and self.planned_end:
            if self.planned_end < self.planned_start:
                raise ValidationError({
                    "planned_end": _("پایان برنامه‌ریزی‌شده نمی‌تواند قبل از شروع باشد.")
                })

        if self.is_visible_to_client and self.project.project_type != Project.Type.CLIENT:
            raise ValidationError({
                "is_visible_to_client": _("فقط مراحل پروژه مشتری قابل انتشار هستند.")
            })

    def calculate_progress(self):
        tasks = self.tasks.exclude(status=Task.Status.CANCELLED)
        total = tasks.count()
        if not total:
            return 0
        return round((tasks.filter(status=Task.Status.DONE).count() / total) * 100)

    def has_open_tasks(self):
        return self.tasks.exclude(status__in=[Task.Status.DONE, Task.Status.CANCELLED]).exists()

    def __str__(self):
        return f"{self.project.code} - {self.title}"


class MilestoneHistory(models.Model):
    milestone = models.ForeignKey(
        ProjectMilestone,
        on_delete=models.CASCADE,
        related_name="history",
    )

    previous_status = models.CharField(
        max_length=20,
        choices=ProjectMilestone.Status.choices,
        blank=True,
    )

    new_status = models.CharField(
        max_length=20,
        choices=ProjectMilestone.Status.choices,
    )

    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="milestone_changes",
        verbose_name=_("تغییردهنده"),
    )

    description = models.TextField(blank=True)
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("تاریخچه مرحله")
        verbose_name_plural = _("تاریخچه مراحل")
        ordering = ["-changed_at"]


class ProjectActivity(models.Model):
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name="activities",
    )

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="project_activities",
        verbose_name=_("ثبت‌کننده"),
    )

    action = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("فعالیت پروژه")
        verbose_name_plural = _("فعالیت‌های پروژه")
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["project", "-created_at"]),
        ]

    def __str__(self):
        return f"{self.project} - {self.action}"


class TaskDependency(TimeStampedModel):
    """A task cannot be considered ready until its predecessor is completed."""
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="dependencies")
    depends_on = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="blocks")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        verbose_name = _("وابستگی وظایف")
        verbose_name_plural = _("وابستگی وظایف")
        constraints = [models.UniqueConstraint(fields=["task", "depends_on"], name="unique_task_dependency")]

    def clean(self):
        super().clean()
        if self.task_id == self.depends_on_id:
            raise ValidationError(_("یک وظیفه نمی‌تواند به خودش وابسته باشد."))
        if self.task_id and self.depends_on_id and self.task.project_id != self.depends_on.project_id:
            raise ValidationError(_("وظایف وابسته باید متعلق به یک پروژه باشند."))
        if self.task_id and self.depends_on_id:
            pending = [self.depends_on]
            seen = set()
            while pending:
                node = pending.pop()
                if node.pk == self.task_id:
                    raise ValidationError(_("این وابستگی باعث ایجاد چرخه می‌شود."))
                if node.pk in seen:
                    continue
                seen.add(node.pk)
                pending.extend(edge.depends_on for edge in node.dependencies.select_related("depends_on"))

    @property
    def is_satisfied(self):
        return self.depends_on.status in [Task.Status.DONE, Task.Status.CANCELLED]


class ProjectTemplate(TimeStampedModel):
    class Type(models.TextChoices):
        INTERNAL = "internal", _("داخلی")
        CLIENT = "client", _("مشتری")

    name = models.CharField(_("نام الگو"), max_length=150)
    code = models.SlugField(_("شناسه"), max_length=80, unique=True)
    project_type = models.CharField(_("نوع پروژه"), max_length=20, choices=Type.choices)
    brand = models.ForeignKey(Brand, on_delete=models.SET_NULL, null=True, blank=True, related_name="project_templates")
    description = models.TextField(blank=True)
    structure = models.JSONField(default=dict, blank=True, help_text=_("ساختار مراحل و وظایف پیشنهادی"))
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("الگوی پروژه")
        verbose_name_plural = _("الگوهای پروژه")
        ordering = ["name"]

    def __str__(self):
        return self.name


class ProjectClosureCheck(TimeStampedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="closure_checks")
    title = models.CharField(_("مورد بررسی"), max_length=180)
    description = models.TextField(blank=True)
    sort_order = models.PositiveIntegerField(default=0)
    is_completed = models.BooleanField(default=False)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    is_required = models.BooleanField(default=True)

    class Meta:
        verbose_name = _("چک‌لیست خاتمه پروژه")
        verbose_name_plural = _("چک‌لیست خاتمه پروژه")
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.title


class ProjectDocumentLink(TimeStampedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="document_links")
    document = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="project_links")
    description = models.CharField(max_length=250, blank=True)
    linked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    def clean(self):
        super().clean()
        if self.project_id and self.document_id:
            if self.project.organization_id != self.document.organization_id:
                raise ValidationError({"document": _("سند باید متعلق به سازمان همین پروژه باشد.")})
            if self.project.brand_id != self.document.brand_id:
                raise ValidationError({"document": _("سند باید در همان محدوده برند پروژه باشد.")})

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "document"], name="unique_project_document_link")]


class ProjectInvoiceLink(TimeStampedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="invoice_links")
    invoice = models.ForeignKey("finance.Invoice", on_delete=models.PROTECT, related_name="project_links")
    description = models.CharField(max_length=250, blank=True)
    linked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    def clean(self):
        super().clean()
        if self.project_id and self.invoice_id and self.project.organization_id != self.invoice.organization_id:
            raise ValidationError({"invoice": _("فاکتور باید متعلق به سازمان همین پروژه باشد.")})
        if self.project_id and self.invoice_id and self.project.brand_id != self.invoice.brand_id:
            raise ValidationError({"invoice": _("برند فاکتور باید دقیقاً با برند پروژه یکسان باشد.")})

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "invoice"], name="unique_project_invoice_link")]


class TaskDocumentLink(TimeStampedModel):
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="document_links")
    document = models.ForeignKey("documents.Document", on_delete=models.PROTECT, related_name="task_links")
    description = models.CharField(max_length=250, blank=True)
    linked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    def clean(self):
        super().clean()
        if self.task_id and self.document_id:
            if self.task.project.organization_id != self.document.organization_id:
                raise ValidationError({"document": _("سند باید متعلق به سازمان همین پروژه باشد.")})
            if self.task.project.brand_id != self.document.brand_id:
                raise ValidationError({"document": _("سند باید در همان محدوده برند پروژه باشد.")})

    class Meta:
        constraints = [models.UniqueConstraint(fields=["task", "document"], name="unique_task_document_link")]
        verbose_name = _("سند پیوست وظیفه")
        verbose_name_plural = _("اسناد پیوست وظایف")
