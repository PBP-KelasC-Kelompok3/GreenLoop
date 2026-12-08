"""Satu aturan konversi poin dan level Mitra."""
from decimal import Decimal, ROUND_DOWN


POINTS_PER_KILOGRAM = 5
WEIGHT_PRECISION_KG = Decimal("0.1")
MEMBERSHIP_THRESHOLDS = {
    "Bronze": 0,
    "Silver": 1000,
    "Gold": 3000,
    "Platinum": 5000,
}
NEXT_MEMBERSHIP_TIER = {
    "Bronze": "Silver",
    "Silver": "Gold",
    "Gold": "Platinum",
}


def points_for_weight(weight_kg):
    """Hitung poin utuh dengan membulatkan berat dan hasil poin ke bawah."""
    weight = Decimal(str(weight_kg)).quantize(WEIGHT_PRECISION_KG, rounding=ROUND_DOWN)
    return int((weight * POINTS_PER_KILOGRAM).to_integral_value(rounding=ROUND_DOWN))


def membership_tier(total_earned_points):
    """Tentukan level dari total poin yang pernah didapat Mitra."""
    points = max(0, int(total_earned_points or 0))
    if points >= MEMBERSHIP_THRESHOLDS["Platinum"]:
        return "Platinum"
    if points >= MEMBERSHIP_THRESHOLDS["Gold"]:
        return "Gold"
    if points >= MEMBERSHIP_THRESHOLDS["Silver"]:
        return "Silver"
    return "Bronze"


def membership_progress(total_earned_points):
    """Level dan progres dihitung kumulatif agar penukaran tidak menurunkan level."""
    points = max(0, int(total_earned_points or 0))
    tier = membership_tier(points)
    next_tier = NEXT_MEMBERSHIP_TIER.get(tier)
    if next_tier is None:
        threshold = MEMBERSHIP_THRESHOLDS[tier]
        return {
            "tier": tier,
            "next_tier": tier,
            "next_threshold": threshold,
            "points_to_next": 0,
            "progress": 100,
            "is_max_level": True,
        }

    start = MEMBERSHIP_THRESHOLDS[tier]
    threshold = MEMBERSHIP_THRESHOLDS[next_tier]
    progress = round((points - start) / (threshold - start) * 100)
    return {
        "tier": tier,
        "next_tier": next_tier,
        "next_threshold": threshold,
        "points_to_next": max(0, threshold - points),
        "progress": max(0, min(100, progress)),
        "is_max_level": False,
    }
