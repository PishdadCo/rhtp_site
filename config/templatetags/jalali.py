from django import template
from django.utils import timezone
from config.jalali import gregorian_to_jalali

register = template.Library()

@register.filter(name="jalali_date")
def jalali_date(value, fmt="Y/m/d"):
    if not value:
        return ""
    try:
        if hasattr(value, "date") and not isinstance(value, type(timezone.now().date())):
            value = timezone.localtime(value)
            date_value = value.date()
        else:
            date_value = value
        jy, jm, jd = gregorian_to_jalali(date_value)
        mapping = {
            "Y": f"{jy:04d}", "y": f"{jy % 100:02d}",
            "m": f"{jm:02d}", "n": str(jm),
            "d": f"{jd:02d}", "j": str(jd),
            "H": f"{getattr(value, 'hour', 0):02d}",
            "i": f"{getattr(value, 'minute', 0):02d}",
            "s": f"{getattr(value, 'second', 0):02d}",
        }
        out = ""
        i = 0
        while i < len(fmt):
            ch = fmt[i]
            if ch == "\\" and i + 1 < len(fmt):
                out += fmt[i + 1]; i += 2; continue
            out += mapping.get(ch, ch)
            i += 1
        return out
    except (AttributeError, TypeError, ValueError):
        return value
