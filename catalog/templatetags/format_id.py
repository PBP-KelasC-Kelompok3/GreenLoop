from decimal import Decimal, InvalidOperation

from django import template
from django.utils import translation
from django.utils.dateformat import format as format_date

register = template.Library()


@register.filter
def rupiah(value):
    """20000 -> '20.000'. Dipakai setelah tulisan Rp."""
    try:
        return f"{Decimal(value):,.0f}".replace(",", ".")
    except (InvalidOperation, TypeError, ValueError):
        return "0"


@register.filter(expects_localtime=True)
def tanggal(value, pattern="d M Y"):
    """Seperti filter date bawaan, tetapi nama hari dan bulannya berbahasa Indonesia."""
    if not value:
        return ""
    with translation.override("id"):
        return format_date(value, pattern)
