"""View halaman Rute Hari Ini: tampilan, mulai perjalanan, selesai pikap, dan status bertugas."""
import math
import re
from decimal import Decimal

from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from accounts.decorator import role_required

from .maps import (
    DEPOK_BOUNDS,
    STATUS_DONE,
    STATUS_ON_THE_WAY,
    build_navigation,
    describe_step,
    format_distance,
    format_duration,
    haversine_m,
    in_service_area,
    service_boundary,
)
from .models import CourierAssignment, POINTS_PER_KG, CourierProfile, PickupRecord, WeightLog, points_for
from .dispatch import dispatch_pending_pickups, take_demo_pickup
from media_storage.links import absolute_media_url
from scheduling.demo_mode import demo_mode_enabled
from scheduling.models import PickupSchedule
from scheduling.pickup_expiry import expire_missed_pickups, pickup_window_error
from .route_plan import build_live_plan
from .route_state import (
    format_day_date,
    get_today_stops,
)
from .weather import current_weather
from .weight_rules import weight_over_estimate_error

# Status tampilan di daftar -> teks
UI_LABELS = {
    "done": "Selesai",
    "active": "Menuju",
    "next": "Berikutnya",
    "scheduled": "Terjadwal",
}

WEIGHT_PATTERN = re.compile(r"^\d{1,4}([.,]\d)?$")  # maksimal satu angka desimal
WEIGHT_HELP = "Masukkan berat dalam kg dengan maksimal satu angka desimal, contoh 58,6."
ARRIVAL_RADIUS_M = 100


def kg_text(value):
    """Decimal('36.4') -> '36,4'."""
    return f"{value:.1f}".replace(".", ",")


def ui_statuses(order):
    """Status tampilan tiap titik: Selesai, Menuju, Berikutnya (satu saja), sisanya Terjadwal."""
    result, next_given = {}, False
    for stop in order:
        if stop.status == STATUS_DONE:
            result[stop.pk] = "done"
        elif stop.status == STATUS_ON_THE_WAY:
            result[stop.pk] = "active"
        elif not next_given:
            result[stop.pk] = "next"
            next_given = True
        else:
            result[stop.pk] = "scheduled"
    return result


def step_icon(step):
    """Nama ikon Lucide untuk satu langkah petunjuk arah."""
    kind, modifier = step.get("type", ""), step.get("modifier", "")
    if kind == "arrive":
        return "map-pin"
    if kind in ("roundabout", "rotary", "roundabout turn", "exit roundabout", "exit rotary") or modifier == "uturn":
        return "rotate-cw"
    if "left" in modifier:
        return "arrow-left"
    if "right" in modifier:
        return "arrow-right"
    return "arrow-up"


def build_directions(route, leg_index):
    """Daftar petunjuk belok satu per satu menuju tujuan saat ini (seperti daftar langkah di Google Maps).

    Tiap langkah berisi kalimat belokan dan jarak yang ditempuh sampai belokan berikutnya.
    """
    if not route or leg_index is None or leg_index >= len(route["legs"]):
        return []

    steps = route["legs"][leg_index]["steps"]
    return [
        {
            "text": describe_step(step),
            "distance": format_distance(step["distance"]) if step["distance"] > 0 else "",
            "icon": step_icon(step),
        }
        for step in steps
    ]


def read_origin(request):
    """Posisi kurir dari parameter lat dan lng. Hasil: ((lat, lng) atau None, catatan atau None)."""
    source = request.POST if request.method == "POST" else request.GET
    try:
        lat, lng = float(source.get("lat")), float(source.get("lng"))
    except (TypeError, ValueError):
        return None, None
    if not (math.isfinite(lat) and math.isfinite(lng)):
        return None, None
    if not in_service_area(lat, lng):
        return None, "Lokasi kurir harus berada di Kota Depok untuk menampilkan rute."
    return (lat, lng), None


def weather_coordinates(request):
    """Read valid GPS coordinates for weather, even outside the route service area."""
    try:
        latitude = float(request.GET.get("lat"))
        longitude = float(request.GET.get("lng"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(latitude) and math.isfinite(longitude)):
        return None
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    return latitude, longitude


def build_route_payload(request):
    """Satu sumber data untuk halaman penuh dan jawaban AJAX (dibaca route.js)."""
    today = timezone.localdate()
    stops = today_stops(request)
    origin, location_note = read_origin(request)

    plan = build_live_plan(stops, origin=origin, optimize=True)
    order, route = plan["order"], plan["route"]
    target_index, leg_index = plan["target_index"], plan["leg_index"]
    target = order[target_index] if target_index is not None else None
    statuses = ui_statuses(order)

    route_info = None
    if route:
        estimate = route["source"] == "estimate"
        chips = [{"text": "Perkiraan" if estimate else "OSRM", "tone": "amber" if estimate else "blue"}]
        if origin:
            chips.append({"text": "Dari posisimu", "tone": "green"})
        if plan["saving_percent"]:
            chips.append({"text": f"Hemat jarak ≈{plan['saving_percent']}%", "tone": "green"})
        route_info = {
            "label": "Rute perkiraan" if estimate else "Rute optimal",
            "summary": f"{format_distance(route['distance'])} · ±{format_duration(route['duration'])}",
            "chips": chips,
            "geometry": route["geometry"],
            "dashed": estimate,
        }

    return {
        "dateDisplay": format_day_date(today),
        "courier": {
            "isOnDuty": bool(getattr(request.user, "courierprofile", None) and request.user.courierprofile.is_on_duty),
            "isApproved": bool(getattr(request.user, "courierprofile", None) and request.user.courierprofile.is_approved),
            "plateNumber": getattr(getattr(request.user, "courierprofile", None), "plate_number", ""),
            "vehicleType": getattr(getattr(request.user, "courierprofile", None), "get_vehicle_type_display", lambda: "")(),
        },
        "total": len(order),
        "completed": sum(1 for stop in order if statuses[stop.pk] == "done"),
        "origin": {"lat": origin[0], "lng": origin[1]} if origin else None,
        "locationNote": location_note,
        "bounds": DEPOK_BOUNDS,
        "boundary": service_boundary(),
        "demoMode": demo_mode_enabled(),
        "stops": [
            {
                "id": s.pk,
                "order": i,
                "code": s.code,
                "name": s.name,
                "address": s.address,
                "slot": f"{s.day_label} · {s.slot_text}" if s.day_label else s.slot_text,
                "estKg": s.est_kg,
                "vehicle": s.vehicle,
                "lat": s.latitude,
                "lng": s.longitude,
                "status": statuses[s.pk],
                "isDemo": s.is_demo,
                "statusLabel": UI_LABELS[statuses[s.pk]],
                "photoNote": s.photo_note,
                "photoUrl": absolute_media_url(request, s.photo_url) if s.photo_url else "",
                "actualKg": kg_text(s.actual_kg) if s.actual_kg is not None else None,
                "points": points_for(s.actual_kg, s.points) if s.actual_kg is not None else None,
                "pointsPerKg": s.points_per_kg,
            }
            for i, s in enumerate(order, start=1)
        ],
        "statusLabels": UI_LABELS,
        "targetId": target.pk if target else None,
        "route": route_info,
        "navigation": build_navigation(route, leg_index, target.name) if target and leg_index is not None else None,
        "directions": build_directions(route, leg_index),
        "targetName": target.name if target else None,
        "notice": plan["notice"],
        "weather": current_weather(*(weather_coordinates(request) or ())),
        "pointsPerKg": POINTS_PER_KG,
        "dataUrl": reverse("courier_api:route_data"),
        "startUrl": reverse("courier_api:start_pickup", args=[0]).replace("/0/", "/{id}/"),
        "finishUrl": reverse("courier_api:finish_pickup", args=[0]).replace("/0/", "/{id}/"),
        "dutyUrl": reverse("courier_api:toggle_duty"),
        "demoTakeUrl": reverse("courier_api:demo_take_pickup"),
    }


def _error(message, field="__all__", status=400):
    return JsonResponse({"ok": False, "errors": {field: [message]}}, status=status)


def today_stops(request):
    """Titik hari ini untuk kurir yang login; estimasi beratnya mengikuti armada di profilnya."""
    profile, _ = CourierProfile.objects.get_or_create(user=request.user)
    return get_today_stops(request.user, timezone.localdate(), vehicle=profile.get_vehicle_type_display())


def _find_stop(request, pk):
    stop = next((s for s in today_stops(request) if s.pk == pk), None)
    if stop is None:
        raise Http404("Titik jemput tidak ditemukan.")
    return stop


@role_required(['courier'])
def show_route_today(request):
    profile, _ = CourierProfile.objects.get_or_create(user=request.user)
    payload = build_route_payload(request)
    return render(request, "courier/route_today.html", {
        "route": payload,
        "profile": profile,
    })


@role_required(['courier'])
@require_GET
def route_data(request):
    """Rute terbaru dari posisi kurir (AJAX, dipanggil route.js saat lokasi berubah)."""
    return JsonResponse({"ok": True, "plan": build_route_payload(request)})


def _date_allowed(pickup):
    """Pickup dijalankan pada tanggalnya; mode demo boleh menjalankan tanggal berikutnya lebih awal."""
    today = timezone.localdate()
    return pickup.pickup_date == today or (demo_mode_enabled() and pickup.pickup_date > today)


def _record_pickup(request, stop, today, status, **extra):
    """Simpan satu baris riwayat untuk setiap jadwal pickup."""
    PickupRecord.objects.update_or_create(
        pickup_schedule_id=stop.pk,
        defaults=dict(
            courier=request.user,
            date=today,
            code=stop.code,
            slot=stop.slot_text,
            partner_name=stop.name,
            area=stop.address[:200],
            est_kg=stop.est_kg,
            vehicle=stop.vehicle,
            status=status,
            **extra,
        ),
    )


@role_required(['courier'])
@require_POST
def start_pickup(request, pk):
    """Mulai perjalanan ke satu titik. Hanya satu titik yang boleh berstatus menuju."""
    expire_missed_pickups()
    pickup = PickupSchedule.objects.filter(
        pk=pk, courier_assignment__courier=request.user,
    ).first()
    if pickup is None:
        return _error("Pickup ini bukan tugas Anda.", status=404)
    if pickup.status == "CANCELLED":
        return _error(pickup.cancellation_reason or "Pickup ini sudah dibatalkan. Minta Mitra mengajukan ulang.", status=409)
    if pickup.status not in ("SCHEDULED", "IN_PROGRESS"):
        return _error("Pickup ini tidak berstatus aktif.", status=409)
    if not _date_allowed(pickup):
        return _error("Pickup hanya bisa dimulai pada tanggal yang sudah dipilih Mitra.", status=409)
    window_error = pickup_window_error(pickup, action="dimulai")
    if window_error:
        return _error(window_error, status=409)

    stop = _find_stop(request, pk)
    if stop.status == STATUS_DONE:
        return _error("Titik ini sudah selesai.")

    today = timezone.localdate()
    with transaction.atomic():
        for other in today_stops(request):
            if other.pk != stop.pk and other.status == STATUS_ON_THE_WAY:
                PickupSchedule.objects.filter(
                    pk=other.pk,
                    courier_assignment__courier=request.user,
                ).update(status="SCHEDULED")
                PickupRecord.objects.filter(
                    courier=request.user, pickup_schedule_id=other.pk,
                    status=PickupRecord.Status.ONGOING,
                ).update(status=PickupRecord.Status.SCHEDULED)
        pickup.status = "IN_PROGRESS"
        pickup.save(update_fields=["status"])
        _record_pickup(request, stop, today, PickupRecord.Status.ONGOING)

    return JsonResponse({
        "ok": True,
        "message": f"Perjalanan ke {stop.name} dimulai.",
        "plan": build_route_payload(request),
    })


@role_required(['courier'])
@require_POST
def finish_pickup(request, pk):
    """Selesaikan pikap: simpan berat sebagai catatan timbangan (WeightLog)."""
    expire_missed_pickups()
    pickup = PickupSchedule.objects.filter(
        pk=pk, courier_assignment__courier=request.user,
    ).first()
    if pickup is None:
        return _error("Pickup ini bukan tugas Anda.", status=404)
    if pickup.status == "CANCELLED":
        return _error(pickup.cancellation_reason or "Pickup ini sudah dibatalkan. Minta Mitra mengajukan ulang.", status=409)
    if pickup.status not in ("SCHEDULED", "IN_PROGRESS"):
        return _error("Pickup ini tidak berstatus aktif.", status=409)
    if not _date_allowed(pickup):
        return _error("Pickup hanya bisa diselesaikan pada tanggal yang sudah dipilih Mitra.", status=409)
    window_error = pickup_window_error(pickup, action="diselesaikan")
    if window_error:
        return _error(window_error, status=409)

    stop = _find_stop(request, pk)
    if stop.status == STATUS_DONE:
        return _error("Titik ini sudah selesai.")
    if stop.status != STATUS_ON_THE_WAY:
        return _error("Mulai perjalanan terlebih dahulu sebelum menyelesaikan pikap.")

    if not stop.is_demo:
        origin, _ = read_origin(request)
        if origin is None:
            return _error("Aktifkan izin lokasi dan coba lagi saat berada di lokasi mitra.")
        distance = haversine_m(origin, (stop.latitude, stop.longitude))
        if distance > ARRIVAL_RADIUS_M:
            return _error(
                f"Kamu masih sekitar {int(round(distance))} m dari mitra. Pikap hanya bisa diselesaikan dalam radius {ARRIVAL_RADIUS_M} m."
            )

    raw = (request.POST.get("weight_kg") or "").strip()
    if not WEIGHT_PATTERN.match(raw):
        return _error(WEIGHT_HELP, "weight_kg")
    weight = Decimal(raw.replace(",", "."))
    if not Decimal("0.1") <= weight <= Decimal("5000"):
        return _error("Berat harus antara 0,1 dan 5.000 kg.", "weight_kg")
    estimate_error = weight_over_estimate_error(weight, pickup.estimated_weight)
    if estimate_error:
        return _error(estimate_error, "weight_kg")

    today = timezone.localdate()
    with transaction.atomic():
        from waste_reward.services import award_verified_pickup
        reward_transaction = award_verified_pickup(
            pickup.mitra, weight, f"scheduling.pickupschedule:{pickup.pk}",
        )
        pickup.actual_weight = weight
        pickup.points = reward_transaction.points_delta
        pickup.status = "COMPLETED"
        update_fields = ["actual_weight", "points", "status"]
        completed_count = PickupSchedule.objects.filter(
            mitra=pickup.mitra, status="COMPLETED",
        ).exclude(pk=pickup.pk).count() + 1
        if completed_count >= 10:
            pickup.certificate = "certificates/Certificate.png"
            update_fields.append("certificate")
        pickup.save(update_fields=update_fields)
        WeightLog.objects.update_or_create(
            pickup_schedule=pickup,
            defaults=dict(
                courier=request.user,
                partner_name=stop.name,
                collected_at=today,
                weight_kg=weight,
                notes=f"Pikap {stop.code}",
            ),
        )
        # Masuk juga ke Riwayat Pikap dengan status Selesai
        _record_pickup(request, stop, today, PickupRecord.Status.DONE,
                       actual_kg=weight, finished_at=timezone.now())

    return JsonResponse({
        "ok": True,
        "message": f"{stop.name} selesai: {kg_text(weight)} kg · +{reward_transaction.points_delta} Waste Points",
        "plan": build_route_payload(request),
    })


@role_required(['courier'])
@require_POST
def demo_take_pickup(request):
    """Mode demo: ambil satu pickup yang sudah disetujui admin, walau ditugaskan ke kurir lain."""
    if not demo_mode_enabled():
        return _error("Fitur ini hanya tersedia di mode demo.", status=403)
    profile, _ = CourierProfile.objects.get_or_create(user=request.user)
    if not profile.is_approved:
        return _error("Akun kurir ini belum disetujui admin.", status=403)
    expire_missed_pickups()
    with transaction.atomic():
        pickup = take_demo_pickup(request.user)
        if pickup is not None and not profile.is_on_duty:
            # Tugas kurir yang tidak bertugas otomatis dialihkan ke kurir lain.
            profile.is_on_duty = True
            profile.save(update_fields=["is_on_duty"])
    if pickup is None:
        return _error(
            "Belum ada penjemputan yang bisa diambil. Ajukan dari akun Mitra, lalu setujui dari akun Admin.",
            status=404,
        )
    return JsonResponse({
        "ok": True,
        "message": f"PK-{pickup.pk:04d} sekarang ada di rutemu.",
        "plan": build_route_payload(request),
    })


@role_required(['courier'])
@require_POST
def toggle_duty(request):
    """Ubah status Sedang Bertugas / Tidak Bertugas (AJAX)."""
    profile, _ = CourierProfile.objects.get_or_create(user=request.user)

    # Status dikirim eksplisit ("true"/"false"), bukan dibalik, agar aman saat klik ganda.
    raw_on_duty = request.POST.get("on_duty", "").lower()
    if raw_on_duty not in {"true", "false"}:
        return _error("Status bertugas tidak valid.", field="on_duty")
    on_duty = raw_on_duty == "true"
    if not on_duty and PickupSchedule.objects.filter(
        courier_assignment__courier=request.user,
        status__in=("SCHEDULED", "IN_PROGRESS"),
        pickup_date__lte=timezone.localdate(),
    ).exists():
        return _error("Selesaikan dulu tugas hari ini sebelum berhenti bertugas.", status=409)

    profile.is_on_duty = on_duty
    profile.save(update_fields=["is_on_duty"])

    # Setelah status berubah ke tidak bertugas, jadwal yang belum dimulai
    # juga dicoba dialihkan ke kurir lain yang aktif dan sedang bertugas.
    dispatched = dispatch_pending_pickups()

    return JsonResponse({
        "ok": True,
        "is_on_duty": profile.is_on_duty,
        "label": "Sedang Bertugas" if profile.is_on_duty else "Tidak Bertugas",
        "dispatchedCount": sum(result.assignment is not None for result in dispatched),
    })
