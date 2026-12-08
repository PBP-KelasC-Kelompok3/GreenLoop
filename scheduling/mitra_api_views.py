from django.http import JsonResponse
from django.db.models import Sum
from django.views.decorators.http import require_GET

from greenloop.impact import estimate_co2e_avoided
from waste_reward.points import membership_progress
from waste_reward.services import get_balance, get_lifetime_points
from scheduling.models import PickupSchedule


ACTIVE_PICKUP_STATUSES = ('PENDING', 'APPROVED', 'SCHEDULED', 'IN_PROGRESS')


def _mitra_role(user):
    if not user.is_authenticated:
        return False
    try:
        profile = user.userprofile
    except AttributeError:
        return False
    return profile.role == 'mitra'


def _pickup_payload(pickup):
    assignment = getattr(pickup, 'courier_assignment', None)
    courier_name = None
    if assignment is not None:
        courier = assignment.courier
        courier_name = courier.get_full_name() or courier.username
    return {
        'id': pickup.pk,
        'waste_type': pickup.waste_type,
        'waste_types': pickup.waste_types or [pickup.waste_type],
        'waste_type_label': pickup.get_waste_type_display(),
        'estimated_weight': pickup.estimated_weight,
        'pickup_date': pickup.pickup_date.isoformat(),
        'pickup_time_slot': pickup.pickup_time_slot,
        'armada': pickup.armada,
        'status': pickup.status,
        'status_label': pickup.get_status_display(),
        'cancellation_reason': pickup.cancellation_reason,
        'courier_name': courier_name,
    }


@require_GET
def mitra_dashboard(request):
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Silakan login terlebih dahulu.'}, status=401)
    if not _mitra_role(request.user):
        return JsonResponse({'detail': 'Dashboard ini hanya tersedia untuk akun Mitra.'}, status=403)

    from .pickup_expiry import expire_missed_pickups
    expire_missed_pickups(mitra=request.user)

    pickups = PickupSchedule.objects.filter(mitra=request.user)
    completed = pickups.filter(status='COMPLETED')
    total_waste = completed.aggregate(total=Sum('actual_weight'))['total'] or 0
    points = int(get_balance(request.user))
    lifetime_points = int(get_lifetime_points(request.user))
    membership = membership_progress(lifetime_points)

    next_pickup = pickups.filter(
        status__in=ACTIVE_PICKUP_STATUSES,
    ).select_related('courier_assignment__courier').order_by('pickup_date', 'created_at').first()

    return JsonResponse({
        'points': points,
        'lifetime_points': lifetime_points,
        'current_tier': membership['tier'],
        'next_tier': membership['next_tier'],
        'target_points': membership['next_threshold'],
        'level_progress_pct': membership['progress'],
        'total_waste_kg': float(total_waste),
        'co2_saved_kg': float(estimate_co2e_avoided(total_waste)),
        'completed_pickups': completed.count(),
        'active_pickup': _pickup_payload(next_pickup) if next_pickup else None,
    })
