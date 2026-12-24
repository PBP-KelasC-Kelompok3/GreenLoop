import json

from django.core.exceptions import ValidationError
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods

from media_storage.links import absolute_media_url

from .demo_mode import is_demo_user
from .forms import PickupScheduleForm
from .models import MitraProfile, PickupSchedule
from .schedule_rules import validate_pickup_window


def _pickup_payload(pickup, request=None):
    return {
        'id': pickup.pk,
        'waste_type': pickup.waste_type,
        'waste_types': pickup.waste_types or [pickup.waste_type],
        'waste_type_label': pickup.get_waste_type_display(),
        'estimated_weight': pickup.estimated_weight,
        'actual_weight': float(pickup.actual_weight) if pickup.actual_weight is not None else None,
        'pickup_date': pickup.pickup_date.isoformat(),
        'pickup_time_slot': pickup.pickup_time_slot,
        'armada': pickup.armada,
        'notes': pickup.notes or '',
        'status': pickup.status,
        'status_label': pickup.get_status_display(),
        'cancellation_reason': pickup.cancellation_reason,
        'courier_name': (
            (assignment.courier.get_full_name() or assignment.courier.username)
            if (assignment := getattr(pickup, 'courier_assignment', None))
            else None
        ),
        'certificate_url': pickup.certificate.url if pickup.certificate else None,
        'photo_url': (
            absolute_media_url(request, pickup.waste_photo.url)
            if request is not None and pickup.waste_photo
            else None
        ),
        'created_at': pickup.created_at.isoformat(),
    }


def _requested_waste_types(request, fallback):
    raw = request.POST.get('waste_types')
    if raw is None:
        return [fallback] if fallback else []
    try:
        values = json.loads(raw)
    except (TypeError, ValueError):
        return None
    allowed = {code for code, _label in PickupSchedule.WASTE_TYPE_CHOICES}
    if not isinstance(values, list) or not values:
        return None
    if any(not isinstance(value, str) or value not in allowed for value in values):
        return None
    return list(dict.fromkeys(values))


def _mitra_user(request):
    user = request.user
    if not user.is_authenticated:
        return False
    profile = getattr(user, 'userprofile', None)
    return profile is not None and profile.role == 'mitra'


@require_http_methods(['GET', 'POST'])
def pickups(request):
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Silakan login terlebih dahulu.'}, status=401)
    if not _mitra_user(request):
        return JsonResponse({'detail': 'Fitur ini hanya tersedia untuk akun Mitra.'}, status=403)

    if request.method == 'GET':
        from .pickup_expiry import expire_missed_pickups
        expire_missed_pickups(mitra=request.user)
        rows = PickupSchedule.objects.filter(mitra=request.user).order_by('-pickup_date', '-created_at')
        return JsonResponse({'results': [_pickup_payload(item, request) for item in rows]})

    form = PickupScheduleForm(request.POST, request.FILES, mitra=request.user)
    if not form.is_valid():
        return JsonResponse(
            {
                'detail': 'Periksa kembali data pengajuan penjemputan.',
                'errors': form.errors.get_json_data(),
            },
            status=400,
        )

    location = MitraProfile.objects.filter(user=request.user).first()
    if location is None or location.latitude is None or location.longitude is None:
        return JsonResponse(
            {'detail': 'Lengkapi titik lokasi usaha di Profil Mitra sebelum mengajukan pickup.'},
            status=400,
        )
    from courier.maps import in_depok
    if not in_depok(location.latitude, location.longitude):
        return JsonResponse(
            {'detail': 'Titik lokasi usaha harus berada di dalam Kota Depok.'},
            status=400,
        )

    waste_types = _requested_waste_types(request, form.cleaned_data['waste_type'])
    if waste_types is None or not waste_types:
        return JsonResponse({'detail': 'Pilih setidaknya satu jenis limbah yang valid.'}, status=400)

    pickup = form.save(commit=False)
    pickup.waste_types = waste_types
    pickup.waste_type = waste_types[0]
    pickup.mitra = request.user
    pickup.status = 'PENDING'
    pickup.save()
    return JsonResponse(
        {
            'detail': 'Pengajuan penjemputan berhasil dikirim.',
            'pickup': _pickup_payload(pickup, request),
        },
        status=201,
    )

@require_http_methods(['POST'])
def reschedule_pickup(request, pickup_id):
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Silakan login terlebih dahulu.'}, status=401)
    if not _mitra_user(request):
        return JsonResponse({'detail': 'Fitur ini hanya tersedia untuk akun Mitra.'}, status=403)

    from .pickup_expiry import expire_missed_pickups
    expire_missed_pickups(mitra=request.user)
    pickup = get_object_or_404(PickupSchedule, pk=pickup_id, mitra=request.user)
    assignment = getattr(pickup, 'courier_assignment', None)
    if pickup.status not in ('PENDING', 'APPROVED') or assignment is not None:
        return JsonResponse(
            {'detail': 'Pengajuan tidak dapat diubah setelah kurir ditugaskan atau penjemputan dimulai.'},
            status=409,
        )

    post_data = request.POST.copy()
    post_data.setdefault('notes', pickup.notes or '')
    form = PickupScheduleForm(post_data, request.FILES, instance=pickup, mitra=request.user)
    if not form.is_valid():
        return JsonResponse(
            {
                'detail': 'Periksa kembali perubahan pengajuan.',
                'errors': form.errors.get_json_data(),
            },
            status=400,
        )

    try:
        validate_pickup_window(
            form.cleaned_data['pickup_date'],
            form.cleaned_data['pickup_time_slot'],
            demo=is_demo_user(request.user),
        )
    except ValidationError as error:
        return JsonResponse({'detail': error.messages[0]}, status=400)

    if 'waste_types' in request.POST:
        waste_types = _requested_waste_types(request, form.cleaned_data['waste_type'])
        if waste_types is None or not waste_types:
            return JsonResponse({'detail': 'Pilih setidaknya satu jenis limbah yang valid.'}, status=400)
    elif 'waste_type' in request.POST:
        waste_types = [form.cleaned_data['waste_type']]
    else:
        waste_types = pickup.waste_types or [pickup.waste_type]

    pickup = form.save(commit=False)
    pickup.waste_types = waste_types
    pickup.waste_type = waste_types[0]
    pickup.save()
    return JsonResponse({
        'detail': 'Detail penjemputan berhasil diperbarui.',
        'pickup': _pickup_payload(pickup, request),
    })
@require_http_methods(['GET'])
def download_certificate(request):
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Silakan login terlebih dahulu.'}, status=401)
    if not _mitra_user(request):
        return JsonResponse({'detail': 'Sertifikat hanya tersedia untuk akun Mitra.'}, status=403)

    completed_count = PickupSchedule.objects.filter(
        mitra=request.user, status='COMPLETED',
    ).count()
    if completed_count < 10:
        return JsonResponse(
            {'detail': 'Sertifikat tersedia setelah 10 penjemputan selesai.'},
            status=403,
        )

    pickup = PickupSchedule.objects.filter(
        mitra=request.user, status='COMPLETED',
    ).exclude(certificate='').order_by('-created_at').first()
    if pickup is None:
        return JsonResponse(
            {'detail': 'File sertifikat belum tersedia. Hubungi admin GreenLoop.'},
            status=404,
        )

    return FileResponse(
        pickup.certificate.open('rb'),
        as_attachment=True,
        filename='Sertifikat_GreenLoop_Mitra.png',
        content_type='image/png',
    )

@require_http_methods(['POST'])
def cancel_pickup(request, pickup_id):
    if not request.user.is_authenticated:
        return JsonResponse({'detail': 'Silakan login terlebih dahulu.'}, status=401)
    if not _mitra_user(request):
        return JsonResponse({'detail': 'Fitur ini hanya tersedia untuk akun Mitra.'}, status=403)

    from .pickup_expiry import expire_missed_pickups
    expire_missed_pickups(mitra=request.user)
    pickup = get_object_or_404(PickupSchedule, pk=pickup_id, mitra=request.user)
    assignment = getattr(pickup, 'courier_assignment', None)
    if pickup.status not in ('PENDING', 'APPROVED') or assignment is not None:
        return JsonResponse(
            {'detail': 'Pengajuan tidak dapat dibatalkan setelah kurir ditugaskan atau penjemputan dimulai.'},
            status=409,
        )

    pickup.status = 'CANCELLED'
    pickup.cancellation_reason = 'Dibatalkan oleh Mitra.'
    pickup.save(update_fields=['status', 'cancellation_reason'])
    return JsonResponse({
        'detail': 'Pengajuan penjemputan berhasil dibatalkan.',
        'pickup': _pickup_payload(pickup, request),
    })
