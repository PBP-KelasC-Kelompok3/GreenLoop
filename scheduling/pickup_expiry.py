"""Rules for automatically cancelling pickup requests whose booked slot elapsed."""
import re
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from .demo_mode import demo_mode_enabled


ACTIVE_STATUSES = ("PENDING", "APPROVED", "SCHEDULED", "IN_PROGRESS")
SLOT_PATTERN = re.compile(r"^\s*(\d{1,2}:\d{2})\s*-\s*(\d{1,2}:\d{2})\s*(?:WIB)?\s*$", re.IGNORECASE)


def pickup_slot_bounds(pickup):
    """Return aware start/end datetimes for a PickupSchedule, or None if malformed."""
    slot = (pickup.pickup_time_slot or "").replace("â€“", "-").replace("–", "-").replace("—", "-")
    match = SLOT_PATTERN.match(slot)
    if not match:
        return None
    try:
        start_time = datetime.strptime(match.group(1), "%H:%M").time()
        end_time = datetime.strptime(match.group(2), "%H:%M").time()
    except ValueError:
        return None
    if end_time <= start_time:
        return None
    tz = timezone.get_current_timezone()
    start = timezone.make_aware(datetime.combine(pickup.pickup_date, start_time), tz)
    end = timezone.make_aware(datetime.combine(pickup.pickup_date, end_time), tz)
    return start, end


def pickup_window_error(pickup, *, now=None, action="memulai"):
    """Return an Indonesian validation message when action is outside its booked slot."""
    if demo_mode_enabled():
        return None
    bounds = pickup_slot_bounds(pickup)
    if bounds is None:
        return "Slot waktu pickup tidak valid. Minta Mitra mengajukan jadwal baru."
    start, end = bounds
    now = timezone.localtime(now or timezone.now())
    slot_label = pickup.pickup_time_slot.replace(" WIB", "")
    if now < start:
        return f"Pickup hanya bisa {action} pada {pickup.pickup_date:%d-%m-%Y}, pukul {slot_label} WIB."
    if now >= end:
        return f"Slot pickup {pickup.pickup_date:%d-%m-%Y} pukul {slot_label} WIB sudah berakhir. Pickup dibatalkan; minta Mitra mengajukan ulang."
    return None


def expire_missed_pickups(*, now=None, mitra=None):
    """Cancel active requests after their exact booked slot and mark courier history cancelled.

    This is an idempotent request-time sweeper used by Mitra, Admin, and Courier
    pages/APIs so expired requests are transitioned as soon as any role refreshes.
    """
    from courier.models import PickupRecord
    from .models import PickupSchedule

    now = timezone.localtime(now or timezone.now())
    candidates = PickupSchedule.objects.filter(
        status__in=ACTIVE_STATUSES,
        pickup_date__lte=timezone.localdate(now),
    )
    if mitra is not None:
        candidates = candidates.filter(mitra=mitra)

    expired_ids = []
    for pickup_id in candidates.values_list("pk", flat=True).iterator():
        with transaction.atomic():
            pickup = (
                PickupSchedule.objects.filter(
                    pk=pickup_id,
                    status__in=ACTIVE_STATUSES,
                )
                .select_related("courier_assignment", "mitra")
                .select_for_update(of=("self",))
                .first()
            )
            if pickup is None:
                continue
            bounds = pickup_slot_bounds(pickup)
            if pickup.pickup_date >= timezone.localdate(now) and (bounds is None or now < bounds[1]):
                continue
            # Selama mode demo, pickup hari ini tetap aktif walau slotnya sudah lewat.
            if demo_mode_enabled() and pickup.pickup_date >= timezone.localdate(now):
                continue

            assignment = getattr(pickup, "courier_assignment", None)
            if assignment is None:
                reason = (
                    "Dibatalkan otomatis karena belum ada kurir yang ditugaskan "
                    "sampai slot penjemputan berakhir. Silakan ajukan ulang dengan "
                    "memilih tanggal dan waktu baru."
                )
            else:
                reason = (
                    f"Dibatalkan otomatis karena pickup belum selesai pada slot "
                    f"{pickup.pickup_date:%d-%m-%Y}, pukul {pickup.pickup_time_slot}. "
                    "Silakan ajukan ulang dengan memilih jadwal baru."
                )
            pickup.status = "CANCELLED"
            pickup.cancellation_reason = reason
            pickup.save(update_fields=["status", "cancellation_reason"])
            PickupRecord.objects.filter(
                pickup_schedule_id=pickup.pk,
                status__in=(PickupRecord.Status.SCHEDULED, PickupRecord.Status.ONGOING),
            ).update(status=PickupRecord.Status.CANCELLED)
            expired_ids.append(pickup.pk)
    return expired_ids
