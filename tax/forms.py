from django import forms
from django.core.exceptions import ValidationError
from Crypto.PublicKey import RSA
from organization.models import Organization, Brand
from finance.models import Invoice
from .models import TaxProfile, TaxProductCode, TaxInvoice


_DIGIT_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _read_file_content(uploaded):
    if not uploaded:
        return None
    try:
        uploaded.open("rb")
    except (AttributeError, ValueError):
        pass
    content = uploaded.read()
    try:
        uploaded.seek(0)
    except (AttributeError, OSError, ValueError):
        pass
    return content


def _load_public_rsa_key(content):
    try:
        return RSA.import_key(content)
    except (ValueError, IndexError, TypeError):
        if isinstance(content, str):
            content = content.encode("utf-8")
        wrapped = b"-----BEGIN PUBLIC KEY-----\n" + content.strip() + b"\n-----END PUBLIC KEY-----"
        return RSA.import_key(wrapped)


class TaxProfileForm(forms.ModelForm):
    class Meta:
        model = TaxProfile
        fields = ["organization", "brand", "title", "seller_type", "seller_name", "brand_name", "national_id", "economic_code", "postal_code", "email", "fiscal_id", "branch_code", "environment", "private_key_file", "public_key_file", "is_active"]
        widgets = {"private_key_file": forms.FileInput(), "public_key_file": forms.FileInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["organization"].queryset = Organization.objects.filter(is_active=True)
        self.fields["brand"].queryset = Brand.objects.filter(is_active=True).select_related("organization")
        self.fields["private_key_file"].required = False
        if self.instance.pk:
            private_exists = bool(
                self.instance.private_key_file
                and self.instance.private_key_file.name
                and self.instance.private_key_file.storage.exists(self.instance.private_key_file.name)
            )
            self.fields["private_key_file"].required = not private_exists
            self.fields["public_key_file"].required = False
        self.fields["seller_type"].label = "نوع مؤدی"
        self.fields["seller_type"].required = False
        self.fields["seller_name"].label = "نام رسمی فروشنده"
        self.fields["seller_name"].required = True
        self.fields["national_id"].required = True
        self.fields["postal_code"].required = True
        self.fields["seller_name"].help_text = "نام کامل مطابق پرونده رسمی مالیاتی و ثبت شرکت‌ها."
        self.fields["brand_name"].label = "نام تجاری"
        self.fields["national_id"].help_text = "برای شخص حقوقی شناسه ملی و برای شخص حقیقی کد ملی؛ ارقام فارسی نیز پذیرفته و به لاتین تبدیل می‌شوند."
        self.fields["economic_code"].help_text = "کد اقتصادی رسمی مؤدی؛ شناسه ملی را به‌جای آن وارد نکنید مگر اینکه در پرونده رسمی دقیقاً همین مقدار ثبت شده باشد."
        self.fields["postal_code"].help_text = "کد پستی ۱۰ رقمی نشانی رسمی فروشنده."
        self.fields["fiscal_id"].help_text = "شناسه ۶ نویسه‌ای حافظه مالیاتی که برای همین پرونده در سامانه مؤدیان تخصیص یافته است."
        self.fields["private_key_file"].label = "فایل کلید خصوصی مؤدی (برای فعال‌سازی الزامی)"
        self.fields["private_key_file"].help_text = "برای ایجاد پرونده تاریخی می‌توان فعلاً خالی گذاشت؛ اما تا بارگذاری کلید خصوصی RSA معتبر، پرونده باید غیرفعال بماند و ارسال انجام نمی‌شود. فایل در فضای خصوصی نگهداری می‌شود؛ هرگز آن را در چت یا ایمیل عمومی ارسال نکنید."
        self.fields["public_key_file"].label = "فایل کلید عمومی متناظر (اختیاری)"
        self.fields["public_key_file"].help_text = "در صورت بارگذاری، سامانه تطابق آن با کلید خصوصی را بررسی می‌کند."

    def clean_fiscal_id(self):
        value = (self.cleaned_data.get("fiscal_id") or "").strip().upper().translate(_DIGIT_TRANSLATION)
        if len(value) != 6 or not value.isascii() or not value.isalnum():
            raise ValidationError("شناسه حافظه مالیاتی باید دقیقاً ۶ نویسه حرفی یا عددی باشد.")
        return value

    def clean_national_id(self):
        value = (self.cleaned_data.get("national_id") or "").strip().translate(_DIGIT_TRANSLATION)
        if value and (not value.isascii() or not value.isdigit() or not 8 <= len(value) <= 14):
            raise ValidationError("شناسه ملی/کد ملی باید ۸ تا ۱۴ رقم باشد.")
        return value

    def clean_postal_code(self):
        value = (self.cleaned_data.get("postal_code") or "").strip().translate(_DIGIT_TRANSLATION)
        if value and (not value.isascii() or not value.isdigit() or len(value) != 10):
            raise ValidationError("کد پستی باید دقیقاً ۱۰ رقم باشد.")
        return value

    def clean_economic_code(self):
        value = (self.cleaned_data.get("economic_code") or "").strip().translate(_DIGIT_TRANSLATION)
        if value and (not value.isascii() or not value.isdigit()):
            raise ValidationError("شناسه اقتصادی باید فقط شامل رقم لاتین باشد.")
        return value

    def clean_branch_code(self):
        value = (self.cleaned_data.get("branch_code") or "").strip().translate(_DIGIT_TRANSLATION)
        if value and (not value.isascii() or not value.isdigit()):
            raise ValidationError("کد شعبه باید فقط شامل رقم لاتین باشد.")
        return value

    def clean_private_key_file(self):
        uploaded = self.cleaned_data.get("private_key_file")
        if uploaded:
            name = uploaded.name.lower()
            if not name.endswith((".pem", ".key", ".crt", ".txt")):
                raise ValidationError("فرمت فایل کلید خصوصی باید PEM، KEY، CRT یا TXT باشد.")
            if uploaded.size > 1024 * 1024:
                raise ValidationError("حجم فایل کلید خصوصی نباید بیشتر از یک مگابایت باشد.")
            try:
                key = RSA.import_key(_read_file_content(uploaded))
            except (ValueError, IndexError, TypeError, OSError):
                raise ValidationError("محتوای فایل، کلید خصوصی RSA معتبر نیست یا با رمز فایل محافظت شده است.")
            if not key.has_private():
                raise ValidationError("فایل انتخاب‌شده کلید خصوصی ندارد.")
        return uploaded

    def clean_public_key_file(self):
        uploaded = self.cleaned_data.get("public_key_file")
        if uploaded:
            name = uploaded.name.lower()
            if not name.endswith((".pem", ".pub", ".crt", ".cer", ".txt")):
                raise ValidationError("فرمت فایل کلید عمومی باید PEM، PUB، CRT، CER یا TXT باشد.")
            if uploaded.size > 1024 * 1024:
                raise ValidationError("حجم فایل کلید عمومی نباید بیشتر از یک مگابایت باشد.")
            try:
                content = _read_file_content(uploaded)
                content.decode("utf-8")
                key = _load_public_rsa_key(content)
            except (ValueError, IndexError, TypeError, OSError, UnicodeDecodeError):
                raise ValidationError("محتوای فایل، کلید عمومی RSA معتبر و متنی PEM نیست.")
            if key.has_private():
                raise ValidationError("در فیلد کلید عمومی، فایل کلید خصوصی انتخاب شده است.")
        return uploaded

    def clean(self):
        cleaned = super().clean()
        organization = cleaned.get("organization")
        brand = cleaned.get("brand")
        if organization and brand and brand.organization_id != organization.pk:
            self.add_error("brand", "این برند متعلق به سازمان انتخاب‌شده نیست.")
        if cleaned.get("seller_type") and not cleaned.get("national_id"):
            self.add_error("national_id", "ثبت شناسه ملی یا کد ملی فروشنده الزامی است.")
        if cleaned.get("seller_type") == "legal":
            seller_national_id = cleaned.get("national_id") or ""
            seller_economic_code = cleaned.get("economic_code") or ""
            if seller_national_id and (len(seller_national_id) != 11 or not seller_national_id.isascii() or not seller_national_id.isdigit()):
                self.add_error("national_id", "شناسه ملی شخص حقوقی باید دقیقاً ۱۱ رقم لاتین باشد.")
            if seller_economic_code and (len(seller_economic_code) != 11 or not seller_economic_code.isascii() or not seller_economic_code.isdigit()):
                self.add_error("economic_code", "کد اقتصادی شخص حقوقی باید دقیقاً ۱۱ رقم لاتین باشد.")
        if cleaned.get("is_active") and not cleaned.get("seller_type"):
            self.add_error("seller_type", "برای فعال‌سازی پرونده، نوع مؤدی باید از پرونده رسمی مشخص شود.")
        if cleaned.get("is_active") and not cleaned.get("economic_code"):
            self.add_error("economic_code", "برای فعال‌سازی پرونده، کد اقتصادی رسمی باید از پرونده مالیاتی تکمیل شود؛ شناسه ملی جایگزین آن نیست.")
        if cleaned.get("is_active") and not (cleaned.get("private_key_file") or getattr(self.instance, "private_key_file", None)):
            self.add_error("private_key_file", "برای فعال‌سازی پرونده، ابتدا کلید خصوصی معتبر را بارگذاری کنید.")

        private_file = cleaned.get("private_key_file") or getattr(self.instance, "private_key_file", None)
        public_file = cleaned.get("public_key_file") or getattr(self.instance, "public_key_file", None)
        if private_file and getattr(private_file, "name", None) and hasattr(private_file, "storage"):
            try:
                if not private_file.storage.exists(private_file.name):
                    private_file = None
            except (OSError, ValueError):
                private_file = None
        if public_file and getattr(public_file, "name", None) and hasattr(public_file, "storage"):
            try:
                if not public_file.storage.exists(public_file.name):
                    public_file = None
            except (OSError, ValueError):
                public_file = None
        if private_file and public_file:
            try:
                private_key = RSA.import_key(_read_file_content(private_file))
                public_key = _load_public_rsa_key(_read_file_content(public_file))
                if (private_key.n, private_key.e) != (public_key.n, public_key.e):
                    self.add_error("public_key_file", "کلید عمومی با کلید خصوصی این پرونده مطابقت ندارد.")
            except (ValueError, IndexError, TypeError, OSError):
                self.add_error("public_key_file", "امکان بررسی تطابق کلید عمومی و خصوصی وجود ندارد.")
        return cleaned


class TaxProductCodeForm(forms.ModelForm):
    vat_rate = forms.DecimalField(
        max_digits=5, decimal_places=2, min_value=0, max_value=100,
        label="نرخ مالیات بر ارزش افزوده",
    )

    class Meta:
        model = TaxProductCode
        fields = ["product_code", "title", "vat_rate", "is_active"]

    def clean_product_code(self):
        value = (self.cleaned_data.get("product_code") or "").strip().translate(_DIGIT_TRANSLATION)
        if len(value) != 13 or not value.isascii() or not value.isdigit():
            raise ValidationError("شناسه کالا/خدمت باید دقیقاً ۱۳ رقم باشد.")
        return value

class TaxInvoiceForm(forms.ModelForm):
    inty = forms.ChoiceField(
        label="نوع صورتحساب",
        choices=(("1", "نوع اول ـ خریدار با اطلاعات هویتی"), ("2", "نوع دوم ـ بدون درج اطلاعات خریدار"), ("3", "نوع سوم ـ رسید کارتخوان/درگاه پرداخت (ثبت خودکار؛ ارسال دستی ندارد)")),
        initial="1",
        help_text="نوع صورتحساب را مطابق ماهیت معامله و اطلاعات خریدار انتخاب کنید؛ حقوقی بودن خریدار به‌تنهایی ملاک انتخاب الگو نیست.",
    )
    inp = forms.ChoiceField(
        label="الگوی صورتحساب",
        choices=(("1", "فروش کالا و خدمات"),),
        initial="1",
        help_text="در این نسخه فقط الگوی فروش کالا و خدمات به‌صورت عملیاتی پشتیبانی می‌شود.",
    )
    ins = forms.ChoiceField(
        label="موضوع صورتحساب",
        choices=(("1", "اصلی"), ("2", "اصلاحی"), ("4", "برگشت از فروش")),
        initial="1",
        help_text="ابطال صورتحساب تأییدشده از عملیات مستقل «ابطال» در صفحه جزئیات انجام می‌شود.",
    )
    reference_tax_invoice = forms.ModelChoiceField(
        label="صورتحساب مرجع",
        queryset=TaxInvoice.objects.none(),
        required=False,
        help_text="برای صورتحساب اصلاحی یا برگشت از فروش، صورتحساب اصلی تأییدشده را انتخاب کنید.",
    )

    class Meta:
        model = TaxInvoice
        fields = ["invoice", "tax_profile"]

    def __init__(self, *args, invoice_queryset=None, profile_queryset=None, reference_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["invoice"].queryset = invoice_queryset if invoice_queryset is not None else Invoice.objects.none()
        self.fields["tax_profile"].queryset = profile_queryset if profile_queryset is not None else TaxProfile.objects.none()
        self.fields["reference_tax_invoice"].queryset = reference_queryset if reference_queryset is not None else TaxInvoice.objects.none()

    def clean(self):
        cleaned = super().clean()
        invoice = cleaned.get("invoice")
        profile = cleaned.get("tax_profile")
        if invoice and invoice.status in [Invoice.Status.DRAFT, Invoice.Status.VOID]:
            self.add_error("invoice", "فقط فاکتور صادرشده و معتبر را می‌توان به سامانه مودیان ارسال کرد.")
        if invoice and invoice.invoice_type == Invoice.InvoiceType.PURCHASE:
            self.add_error("invoice", "ارسال فاکتور خرید در این نسخه پشتیبانی نمی‌شود.")
        if invoice and (invoice.currency or "").upper() != "IRR":
            self.add_error("invoice", "ارسال فاکتور با ارز غیر از ریال در این نسخه پشتیبانی نمی‌شود؛ تبدیل ارز تعریف نشده است.")
        if invoice and profile and invoice.organization_id != profile.organization_id:
            self.add_error("tax_profile", "پرونده مالیاتی باید متعلق به سازمان فاکتور باشد.")
        if invoice and profile and profile.brand_id and invoice.brand_id != profile.brand_id:
            self.add_error("tax_profile", "برند پرونده مالیاتی باید با برند فاکتور یکسان باشد.")
        if profile and not profile.is_active:
            self.add_error("tax_profile", "پرونده مالیاتی غیرفعال است.")
        if invoice and hasattr(invoice, "tax_record") and not self.instance.pk:
            self.add_error("invoice", "برای این فاکتور قبلاً پرونده مالیاتی ایجاد شده است.")
        if cleaned.get("inty") == "3":
            self.add_error("inty", "صورتحساب نوع سوم، رسید صادرشده از کارتخوان یا درگاه پرداخت است و از این فرم به‌صورت دستی به سامانه ارسال نمی‌شود. برای آن باید اطلاعات پذیرنده/پایانه و تراکنش در مسیر اتصال PSP ثبت شود.")
        subject = cleaned.get("ins")
        reference = cleaned.get("reference_tax_invoice")
        if subject in ("2", "4"):
            if not reference:
                self.add_error("reference_tax_invoice", "برای صورتحساب اصلاحی یا برگشت از فروش، انتخاب صورتحساب مرجع الزامی است.")
            elif reference.status != TaxInvoice.Status.SUCCESS or not reference.tax_id:
                self.add_error("reference_tax_invoice", "صورتحساب مرجع باید در سامانه مؤدیان تأیید شده و شناسه مالیاتی داشته باشد.")
            elif profile and reference.tax_profile_id != profile.pk:
                self.add_error("reference_tax_invoice", "صورتحساب مرجع باید متعلق به همان پرونده مالیاتی فروشنده باشد.")
            elif invoice and reference.invoice_id == invoice.pk:
                self.add_error("reference_tax_invoice", "فاکتور نمی‌تواند مرجع خودش باشد.")
        elif reference:
            self.add_error("reference_tax_invoice", "برای صورتحساب اصلی، انتخاب صورتحساب مرجع مجاز نیست.")
        if cleaned.get("inty") == "2" and subject in ("2", "4"):
            self.add_error("inty", "در این نسخه، اصلاحی و برگشت از فروش فقط با نوع اول پشتیبانی می‌شوند.")
        return cleaned


class TaxInvoiceProtocolForm(forms.Form):
    """Advanced protocol editor: keeps the complete upstream DTO keys editable."""
    header_data = forms.JSONField(label="هدر (JSON)", widget=forms.Textarea(attrs={"rows": 18, "dir": "ltr", "class": "font-mono text-sm"}))
    body_data = forms.JSONField(label="بادی (آرایه JSON)", widget=forms.Textarea(attrs={"rows": 24, "dir": "ltr", "class": "font-mono text-sm"}))
    payments_data = forms.JSONField(label="پرداخت‌ها (آرایه JSON)", required=False, initial=list, widget=forms.Textarea(attrs={"rows": 12, "dir": "ltr", "class": "font-mono text-sm"}))

    def clean_header_data(self):
        value = self.cleaned_data["header_data"]
        if not isinstance(value, dict):
            raise ValidationError("هدر باید یک شیء JSON باشد.")
        if not value:
            raise ValidationError("هدر صورتحساب نمی‌تواند خالی باشد.")
        return value

    def clean_body_data(self):
        value = self.cleaned_data["body_data"]
        if not isinstance(value, list) or not value:
            raise ValidationError("بادی باید آرایه‌ای شامل حداقل یک ردیف باشد.")
        if any(not isinstance(row, dict) for row in value):
            raise ValidationError("هر ردیف بادی باید یک شیء JSON باشد.")
        from decimal import Decimal, InvalidOperation
        for index, row in enumerate(value, 1):
            missing = [key for key in ("sstid", "am", "fee") if row.get(key) in (None, "")]
            if missing:
                raise ValidationError(f"ردیف {index}: فیلدهای الزامی پروتکل کامل نیست: {', '.join(missing)}")
            for key in ("am", "fee", "tsstam"):
                if row.get(key) not in (None, ""):
                    try:
                        Decimal(str(row[key]))
                    except (InvalidOperation, TypeError, ValueError):
                        raise ValidationError(f"ردیف {index}: مقدار فیلد {key} باید عددی باشد.")
        from .utils.dto import create_package
        try:
            create_package(header={}, body=value, payments=[])
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValidationError(f"ساختار یا نوع داده یکی از فیلدهای بادی با DTO سازگار نیست: {exc}")
        return value

    def clean_payments_data(self):
        value = self.cleaned_data.get("payments_data") or []
        if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
            raise ValidationError("پرداخت‌ها باید آرایه‌ای از اشیای JSON باشد.")
        from decimal import Decimal, InvalidOperation
        for index, row in enumerate(value, 1):
            if row.get("pv") not in (None, ""):
                try:
                    Decimal(str(row["pv"]))
                except (InvalidOperation, TypeError, ValueError):
                    raise ValidationError(f"پرداخت {index}: مبلغ pv باید عددی باشد.")
        return value
    def clean(self):
        cleaned = super().clean()
        header = cleaned.get("header_data")
        body = cleaned.get("body_data")
        payments = cleaned.get("payments_data") or []
        if isinstance(header, dict) and isinstance(body, list):
            from .utils.dto import create_package
            try:
                create_package(header=header, body=body, payments=payments)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValidationError(f"داده‌ها با ساختار DTO سازگار نیستند: {exc}")
            required_header = ["inty", "inp", "ins", "tins", "tprdis", "tadis", "tvam", "tbill", "inno"]
            missing = [key for key in required_header if header.get(key) in (None, "")]
            if missing:
                self.add_error("header_data", "فیلدهای پایه هدر کامل نیستند: " + ", ".join(missing))
            inno = str(header.get("inno") or "")
            if inno and (len(inno) != 10 or any(ch not in "0123456789abcdefABCDEF" for ch in inno)):
                self.add_error("header_data", "سریال inno باید دقیقاً ۱۰ نویسه هگزادسیمال باشد.")
            if header.get("ins") in (2, 4) and not header.get("irtaxid"):
                self.add_error("header_data", "برای صورتحساب اصلاحی یا برگشت از فروش، irtaxid الزامی است.")
            for index, row in enumerate(body, 1):
                required = [key for key in ("sstid", "am", "fee", "vra", "vam", "tsstam") if row.get(key) in (None, "")]
                if required:
                    self.add_error("body_data", f"ردیف {index}: فیلدهای پایه ناقص‌اند: {', '.join(required)}")
            for index, row in enumerate(payments, 1):
                required = [key for key in ("pmt", "pdt", "pv") if row.get(key) in (None, "")]
                if required:
                    self.add_error("payments_data", f"پرداخت {index}: فیلدهای pmt، pdt و pv باید تکمیل شوند.")
        return cleaned

