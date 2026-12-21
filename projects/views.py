
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from access.models import Role, UserRole
from access.scoping import scope_queryset
from contracts.models import Contract

from .forms import (
    ProjectForm,
    ProjectMemberForm,
    ProjectBoardForm,
    BoardColumnForm,
    TaskForm,
    TaskCommentForm,
    ProjectMilestoneForm,
    TaskDependencyForm,
    ProjectClosureCheckForm,
    ProjectDocumentLinkForm,
    ProjectInvoiceLinkForm,
    TaskDocumentLinkForm,
)
User = get_user_model()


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
# Common helpers
# ============================================================

def save_model_validated(instance):
    """
    Run model validation before saving.
    """
    instance.full_clean()
    instance.save()
    return instance


def has_project_permission(user, permission, project):
    """
    Check object-level permission through the central access backend.
    """
    if not user or not user.is_authenticated or not user.is_active:
        return False

    if user.is_superuser:
        return True

    return user.has_perm(f"projects.{permission}", project)


def is_project_member(user, project):
    if not user or not user.is_authenticated:
        return False

    return ProjectMember.objects.filter(
        project=project,
        user=user,
        is_active=True,
    ).exists()


def is_task_assignee(user, task):
    if not user or not user.is_authenticated:
        return False

    return TaskAssignment.objects.filter(
        task=task,
        user=user,
        is_active=True,
    ).exists()


def can_view_project(user, project):
    return (
        has_project_permission(user, "view_project", project)
        or is_project_member(user, project)
    )


def can_view_task(user, task):
    """
    A task assignee may view that specific task.
    This does not grant access to the entire project.
    """
    return (
        can_view_project(user, task.project)
        or is_task_assignee(user, task)
    )


def require_project_permission(user, permission, project):
    if not has_project_permission(user, permission, project):
        raise PermissionDenied


def require_task_permission(user, permission, task):
    if not has_project_permission(user, permission, task):
        raise PermissionDenied


def get_visible_projects(user):
    """
    Return projects visible to the user.

    Visibility is granted through:
    - Superuser access
    - Global view_project permission
    - Organization-scoped role
    - Brand-scoped role
    - Active project membership

    Department-scoped roles do not automatically grant project access
    because Project currently has no department relation.
    """
    queryset = Project.objects.select_related(
        "organization",
        "brand",
        "customer",
        "contract",
        "manager",
        "created_by",
    )

    if not user.is_authenticated or not user.is_active:
        return queryset.none()

    if user.is_superuser:
        return queryset

    visibility_filter = Q(
        members__user=user,
        members__is_active=True,
    )

    if user.has_perm("projects.view_project"):
        return queryset.distinct()

    assignments = (
        UserRole.objects.filter(
            user=user,
            is_active=True,
            role__is_active=True,
            role__permissions__content_type__app_label="projects",
            role__permissions__codename="view_project",
        )
        .filter(
            Q(valid_from__isnull=True)
            | Q(valid_from__lte=timezone.now()),
            Q(valid_until__isnull=True)
            | Q(valid_until__gt=timezone.now()),
        )
        .select_related("role", "organization", "brand", "brand__organization")
        .distinct()
    )

    global_access = False
    organization_ids = set()
    brand_ids = set()

    for assignment in assignments:
        scope = assignment.role.scope

        if scope == Role.Scope.GLOBAL:
            global_access = True
            break

        if (
            scope == Role.Scope.ORGANIZATION
            and assignment.organization_id
            and assignment.organization.is_active
        ):
            organization_ids.add(assignment.organization_id)

        elif (
            scope == Role.Scope.BRAND and assignment.brand_id
            and assignment.brand.is_active
            and assignment.brand.organization.is_active
            and assignment.organization_id == assignment.brand.organization_id
        ):
            brand_ids.add(assignment.brand_id)

    if global_access:
        return queryset

    if organization_ids:
        visibility_filter |= Q(
            organization_id__in=organization_ids
        )

    if brand_ids:
        visibility_filter |= Q(
            brand_id__in=brand_ids
        )

    return queryset.filter(visibility_filter).distinct()


def get_project_or_404(user, pk):
    project = get_object_or_404(
        Project.objects.select_related(
            "organization",
            "brand",
            "customer",
            "contract",
            "manager",
            "created_by",
        ),
        pk=pk,
    )

    if not can_view_project(user, project):
        raise Http404

    return project


def get_task_or_404(pk):
    return get_object_or_404(
        Task.objects.select_related(
            "project",
            "project__organization",
            "project__brand",
            "project__manager",
            "board",
            "column",
            "parent",
            "created_by",
        ),
        pk=pk,
    )


def record_activity(project, actor, action, description="", metadata=None):
    return ProjectActivity.objects.create(
        project=project,
        actor=actor if actor and actor.is_authenticated else None,
        action=action,
        description=description,
        metadata=metadata or {},
    )


def project_accepts_task_changes(project):
    """Completed/closed projects are read-only until a manager reopens them."""
    return project.status not in [Project.Status.COMPLETED, Project.Status.CLOSED]


def task_project_read_only_response(request, project, *, json_response=False):
    message = "این پروژه در وضعیت انجام‌شده یا مختومه است. برای تغییر وظایف، ابتدا مدیر پروژه باید وضعیت آن را به حالت فعال یا در حال اجرا برگرداند."
    if json_response:
        return JsonResponse({"ok": False, "error": message}, status=409)
    messages.error(request, message)
    return redirect("projects:project_detail", pk=project.pk)


def sync_task_assignees(task, users, assigned_by, role=TaskAssignment.Role.RESPONSIBLE):
    """Synchronize one assignment role without deleting historical assignments."""
    selected_ids = {user.pk for user in users}
    existing_assignments = {
        assignment.user_id: assignment
        for assignment in TaskAssignment.objects.filter(task=task)
    }
    for user_id, assignment in existing_assignments.items():
        if assignment.role == role and user_id not in selected_ids and assignment.is_active:
            assignment.is_active = False
            assignment.save(update_fields=["is_active", "updated_at"])
    for user in users:
        assignment = existing_assignments.get(user.pk)
        if assignment:
            changed_fields = []
            if not assignment.is_active:
                assignment.is_active = True
                changed_fields.append("is_active")
            if assignment.role != role:
                assignment.role = role
                changed_fields.append("role")
            if assigned_by and assignment.assigned_by_id != assigned_by.pk:
                assignment.assigned_by = assigned_by
                changed_fields.append("assigned_by")
            if changed_fields:
                assignment.save(update_fields=changed_fields + ["updated_at"])
        else:
            TaskAssignment.objects.create(task=task, user=user, role=role, assigned_by=assigned_by, is_active=True)


def task_assignment_snapshot(task):
    """Return active task assignments as stable, audit-friendly data."""
    role_labels = dict(TaskAssignment.Role.choices)
    assignments = task.assignments.filter(is_active=True).select_related("user").order_by("user_id")
    return {
        item.user_id: {
            "user_id": item.user_id,
            "user": str(item.user),
            "role": item.role,
            "role_label": str(role_labels.get(item.role, item.role)),
        }
        for item in assignments
    }


def describe_assignment_changes(before, after):
    """Describe added, removed, and role-changed active assignments."""
    changes = []
    for user_id in sorted(set(before) | set(after)):
        old = before.get(user_id)
        new = after.get(user_id)
        if old == new:
            continue
        if old is None:
            kind = "added"
            label = f"{new['user']} به‌عنوان {new['role_label']} اضافه شد"
        elif new is None:
            kind = "removed"
            label = f"تخصیص {old['user']} ({old['role_label']}) غیرفعال شد"
        else:
            kind = "role_changed"
            label = f"نقش {new['user']} از {old['role_label']} به {new['role_label']} تغییر کرد"
        changes.append({"user_id": user_id, "change": kind, "before": old, "after": new, "label": label})
    return changes


def update_project_manager_membership(project, old_manager_id, new_manager):
    """
    Keep manager membership synchronized with Project.manager.
    """
    if old_manager_id and old_manager_id != getattr(new_manager, "pk", None):
        ProjectMember.objects.filter(
            project=project,
            user_id=old_manager_id,
            role=ProjectMember.Role.MANAGER,
        ).update(is_active=False)

    if new_manager:
        membership, created = ProjectMember.objects.get_or_create(
            project=project,
            user=new_manager,
            defaults={
                "role": ProjectMember.Role.MANAGER,
                "is_active": True,
            },
        )

        if not created:
            membership.role = ProjectMember.Role.MANAGER
            membership.is_active = True
            membership.save(update_fields=["role", "is_active", "updated_at"])


def record_milestone_changes(
    milestone,
    old_status,
    old_visibility,
    actor,
):
    """
    Record status and publication changes in milestone history.
    """
    new_status = milestone.status
    new_visibility = milestone.is_visible_to_client

    if old_status != new_status:
        MilestoneHistory.objects.create(
            milestone=milestone,
            previous_status=old_status,
            new_status=new_status,
            changed_by=actor,
            description="تغییر وضعیت مرحله پروژه",
        )

    if old_visibility != new_visibility:
        action = (
            "انتشار مرحله برای مشتری"
            if new_visibility
            else "لغو انتشار مرحله برای مشتری"
        )

        MilestoneHistory.objects.create(
            milestone=milestone,
            previous_status=new_status,
            new_status=new_status,
            changed_by=actor,
            description=action,
        )

        record_activity(
            milestone.project,
            actor,
            "milestone_visibility_changed",
            action,
            {
                "milestone_id": milestone.pk,
                "is_visible_to_client": new_visibility,
            },
        )


# ============================================================
# Workflow helpers
# ============================================================

DEFAULT_COLUMNS = [
    ("backlog", "در صف", "slate", False),
    ("todo", "برای انجام", "blue", False),
    ("in_progress", "در حال انجام", "amber", False),
    ("review", "در انتظار بررسی", "violet", False),
    ("blocked", "مسدود", "rose", False),
    ("done", "انجام‌شده", "emerald", True),
]


def ensure_default_board(project):
    board = project.boards.filter(is_default=True, is_active=True).first()
    if not board:
        board = project.boards.filter(is_active=True).first()
    if not board:
        board = ProjectBoard.objects.create(project=project, title="برد اصلی", is_default=True)
    if not board.columns.exists():
        for index, (status, title, color, is_done) in enumerate(DEFAULT_COLUMNS):
            BoardColumn.objects.create(
                board=board, title=title, color=color, sort_order=index,
                is_done=is_done, task_status=status,
            )
    return board


def ensure_closure_checklist(project):
    defaults = [
        ("تحویل خروجی‌ها به مشتری یا واحد درخواست‌کننده", "فایل‌ها و خروجی‌های نهایی تحویل و دریافت آن ثبت شده باشد."),
        ("تأیید نهایی خروجی‌ها", "تأیید مدیر پروژه یا کارفرما ثبت شده باشد."),
        ("تعیین تکلیف مالی", "فاکتورها، دریافت‌ها، پرداخت‌ها و مانده حساب بررسی شده باشد."),
        ("تکمیل اسناد و مستندات", "قرارداد، صورت‌جلسه‌ها و مستندات نهایی بایگانی شده باشد."),
        ("ثبت گزارش پایانی و درس‌آموخته‌ها", "گزارش جمع‌بندی و نکات قابل استفاده برای پروژه‌های بعدی ثبت شده باشد."),
    ]
    for index, (title, description) in enumerate(defaults):
        ProjectClosureCheck.objects.get_or_create(
            project=project, title=title,
            defaults={"description": description, "sort_order": index, "is_required": True},
        )


def apply_project_template(project, template, actor):
    structure = template.structure or {}
    board = ensure_default_board(project)
    for index, stage_data in enumerate(structure.get("milestones", [])):
        milestone = ProjectMilestone.objects.create(
            project=project,
            title=(stage_data.get("title") or f"مرحله {index + 1}")[:150],
            description=stage_data.get("description", ""),
            sort_order=index,
            updated_by=actor,
        )
        for task_index, task_data in enumerate(stage_data.get("tasks", [])):
            status = task_data.get("status", Task.Status.TODO)
            column = board.columns.filter(task_status=status, is_active=True).first()
            task = Task.objects.create(
                project=project, board=board, column=column, milestone=milestone,
                title=(task_data.get("title") or "وظیفه جدید")[:200],
                description=task_data.get("description", ""),
                status=status if status in dict(Task.Status.choices) else Task.Status.TODO,
                priority=task_data.get("priority", Task.Priority.NORMAL),
                sort_order=task_index, created_by=actor,
            )
            if project.manager_id:
                TaskAssignment.objects.get_or_create(
                    task=task, user=project.manager,
                    defaults={"assigned_by": actor, "role": TaskAssignment.Role.RESPONSIBLE},
                )
    project.refresh_progress()


# ============================================================
# Dashboard
# ============================================================

@login_required
def dashboard(request):
    projects = get_visible_projects(request.user).filter(is_archived=False)

    total_projects = projects.count()

    active_projects = projects.filter(
        status=Project.Status.ACTIVE
    ).count()

    completed_projects = projects.filter(
        status__in=[Project.Status.COMPLETED, Project.Status.CLOSED]
    ).count()

    on_hold_projects = projects.filter(
        status=Project.Status.ON_HOLD
    ).count()

    my_projects = projects.filter(
        Q(manager=request.user)
        | Q(
            members__user=request.user,
            members__is_active=True,
        )
    ).distinct()

    my_tasks = Task.objects.filter(
        Q(assignments__user=request.user, assignments__is_active=True)
        | Q(created_by=request.user),
        project__in=projects,
    ).exclude(
        status__in=[
            Task.Status.DONE,
            Task.Status.CANCELLED,
        ]
    ).select_related(
        "project",
        "project__organization",
    ).distinct()

    recent_projects = list(projects.order_by("-updated_at")[:8])
    for project in recent_projects:
        project.calculated_progress = project.calculate_progress()
    overdue_tasks = my_tasks.filter(due_date__lt=timezone.localdate()).order_by("due_date")[:8]

    context = {
        "total_projects": total_projects,
        "active_projects": active_projects,
        "completed_projects": completed_projects,
        "on_hold_projects": on_hold_projects,
        "my_projects": my_projects[:8],
        "my_tasks": my_tasks[:10],
        "recent_projects": recent_projects,
        "overdue_tasks": overdue_tasks,
        "my_open_tasks_count": my_tasks.count(),
        "overdue_tasks_count": overdue_tasks.count(),
        "today": timezone.localdate(),
    }

    return render(request, "projects/dashboard.html", context)


# ============================================================
# Project CRUD
# ============================================================

@login_required
def project_list(request):
    projects = get_visible_projects(request.user).filter(is_archived=False)

    search = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    project_type = request.GET.get("project_type", "").strip()

    if search:
        projects = projects.filter(
            Q(code__icontains=search)
            | Q(title__icontains=search)
            | Q(description__icontains=search)
            | Q(organization__name__icontains=search)
            | Q(brand__name__icontains=search)
            | Q(customer__display_name__icontains=search)
        )

    if status:
        projects = projects.filter(status=status)

    if project_type:
        projects = projects.filter(project_type=project_type)

    project_rows = list(projects.order_by("-created_at"))
    for project in project_rows:
        project.calculated_progress = project.calculate_progress()

    context = {
        "projects": project_rows,
        "search": search,
        "selected_status": status,
        "selected_project_type": project_type,
        "status_choices": Project.Status.choices,
        "project_type_choices": Project.Type.choices,
    }

    return render(request, "projects/project_list.html", context)


@login_required
def project_create(request):
    if request.method == "POST":
        form = ProjectForm(
            request.POST,
            current_user=request.user,
        )

        if form.is_valid():
            organization = form.cleaned_data["organization"]
            brand = form.cleaned_data.get("brand")

            allowed = (
                request.user.is_superuser
                or request.user.has_perm(
                    "projects.add_project",
                    organization,
                )
                or (
                    brand is not None
                    and request.user.has_perm(
                        "projects.add_project",
                        brand,
                    )
                )
            )

            if not allowed:
                raise PermissionDenied

            with transaction.atomic():
                project = form.save(commit=False)
                project.created_by = request.user

                old_manager_id = None

                save_model_validated(project)

                update_project_manager_membership(
                    project,
                    old_manager_id,
                    project.manager,
                )

                ensure_default_board(project)
                selected_template = form.cleaned_data.get("template")
                if selected_template:
                    apply_project_template(project, selected_template, request.user)
                ensure_closure_checklist(project)
                record_activity(
                    project,
                    request.user,
                    "project_created",
                    "پروژه ایجاد شد.",
                    {
                        "project_type": project.project_type,
                        "code": project.code,
                    },
                )

            messages.success(request, "پروژه با موفقیت ایجاد شد.")
            return redirect("projects:project_detail", pk=project.pk)

    else:
        initial = {}
        contract_id = request.GET.get("contract", "").strip()
        if contract_id.isdigit():
            visible_contracts = scope_queryset(
                Contract.objects.filter(is_active=True, status__in=[Contract.Status.APPROVED, Contract.Status.ACTIVE]),
                request.user,
                "projects.add_project",
            )
            source_contract = get_object_or_404(visible_contracts, pk=int(contract_id))
            client_party = source_contract.contract_parties.filter(
                is_active=True, role="client", is_primary=True
            ).select_related("party").first()
            initial = {
                "organization": source_contract.organization_id,
                "brand": source_contract.brand_id,
                "contract": source_contract.pk,
                "project_type": Project.Type.CLIENT,
                "title": f"اجرای قرارداد {source_contract.title}",
            }
            if client_party:
                initial["customer"] = client_party.party_id
        form = ProjectForm(current_user=request.user, initial=initial)

    return render(
        request,
        "projects/project_form.html",
        {
            "form": form,
            "page_title": "ایجاد پروژه جدید",
            "submit_label": "ایجاد پروژه",
        },
    )


@login_required
def project_detail(request, pk):
    project = get_project_or_404(request.user, pk)

    tasks = project.tasks.select_related(
        "board",
        "column",
        "parent",
        "milestone",
        "created_by",
    ).prefetch_related(
        "assignments__user",
    )

    milestones = project.milestones.exclude(
        status=ProjectMilestone.Status.CANCELLED
    ).annotate(
        milestone_task_count=Count(
            "tasks",
            filter=~Q(tasks__status=Task.Status.CANCELLED),
            distinct=True,
        ),
        milestone_done_count=Count(
            "tasks",
            filter=Q(tasks__status=Task.Status.DONE),
            distinct=True,
        ),
        milestone_open_count=Count(
            "tasks",
            filter=~Q(tasks__status__in=[Task.Status.DONE, Task.Status.CANCELLED]),
            distinct=True,
        ),
    )

    today = timezone.localdate()
    for milestone in milestones:
        milestone.calculated_progress = (
            round(milestone.milestone_done_count / milestone.milestone_task_count * 100)
            if milestone.milestone_task_count
            else 0
        )
        milestone.is_overdue = bool(
            milestone.planned_end
            and milestone.planned_end < today
            and milestone.status not in [
                ProjectMilestone.Status.COMPLETED,
                ProjectMilestone.Status.CANCELLED,
            ]
        )

    members = project.members.filter(
        is_active=True
    ).select_related("user")

    boards = project.boards.filter(
        is_active=True
    ).prefetch_related("columns")

    activity_queryset = project.activities.select_related("actor").order_by("-created_at", "-pk")
    activity_page = Paginator(activity_queryset, 20).get_page(request.GET.get("activity_page"))

    context = {
        "project": project,
        "tasks": tasks,
        "milestones": milestones,
        "members": members,
        "boards": boards,
        "activities": activity_page.object_list,
        "activity_page": activity_page,
        "project_documents": project.document_links.select_related("document"),
        "project_invoices": project.invoice_links.select_related("invoice"),
        "can_change_project": has_project_permission(
            request.user,
            "change_project",
            project,
        ),
        "can_delete_project": has_project_permission(
            request.user,
            "delete_project",
            project,
        ),
        "can_create_invoice": request.user.has_perm("finance.add_invoice", project),
        "can_add_task": has_project_permission(
            request.user,
            "add_task",
            project,
        ),
        "can_add_member": has_project_permission(
            request.user,
            "add_projectmember",
            project,
        ),
        "can_manage": has_project_permission(request.user, "change_project", project),
        "can_manage_milestones": has_project_permission(request.user, "change_project", project),
        "can_manage_members": has_project_permission(request.user, "add_projectmember", project),
        "next_action": project.get_next_action(),
        "calculated_progress": project.calculate_progress(),
    }

    return render(
        request,
        "projects/project_detail.html",
        context,
    )


@login_required
def project_update(request, pk):
    project = get_project_or_404(request.user, pk)
    require_project_permission(
        request.user,
        "change_project",
        project,
    )

    old_manager_id = project.manager_id

    if request.method == "POST":
        form = ProjectForm(
            request.POST,
            instance=project,
            current_user=request.user,
        )

        if form.is_valid():
            with transaction.atomic():
                updated_project = form.save(commit=False)
                save_model_validated(updated_project)

                update_project_manager_membership(
                    updated_project,
                    old_manager_id,
                    updated_project.manager,
                )

                record_activity(
                    updated_project,
                    request.user,
                    "project_updated",
                    "اطلاعات پروژه ویرایش شد.",
                )

            messages.success(request, "پروژه با موفقیت ویرایش شد.")
            return redirect(
                "projects:project_detail",
                pk=project.pk,
            )

    else:
        form = ProjectForm(
            instance=project,
            current_user=request.user,
        )

    return render(
        request,
        "projects/project_form.html",
        {
            "form": form,
            "project": project,
            "page_title": "ویرایش پروژه",
            "submit_label": "ذخیره تغییرات",
        },
    )


@login_required
def project_delete(request, pk):
    project = get_project_or_404(request.user, pk)

    require_project_permission(
        request.user,
        "delete_project",
        project,
    )

    if request.method == "POST":
        project.is_archived = True
        project.archived_at = timezone.now()
        project.save(update_fields=["is_archived", "archived_at", "updated_at"])
        record_activity(project, request.user, "project_archived", "پروژه به بایگانی منتقل شد.")
        messages.success(request, "پروژه به بایگانی منتقل شد؛ اطلاعات آن حذف نشده است.")
        return redirect("projects:project_list")

    return render(
        request,
        "projects/project_confirm_delete.html",
        {"project": project},
    )


# ============================================================
# Project members
# ============================================================

@login_required
def member_add(request, project_pk):
    project = get_project_or_404(request.user, project_pk)

    require_project_permission(
        request.user,
        "add_projectmember",
        project,
    )

    if request.method == "POST":
        form = ProjectMemberForm(
            request.POST,
            project=project,
        )

        if form.is_valid():
            with transaction.atomic():
                member = form.save(commit=False)
                member.project = project
                existing_member = ProjectMember.objects.select_for_update().filter(
                    project=project, user=member.user
                ).first()
                was_active = bool(existing_member and existing_member.is_active)
                if existing_member:
                    existing_member.role = member.role
                    existing_member.is_active = True
                    existing_member.save(update_fields=["role", "is_active", "updated_at"])
                    member = existing_member
                else:
                    save_model_validated(member)

                action = "member_role_updated" if was_active else "member_reactivated" if existing_member else "member_added"
                description = (
                    f"نقش عضو پروژه به‌روزرسانی شد: {member.user}"
                    if was_active else f"عضویت کاربر در پروژه فعال شد: {member.user}"
                )
                record_activity(
                    project,
                    request.user,
                    action,
                    description,
                    {"user_id": member.user_id, "role": member.role},
                )

            messages.success(request, "عضو با موفقیت اضافه شد.")
            return redirect(
                "projects:project_detail",
                pk=project.pk,
            )

    else:
        form = ProjectMemberForm(project=project)

    return render(
        request,
        "projects/member_form.html",
        {
            "form": form,
            "project": project,
            "page_title": "افزودن عضو پروژه",
        },
    )


@login_required
@require_POST
def member_remove(request, project_pk, member_pk):
    project = get_project_or_404(request.user, project_pk)

    require_project_permission(
        request.user,
        "delete_projectmember",
        project,
    )

    member = get_object_or_404(
        ProjectMember,
        pk=member_pk,
        project=project,
    )

    if member.role == ProjectMember.Role.MANAGER:
        if project.manager_id == member.user_id:
            messages.error(
                request,
                "ابتدا مدیر پروژه را تغییر دهید؛ سپس می‌توانید عضویت او را حذف کنید.",
            )
            return redirect(
                "projects:project_detail",
                pk=project.pk,
            )

    with transaction.atomic():
        member.is_active = False
        member.save(update_fields=["is_active", "updated_at"])

        # A person who is no longer an active project member must not remain
        # an active assignee. Keep assignment rows for history; only deactivate.
        affected_assignments = list(
            TaskAssignment.objects.select_for_update()
            .filter(task__project=project, user_id=member.user_id, is_active=True)
            .select_related("task")
        )
        affected_task_ids = []
        for assignment in affected_assignments:
            assignment.is_active = False
            assignment.save(update_fields=["is_active", "updated_at"])
            affected_task_ids.append(assignment.task_id)

        record_activity(
            project,
            request.user,
            "member_removed",
            f"عضویت کاربر {member.user} غیرفعال شد؛ تخصیص فعال او از {len(affected_assignments)} مورد نیز غیرفعال شد.",
            {
                "user_id": member.user_id,
                "deactivated_assignment_count": len(affected_assignments),
                "affected_task_ids": affected_task_ids,
            },
        )

    messages.success(request, "عضویت کاربر غیرفعال شد.")

    return redirect(
        "projects:project_detail",
        pk=project.pk,
    )


# ============================================================
# Tasks
# ============================================================

@login_required
def task_list(request, project_pk):
    project = get_project_or_404(request.user, project_pk)

    tasks = project.tasks.select_related(
        "board",
        "column",
        "parent",
        "created_by",
    ).prefetch_related(
        "assignments__user",
    )

    if not has_project_permission(
        request.user,
        "view_task",
        project,
    ) and not is_project_member(request.user, project):
        tasks = tasks.filter(
            assignments__user=request.user,
            assignments__is_active=True,
        ).distinct()

    status = request.GET.get("status", "").strip()
    search = request.GET.get("q", "").strip()

    if status:
        tasks = tasks.filter(status=status)

    priority = request.GET.get("priority", "").strip()
    board_id = request.GET.get("board", "").strip()
    assignee_id = request.GET.get("assignee", "").strip()
    if assignee_id.isdigit():
        tasks = tasks.filter(assignments__user_id=int(assignee_id), assignments__is_active=True).distinct()
    if priority:
        tasks = tasks.filter(priority=priority)
    if board_id.isdigit():
        tasks = tasks.filter(board_id=int(board_id))

    if search:
        tasks = tasks.filter(
            Q(title__icontains=search)
            | Q(description__icontains=search)
        )

    return render(
        request,
        "projects/task_list.html",
        {
            "project": project,
            "tasks": tasks,
            "status_choices": Task.Status.choices,
            "priority_choices": Task.Priority.choices,
            "boards": project.boards.filter(is_active=True),
            "assignees": User.objects.filter(project_memberships__project=project, project_memberships__is_active=True, is_active=True).distinct().order_by("email"),
            "selected_assignee": assignee_id,
            "can_add_task": has_project_permission(request.user, "add_task", project),
            "selected_status": status,
            "selected_priority": priority,
            "selected_board": board_id,
            "search": search,
        },
    )


@login_required
def task_create(request, project_pk):
    project = get_project_or_404(request.user, project_pk)
    if not project_accepts_task_changes(project):
        return task_project_read_only_response(request, project)

    require_project_permission(
        request.user,
        "add_task",
        project,
    )
    ensure_default_board(project)

    if request.method == "POST":
        form = TaskForm(
            request.POST,
            project=project,
        )

        if form.is_valid():
            with transaction.atomic():
                task = form.save(commit=False)
                task.project = project
                task.created_by = request.user
                if not task.board_id:
                    task.board = project.boards.filter(is_default=True, is_active=True).first() or project.boards.filter(is_active=True).first()
                if task.board_id and not task.column_id:
                    task.column = task.board.columns.filter(is_active=True).order_by("sort_order", "id").first()
                if task.column_id and task.column.task_status:
                    task.status = task.column.task_status
                save_model_validated(task)

                sync_task_assignees(task, form.cleaned_data.get("assignees", []), request.user, TaskAssignment.Role.RESPONSIBLE)
                sync_task_assignees(task, form.cleaned_data.get("contributors", []), request.user, TaskAssignment.Role.CONTRIBUTOR)
                sync_task_assignees(task, form.cleaned_data.get("reviewers", []), request.user, TaskAssignment.Role.REVIEWER)

                project.refresh_progress()
                record_activity(
                    project,
                    request.user,
                    "task_created",
                    f"تسک جدید ایجاد شد: {task.title}",
                    {"task_id": task.pk},
                )

            messages.success(request, "تسک با موفقیت ایجاد شد.")
            return redirect(
                "projects:task_detail",
                pk=task.pk,
            )

    else:
        initial = {}
        parent_id = request.GET.get("parent")
        if parent_id and parent_id.isdigit():
            initial["parent"] = project.tasks.filter(pk=int(parent_id)).first()
        form = TaskForm(project=project, initial=initial)

    return render(
        request,
        "projects/task_form.html",
        {
            "form": form,
            "project": project,
            "page_title": "ایجاد تسک جدید",
            "submit_label": "ایجاد تسک",
        },
    )


@login_required
def task_detail(request, pk):
    task = get_task_or_404(pk)

    if not can_view_task(request.user, task):
        raise Http404

    comments = task.comments.select_related(
        "user"
    ).filter(
        is_internal=True,
    )

    if request.method == "POST":
        if not project_accepts_task_changes(task.project):
            return task_project_read_only_response(request, task.project)
        if not (
            has_project_permission(
                request.user,
                "change_task",
                task,
            )
            or is_task_assignee(request.user, task)
        ):
            raise PermissionDenied

        comment_form = TaskCommentForm(request.POST)

        if comment_form.is_valid():
            comment = comment_form.save(commit=False)
            comment.task = task
            comment.user = request.user
            comment.is_internal = True
            comment.save()

            record_activity(
                task.project,
                request.user,
                "task_comment_added",
                f"یادداشت داخلی برای تسک «{task.title}» ثبت شد.",
                {"task_id": task.pk, "comment_id": comment.pk},
            )

            messages.success(request, "یادداشت ثبت شد.")
            return redirect(
                "projects:task_detail",
                pk=task.pk,
            )

    else:
        comment_form = TaskCommentForm()

    context = {
        "task": task,
        "project": task.project,
        "comments": comments,
        "comment_form": comment_form,
        "form": comment_form,
        "history": task.status_history.select_related("changed_by"),
        "dependencies": task.dependencies.select_related("depends_on"),
        "dependents": task.blocks.select_related("task"),
        "subtasks": task.subtasks.select_related("milestone").prefetch_related("assignments__user"),
        "task_documents": task.document_links.select_related("document"),
        "can_comment": has_project_permission(request.user, "change_task", task) or is_task_assignee(request.user, task),
        "can_update_status": has_project_permission(request.user, "change_task", task) or is_task_assignee(request.user, task),
        "assignments": task.assignments.filter(
            is_active=True
        ).select_related("user"),
        "can_change_task": has_project_permission(
            request.user,
            "change_task",
            task,
        ),
        "can_delete_task": has_project_permission(
            request.user,
            "delete_task",
            task,
        ),
        "can_edit": has_project_permission(request.user, "change_task", task),
        "can_override_dependencies": has_project_permission(request.user, "change_project", task.project),
        "project_read_only": not project_accepts_task_changes(task.project),
    }

    return render(
        request,
        "projects/task_detail.html",
        context,
    )


@login_required
def task_update(request, pk):
    task = get_task_or_404(pk)

    require_task_permission(
        request.user,
        "change_task",
        task,
    )
    if not project_accepts_task_changes(task.project):
        return task_project_read_only_response(request, task.project)

    old_status = task.status

    if request.method == "POST":
        form = TaskForm(
            request.POST,
            instance=task,
            project=task.project,
        )

        if form.is_valid():
            with transaction.atomic():
                assignments_before = task_assignment_snapshot(task)
                updated_task = form.save(commit=False)
                if updated_task.column_id and updated_task.column.task_status:
                    updated_task.status = updated_task.column.task_status
                save_model_validated(updated_task)

                sync_task_assignees(updated_task, form.cleaned_data.get("assignees", []), request.user, TaskAssignment.Role.RESPONSIBLE)
                sync_task_assignees(updated_task, form.cleaned_data.get("contributors", []), request.user, TaskAssignment.Role.CONTRIBUTOR)
                sync_task_assignees(updated_task, form.cleaned_data.get("reviewers", []), request.user, TaskAssignment.Role.REVIEWER)

                if old_status != updated_task.status:
                    TaskStatusHistory.objects.create(
                        task=updated_task,
                        previous_status=old_status,
                        new_status=updated_task.status,
                        changed_by=request.user,
                        description="تغییر وضعیت از فرم ویرایش تسک",
                    )

                    if updated_task.status == Task.Status.DONE:
                        updated_task.completed_at = timezone.now()
                    elif old_status == Task.Status.DONE:
                        updated_task.completed_at = None

                    updated_task.save(
                        update_fields=["completed_at", "updated_at"]
                    )

                updated_task.project.refresh_progress()
                assignments_after = task_assignment_snapshot(updated_task)
                assignment_changes = describe_assignment_changes(assignments_before, assignments_after)
                activity_description = f"تسک ویرایش شد: {updated_task.title}"
                if assignment_changes:
                    activity_description += "؛ تغییر در تخصیص اعضا: " + "؛ ".join(
                        item["label"] for item in assignment_changes
                    )
                record_activity(
                    updated_task.project,
                    request.user,
                    "task_updated",
                    activity_description,
                    {
                        "task_id": updated_task.pk,
                        "assignment_changes": assignment_changes,
                        "status_changed": old_status != updated_task.status,
                        "previous_status": old_status,
                        "new_status": updated_task.status,
                    },
                )

            messages.success(request, "تسک با موفقیت ویرایش شد.")
            return redirect(
                "projects:task_detail",
                pk=task.pk,
            )

    else:
        form = TaskForm(
            instance=task,
            project=task.project,
        )

    return render(
        request,
        "projects/task_form.html",
        {
            "form": form,
            "task": task,
            "project": task.project,
            "page_title": "ویرایش تسک",
            "submit_label": "ذخیره تغییرات",
        },
    )


@login_required
@require_POST
def task_change_status(request, pk):
    task = get_task_or_404(pk)
    if not project_accepts_task_changes(task.project):
        return task_project_read_only_response(request, task.project)

    if not (has_project_permission(request.user, "change_task", task) or is_task_assignee(request.user, task)):
        raise PermissionDenied

    new_status = request.POST.get("status", "").strip()
    blocked_reason = request.POST.get("blocked_reason", "").strip()

    valid_statuses = {
        value for value, label in Task.Status.choices
    }

    if new_status not in valid_statuses:
        messages.error(request, "وضعیت انتخاب‌شده معتبر نیست.")
        return redirect(
            "projects:task_detail",
            pk=task.pk,
        )

    old_status = task.status

    if old_status == new_status:
        return redirect(
            "projects:task_detail",
            pk=task.pk,
        )

    unmet = [edge.depends_on.title for edge in task.dependencies.select_related("depends_on") if not edge.is_satisfied]
    override = request.POST.get("override_dependencies") == "1"
    can_override = has_project_permission(request.user, "change_project", task.project)
    if unmet and not override:
        messages.error(request, "ابتدا وظایف پیش‌نیاز را تکمیل کنید: " + "، ".join(unmet))
        return redirect("projects:task_detail", pk=task.pk)
    if unmet and override and not can_override:
        raise PermissionDenied

    with transaction.atomic():
        task.status = new_status
        if new_status == Task.Status.BLOCKED:
            if not blocked_reason and not task.blocked_reason:
                messages.error(request, "برای مسدود کردن وظیفه، دلیل توقف را وارد کنید.")
                return redirect("projects:task_detail", pk=task.pk)
            if blocked_reason:
                task.blocked_reason = blocked_reason
        elif new_status != Task.Status.BLOCKED:
            task.blocked_reason = ""
        if task.board_id:
            mapped_column = task.board.columns.filter(task_status=new_status, is_active=True).first()
            if mapped_column:
                task.column = mapped_column

        if new_status == Task.Status.DONE:
            task.completed_at = timezone.now()
        else:
            task.completed_at = None

        task.save(
            update_fields=[
                "status",
                "completed_at",
                "updated_at",
                "column",
                "blocked_reason",
            ]
        )
        task.project.refresh_progress()

        TaskStatusHistory.objects.create(
            task=task,
            previous_status=old_status,
            new_status=new_status,
            changed_by=request.user,
            description="تغییر وضعیت تسک" + (" با مجوز عبور از پیش‌نیازها" if unmet else ""),
        )

        record_activity(
            task.project,
            request.user,
            "task_status_changed",
            f"وضعیت تسک «{task.title}» تغییر کرد.",
            {
                "task_id": task.pk,
                "previous_status": old_status,
                "new_status": new_status,
                "dependency_override": bool(unmet and override),
                "unmet_dependencies": unmet if override else [],
            },
        )

    messages.success(request, "وضعیت تسک تغییر کرد.")

    return redirect(
        "projects:task_detail",
        pk=task.pk,
    )


@login_required
def task_delete(request, pk):
    task = get_task_or_404(pk)

    require_task_permission(
        request.user,
        "delete_task",
        task,
    )
    if not project_accepts_task_changes(task.project):
        return task_project_read_only_response(request, task.project)

    if request.method == "POST":
        project = task.project
        task_title = task.title
        task_id = task.pk
        old_status = task.status
        with transaction.atomic():
            task.status = Task.Status.CANCELLED
            task.completed_at = None
            task.save(update_fields=["status", "completed_at", "updated_at"])
            TaskStatusHistory.objects.create(
                task=task, previous_status=old_status,
                new_status=Task.Status.CANCELLED, changed_by=request.user,
                description="وظیفه لغو شد؛ سابقه و اطلاعات حفظ شد.",
            )
            record_activity(project, request.user, "task_cancelled", f"وظیفه لغو شد: {task_title}", {"task_id": task_id})
            project.refresh_progress()
        messages.success(request, "وظیفه لغو شد؛ اطلاعات آن حذف نشده است.")

        return redirect(
            "projects:task_list",
            project_pk=project.pk,
        )

    return render(
        request,
        "projects/task_confirm_delete.html",
        {"task": task, "project": task.project},
    )


# ============================================================
# Project boards and columns
# ============================================================

@login_required
def board_create(request, project_pk):
    project = get_project_or_404(request.user, project_pk)

    require_project_permission(
        request.user,
        "change_project",
        project,
    )

    if request.method == "POST":
        form = ProjectBoardForm(request.POST, project=project)

        if form.is_valid():
            with transaction.atomic():
                board = form.save(commit=False)
                board.project = project

                if board.is_default:
                    ProjectBoard.objects.filter(
                        project=project,
                        is_default=True,
                    ).update(is_default=False)

                save_model_validated(board)
                if not board.columns.exists():
                    for index, (status_value, title, color, is_done) in enumerate(DEFAULT_COLUMNS):
                        BoardColumn.objects.create(board=board, title=title, color=color, sort_order=index, is_done=is_done, task_status=status_value)

                record_activity(
                    project,
                    request.user,
                    "board_created",
                    f"برد جدید ایجاد شد: {board.title}",
                    {"board_id": board.pk},
                )

            messages.success(request, "برد با موفقیت ایجاد شد.")
            return redirect(
                "projects:project_detail",
                pk=project.pk,
            )

    else:
        form = ProjectBoardForm(project=project)

    return render(
        request,
        "projects/board_form.html",
        {
            "form": form,
            "project": project,
            "page_title": "ایجاد برد پروژه",
        },
    )


@login_required
def column_create(request, board_pk):
    board = get_object_or_404(
        ProjectBoard.objects.select_related("project"),
        pk=board_pk,
    )

    project = get_project_or_404(
        request.user,
        board.project_id,
    )

    require_project_permission(
        request.user,
        "change_project",
        project,
    )

    if request.method == "POST":
        form = BoardColumnForm(
            request.POST,
            board=board,
        )

        if form.is_valid():
            with transaction.atomic():
                column = form.save(commit=False)
                column.board = board
                save_model_validated(column)

                record_activity(
                    project,
                    request.user,
                    "board_column_created",
                    f"ستون جدید ایجاد شد: {column.title}",
                    {
                        "board_id": board.pk,
                        "column_id": column.pk,
                    },
                )

            messages.success(request, "ستون با موفقیت ایجاد شد.")
            return redirect(
                "projects:project_detail",
                pk=project.pk,
            )

    else:
        form = BoardColumnForm(board=board)

    return render(
        request,
        "projects/column_form.html",
        {
            "form": form,
            "board": board,
            "project": project,
            "page_title": "ایجاد ستون برد",
        },
    )


# ============================================================
# Board and column editing
# ============================================================

@login_required
def board_update(request, board_pk):
    board = get_object_or_404(ProjectBoard.objects.select_related("project"), pk=board_pk)
    project = get_project_or_404(request.user, board.project_id)
    require_project_permission(request.user, "change_project", project)
    if request.method == "POST":
        form = ProjectBoardForm(request.POST, instance=board, project=project)
        if form.is_valid():
            updated = form.save(commit=False)
            if not updated.is_active and board.tasks.exists():
                form.add_error("is_active", "تا زمانی که وظیفه‌ای به این برد متصل است، نمی‌توان آن را غیرفعال کرد.")
            if form.errors:
                return render(request, "projects/board_form.html", {"form": form, "project": project, "board": board, "page_title": "ویرایش برد"})
            with transaction.atomic():
                if updated.is_default:
                    ProjectBoard.objects.filter(project=project, is_default=True).exclude(pk=board.pk).update(is_default=False)
                save_model_validated(updated)
                record_activity(project, request.user, "board_updated", f"برد ویرایش شد: {updated.title}")
            messages.success(request, "برد به‌روزرسانی شد.")
            return redirect("projects:project_kanban", pk=project.pk)
    else:
        form = ProjectBoardForm(instance=board, project=project)
    return render(request, "projects/board_form.html", {"form": form, "project": project, "board": board, "page_title": "ویرایش برد"})


@login_required
def column_update(request, column_pk):
    column = get_object_or_404(BoardColumn.objects.select_related("board", "board__project"), pk=column_pk)
    project = get_project_or_404(request.user, column.board.project_id)
    require_project_permission(request.user, "change_project", project)
    if request.method == "POST":
        form = BoardColumnForm(request.POST, instance=column, board=column.board)
        if form.is_valid():
            updated = form.save(commit=False)
            if column.tasks.exclude(status=Task.Status.CANCELLED).exists() and not updated.is_active:
                form.add_error(None, "تا زمانی که وظیفه فعالی در این ستون است، نمی‌توان آن را غیرفعال کرد.")
            elif column.tasks.exclude(status=Task.Status.CANCELLED).exists() and column.task_status and updated.task_status != column.task_status:
                form.add_error(None, "برای تغییر نگاشت یک ستون دارای وظیفه، ابتدا وظایف آن را به ستون دیگری منتقل کنید.")
            if form.errors:
                return render(request, "projects/column_form.html", {"form": form, "project": project, "board": column.board, "page_title": "ویرایش ستون"})
            save_model_validated(updated)
            record_activity(project, request.user, "board_column_updated", f"ستون برد ویرایش شد: {updated.title}")
            messages.success(request, "ستون به‌روزرسانی شد.")
            return redirect("projects:project_kanban", pk=project.pk)
    else:
        form = BoardColumnForm(instance=column, board=column.board)
    return render(request, "projects/column_form.html", {"form": form, "project": project, "board": column.board, "page_title": "ویرایش ستون"})


# ============================================================
# Project milestones
# ============================================================

@login_required
def milestone_create(request, project_pk):
    project = get_project_or_404(request.user, project_pk)

    require_project_permission(
        request.user,
        "change_project",
        project,
    )

    if request.method == "POST":
        form = ProjectMilestoneForm(
            request.POST,
            project=project,
        )

        if form.is_valid():
            with transaction.atomic():
                milestone = form.save(commit=False)
                milestone.project = project
                milestone.updated_by = request.user

                if milestone.is_visible_to_client:
                    if project.project_type != Project.Type.CLIENT:
                        raise PermissionDenied
                    milestone.published_at = timezone.now()

                milestone.completed_at = (
                    timezone.now()
                    if milestone.status == ProjectMilestone.Status.COMPLETED
                    else None
                )
                save_model_validated(milestone)

                MilestoneHistory.objects.create(
                    milestone=milestone,
                    previous_status="",
                    new_status=milestone.status,
                    changed_by=request.user,
                    description="مرحله جدید ایجاد شد.",
                )

                record_activity(
                    project,
                    request.user,
                    "milestone_created",
                    f"مرحله جدید ایجاد شد: {milestone.title}",
                    {
                        "milestone_id": milestone.pk,
                        "is_visible_to_client": milestone.is_visible_to_client,
                    },
                )

            messages.success(request, "مرحله پروژه ایجاد شد.")
            return redirect(
                "projects:project_detail",
                pk=project.pk,
            )

    else:
        form = ProjectMilestoneForm(project=project)

    return render(
        request,
        "projects/milestone_form.html",
        {
            "form": form,
            "project": project,
            "page_title": "افزودن مرحله پروژه",
        },
    )


@login_required
def milestone_update(request, pk):
    milestone = get_object_or_404(
        ProjectMilestone.objects.select_related("project"),
        pk=pk,
    )

    project = get_project_or_404(
        request.user,
        milestone.project_id,
    )

    require_project_permission(
        request.user,
        "change_project",
        project,
    )

    old_status = milestone.status
    old_visibility = milestone.is_visible_to_client

    if request.method == "POST":
        form = ProjectMilestoneForm(
            request.POST,
            instance=milestone,
            project=project,
        )

        if form.is_valid():
            requested_status = form.cleaned_data.get("status")
            if (
                requested_status == ProjectMilestone.Status.COMPLETED
                and milestone.has_open_tasks()
            ):
                form.add_error(
                    "status",
                    "تا زمانی که وظایف باز این مرحله تعیین تکلیف نشده‌اند، امکان تکمیل مرحله وجود ندارد.",
                )

        if request.method == "POST" and form.is_valid():
            with transaction.atomic():
                updated_milestone = form.save(commit=False)
                updated_milestone.updated_by = request.user

                if (
                    updated_milestone.is_visible_to_client
                    and project.project_type != Project.Type.CLIENT
                ):
                    raise PermissionDenied

                if updated_milestone.is_visible_to_client:
                    if not old_visibility or not milestone.published_at:
                        updated_milestone.published_at = timezone.now()
                else:
                    updated_milestone.published_at = None

                if updated_milestone.status == ProjectMilestone.Status.COMPLETED:
                    if old_status != ProjectMilestone.Status.COMPLETED or not milestone.completed_at:
                        updated_milestone.completed_at = timezone.now()
                else:
                    updated_milestone.completed_at = None

                save_model_validated(updated_milestone)

                record_milestone_changes(
                    updated_milestone,
                    old_status,
                    old_visibility,
                    request.user,
                )

                record_activity(
                    project,
                    request.user,
                    "milestone_updated",
                    f"مرحله ویرایش شد: {updated_milestone.title}",
                    {"milestone_id": updated_milestone.pk},
                )

            messages.success(request, "مرحله پروژه ویرایش شد.")
            return redirect(
                "projects:project_detail",
                pk=project.pk,
            )

    else:
        form = ProjectMilestoneForm(
            instance=milestone,
            project=project,
        )

    return render(
        request,
        "projects/milestone_form.html",
        {
            "form": form,
            "project": project,
            "milestone": milestone,
            "page_title": "ویرایش مرحله پروژه",
        },
    )


@login_required
def milestone_delete(request, pk):
    milestone = get_object_or_404(
        ProjectMilestone.objects.select_related("project"),
        pk=pk,
    )

    project = get_project_or_404(
        request.user,
        milestone.project_id,
    )

    require_project_permission(
        request.user,
        "change_project",
        project,
    )

    if request.method == "POST":
        title = milestone.title
        old_status = milestone.status
        old_visibility = milestone.is_visible_to_client
        milestone.status = ProjectMilestone.Status.CANCELLED
        milestone.completed_at = None
        milestone.is_visible_to_client = False
        milestone.published_at = None
        milestone.updated_by = request.user
        with transaction.atomic():
            milestone.save(update_fields=["status", "completed_at", "is_visible_to_client", "published_at", "updated_by", "updated_at"])
            record_milestone_changes(milestone, old_status, old_visibility, request.user)
            record_activity(project, request.user, "milestone_cancelled", f"مرحله لغو شد: {title}", {"milestone_id": milestone.pk})
        messages.success(request, "مرحله لغو شد؛ سوابق و وظایف مرتبط حفظ شدند.")

        return redirect(
            "projects:project_detail",
            pk=project.pk,
        )

    return render(
        request,
        "projects/milestone_confirm_delete.html",
        {
            "milestone": milestone,
            "project": project,
        },
    )


# ============================================================
# Kanban board and project workflow
# ============================================================

@login_required
def project_kanban(request, pk):
    project = get_project_or_404(request.user, pk)
    board = ensure_default_board(project)
    board_id = request.GET.get("board")
    if board_id:
        board = get_object_or_404(project.boards.filter(is_active=True), pk=board_id)
    columns = board.columns.filter(is_active=True).prefetch_related(
        "tasks__assignments__user", "tasks__milestone"
    )
    unassigned_tasks = project.tasks.filter(Q(board=board, column__isnull=True) | Q(board__isnull=True, column__isnull=True)).exclude(status=Task.Status.CANCELLED).select_related("milestone").prefetch_related("assignments__user")
    can_change = has_project_permission(request.user, "change_task", project) or has_project_permission(request.user, "change_project", project)
    return render(request, "projects/kanban.html", {
        "project": project, "board": board, "boards": project.boards.filter(is_active=True),
        "columns": columns, "unassigned_tasks": unassigned_tasks, "can_change": can_change,
        "can_add_task": has_project_permission(request.user, "add_task", project),
        "can_manage_board": has_project_permission(request.user, "change_project", project),
        "calculated_progress": project.calculate_progress(),
        "today": timezone.localdate(),
    })


@login_required
@require_POST
def task_move(request, pk):
    task = get_task_or_404(pk)
    if not can_view_task(request.user, task):
        raise Http404
    if not project_accepts_task_changes(task.project):
        return task_project_read_only_response(request, task.project, json_response=True)
    if not (has_project_permission(request.user, "change_task", task) or is_task_assignee(request.user, task)):
        raise PermissionDenied
    column_id = request.POST.get("column_id")
    target = get_object_or_404(BoardColumn, pk=column_id, board__project=task.project, board__is_active=True, is_active=True)
    if not target.task_status:
        return JsonResponse({"ok": False, "error": "برای این ستون وضعیت متناظر تعیین نشده است."}, status=400)
    new_status = target.task_status
    override = request.POST.get("override_dependencies") == "1"
    blocked_reason = request.POST.get("blocked_reason", "").strip()
    if target.task_status == Task.Status.BLOCKED and not (blocked_reason or task.blocked_reason):
        return JsonResponse({"ok": False, "error": "برای انتقال به ستون مسدود، دلیل توقف لازم است."}, status=400)
    unmet = [edge.depends_on.title for edge in task.dependencies.select_related("depends_on") if not edge.is_satisfied]
    if unmet and not override:
        return JsonResponse({"ok": False, "error": "ابتدا وظایف پیش‌نیاز باید تکمیل شوند.", "dependencies": unmet}, status=409)
    if unmet and override and not has_project_permission(request.user, "change_project", task.project):
        raise PermissionDenied
    old_status, old_column_id = task.status, task.column_id
    with transaction.atomic():
        max_order = target.tasks.aggregate(max_order=Max("sort_order"))["max_order"]
        new_order = (max_order + 1) if max_order is not None else 0
        task.board = target.board
        task.column = target
        task.status = new_status
        task.sort_order = max(0, new_order)
        if new_status == Task.Status.BLOCKED and blocked_reason:
            task.blocked_reason = blocked_reason
        elif new_status != Task.Status.BLOCKED:
            task.blocked_reason = ""
        task.completed_at = timezone.now() if new_status == Task.Status.DONE else None
        task.full_clean()
        task.save()
        if old_status != new_status:
            TaskStatusHistory.objects.create(
                task=task, previous_status=old_status, new_status=new_status,
                changed_by=request.user,
                description="انتقال در برد کانبان" + (" با تأیید مدیر و عبور از پیش‌نیازها" if unmet else ""),
            )
        task.project.refresh_progress()
        record_activity(task.project, request.user, "task_moved", f"وظیفه «{task.title}» به ستون «{target.title}» منتقل شد.", {
            "task_id": task.pk, "from_column_id": old_column_id,
            "to_column_id": target.pk, "status": new_status,
            "dependency_override": bool(unmet and override),
            "unmet_dependencies": unmet if override else [],
        })
    return JsonResponse({"ok": True, "status": new_status, "status_label": task.get_status_display(), "progress": task.project.progress})


@login_required
def task_dependency_add(request, pk):
    task = get_task_or_404(pk)
    require_task_permission(request.user, "change_task", task)
    if not project_accepts_task_changes(task.project):
        return task_project_read_only_response(request, task.project)
    if request.method == "POST":
        form = TaskDependencyForm(request.POST, task=task)
        if form.is_valid():
            dependency = form.save(commit=False)
            dependency.task = task
            dependency.created_by = request.user
            try:
                dependency.full_clean()
                dependency.save()
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                record_activity(task.project, request.user, "task_dependency_added", f"برای «{task.title}» پیش‌نیاز ثبت شد.")
                messages.success(request, "پیش‌نیاز وظیفه ثبت شد.")
                return redirect("projects:task_detail", pk=task.pk)
    else:
        form = TaskDependencyForm(task=task)
    return render(request, "projects/simple_form.html", {"form": form, "page_title": "افزودن پیش‌نیاز", "project": task.project})


@login_required
@require_POST
def task_dependency_remove(request, pk, dependency_pk):
    task = get_task_or_404(pk)
    require_task_permission(request.user, "change_task", task)
    if not project_accepts_task_changes(task.project):
        return task_project_read_only_response(request, task.project)
    dependency = get_object_or_404(TaskDependency, pk=dependency_pk, task=task)
    dependency.delete()
    record_activity(task.project, request.user, "task_dependency_removed", f"پیش‌نیاز از «{task.title}» حذف شد.")
    messages.success(request, "پیش‌نیاز حذف شد.")
    return redirect("projects:task_detail", pk=task.pk)


@login_required
def project_closure(request, pk):
    project = get_project_or_404(request.user, pk)
    require_project_permission(request.user, "change_project", project)
    ensure_closure_checklist(project)
    checks = project.closure_checks.all()
    open_tasks = project.tasks.exclude(status__in=[Task.Status.DONE, Task.Status.CANCELLED]).count()
    if request.method == "POST":
        closure_notes = request.POST.get("closure_notes")
        if closure_notes is not None:
            project.closure_notes = closure_notes.strip()
            project.save(update_fields=["closure_notes", "updated_at"])
        check_id = request.POST.get("check_id")
        if check_id:
            check = get_object_or_404(checks, pk=check_id)
            done = request.POST.get("completed") == "1"
            check.is_completed = done
            check.completed_by = request.user if done else None
            check.completed_at = timezone.now() if done else None
            check.save(update_fields=["is_completed", "completed_by", "completed_at", "updated_at"])
            record_activity(project, request.user, "closure_check_updated", f"چک‌لیست خاتمه به‌روزرسانی شد: {check.title}")
            return redirect("projects:project_closure", pk=project.pk)
        if request.POST.get("close_project") == "1":
            missing = checks.filter(is_required=True, is_completed=False).count()
            if open_tasks or missing:
                messages.error(request, f"امکان بستن پروژه نیست؛ {open_tasks} وظیفه باز و {missing} مورد تکمیل‌نشده در چک‌لیست وجود دارد.")
            else:
                project.status = Project.Status.CLOSED
                project.closed_at = timezone.now()
                project.save(update_fields=["status", "closed_at", "updated_at"])
                record_activity(project, request.user, "project_closed", "پروژه پس از تکمیل چک‌لیست مختومه شد.")
                messages.success(request, "پروژه با موفقیت مختومه شد.")
                return redirect("projects:project_detail", pk=project.pk)
    return render(request, "projects/project_closure.html", {"project": project, "checks": checks, "open_tasks": open_tasks, "missing_checks": checks.filter(is_required=True, is_completed=False).count()})


@login_required
@require_POST
def project_status_update(request, pk):
    project = get_project_or_404(request.user, pk)
    require_project_permission(request.user, "change_project", project)
    new_status = request.POST.get("status", "")
    valid = dict(Project.Status.choices)
    if project.status == Project.Status.CLOSED:
        messages.error(request, "پروژه مختومه است؛ برای تغییر وضعیت ابتدا باید فرایند بازگشایی جداگانه تعریف شود.")
    elif new_status not in valid or new_status == Project.Status.CLOSED:
        messages.error(request, "وضعیت انتخاب‌شده معتبر نیست یا باید از فرایند خاتمه استفاده شود.")
    elif new_status == Project.Status.COMPLETED:
        open_tasks = project.tasks.exclude(
            status__in=[Task.Status.DONE, Task.Status.CANCELLED]
        ).count()
        if open_tasks:
            messages.error(
                request,
                f"پروژه هنوز قابل ثبت به‌عنوان انجام‌شده نیست؛ {open_tasks} وظیفه باز باقی مانده است. ابتدا وظایف را تکمیل یا لغو کنید."
            )
        else:
            old_status = project.status
            project.status = new_status
            if not project.completed_at:
                project.completed_at = timezone.now()
            project.save(update_fields=["status", "completed_at", "updated_at"])
            project.refresh_progress()
            record_activity(project, request.user, "project_status_changed", f"وضعیت پروژه از {valid.get(old_status, old_status)} به {valid[new_status]} تغییر کرد.")
            messages.success(request, "پروژه به‌عنوان انجام‌شده ثبت شد. برای مختومه‌کردن نهایی، چک‌لیست خاتمه را تکمیل کنید.")
    else:
        old_status = project.status
        project.status = new_status
        project.completed_at = None
        project.save(update_fields=["status", "completed_at", "updated_at"])
        project.refresh_progress()
        record_activity(project, request.user, "project_status_changed", f"وضعیت پروژه از {valid.get(old_status, old_status)} به {valid[new_status]} تغییر کرد.")
        messages.success(request, "وضعیت پروژه تغییر کرد.")
    return redirect("projects:project_detail", pk=project.pk)


@login_required
def project_document_add(request, pk):
    project = get_project_or_404(request.user, pk)
    require_project_permission(request.user, "change_project", project)
    if request.method == "POST":
        form = ProjectDocumentLinkForm(request.POST, project=project)
        if form.is_valid():
            link = form.save(commit=False)
            link.project = project
            link.linked_by = request.user
            link.full_clean()
            link.save()
            record_activity(project, request.user, "project_document_linked", f"سند «{link.document.title}» به پروژه پیوند خورد.")
            messages.success(request, "سند به پروژه پیوند داده شد.")
            return redirect("projects:project_detail", pk=project.pk)
    else:
        form = ProjectDocumentLinkForm(project=project)
    return render(request, "projects/simple_form.html", {"form": form, "project": project, "page_title": "اتصال سند به پروژه"})


@login_required
def project_invoice_add(request, pk):
    project = get_project_or_404(request.user, pk)
    require_project_permission(request.user, "change_project", project)
    if request.method == "POST":
        form = ProjectInvoiceLinkForm(request.POST, project=project)
        if form.is_valid():
            link = form.save(commit=False)
            link.project = project
            link.linked_by = request.user
            link.full_clean()
            link.save()
            record_activity(project, request.user, "project_invoice_linked", f"فاکتور «{link.invoice}» به پروژه پیوند خورد.")
            messages.success(request, "فاکتور به پروژه پیوند داده شد.")
            return redirect("projects:project_detail", pk=project.pk)
    else:
        form = ProjectInvoiceLinkForm(project=project)
    return render(request, "projects/simple_form.html", {"form": form, "project": project, "page_title": "اتصال فاکتور به پروژه"})


@login_required
def task_document_add(request, pk):
    task = get_task_or_404(pk)
    if not project_accepts_task_changes(task.project):
        return task_project_read_only_response(request, task.project)
    if not (has_project_permission(request.user, "change_task", task) or is_task_assignee(request.user, task)):
        raise PermissionDenied
    if request.method == "POST":
        form = TaskDocumentLinkForm(request.POST, task=task)
        if form.is_valid():
            link = form.save(commit=False)
            link.task = task
            link.linked_by = request.user
            link.full_clean()
            link.save()
            record_activity(task.project, request.user, "task_document_linked", f"سند «{link.document.title}» به وظیفه «{task.title}» پیوند خورد.")
            messages.success(request, "سند به وظیفه پیوند داده شد.")
            return redirect("projects:task_detail", pk=task.pk)
    else:
        form = TaskDocumentLinkForm(task=task)
    return render(request, "projects/simple_form.html", {"form": form, "project": task.project, "page_title": "اتصال سند به وظیفه"})
