from django.contrib import messages
from datetime import timedelta
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.cache import never_cache

from finance.models import Invoice
from organization.models import Organization, Brand
from .forms import TaxProfileForm, TaxProductCodeForm, TaxInvoiceForm, TaxInvoiceProtocolForm
from .models import TaxProfile, TaxProductCode, TaxInvoice, TaxSubmissionLog, TaxInvoiceItem, TaxInvoicePayment, TaxProductCode as ProductCode, TaxMeasurementUnit
from .services import send_tax_invoice, inquiry_tax_invoice, cancel_tax_invoice, create_tax_invoice_snapshot, query_tax_profile, sync_tax_service_stuff, rebuild_tax_invoice_snapshot, has_definite_rejection, can_rebuild_tax_invoice


def _can(user, perm, obj=None):
    return bool(user.has_perm(perm, obj))


def _stored_file_exists(field_file):
    try:
        return bool(field_file and field_file.name and field_file.storage.exists(field_file.name))
    except (OSError, ValueError):
        return False


def _visible_profiles(user, permission="moadian.view_taxprofile"):
    return [p for p in TaxProfile.objects.select_related("organization", "brand") if _can(user, permission, p)]


def _visible_invoices(user):
    return [i for i in Invoice.objects.select_related("organization", "brand", "counterparty") if _can(user, "finance.view_invoice", i)]


def _eligible_tax_invoices(user):
    existing_ids = set(TaxInvoice.objects.values_list("invoice_id", flat=True))
    return [
        invoice for invoice in _visible_invoices(user)
        if invoice.pk not in existing_ids
        and invoice.status not in [Invoice.Status.DRAFT, Invoice.Status.VOID]
        and invoice.invoice_type != Invoice.InvoiceType.PURCHASE
        and (invoice.currency or "").upper() == "IRR"
        and (_can(user, "moadian.add_taxinvoice", invoice) or _can(user, "moadian.add_taxinvoice"))
    ]


def _eligible_tax_profiles(user):
    return [
        profile for profile in _visible_profiles(user)
        if profile.is_active
        and _stored_file_exists(profile.private_key_file)
        and (_can(user, "moadian.add_taxinvoice", profile) or _can(user, "moadian.add_taxinvoice"))
    ]


def _get_tax_invoice(request, pk, permission="moadian.view_taxinvoice"):
    item = get_object_or_404(TaxInvoice.objects.select_related("invoice", "tax_profile", "invoice__organization", "invoice__brand"), pk=pk)
    if not _can(request.user, permission, item) or not _can(request.user, "finance.view_invoice", item.invoice):
        raise PermissionDenied
    return item


@login_required
def dashboard(request):
    profiles = _visible_profiles(request.user)
    profile_ids = [p.pk for p in profiles]
    invoices = TaxInvoice.objects.filter(tax_profile_id__in=profile_ids).select_related("invoice", "tax_profile")
    visible = [item for item in invoices if _can(request.user, "moadian.view_taxinvoice", item) and _can(request.user, "finance.view_invoice", item.invoice)]
    can_add_profile = bool(
        _can(request.user, "moadian.add_taxprofile")
        or any(_can(request.user, "moadian.add_taxprofile", org) for org in Organization.objects.filter(is_active=True))
        or any(_can(request.user, "moadian.add_taxprofile", brand) for brand in Brand.objects.filter(is_active=True))
    )
    can_add_taxinvoice = bool(_eligible_tax_invoices(request.user) and _eligible_tax_profiles(request.user))
    tool_profiles = [p for p in profiles if p.is_active and _stored_file_exists(p.private_key_file)]
    return render(request, "tax/dashboard.html", {
        "profiles": profiles, "tax_invoices": visible[:10],
        "counts": {"total": len(visible), "draft": sum(x.status == TaxInvoice.Status.DRAFT for x in visible), "sent": sum(x.status == TaxInvoice.Status.SENT for x in visible), "success": sum(x.status == TaxInvoice.Status.SUCCESS for x in visible), "failed": sum(x.status == TaxInvoice.Status.FAILED for x in visible)},
        "can_add_profile": can_add_profile,
        "can_add_taxinvoice": can_add_taxinvoice,
        "can_view_profiles": bool(profiles) or _can(request.user, "moadian.view_taxprofile"),
        "can_view_products": _can(request.user, "moadian.view_taxproductcode"),
        "can_add_product": _can(request.user, "moadian.add_taxproductcode"),
        "can_view_taxinvoices": bool(visible) or _can(request.user, "moadian.view_taxinvoice"),
        "tool_profile": tool_profiles[0] if tool_profiles else None,
    })


@login_required
def profile_detail(request, pk):
    profile = get_object_or_404(TaxProfile.objects.select_related("organization", "brand"), pk=pk)
    if not _can(request.user, "moadian.view_taxprofile", profile):
        raise PermissionDenied
    can_change = _can(request.user, "moadian.change_taxprofile", profile)
    can_tools = _can(request.user, "moadian.change_taxprofile", profile) and profile.is_active and _stored_file_exists(profile.private_key_file)
    recent_invoices = [
        item for item in profile.tax_invoices.select_related("invoice").order_by("-created_at")[:10]
        if _can(request.user, "moadian.view_taxinvoice", item)
        and _can(request.user, "finance.view_invoice", item.invoice)
    ]
    return render(request, "tax/profile_detail.html", {
        "profile": profile,
        "can_change": can_change,
        "can_tools": can_tools,
        "private_key_ready": _stored_file_exists(profile.private_key_file),
        "public_key_ready": _stored_file_exists(profile.public_key_file),
        "recent_invoices": recent_invoices,
    })


@login_required
def profile_list(request):
    profiles = _visible_profiles(request.user)
    for profile in profiles:
        profile.can_change = _can(request.user, "moadian.change_taxprofile", profile)
        profile.private_key_ready = _stored_file_exists(profile.private_key_file)
    can_add = bool(
        _can(request.user, "moadian.add_taxprofile")
        or any(_can(request.user, "moadian.add_taxprofile", org) for org in Organization.objects.filter(is_active=True))
        or any(_can(request.user, "moadian.add_taxprofile", brand) for brand in Brand.objects.filter(is_active=True))
    )
    return render(request, "tax/profile_list.html", {"profiles": profiles, "can_add_profile": can_add})


def _profile_target_allowed(user, permission, profile):
    return bool(
        _can(user, permission)
        or _can(user, permission, profile.organization)
        or (profile.brand_id and _can(user, permission, profile.brand))
    )


def _add_model_validation_errors(form, error):
    if hasattr(error, "message_dict"):
        for field, errors in error.message_dict.items():
            form.add_error(field if field in form.fields else None, errors)
    else:
        form.add_error(None, error)


def _scope_profile_form(request, form, permission):
    from organization.models import Brand
    all_brands = list(Brand.objects.filter(is_active=True).select_related("organization"))
    allowed_brand_ids = [brand.pk for brand in all_brands if _can(request.user, permission, brand) or _can(request.user, permission)]
    allowed_org_ids = [org.pk for org in Organization.objects.filter(is_active=True) if _can(request.user, permission, org) or _can(request.user, permission)]
    allowed_org_ids = list(set(allowed_org_ids + [brand.organization_id for brand in all_brands if brand.pk in allowed_brand_ids]))
    form.fields["organization"].queryset = Organization.objects.filter(pk__in=allowed_org_ids)
    form.fields["brand"].queryset = Brand.objects.filter(pk__in=allowed_brand_ids)
    if form.instance.pk:
        form.fields["organization"].queryset = (form.fields["organization"].queryset | Organization.objects.filter(pk=form.instance.organization_id))
        if form.instance.brand_id:
            form.fields["brand"].queryset = (form.fields["brand"].queryset | Brand.objects.filter(pk=form.instance.brand_id))
    return form


@login_required
@transaction.atomic
def profile_create(request):
    if request.method == "POST":
        form = _scope_profile_form(request, TaxProfileForm(request.POST, request.FILES), "moadian.add_taxprofile")
        if form.is_valid():
            obj = form.save(commit=False)
            if not _profile_target_allowed(request.user, "moadian.add_taxprofile", obj):
                form.add_error("brand", "برای ایجاد پرونده در این سازمان/برند دسترسی ندارید.")
            else:
                obj.created_by = request.user
                try:
                    obj.full_clean()
                    obj.save()
                except ValidationError as exc:
                    _add_model_validation_errors(form, exc)
                else:
                    messages.success(request, "پرونده مالیاتی ثبت شد. وضعیت کلیدها را بررسی کنید.")
                    return redirect("tax:profile_detail", pk=obj.pk)
    else:
        form = _scope_profile_form(request, TaxProfileForm(), "moadian.add_taxprofile")
    return render(request, "tax/form.html", {"form": form, "title": "ثبت پرونده مالیاتی"})


@login_required
@transaction.atomic
def profile_update(request, pk):
    obj = get_object_or_404(TaxProfile.objects.select_for_update(), pk=pk)
    if not _can(request.user, "moadian.change_taxprofile", obj):
        raise PermissionDenied
    if request.method == "POST":
        form = _scope_profile_form(request, TaxProfileForm(request.POST, request.FILES, instance=obj), "moadian.change_taxprofile")
        if form.is_valid():
            updated = form.save(commit=False)
            if not _profile_target_allowed(request.user, "moadian.change_taxprofile", updated):
                form.add_error("brand", "برای انتقال پرونده به این سازمان/برند دسترسی ندارید.")
            else:
                old_private_name = obj.private_key_file.name if obj.private_key_file else ""
                old_public_name = obj.public_key_file.name if obj.public_key_file else ""
                try:
                    updated.full_clean()
                    updated.save()
                except ValidationError as exc:
                    _add_model_validation_errors(form, exc)
                else:
                    private_storage = obj.private_key_file.storage if obj.private_key_file else updated.private_key_file.storage
                    public_storage = obj.public_key_file.storage if obj.public_key_file else updated.public_key_file.storage
                    if old_private_name and updated.private_key_file.name != old_private_name:
                        transaction.on_commit(lambda storage=private_storage, name=old_private_name: storage.delete(name))
                    if old_public_name and updated.public_key_file and updated.public_key_file.name != old_public_name:
                        transaction.on_commit(lambda storage=public_storage, name=old_public_name: storage.delete(name))
                    messages.success(request, "پرونده مالیاتی بروزرسانی شد.")
                    return redirect("tax:profile_detail", pk=updated.pk)
    else:
        form = _scope_profile_form(request, TaxProfileForm(instance=obj), "moadian.change_taxprofile")
    return render(request, "tax/form.html", {
        "form": form, "title": "ویرایش پرونده مالیاتی",
        "private_key_ready": _stored_file_exists(obj.private_key_file),
        "public_key_ready": _stored_file_exists(obj.public_key_file),
    })


@login_required
@never_cache
@ensure_csrf_cookie
def profile_tools(request, pk):
    profile = get_object_or_404(TaxProfile, pk=pk)
    if not _can(request.user, "moadian.view_taxprofile", profile):
        raise PermissionDenied
    response = None
    action = ""
    if request.method == "POST":
        if not _can(request.user, "moadian.change_taxprofile", profile):
            raise PermissionDenied
        action = request.POST.get("action", "")
        try:
            response = query_tax_profile(profile, action)
        except ValidationError as exc:
            messages.error(request, "; ".join(exc.messages))
        except Exception as exc:
            messages.error(request, f"استعلام انجام نشد: {str(exc)[:500]}")
    return render(request, "tax/profile_tools.html", {
        "profile": profile,
        "response": response,
        "selected_action": action,
        "can_run_queries": _can(request.user, "moadian.change_taxprofile", profile),
    })


@login_required
def product_list(request):
    if not (_can(request.user, "moadian.view_taxproductcode") or _can(request.user, "moadian.add_taxproductcode")):
        raise PermissionDenied
    products = list(TaxProductCode.objects.all())
    can_change = _can(request.user, "moadian.change_taxproductcode")
    for product in products:
        product.can_change = can_change
    return render(request, "tax/product_list.html", {
        "products": products,
        "can_add_product": _can(request.user, "moadian.add_taxproductcode"),
    })


@login_required
@never_cache
@ensure_csrf_cookie
def product_create(request):
    if not _can(request.user, "moadian.add_taxproductcode"):
        raise PermissionDenied
    if request.method == "POST":
        form = TaxProductCodeForm(request.POST)
        if form.is_valid():
            try:
                form.save()
            except IntegrityError:
                form.add_error("product_code", "این شناسه کالا/خدمت قبلاً ثبت شده است.")
            else:
                messages.success(request, "شناسه کالا/خدمت ثبت شد.")
                return redirect("tax:product_list")
    else:
        form = TaxProductCodeForm()
    return render(request, "tax/form.html", {"form": form, "title": "ثبت شناسه کالا/خدمت"})


@login_required
@never_cache
@ensure_csrf_cookie
def product_update(request, pk):
    if not _can(request.user, "moadian.change_taxproductcode"):
        raise PermissionDenied
    obj = get_object_or_404(TaxProductCode, pk=pk)
    if request.method == "POST":
        form = TaxProductCodeForm(request.POST, instance=obj)
        if form.is_valid():
            try:
                form.save()
            except IntegrityError:
                form.add_error("product_code", "این شناسه کالا/خدمت قبلاً ثبت شده است.")
            else:
                messages.success(request, "شناسه کالا/خدمت بروزرسانی شد.")
                return redirect("tax:product_list")
    else:
        form = TaxProductCodeForm(instance=obj)
    return render(request, "tax/form.html", {"form": form, "title": "ویرایش شناسه کالا/خدمت"})


@login_required
def tax_invoice_list(request):
    rows = TaxInvoice.objects.select_related("invoice", "tax_profile", "invoice__organization", "invoice__brand")
    rows = [row for row in rows if _can(request.user, "moadian.view_taxinvoice", row) and _can(request.user, "finance.view_invoice", row.invoice)]
    can_add = bool(_eligible_tax_invoices(request.user) and _eligible_tax_profiles(request.user))
    return render(request, "tax/invoice_list.html", {"tax_invoices": rows, "can_add_taxinvoice": can_add})


@login_required
def tax_invoice_create(request):
    visible_invoices = [invoice for invoice in _visible_invoices(request.user) if _can(request.user, "moadian.add_taxinvoice", invoice) or _can(request.user, "moadian.add_taxinvoice")]
    profiles = _visible_profiles(request.user)
    existing_invoice_ids = TaxInvoice.objects.values_list("invoice_id", flat=True)
    invoice_queryset = Invoice.objects.filter(pk__in=[i.pk for i in visible_invoices]).exclude(
        pk__in=existing_invoice_ids
    ).exclude(status__in=[Invoice.Status.DRAFT, Invoice.Status.VOID]).exclude(
        invoice_type=Invoice.InvoiceType.PURCHASE
    )
    profile_queryset = TaxProfile.objects.filter(pk__in=[p.pk for p in profiles], is_active=True)
    allowed_profile_ids = [profile.pk for profile in profile_queryset if _stored_file_exists(profile.private_key_file) and (_can(request.user, "moadian.add_taxinvoice", profile) or _can(request.user, "moadian.add_taxinvoice"))]
    profile_queryset = TaxProfile.objects.filter(pk__in=allowed_profile_ids, is_active=True)
    visible_reference_ids = [row.pk for row in TaxInvoice.objects.select_related("invoice", "tax_profile")
                             if _can(request.user, "moadian.view_taxinvoice", row)
                             and _can(request.user, "finance.view_invoice", row.invoice)
                             and row.status == TaxInvoice.Status.SUCCESS and bool(row.tax_id)]
    reference_queryset = TaxInvoice.objects.filter(pk__in=visible_reference_ids, status=TaxInvoice.Status.SUCCESS).select_related("invoice", "tax_profile")
    if request.method == "POST":
        form = TaxInvoiceForm(request.POST, invoice_queryset=invoice_queryset, profile_queryset=profile_queryset, reference_queryset=reference_queryset)
        if form.is_valid():
            obj = form.save(commit=False)
            if not (_can(request.user, "moadian.add_taxinvoice", obj.invoice) or _can(request.user, "moadian.add_taxinvoice")):
                raise PermissionDenied
            if not (_can(request.user, "moadian.add_taxinvoice", obj.tax_profile) or _can(request.user, "moadian.add_taxinvoice")):
                raise PermissionDenied
            obj.created_by = request.user
            try:
                with transaction.atomic():
                    locked_invoice = Invoice.objects.select_for_update().get(pk=obj.invoice_id)
                    locked_profile = TaxProfile.objects.select_for_update().get(pk=obj.tax_profile_id)
                    if not locked_profile.is_active:
                        raise ValidationError({"tax_profile": "پرونده مالیاتی غیرفعال است."})
                    if TaxInvoice.objects.filter(invoice_id=locked_invoice.pk).exists():
                        raise ValidationError({"invoice": "برای این فاکتور پرونده مالیاتی دیگری ثبت شده است."})
                    obj.invoice = locked_invoice
                    obj.tax_profile = locked_profile
                    obj.full_clean()
                    obj.save()
                    obj._protocol_inty = int(form.cleaned_data["inty"])
                    create_tax_invoice_snapshot(obj)
                    protocol_header = dict(obj.header_data or {})
                    protocol_header["inty"] = int(form.cleaned_data["inty"])
                    protocol_header["inp"] = int(form.cleaned_data["inp"])
                    protocol_header["ins"] = int(form.cleaned_data["ins"])
                    reference = form.cleaned_data.get("reference_tax_invoice")
                    if reference:
                        protocol_header["irtaxid"] = reference.tax_id
                    else:
                        protocol_header.pop("irtaxid", None)
                    obj.header_data = protocol_header
                    obj.save(update_fields=["header_data", "updated_at"])
            except ValidationError as exc:
                _add_model_validation_errors(form, exc)
            except IntegrityError:
                form.add_error("invoice", "برای این فاکتور قبلاً پرونده مالیاتی ایجاد شده است.")
            else:
                messages.success(request, "پرونده ارسال مالیاتی برای فاکتور ایجاد شد.")
                return redirect("tax:invoice_detail", pk=obj.pk)
    else:
        form = TaxInvoiceForm(invoice_queryset=invoice_queryset, profile_queryset=profile_queryset, reference_queryset=reference_queryset)
    form.fields["invoice"].label = "فاکتور صادرشده در امور مالی"
    form.fields["invoice"].help_text = "فقط فاکتور فروش صادرشده با واحد پول ریال قابل انتخاب است. طرف حساب و اطلاعات هویتی خریدار از پرونده طرف حساب خوانده می‌شود."
    form.fields["tax_profile"].label = "پرونده مالیاتی فروشنده"
    form.fields["tax_profile"].help_text = "پرونده باید متعلق به همان سازمان و در صورت تعیین برند، متعلق به همان برند فاکتور باشد. برای ارسال واقعی، کلید خصوصی معتبر الزامی است."
    form.fields["reference_tax_invoice"].label = "صورتحساب مرجع (برای اصلاحی/برگشت)"
    return render(request, "tax/invoice_create.html", {
        "form": form, "title": "آماده‌سازی صورتحساب مودیان",
        "has_ready_profiles": bool(allowed_profile_ids),
    })


@login_required
def invoice_protocol_edit(request, pk):
    item = _get_tax_invoice(request, pk, "moadian.change_taxinvoice")
    if item.status not in (TaxInvoice.Status.DRAFT, TaxInvoice.Status.FAILED) or item.uid or item.tax_id:
        messages.error(request, "پس از دریافت شناسه یا ارسال موفق، ویرایش پروتکل مجاز نیست.")
        return redirect("tax:invoice_detail", pk=item.pk)
    if request.method == "POST":
        form = TaxInvoiceProtocolForm(request.POST)
        if form.is_valid():
            header = form.cleaned_data["header_data"]
            body = form.cleaned_data["body_data"]
            payments = form.cleaned_data["payments_data"]
            # Protocol snapshots remain raw DTO dictionaries; optional keys are never discarded.
            with transaction.atomic():
                locked = TaxInvoice.objects.select_for_update().get(pk=item.pk)
                if locked.uid or locked.tax_id or locked.status not in (TaxInvoice.Status.DRAFT, TaxInvoice.Status.FAILED):
                    raise PermissionDenied
                locked.header_data = header
                locked.save(update_fields=["header_data", "updated_at"])
                locked.items.all().delete()
                for number, payload in enumerate(body, 1):
                    code = str(payload.get("sstid") or "")
                    unit_code = str(payload.get("mu") or "")
                    TaxInvoiceItem.objects.create(
                        tax_invoice=locked, row_number=number,
                        product_code=ProductCode.objects.filter(product_code=code).first(),
                        measurement_unit=TaxMeasurementUnit.objects.filter(code=unit_code).first() if unit_code else None,
                        product_identifier=code, description=str(payload.get("sstt") or ""),
                        quantity=payload.get("am"), unit_price=payload.get("fee"),
                        total_amount=payload.get("tsstam"), payload=payload,
                    )
                locked.payment_details.all().delete()
                for number, payload in enumerate(payments, 1):
                    paid_at = payload.get("pdt")
                    try:
                        paid_at = int(paid_at) if paid_at not in (None, "") else None
                    except (TypeError, ValueError):
                        paid_at = None
                    TaxInvoicePayment.objects.create(
                        tax_invoice=locked, row_number=number, amount=payload.get("pv"),
                        paid_at=paid_at, payload=payload,
                    )
            messages.success(request, "ساختار کامل هدر، بادی و پرداخت‌ها ذخیره شد.")
            return redirect("tax:invoice_detail", pk=item.pk)
    else:
        import json
        form = TaxInvoiceProtocolForm(initial={
            "header_data": item.header_data or {},
            "body_data": list(item.items.order_by("row_number").values_list("payload", flat=True)),
            "payments_data": list(item.payment_details.order_by("row_number").values_list("payload", flat=True)),
        })
    return render(request, "tax/protocol_edit.html", {"item": item, "form": form})


@login_required
def invoice_detail(request, pk):
    item = _get_tax_invoice(request, pk)
    log_queryset = item.logs.select_related("performed_by").all()
    logs = list(log_queryset)
    recent_cutoff = timezone.now() - timedelta(minutes=5)
    for log in logs:
        log.is_in_progress = (
            not log.succeeded
            and log.created_at >= recent_cutoff
            and log.error_message in [
                "[IN_PROGRESS] ارسال در حال انجام است.",
                "[IN_PROGRESS] درخواست ابطال در حال انجام است.",
            ]
        )
    send_in_progress = log_queryset.filter(
        action=TaxSubmissionLog.Action.SEND, succeeded=False,
        error_message="[IN_PROGRESS] ارسال در حال انجام است.", created_at__gte=recent_cutoff,
    ).exists()
    cancel_in_progress = log_queryset.filter(
        action=TaxSubmissionLog.Action.CANCEL, succeeded=False,
        error_message="[IN_PROGRESS] درخواست ابطال در حال انجام است.", created_at__gte=recent_cutoff,
    ).exists()
    can_send = (
        _can(request.user, "moadian.send_taxinvoice", item.tax_profile)
        and item.status == TaxInvoice.Status.DRAFT
        and item.tax_profile.is_active
        and _stored_file_exists(item.tax_profile.private_key_file)
        and item.invoice.status not in [Invoice.Status.DRAFT, Invoice.Status.VOID]
        and item.invoice.invoice_type != Invoice.InvoiceType.PURCHASE
        and (item.invoice.currency or "").upper() == "IRR"
        and not send_in_progress
    )
    can_inquiry = _can(request.user, "moadian.inquiry_taxinvoice", item.tax_profile) and bool(item.uid or item.reference_number or item.cancel_uid)
    can_rebuild = (
        _can(request.user, "moadian.send_taxinvoice", item.tax_profile)
        and can_rebuild_tax_invoice(item)
        and item.tax_profile.is_active
        and _stored_file_exists(item.tax_profile.private_key_file)
        and item.invoice.status not in [Invoice.Status.DRAFT, Invoice.Status.VOID]
        and item.invoice.invoice_type != Invoice.InvoiceType.PURCHASE
        and (item.invoice.currency or "").upper() == "IRR"
        and not send_in_progress
        and not cancel_in_progress
    )
    can_cancel = _can(request.user, "moadian.send_taxinvoice", item.tax_profile) and bool(item.tax_id) and item.status == TaxInvoice.Status.SUCCESS and not cancel_in_progress
    header = item.header_data or {}
    buyer_type = {1: "حقیقی", 2: "حقوقی", 3: "اتباع/شخص خارجی"}.get(header.get("tob"), "مشخص نشده")
    invoice_type = {1: "نوع اول - خریدار با اطلاعات هویتی", 2: "نوع دوم - بدون اطلاعات خریدار", 3: "نوع سوم - رسید کارتخوان/درگاه"}.get(header.get("inty"), "نوع پشتیبانی‌نشده / نیازمند بررسی")
    invoice_pattern = {1: "فروش کالا و خدمات"}.get(header.get("inp"), "الگوی پشتیبانی‌نشده / نیازمند بررسی")
    settlement = {1: "نقدی", 2: "نسیه", 3: "نقدی و نسیه"}.get(header.get("setm"), "مشخص نشده")
    invoice_subject = {1: "اصلی", 2: "اصلاحی", 3: "ابطالی", 4: "برگشت از فروش"}.get(header.get("ins"), "موضوع پشتیبانی‌نشده / نیازمند بررسی")
    return render(request, "tax/invoice_detail.html", {
        "item": item, "logs": logs,
        "can_send": can_send, "can_inquiry": can_inquiry, "can_cancel": can_cancel, "can_rebuild": can_rebuild,
        "send_in_progress": send_in_progress, "cancel_in_progress": cancel_in_progress,
        "private_key_ready": _stored_file_exists(item.tax_profile.private_key_file),
        "buyer_type_display": buyer_type, "invoice_type_display": invoice_type,
        "invoice_pattern_display": invoice_pattern, "settlement_display": settlement,
        "invoice_subject_display": invoice_subject,
    })


@login_required
@require_POST
def invoice_send(request, pk):
    item = _get_tax_invoice(request, pk)
    if not _can(request.user, "moadian.send_taxinvoice", item.tax_profile):
        raise PermissionDenied
    try:
        result = send_tax_invoice(item, request.user)
        if result.status == TaxInvoice.Status.FAILED:
            messages.error(request, "سامانه برای ارسال صورتحساب خطا برگرداند؛ جزئیات را در بخش خطاها و تاریخچه بررسی کنید.")
        else:
            messages.success(request, "درخواست ارسال به سامانه مودیان ثبت شد. نتیجه نهایی را با استعلام بررسی کنید.")
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    except Exception:
        messages.error(request, "ارسال انجام نشد؛ جزئیات فنی در تاریخچه عملیات ثبت شده است.")
    return redirect("tax:invoice_detail", pk=pk)



@login_required
@require_POST
def invoice_rebuild_send(request, pk):
    item = _get_tax_invoice(request, pk)
    if not _can(request.user, "moadian.send_taxinvoice", item.tax_profile):
        raise PermissionDenied
    try:
        rebuild_tax_invoice_snapshot(item, request.user)
        result = send_tax_invoice(item, request.user)
        if result.status == TaxInvoice.Status.FAILED:
            messages.error(request, "صورتحساب جدید ساخته شد اما سامانه پاسخ خطا داد؛ UID جدید و تاریخچه را بررسی کنید.")
        else:
            messages.success(request, "نسخه جدید صورتحساب از اطلاعات فعلی فاکتور مالی ساخته و برای ارسال ثبت شد. UID قبلی در تاریخچه آرشیو شده است.")
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    except Exception:
        messages.error(request, "بازسازی/ارسال انجام نشد؛ تاریخچه عملیات را بررسی کنید.")
    return redirect("tax:invoice_detail", pk=pk)


@login_required
@require_POST
def invoice_inquiry(request, pk):
    item = _get_tax_invoice(request, pk)
    if not _can(request.user, "moadian.inquiry_taxinvoice", item.tax_profile):
        raise PermissionDenied
    try:
        inquiry_tax_invoice(item, request.user)
        messages.success(request, "وضعیت صورتحساب از سامانه استعلام شد.")
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    except Exception:
        messages.error(request, "استعلام انجام نشد؛ جزئیات فنی در تاریخچه عملیات ثبت شده است.")
    return redirect("tax:invoice_detail", pk=pk)


@login_required
@require_POST
def invoice_cancel(request, pk):
    item = _get_tax_invoice(request, pk)
    if not _can(request.user, "moadian.send_taxinvoice", item.tax_profile):
        raise PermissionDenied
    try:
        result = cancel_tax_invoice(item, request.user)
        if result.status == TaxInvoice.Status.CANCEL_PENDING:
            messages.success(request, "درخواست ابطال ارسال شد؛ نتیجه نهایی را با استعلام بررسی کنید.")
        else:
            messages.error(request, "سامانه درخواست ابطال را نپذیرفت؛ جزئیات را در بخش خطاها بررسی کنید.")
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    except Exception:
        messages.error(request, "ابطال انجام نشد؛ جزئیات فنی در تاریخچه عملیات ثبت شده است.")
    return redirect("tax:invoice_detail", pk=pk)
