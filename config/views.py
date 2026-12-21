from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.db.models import Q, Sum
from django.shortcuts import render
from django.utils import timezone

from access.models import Role, UserRole
from organization.models import Organization, Brand
from hr.models import Employment
from crm.models import Lead
from projects.models import Project, Task
from contracts.models import Contract
from finance.models import Invoice, Payment


@login_required
def dashboard(request):
    today = timezone.localdate()
    now = timezone.now()

    has_global_access = request.user.is_superuser or UserRole.objects.filter(
        user=request.user,
        is_active=True,
        role__is_active=True,
        role__scope=Role.Scope.GLOBAL,
    ).filter(
        Q(valid_from__isnull=True) | Q(valid_from__lte=now),
        Q(valid_until__isnull=True) | Q(valid_until__gt=now),
    ).exists()

    context = {
        "page_title": "داشبورد",
        "is_management_dashboard": has_global_access,
        "today": today,
    }

    if has_global_access:
        open_tasks = Task.objects.exclude(
            status__in=[
                Task.Status.DONE,
                Task.Status.CANCELLED,
            ]
        )

        issued_invoices = Invoice.objects.filter(
            status__in=[
                Invoice.Status.ISSUED,
                Invoice.Status.PARTIAL,
                Invoice.Status.OVERDUE,
            ]
        )

        completed_payments = Payment.objects.filter(
            status=Payment.Status.COMPLETED
        )

        incoming_total = completed_payments.filter(
            direction=Payment.Direction.INCOMING
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

        outgoing_total = completed_payments.filter(
            direction=Payment.Direction.OUTGOING
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0")

        context.update({
            "stats": {
                "organizations": Organization.objects.filter(
                    is_active=True
                ).count(),

                "brands": Brand.objects.filter(
                    is_active=True
                ).count(),

                "users": request.user.__class__.objects.filter(
                    is_active=True
                ).count(),

                "employees": Employment.objects.filter(
                    status=Employment.Status.ACTIVE
                ).values("employee_id").distinct().count(),

                "active_projects": Project.objects.filter(
                    status=Project.Status.ACTIVE
                ).count(),

                "open_tasks": open_tasks.count(),

                "overdue_tasks": open_tasks.filter(
                    due_date__lt=today
                ).count(),

                "new_leads": Lead.objects.filter(
                    status=Lead.Status.NEW
                ).count(),

                "active_contracts": Contract.objects.filter(
                    is_active=True, status=Contract.Status.ACTIVE
                ).count(),

                "issued_invoices": issued_invoices.count(),

                "overdue_invoices": issued_invoices.filter(
                    Q(status=Invoice.Status.OVERDUE)
                    | Q(due_date__lt=today)
                ).count(),

                "incoming_total": incoming_total,

                "outgoing_total": outgoing_total,
            },

            "latest_projects": Project.objects.select_related(
                "organization", "brand", "manager"
            ).order_by("-created_at")[:5],

            "latest_contracts": Contract.objects.filter(is_active=True).select_related(
                "organization", "brand"
            ).order_by("-created_at")[:5],
        })

    return render(request, "dashboard/index.html", context)
