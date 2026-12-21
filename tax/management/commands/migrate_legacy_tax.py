import json
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone

from finance.models import Invoice
from organization.models import Organization, Brand
from tax.models import (
    TaxInvoice, TaxInvoiceItem, TaxInvoicePayment, TaxMeasurementUnit,
    TaxProductCode, TaxProfile, TaxLegacyRecord,
)

SOURCE_TABLES = (
    "legacy_tax_seller", "legacy_crm_customer", "legacy_tax_metric",
    "legacy_tax_productstuff", "legacy_tax_header11", "legacy_tax_body11",
)
SKIP_HEADER_IDS = {31, 32}
HEADER_KEYS = {
    "taxid": "taxid", "indatim": "indatim", "indati2m": "Indati2m",
    "inty": "inty", "inno": "inno", "irtaxid": "irtaxid", "inp": "inp",
    "ins": "ins", "tins": "tins", "tinb": "tinb", "tob": "tob",
    "bid": "bid", "sbc": "sbc", "bpc": "bpc", "bbc": "bbc",
    "ft": "ft", "bpn": "bpn", "scln": "scln", "scc": "scc",
    "cdcn": "cdcn", "cdcd": "cdcd", "crn": "crn", "billid": "billid",
    "tprdis": "tprdis", "tdis": "tdis", "tadis": "tadis", "tvam": "tvam",
    "todam": "todam", "tbill": "tbill", "tonw": "tonw", "torv": "torv",
    "tocv": "tocv", "setm": "setm", "cap": "cap", "insp": "insp",
    "tvop": "tvop", "tax17": "Tax17", "tinc": "tinc", "lno": "lno",
    "lrno": "lrno", "ocu": "ocu", "oci": "oci", "dco": "dco",
    "dci": "dci", "tid": "tid", "rid": "rid", "lt": "lt", "cno": "cno",
    "did": "did", "sg": "sg", "asn": "asn", "asd": "asd", "in": "in", "an": "an",
}
BODY_KEYS = (
    "sstid", "sstt", "am", "mu", "nw", "fee", "cfee", "cut", "exr",
    "ssrv", "sscv", "prdis", "dis", "adis", "vra", "vam", "odt", "odr",
    "odam", "olt", "olr", "olam", "consfee", "spro", "bros", "tcpbs",
    "cop", "vop", "bsrn", "tsstam", "cui", "cpr", "sovat", "vba",
)
PAYMENT_KEYS = ("iinn", "acn", "trmn", "pmt", "trn", "pcn", "pid", "pdt", "pv")


def json_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def parse_json_value(value):
    if value in (None, ""):
        return None
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return value
    return value


def serialize_row(row):
    return {key: json_value(value) for key, value in row.items()}


def source_rows(table):
    # Fixed allow-listed table names only; never accepts a table name from CLI/user input.
    with connection.cursor() as cursor:
        cursor.execute("SHOW TABLES LIKE %s", [table])
        if not cursor.fetchone():
            raise CommandError(f"جدول مبدأ {table} پیدا نشد. ابتدا انتقال مرحله‌ای legacy_ را کامل کنید.")
        cursor.execute(f"SELECT * FROM `{table}` ORDER BY id")
        names = [col[0] for col in cursor.description]
        return [dict(zip(names, row)) for row in cursor.fetchall()]


def decimal_equal(a, b):
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except (InvalidOperation, TypeError, ValueError):
        return False


class Command(BaseCommand):
    help = "انتقال کامل و بدون حذف سوابق سامانه مالیاتی قبلی؛ پیش‌فرض فقط پیش‌بررسی است."

    def add_arguments(self, parser):
        parser.add_argument("--profile-id", type=int, help="اتصال به پرونده مالیاتی موجود؛ در غیر این صورت پرونده غیرفعال از فروشنده قدیمی ساخته می‌شود.")
        parser.add_argument("--organization-id", type=int, default=1)
        parser.add_argument("--brand-id", type=int)
        parser.add_argument("--apply", action="store_true", help="ثبت واقعی؛ بدون این گزینه هیچ داده‌ای تغییر نمی‌کند.")

    def handle(self, *args, **opts):
        data = {table: source_rows(table) for table in SOURCE_TABLES}
        sellers = data["legacy_tax_seller"]
        if not sellers:
            raise CommandError("اطلاعات فروشنده در legacy_tax_seller وجود ندارد.")
        if len(sellers) > 1 and not opts["profile_id"]:
            raise CommandError("بیش از یک فروشنده قدیمی وجود دارد؛ ابتدا پرونده مالیاتی را بسازید و --profile-id بدهید.")
        seller = sellers[0]

        profile = None
        if opts["profile_id"]:
            profile = TaxProfile.objects.filter(pk=opts["profile_id"]).first()
            if not profile:
                raise CommandError("پرونده مالیاتی انتخاب‌شده پیدا نشد.")
        else:
            org = Organization.objects.filter(pk=opts["organization_id"]).first()
            if not org:
                raise CommandError("سازمان مقصد پیدا نشد.")
            brand = None
            if opts["brand_id"]:
                brand = Brand.objects.filter(pk=opts["brand_id"], organization=org).first()
                if not brand:
                    raise CommandError("برند مقصد پیدا نشد یا متعلق به سازمان انتخابی نیست.")

        headers = data["legacy_tax_header11"]
        bodies = data["legacy_tax_body11"]
        customers = {r["id"]: r for r in data["legacy_crm_customer"]}
        metrics = {r["id"]: r for r in data["legacy_tax_metric"]}
        products = {r["id"]: r for r in data["legacy_tax_productstuff"]}
        body_groups = {}
        for row in bodies:
            if row.get("header_id_id") is not None:
                body_groups.setdefault(row["header_id_id"], []).append(row)

        # Match by both historical invoice number and exact total; never assume IDs align.
        invoice_matches, unmatched, ambiguous = {}, [], []
        for header in headers:
            old_id = header["id"]
            if old_id in SKIP_HEADER_IDS:
                continue
            number = str(header.get("inno") or "").strip()
            qs = Invoice.objects.filter(invoice_number=number)
            if qs.count() != 1:
                (ambiguous if qs.count() > 1 else unmatched).append((old_id, number, "تعداد فاکتورهای منطبق: " + str(qs.count())))
                continue
            invoice = qs.first()
            if not decimal_equal(header.get("tbill"), invoice.total_amount):
                unmatched.append((old_id, number, f"مبلغ قدیمی {header.get('tbill')} با مبلغ فاکتور {invoice.total_amount} برابر نیست"))
                continue
            if invoice.status in (Invoice.Status.DRAFT, Invoice.Status.VOID) or invoice.invoice_type == Invoice.InvoiceType.PURCHASE:
                unmatched.append((old_id, number, "فاکتور مقصد صادرشده/فروش نیست"))
                continue
            target_org_id = profile.organization_id if profile else opts["organization_id"]
            target_brand_id = profile.brand_id if profile else opts["brand_id"]
            if invoice.organization_id != target_org_id or (target_brand_id and invoice.brand_id != target_brand_id):
                unmatched.append((old_id, number, "عدم تطابق سازمان یا برند"))
                continue
            invoice_matches[old_id] = invoice

        duplicate_targets = {}
        for old_id, invoice in invoice_matches.items():
            duplicate_targets.setdefault(invoice.pk, []).append(old_id)
        for invoice_id, old_ids in duplicate_targets.items():
            if len(old_ids) > 1:
                raise CommandError(f"چند هدر قدیمی به یک فاکتور مقصد می‌رسند: invoice={invoice_id}, legacy={old_ids}")

        self.stdout.write(f"فروشنده: {len(sellers)} | مشتریان CRM مرتبط: {len(customers)} | واحدها: {len(metrics)} | شناسه‌های کالا/خدمت: {len(products)}")
        self.stdout.write(f"هدرها: {len(headers)} | بادی‌ها: {len(bodies)} | بادی‌های بدون هدر: {sum(1 for r in bodies if r.get('header_id_id') is None)}")
        self.stdout.write(f"قابل تطبیق با شماره فاکتور و مبلغ دقیق: {len(invoice_matches)} | فاکتورهای ۳۱ و ۳۲ مستثنا: {len(SKIP_HEADER_IDS)}")
        self.stdout.write(f"فاقد تطبیق/مغایرت: {len(unmatched)} | تطبیق مبهم: {len(ambiguous)}")
        if unmatched:
            for row in unmatched[:20]: self.stdout.write(self.style.WARNING(str(row)))
        if ambiguous:
            for row in ambiguous[:20]: self.stdout.write(self.style.ERROR(str(row)))
        if not opts["apply"]:
            self.stdout.write(self.style.WARNING("پیش‌بررسی تمام شد؛ هیچ تغییری در پایگاه داده انجام نشد. برای ثبت، --apply را اضافه کنید."))
            return

        created_invoices = existing_invoices = 0
        with transaction.atomic():
            if profile is None:
                org = Organization.objects.get(pk=opts["organization_id"])
                brand = Brand.objects.get(pk=opts["brand_id"], organization=org) if opts["brand_id"] else None
                profile, made = TaxProfile.objects.get_or_create(
                    organization=org, brand=brand, fiscal_id=str(seller.get("uniq_key") or "")[:6],
                    defaults={
                        "title": seller.get("persian_name") or "پرونده مالیاتی واردشده از سامانه قبلی",
                        "seller_name": seller.get("persian_name") or "",
                        "brand_name": seller.get("brand_name") or "",
                        "national_id": str(seller.get("melli_code") or ""),
                        "postal_code": str(seller.get("postal_code") or ""),
                        "email": seller.get("email") or "",
                        # Economic code is deliberately blank: old melli_code is not assumed to be economic_code.
                        "economic_code": "", "seller_type": "", "branch_code": str(seller.get("branch_code") or ""),
                        "environment": TaxProfile.Environment.SANDBOX,
                        "is_active": False,
                        "legacy_data": serialize_row(seller),
                    },
                )
                if not made and not profile.legacy_data:
                    profile.legacy_data = serialize_row(seller)
                    profile.save(update_fields=["legacy_data", "updated_at"])

            # Archive every source row losslessly; this includes customers, catalog, statuses, errors and warnings.
            for table, rows in data.items():
                for row in rows:
                    TaxLegacyRecord.objects.update_or_create(
                        source_table=table, source_id=row["id"],
                        defaults={"payload": serialize_row(row)},
                    )

            for metric in metrics.values():
                TaxMeasurementUnit.objects.get_or_create(
                    code=str(metric["metric_code"]),
                    defaults={"title": metric["metric_name"], "source": "legacy:tax_metric", "legacy_id": metric["id"]},
                )

            # Build unambiguous active catalog entries only. Conflicting duplicate code/VAT variants stay in archive.
            used_product_ids = {
                row.get("sstid_id")
                for old_id in invoice_matches
                for row in body_groups.get(old_id, [])
                if row.get("sstid_id") is not None
            }
            grouped_codes = {}
            for old_product_id in used_product_ids:
                old_product = products.get(old_product_id)
                if not old_product:
                    continue
                code = str(old_product.get("product_id") or "").strip()
                if code:
                    grouped_codes.setdefault(code, []).append(old_product)
            for code, variants in grouped_codes.items():
                vat_values = {str(v.get("vat") or "0") for v in variants}
                if len(vat_values) > 1:
                    self.stdout.write(self.style.WARNING(f"شناسه {code}: نرخ‌های متعارض در سوابق قدیمی؛ به کاتالوگ فعال منتقل نشد."))
                    continue
                if len(code) == 13 and code.isdigit():
                    row = variants[0]
                    TaxProductCode.objects.get_or_create(
                        product_code=code,
                        defaults={"title": row.get("description_of_id") or code, "vat_rate": Decimal(next(iter(vat_values))), "is_active": True},
                    )

            for old_id, invoice in invoice_matches.items():
                if old_id in SKIP_HEADER_IDS:
                    continue
                if TaxInvoice.objects.filter(legacy_source_id=old_id).exists() or TaxInvoice.objects.filter(invoice=invoice).exists():
                    existing_invoices += 1
                    continue
                header = next(row for row in headers if row["id"] == old_id)
                old_bodies = body_groups.get(old_id, [])
                if not old_bodies:
                    self.stdout.write(self.style.WARNING(f"هدر {old_id} بدون بادی؛ فقط در آرشیو خام باقی ماند."))
                    continue
                payload_header = {}
                for old_key, new_key in HEADER_KEYS.items():
                    value = header.get(old_key)
                    if value not in (None, ""):
                        payload_header[new_key] = json_value(value)
                buyer = customers.get(header.get("customer_id"))
                raw_error = parse_json_value(header.get("error"))
                raw_warning = parse_json_value(header.get("warning"))
                tax = TaxInvoice.objects.create(
                    invoice=invoice, tax_profile=profile, status=TaxInvoice.Status.LEGACY,
                    tax_id=str(header.get("taxid") or ""), header_data=payload_header,
                    protocol_version="7.5", legacy_source_id=old_id,
                    legacy_status_raw=str(header.get("status") or ""),
                    legacy_header_raw=serialize_row(header), legacy_buyer_raw=serialize_row(buyer) if buyer else None,
                    errors=raw_error, warnings=raw_warning,
                )
                for number, old_body in enumerate(old_bodies, 1):
                    product = products.get(old_body.get("sstid_id"))
                    metric = metrics.get(old_body.get("mu_id"))
                    payload = {}
                    for key in BODY_KEYS:
                        if key == "sstid":
                            value = product.get("product_id") if product else None
                        elif key == "mu":
                            value = metric.get("metric_code") if metric else None
                        else:
                            value = old_body.get(key)
                        if value not in (None, ""):
                            payload[key] = json_value(value)
                    unit = TaxMeasurementUnit.objects.filter(code=str(metric["metric_code"])).first() if metric else None
                    code = str(payload.get("sstid") or "")
                    item = TaxInvoiceItem.objects.create(
                        tax_invoice=tax, row_number=number,
                        product_code=TaxProductCode.objects.filter(product_code=code).first() if code else None,
                        measurement_unit=unit, product_identifier=code,
                        description=str(payload.get("sstt") or (product or {}).get("description_of_id") or ""),
                        quantity=old_body.get("am"), unit_price=old_body.get("fee"),
                        total_amount=old_body.get("tsstam"), payload=payload,
                    )
                    payment_payload = {key: json_value(old_body.get(key)) for key in PAYMENT_KEYS if old_body.get(key) not in (None, "")}
                    # pmt alone is not a payment transaction; require an actual paid amount.
                    if old_body.get("pv") not in (None, ""):
                        paid_at = old_body.get("pdt")
                        TaxInvoicePayment.objects.create(
                            tax_invoice=tax, row_number=number, amount=old_body.get("pv"),
                            paid_at=None, payload=payment_payload,
                        )
                # Link archived header/body/customer rows to this operational record without deleting source rows.
                for table, source_id in (("legacy_tax_header11", old_id),):
                    TaxLegacyRecord.objects.filter(source_table=table, source_id=source_id).update(tax_invoice=tax)
                for old_body in old_bodies:
                    TaxLegacyRecord.objects.filter(source_table="legacy_tax_body11", source_id=old_body["id"]).update(tax_invoice=tax)
                if buyer:
                    TaxLegacyRecord.objects.filter(source_table="legacy_crm_customer", source_id=buyer["id"]).update(tax_invoice=tax)
                created_invoices += 1

        self.stdout.write(self.style.SUCCESS(
            f"انتقال ثبت شد؛ پرونده مالیاتی: {profile.pk} (غیرفعال تا تکمیل کد اقتصادی و کلید)، "
            f"صورتحساب‌های منتقل‌شده: {created_invoices}، موارد قبلاً موجود: {existing_invoices}."
        ))
        self.stdout.write("هشدارها، خطاها، وضعیت خام، هدر کامل، بادی کامل، مشتری مرتبط، فروشنده، واحدها و کالاها در ساختار عملیاتی/آرشیو قابل جست‌وجو نگهداری شدند.")
        self.stdout.write("فاکتورهای قدیمی ۳۱ و ۳۲ و دو ردیف بادی بدون هدر به هیچ صورتحساب عملیاتی متصل نشدند؛ سوابق خام آن‌ها حفظ شده است.")
        self.stdout.write("پرونده فروشنده غیرفعال است؛ کد اقتصادی رسمی و کلید خصوصی را از طریق فرم پرونده بارگذاری و سپس فعال کنید.")
