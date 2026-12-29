import json

from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST

from accounts.permissions import can_manage_greenloop
from .dispatch import dispatch_pending_pickups
from .models import CourierProfile


def _admin(request):
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Silakan login sebagai admin.'}, status=401)
    if not can_manage_greenloop(request.user):
        return JsonResponse({'detail': 'Fitur ini hanya tersedia untuk admin.'}, status=403)
    return None


def _payload(profile):
    user = profile.user
    return {
        'id': profile.pk,
        'username': user.username,
        'name': user.get_full_name() or user.username,
        'email': user.email,
        'plate_number': profile.plate_number,
        'vehicle_type': profile.get_vehicle_type_display(),
        'is_approved': profile.is_approved,
        'is_on_duty': profile.is_on_duty,
        'is_active': user.is_active,
    }


@require_GET
def admin_couriers(request):
    denied = _admin(request)
    if denied:
        return denied
    profiles = CourierProfile.objects.select_related('user').order_by('is_approved', 'user__username')
    return JsonResponse({'results': [_payload(profile) for profile in profiles]})


@require_POST
def approve_courier_api(request, courier_id):
    denied = _admin(request)
    if denied:
        return denied
    profile = get_object_or_404(CourierProfile.objects.select_related('user'), pk=courier_id)
    if not profile.is_approved:
        profile.is_approved = True
        profile.save(update_fields=['is_approved'])
        if profile.is_on_duty:
            dispatch_pending_pickups()
    return JsonResponse({'detail': f'Akun kurir {profile.user.username} disetujui.', 'courier': _payload(profile)})


@require_POST
def set_courier_active_api(request, courier_id):
    denied = _admin(request)
    if denied:
        return denied
    profile = get_object_or_404(CourierProfile.objects.select_related('user'), pk=courier_id)
    try:
        payload = json.loads(request.body or '{}')
    except (TypeError, ValueError):
        return JsonResponse({'detail': 'Permintaan status akun tidak valid.'}, status=400)

    active = payload.get('active')
    if not isinstance(active, bool):
        return JsonResponse({'detail': 'Status aktif harus berupa true atau false.'}, status=400)

    user = profile.user
    if not active and profile.is_approved and user.courier_assignments.filter(
        pickup_schedule__status__in=('PENDING', 'APPROVED', 'SCHEDULED', 'IN_PROGRESS')
    ).exists():
        return JsonResponse({
            'detail': f'{user.username} masih memiliki penjemputan aktif. Selesaikan atau batalkan penjemputannya dulu.'
        }, status=409)

    user.is_active = active
    user.save(update_fields=['is_active'])
    if not active:
        profile.is_on_duty = False
        profile.save(update_fields=['is_on_duty'])
        detail = f'Akun kurir {user.username} dinonaktifkan. Riwayatnya tetap tersimpan.'
    else:
        detail = f'Akun kurir {user.username} diaktifkan kembali.'
    return JsonResponse({'detail': detail, 'courier': _payload(profile)})
