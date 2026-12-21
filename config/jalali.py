"""Jalali/Gregorian conversion helpers used by RHTP Core UI.

Database values remain Gregorian; only the presentation/input layer is Jalali.
The 33-year cycle conversion is kept consistent with the existing finance service.
"""
from datetime import date, timedelta
import re


def gregorian_to_jalali(value):
    if isinstance(value, str):
        value = date.fromisoformat(value[:10])
    gy, gm, gd = value.year, value.month, value.day
    g_days = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gy2, gm2, gd2 = gy - 1600, gm - 1, gd - 1
    gdn = 365 * gy2 + (gy2 + 3)//4 - (gy2 + 99)//100 + (gy2 + 399)//400
    gdn += sum(g_days[:gm2])
    leap = gy % 4 == 0 and (gy % 100 != 0 or gy % 400 == 0)
    if gm2 > 1 and leap:
        gdn += 1
    gdn += gd2
    jdn = gdn - 79
    cycles, jdn = divmod(jdn, 12053)
    jy = 979 + 33 * cycles + 4 * (jdn // 1461)
    jdn %= 1461
    if jdn >= 366:
        jy += (jdn - 1) // 365
        jdn = (jdn - 1) % 365
    if jdn < 186:
        jm, jd = 1 + jdn // 31, 1 + jdn % 31
    else:
        jm, jd = 7 + (jdn - 186)//30, 1 + (jdn - 186)%30
    return jy, jm, jd


def jalali_to_gregorian(year, month, day):
    year, month, day = int(year), int(month), int(day)
    if not 1 <= month <= 12:
        raise ValueError("ماه شمسی نامعتبر است")
    month_days = 31 if month <= 6 else 30 if month <= 11 else 30
    if month == 12:
        month_days = 30
    if not 1 <= day <= month_days:
        raise ValueError("روز شمسی نامعتبر است")
    # Convert the Jalali date to the same absolute day number used above.
    jdn = 365 * (year - 979) + ((year - 979)//33)*8 + (((year - 979)%33 + 3)//4)
    jdn += (month - 1) * 31 if month <= 7 else 186 + (month - 7) * 30
    jdn += day - 1
    result = date(1600, 1, 1) + timedelta(days=jdn + 79)
    if gregorian_to_jalali(result) != (year, month, day):
        raise ValueError("تاریخ شمسی نامعتبر است")
    return result


def parse_jalali_date(value):
    if not value:
        return value
    value = str(value).strip().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    match = re.fullmatch(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})", value)
    if not match:
        return value
    try:
        return jalali_to_gregorian(*map(int, match.groups())).isoformat()
    except (ValueError, OverflowError):
        return value
