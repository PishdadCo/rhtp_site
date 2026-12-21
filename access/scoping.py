"""Reusable, fail-closed queryset scoping for organization/brand/department roles.

This module complements Django's permission check: permission answers *what* a
user may do, while these helpers constrain *which records* they may access.
"""
from django.db.models import Q
from django.utils import timezone

from .models import Role, UserRole


MODEL_SCOPE_PATHS = {
    "organization.organization": {"organization": "pk", "brand": "brands__pk", "department": "departments__pk"},
    "organization.brand": {"organization": "organization_id", "brand": "pk", "department": "departments__pk"},
    "organization.department": {"organization": "organization_id", "brand": "brand_id", "department": "pk"},
    "hr.employee": {"organization": "employments__organization_id", "brand": "employments__brand_id", "department": "employments__department_id"},
    "hr.employment": {"organization": "organization_id", "brand": "brand_id", "department": "department_id"},
    "hr.education": {"organization": "employee__employments__organization_id", "brand": "employee__employments__brand_id", "department": "employee__employments__department_id"},
    "hr.workexperience": {"organization": "employee__employments__organization_id", "brand": "employee__employments__brand_id", "department": "employee__employments__department_id"},
    "hr.workshift": {"organization": "organization_id", "brand": "brand_id", "department": "department_id"},
    "hr.shiftassignment": {"organization": "employment__organization_id", "brand": "employment__brand_id", "department": "employment__department_id"},
    "hr.attendancerecord": {"organization": "employment__organization_id", "brand": "employment__brand_id", "department": "employment__department_id"},
    "hr.leaverequest": {"organization": "employment__organization_id", "brand": "employment__brand_id", "department": "employment__department_id"},
    "hr.missionrequest": {"organization": "employment__organization_id", "brand": "employment__brand_id", "department": "employment__department_id"},
    # A party is visible through an organization/brand relationship or an employee's employment.
    "parties.party": {"organization": "roles__organization_id", "brand": "roles__brand_id", "department": "person_profile__employee__employments__department_id"},
    "parties.partyrole": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "parties.partyrelationship": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "parties.personprofile": {"organization": "party__roles__organization_id", "brand": "party__roles__brand_id", "department": "employee__employments__department_id"},
    "crm.lead": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "crm.interaction": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "crm.opportunity": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "contracts.contract": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "contracts.contractparty": {"organization": "contract__organization_id", "brand": "contract__brand_id", "department": None},
    "contracts.contractamendment": {"organization": "contract__organization_id", "brand": "contract__brand_id", "department": None},
    "documents.document": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "documents.documentcategory": {"organization": "organization_id", "brand": None, "department": None},
    "documents.documentversion": {"organization": "document__organization_id", "brand": "document__brand_id", "department": None},
    "documents.documentstatushistory": {"organization": "document__organization_id", "brand": "document__brand_id", "department": None},
    "documents.documentrelation": {"organization": "document__organization_id", "brand": "document__brand_id", "department": None},
    "finance.invoice": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "finance.invoiceline": {"organization": "invoice__organization_id", "brand": "invoice__brand_id", "department": None},
    "finance.payment": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "finance.paymentallocation": {"organization": "payment__organization_id", "brand": "payment__brand_id", "department": None},
    "projects.project": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "projects.projectmember": {"organization": "project__organization_id", "brand": "project__brand_id", "department": None},
    "projects.projectboard": {"organization": "project__organization_id", "brand": "project__brand_id", "department": None},
    "projects.boardcolumn": {"organization": "board__project__organization_id", "brand": "board__project__brand_id", "department": None},
    "projects.task": {"organization": "project__organization_id", "brand": "project__brand_id", "department": None},
    "projects.taskassignment": {"organization": "task__project__organization_id", "brand": "task__project__brand_id", "department": None},
    "projects.taskcomment": {"organization": "task__project__organization_id", "brand": "task__project__brand_id", "department": None},
    "projects.taskstatushistory": {"organization": "task__project__organization_id", "brand": "task__project__brand_id", "department": None},
    "projects.projectmilestone": {"organization": "project__organization_id", "brand": "project__brand_id", "department": None},
    "projects.milestonehistory": {"organization": "milestone__project__organization_id", "brand": "milestone__project__brand_id", "department": None},
    "projects.projectactivity": {"organization": "project__organization_id", "brand": "project__brand_id", "department": None},
    "projects.taskdependency": {"organization": "task__project__organization_id", "brand": "task__project__brand_id", "department": None},
    "projects.projectclosurecheck": {"organization": "project__organization_id", "brand": "project__brand_id", "department": None},
    "projects.projectdocumentlink": {"organization": "project__organization_id", "brand": "project__brand_id", "department": None},
    "projects.projectinvoicelink": {"organization": "project__organization_id", "brand": "project__brand_id", "department": None},
    "projects.taskdocumentlink": {"organization": "task__project__organization_id", "brand": "task__project__brand_id", "department": None},
    "projects.projecttemplate": {"organization": None, "brand": "brand_id", "department": None},
    "finance.invoicenumbersequence": {"organization": "organization_id", "brand": None, "department": None},
    "tax.taxprofile": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "tax.taxinvoice": {"organization": "invoice__organization_id", "brand": "invoice__brand_id", "department": None},
    "tax.taxsubmissionlog": {"organization": "tax_invoice__invoice__organization_id", "brand": "tax_invoice__invoice__brand_id", "department": None},
    "integrations.integration": {"organization": "organization_id", "brand": "brand_id", "department": None},
    "integrations.integrationcredential": {"organization": "integration__organization_id", "brand": "integration__brand_id", "department": None},
    "integrations.webhookevent": {"organization": "integration__organization_id", "brand": "integration__brand_id", "department": None},
    "integrations.externalreference": {"organization": "integration__organization_id", "brand": "integration__brand_id", "department": None},
    "integrations.synclog": {"organization": "integration__organization_id", "brand": "integration__brand_id", "department": None},
}



def active_permission_assignments(user, permission):
    """Return currently valid role assignments carrying ``permission``."""
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        return UserRole.objects.none()
    app_label, codename = permission.split(".", 1)
    now = timezone.now()
    assignments = UserRole.objects.filter(
        user=user,
        is_active=True,
        role__is_active=True,
        role__permissions__content_type__app_label=app_label,
        role__permissions__codename=codename,
    ).filter(
        Q(valid_from__isnull=True) | Q(valid_from__lte=now),
        Q(valid_until__isnull=True) | Q(valid_until__gt=now),
    ).select_related(
        "role", "organization", "brand", "department",
        "brand__organization", "department__organization", "department__brand",
    ).distinct()
    # The model property also validates that the referenced scope objects remain active.
    return [assignment for assignment in assignments if assignment.is_currently_valid]


def has_global_permission(user, permission):
    """Check a permission granted globally, never through a scoped assignment."""
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.is_superuser:
        return True
    app_label, codename = permission.split(".", 1)
    # Explicit user/group permissions are global Django grants.
    direct = user.user_permissions.filter(
        content_type__app_label=app_label, codename=codename
    ).exists()
    if direct:
        return True
    if user.groups.filter(
        permissions__content_type__app_label=app_label,
        permissions__codename=codename,
    ).exists():
        return True
    return any(
        item.role.scope == Role.Scope.GLOBAL
        for item in active_permission_assignments(user, permission)
    )


def has_permission_in_any_scope(user, permission):
    """True when the permission is global or exists in at least one valid scope."""
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    if user.is_superuser or user.has_perm(permission):
        return True
    return bool(active_permission_assignments(user, permission))


def scope_queryset(queryset, user, permission):
    """Restrict supported querysets to the user's valid role scopes.

    Unknown model mappings fail closed rather than returning unscoped records.
    Direct/global Django permissions and superusers retain global visibility.
    """
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        return queryset.none()
    if user.is_superuser or user.has_perm(permission):
        return queryset

    assignments = active_permission_assignments(user, permission)
    if any(item.role.scope == Role.Scope.GLOBAL for item in assignments):
        return queryset

    model_key = f"{queryset.model._meta.app_label}.{queryset.model._meta.model_name}"
    paths = MODEL_SCOPE_PATHS.get(model_key)
    if not paths:
        return queryset.none()

    organization_ids = set()
    brand_ids = set()
    department_ids = set()
    for item in assignments:
        if item.role.scope == Role.Scope.ORGANIZATION and item.organization_id:
            organization_ids.add(item.organization_id)
        elif item.role.scope == Role.Scope.BRAND and item.brand_id:
            # A brand role must never widen to its parent organization.
            brand_ids.add(item.brand_id)
        elif item.role.scope == Role.Scope.DEPARTMENT and item.department_id:
            # Department roles are honored only by models with an explicit department path.
            department_ids.add(item.department_id)

    visibility = Q(pk__in=[])
    org_path = paths.get("organization")
    brand_path = paths.get("brand")
    department_path = paths.get("department")
    if org_path and organization_ids:
        visibility |= Q(**{f"{org_path}__in": organization_ids})
    if brand_path and brand_ids:
        visibility |= Q(**{f"{brand_path}__in": brand_ids})
    if department_path and department_ids:
        visibility |= Q(**{f"{department_path}__in": department_ids})
    # A newly created, not-yet-assigned employee profile remains visible to its
    # creator so they can complete the first employment record. It is not a
    # general bypass once the employee has any employment relation.
    if model_key == "hr.employee" and permission in {"hr.view_employee", "hr.change_employee", "hr.add_employment"}:
        visibility |= Q(created_by=user, employments__isnull=True)
    return queryset.filter(visibility).distinct()


def scope_selection_error(user, permission, organization=None, brand=None, department=None, allow_department=False):
    """Validate that a submitted org/brand/unit belongs to the actor's exact role scope.

    Returns ``(field_name, message)`` or ``None``. This is especially important
    when a form permits a nullable brand: a brand-only user must not turn a
    brand record into an organization-wide record by clearing that field.
    """
    if not user or not getattr(user, "is_authenticated", False) or not user.is_active:
        return ("organization", "برای انجام این عملیات دسترسی معتبر ندارید.")
    if user.is_superuser or user.has_perm(permission):
        return None
    assignments = active_permission_assignments(user, permission)
    if any(item.role.scope == Role.Scope.GLOBAL for item in assignments):
        return None
    organization_ids = {item.organization_id for item in assignments if item.role.scope == Role.Scope.ORGANIZATION and item.organization_id}
    brand_ids = {item.brand_id for item in assignments if item.role.scope == Role.Scope.BRAND and item.brand_id}
    department_ids = {item.department_id for item in assignments if item.role.scope == Role.Scope.DEPARTMENT and item.department_id}
    organization_id = getattr(organization, "pk", organization)
    brand_id = getattr(brand, "pk", brand)
    department_id = getattr(department, "pk", department)
    if organization_ids:
        if not organization_id or organization_id not in organization_ids:
            return ("organization", "سازمان انتخاب‌شده خارج از محدوده دسترسی شماست.")
        return None
    if brand_ids:
        if not brand_id or brand_id not in brand_ids:
            return ("brand", "برای نقش محدود به برند، انتخاب یکی از برندهای مجاز الزامی است.")
        if brand and organization and getattr(brand, "organization_id", None) != organization_id:
            return ("brand", "برند انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست.")
        return None
    if department_ids:
        if not allow_department:
            return ("department", "نقش محدود به واحد سازمانی برای این نوع رکورد کافی نیست.")
        if not department_id or department_id not in department_ids:
            return ("department", "برای این عملیات باید واحد مجاز خود را انتخاب کنید.")
        if department and organization and getattr(department, "organization_id", None) != organization_id:
            return ("department", "واحد انتخاب‌شده متعلق به سازمان انتخاب‌شده نیست.")
        if department and brand and getattr(department, "brand_id", None) != brand_id:
            return ("department", "واحد انتخاب‌شده متعلق به برند انتخاب‌شده نیست.")
        return None
    return ("organization", "در محدوده انتخاب‌شده مجوز انجام این عملیات را ندارید.")
