"""Asumsi dampak lingkungan yang dipakai lintas halaman GreenLoop."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Count, Sum
from django.utils import timezone

from accounts.models import UserProfile
from waste_reward.points import POINTS_PER_KG_BY_TIER, POINTS_PER_KILOGRAM


# Estimasi sementara untuk demo: kg CO2e avoided per kg limbah organik.
CO2E_AVOIDED_KG_PER_KG = Decimal("0.5")

_MONTH_LABELS_ID = (
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
)


def estimate_co2e_avoided(weight_kg):
    weight = Decimal(str(weight_kg or 0))
    return (weight * CO2E_AVOIDED_KG_PER_KG).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )


def _shift_month(first_of_month, delta):
    index = first_of_month.year * 12 + first_of_month.month - 1 + delta
    return date(index // 12, index % 12 + 1, 1)


def _format_id_number(value):
    dec = Decimal(str(value or 0))
    if dec == dec.to_integral_value():
        return f"{int(dec):,}".replace(",", ".")
    rounded = dec.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    if rounded == rounded.to_integral_value():
        return f"{int(rounded):,}".replace(",", ".")
    return f"{rounded:,.1f}".replace(",", "_").replace(".", ",").replace("_", ".")


def build_live_impact_data(today=None, months_window=6):
    """Agregasi data Live Impact nyata dari penjemputan selesai & mitra aktif."""
    from scheduling.models import PickupSchedule

    today = today or timezone.localdate()
    completed = PickupSchedule.objects.filter(
        status="COMPLETED",
        actual_weight__isnull=False,
    )
    summary = completed.aggregate(
        total_waste=Sum("actual_weight"),
        completed_count=Count("id"),
    )
    total_waste_dec = Decimal(str(summary["total_waste"] or 0)).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_UP
    )
    co2e_dec = estimate_co2e_avoided(total_waste_dec)
    partner_count = UserProfile.objects.filter(role="mitra").count()
    completed_pickups = summary["completed_count"] or 0

    end_month = today.replace(day=1)
    start_month = _shift_month(end_month, -(months_window - 1))

    month_totals = {}
    for row in (
        completed.filter(pickup_date__gte=start_month, pickup_date__lte=today)
        .values("pickup_date__year", "pickup_date__month")
        .annotate(total=Sum("actual_weight"))
    ):
        key = (row["pickup_date__year"], row["pickup_date__month"])
        month_totals[key] = Decimal(str(row["total"] or 0))

    monthly = []
    cursor = start_month
    for _ in range(months_window):
        kg_dec = month_totals.get((cursor.year, cursor.month), Decimal("0")).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        kg_value = int(kg_dec) if kg_dec == kg_dec.to_integral_value() else float(kg_dec)
        monthly.append({
            "label": _MONTH_LABELS_ID[cursor.month - 1],
            "year": cursor.year,
            "month": cursor.month,
            "kg": kg_value,
            "kg_display": _format_id_number(kg_dec),
        })
        cursor = _shift_month(cursor, 1)

    max_kg = max((m["kg"] for m in monthly), default=0)
    for item in monthly:
        item["percent"] = round(item["kg"] / max_kg * 100) if max_kg > 0 else 0

    return {
        "total_waste_kg_raw": float(total_waste_dec),
        "carbon_reduction_kg_raw": float(co2e_dec),
        "total_waste_kg": _format_id_number(total_waste_dec),
        "carbon_reduction_kg": _format_id_number(co2e_dec),
        "points_per_kg": POINTS_PER_KILOGRAM,
        "max_points_per_kg": max(POINTS_PER_KG_BY_TIER.values()),
        "partner_count": partner_count,
        "completed_pickups": completed_pickups,
        "monthly": monthly,
        "has_data": total_waste_dec > 0 or partner_count > 0 or completed_pickups > 0,
    }
