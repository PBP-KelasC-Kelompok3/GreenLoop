"""Batas wajar berat timbangan dibandingkan estimasi Mitra."""
from decimal import Decimal

# Selisih kecil itu biasa, tetapi berat dua kali estimasi hampir pasti salah ketik.
MAX_WEIGHT_RATIO = Decimal("2")


def weight_over_estimate_error(weight, estimated_kg):
    """Pesan error bila berat jauh di atas estimasi; None bila masih wajar."""
    estimate = Decimal(str(estimated_kg))
    limit = (estimate * MAX_WEIGHT_RATIO).quantize(Decimal("0.1"))
    if weight <= limit:
        return None
    from .templatetags.courier_extras import kg

    return (
        f"Berat {kg(weight, 'short')} kg jauh di atas estimasi Mitra ({kg(estimate, 'short')} kg). "
        f"Maksimal {kg(limit, 'short')} kg. Periksa lagi angka timbangannya."
    )
