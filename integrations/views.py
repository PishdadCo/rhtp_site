
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from functools import wraps
import json
from django.http import Http404, JsonResponse
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone
from organization.models import Organization, Brand
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.cache import never_cache

from .forms import (
    IntegrationForm,
    IntegrationCredentialForm,
    ExternalReferenceForm,
    IntegrationFilterForm,
)
from .models import (
    Integration,
    IntegrationCredential,
    WebhookEvent,
    ExternalReference,
    SyncLog,
)
from .services import (
    generate_integration_credential,
    revoke_integration_credential,
    update_webhook_event_status,
    verify_integration_credential,
    receive_webhook_event,
    redact_sensitive_payload,
)


def _accessible_integration_ids(user, permission):
    """Return only integrations on which the user has the requested permission."""
    ids = []
    queryset = Integration.objects.select_related("organization", "brand")
    for integration in queryset.iterator():
        if user.has_perm(permission, integration):
            ids.append(integration.pk)
    return ids


def _can_manage_organization(user, permission, organization, brand=None):
    target = brand if brand is not None else organization
    return user.has_perm(permission, target)


def _accessible_organization_ids(user, permission):
    from organization.models import Organization, Brand
    allowed = set()
    for organization in Organization.objects.filter(is_active=True):
        if user.has_perm(permission, organization):
            allowed.add(organization.pk)
    for brand in Brand.objects.filter(is_active=True).select_related("organization"):
        if user.has_perm(permission, brand):
            allowed.add(brand.organization_id)
    return allowed


def _restrict_integration_form(form, user, permission, integration=None):
    """Limit organization and brand choices to the exact permission scope."""
    allowed_org_ids = _accessible_organization_ids(user, permission)
    organizations = Organization.objects.filter(is_active=True, pk__in=allowed_org_ids)
    if integration is not None:
        organizations = Organization.objects.filter(
            Q(is_active=True, pk__in=allowed_org_ids) | Q(pk=integration.organization_id)
        )
        form.fields["organization"].disabled = True
    form.fields["organization"].queryset = organizations.order_by("name")

    allowed_brand_ids = []
    brands = Brand.objects.filter(
        is_active=True, organization_id__in=allowed_org_ids
    ).select_related("organization")
    for brand in brands:
        if user.has_perm(permission, brand):
            allowed_brand_ids.append(brand.pk)
    if integration is not None and integration.brand_id:
        allowed_brand_ids.append(integration.brand_id)
    form.fields["brand"].queryset = Brand.objects.filter(
        pk__in=set(allowed_brand_ids)
    ).select_related("organization").order_by("name")
    return form


def permission_required(permission, raise_exception=True):
    """Object-aware permission decorator for Integration-owned records."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            name = view_func.__name__
            integration = None
            object_map = {
                "integration_detail": (Integration, "pk", None),
                "integration_update": (Integration, "pk", None),
                "integration_delete": (Integration, "pk", None),
                "credential_create": (Integration, "integration_pk", None),
                "credential_list": (Integration, "integration_pk", None),
                "credential_revoke": (IntegrationCredential, "pk", "integration"),
                "webhook_event_detail": (WebhookEvent, "pk", "integration"),
                "webhook_event_retry": (WebhookEvent, "pk", "integration"),
                "webhook_event_ignore": (WebhookEvent, "pk", "integration"),
                "external_reference_update": (ExternalReference, "pk", "integration"),
                "external_reference_delete": (ExternalReference, "pk", "integration"),
                "external_reference_restore": (ExternalReference, "pk", "integration"),
                "sync_log_detail": (SyncLog, "pk", "integration"),
            }
            if name in object_map:
                model, kwarg, relation = object_map[name]
                try:
                    obj = model.objects.select_related(relation).get(pk=kwargs[kwarg]) if relation else model.objects.get(pk=kwargs[kwarg])
                except (model.DoesNotExist, KeyError, ValueError):
                    raise Http404
                integration = getattr(obj, relation) if relation else obj
                if not request.user.has_perm(permission, integration):
                    raise PermissionDenied
            elif name in {"integration_list", "dashboard", "webhook_event_list", "external_reference_list", "sync_log_list"}:
                if not _accessible_integration_ids(request.user, permission):
                    raise PermissionDenied
            elif name == "integration_create":
                if not _accessible_organization_ids(request.user, permission):
                    raise PermissionDenied
            elif name == "external_reference_create":
                if not _accessible_integration_ids(request.user, permission):
                    raise PermissionDenied
            else:
                # Fail closed for any new view not explicitly mapped above.
                raise PermissionDenied
            return view_func(request, *args, **kwargs)
        return wrapped
    return decorator


@csrf_exempt
@never_cache
@transaction.atomic
@require_POST
def inbound_webhook(request, integration_pk):
    """Receive an authenticated JSON webhook from an external system."""
    max_payload_size = 1024 * 1024
    content_length = request.META.get("CONTENT_LENGTH")
    if content_length:
        try:
            if int(content_length) > max_payload_size:
                return JsonResponse({"accepted": False, "error": "payload_too_large"}, status=413)
        except (TypeError, ValueError):
            return JsonResponse({"accepted": False, "error": "invalid_content_length"}, status=400)

    integration = get_object_or_404(
        Integration.objects.select_related("organization", "brand").filter(
            status=Integration.Status.ACTIVE,
            organization__is_active=True,
        ).filter(Q(brand__isnull=True) | Q(brand__is_active=True)),
        pk=integration_pk,
    )

    raw_key = ""
    if integration.auth_type == Integration.AuthType.API_KEY:
        raw_key = (request.headers.get("X-RHTP-API-Key") or "").strip()
    elif integration.auth_type == Integration.AuthType.BEARER:
        authorization = request.headers.get("Authorization", "")
        if authorization.lower().startswith("bearer "):
            raw_key = authorization[7:].strip()
    else:
        return JsonResponse({"accepted": False, "error": "unsupported_authentication_mode"}, status=503)
    if not raw_key:
        return JsonResponse({"accepted": False, "error": "missing_api_key"}, status=401)
    if verify_integration_credential(raw_key, integration=integration) is None:
        return JsonResponse({"accepted": False, "error": "invalid_api_key"}, status=401)

    if request.content_type != "application/json":
        return JsonResponse({"accepted": False, "error": "application_json_required"}, status=415)

    body = request.body
    if len(body) > max_payload_size:
        return JsonResponse({"accepted": False, "error": "payload_too_large"}, status=413)
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"accepted": False, "error": "invalid_json"}, status=400)
    if not isinstance(payload, dict):
        return JsonResponse({"accepted": False, "error": "json_object_required"}, status=400)

    external_event_id = request.headers.get("X-Event-ID") or payload.get("event_id")
    event_type = request.headers.get("X-Event-Type") or payload.get("event_type")
    try:
        event, created = receive_webhook_event(
            integration=integration,
            external_event_id=external_event_id,
            event_type=event_type,
            payload=payload,
        )
    except ValidationError as exc:
        return JsonResponse({"accepted": False, "error": "; ".join(exc.messages)}, status=400)

    return JsonResponse(
        {"accepted": True, "duplicate": not created, "event_id": event.external_event_id},
        status=202 if created else 200,
    )


def _integration_queryset():
    return Integration.objects.select_related(
        "organization",
        "brand",
    ).annotate(
        credential_count=Count("credentials", distinct=True),
        webhook_count=Count("webhook_events", distinct=True),
    )


@login_required
@permission_required("integrations.view_integration", raise_exception=True)
def dashboard(request):
    visible_ids = _accessible_integration_ids(request.user, "integrations.view_integration")
    webhook_ids = _accessible_integration_ids(request.user, "integrations.view_webhookevent")
    sync_ids = _accessible_integration_ids(request.user, "integrations.view_synclog")
    integrations = _integration_queryset().filter(pk__in=visible_ids)

    context = {
        "total_integrations": integrations.count(),
        "active_integrations": integrations.filter(
            status=Integration.Status.ACTIVE
        ).count(),
        "inactive_integrations": integrations.filter(
            status=Integration.Status.INACTIVE
        ).count(),
        "error_integrations": integrations.filter(
            status=Integration.Status.ERROR
        ).count(),
        "pending_events": WebhookEvent.objects.filter(
            integration_id__in=webhook_ids,
            status=WebhookEvent.Status.RECEIVED
        ).count(),
        "failed_events": WebhookEvent.objects.filter(
            integration_id__in=webhook_ids,
            status=WebhookEvent.Status.FAILED
        ).count(),
        "recent_events": WebhookEvent.objects.filter(integration_id__in=webhook_ids).select_related(
            "integration"
        ).order_by("-received_at")[:8],
        "recent_sync_logs": SyncLog.objects.filter(integration_id__in=sync_ids).select_related(
            "integration"
        ).order_by("-started_at")[:8],
        "recent_integrations": integrations.order_by("-created_at")[:8],
        "can_add_integration": bool(_accessible_organization_ids(request.user, "integrations.add_integration")),
        "can_view_webhooks": bool(webhook_ids),
        "can_view_sync_logs": bool(sync_ids),
    }

    return render(request, "integrations/dashboard.html", context)


@login_required
@permission_required("integrations.view_integration", raise_exception=True)
def integration_list(request):
    form = IntegrationFilterForm(
        request.GET or None,
    )

    visible_ids = _accessible_integration_ids(request.user, "integrations.view_integration")
    queryset = _integration_queryset().filter(pk__in=visible_ids)

    search = request.GET.get("q", "").strip()
    if search:
        queryset = queryset.filter(
            Q(name__icontains=search)
            | Q(code__icontains=search)
            | Q(system_name__icontains=search)
        )

    from organization.models import Organization
    form.fields["organization"].queryset = Organization.objects.filter(
        pk__in=Integration.objects.filter(pk__in=visible_ids).values_list("organization_id", flat=True).distinct()
    )

    if form.is_valid():
        status = form.cleaned_data.get("status")
        auth_type = form.cleaned_data.get("auth_type")
        organization = form.cleaned_data.get("organization")

        if status:
            queryset = queryset.filter(status=status)

        if auth_type:
            queryset = queryset.filter(auth_type=auth_type)

        if organization:
            queryset = queryset.filter(organization=organization)

    integration_rows = list(queryset)
    for item in integration_rows:
        item.can_change = request.user.has_perm("integrations.change_integration", item)
        item.can_delete = request.user.has_perm("integrations.delete_integration", item)
    context = {
        "integrations": integration_rows,
        "filter_form": form,
        "search_query": search,
        "can_add_integration": bool(_accessible_organization_ids(request.user, "integrations.add_integration")),
    }

    return render(request, "integrations/integration_list.html", context)


@login_required
@permission_required("integrations.view_integration", raise_exception=True)
def integration_detail(request, pk):
    integration = get_object_or_404(
        _integration_queryset().filter(pk__in=_accessible_integration_ids(request.user, "integrations.view_integration")),
        pk=pk,
    )

    user = request.user
    can_view_credentials = user.has_perm("integrations.view_integrationcredential", integration)
    can_view_webhooks = user.has_perm("integrations.view_webhookevent", integration)
    can_view_references = user.has_perm("integrations.view_externalreference", integration)
    can_view_logs = user.has_perm("integrations.view_synclog", integration)
    credentials = integration.credentials.all() if can_view_credentials else IntegrationCredential.objects.none()
    now = timezone.now()
    context = {
        "integration": integration,
        "credentials": credentials.order_by("-created_at")[:10],
        "credential_count": credentials.count(),
        "webhook_events": integration.webhook_events.all().order_by("-received_at")[:10] if can_view_webhooks else WebhookEvent.objects.none(),
        "external_references": integration.external_references.filter(is_active=True).order_by("-created_at")[:10] if can_view_references else ExternalReference.objects.none(),
        "sync_logs": integration.sync_logs.all().order_by("-started_at")[:10] if can_view_logs else SyncLog.objects.none(),
        "active_credentials": credentials.filter(revoked_at__isnull=True).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now)).count(),
        "can_change_integration": user.has_perm("integrations.change_integration", integration),
        "can_delete_integration": user.has_perm("integrations.delete_integration", integration),
        "can_add_credential": (
            user.has_perm("integrations.add_integrationcredential", integration)
            and integration.status == Integration.Status.ACTIVE
            and integration.auth_type in [Integration.AuthType.API_KEY, Integration.AuthType.BEARER]
            and integration.organization.is_active
            and (not integration.brand_id or integration.brand.is_active)
        ),
        "can_view_credentials": can_view_credentials,
        "can_view_webhooks": can_view_webhooks,
        "can_view_references": can_view_references,
        "can_view_logs": can_view_logs,
        "now": now,
    }

    return render(
        request,
        "integrations/integration_detail.html",
        context,
    )


@login_required
@permission_required("integrations.add_integration", raise_exception=True)
def integration_create(request):
    if request.method == "POST":
        form = IntegrationForm(request.POST)
        _restrict_integration_form(form, request.user, "integrations.add_integration")

        if form.is_valid():
            org = form.cleaned_data["organization"]
            brand = form.cleaned_data.get("brand")
            if not _can_manage_organization(request.user, "integrations.add_integration", org, brand):
                form.add_error("brand", "برای ایجاد اتصال در این محدوده دسترسی ندارید؛ برند مجاز را انتخاب کنید.")
            else:
                try:
                    integration = form.save()
                except IntegrityError:
                    form.add_error("code", "این شناسه اتصال قبلاً در همین سازمان ثبت شده است.")
                else:
                    messages.success(request, "اتصال جدید با موفقیت ایجاد شد.")
                    return redirect("integrations:integration_detail", pk=integration.pk)
    else:
        form = IntegrationForm()
        _restrict_integration_form(form, request.user, "integrations.add_integration")

    return render(
        request,
        "integrations/integration_form.html",
        {
            "form": form,
            "page_title": "ایجاد اتصال جدید",
        },
    )


@login_required
@permission_required("integrations.change_integration", raise_exception=True)
@transaction.atomic
def integration_update(request, pk):
    integration = get_object_or_404(Integration.objects.select_for_update().filter(pk__in=_accessible_integration_ids(request.user, "integrations.change_integration")), pk=pk)

    if request.method == "POST":
        form = IntegrationForm(
            request.POST,
            instance=integration,
        )
        _restrict_integration_form(form, request.user, "integrations.change_integration", integration)

        if form.is_valid():
            org = form.cleaned_data["organization"]
            brand = form.cleaned_data.get("brand")
            if not _can_manage_organization(request.user, "integrations.change_integration", org, brand):
                form.add_error("brand", "برای انتقال اتصال به این محدوده دسترسی ندارید.")
            else:
                previous_status = integration.status
                previous_auth_type = integration.auth_type
                try:
                    with transaction.atomic():
                        updated_integration = form.save()
                except IntegrityError:
                    form.add_error("code", "این شناسه اتصال قبلاً در همین سازمان ثبت شده است.")
                else:
                    if previous_status != updated_integration.status or previous_auth_type != updated_integration.auth_type:
                        IntegrationCredential.objects.filter(
                            integration=updated_integration, revoked_at__isnull=True
                        ).update(revoked_at=timezone.now())
                        messages.success(request, "وضعیت یا روش احراز هویت اتصال تغییر کرد؛ کلیدهای قبلی لغو شدند. برای استفاده مجدد، کلید ورودی تازه بسازید.")
                    else:
                        messages.success(request, "اطلاعات اتصال ویرایش شد.")
                    return redirect("integrations:integration_detail", pk=integration.pk)
    else:
        form = IntegrationForm(instance=integration)
        _restrict_integration_form(form, request.user, "integrations.change_integration", integration)

    return render(
        request,
        "integrations/integration_form.html",
        {
            "form": form,
            "integration": integration,
            "page_title": "ویرایش اتصال",
        },
    )


@login_required
@permission_required("integrations.delete_integration", raise_exception=True)
@transaction.atomic
@require_POST
def integration_delete(request, pk):
    integration = get_object_or_404(Integration.objects.select_for_update().filter(pk__in=_accessible_integration_ids(request.user, "integrations.delete_integration")), pk=pk)

    if integration.status != Integration.Status.INACTIVE:
        integration.status = Integration.Status.INACTIVE
        integration.save(update_fields=["status", "updated_at"])
        IntegrationCredential.objects.filter(
            integration=integration, revoked_at__isnull=True
        ).update(revoked_at=timezone.now())
        messages.success(request, "اتصال غیرفعال شد و همه کلیدهای ورودی قبلی لغو شدند؛ سوابق حفظ شدند.")
    else:
        messages.info(request, "این اتصال از قبل غیرفعال است.")

    return redirect("integrations:integration_list")


@login_required
@never_cache
@permission_required(
    "integrations.add_integrationcredential",
    raise_exception=True,
)
def credential_create(request, integration_pk):
    integration = get_object_or_404(
        Integration,
        pk=integration_pk,
    )

    if integration.status != Integration.Status.ACTIVE:
        messages.error(request, "برای اتصال غیرفعال نمی‌توان اعتبارنامه جدید ساخت.")
        return redirect("integrations:integration_detail", pk=integration.pk)
    if integration.auth_type not in [Integration.AuthType.API_KEY, Integration.AuthType.BEARER]:
        messages.error(request, "صدور کلید ورودی فقط برای روش احراز هویت API Key یا Bearer فعال است.")
        return redirect("integrations:integration_detail", pk=integration.pk)

    if request.method == "POST":
        form = IntegrationCredentialForm(request.POST)

        if form.is_valid():
            try:
                credential, raw_key = generate_integration_credential(
                    integration=integration,
                    name=form.cleaned_data["name"],
                    created_by=request.user,
                    expires_at=form.cleaned_data["expires_at"],
                )
            except ValidationError as exc:
                messages.error(request, "; ".join(exc.messages))
                return redirect("integrations:integration_detail", pk=integration.pk)

            return render(
                request,
                "integrations/credential_created.html",
                {
                    "integration": integration,
                    "credential": credential,
                    "raw_key": raw_key,
                },
            )
    else:
        form = IntegrationCredentialForm()

    return render(
        request,
        "integrations/credential_form.html",
        {
            "form": form,
            "integration": integration,
        },
    )


@login_required
@permission_required(
    "integrations.view_integrationcredential",
    raise_exception=True,
)
def credential_list(request, integration_pk):
    integration = get_object_or_404(
        Integration,
        pk=integration_pk,
    )

    credentials = integration.credentials.order_by("-created_at")

    return render(
        request,
        "integrations/credential_list.html",
        {
            "integration": integration,
            "credentials": credentials,
            "can_add_credential": (
                request.user.has_perm("integrations.add_integrationcredential", integration)
                and integration.status == Integration.Status.ACTIVE
                and integration.auth_type in [Integration.AuthType.API_KEY, Integration.AuthType.BEARER]
                and integration.organization.is_active
                and (not integration.brand_id or integration.brand.is_active)
            ),
            "can_revoke_credential": request.user.has_perm("integrations.change_integrationcredential", integration),
            "now": timezone.now(),
        },
    )


@login_required
@permission_required(
    "integrations.change_integrationcredential",
    raise_exception=True,
)
@require_POST
def credential_revoke(request, pk):
    credential = get_object_or_404(
        IntegrationCredential.objects.select_related("integration"),
        pk=pk,
    )

    revoke_integration_credential(credential)

    messages.success(request, "اعتبارنامه با موفقیت لغو شد.")

    return redirect(
        "integrations:credential_list",
        integration_pk=credential.integration_id,
    )


@login_required
@permission_required(
    "integrations.view_webhookevent",
    raise_exception=True,
)
def webhook_event_list(request):
    visible_ids = _accessible_integration_ids(request.user, "integrations.view_webhookevent")
    queryset = WebhookEvent.objects.filter(integration_id__in=visible_ids).select_related(
        "integration",
    )

    status = request.GET.get("status", "").strip()
    integration_id = request.GET.get("integration", "").strip()
    search = request.GET.get("q", "").strip()

    if status in dict(WebhookEvent.Status.choices):
        queryset = queryset.filter(status=status)

    if integration_id.isdigit():
        queryset = queryset.filter(integration_id=int(integration_id))

    if search:
        queryset = queryset.filter(
            Q(event_type__icontains=search)
            | Q(external_event_id__icontains=search)
            | Q(error_message__icontains=search)
        )

    return render(
        request,
        "integrations/webhook_event_list.html",
        {
            "events": queryset,
            "integrations": Integration.objects.filter(pk__in=visible_ids).order_by("name"),
            "status_choices": WebhookEvent.Status.choices,
            "selected_status": status,
            "selected_integration": integration_id,
            "search_query": search,
        },
    )


@login_required
@permission_required(
    "integrations.view_webhookevent",
    raise_exception=True,
)
def webhook_event_detail(request, pk):
    event = get_object_or_404(
        WebhookEvent.objects.filter(integration_id__in=_accessible_integration_ids(request.user, "integrations.view_webhookevent")).select_related("integration"),
        pk=pk,
    )

    return render(
        request,
        "integrations/webhook_event_detail.html",
        {
            "event": event,
            "safe_payload": redact_sensitive_payload(event.payload),
            "can_change_event": request.user.has_perm("integrations.change_webhookevent", event.integration),
        },
    )


@login_required
@permission_required(
    "integrations.change_webhookevent",
    raise_exception=True,
)
@require_POST
def webhook_event_retry(request, pk):
    event = get_object_or_404(WebhookEvent.objects.filter(integration_id__in=_accessible_integration_ids(request.user, "integrations.change_webhookevent")), pk=pk)

    try:
        update_webhook_event_status(
            event,
            WebhookEvent.Status.RECEIVED,
        )
        messages.success(
            request,
            "رویداد مجدداً در وضعیت دریافت‌شده قرار گرفت.",
        )
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))

    return redirect(
        "integrations:webhook_event_detail",
        pk=pk,
    )


@login_required
@permission_required(
    "integrations.change_webhookevent",
    raise_exception=True,
)
@require_POST
def webhook_event_ignore(request, pk):
    event = get_object_or_404(WebhookEvent.objects.filter(integration_id__in=_accessible_integration_ids(request.user, "integrations.change_webhookevent")), pk=pk)

    try:
        update_webhook_event_status(
            event,
            WebhookEvent.Status.IGNORED,
        )
        messages.success(request, "رویداد نادیده گرفته شد.")
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))

    return redirect(
        "integrations:webhook_event_detail",
        pk=pk,
    )


@login_required
@permission_required(
    "integrations.view_externalreference",
    raise_exception=True,
)
def external_reference_list(request):
    visible_ids = _accessible_integration_ids(request.user, "integrations.view_externalreference")
    queryset = ExternalReference.objects.filter(integration_id__in=visible_ids).select_related(
        "integration", "integration__organization", "integration__brand"
    )

    search = request.GET.get("q", "").strip()
    integration_id = request.GET.get("integration", "").strip()
    status = request.GET.get("status", "active").strip()
    if status == "active":
        queryset = queryset.filter(is_active=True)
    elif status == "inactive":
        queryset = queryset.filter(is_active=False)

    if search:
        queryset = queryset.filter(
            Q(entity_type__icontains=search)
            | Q(external_id__icontains=search)
            | Q(local_app__icontains=search)
            | Q(local_model__icontains=search)
            | Q(local_object_id__icontains=search)
        )

    if integration_id.isdigit():
        queryset = queryset.filter(integration_id=int(integration_id))

    reference_rows = list(queryset.order_by("-created_at"))
    for item in reference_rows:
        item.can_change = request.user.has_perm("integrations.change_externalreference", item.integration)
        item.can_delete = request.user.has_perm("integrations.delete_externalreference", item.integration)
    return render(
        request,
        "integrations/external_reference_list.html",
        {
            "references": reference_rows,
            "integrations": Integration.objects.filter(pk__in=visible_ids).order_by("name"),
            "search_query": search,
            "selected_integration": integration_id,
            "selected_status": status,
            "can_add_reference": bool(_accessible_integration_ids(request.user, "integrations.add_externalreference")),
        },
    )


@login_required
@permission_required(
    "integrations.add_externalreference",
    raise_exception=True,
)
def external_reference_create(request):
    if request.method == "POST":
        form = ExternalReferenceForm(request.POST)
        allowed_ids = _accessible_integration_ids(request.user, "integrations.add_externalreference")
        form.fields["integration"].queryset = Integration.objects.filter(pk__in=allowed_ids, status=Integration.Status.ACTIVE)

        integration_id = request.POST.get("integration", "")
        by_external = by_local = None
        if integration_id.isdigit() and int(integration_id) in allowed_ids:
            base = ExternalReference.objects.filter(integration_id=int(integration_id))
            by_external = base.filter(
                entity_type=request.POST.get("entity_type", "").strip(),
                external_id=request.POST.get("external_id", "").strip(),
            ).first()
            by_local = base.filter(
                local_app=request.POST.get("local_app", "").strip(),
                local_model=request.POST.get("local_model", "").strip(),
                local_object_id=request.POST.get("local_object_id", "").strip(),
            ).first()
            if by_external and by_local and by_external.pk != by_local.pk:
                form._reference_conflict = True
            else:
                candidate = by_external or by_local
                if candidate and not candidate.is_active:
                    form.instance = candidate

        is_valid = form.is_valid()
        if getattr(form, "_reference_conflict", False):
            form.add_error(None, "شناسه خارجی و رکورد داخلی به دو سابقه غیرفعال متفاوت اشاره می‌کنند؛ ابتدا سوابق را بررسی کنید.")
        elif is_valid:
            if form.cleaned_data["integration"].pk not in allowed_ids:
                raise PermissionDenied
            reference = form.save(commit=False)
            reference.is_active = True
            try:
                reference.save()
            except IntegrityError:
                form.add_error(None, "این شناسه خارجی یا رکورد داخلی هم‌زمان در اتصال دیگری ثبت شده است؛ فهرست را تازه‌سازی و دوباره بررسی کنید.")
            else:
                messages.success(request, "شناسه متناظر ثبت یا سابقه غیرفعال آن بازیابی شد.")
                return redirect("integrations:external_reference_list")
    else:
        form = ExternalReferenceForm()
        allowed_ids = _accessible_integration_ids(request.user, "integrations.add_externalreference")
        form.fields["integration"].queryset = Integration.objects.filter(pk__in=allowed_ids, status=Integration.Status.ACTIVE)

    return render(
        request,
        "integrations/external_reference_form.html",
        {
            "form": form,
            "page_title": "ثبت شناسه متناظر",
        },
    )


@login_required
@permission_required(
    "integrations.change_externalreference",
    raise_exception=True,
)
def external_reference_update(request, pk):
    reference = get_object_or_404(ExternalReference.objects.filter(integration_id__in=_accessible_integration_ids(request.user, "integrations.change_externalreference")), pk=pk, is_active=True)

    if request.method == "POST":
        form = ExternalReferenceForm(
            request.POST,
            instance=reference,
        )
        allowed_ids = _accessible_integration_ids(request.user, "integrations.change_externalreference")
        form.fields["integration"].queryset = Integration.objects.filter(
            Q(pk__in=allowed_ids) | Q(pk=reference.integration_id)
        ).select_related("organization", "brand")

        if form.is_valid():
            try:
                form.save()
            except IntegrityError:
                form.add_error(None, "این شناسه خارجی یا رکورد داخلی قبلاً برای این اتصال ثبت شده است.")
            else:
                messages.success(request, "شناسه متناظر ویرایش شد.")
                return redirect("integrations:external_reference_list")
    else:
        form = ExternalReferenceForm(instance=reference)
        allowed_ids = _accessible_integration_ids(request.user, "integrations.change_externalreference")
        form.fields["integration"].queryset = Integration.objects.filter(
            Q(pk__in=allowed_ids) | Q(pk=reference.integration_id)
        ).select_related("organization", "brand")

    return render(
        request,
        "integrations/external_reference_form.html",
        {
            "form": form,
            "reference": reference,
            "page_title": "ویرایش شناسه متناظر",
        },
    )


@login_required
@permission_required(
    "integrations.delete_externalreference",
    raise_exception=True,
)
@require_POST
def external_reference_delete(request, pk):
    reference = get_object_or_404(ExternalReference.objects.filter(integration_id__in=_accessible_integration_ids(request.user, "integrations.delete_externalreference")), pk=pk, is_active=True)
    reference.is_active = False
    reference.save(update_fields=["is_active", "updated_at"])

    messages.success(request, "شناسه متناظر غیرفعال شد و سابقه آن حفظ شد.")

    return redirect("integrations:external_reference_list")


@login_required
@permission_required(
    "integrations.change_externalreference",
    raise_exception=True,
)
@require_POST
def external_reference_restore(request, pk):
    allowed_ids = _accessible_integration_ids(request.user, "integrations.change_externalreference")
    reference = get_object_or_404(
        ExternalReference.objects.filter(integration_id__in=allowed_ids, is_active=False),
        pk=pk,
    )
    reference.is_active = True
    reference.save(update_fields=["is_active", "updated_at"])
    messages.success(request, "شناسه متناظر بازیابی شد.")
    return redirect("integrations:external_reference_list")


@login_required
@permission_required(
    "integrations.view_synclog",
    raise_exception=True,
)
def sync_log_list(request):
    visible_ids = _accessible_integration_ids(request.user, "integrations.view_synclog")
    queryset = SyncLog.objects.filter(integration_id__in=visible_ids).select_related("integration")

    status = request.GET.get("status", "").strip()
    direction = request.GET.get("direction", "").strip()
    integration_id = request.GET.get("integration", "").strip()

    if status in dict(SyncLog.Status.choices):
        queryset = queryset.filter(status=status)

    if direction in dict(SyncLog.Direction.choices):
        queryset = queryset.filter(direction=direction)

    if integration_id.isdigit():
        queryset = queryset.filter(integration_id=int(integration_id))

    return render(
        request,
        "integrations/sync_log_list.html",
        {
            "logs": queryset,
            "integrations": Integration.objects.filter(pk__in=visible_ids).order_by("name"),
            "status_choices": SyncLog.Status.choices,
            "direction_choices": SyncLog.Direction.choices,
            "selected_status": status,
            "selected_direction": direction,
            "selected_integration": integration_id,
        },
    )


@login_required
@permission_required(
    "integrations.view_synclog",
    raise_exception=True,
)
def sync_log_detail(request, pk):
    log = get_object_or_404(
        SyncLog.objects.filter(integration_id__in=_accessible_integration_ids(request.user, "integrations.view_synclog")).select_related("integration"),
        pk=pk,
    )

    return render(
        request,
        "integrations/sync_log_detail.html",
        {
            "log": log,
            "safe_request_data": redact_sensitive_payload(log.request_data),
            "safe_response_data": redact_sensitive_payload(log.response_data),
        },
    )
