"""One-time legacy RHTP migration from `legacy_*` staging tables.

The command is deliberately opt-in (`--apply`). It never drops or truncates
operational tables. Legacy source rows remain in `legacy_*` tables.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date, datetime, time, timezone as datetime_timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone


LEGACY_TABLES = [
    "account_city", "account_province", "account_user", "call_status",
    "company_contact", "crm_category", "crm_subcategory", "crm_customer",
    "crm_contract", "crm_contract_project", "crm_document", "crm_documenttitle",
    "crm_payment", "crm_project", "crm_project_managers", "crm_project_members",
    "crm_task", "crm_taskcomment", "crm_taskfile", "employee_department",
    "employee_position", "employee_employee", "employee_employee_position",
    "employee_education", "employee_job", "employee_leaverequest",
    "employee_attendance", "tax_seller", "tax_metric", "tax_productstuff",
    "tax_header11", "tax_body11",
]

EXPECTED_SOURCE_COUNTS = {
    "account_city": 440, "account_province": 31, "account_user": 134,
    "call_status": 0, "company_contact": 3007, "crm_category": 60,
    "crm_subcategory": 48, "crm_customer": 82, "crm_contract": 38,
    "crm_contract_project": 6, "crm_document": 11, "crm_documenttitle": 11,
    "crm_payment": 0, "crm_project": 6, "crm_project_managers": 5,
    "crm_project_members": 5, "crm_task": 3, "crm_taskcomment": 0,
    "crm_taskfile": 0, "employee_department": 7, "employee_position": 31,
    "employee_employee": 47, "employee_employee_position": 50,
    "employee_education": 0, "employee_job": 0, "employee_leaverequest": 1,
    "employee_attendance": 5, "tax_seller": 1, "tax_metric": 2,
    "tax_productstuff": 4, "tax_header11": 32, "tax_body11": 33,
}

REQUIRED_TARGET_TABLES = [
    "account_user", "account_user_groups", "account_user_user_permissions",
    "organization_organization", "organization_brand", "organization_department", "organization_position",
    "access_role", "access_userrole", "access_auditevent",
    "parties_party", "parties_personprofile", "parties_companyprofile", "parties_partyrole",
    "parties_contactpoint", "parties_address", "parties_partyrelationship",
    "hr_employee", "hr_employment", "hr_education", "hr_workexperience", "hr_workshift",
    "hr_shiftassignment", "hr_attendancerecord", "hr_leaverequest", "hr_missionrequest",
    "crm_lead", "crm_interaction", "crm_opportunity",
    "contracts_contract", "contracts_contractparty", "contracts_contractamendment",
    "documents_documentcategory", "documents_document", "documents_documentversion",
    "documents_documentstatushistory", "documents_documentrelation",
    "projects_project", "projects_projectmember", "projects_projectboard", "projects_boardcolumn",
    "projects_task", "projects_taskassignment", "projects_taskcomment", "projects_taskstatushistory",
    "projects_projectmilestone", "projects_milestonehistory", "projects_projectactivity",
    "projects_taskdependency", "projects_projecttemplate", "projects_projectclosurecheck",
    "projects_projectdocumentlink", "projects_projectinvoicelink", "projects_taskdocumentlink",
    "finance_invoice", "finance_invoiceline", "finance_payment", "finance_paymentallocation",
    "finance_invoicenumbersequence",
    "moadian_taxprofile", "moadian_taxproductcode", "moadian_taxinvoice", "moadian_taxsubmissionlog",
]

def clean_text(value, limit=None):
    if value is None:
        return ""
    value = str(value).strip()
    if limit:
        value = value[:limit]
    return value


def normalize_key(value):
    value = clean_text(value).replace("ي", "ی").replace("ك", "ک")
    # Normalize Arabic/Persian diacritics and kashida so old brand labels such
    # as ســــدرو and اُپـــینار can be matched safely.
    value = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", value)
    value = re.sub(r"\s+", " ", value)
    return value.casefold()


def jalali_to_gregorian(jy, jm, jd):
    """Convert a Jalali calendar date to Gregorian without third-party packages."""
    if not (1 <= jm <= 12 and 1 <= jd <= (31 if jm <= 6 else 30)):
        raise ValueError("Invalid Jalali date")
    jy += 1595
    days = -355668 + (365 * jy) + (jy // 33 * 8) + (((jy % 33) + 3) // 4) + jd
    days += ((jm - 1) * 31) if jm < 7 else (((jm - 7) * 30) + 186)
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        gy += 100 * ((days - 1) // 36524)
        days = (days - 1) % 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    leap = (gy % 4 == 0 and gy % 100 != 0) or (gy % 400 == 0)
    month_days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 1
    while gm <= 12 and gd > month_days[gm - 1]:
        gd -= month_days[gm - 1]
        gm += 1
    if gm > 12:
        raise ValueError("Jalali date conversion overflow")
    return date(gy, gm, gd)


def as_date(value):
    if value in (None, "", "0000-00-00", "0000-00-00 00:00:00"):
        return None
    if isinstance(value, datetime):
        dt_value = as_datetime(value)
        if dt_value and timezone.is_aware(dt_value):
            parsed = timezone.localtime(dt_value).date()
        elif dt_value:
            parsed = dt_value.date()
        else:
            return None
    elif isinstance(value, date):
        parsed = value
    else:
        raw = str(value).strip()
        if " " in raw or "T" in raw:
            dt_value = as_datetime(raw)
            if not dt_value:
                return None
            parsed = timezone.localtime(dt_value).date() if timezone.is_aware(dt_value) else dt_value.date()
        else:
            try:
                parsed = date.fromisoformat(raw[:10])
            except (TypeError, ValueError):
                return None
    # Some old SQL DATE fields contain Shamsi years directly (e.g. 1404-04-18).
    # Convert those to Gregorian; real Gregorian years in the same dump stay intact.
    if 1200 <= parsed.year <= 1599:
        try:
            return jalali_to_gregorian(parsed.year, parsed.month, parsed.day)
        except ValueError:
            return None
    return parsed


def as_datetime(value):
    if value in (None, "", "0000-00-00 00:00:00"):
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        parsed = datetime.combine(value, time.min)
    else:
        raw = str(value).replace("T", " ")[:26]
        parsed = None
        for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(raw, fmt)
                break
            except ValueError:
                pass
        if parsed is None:
            return None
    # Django with USE_TZ stores legacy MySQL datetimes as UTC-naive values.
    # Make that explicit so the ORM does not reinterpret them as Tehran-local.
    if settings.USE_TZ and timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, datetime_timezone.utc)
    return parsed


def as_time(value):
    if value in (None, ""):
        return None
    if isinstance(value, time):
        return value
    if hasattr(value, "total_seconds"):
        seconds = int(value.total_seconds()) % 86400
        return time(seconds // 3600, (seconds % 3600) // 60, seconds % 60)
    raw = str(value).split(".")[0]
    try:
        return time.fromisoformat(raw)
    except ValueError:
        return None


def as_decimal(value, default=Decimal("0")):
    if value in (None, ""):
        return default
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return default


def slug_code(prefix, ident):
    return f"legacy-{prefix}-{int(ident)}"


class Command(BaseCommand):
    help = "انتقال یک‌باره اطلاعات نسخه قدیمی RHTP به مدل‌های جدید؛ بدون حذف داده مبدأ"

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true", help="اجرای واقعی انتقال؛ بدون این گزینه فقط پیش‌بررسی می‌کند")
        parser.add_argument("--report", default="legacy_migration_report.json", help="مسیر گزارش نهایی JSON")
        parser.add_argument("--stage-sql", default="legacy_stage_prefixed.sql", help="مسیر فایل SQL staging؛ به‌صورت پیش‌فرض کنار manage.py")

    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("RHTP Legacy Migration — preflight"))
        existing = set(connection.introspection.table_names())
        missing_target = [name for name in REQUIRED_TARGET_TABLES if name not in existing]
        if missing_target:
            raise CommandError(
                "ساختار جدید کامل نیست یا Migrationها کامل اجرا نشده‌اند. فعلاً هیچ داده‌ای منتقل نشد. "
                f"جداول مقصد ناموجود: {', '.join(missing_target)}"
            )

        if connection.vendor != "mysql":
            raise CommandError("این بسته برای دیتابیس MySQL/MariaDB تنظیم شده است؛ موتور دیتابیس فعلی سازگار نیست.")

        stage_tables = [f"legacy_{name}" for name in LEGACY_TABLES]
        found_stage = [name for name in stage_tables if name in existing]
        if found_stage and len(found_stage) != len(stage_tables):
            missing_stage = [name for name in stage_tables if name not in existing]
            raise CommandError(
                "تعداد محدودی از جداول staging وجود دارد؛ برای جلوگیری از دوباره‌کاری یا حذف داده، ایمپورت خودکار متوقف شد. "
                f"جداول ناموجود: {', '.join(missing_stage[:12])}. قبل از ادامه باید وضعیت همین جداول ناقص بررسی شود."
            )

        if not options["apply"]:
            if found_stage:
                counts = self._source_counts()
                self._validate_source_counts(counts)
                self.stdout.write("تعداد رکوردهای staging موجود:")
                for name in LEGACY_TABLES:
                    self.stdout.write(f"  {name}: {counts.get(name, 0)}")
            else:
                stage_path = Path(options["stage_sql"])
                if not stage_path.is_absolute():
                    stage_path = Path(settings.BASE_DIR) / stage_path
                self.stdout.write(f"فایل staging برای انتقال خودکار: {stage_path}")
                if not stage_path.is_file():
                    raise CommandError("فایل legacy_stage_prefixed.sql کنار manage.py پیدا نشد؛ بسته را در ریشه پروژه استخراج کنید.")
            self.stdout.write(self.style.WARNING("پیش‌بررسی تمام شد؛ هیچ داده‌ای تغییر نکرد. برای اجرای واقعی از --apply استفاده کنید."))
            return

        self._assert_target_ready(existing)

        if not found_stage:
            stage_path = Path(options["stage_sql"])
            if not stage_path.is_absolute():
                stage_path = Path(settings.BASE_DIR) / stage_path
            self._load_stage_sql(stage_path)
            existing = set(connection.introspection.table_names())
            missing_stage = [name for name in stage_tables if name not in existing]
            if missing_stage:
                raise CommandError(f"بارگذاری staging کامل نشد. جداول ناموجود: {', '.join(missing_stage[:12])}")

        counts = self._source_counts()
        self._validate_source_counts(counts)
        self.stdout.write("تعداد رکوردهای منبع:")
        for name in LEGACY_TABLES:
            self.stdout.write(f"  {name}: {counts.get(name, 0)}")

        self._ensure_map_table()
        report = {
            "created_at": timezone.now().isoformat(),
            "source_tables": counts,
            "migrated": defaultdict(int),
            "skipped": defaultdict(int),
            "warnings": [
                "پرچم‌های دسترسی قدیمی (مانند is_admin) فقط در یادداشت پرونده حفظ شده‌اند؛ هیچ مجوز یا نقش دسترسی جدیدی به‌صورت خودکار اعطا نشده است.",
                "مبلغ قراردادهای قدیمی بدون تبدیل عددی منتقل می‌شود؛ واحد پول در منبع به‌طور قطعی مشخص نیست و باید پیش از گزارش‌گیری مالی تأیید شود.",
                "تراکنش پرداختی قدیمی در جدول crm_payment وجود ندارد؛ از روی قرارداد یا صورتحساب مالیاتی، دریافت/پرداخت ساختگی ایجاد نمی‌شود.",
            ],
            "preserved_only": {
                "tax_header11": "وضعیت‌های قدیمی بدون معنای قطعی؛ کلید و پرونده مودیان برای ساخت TaxProfile لازم است.",
                "tax_body11": "جزئیات ردیف‌های صورتحساب مالیاتی؛ همراه header در staging حفظ می‌شود.",
                "tax_seller": "مسیر نام فایل کلیدها جایگزین فایل کلید واقعی نیست؛ تا بررسی و انتقال امن فایل‌ها فعال نمی‌شود.",
                "crm_category": "ساختار دسته‌بندی قدیمی در مدل جدید معادل مستقیم ندارد؛ داده خام حفظ می‌شود.",
                "crm_subcategory": "ساختار زیردسته‌بندی قدیمی در مدل جدید معادل مستقیم ندارد؛ داده خام حفظ می‌شود.",
                "account_city": "فهرست شهرها و استان‌ها در staging حفظ شده؛ نام‌ها در Addressهای قابل تبدیل نیز درج می‌شوند.",
                "account_province": "فهرست شهرها و استان‌ها در staging حفظ شده؛ نام‌ها در Addressهای قابل تبدیل نیز درج می‌شوند.",
            },
        }
        with transaction.atomic():
            self.maps = self._load_maps()
            self._new_maps = {}
            self.report = report
            self._org, self._brands = self._ensure_organization_and_brands()
            self._users_and_people()
            self._departments_and_positions()
            self._employees_and_employments()
            self._customers_and_contacts()
            self._contracts()
            self._projects_and_tasks()
            self._documents()
            self._attendance()
            self._tax_product_codes()
            self._persist_maps()
        report["migrated"] = dict(report["migrated"])
        report["skipped"] = dict(report["skipped"])
        report["source_tables"] = counts
        report["preserved_only_counts"] = {
            "tax_seller": counts.get("tax_seller", 0),
            "tax_header11": counts.get("tax_header11", 0),
            "tax_body11": counts.get("tax_body11", 0),
            "tax_metric": counts.get("tax_metric", 0),
            "crm_category": counts.get("crm_category", 0),
            "crm_subcategory": counts.get("crm_subcategory", 0),
            "account_city": counts.get("account_city", 0),
            "account_province": counts.get("account_province", 0),
            "crm_payment": counts.get("crm_payment", 0),
            "employee_education": counts.get("employee_education", 0),
            "employee_job": counts.get("employee_job", 0),
            "employee_leaverequest": counts.get("employee_leaverequest", 0),
            "crm_taskcomment": counts.get("crm_taskcomment", 0),
            "crm_taskfile": counts.get("crm_taskfile", 0),
            "call_status": counts.get("call_status", 0),
        }
        report_path = Path(options["report"])
        if not report_path.is_absolute():
            report_path = Path(settings.BASE_DIR) / report_path
        try:
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            self.stderr.write(self.style.WARNING(f"گزارش روی دیسک ذخیره نشد: {exc}"))
        self.stdout.write(self.style.SUCCESS("انتقال عملیاتی با موفقیت پایان یافت."))
        self.stdout.write(f"گزارش: {report_path}")
        self.stdout.write(json.dumps({"migrated": report["migrated"], "skipped": report["skipped"], "preserved_only_counts": report["preserved_only_counts"]}, ensure_ascii=False, indent=2))
        self.stdout.write(self.style.WARNING("جداول legacy_* حذف نشده‌اند؛ تا تطبیق نهایی آن‌ها را نگه دارید."))

    def _split_sql_statements(self, text):
        """Split MySQL script at semicolons without splitting quoted field data."""
        statements, buffer = [], []
        quote = None
        line_comment = False
        block_comment = False
        i = 0
        while i < len(text):
            char = text[i]
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if line_comment:
                if char == "\n":
                    line_comment = False
                    buffer.append(char)
                i += 1
                continue
            if block_comment:
                if char == "*" and nxt == "/":
                    block_comment = False
                    i += 2
                else:
                    i += 1
                continue
            if quote:
                buffer.append(char)
                if quote != "`" and char == "\\" and i + 1 < len(text):
                    buffer.append(text[i + 1])
                    i += 2
                    continue
                if char == quote:
                    if i + 1 < len(text) and text[i + 1] == quote:
                        buffer.append(text[i + 1])
                        i += 2
                        continue
                    quote = None
                i += 1
                continue
            if char == "-" and nxt == "-" and (i + 2 >= len(text) or text[i + 2].isspace()):
                line_comment = True
                i += 2
                continue
            if char == "#":
                line_comment = True
                i += 1
                continue
            if char == "/" and nxt == "*":
                block_comment = True
                i += 2
                continue
            if char in ("'", '"', "`"):
                quote = char
                buffer.append(char)
                i += 1
                continue
            if char == ";":
                statement = "".join(buffer).strip()
                buffer = []
                if statement:
                    statements.append(statement)
                i += 1
                continue
            buffer.append(char)
            i += 1
        statement = "".join(buffer).strip()
        if statement:
            statements.append(statement)
        return statements

    def _load_stage_sql(self, stage_path):
        if not stage_path.is_file():
            raise CommandError(f"فایل staging پیدا نشد: {stage_path}")
        try:
            script = stage_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CommandError(f"خواندن فایل staging ممکن نشد: {exc}")
        statements = self._split_sql_statements(script)
        create_names = set()
        statement_counts = defaultdict(int)
        for statement in statements:
            create = re.match(r"^CREATE\s+TABLE\s+`([^`]+)`", statement, re.I)
            insert = re.match(r"^INSERT\s+INTO\s+`([^`]+)`", statement, re.I)
            alter = re.match(r"^ALTER\s+TABLE\s+`([^`]+)`", statement, re.I)
            if create:
                name = create.group(1)
                if name not in {f"legacy_{item}" for item in LEGACY_TABLES}:
                    raise CommandError(f"نام جدول غیرمجاز در فایل staging: {name}")
                create_names.add(name)
                statement_counts["CREATE TABLE"] += 1
            elif insert:
                name = insert.group(1)
                if name not in {f"legacy_{item}" for item in LEGACY_TABLES}:
                    raise CommandError(f"INSERT به جدول غیر staging در فایل وجود دارد: {name}")
                statement_counts["INSERT"] += 1
            elif alter:
                name = alter.group(1)
                if name not in {f"legacy_{item}" for item in LEGACY_TABLES}:
                    raise CommandError(f"ALTER روی جدول غیر staging در فایل وجود دارد: {name}")
                if re.search(r"REFERENCES\s+`(?!legacy_)[^`]+`", statement, re.I):
                    raise CommandError("فایل staging شامل ارجاع کلید خارجی به جدول عملیاتی است؛ اجرا متوقف شد.")
                statement_counts["ALTER TABLE"] += 1
            elif re.match(r"^SET\s+FOREIGN_KEY_CHECKS\s*=", statement, re.I):
                statement_counts["SET"] += 1
            else:
                raise CommandError("فایل staging شامل دستور SQL خارج از CREATE/INSERT/ALTER/SET مجاز است؛ اجرا متوقف شد.")
        expected_names = {f"legacy_{item}" for item in LEGACY_TABLES}
        if create_names != expected_names:
            missing = sorted(expected_names - create_names)
            raise CommandError(f"فایل staging کامل نیست؛ CREATE TABLEهای مفقود: {', '.join(missing[:12])}")
        self.stdout.write(self.style.NOTICE(f"در حال بارگذاری {len(create_names)} جدول staging از {stage_path.name} ..."))
        with connection.cursor() as cursor:
            cursor.execute("SET FOREIGN_KEY_CHECKS=0")
            try:
                for statement in statements:
                    if re.match(r"^SET\s+FOREIGN_KEY_CHECKS\s*=", statement, re.I):
                        continue
                    cursor.execute(statement)
            except Exception:
                try:
                    cursor.execute("SET FOREIGN_KEY_CHECKS=1")
                except Exception:
                    connection.close()
                raise
            else:
                cursor.execute("SET FOREIGN_KEY_CHECKS=1")
        self.stdout.write(self.style.SUCCESS(f"بارگذاری staging انجام شد: {dict(statement_counts)}"))

    def _source_counts(self):
        counts = {}
        with connection.cursor() as cursor:
            for name in LEGACY_TABLES:
                cursor.execute(f"SELECT COUNT(*) FROM `legacy_{name}`")
                counts[name] = cursor.fetchone()[0]
        return counts

    def _assert_target_ready(self, existing_tables):
        """Protect the first import from colliding with pre-existing business data."""
        map_table_exists = "legacy_migration_map" in existing_tables
        if map_table_exists:
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) FROM `legacy_migration_map`")
                if cursor.fetchone()[0] > 0:
                    # A previous successful run has a durable crosswalk; reruns are idempotent.
                    return

        allowed_existing = {
            "account_user", "account_user_groups", "account_user_user_permissions",  # bootstrap administrator and its auth links
            "organization_organization", "organization_brand",  # canonical company/brands
            "access_role", "access_userrole", "access_auditevent",  # security setup is not imported
        }
        populated = []
        for table in REQUIRED_TARGET_TABLES:
            if table in allowed_existing or table not in existing_tables:
                continue
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT COUNT(*) FROM `{table}`")
                count = cursor.fetchone()[0]
            if count:
                populated.append(f"{table} ({count})")
        if populated:
            raise CommandError(
                "برای اولین انتقال، جداول عملیاتی مقصد باید خالی باشند تا داده تکراری یا اتصال اشتباه ایجاد نشود. "
                "این جدول‌ها از قبل داده دارند: " + "، ".join(populated[:20]) + ". "
                "هیچ رکوردی تغییر نکرد. ابتدا وضعیت داده‌های موجود را بررسی کنید."
            )

    def _validate_source_counts(self, counts):
        mismatches = []
        for name, expected in EXPECTED_SOURCE_COUNTS.items():
            actual = counts.get(name)
            if actual != expected:
                mismatches.append(f"{name}: expected={expected}, actual={actual}")
        if mismatches:
            raise CommandError(
                "تعداد رکوردهای staging با فایل مبدأ کامل تطبیق ندارد؛ برای جلوگیری از انتقال ناقص متوقف شد. "
                + "؛ ".join(mismatches)
                + " . جداول legacy_* را حذف نکنید و خروجی خطا را برای بررسی نگه دارید."
            )

    def _rows(self, name):
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT * FROM `legacy_{name}`")
            columns = [item[0] for item in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def _ensure_map_table(self):
        with connection.cursor() as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS `legacy_migration_map` (
                    `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                    `source_table` VARCHAR(64) NOT NULL,
                    `source_id` VARCHAR(64) NOT NULL,
                    `target_model` VARCHAR(100) NOT NULL,
                    `target_id` VARCHAR(64) NOT NULL,
                    `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE KEY `legacy_map_unique` (`source_table`, `source_id`, `target_model`)
                ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
            """)

    def _load_maps(self):
        result = {}
        with connection.cursor() as cursor:
            cursor.execute("SELECT source_table, source_id, target_model, target_id FROM legacy_migration_map")
            for source_table, source_id, target_model, target_id in cursor.fetchall():
                result[(source_table, str(source_id), target_model)] = str(target_id)
        return result

    def _mapped(self, source_table, source_id, target_model):
        if source_id is None:
            return None
        value = self.maps.get((source_table, str(source_id), target_model))
        return int(value) if value and str(value).isdigit() else value

    def _mark(self, source_table, source_id, target_model, target_id):
        if source_id is None or target_id is None:
            return
        key = (source_table, str(source_id), target_model)
        self.maps[key] = str(target_id)
        self._new_maps[key] = str(target_id)

    def _persist_maps(self):
        with connection.cursor() as cursor:
            for (source_table, source_id, target_model), target_id in self._new_maps.items():
                cursor.execute(
                    "INSERT INTO legacy_migration_map (source_table, source_id, target_model, target_id) "
                    "VALUES (%s, %s, %s, %s) ON DUPLICATE KEY UPDATE target_id=VALUES(target_id)",
                    [source_table, source_id, target_model, target_id],
                )

    def _count(self, model):
        self.report["migrated"][model] += 1

    def _skip(self, model):
        self.report["skipped"][model] += 1

    def _ensure_organization_and_brands(self):
        from organization.models import Organization, Brand

        org = Organization.objects.filter(pk=1).first()
        if not org:
            by_name = Organization.objects.filter(name__iexact="پیشداد").first()
            by_legal_name = Organization.objects.filter(legal_name__iexact="راهکارهای هوشمند تجاری پیشداد").first()
            if by_name and by_legal_name and by_name.pk != by_legal_name.pk:
                raise CommandError("چند سازمان مشابه پیشداد از قبل ثبت شده است؛ برای جلوگیری از انتساب اشتباه، مهاجرت متوقف شد.")
            org = by_name or by_legal_name
        valid_names = {normalize_key("پیشداد"), normalize_key("راهکارهای هوشمند تجاری پیشداد")}
        if org and normalize_key(org.name) not in valid_names and normalize_key(org.legal_name) not in valid_names:
            raise CommandError("سازمان موجود در دیتابیس با پیشداد تطبیق ندارد؛ برای جلوگیری از انتساب اشتباه، مهاجرت متوقف شد.")
        if not org:
            org = Organization.objects.create(pk=1, name="پیشداد", legal_name="راهکارهای هوشمند تجاری پیشداد", is_active=True)
            self._count("organization.Organization")
        definitions = [
            (1, "سِدرو", "cedro", "https://cedro.ir", "#4E8B62"),
            (2, "دلوین", "delvin", "https://delvinweb.ir", "#D6A928"),
            (3, "اُپینار", "opinar", "https://opinar.ir", "#5A6472"),
        ]
        brands = {}
        for ident, name, code, website, color in definitions:
            item = Brand.objects.filter(pk=ident).first()
            if item and (item.organization_id != org.pk or item.code != code):
                item = Brand.objects.filter(organization=org, code=code).first()
                if not item:
                    raise CommandError(f"شناسه برند {ident} در دیتابیس به رکورد دیگری تعلق دارد؛ برای جلوگیری از انتساب اشتباه، انتقال متوقف شد.")
            if not item:
                item, created = Brand.objects.get_or_create(
                    organization=org, code=code,
                    defaults={"id": ident, "name": name, "website": website, "color": color, "is_active": True},
                )
                if created:
                    self._count("organization.Brand")
            brands[code] = item
        return org, brands

    def _brand_from_text(self, value):
        key = normalize_key(value)
        if not key:
            return None
        if any(token in key for token in ("cedro", "sedro", "سدرو", "سِدرو")):
            return self._brands["cedro"]
        if any(token in key for token in ("delvin", "دلوین")):
            return self._brands["delvin"]
        if any(token in key for token in ("opinar", "اپینار", "اُپینار")):
            return self._brands["opinar"]
        return None

    def _add_role(self, PartyRole, party, role, brand=None):
        qs = PartyRole.objects.filter(party=party, role=role, organization=self._org)
        if brand:
            qs = qs.filter(brand=brand)
        else:
            qs = qs.filter(brand__isnull=True)
        if not qs.exists():
            PartyRole.objects.create(party=party, role=role, organization=self._org, brand=brand, is_active=True)
            self._count("parties.PartyRole")

    def _add_contact(self, ContactPoint, party, kind, value, label=""):
        value = clean_text(value, 255)
        if not value:
            return
        if not ContactPoint.objects.filter(party=party, contact_type=kind, value=value).exists():
            ContactPoint.objects.create(party=party, contact_type=kind, value=value, label=clean_text(label, 100), is_primary=not party.contact_points.filter(contact_type=kind).exists(), is_active=True)
            self._count("parties.ContactPoint")

    def _add_address(self, Address, party, address, province="", city="", postal="", title=""):
        address = clean_text(address)
        province = clean_text(province, 100)
        city = clean_text(city, 100)
        postal = clean_text(postal, 20)
        if not any((address, province, city, postal)):
            return
        effective_address = address or "نشانی ثبت‌نشده در منبع قدیمی"
        exists = Address.objects.filter(party=party, address=effective_address, province=province, city=city, postal_code=postal).exists()
        if not exists:
            Address.objects.create(party=party, address=effective_address, province=province, city=city, postal_code=postal, title=clean_text(title, 100), address_type="office", is_primary=True, is_active=True)
            self._count("parties.Address")

    def _users_and_people(self):
        from django.contrib.auth.hashers import identify_hasher
        from account.models import User
        from parties.models import Party, PersonProfile, PartyRole, ContactPoint, Address

        users = self._rows("account_user")
        provinces = {r["id"]: r["name"] for r in self._rows("account_province")}
        cities = {r["id"]: r["name"] for r in self._rows("account_city")}
        used_emails = set(User.objects.values_list("email", flat=True))
        used_mobiles = set(User.objects.exclude(mobile_number__isnull=True).values_list("mobile_number", flat=True))
        no_password_count = 0
        reused_accounts = 0
        for row in users:
            old_id = row["id"]
            target_id = self._mapped("account_user", old_id, "account.User")
            if target_id:
                continue
            first = clean_text(row.get("first_name"), 150)
            last = clean_text(row.get("last_name"), 150)
            email = clean_text(row.get("email"), 254).lower()
            mobile = clean_text(row.get("mobile_number"), 15)

            # A bootstrap administrator may already exist in the new database.
            # Reuse an exact email match instead of creating a synthetic duplicate.
            existing_user = User.objects.filter(email__iexact=email).first() if email else None
            if existing_user:
                user = existing_user
                reused_accounts += 1
                updates = []
                if not user.first_name and first:
                    user.first_name = first
                    updates.append("first_name")
                if not user.last_name and last:
                    user.last_name = last
                    updates.append("last_name")
                if not user.mobile_number and mobile and mobile not in used_mobiles:
                    user.mobile_number = mobile
                    updates.append("mobile_number")
                if updates:
                    user.save(update_fields=updates)
                mobile = user.mobile_number or None
                if not user.has_usable_password() and not user.is_superuser:
                    raw_password = clean_text(row.get("password"))
                    if raw_password:
                        try:
                            identify_hasher(raw_password)
                            user.password = raw_password
                            user.save(update_fields=["password"])
                        except Exception:
                            no_password_count += 1
                    else:
                        no_password_count += 1
                self.report["warnings"].append(
                    f"کاربر قدیمی #{old_id}: حساب موجود با ایمیل یکسان در دیتابیس جدید به پرونده قدیمی متصل شد؛ رمز و سطح دسترسی فعلی حساب تغییر نکرد."
                )
            else:
                if not email or email in used_emails:
                    email = f"legacy-user-{old_id}@invalid.rhtp.local"
                    self.report["warnings"].append(
                        f"کاربر قدیمی #{old_id}: ایمیل خالی یا تکراری بود؛ ایمیل سیستمی جایگزین شد و باید اصلاح شود."
                    )
                if not mobile or mobile in used_mobiles:
                    mobile = None
                user = User(
                    email=email,
                    mobile_number=mobile,
                    first_name=first,
                    last_name=last,
                    is_active=bool(row.get("is_active")),
                    is_staff=bool(row.get("is_staff") or row.get("is_superuser")),
                    is_superuser=bool(row.get("is_superuser")),
                    last_login=as_datetime(row.get("last_login")),
                )
                raw_password = clean_text(row.get("password"))
                if raw_password:
                    try:
                        identify_hasher(raw_password)
                        user.password = raw_password
                    except Exception:
                        user.set_unusable_password()
                        no_password_count += 1
                        self.report["warnings"].append(
                            f"کاربر قدیمی #{old_id}: قالب هش رمز عبور قابل تشخیص نبود؛ ورود با رمز قبلی غیرفعال شد."
                        )
                else:
                    user.set_unusable_password()
                    no_password_count += 1
                user.save()
                User.objects.filter(pk=user.pk).update(
                    date_joined=as_datetime(row.get("date_joined")) or user.date_joined
                )
            used_emails.add(user.email.lower())
            if user.mobile_number:
                used_mobiles.add(user.mobile_number)
            self._mark("account_user", old_id, "account.User", user.pk)
            self._count("account.User")

            display = clean_text((first + " " + last).strip() or user.email, 255)
            profile_first = clean_text(first or "نام ثبت‌نشده", 100)
            profile_last = clean_text(last, 100)
            flags = []
            for field, label in (("is_admin", "مدیر قدیمی"), ("is_employee", "کارمند قدیمی"), ("is_customer", "مشتری قدیمی"), ("is_seller", "فروشنده قدیمی"), ("is_business", "حساب کسب‌وکار")):
                if row.get(field):
                    flags.append(label)
            note_parts = ["پرونده منتقل‌شده از سامانه قبلی."]
            if row.get("username"):
                note_parts.append("نام کاربری قبلی: " + clean_text(row.get("username"), 150))
            if row.get("gender"):
                note_parts.append("جنسیت ثبت‌شده در منبع: " + clean_text(row.get("gender"), 30))
            if row.get("start_date"):
                note_parts.append("تاریخ شروع ثبت‌شده در حساب قدیمی: " + str(as_date(row.get("start_date")) or row.get("start_date")))
            if flags:
                note_parts.append("نشانگرهای قدیمی: " + "، ".join(flags))
            if row.get("pic"):
                note_parts.append("مسیر تصویر قدیمی (فایل جداگانه باید منتقل شود): " + clean_text(row.get("pic"), 500))

            profile = PersonProfile.objects.filter(user=user).select_related("party").first()
            if profile:
                party = profile.party
                changed = []
                if not profile.first_name and profile_first:
                    profile.first_name = profile_first
                    changed.append("first_name")
                if not profile.last_name and profile_last:
                    profile.last_name = profile_last
                    changed.append("last_name")
                legacy_national_id = clean_text(row.get("ID_NO"), 10)
                if not profile.national_id and legacy_national_id:
                    profile.national_id = legacy_national_id
                    changed.append("national_id")
                legacy_birth_date = as_date(row.get("birth_date"))
                if not profile.birth_date and legacy_birth_date:
                    profile.birth_date = legacy_birth_date
                    changed.append("birth_date")
                if changed:
                    profile.save(update_fields=changed)
                party.notes = (party.notes + "\n" + "\n".join(note_parts)).strip()
                if not party.display_name:
                    party.display_name = display
                    party.save(update_fields=["display_name", "notes"])
                else:
                    party.save(update_fields=["notes"])
            else:
                party = Party.objects.create(
                    party_type="person", display_name=display,
                    status="active" if user.is_active else "inactive",
                    notes="\n".join(note_parts),
                )
                profile = PersonProfile.objects.create(
                    party=party, user=user, first_name=profile_first,
                    last_name=profile_last, national_id=clean_text(row.get("ID_NO"), 10),
                    birth_date=as_date(row.get("birth_date")),
                )
                self._count("parties.Party")
                self._count("parties.PersonProfile")
            self._mark("account_user", old_id, "parties.Party", party.pk)
            self._mark("account_user", old_id, "parties.PersonProfile", profile.pk)
            if not email.endswith("@invalid.rhtp.local") and user.email and "@invalid.rhtp.local" not in user.email:
                self._add_contact(ContactPoint, party, "email", user.email, "ایمیل حساب قدیمی")
            self._add_contact(ContactPoint, party, "mobile", mobile or "", "موبایل")
            for old_flag, role in (("is_customer", "customer"), ("is_seller", "supplier")):
                if row.get(old_flag):
                    self._add_role(PartyRole, party, role)
            # Legacy location labels are copied as text; IDs are not reused as new foreign keys.
            province = provinces.get(row.get("province_id"), "")
            city = cities.get(row.get("city_id"), "")
            self._add_address(Address, party, row.get("address"), province, city, title="نشانی پرونده قدیمی")
        self.report["reused_existing_accounts"] = reused_accounts
        self.report["users_without_usable_password"] = no_password_count
        if no_password_count:
            self.report["warnings"].append(f"برای {no_password_count} حساب قدیمی رمز قابل استفاده وجود نداشت؛ این حساب‌ها باید از فرایند بازیابی/تنظیم رمز عبور جدید استفاده کنند.")

    def _departments_and_positions(self):
        from organization.models import Department, Position
        self.department_map = {}
        self.position_map = {}
        self.position_department_map = {}
        for row in self._rows("employee_department"):
            old_id = row["id"]
            mapped = self._mapped("employee_department", old_id, "organization.Department")
            if mapped:
                self.department_map[old_id] = Department.objects.get(pk=mapped)
                continue
            manager_txt = f"\nشناسه مدیر قدیمی: {row.get('manager_id')}" if row.get("manager_id") else ""
            department_name = clean_text(row.get("title"), 150) or f"واحد قدیمی {old_id}"
            department_brand = self._brand_from_text(department_name)
            obj, created = Department.objects.get_or_create(
                organization=self._org, code=slug_code("dept", old_id),
                defaults={"name": department_name, "brand": department_brand, "description": clean_text(row.get("description")) + manager_txt, "is_active": True},
            )
            self.department_map[old_id] = obj
            self._mark("employee_department", old_id, "organization.Department", obj.pk)
            if created:
                self._count("organization.Department")
        for row in self._rows("employee_position"):
            old_id = row["id"]
            mapped = self._mapped("employee_position", old_id, "organization.Position")
            if mapped:
                self.position_map[old_id] = Position.objects.get(pk=mapped)
                self.position_department_map[old_id] = self.department_map.get(row.get("department_id"))
                continue
            dept = self.department_map.get(row.get("department_id"))
            title = clean_text(row.get("title"), 150) or f"سمت قدیمی {old_id}"
            managerial = any(x in normalize_key(title) for x in ("مدیر", "سرپرست", "head", "manager", "director"))
            desc = f"انتقال از سمت قدیمی #{old_id}."
            if row.get("parent_id"):
                desc += f" شناسه سمت بالادستی قدیمی: {row.get('parent_id')}"
            obj, created = Position.objects.get_or_create(
                organization=self._org, code=slug_code("pos", old_id),
                defaults={"title": title, "description": desc, "is_managerial": managerial, "is_active": True},
            )
            self.position_map[old_id] = obj
            self.position_department_map[old_id] = self.department_map.get(row.get("department_id"))
            self._mark("employee_position", old_id, "organization.Position", obj.pk)
            if created:
                self._count("organization.Position")

    def _employees_and_employments(self):
        from account.models import User
        from parties.models import PartyRelationship
        from hr.models import Employee, Employment
        from organization.models import Position

        employee_position_rows = self._rows("employee_employee_position")
        employee_source_rows = self._rows("employee_employee")
        department_source_rows = self._rows("employee_department")
        pos_by_employee = defaultdict(list)
        for row in employee_position_rows:
            if row.get("employee_id") in (None, "") or row.get("position_id") in (None, ""):
                continue
            pos = self.position_map.get(row.get("position_id"))
            if pos and pos.pk not in [p.pk for p in pos_by_employee[row["employee_id"]]]:
                pos_by_employee[row["employee_id"]].append(pos)
        self.employee_map = {}
        self.primary_employment_map = {}
        placeholder_position = None
        for row in self._rows("employee_employee"):
            old_id = row["id"]
            mapped = self._mapped("employee_employee", old_id, "hr.Employee")
            if mapped:
                emp = Employee.objects.get(pk=mapped)
                self.employee_map[old_id] = emp
                existing_employment_id = self._mapped("employee_employee", old_id, "hr.Employment")
                if existing_employment_id:
                    existing_employment = Employment.objects.filter(pk=existing_employment_id).first()
                    if existing_employment:
                        self.primary_employment_map[old_id] = existing_employment
                continue
            user_id = self._mapped("account_user", row.get("user_id"), "account.User")
            person_id = self._mapped("account_user", row.get("user_id"), "parties.PersonProfile")
            party_id = self._mapped("account_user", row.get("user_id"), "parties.Party")
            if not user_id or not person_id or not party_id:
                self._skip("hr.Employee")
                self.report["warnings"].append(f"کارمند قدیمی #{old_id}: کاربر/پرونده شخص متناظر پیدا نشد.")
                continue
            user = User.objects.get(pk=user_id)
            old_code = clean_text(row.get("personal_no"), 30)
            if not old_code or Employee.objects.filter(employee_code=old_code).exists():
                old_code = f"LEG-{old_id}"
            notes = clean_text(row.get("bio"))
            for field in ("cv", "github_link", "whatsapp_link", "telegram_link", "instagram_link", "linkedin_link"):
                if row.get(field):
                    notes += f"\n{field}: {clean_text(row.get(field), 500)}"
            legacy_end = as_date(row.get("end_date"))
            emp = Employee.objects.create(
                person_id=person_id, employee_code=old_code,
                is_active=bool(user.is_active and (legacy_end is None or legacy_end >= timezone.localdate())),
                notes=notes,
            )
            self.employee_map[old_id] = emp
            self._mark("employee_employee", old_id, "hr.Employee", emp.pk)
            self._count("hr.Employee")
            if not PartyRelationship.objects.filter(party_id=party_id, organization=self._org, relationship_type="employee", is_active=True).exists():
                PartyRelationship.objects.create(party_id=party_id, organization=self._org, relationship_type="employee", title="کارمند", is_active=emp.is_active, notes=f"شناسه کارمند قدیمی: {old_id}")
                self._count("parties.PartyRelationship")

            positions = pos_by_employee.get(old_id) or []
            if not positions:
                if not placeholder_position:
                    placeholder_position, _ = Position.objects.get_or_create(
                        organization=self._org, code="legacy-position-unassigned",
                        defaults={"title": "سمت ثبت‌نشده", "description": "سمت در داده قدیمی مشخص نشده است.", "is_active": True},
                    )
                positions = [placeholder_position]
                self.report["warnings"].append(f"کارمند قدیمی #{old_id}: سمت نداشت؛ سمت «ثبت‌نشده» اختصاص یافت.")
            start = as_date(row.get("hire_date"))
            if not start:
                start = as_date(user.date_joined) or as_date(row.get("created_at"))
            end = as_date(row.get("end_date"))
            if not start:
                self.report["warnings"].append(f"کارمند قدیمی #{old_id}: تاریخ شروع همکاری ندارد؛ پرونده پرسنلی منتقل شد اما دوره همکاری ساخته نشد.")
                self._skip("hr.Employment")
                continue
            if end and end < start:
                self.report["warnings"].append(f"کارمند قدیمی #{old_id}: پایان همکاری قبل از شروع بود؛ تاریخ پایان در دوره جدید خالی ماند.")
                end = None
            work_type = clean_text(row.get("work_type"))
            employment_type, compensation = {
                "0": ("internship", "volunteer"), "1": ("internship", "volunteer"),
                "2": ("temporary", "fixed"), "3": ("part_time", "fixed"),
                "4": ("full_time", "fixed"), "5": ("project", "project"),
                "6": ("part_time", "teaching"), "7": ("project", "commission"),
                "8": ("part_time", "hourly"), "9": ("full_time", "fixed"),
            }.get(work_type, ("temporary", "fixed"))
            mode = "remote" if work_type == "9" else "onsite"
            if end and end < timezone.localdate():
                status = "ended"
            elif start > timezone.localdate():
                status = "planned"
            elif not user.is_active:
                status = "suspended"
            else:
                status = "active"
            made = []
            for index, position in enumerate(positions):
                department = next((self.position_department_map.get(pid) for pid, candidate in self.position_map.items() if candidate.pk == position.pk), None)
                employment = Employment.objects.create(
                    employee=emp, organization=self._org, department=department,
                    brand=department.brand if department else None,
                    position=position, employment_type=employment_type, work_mode=mode,
                    compensation_type=compensation, status=status, start_date=start,
                    end_date=end, is_active=bool(emp.is_active and status == "active"),
                    is_primary=(index == 0),
                    notes=f"نوع همکاری قدیمی: {work_type or 'نامشخص'}؛ شناسه کارمند قدیمی: {old_id}",
                )
                made.append(employment)
                self._count("hr.Employment")
            if made:
                self.primary_employment_map[old_id] = made[0]
                self._mark("employee_employee", old_id, "hr.Employment", made[0].pk)
            for old_link in [r for r in employee_position_rows if r.get("employee_id") == old_id]:
                target_pos = self.position_map.get(old_link.get("position_id"))
                if target_pos:
                    target_emp = next((e for e in made if e.position_id == target_pos.pk), None)
                    if target_emp:
                        self._mark("employee_employee_position", old_link.get("id"), "hr.Employment", target_emp.pk)
        # Link department managers to a matching employment when the old department had a manager user.
        for dept_row in department_source_rows:
            old_manager_user = dept_row.get("manager_id")
            manager_employee_row = next((r for r in employee_source_rows if r.get("user_id") == old_manager_user), None)
            manager_employment = self.primary_employment_map.get(manager_employee_row["id"]) if manager_employee_row else None
            target_dept = self.department_map.get(dept_row["id"])
            if not manager_employment or not target_dept or manager_employment.status != "active" or not manager_employment.is_active:
                continue
            for position_row in self._rows("employee_position"):
                if position_row.get("department_id") == dept_row["id"]:
                    position = self.position_map.get(position_row["id"])
                    if not position:
                        continue
                    for emp_row in employee_position_rows:
                        if emp_row.get("position_id") == position_row["id"]:
                            employment_id = self._mapped("employee_employee_position", emp_row.get("id"), "hr.Employment")
                            if employment_id:
                                Employment.objects.filter(pk=employment_id).exclude(employee=manager_employment.employee).update(manager_id=manager_employment.pk)

    def _customers_and_contacts(self):
        from parties.models import Party, CompanyProfile, PersonProfile, PartyRole, ContactPoint, Address, PartyRelationship
        from crm.models import Lead

        company_by_name = {}
        self.customer_party_map = {}
        self.customer_brand_map = {}
        self.company_brand_map = {}
        province_rows = {r["id"]: r["name"] for r in self._rows("account_province")}
        city_rows = {r["id"]: r["name"] for r in self._rows("account_city")}

        def make_company(name, legacy_hint=""):
            key = normalize_key(name)
            if key and key in company_by_name:
                return company_by_name[key]
            label = clean_text(name, 255) or (f"شرکت قدیمی {legacy_hint}" if legacy_hint else "شرکت بدون نام")
            party = Party.objects.create(party_type="company", display_name=label, status="active", notes="پرونده منتقل‌شده از بانک اطلاعاتی قبلی.")
            CompanyProfile.objects.create(party=party, legal_name=label)
            if key:
                company_by_name[key] = party
            self._count("parties.Party")
            self._count("parties.CompanyProfile")
            return party

        for row in self._rows("crm_customer"):
            old_id = row["id"]
            mapped = self._mapped("crm_customer", old_id, "parties.Party")
            if mapped:
                party = Party.objects.get(pk=mapped)
                self.customer_party_map[old_id] = party
                key = normalize_key(row.get("name"))
                if key:
                    company_by_name[key] = party
                source_brand = self._brand_from_text(row.get("brand"))
                self.customer_brand_map[old_id] = source_brand
                if source_brand:
                    self.company_brand_map.setdefault(party.pk, source_brand)
                continue
            brand = self._brand_from_text(row.get("brand"))
            self.customer_brand_map[old_id] = brand
            party = make_company(row.get("name"), old_id)
            normalized_company_name = normalize_key(row.get("name"))
            if normalized_company_name:
                company_by_name[normalized_company_name] = party
            self.customer_party_map[old_id] = party
            self.company_brand_map[party.pk] = brand
            company = party.company_profile
            incoming_economic_code = clean_text(row.get("economic_code"), 20)
            if incoming_economic_code and not company.economic_code:
                company.economic_code = incoming_economic_code
                company.save(update_fields=["economic_code"])
            self._add_role(PartyRole, party, "customer", brand)
            status_label = {"2": "عدم توافق", "3": "در حال همکاری", "4": "خاتمه‌یافته", "5": "نیازمند پیگیری"}.get(clean_text(row.get("status")), f"کد قدیمی {row.get('status')}")
            note = f"وضعیت قدیمی مشتری: {status_label}. تاریخ شروع ثبت‌شده: {as_date(row.get('start_date')) or 'نامشخص'}؛ دسته قدیمی: {row.get('category_id') or '-'}؛ زیردسته قدیمی: {row.get('subcategory_id') or '-'}؛ برند خام: {clean_text(row.get('brand')) or '-'}؛ کد شعبه: {clean_text(row.get('branch_code')) or '-'}"
            if row.get("comment"):
                note += "\nیادداشت قدیمی: " + clean_text(row.get("comment"))
            party.notes = (party.notes + "\n" + note).strip()
            party.save(update_fields=["notes"])
            status = {"3": "converted", "5": "contacted", "2": "lost", "4": "lost"}.get(clean_text(row.get("status")), "new")
            converted_at = as_datetime(row.get("start_date")) if status == "converted" else None
            lead, created = Lead.objects.get_or_create(
                party=party,
                defaults={"organization": self._org, "brand": brand, "status": status, "description": note, "source": "other", "converted_at": converted_at},
            )
            if created:
                self._count("crm.Lead")
            else:
                # Multiple legacy CRM.Customer rows sometimes refer to the same
                # legal party but different projects/brands. Keep the strongest
                # current pipeline state instead of leaving the first row's state.
                rank = {"lost": 0, "new": 1, "contacted": 2, "qualified": 3, "converted": 4}
                if rank.get(status, 0) > rank.get(lead.status, 0):
                    lead.status = status
                    if brand and not lead.brand_id:
                        lead.brand = brand
                    if status == "converted" and not lead.converted_at:
                        lead.converted_at = converted_at
                    lead.save(update_fields=["status", "brand", "converted_at", "updated_at"])
            self._mark("crm_customer", old_id, "parties.Party", party.pk)
            self._mark("crm_customer", old_id, "crm.Lead", lead.pk)
            self._count("crm_customer_to_party")
            self._add_address(Address, party, row.get("adress"), province_rows.get(row.get("province_id"), ""), city_rows.get(row.get("city_id"), ""), row.get("postal_code"), "نشانی مشتری قدیمی")
            contact_user_id = self._mapped("account_user", row.get("contact_id"), "account.User")
            contact_party_id = self._mapped("account_user", row.get("contact_id"), "parties.Party")
            if contact_user_id and contact_party_id:
                if not PartyRelationship.objects.filter(party=party, related_party_id=contact_party_id, relationship_type="contact_person").exists():
                    PartyRelationship.objects.create(party=party, related_party_id=contact_party_id, organization=self._org, brand=brand, relationship_type="contact_person", title="شخص رابط مشتری", is_primary=True, notes="ارتباط از فیلد contact قدیمی.")
                    self._count("parties.PartyRelationship")

        for row in self._rows("company_contact"):
            old_id = row["id"]
            mapped = self._mapped("company_contact", old_id, "parties.Party")
            if mapped:
                continue
            company_name = clean_text(row.get("company_name"), 200)
            company_party = make_company(company_name, old_id) if company_name else None
            first = clean_text(row.get("first_name"), 100)
            last = clean_text(row.get("last_name"), 100)
            person_party = None
            if first or last or (not company_party and any(row.get(k) for k in ("mobile", "phone", "email", "website"))):
                display = (first + " " + last).strip() or f"مخاطب قدیمی #{old_id}"
                person_party = Party.objects.create(party_type="person", display_name=display, status="active", notes="مخاطب منتقل‌شده از دفترچه ارتباطات قدیمی.\n" + clean_text(row.get("description")))
                PersonProfile.objects.create(party=person_party, first_name=first or "مخاطب قدیمی", last_name=last or str(old_id))
                self._count("parties.Party")
                self._count("parties.PersonProfile")
            target_party = person_party or company_party
            if target_party:
                self._add_contact(ContactPoint, target_party, "mobile", row.get("mobile"), "موبایل مخاطب قدیمی")
                self._add_contact(ContactPoint, target_party, "phone", row.get("phone"), "تلفن مخاطب قدیمی")
                self._add_contact(ContactPoint, target_party, "email", row.get("email"), "ایمیل مخاطب قدیمی")
                self._add_contact(ContactPoint, target_party, "website", row.get("website"), "وب‌سایت")
                for field in ("factory_phone1", "factory_phone2", "factory_phone3", "central_office_fax", "fax", "industrial_park"):
                    if row.get(field):
                        target_party.notes += f"\n{field}: {clean_text(row.get(field), 200)}"
                target_party.save(update_fields=["notes"])
            if company_party and person_party:
                if not PartyRelationship.objects.filter(party=company_party, related_party=person_party, relationship_type="contact_person").exists():
                    PartyRelationship.objects.create(party=company_party, related_party=person_party, organization=self._org, relationship_type="contact_person", title="شخص رابط", is_primary=False, notes=f"مخاطب دفترچه قدیمی #{old_id}")
                    self._count("parties.PartyRelationship")
            # A contact-book entry is not automatically a qualified sales lead.
            # Keep it as a Party unless it exists in the old crm_customer table.
            self._mark("company_contact", old_id, "parties.Party", target_party.pk if target_party else None)
            if target_party:
                self._count("company_contact_to_party")
            else:
                self._skip("company_contact_to_party")

    def _contracts(self):
        from contracts.models import Contract, ContractParty
        from account.models import User

        self.contract_map = {}
        payment_labels = {"0": "نقدی", "1": "اقساطی", "2": "حواله بانکی", "3": "تهاتر", "4": "توافق دوستانه"}
        for row in self._rows("crm_contract"):
            old_id = row["id"]
            mapped = self._mapped("crm_contract", old_id, "contracts.Contract")
            if mapped:
                self.contract_map[old_id] = Contract.objects.get(pk=mapped)
                continue
            start = as_date(row.get("start_date"))
            end = as_date(row.get("end_date"))
            if start and end and end < start:
                self.report["warnings"].append(f"قرارداد قدیمی #{old_id}: تاریخ پایان قبل از شروع بود؛ پایان خالی شد.")
                end = None
            customer = self.customer_party_map.get(row.get("customer_id"))
            contract_brand = self.customer_brand_map.get(row.get("customer_id")) if customer else None
            number = clean_text(row.get("contract_number"), 50) or f"LEGACY-{old_id}"
            if Contract.objects.filter(organization=self._org, contract_number=number).exists():
                number = f"{number}-L{old_id}"
            fee = as_decimal(row.get("fee"))
            if fee < 0:
                self.report["warnings"].append(f"قرارداد قدیمی #{old_id}: مبلغ منفی بود؛ در مبلغ عملیاتی صفر ثبت شد و مقدار خام در staging باقی است.")
            payment = clean_text(row.get("payment"))
            terms = payment_labels.get(payment, f"روش پرداخت قدیمی با کد {payment or 'نامشخص'}")
            end_status = "completed" if end and end < timezone.localdate() else "active"
            support_note = f"روش پرداخت قدیمی: {terms}. واحد پول در منبع جداگانه ثبت نشده؛ مبلغ بدون تبدیل منتقل شده."
            if row.get("support_id"):
                support_note += f"\nشناسه پشتیبان قدیمی: {row.get('support_id')}"
            obj = Contract.objects.create(
                organization=self._org, brand=contract_brand, contract_number=number,
                title=f"قرارداد قدیمی {number}", contract_type="service",
                status=end_status, start_date=start, end_date=end,
                total_amount=max(fee, Decimal("0")), currency="IRR",
                payment_terms=terms, description=support_note,
                is_active=(end_status == "active"),
            )
            self.contract_map[old_id] = obj
            self._mark("crm_contract", old_id, "contracts.Contract", obj.pk)
            self._count("contracts.Contract")
            if customer:
                ContractParty.objects.get_or_create(contract=obj, party=customer, role="client", defaults={"is_primary": True, "description": "مشتری منتقل‌شده از قرارداد قدیمی."})
                self._count("contracts.ContractParty")

    def _projects_and_tasks(self):
        from account.models import User
        from projects.models import Project, ProjectMember, ProjectBoard, BoardColumn, Task, TaskAssignment
        from contracts.models import Contract

        old_contracts_by_project = defaultdict(list)
        for row in self._rows("crm_contract_project"):
            old_contracts_by_project[row.get("project_id")].append(row.get("contract_id"))
        managers_by_project = defaultdict(list)
        for row in self._rows("crm_project_managers"):
            managers_by_project[row.get("project_id")].append(row.get("employee_id"))
        members_by_project = defaultdict(list)
        for row in self._rows("crm_project_members"):
            members_by_project[row.get("project_id")].append(row.get("employee_id"))
        self.project_map = {}
        self.project_boards = {}
        for row in self._rows("crm_project"):
            old_id = row["id"]
            mapped = self._mapped("crm_project", old_id, "projects.Project")
            if mapped:
                project = Project.objects.get(pk=mapped)
                self.project_map[old_id] = project
                continue
            linked_contracts = [self.contract_map.get(cid) for cid in old_contracts_by_project.get(old_id, [])]
            linked_contract = next((c for c in linked_contracts if c), None)
            customer = None
            brand = None
            if linked_contract:
                cp = linked_contract.contract_parties.filter(role="client").select_related("party").first()
                customer = cp.party if cp else None
                brand = linked_contract.brand
                if not brand and customer:
                    brand_role = customer.roles.filter(organization=self._org, brand__isnull=False).select_related("brand").first()
                    brand = brand_role.brand if brand_role else None
            old_department = self.department_map.get(row.get("department_id"))
            if not brand and old_department:
                brand = old_department.brand
            manager_user = None
            manager_employee_id = next(iter(managers_by_project.get(old_id, [])), None)
            manager_employment = self.primary_employment_map.get(manager_employee_id)
            if manager_employment:
                manager_user = manager_employment.employee.person.user
            start = as_date(row.get("start_date"))
            end = as_date(row.get("end_date"))
            if start and end and end < start:
                self.report["warnings"].append(f"پروژه قدیمی #{old_id}: پایان قبل از شروع بود؛ مهلت خالی شد.")
                end = None
            # The legacy project table had no status field. Do not infer completion
            # merely from an elapsed due date; keep past-start projects active for review.
            status = "planned" if start and start > timezone.localdate() else "active"
            desc = clean_text(row.get("description"))
            dept_id = row.get("department_id")
            if dept_id:
                desc = (desc + f"\nواحد قدیمی: {dept_id}").strip()
            extra_contracts = [c.contract_number for c in linked_contracts if c and c != linked_contract]
            if extra_contracts:
                desc += "\nقراردادهای مرتبط اضافی: " + ", ".join(extra_contracts)
            project = Project.objects.create(
                organization=self._org, brand=brand, customer=customer,
                contract=linked_contract, project_type="client" if customer else "internal",
                code=f"LEGACY-P{old_id}", title=clean_text(row.get("title"), 200) or f"پروژه قدیمی {old_id}",
                description=desc, status=status, priority="normal", manager=manager_user,
                start_date=start, due_date=end, created_by=manager_user,
                progress=100 if status == "completed" else 0,
            )
            self.project_map[old_id] = project
            self._mark("crm_project", old_id, "projects.Project", project.pk)
            self._count("projects.Project")
            board = ProjectBoard.objects.create(project=project, title="برد اصلی", is_default=True, is_active=True)
            self.project_boards[old_id] = board
            column_map = {}
            for index, (status_code, title, color, done) in enumerate([
                ("backlog", "در صف", "slate", False), ("todo", "برای انجام", "blue", False),
                ("in_progress", "در حال انجام", "amber", False), ("review", "در انتظار بررسی", "violet", False),
                ("blocked", "مسدود", "red", False), ("done", "انجام‌شده", "green", True),
                ("cancelled", "لغوشده", "slate", False),
            ]):
                column_map[status_code] = BoardColumn.objects.create(board=board, title=title, task_status=status_code, color=color, sort_order=index, is_done=done, is_active=True)
            self._count("projects.ProjectBoard")
            self._count("projects.BoardColumn")
            all_members = []
            for eid in managers_by_project.get(old_id, []):
                em = self.employee_map.get(eid)
                if em and em.person.user_id:
                    all_members.append((em.person.user, "manager"))
            for eid in members_by_project.get(old_id, []):
                em = self.employee_map.get(eid)
                if em and em.person.user_id:
                    all_members.append((em.person.user, "member"))
            seen = set()
            for user, role in all_members:
                if user.pk in seen:
                    continue
                seen.add(user.pk)
                _, created = ProjectMember.objects.get_or_create(project=project, user=user, defaults={"role": role, "is_active": True})
                if created:
                    self._count("projects.ProjectMember")
        status_map = {
            "todo": "todo", "to_do": "todo", "in_progress": "in_progress", "doing": "in_progress",
            "done": "done", "completed": "done", "review": "review", "blocked": "blocked",
            "cancelled": "cancelled", "backlog": "backlog",
        }
        priority_map = {"low": "low", "medium": "normal", "normal": "normal", "high": "high", "urgent": "urgent"}
        for row in self._rows("crm_task"):
            old_id = row["id"]
            mapped = self._mapped("crm_task", old_id, "projects.Task")
            if mapped:
                continue
            project = self.project_map.get(row.get("project_id"))
            if not project:
                self._skip("projects.Task")
                self.report["warnings"].append(f"تسک قدیمی #{old_id}: پروژه متناظر پیدا نشد.")
                continue
            old_status = normalize_key(row.get("status"))
            status = status_map.get(old_status, "backlog")
            start = as_date(row.get("start_date"))
            due = as_date(row.get("due_date"))
            if start and due and due < start:
                self.report["warnings"].append(f"تسک قدیمی #{old_id}: مهلت قبل از شروع بود؛ مهلت خالی شد.")
                due = None
            board = self.project_boards.get(row.get("project_id")) or project.boards.filter(is_default=True).first()
            column = board.columns.filter(task_status=status).first() if board else None
            completed_at = as_datetime(row.get("completed_at"))
            if status == "done" and not completed_at:
                completed_at = as_datetime(row.get("updated_at")) or timezone.now()
            task = Task.objects.create(
                project=project, board=board, column=column,
                title=clean_text(row.get("title"), 200) or f"تسک قدیمی {old_id}",
                description=clean_text(row.get("description")), status=status,
                priority=priority_map.get(normalize_key(row.get("priority")), "normal"),
                start_date=start, due_date=due, completed_at=completed_at,
                sort_order=int(old_id),
                blocked_reason=("واردشده از سامانه قبلی؛ دلیل توقف ثبت نشده است." if status == "blocked" else ""),
            )
            self._mark("crm_task", old_id, "projects.Task", task.pk)
            self._count("projects.Task")
            old_assignee = row.get("assignee_id")
            employee = self.employee_map.get(old_assignee)
            if employee and employee.person.user_id:
                _, created = TaskAssignment.objects.get_or_create(task=task, user=employee.person.user, defaults={"role": "responsible", "is_active": True})
                if created:
                    self._count("projects.TaskAssignment")
        for project in self.project_map.values():
            project.refresh_progress(save=True)

    def _documents(self):
        from account.models import User
        from documents.models import DocumentCategory, Document, DocumentRelation

        categories = {}
        for row in self._rows("crm_documenttitle"):
            old_id = row["id"]
            mapped = self._mapped("crm_documenttitle", old_id, "documents.DocumentCategory")
            if mapped:
                categories[old_id] = DocumentCategory.objects.get(pk=mapped)
                continue
            category, created = DocumentCategory.objects.get_or_create(
                organization=self._org, code=slug_code("doc", old_id),
                defaults={"name": clean_text(row.get("title"), 150) or f"دسته سند قدیمی {old_id}", "description": f"دسته منتقل‌شده از عنوان سند قدیمی #{old_id}.", "is_active": True},
            )
            categories[old_id] = category
            self._mark("crm_documenttitle", old_id, "documents.DocumentCategory", category.pk)
            if created:
                self._count("documents.DocumentCategory")
        default_category = None
        for row in self._rows("crm_document"):
            old_id = row["id"]
            if self._mapped("crm_document", old_id, "documents.Document"):
                continue
            cat = categories.get(row.get("title_id"))
            if not cat:
                if not default_category:
                    default_category, _ = DocumentCategory.objects.get_or_create(
                        organization=self._org, code="legacy-uncategorized",
                        defaults={"name": "اسناد قدیمی بدون دسته", "description": "دسته به‌صورت مستقیم در منبع تعیین نشده بود.", "is_active": True},
                    )
                cat = default_category
            contract = self.contract_map.get(row.get("contract_id"))
            owner_id = self._mapped("account_user", row.get("owner_id"), "account.User")
            status = {"0": "pending", "1": "approved", "2": "rejected"}.get(clean_text(row.get("file_status")), "draft")
            file_path = clean_text(row.get("file"), 500)
            title = clean_text(row.get("title_id"))
            old_title = next((clean_text(x.get("title")) for x in self._rows("crm_documenttitle") if x.get("id") == row.get("title_id")), "")
            doc = Document.objects.create(
                organization=self._org, brand=contract.brand if contract else None, category=cat,
                title=(old_title or f"سند قدیمی #{old_id}")[:250],
                description=(clean_text(row.get("comment")) + f"\nتاریخ سند قدیمی: {as_date(row.get('document_date')) or 'نامشخص'}\nوضعیت خام قدیمی: {row.get('file_status')}; متعلق به پیشداد: {row.get('rhtp_document')}").strip(),
                file=file_path, original_filename=clean_text(Path(file_path).name, 255) if file_path else "",
                file_size=0, status=status, uploaded_by_id=owner_id,
                is_active=True,
            )
            self._mark("crm_document", old_id, "documents.Document", doc.pk)
            self._count("documents.Document")
            if file_path:
                self.report["warnings"].append(f"سند قدیمی #{old_id}: مسیر فایل «{file_path}» ثبت شد؛ خود فایل باید از پوشه media قدیمی کپی شود.")
            if contract:
                DocumentRelation.objects.create(document=doc, relation_type="contract", contract=contract, description="ارتباط قرارداد منتقل‌شده از سامانه قبلی.")
                self._count("documents.DocumentRelation")
            elif owner_id:
                party_id = self._mapped("account_user", row.get("owner_id"), "parties.Party")
                if party_id:
                    DocumentRelation.objects.create(document=doc, relation_type="party", party_id=party_id, description="مالک سند قدیمی.")
                    self._count("documents.DocumentRelation")

    def _attendance(self):
        from hr.models import AttendanceRecord
        from account.models import User

        for row in self._rows("employee_attendance"):
            old_id = row["id"]
            if self._mapped("employee_attendance", old_id, "hr.AttendanceRecord"):
                continue
            employment = self.primary_employment_map.get(row.get("employee_id"))
            if not employment:
                employment_id = self._mapped("employee_employee", row.get("employee_id"), "hr.Employment")
                if employment_id:
                    from hr.models import Employment
                    employment = Employment.objects.filter(pk=employment_id).first()
            work_date = as_date(row.get("date"))
            if not employment or not work_date:
                self._skip("hr.AttendanceRecord")
                self.report["warnings"].append(f"حضور قدیمی #{old_id}: دوره همکاری یا تاریخ معتبر پیدا نشد.")
                continue
            status = clean_text(row.get("status")).lower()
            if status not in {"present", "late", "absent", "remote", "leave", "mission"}:
                status = "present"
            notes = clean_text(row.get("notes"))
            notes = (notes + f"\nوضعیت بازبینی قدیمی: {row.get('review_status') or 'نامشخص'}").strip()
            if row.get("reviewed_by_id"):
                notes += f"\nشناسه بررسی‌کننده قدیمی: {row.get('reviewed_by_id')}"
            reviewer_id = self._mapped("account_user", row.get("reviewed_by_id"), "account.User")
            rec, created = AttendanceRecord.objects.get_or_create(
                employment=employment, work_date=work_date,
                defaults={
                    "check_in": as_time(row.get("check_in")), "check_out": as_time(row.get("check_out")),
                    "status": status, "notes": notes,
                    "approved_by_id": reviewer_id if clean_text(row.get("review_status")).lower() in ("approved", "accepted") else None,
                },
            )
            self._mark("employee_attendance", old_id, "hr.AttendanceRecord", rec.pk)
            if created:
                self._count("hr.AttendanceRecord")
            else:
                self.report["warnings"].append(f"حضور قدیمی #{old_id}: برای همان کارمند و تاریخ، رکورد موجود بود؛ داده تکراری به همان رکورد نگاشت شد.")

    def _tax_product_codes(self):
        from tax.models import TaxProductCode
        for row in self._rows("tax_productstuff"):
            old_id = row["id"]
            if self._mapped("tax_productstuff", old_id, "moadian.TaxProductCode"):
                continue
            code = clean_text(row.get("product_id"), 20)
            title = clean_text(row.get("description_of_id"), 255) or f"شناسه کالای قدیمی {code or old_id}"
            if not code:
                self._skip("moadian.TaxProductCode")
                self.report["warnings"].append(f"شناسه کالای قدیمی #{old_id}: کد خالی بود؛ فقط در staging حفظ شد.")
                continue
            vat_rate = as_decimal(row.get("vat"), default=Decimal("0"))
            if vat_rate < 0 or vat_rate > 100:
                self.report["warnings"].append(f"شناسه کالای قدیمی #{old_id}: نرخ VAT خارج از بازه ۰ تا ۱۰۰ بود؛ صفر ثبت شد.")
                vat_rate = Decimal("0")
            obj, created = TaxProductCode.objects.get_or_create(product_code=code, defaults={"title": title, "vat_rate": vat_rate, "is_active": True})
            if not created and obj.vat_rate != vat_rate:
                self.report["warnings"].append(f"کد کالای مالیاتی {code}: چند نرخ VAT متفاوت در داده قدیمی وجود دارد؛ نرخ موجود در رکورد مقصد حفظ شد و همه ردیف‌های خام در staging باقی ماندند.")
            self._mark("tax_productstuff", old_id, "moadian.TaxProductCode", obj.pk)
            if created:
                self._count("moadian.TaxProductCode")
