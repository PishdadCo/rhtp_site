from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.db.models import Sum
from datetime import timedelta
import uuid

from parties.models import Address
from .models import TaxInvoice, TaxSubmissionLog, TaxProfile, MoadianSerialSequence
from .utils.api import TaxApi
from .serials import invoice_serial_hex, validate_company_buyer_identifiers


_DIGIT_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _normalize_digits(value):
    return str(value or "").translate(_DIGIT_TRANSLATION)


def _integer(value):
    return int(Decimal(value or 0).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def build_api(profile, require_active=False):
    # Read key material while holding a short row lock so a concurrent profile
    # update cannot delete/replace the file during the read.
    with transaction.atomic():
        profile = TaxProfile.objects.select_for_update().get(pk=profile.pk)
        if require_active and not profile.is_active:
            raise ValidationError("پرونده مالیاتی غیرفعال است.")
        if not profile.private_key_file or not profile.private_key_file.name:
            raise ValidationError("فایل کلید خصوصی در پرونده مالیاتی ثبت نشده است.")
        if not profile.private_key_file.storage.exists(profile.private_key_file.name):
            raise ValidationError("فایل کلید خصوصی در فضای ذخیره‌سازی پیدا نشد؛ از صفحه پرونده مالیاتی آن را دوباره بارگذاری کنید.")
        with profile.private_key_file.open("rb") as key_file:
            private_key = key_file.read()
        public_key = None
        if profile.public_key_file and profile.public_key_file.name and profile.public_key_file.storage.exists(profile.public_key_file.name):
            with profile.public_key_file.open("rb") as key_file:
                public_key = key_file.read().decode("utf-8")
        economic_code = _normalize_digits(profile.economic_code)
        fiscal_id = profile.fiscal_id
        environment = profile.environment

    api = TaxApi(
        economic_code=economic_code,
        fiscalId=fiscal_id,
        private_key=private_key,
        public_key=public_key,
        return_content=False,
    )
    base_url = "https://sandboxrc.tax.gov.ir/req/api/self-tsp" if environment == TaxProfile.Environment.SANDBOX else "https://tp.tax.gov.ir/req/api/self-tsp"
    api.TAX_API_URL = base_url
    api.sync_url = f"{base_url}/sync"
    api.async_url = f"{base_url}/async/normal-enqueue"
    return api



def query_tax_profile(profile, action):
    """Run supported read-only Moadian profile/catalog queries."""
    allowed = {
        "server": lambda api: api.get_server_information(),
        "fiscal": lambda api: api.get_fiscal_information(),
        "economic": lambda api: api.get_economic_code_information(),
        "service_stuff": lambda api: api.get_service_stuff_list(page=1, size=50),
    }
    if action not in allowed:
        raise ValidationError("عملیات استعلام معتبر نیست.")
    if not profile.is_active:
        raise ValidationError("پرونده مالیاتی غیرفعال است.")
    if not (profile.economic_code or "").strip():
        raise ValidationError("کد اقتصادی رسمی پرونده مالیاتی تکمیل نشده است؛ شناسه ملی را به‌جای آن استفاده نکنید.")
    api = build_api(profile, require_active=True)
    return allowed[action](api)

def sync_tax_service_stuff(profile, page_size=50, max_pages=1):
    """Fetch service/stuff identifiers and safely upsert only fields present in this schema."""
    from decimal import Decimal, InvalidOperation
    from .models import TaxProductCode

    if not profile.is_active:
        raise ValidationError("پرونده مالیاتی غیرفعال است.")
    if not (profile.economic_code or "").strip():
        raise ValidationError("کد اقتصادی رسمی پرونده مالیاتی تکمیل نشده است.")
    api = build_api(profile, require_active=True)
    created = updated = received = invalid = pages = 0
    reported_total = None
    last_count = 0
    for page in range(1, max_pages + 1):
        response = api.get_service_stuff_list(page=page, size=page_size)
        payload = response
        if isinstance(payload, dict):
            result = payload.get("result")
            if isinstance(result, dict):
                payload = result.get("data") or result
            elif result is not None:
                payload = result
            else:
                payload = payload.get("data", payload)
        if isinstance(payload, dict):
            rows = payload.get("items") or payload.get("list") or payload.get("result") or []
            pagination = payload.get("pagination") or {}
            try:
                reported_total = int(pagination.get("total")) if pagination.get("total") is not None else None
            except (TypeError, ValueError):
                reported_total = None
        elif isinstance(payload, list):
            rows = payload
        else:
            raise ValidationError(f"پاسخ صفحه {page} فهرست شناسه‌ها قابل شناسایی نیست.")
        pages += 1
        if not isinstance(rows, list):
            raise ValidationError(f"فهرست صفحه {page} آرایه معتبر نیست.")
        last_count = len(rows)
        if not rows:
            break
        for row in rows:
            if not isinstance(row, dict):
                invalid += 1
                continue
            code = _normalize_digits(row.get("itemId") or row.get("productCode") or row.get("code") or "").strip()
            if not code or len(code) > 20 or not code.isascii() or not code.isdigit():
                invalid += 1
                continue
            raw_rate = row.get("tax", row.get("vatRate", row.get("taxRate", 0)))
            if isinstance(raw_rate, dict):
                raw_rate = raw_rate.get("rate", raw_rate.get("value", 0))
            try:
                rate = Decimal(str(raw_rate or 0).replace("%", "").strip())
            except (InvalidOperation, TypeError, ValueError):
                invalid += 1
                continue
            if rate < 0 or rate > 100:
                invalid += 1
                continue
            title = str(row.get("title") or row.get("description") or row.get("name") or "").strip()[:255]
            obj, was_created = TaxProductCode.objects.get_or_create(
                product_code=code,
                defaults={"title": title or f"شناسه رسمی {code}", "vat_rate": rate, "is_active": True},
            )
            if was_created:
                created += 1
            else:
                changed = []
                obj.vat_rate = rate
                obj.is_active = True
                changed.extend(["vat_rate", "is_active", "updated_at"])
                if title and title != obj.title:
                    obj.title = title
                    changed.append("title")
                obj.save(update_fields=list(dict.fromkeys(changed)))
                updated += 1
            received += 1
        if reported_total is not None and page * page_size >= reported_total:
            break
        if len(rows) < page_size:
            break
    complete = (received >= reported_total) if reported_total is not None else (pages > 0 and 0 < last_count < page_size)
    return {"success": True, "complete": complete, "pages": pages, "received": received,
            "created": created, "updated": updated, "invalid": invalid, "reported_total": reported_total,
            "note": "در این نسخه فقط کد، عنوان و نرخ ذخیره می‌شود؛ واحد اندازه‌گیری مستقل و در ردیف فاکتور انتخاب می‌شود."}


def _buyer_data(party):
    if party.status != "active":
        raise ValidationError("طرف حساب فاکتور غیرفعال یا مسدود است.")
    data = {"tob": 2 if party.party_type == "company" else 1}
    if party.party_type == "company" and hasattr(party, "company_profile"):
        company = party.company_profile
        data["tinb"] = _normalize_digits(company.economic_code) or None
        data["bid"] = _normalize_digits(company.national_id) or None
    elif party.party_type == "person" and hasattr(party, "person_profile"):
        data["bid"] = _normalize_digits(party.person_profile.national_id) or None
    if not data.get("bid"):
        raise ValidationError("شناسه ملی/کد ملی خریدار در پرونده طرف حساب ثبت نشده است.")
    if party.party_type == "company":
        data["bid"], data["tinb"] = validate_company_buyer_identifiers(data.get("bid"), data.get("tinb"))
    else:
        if not data["bid"].isascii() or not data["bid"].isdigit() or len(data["bid"]) != 10:
            raise ValidationError("کد ملی خریدار حقیقی باید دقیقاً ۱۰ رقم لاتین باشد.")
    address = Address.objects.filter(party=party, is_active=True).order_by("-is_primary", "id").first()
    if address:
        postal_code = _normalize_digits(address.postal_code)
        if postal_code and (not postal_code.isascii() or not postal_code.isdigit()):
            raise ValidationError("کد پستی خریدار باید فقط شامل رقم لاتین باشد.")
        data["bpc"] = postal_code or None
    return data


def _moadian_fiscal_year(invoice):
    """Return the Jalali year of the invoice issue date."""
    if not invoice.issue_date:
        raise ValidationError("برای تخصیص سریال مؤدیان، تاریخ صدور فاکتور الزامی است.")
    from config.jalali import gregorian_to_jalali
    year, _, _ = gregorian_to_jalali(invoice.issue_date)
    return str(year)


def _invoice_number_protocol_serial(invoice):
    """Use the ten numeric digits of the internal invoice number as Moadian's hex serial.

    Example: S-1405-000001 -> inno 1405000001. The numeric value is parsed
    as hexadecimal so taxid's ten-character serial component is identical.
    """
    raw = _normalize_digits(getattr(invoice, "invoice_number", ""))
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) != 10 or not digits.isascii():
        raise ValidationError(
            "شماره داخلی فاکتور باید دقیقاً ۱۰ رقم عددی داشته باشد تا عیناً به‌عنوان سریال هگزادسیمال مؤدیان استفاده شود."
        )
    try:
        serial = int(digits, 16)
    except ValueError:
        raise ValidationError("شماره داخلی فاکتور برای سریال مؤدیان معتبر نیست.")
    if serial <= 0:
        raise ValidationError("سریال مؤدیان باید بزرگتر از صفر باشد.")
    return serial


@transaction.atomic
def _allocate_moadian_serial(tax_invoice):
    """Use the internal invoice number as the stable 10-character Moadian serial."""
    locked = TaxInvoice.objects.select_for_update().select_related(
        "invoice", "tax_profile"
    ).get(pk=tax_invoice.pk)
    fiscal_year = _moadian_fiscal_year(locked.invoice)
    desired_serial = _invoice_number_protocol_serial(locked.invoice)

    if locked.uid and locked.status in (
        TaxInvoice.Status.SENT, TaxInvoice.Status.SUCCESS,
        TaxInvoice.Status.CANCEL_PENDING, TaxInvoice.Status.CANCELLED,
    ):
        if locked.protocol_serial == desired_serial and locked.protocol_fiscal_year == fiscal_year:
            tax_invoice.protocol_serial = desired_serial
            tax_invoice.protocol_fiscal_year = fiscal_year
            return desired_serial
        raise ValidationError(
            "برای صورتحساب دارای UID ارسال‌شده، سریال قابل تغییر نیست؛ ابتدا وضعیت آن را تعیین تکلیف کنید."
        )

    sequence, _ = MoadianSerialSequence.objects.get_or_create(
        tax_profile=locked.tax_profile,
        fiscal_year=fiscal_year,
        defaults={"last_number": 0},
    )
    sequence = MoadianSerialSequence.objects.select_for_update().get(pk=sequence.pk)

    # Accepted invoices are the authority for monotonicity. Failed/rejected
    # attempts do not reserve a serial in Moadian and must not replace the
    # internal invoice number chosen by the finance module.
    prior = TaxInvoice.objects.filter(
        tax_profile=locked.tax_profile,
        invoice__issue_date__isnull=False,
        status__in=(TaxInvoice.Status.SENT, TaxInvoice.Status.SUCCESS,
                    TaxInvoice.Status.CANCEL_PENDING, TaxInvoice.Status.CANCELLED),
    ).exclude(pk=locked.pk).only(
        "id", "protocol_serial", "protocol_fiscal_year", "header_data", "invoice__issue_date"
    )
    from config.jalali import gregorian_to_jalali
    prior_numbers = []
    for row in prior:
        if str(gregorian_to_jalali(row.invoice.issue_date)[0]) != fiscal_year:
            continue
        if row.protocol_serial and row.protocol_fiscal_year == fiscal_year:
            prior_numbers.append(int(row.protocol_serial))
            continue
        old_inno = str((row.header_data or {}).get("inno") or "")
        try:
            if len(old_inno) == 10:
                prior_numbers.append(int(old_inno, 16))
        except ValueError:
            pass
    if prior_numbers and desired_serial <= max(prior_numbers):
        raise ValidationError(
            "شماره داخلی این فاکتور از سریال صورتحساب‌های پذیرفته‌شده قبلی بزرگتر نیست؛ برای جلوگیری از سریال تکراری/غیرصعودی ارسال متوقف شد."
        )

    if locked.protocol_serial != desired_serial or locked.protocol_fiscal_year != fiscal_year:
        locked.protocol_serial = desired_serial
        locked.protocol_fiscal_year = fiscal_year
        locked.save(update_fields=["protocol_serial", "protocol_fiscal_year", "updated_at"])
    sequence.last_number = max(int(sequence.last_number or 0), desired_serial)
    sequence.save(update_fields=["last_number", "updated_at"])
    tax_invoice.protocol_serial = desired_serial
    tax_invoice.protocol_fiscal_year = fiscal_year
    return desired_serial


def build_invoice_packet(tax_invoice):
    invoice = tax_invoice.invoice
    profile = tax_invoice.tax_profile
    if invoice.status in ("draft", "void"):
        raise ValidationError("فقط فاکتور صادرشده و معتبر قابل ارسال به سامانه مودیان است.")
    if invoice.invoice_type == "purchase":
        raise ValidationError("ارسال فاکتور خرید به‌عنوان صورتحساب فروشنده در این نسخه پشتیبانی نمی‌شود.")
    if (invoice.currency or "").upper() != "IRR":
        raise ValidationError("ارسال فاکتور با ارز غیر از ریال در این نسخه پشتیبانی نمی‌شود؛ تبدیل ارز تعریف نشده است.")
    if not profile.is_active:
        raise ValidationError("پرونده مالیاتی غیرفعال است.")
    if invoice.organization_id != profile.organization_id:
        raise ValidationError("پرونده مالیاتی و فاکتور باید متعلق به یک سازمان باشند.")
    if profile.brand_id and invoice.brand_id != profile.brand_id:
        raise ValidationError("برند پرونده مالیاتی با برند فاکتور مطابقت ندارد.")
    lines = list(invoice.lines.all())
    if not lines:
        raise ValidationError("فاکتور باید حداقل یک ردیف داشته باشد.")

    protocol_inty = int(getattr(tax_invoice, "_protocol_inty", 1) or 1)
    buyer = _buyer_data(invoice.counterparty) if protocol_inty == 1 else {}
    from .models import TaxProductCode, TaxMeasurementUnit
    from finance.models import PaymentAllocation, Payment
    gross_total = Decimal("0")
    discount_total = Decimal("0")
    vat_total = Decimal("0")
    body = []
    for line in lines:
        item_code = _normalize_digits(line.item_code)
        if not item_code or len(item_code) != 13 or not item_code.isascii() or not item_code.isdigit():
            raise ValidationError(f"برای ردیف «{line.description}» شناسه ۱۳ رقمی کالا/خدمت معتبر ثبت کنید.")
        if line.quantity <= 0 or line.unit_price < 0 or line.discount_amount < 0:
            raise ValidationError(f"مقادیر تعداد، قیمت یا تخفیف ردیف «{line.description}» معتبر نیست.")
        if line.tax_rate < 0 or line.tax_rate > 100:
            raise ValidationError(f"نرخ مالیات ردیف «{line.description}» باید بین صفر تا صد باشد.")
        product_code = TaxProductCode.objects.filter(product_code=item_code, is_active=True).first()
        if not product_code:
            raise ValidationError(f"شناسه کالا/خدمت {line.item_code} در فهرست شناسه‌های مالیاتی ثبت یا فعال نشده است.")
        unit_code = _normalize_digits(getattr(line, "unit", ""))
        if not unit_code:
            raise ValidationError(f"برای ردیف «{line.description}» واحد اندازه‌گیری را در خود فاکتور انتخاب کنید.")
        unit = TaxMeasurementUnit.objects.filter(code=unit_code, is_active=True).first()
        if not unit:
            raise ValidationError(f"واحد اندازه‌گیری {unit_code} برای ردیف «{line.description}» در فهرست واحدهای مؤدیان فعال نیست.")
        gross = line.quantity * line.unit_price
        discount = line.discount_amount
        if discount > gross:
            raise ValidationError(f"تخفیف ردیف «{line.description}» از مبلغ ناخالص بیشتر است.")
        net = gross - discount
        vat = (net * line.tax_rate / Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        gross_total += gross
        discount_total += discount
        vat_total += vat
        body.append({
            "sstid": item_code,
            "sstt": line.description,
            "am": str(line.quantity),
            "mu": unit_code,
            "fee": _integer(line.unit_price),
            "prdis": _integer(gross),
            "dis": _integer(discount),
            "adis": _integer(net),
            "vra": float(line.tax_rate),
            "vam": _integer(vat),
            "tsstam": _integer(net + vat),
        })

    paid_amount = PaymentAllocation.objects.filter(
        invoice=invoice,
        payment__status=Payment.Status.COMPLETED,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    paid_amount = min(Decimal(invoice.total_amount), Decimal(paid_amount))
    remaining_amount = max(Decimal("0"), Decimal(invoice.total_amount) - paid_amount)
    if paid_amount <= 0:
        settlement_method, cash_amount, credit_amount = 2, 0, _integer(invoice.total_amount)
    elif remaining_amount > 0:
        settlement_method, cash_amount, credit_amount = 3, _integer(paid_amount), _integer(remaining_amount)
    else:
        settlement_method, cash_amount, credit_amount = 1, _integer(invoice.total_amount), 0

    serial_number = _allocate_moadian_serial(tax_invoice)
    header = {
        "taxid": None,
        "indatim": None,
        "inty": protocol_inty,
        "inno": invoice_serial_hex(serial_number),
        "inp": 1,
        "ins": 1,
        "tins": _normalize_digits(profile.economic_code),
        "sbc": _normalize_digits(profile.branch_code) or None,
        "tprdis": _integer(gross_total),
        "tdis": _integer(discount_total),
        "tadis": _integer(gross_total - discount_total),
        "tvam": _integer(vat_total),
        # W2 (todam) is mandatory in the invoice header. This application
        # currently models VAT only and does not calculate other statutory
        # taxes/fees, so explicitly send zero rather than omitting the field.
        # If other-tax/legal-fee line fields are added later, aggregate them here.
        "todam": _integer(sum(
            Decimal(str(row.get("odam") or 0)) + Decimal(str(row.get("olam") or 0))
            for row in body
        )),
        "tbill": _integer(invoice.total_amount),
        "setm": settlement_method,
    }
    # CAP and CR/INSP are required only for mixed cash/credit settlement (setm=3).
    # For cash-only (1) or credit-only (2), they must not be sent.
    if settlement_method == 3:
        header["cap"] = cash_amount
        header["insp"] = credit_amount
    header.update(buyer)
    return {
        "serial_number": serial_number,
        "uid": True,
        "header": header,
        "body": body,
        "payments": [],
    }



def create_tax_invoice_snapshot(tax_invoice):
    """Build and persist a complete protocol snapshot before any network operation."""
    from .models import TaxInvoiceItem, TaxInvoicePayment, TaxProductCode, TaxMeasurementUnit
    packet = build_invoice_packet(tax_invoice)
    header = dict(packet.get("header") or {})
    # Header's calculated taxid/indatim are generated by the protocol client at send time.
    tax_invoice.header_data = header
    tax_invoice.save(update_fields=["header_data", "updated_at"])
    tax_invoice.items.all().delete()
    for index, row in enumerate(packet.get("body") or [], start=1):
        row = dict(row)
        product = TaxProductCode.objects.filter(product_code=row.get("sstid"), is_active=True).first()
        unit = TaxMeasurementUnit.objects.filter(code=row.get("mu"), is_active=True).first() if row.get("mu") else None
        TaxInvoiceItem.objects.create(
            tax_invoice=tax_invoice, row_number=index, product_code=product, measurement_unit=unit,
            product_identifier=str(row.get("sstid") or ""), description=str(row.get("sstt") or ""),
            quantity=row.get("am"), unit_price=row.get("fee"), total_amount=row.get("tsstam"), payload=row,
        )
    tax_invoice.payment_details.all().delete()
    for index, row in enumerate(packet.get("payments") or [], start=1):
        TaxInvoicePayment.objects.create(tax_invoice=tax_invoice, row_number=index, amount=row.get("pv"), paid_at=row.get("pdt"), payload=row)
    return tax_invoice


def build_persisted_invoice_packet(tax_invoice):
    """Return the saved header/body/payment data; do not silently rebuild it on resend."""
    if not tax_invoice.header_data:
        raise ValidationError("اطلاعات هدر صورتحساب ذخیره نشده است؛ ابتدا پیش‌نویس مالیاتی را بازسازی کنید.")
    stored_serial = str((tax_invoice.header_data or {}).get("inno") or "")
    if not tax_invoice.protocol_serial or not tax_invoice.protocol_fiscal_year:
        raise ValidationError("سریال مستقل مؤدیان هنوز تخصیص نیافته است؛ ابتدا پیش‌نویس مالیاتی را بازسازی کنید.")
    expected_serial = invoice_serial_hex(tax_invoice.protocol_serial)
    if stored_serial.upper() != expected_serial:
        raise ValidationError("سریال inno ذخیره‌شده با سریال مستقل مؤدیان هم‌خوان نیست؛ پیش‌نویس مالیاتی را بازسازی کنید.")
    items = list(tax_invoice.items.order_by("row_number"))
    if not items:
        raise ValidationError("صورتحساب مالیاتی فاقد ردیف بادی است.")
    return {
        "serial_number": int(tax_invoice.protocol_serial),
        "uid": True,
        "header": dict(tax_invoice.header_data),
        "body": [dict(item.payload) for item in items],
        "payments": [dict(item.payload) for item in tax_invoice.payment_details.order_by("row_number")],
    }


def _extract_result_item(response):
    if not isinstance(response, dict):
        return {}
    result = response.get("result") or {}
    response_fields = {key: value for key, value in response.items() if key != "result"}
    base = result if isinstance(result, dict) else {}
    data = base.get("data") if isinstance(base, dict) else None
    if isinstance(result, list):
        item = result[0] if result and isinstance(result[0], dict) else {}
    elif isinstance(data, list):
        item = data[0] if data and isinstance(data[0], dict) else {}
    elif isinstance(data, dict):
        item = data
    elif isinstance(result, dict):
        item = result
    else:
        item = {}
    return {**response_fields, **base, **item}


def _extract_reference(response):
    item = _extract_result_item(response)
    return item.get("referenceNumber") or item.get("reference_number") or ""


def _log(tax_invoice, action, response=None, request_data=None, user=None, error=""):
    return TaxSubmissionLog.objects.create(
        tax_invoice=tax_invoice,
        action=action,
        request_data=request_data,
        response_data=response if isinstance(response, (dict, list)) else {"raw": str(response)},
        succeeded=not bool(error),
        error_message=str(error)[:4000],
        performed_by=user,
    )


def send_tax_invoice(tax_invoice, user=None):
    pending_marker = "[IN_PROGRESS] ارسال در حال انجام است."
    with transaction.atomic():
        tax_invoice = TaxInvoice.objects.select_for_update().select_related("invoice", "tax_profile").get(pk=tax_invoice.pk)
        if tax_invoice.status != TaxInvoice.Status.DRAFT:
            raise ValidationError("این صورتحساب در وضعیت قابل ارسال مجدد نیست؛ ابتدا وضعیت آن را استعلام کنید.")
        recent_pending = TaxSubmissionLog.objects.filter(
            tax_invoice=tax_invoice,
            action=TaxSubmissionLog.Action.SEND,
            succeeded=False,
            error_message=pending_marker,
            created_at__gte=timezone.now() - timedelta(minutes=5),
        ).exists()
        if recent_pending:
            raise ValidationError("درخواست ارسال دیگری برای این صورتحساب در حال اجراست؛ چند دقیقه صبر کنید.")
        from finance.models import Invoice
        locked_invoice = Invoice.objects.select_for_update().get(pk=tax_invoice.invoice_id)
        tax_invoice.invoice = locked_invoice
        if not tax_invoice.header_data or not tax_invoice.items.exists():
            create_tax_invoice_snapshot(tax_invoice)
            tax_invoice.refresh_from_db()
        packet = build_persisted_invoice_packet(tax_invoice)
        request_uid = str(uuid.uuid4())
        packet["uid"] = request_uid
        tax_invoice.uid = request_uid
        tax_invoice.tax_id = ""
        tax_invoice.reference_number = ""
        tax_invoice.checked_at = None
        tax_invoice.errors = None
        tax_invoice.warnings = None
        tax_invoice.save(update_fields=["uid", "tax_id", "reference_number", "checked_at", "errors", "warnings", "updated_at"])
        operation_log = TaxSubmissionLog.objects.create(
            tax_invoice=tax_invoice,
            action=TaxSubmissionLog.Action.SEND,
            request_data=packet,
            succeeded=False,
            error_message=pending_marker,
            performed_by=user,
        )

    try:
        api = build_api(tax_invoice.tax_profile, require_active=True)
        response, summary = api.send_invoice([packet])
        if isinstance(summary, list):
            summary_item = summary[0] if summary and isinstance(summary[0], dict) else {}
        elif isinstance(summary, dict):
            summary_item = summary
        else:
            summary_item = {}
        first_result = _extract_result_item(response)
        error_code = first_result.get("errorCode") or first_result.get("error_code")
        error_detail = first_result.get("errorDetail") or first_result.get("error_detail") or ""
        has_api_error = (
            not isinstance(response, dict)
            or error_code not in (None, "", 0, "0", False)
            or bool(error_detail)
        )
        if not isinstance(response, dict) and not error_detail:
            error_detail = "پاسخ سامانه مودیان در قالب JSON مورد انتظار نبود."

        uid = str(summary_item.get("uid") or request_uid)
        tax_id = str(summary_item.get("unique_tax_id") or "")
        if not has_api_error and (not uid or not tax_id):
            has_api_error = True
            error_detail = "پاسخ سامانه فاقد UID یا شناسه یکتای مالیاتی بود؛ وضعیت ارسال نیازمند بررسی است."

        with transaction.atomic():
            tax_invoice = TaxInvoice.objects.select_for_update().get(pk=tax_invoice.pk)
            tax_invoice.uid = uid or tax_invoice.uid
            tax_invoice.tax_id = tax_id or tax_invoice.tax_id
            tax_invoice.reference_number = _extract_reference(response) or tax_invoice.reference_number
            # Persist the exact generated taxid and indatim with this immutable packet.
            sent_header = dict((packet.get("header") or {}))
            if sent_header.get("taxid") and sent_header.get("indatim") is not None:
                tax_invoice.header_data = {**(tax_invoice.header_data or {}), **{
                    "taxid": str(sent_header["taxid"]),
                    "indatim": int(sent_header["indatim"]),
                }}
            tax_invoice.last_response = response
            tax_invoice.sent_at = timezone.now()
            tax_invoice.errors = [first_result or {"error": error_detail}] if has_api_error else None
            # A structured server validation error is a definite rejection. Missing identifiers
            # or malformed responses are ambiguous and must be inquired by UID before rebuilding.
            definite_rejection = bool(error_code not in (None, "", 0, "0", False) or error_detail)
            tax_invoice.status = TaxInvoice.Status.FAILED if has_api_error else TaxInvoice.Status.SENT
            tax_invoice.checked_at = timezone.now() if definite_rejection else None
            tax_invoice.save(update_fields=[
                "uid", "tax_id", "reference_number", "header_data", "last_response", "sent_at",
                "errors", "status", "checked_at", "updated_at",
            ])
            operation_log.response_data = response if isinstance(response, (dict, list)) else {"raw": str(response)}
            operation_log.succeeded = not has_api_error
            operation_log.error_message = str(error_detail or error_code or "")[:4000] if has_api_error else ""
            operation_log.save(update_fields=["response_data", "succeeded", "error_message"])
        return tax_invoice
    except Exception as exc:
        with transaction.atomic():
            failed_invoice = TaxInvoice.objects.select_for_update().get(pk=tax_invoice.pk)
            failed_invoice.uid = request_uid
            generated_tax_id = (packet.get("header") or {}).get("taxid")
            failed_invoice.tax_id = str(generated_tax_id or "")
            sent_header = dict((packet.get("header") or {}))
            if sent_header.get("taxid") and sent_header.get("indatim") is not None:
                failed_invoice.header_data = {**(failed_invoice.header_data or {}), **{
                    "taxid": str(sent_header["taxid"]),
                    "indatim": int(sent_header["indatim"]),
                }}
            failed_invoice.status = TaxInvoice.Status.FAILED
            failed_invoice.checked_at = None
            failed_invoice.last_response = {"error": str(exc)[:4000]}
            failed_invoice.errors = [{"error": str(exc)[:4000], "note": "پیش از ارسال مجدد، با UID ثبت‌شده استعلام بگیرید."}]
            failed_invoice.save(update_fields=["uid", "tax_id", "header_data", "status", "checked_at", "last_response", "errors", "updated_at"])
            operation_log.error_message = str(exc)[:4000]
            operation_log.response_data = {"error": str(exc)[:4000]}
            operation_log.succeeded = False
            operation_log.save(update_fields=["error_message", "response_data", "succeeded"])
        raise



def has_definite_rejection(tax_invoice):
    """True only when the server explicitly rejected this UID/invoice."""
    if tax_invoice.status != TaxInvoice.Status.FAILED or not tax_invoice.uid:
        return False
    latest_send = tax_invoice.logs.filter(action=TaxSubmissionLog.Action.SEND).order_by("-created_at").first()
    if latest_send and isinstance(latest_send.response_data, dict):
        item = _extract_result_item(latest_send.response_data)
        code = item.get("errorCode") or item.get("error_code")
        detail = item.get("errorDetail") or item.get("error_detail")
        if code not in (None, "", 0, "0", False) or bool(detail):
            return True
    latest_inquiry = tax_invoice.logs.filter(action=TaxSubmissionLog.Action.INQUIRY).order_by("-created_at").first()
    if latest_inquiry and isinstance(latest_inquiry.response_data, dict):
        status, details = _extract_status(latest_inquiry.response_data)
        return str(status or "").upper() == "FAILED"
    return False


def can_rebuild_tax_invoice(tax_invoice):
    """Allow rebuilding an unsent local draft, or a UID explicitly rejected by Mo'adian."""
    if (
        tax_invoice.status == TaxInvoice.Status.DRAFT
        and not tax_invoice.uid
        and not tax_invoice.tax_id
        and not tax_invoice.cancel_uid
    ):
        return True
    return has_definite_rejection(tax_invoice)


def rebuild_tax_invoice_snapshot(tax_invoice, user=None):
    """Archive old protocol payload and rebuild from the current finance invoice."""
    from .models import TaxInvoiceItem, TaxInvoicePayment, TaxProductCode, TaxMeasurementUnit
    with transaction.atomic():
        item = TaxInvoice.objects.select_for_update().select_related("invoice", "tax_profile").get(pk=tax_invoice.pk)
        if not can_rebuild_tax_invoice(item):
            raise ValidationError("بازسازی فقط برای پیش‌نویسِ هنوز ارسال‌نشده یا صورتحسابِ دارای رد قطعی مجاز است. اگر نتیجه ارسال نامشخص است، ابتدا UID قبلی را استعلام کنید.")
        pending_marker = "[IN_PROGRESS] ارسال در حال انجام است."
        if TaxSubmissionLog.objects.filter(
            tax_invoice=item, action=TaxSubmissionLog.Action.SEND, succeeded=False,
            error_message=pending_marker,
            created_at__gte=timezone.now() - timedelta(minutes=5),
        ).exists():
            raise ValidationError("درخواست ارسال دیگری در حال اجراست؛ تا پایان آن امکان بازسازی وجود ندارد.")
        if item.tax_profile.environment == TaxProfile.Environment.PRODUCTION and not item.tax_profile.is_active:
            raise ValidationError("پرونده مالیاتی غیرفعال است.")
        old_snapshot = {
            "uid": item.uid, "tax_id": item.tax_id, "reference_number": item.reference_number,
            "header": item.header_data or {},
            "body": [dict(row.payload or {}) for row in item.items.order_by("row_number")],
            "payments": [dict(row.payload or {}) for row in item.payment_details.order_by("row_number")],
            "last_response": item.last_response, "errors": item.errors, "warnings": item.warnings,
            "sent_at": item.sent_at.isoformat() if item.sent_at else None,
            "checked_at": item.checked_at.isoformat() if item.checked_at else None,
        }
        TaxSubmissionLog.objects.create(
            tax_invoice=item, action=TaxSubmissionLog.Action.SEND,
            request_data={"operation": "archive_previous_snapshot", "snapshot": old_snapshot},
            response_data={"archived": True}, succeeded=True, performed_by=user,
        )
        old_header = dict(item.header_data or {})
        inty = int(old_header.get("inty") or 1)
        if inty == 3:
            raise ValidationError("نوع سوم از مسیر بازسازی و ارسال دستی پشتیبانی نمی‌شود؛ رسید کارتخوان/درگاه باید از مسیر PSP تأمین شود.")
        item._protocol_inty = inty
        packet = build_invoice_packet(item)
        header = dict(packet.get("header") or {})
        for key in ("inp", "ins", "irtaxid"):
            if key in old_header:
                header[key] = old_header[key]
        if header.get("ins") in (2, 4) and not header.get("irtaxid"):
            raise ValidationError("برای بازسازی صورتحساب اصلاحی/برگشت، شناسه مالیاتی صورتحساب مرجع لازم است.")
        item.header_data = header
        item.items.all().delete()
        for index, row in enumerate(packet.get("body") or [], start=1):
            row = dict(row)
            product = TaxProductCode.objects.filter(product_code=row.get("sstid"), is_active=True).first()
            unit = TaxMeasurementUnit.objects.filter(code=row.get("mu"), is_active=True).first() if row.get("mu") else None
            TaxInvoiceItem.objects.create(
                tax_invoice=item, row_number=index, product_code=product, measurement_unit=unit,
                product_identifier=str(row.get("sstid") or ""), description=str(row.get("sstt") or ""),
                quantity=row.get("am"), unit_price=row.get("fee"), total_amount=row.get("tsstam"), payload=row,
            )
        item.payment_details.all().delete()
        for index, row in enumerate(packet.get("payments") or [], start=1):
            TaxInvoicePayment.objects.create(tax_invoice=item, row_number=index, amount=row.get("pv"), paid_at=row.get("pdt"), payload=row)
        item.status = TaxInvoice.Status.DRAFT
        item.uid = item.tax_id = item.reference_number = ""
        item.cancel_uid = item.cancel_tax_id = ""
        item.checked_at = item.sent_at = None
        item.last_response = item.errors = item.warnings = None
        item.save(update_fields=["header_data", "status", "uid", "tax_id", "reference_number", "cancel_uid", "cancel_tax_id", "checked_at", "sent_at", "last_response", "errors", "warnings", "updated_at"])
        return item


def inquiry_tax_invoice(tax_invoice, user=None):
    with transaction.atomic():
        tax_invoice = TaxInvoice.objects.select_for_update().select_related("tax_profile").get(pk=tax_invoice.pk)
        if not (tax_invoice.uid or tax_invoice.reference_number or tax_invoice.cancel_uid):
            raise ValidationError("برای این صورتحساب شناسه ارسال یا شماره مرجع ثبت نشده است.")
    try:
        api = build_api(tax_invoice.tax_profile)
        inquiry_uid = tax_invoice.cancel_uid if tax_invoice.status == TaxInvoice.Status.CANCEL_PENDING and tax_invoice.cancel_uid else tax_invoice.uid
        response = api.get_inquiry_by_uid(inquiry_uid) if inquiry_uid else api.get_inquiry_by_reference_number(tax_invoice.reference_number)
        response_item = _extract_result_item(response)
        error_code = response_item.get("errorCode") or response_item.get("error_code")
        error_detail = response_item.get("errorDetail") or response_item.get("error_detail") or ""
        inquiry_failed = (
            not isinstance(response, dict)
            or error_code not in (None, "", 0, "0", False)
            or bool(error_detail)
        )
        with transaction.atomic():
            tax_invoice = TaxInvoice.objects.select_for_update().get(pk=tax_invoice.pk)
            tax_invoice.last_response = response
            if inquiry_failed:
                tax_invoice.errors = [response_item or {"error": error_detail or "پاسخ استعلام معتبر نبود."}]
                tax_invoice.save(update_fields=["last_response", "errors", "updated_at"])
                _log(tax_invoice, TaxSubmissionLog.Action.INQUIRY, response, user=user, error=error_detail or error_code or "پاسخ استعلام معتبر نبود.")
                return tax_invoice

            tax_invoice.checked_at = timezone.now()
            status, details = _extract_status(response)
            if isinstance(details, dict):
                tax_invoice.errors = details.get("error") or details.get("errors") or None
                tax_invoice.warnings = details.get("warning") or details.get("warnings") or None
            elif isinstance(details, list):
                tax_invoice.errors = details or None
                tax_invoice.warnings = None
            else:
                tax_invoice.errors = None
                tax_invoice.warnings = None
            status = str(status or "").upper()
            cancellation_pending = tax_invoice.status == TaxInvoice.Status.CANCEL_PENDING
            if status == "SUCCESS":
                tax_invoice.status = TaxInvoice.Status.CANCELLED if cancellation_pending else TaxInvoice.Status.SUCCESS
            elif status == "CANCELLED":
                tax_invoice.status = TaxInvoice.Status.CANCELLED
            elif status == "FAILED":
                tax_invoice.status = TaxInvoice.Status.SUCCESS if cancellation_pending else TaxInvoice.Status.FAILED
            elif status in ("IN_PROGRESS", "PENDING"):
                tax_invoice.status = TaxInvoice.Status.CANCEL_PENDING if cancellation_pending else TaxInvoice.Status.SENT
            elif status:
                existing_warnings = tax_invoice.warnings if isinstance(tax_invoice.warnings, list) else ([tax_invoice.warnings] if tax_invoice.warnings else [])
                tax_invoice.warnings = existing_warnings + [f"وضعیت ناشناخته از سامانه: {status}"]
            tax_invoice.save()
            _log(tax_invoice, TaxSubmissionLog.Action.INQUIRY, response, user=user)
        return tax_invoice
    except Exception as exc:
        with transaction.atomic():
            _log(tax_invoice, TaxSubmissionLog.Action.INQUIRY, user=user, error=exc)
        raise


def _extract_status(response):
    item = _extract_result_item(response)
    if not item:
        return "", {}
    details = item.get("data") or item.get("details") or {}
    if not isinstance(details, (dict, list)):
        details = {}
    return item.get("status", ""), details


def cancel_tax_invoice(tax_invoice, user=None):
    pending_marker = "[IN_PROGRESS] درخواست ابطال در حال انجام است."
    with transaction.atomic():
        tax_invoice = TaxInvoice.objects.select_for_update().select_related("tax_profile", "invoice").get(pk=tax_invoice.pk)
        if not tax_invoice.tax_id:
            raise ValidationError("شناسه یکتای مالیاتی برای ابطال ثبت نشده است.")
        if tax_invoice.status != TaxInvoice.Status.SUCCESS:
            raise ValidationError("ابطال فقط پس از تأیید صورتحساب در سامانه مودیان مجاز است.")
        recent_pending = TaxSubmissionLog.objects.filter(
            tax_invoice=tax_invoice,
            action=TaxSubmissionLog.Action.CANCEL,
            succeeded=False,
            error_message=pending_marker,
            created_at__gte=timezone.now() - timedelta(minutes=5),
        ).exists()
        if recent_pending:
            raise ValidationError("درخواست ابطال دیگری برای این صورتحساب در حال اجراست؛ چند دقیقه صبر کنید.")

        cancel_uid = str(tax_invoice.cancel_uid or uuid.uuid4())
        cancel_serial = int(tax_invoice.invoice_id) + 900000000
        packet = {"serial_number": cancel_serial, "uid": cancel_uid,
                  "header": {"irtaxid": tax_invoice.tax_id, "ins": 3}}
        tax_invoice.cancel_uid = cancel_uid
        tax_invoice.cancel_tax_id = ""
        tax_invoice.status = TaxInvoice.Status.CANCEL_PENDING
        tax_invoice.checked_at = None
        tax_invoice.save(update_fields=["cancel_uid", "cancel_tax_id", "status", "checked_at", "updated_at"])
        operation_log = TaxSubmissionLog.objects.create(
            tax_invoice=tax_invoice,
            action=TaxSubmissionLog.Action.CANCEL,
            request_data=packet,
            succeeded=False,
            error_message=pending_marker,
            performed_by=user,
        )

    try:
        api = build_api(tax_invoice.tax_profile)
        response, summary = api.cancel_invoice(tax_invoice.tax_id, cancel_serial, uid=cancel_uid)
        if isinstance(summary, list):
            cancel_summary = summary[0] if summary and isinstance(summary[0], dict) else {}
        elif isinstance(summary, dict):
            cancel_summary = summary
        else:
            cancel_summary = {}
        first_result = _extract_result_item(response)
        error_code = first_result.get("errorCode") or first_result.get("error_code")
        error_detail = first_result.get("errorDetail") or first_result.get("error_detail") or ""
        response_uid = str(cancel_summary.get("uid") or cancel_uid)
        cancel_tax_id = str(cancel_summary.get("unique_tax_id") or "")
        has_error = (
            not isinstance(response, dict)
            or error_code not in (None, "", 0, "0", False)
            or bool(error_detail)
            or not cancel_tax_id
        )
        if has_error and not error_detail:
            error_detail = "پاسخ سامانه شناسه مالیاتی درخواست ابطال را برنگرداند؛ با UID درخواست استعلام بگیرید."

        with transaction.atomic():
            tax_invoice = TaxInvoice.objects.select_for_update().get(pk=tax_invoice.pk)
            tax_invoice.cancel_uid = response_uid
            tax_invoice.cancel_tax_id = cancel_tax_id or str((packet.get("header") or {}).get("taxid") or "")
            tax_invoice.last_response = response
            tax_invoice.checked_at = None
            tax_invoice.status = TaxInvoice.Status.CANCEL_PENDING
            tax_invoice.errors = [first_result or {"error": error_detail}] if has_error else None
            tax_invoice.save(update_fields=[
                "cancel_uid", "cancel_tax_id", "last_response", "checked_at",
                "status", "errors", "updated_at",
            ])
            operation_log.response_data = response if isinstance(response, (dict, list)) else {"raw": str(response)}
            operation_log.succeeded = not has_error
            operation_log.error_message = str(error_detail or error_code or "")[:4000] if has_error else ""
            operation_log.save(update_fields=["response_data", "succeeded", "error_message"])
        return tax_invoice
    except Exception as exc:
        with transaction.atomic():
            tax_invoice = TaxInvoice.objects.select_for_update().get(pk=tax_invoice.pk)
            tax_invoice.cancel_uid = cancel_uid
            tax_invoice.cancel_tax_id = str((packet.get("header") or {}).get("taxid") or "")
            tax_invoice.status = TaxInvoice.Status.CANCEL_PENDING
            tax_invoice.checked_at = None
            tax_invoice.last_response = {"error": str(exc)[:4000]}
            tax_invoice.errors = [{"error": str(exc)[:4000], "note": "برای جلوگیری از ابطال تکراری، ابتدا با UID درخواست استعلام بگیرید."}]
            tax_invoice.save(update_fields=["cancel_uid", "cancel_tax_id", "status", "checked_at", "last_response", "errors", "updated_at"])
            operation_log.error_message = str(exc)[:4000]
            operation_log.response_data = {"error": str(exc)[:4000]}
            operation_log.succeeded = False
            operation_log.save(update_fields=["error_message", "response_data", "succeeded"])
        raise
