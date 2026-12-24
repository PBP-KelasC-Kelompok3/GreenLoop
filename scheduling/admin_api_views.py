from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST

from accounts.permissions import can_manage_greenloop
from courier.dispatch import dispatch_pickup, dispatch_wait_message
from media_storage.links import absolute_media_url
from scheduling.models import MitraProfile, PickupSchedule


def _admin_pickup_payload(request, pickup):
    mitra_profile = MitraProfile.objects.filter(user_id=pickup.mitra_id).first()
    assignment = getattr(pickup, 'courier_assignment', None)
    address_parts = []
    if mitra_profile is not None:
        address_parts = [
            mitra_profile.address_detail,
            mitra_profile.kelurahan,
            mitra_profile.kecamatan,
            mitra_profile.kota,
            mitra_profile.provinsi,
        ]
    photo_url = None
    if pickup.waste_photo:
        photo_url = absolute_media_url(
            request, reverse('admin_pickup_photo', args=[pickup.pk])
        )
    courier_name = None
    if assignment is not None:
        courier = assignment.courier
        courier_name = courier.get_full_name() or courier.username
    mitra = pickup.mitra
    return {
        'id': pickup.pk,
        'mitra_name': mitra.get_full_name() or mitra.username,
        'mitra_email': mitra.email or '',
        'business_name': (mitra_profile.business_name or '') if mitra_profile else '',
        'address': ', '.join(part.strip() for part in address_parts if part and part.strip()),
        'latitude': mitra_profile.latitude if mitra_profile else None,
        'longitude': mitra_profile.longitude if mitra_profile else None,
        'waste_type': pickup.waste_type,
        'waste_types': pickup.waste_types or [pickup.waste_type],
        'waste_type_label': pickup.get_waste_type_display(),
        'estimated_weight': pickup.estimated_weight,
        'pickup_date': pickup.pickup_date.isoformat(),
        'pickup_time_slot': pickup.pickup_time_slot,
        'armada': pickup.armada,
        'notes': pickup.notes or '',
        'status': pickup.status,
        'status_label': pickup.get_status_display(),
        'cancellation_reason': pickup.cancellation_reason,
        'photo_url': photo_url,
        'courier_name': courier_name,
        'created_at': pickup.created_at.isoformat(),
    }


def _is_admin(request):
    return request.user.is_authenticated and can_manage_greenloop(request.user)


@require_GET
def admin_pickups(request):
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Silakan login sebagai admin.'}, status=401)
    if not _is_admin(request):
        return JsonResponse({'detail': 'Fitur ini hanya tersedia untuk admin.'}, status=403)

    from scheduling.pickup_expiry import expire_missed_pickups
    expire_missed_pickups()

    rows = PickupSchedule.objects.select_related('mitra').prefetch_related(
        'courier_assignment__courier'
    ).order_by('-created_at')
    return JsonResponse({
        'results': [_admin_pickup_payload(request, pickup) for pickup in rows],
    })


@require_POST
def review_pickup(request, pickup_id):
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Silakan login sebagai admin.'}, status=401)
    if not _is_admin(request):
        return JsonResponse({'detail': 'Fitur ini hanya tersedia untuk admin.'}, status=403)

    from scheduling.pickup_expiry import expire_missed_pickups
    expire_missed_pickups()

    action = request.POST.get('action')
    if not action:
        import json
        try:
            action = json.loads(request.body or b'{}').get('action')
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            action = None

    pickup = get_object_or_404(PickupSchedule, pk=pickup_id)
    if pickup.status != 'PENDING':
        return JsonResponse(
            {'detail': 'Pengajuan ini sudah diproses sebelumnya.'},
            status=409,
        )

    if action == 'reject':
        pickup.status = 'REJECTED'
        pickup.save(update_fields=['status'])
        detail = f'Pengajuan PK-{pickup.pk:04d} ditolak.'
    elif action == 'approve':
        # Keep the web workflow: approve first, then let the shared dispatch
        # service select a courier using the existing availability/route rules.
        pickup.status = 'APPROVED'
        pickup.save(update_fields=['status'])
        result = dispatch_pickup(pickup.pk)
        if result.assignment:
            courier = result.assignment.courier
            name = courier.get_full_name() or courier.username
            detail = f'Pengajuan disetujui. Kurir {name} ditugaskan.'
        else:
            detail = (
                'Pengajuan disetujui, tetapi belum ada kurir yang cocok. '
                f'{dispatch_wait_message(result.reason)} Sistem akan mencoba lagi '
                'saat kurir mulai bertugas.'
            )
    else:
        return JsonResponse(
            {'detail': 'Aksi harus berupa approve atau reject.'},
            status=400,
        )

    pickup.refresh_from_db()
    return JsonResponse({
        'detail': detail,
        'pickup': _admin_pickup_payload(request, pickup),
    })
