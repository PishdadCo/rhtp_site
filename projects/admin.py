
from django.contrib import admin

from .models import (
    Project,
    ProjectMember,
    ProjectBoard,
    BoardColumn,
    Task,
    TaskAssignment,
    TaskComment,
    TaskStatusHistory,
    ProjectMilestone,
    MilestoneHistory,
    ProjectActivity,
    TaskDependency,
    ProjectTemplate,
    ProjectClosureCheck,
    ProjectDocumentLink,
    ProjectInvoiceLink,
    TaskDocumentLink,
)


# ============================================================
# Inlines
# ============================================================

class ProjectMemberInline(admin.TabularInline):
    model = ProjectMember
    extra = 0
    autocomplete_fields = ("user",)
    show_change_link = True


class ProjectBoardInline(admin.TabularInline):
    model = ProjectBoard
    extra = 0
    show_change_link = True
    fields = (
        "title",
        "sort_order",
        "is_default",
        "is_active",
    )


class ProjectMilestoneInline(admin.TabularInline):
    model = ProjectMilestone
    extra = 0
    show_change_link = True
    fields = (
        "title",
        "status",
        "sort_order",
        "is_visible_to_client",
        "planned_end",
    )


class BoardColumnInline(admin.TabularInline):
    model = BoardColumn
    extra = 0
    show_change_link = True
    fields = (
        "title",
        "color",
        "sort_order",
        "is_done",
        "task_status",
        "is_active",
    )


class TaskAssignmentInline(admin.TabularInline):
    model = TaskAssignment
    extra = 0
    autocomplete_fields = ("user", "assigned_by")
    show_change_link = True


class TaskDocumentInline(admin.TabularInline):
    model = TaskDocumentLink
    extra = 0
    autocomplete_fields = ("linked_by",)
    show_change_link = True


# ============================================================
# Project
# ============================================================

@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "title",
        "project_type",
        "organization",
        "brand",
        "customer",
        "status",
        "priority",
        "manager",
        "due_date",
        "progress",
    )

    list_filter = (
        "project_type",
        "status",
        "priority",
        "organization",
        "brand",
    )

    search_fields = (
        "code",
        "title",
        "description",
        "organization__name",
        "brand__name",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
        "completed_at",
        "progress",
    )

    # Organization, Brand, Party and Contract use standard
    # select widgets to avoid dependencies on their admin registration.
    autocomplete_fields = (
        "manager",
        "created_by",
    )

    inlines = (
        ProjectMemberInline,
        ProjectBoardInline,
        ProjectMilestoneInline,
    )

    date_hierarchy = "created_at"

    list_select_related = (
        "organization",
        "brand",
        "customer",
        "contract",
        "manager",
        "created_by",
    )

    list_per_page = 30

    fieldsets = (
        (
            "اطلاعات اصلی",
            {
                "fields": (
                    "organization",
                    "brand",
                    "project_type",
                    "code",
                    "title",
                    "description",
                )
            },
        ),
        (
            "مشتری و قرارداد",
            {
                "fields": (
                    "customer",
                    "contract",
                )
            },
        ),
        (
            "مدیریت و وضعیت",
            {
                "fields": (
                    "status",
                    "priority",
                    "manager",
                    "created_by",
                )
            },
        ),
        (
            "زمان‌بندی و مالی",
            {
                "fields": (
                    "start_date",
                    "due_date",
                    "completed_at",
                    "budget",
                    "currency",
                    "progress",
                )
            },
        ),
        (
            "اطلاعات سیستمی",
            {
                "classes": ("collapse",),
                "fields": (
                    "created_at",
                    "updated_at",
                )
            },
        ),
    )


# ============================================================
# Project members
# ============================================================

@admin.register(ProjectMember)
class ProjectMemberAdmin(admin.ModelAdmin):
    list_display = (
        "project",
        "user",
        "role",
        "is_active",
        "joined_at",
    )

    list_filter = (
        "role",
        "is_active",
    )

    search_fields = (
        "project__title",
        "project__code",
        "user__email",
        "user__first_name",
        "user__last_name",
    )

    autocomplete_fields = (
        "project",
        "user",
    )

    list_select_related = (
        "project",
        "user",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
        "joined_at",
    )

    list_per_page = 40


# ============================================================
# Project boards
# ============================================================

@admin.register(ProjectBoard)
class ProjectBoardAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "project",
        "sort_order",
        "is_default",
        "is_active",
        "created_at",
    )

    list_filter = (
        "is_default",
        "is_active",
    )

    search_fields = (
        "title",
        "description",
        "project__title",
        "project__code",
    )

    autocomplete_fields = (
        "project",
    )

    list_select_related = (
        "project",
        "project__organization",
    )

    inlines = (
        BoardColumnInline,
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )


# ============================================================
# Board columns
# ============================================================

@admin.register(BoardColumn)
class BoardColumnAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "board",
        "sort_order",
        "color",
        "is_done",
        "task_status",
        "is_active",
    )

    list_filter = (
        "task_status",
        "is_done",
        "is_active",
        "color",
    )

    search_fields = (
        "title",
        "board__title",
        "board__project__title",
        "board__project__code",
    )

    autocomplete_fields = (
        "board",
    )

    list_select_related = (
        "board",
        "board__project",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )


# ============================================================
# Tasks
# ============================================================

@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "project",
        "board",
        "column",
        "status",
        "priority",
        "start_date",
        "due_date",
        "completed_at",
    )

    list_filter = (
        "status",
        "priority",
        "project__project_type",
        "project__organization",
    )

    search_fields = (
        "title",
        "description",
        "project__title",
        "project__code",
    )

    autocomplete_fields = (
        "project",
        "board",
        "column",
        "parent",
        "created_by",
    )

    list_select_related = (
        "project",
        "project__organization",
        "board",
        "column",
        "parent",
        "created_by",
    )

    inlines = (
        TaskAssignmentInline,
        TaskDocumentInline,
    )

    readonly_fields = (
        "created_at",
        "updated_at",
        "completed_at",
    )

    date_hierarchy = "created_at"

    list_per_page = 40


# ============================================================
# Task assignments
# ============================================================

@admin.register(TaskAssignment)
class TaskAssignmentAdmin(admin.ModelAdmin):
    list_display = (
        "task",
        "user",
        "role",
        "assigned_by",
        "is_active",
        "assigned_at",
    )

    list_filter = (
        "role",
        "is_active",
    )

    search_fields = (
        "task__title",
        "task__project__title",
        "user__email",
        "assigned_by__email",
    )

    autocomplete_fields = (
        "task",
        "user",
        "assigned_by",
    )

    list_select_related = (
        "task",
        "task__project",
        "user",
        "assigned_by",
    )

    readonly_fields = (
        "assigned_at",
        "created_at",
        "updated_at",
    )


# ============================================================
# Task comments
# ============================================================

@admin.register(TaskComment)
class TaskCommentAdmin(admin.ModelAdmin):
    list_display = (
        "task",
        "user",
        "is_internal",
        "created_at",
    )

    list_filter = (
        "is_internal",
        "created_at",
    )

    search_fields = (
        "task__title",
        "task__project__title",
        "user__email",
        "content",
    )

    autocomplete_fields = (
        "task",
        "user",
    )

    list_select_related = (
        "task",
        "task__project",
        "user",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
    )


# ============================================================
# Task status history
# ============================================================

@admin.register(TaskStatusHistory)
class TaskStatusHistoryAdmin(admin.ModelAdmin):
    list_display = (
        "task",
        "previous_status",
        "new_status",
        "changed_by",
        "changed_at",
    )

    list_filter = (
        "previous_status",
        "new_status",
        "changed_at",
    )

    search_fields = (
        "task__title",
        "task__project__title",
        "changed_by__email",
        "description",
    )

    autocomplete_fields = (
        "task",
        "changed_by",
    )

    list_select_related = (
        "task",
        "task__project",
        "changed_by",
    )

    readonly_fields = (
        "changed_at",
    )

    date_hierarchy = "changed_at"


# ============================================================
# Project milestones
# ============================================================

@admin.register(ProjectMilestone)
class ProjectMilestoneAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "project",
        "status",
        "sort_order",
        "planned_start",
        "planned_end",
        "is_visible_to_client",
        "published_at",
        "updated_by",
    )

    list_filter = (
        "status",
        "is_visible_to_client",
        "project__project_type",
        "project__organization",
    )

    search_fields = (
        "title",
        "description",
        "client_description",
        "project__title",
        "project__code",
    )

    autocomplete_fields = (
        "project",
        "updated_by",
    )

    list_select_related = (
        "project",
        "project__organization",
        "updated_by",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
        "published_at",
        "completed_at",
    )

    list_per_page = 40


# ============================================================
# Milestone history
# ============================================================

@admin.register(MilestoneHistory)
class MilestoneHistoryAdmin(admin.ModelAdmin):
    list_display = (
        "milestone",
        "previous_status",
        "new_status",
        "changed_by",
        "changed_at",
    )

    list_filter = (
        "previous_status",
        "new_status",
        "changed_at",
    )

    search_fields = (
        "milestone__title",
        "milestone__project__title",
        "changed_by__email",
        "description",
    )

    autocomplete_fields = (
        "milestone",
        "changed_by",
    )

    list_select_related = (
        "milestone",
        "milestone__project",
        "changed_by",
    )

    readonly_fields = (
        "changed_at",
    )

    date_hierarchy = "changed_at"


# ============================================================
# Project activity log
# ============================================================

@admin.register(ProjectActivity)
class ProjectActivityAdmin(admin.ModelAdmin):
    list_display = (
        "project",
        "action",
        "actor",
        "created_at",
    )

    list_filter = (
        "action",
        "created_at",
    )

    search_fields = (
        "project__title",
        "project__code",
        "actor__email",
        "description",
    )

    autocomplete_fields = (
        "project",
        "actor",
    )

    list_select_related = (
        "project",
        "actor",
    )

    readonly_fields = (
        "project",
        "actor",
        "action",
        "description",
        "metadata",
        "created_at",
    )

    date_hierarchy = "created_at"

    list_per_page = 50

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(TaskDependency)
class TaskDependencyAdmin(admin.ModelAdmin):
    list_display = ("task", "depends_on", "created_by", "created_at")
    search_fields = ("task__title", "depends_on__title", "task__project__title")
    autocomplete_fields = ("task", "depends_on", "created_by")


@admin.register(ProjectTemplate)
class ProjectTemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "project_type", "brand", "is_active")
    list_filter = ("project_type", "brand", "is_active")
    search_fields = ("name", "code", "description")


@admin.register(ProjectClosureCheck)
class ProjectClosureCheckAdmin(admin.ModelAdmin):
    list_display = ("project", "title", "is_required", "is_completed", "completed_by", "completed_at")
    list_filter = ("is_required", "is_completed")
    search_fields = ("project__title", "title")
    autocomplete_fields = ("project", "completed_by")


@admin.register(ProjectDocumentLink)
class ProjectDocumentLinkAdmin(admin.ModelAdmin):
    list_display = ("project", "document", "linked_by", "created_at")
    search_fields = ("project__title", "document__title")
    autocomplete_fields = ("project", "linked_by")


@admin.register(ProjectInvoiceLink)
class ProjectInvoiceLinkAdmin(admin.ModelAdmin):
    list_display = ("project", "invoice", "linked_by", "created_at")
    search_fields = ("project__title", "invoice__invoice_number")
    autocomplete_fields = ("project", "linked_by")


@admin.register(TaskDocumentLink)
class TaskDocumentLinkAdmin(admin.ModelAdmin):
    list_display = ("task", "document", "linked_by", "created_at")
    search_fields = ("task__title", "document__title", "task__project__title")
    autocomplete_fields = ("task", "linked_by")
