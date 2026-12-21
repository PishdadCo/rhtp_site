"""Helpers for stable Moadian protocol serials."""
from django.core.exceptions import ValidationError


def invoice_serial_hex(value):
    """Return the 10-character uppercase hexadecimal `inno` for a numeric serial."""
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ValidationError("سریال صورتحساب باید عدد صحیح معتبر باشد.")
    if number < 0:
        raise ValidationError("سریال صورتحساب نمی‌تواند منفی باشد.")
    result = format(number, "010X")
    if len(result) != 10:
        raise ValidationError("سریال صورتحساب از ظرفیت ۱۰ رقم هگزادسیمال بیشتر است.")
    return result


def validate_company_buyer_identifiers(national_id, economic_code):
    national_id = str(national_id or "").strip()
    economic_code = str(economic_code or "").strip()
    for label, value in (("شناسه ملی خریدار", national_id), ("شماره اقتصادی خریدار", economic_code)):
        if len(value) != 11 or not value.isascii() or not value.isdigit():
            raise ValidationError(f"{label} باید دقیقاً ۱۱ رقم لاتین باشد.")
    return national_id, economic_code
