import re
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


_ANGKA_POLOS = re.compile(r"\d+|\d{1,3}(?:\.\d{3})+")
_VOUCHER_DITUKAR = re.compile(r"(Tukar voucher )(\S+)")
_HARI_INGGRIS = re.compile(r"\s*\bdays?\b", re.IGNORECASE)


@register.filter
def nilai_voucher(value):
    """'20000' -> 'Rp 20.000'. Label yang sudah lengkap ('15%') tidak diubah."""
    label = str(value or "").strip()
    if not _ANGKA_POLOS.fullmatch(label):
        return label
    return f"Rp {rupiah(label.replace('.', ''))}"


@register.filter
def keterangan_poin(value):
    """'Tukar voucher 20000' -> 'Tukar voucher Rp 20.000'."""
    text = str(value or "")
    match = _VOUCHER_DITUKAR.fullmatch(text)
    return match[1] + nilai_voucher(match[2]) if match else text


@register.filter
def lama_kirim(value):
    """Perkiraan kurir dari RajaOngkir: '2 day' -> '2 hari'."""
    return _HARI_INGGRIS.sub(" hari", str(value or "")).strip()
