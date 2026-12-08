"""JSON endpoints used by the courier mobile screens."""
import json

from django.http import JsonResponse
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated

from accounts.local_cors import LocalSessionAuthentication
from accounts.permissions import IsCourierUser
from .forms import CourierPasswordForm, CourierPhotoForm, CourierProfileForm, errors_to_dict
from .models import CourierProfile, WeightLog, points_for
from .recap import PERIODS, apply_filters, parse_filters, period_label, summarize
from .utils import PICKUP_STATUS, get_pickup_history, profile_payload


def _error(errors, status=400):
    return JsonResponse({"ok": False, "errors": errors}, status=status)


def _parse_body(request):
    try:
        value = json.loads(request.body or b"{}")
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        return {}


def _weight_item(log):
    return {
        "id": log.pk,
        "partner_name": log.partner_name,
        "collected_at": log.collected_at.isoformat(),
        "weight_kg": float(log.weight_kg),
        "notes": log.notes,
        "points": points_for(log.weight_kg),
    }


@api_view(["GET"])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated, IsCourierUser])
def recap(request):
    filters = parse_filters(request.query_params, timezone.localdate())
    # Rekap hanya menampilkan timbangan yang dibuat saat pickup kurir selesai.
    queryset = apply_filters(
        WeightLog.objects.filter(
            pickup_schedule__status="COMPLETED",
            pickup_schedule__courier_assignment__courier=request.user,
        ),
        request.user,
        filters,
    )
    summary = summarize(queryset)
    try:
        page = max(1, int(request.query_params.get("page", 1) or 1))
    except (TypeError, ValueError):
        page = 1
    page_size = 8
    count = queryset.count()
    items = list(queryset[(page - 1) * page_size:page * page_size])
    return JsonResponse({
        "ok": True,
        "periods": [{"value": key, "label": label} for key, label in PERIODS],
        "filters": {
            "period": filters["period"], "q": filters["q"],
            "start": filters["start_value"], "end": filters["end_value"],
        },
        "period_label": period_label(filters),
        "summary": {
            "count": summary["count"], "total_kg": float(summary["total"]),
            "points": summary["points"], "average_kg": float(summary["average"]),
        },
        "items": [_weight_item(item) for item in items],
        "pagination": {"page": page, "page_size": page_size, "count": count,
                       "pages": max(1, (count + page_size - 1) // page_size)},
    })


@api_view(["GET"])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated, IsCourierUser])
def history(request):
    valid = {"scheduled", "ongoing", "done", "cancelled"}
    selected = request.query_params.get("filter", "all").lower()
    if selected != "all" and selected not in valid:
        selected = "all"
    selected_date = request.query_params.get("tanggal", "").strip()
    rows = get_pickup_history(request.user)
    counts = {key: 0 for key in PICKUP_STATUS}
    for row in rows:
        counts[row["status"]] += 1
    if selected_date:
        rows = [row for row in rows if row["date"] == selected_date]
    if selected != "all":
        rows = [row for row in rows if row["status"] == selected]
    return JsonResponse({"ok": True, "filter": selected, "tanggal": selected_date,
        "counts": counts, "items": rows})


@api_view(["GET", "PATCH"])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated, IsCourierUser])
def profile(request):
    courier, _ = CourierProfile.objects.get_or_create(user=request.user)
    if request.method == "PATCH":
        form = CourierProfileForm(_parse_body(request), user=request.user)
        if not form.is_valid():
            return _error(errors_to_dict(form))
        courier = form.save()
    data = profile_payload(request.user, courier)
    data["vehicle_type"] = courier.vehicle_type
    data["is_approved"] = courier.is_approved
    from .utils import get_courier_stats
    stats = get_courier_stats(request.user)
    return JsonResponse({"ok": True, "data": data,
        "joined": request.user.date_joined.date().isoformat(),
        "stats": {"pickups_done": stats["pickups_done"],
                  "total_kg": float(stats["total_kg"]), "points": stats["points"]}})


@api_view(["POST"])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated, IsCourierUser])
def profile_photo(request):
    form = CourierPhotoForm(request.data, request.FILES)
    if not form.is_valid():
        return _error(errors_to_dict(form))
    courier, _ = CourierProfile.objects.get_or_create(user=request.user)
    previous = courier.profile_photo
    courier.profile_photo = form.cleaned_data["profile_photo"]
    courier.save(update_fields=["profile_photo"])
    if previous and previous.name != courier.profile_photo.name:
        previous.delete(save=False)
    return JsonResponse({"ok": True, "photo_url": courier.profile_photo.url})


@api_view(["POST"])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated, IsCourierUser])
def password(request):
    form = CourierPasswordForm(request.user, _parse_body(request))
    if not form.is_valid():
        return _error(errors_to_dict(form))
    from django.contrib.auth import update_session_auth_hash
    user = form.save()
    update_session_auth_hash(request._request, user)
    return JsonResponse({"ok": True, "message": "Kata sandi berhasil diganti."})


@api_view(["GET"])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated, IsCourierUser])
def dashboard(request):
    from .dashboard import build_dashboard
    period = request.query_params.get("periode", "")
    return JsonResponse({"ok": True, **build_dashboard(request.user, period)})
