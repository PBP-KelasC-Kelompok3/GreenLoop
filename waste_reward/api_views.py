import re

from django.core.exceptions import PermissionDenied
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.permissions import IsGreenLoopAdmin, IsMitraUser, can_manage_greenloop
from .api_serializers import (
    AdminRewardVoucherSerializer, RewardTransactionSerializer,
    RewardVoucherSerializer, UserVoucherSerializer,
)
from .models import RewardTransaction, RewardVoucher, UserVoucher
from .points import POINTS_PER_KILOGRAM, membership_progress, membership_tier
from .services import (
    InsufficientPoints, VoucherUnavailable, get_balance, redeem_voucher,
)


TRANSACTIONS_PAGE_SIZE = 20
# Kode buatan UserVoucher.save(): "GLV-" + 12 heksadesimal (data lama 8).
VOUCHER_CODE_PATTERN = re.compile(r'^GLV-[A-Z0-9]{8,12}$')


def _forbidden(detail):
    return Response({'detail': detail}, status=status.HTTP_403_FORBIDDEN)


def _transaction_page(user, page_number=1, kind=''):
    """Satu halaman riwayat poin (terbaru dulu), opsional difilter per jenis."""
    rows = RewardTransaction.objects.filter(user=user)
    if kind:
        rows = rows.filter(kind=kind)
    page = Paginator(rows, TRANSACTIONS_PAGE_SIZE).page(page_number)
    return {
        'count': page.paginator.count,
        'page': page.number,
        'next_page': page.next_page_number() if page.has_next() else None,
        'results': RewardTransactionSerializer(page.object_list, many=True).data,
    }


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsMitraUser])
def reward_dashboard(request):
    balance = get_balance(request.user)
    vouchers = RewardVoucher.objects.filter(is_active=True)
    owned = UserVoucher.objects.filter(user=request.user).select_related('voucher')
    history = _transaction_page(request.user)
    return Response({
        'balance': balance,
        'points_per_kg': POINTS_PER_KILOGRAM,
        'membership_tier': membership_tier(balance),
        'membership': membership_progress(balance),
        'vouchers': RewardVoucherSerializer(
            vouchers, many=True, context={'balance': balance},
        ).data,
        'owned_vouchers': UserVoucherSerializer(owned, many=True).data,
        # Halaman pertama riwayat; halaman berikutnya lewat /api/rewards/transactions/.
        'transactions': history['results'],
        'transactions_count': history['count'],
        'transactions_next_page': history['next_page'],
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsMitraUser])
def reward_transactions(request):
    kind = request.GET.get('kind', '').strip()
    if kind and kind not in RewardTransaction.Kind.values:
        return Response(
            {'detail': 'Jenis riwayat tidak dikenal.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        return Response(
            _transaction_page(request.user, request.GET.get('page', 1), kind),
        )
    except PageNotAnInteger:
        return Response(
            {'detail': 'Nomor halaman harus berupa angka.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except EmptyPage:
        return Response(
            {'detail': 'Halaman riwayat tidak ditemukan.'},
            status=status.HTTP_404_NOT_FOUND,
        )


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsMitraUser])
def redeem_reward_voucher(request, voucher_id):
    # Voucher dicari (dan dikunci) sekali saja di dalam redeem_voucher.
    try:
        owned = redeem_voucher(request.user, voucher_id)
    except InsufficientPoints:
        return Response(
            {'detail': 'Poin kamu belum cukup untuk menukar voucher ini.'},
            status=status.HTTP_409_CONFLICT,
        )
    except VoucherUnavailable as error:
        return Response({'detail': str(error)}, status=status.HTTP_404_NOT_FOUND)
    except PermissionDenied as error:
        return Response({'detail': str(error)}, status=status.HTTP_403_FORBIDDEN)

    # Entri riwayat milik penukaran ini sendiri (bukan "transaksi terbaru user"),
    # dan saldo dari balance_after: tanpa query atau agregasi ulang.
    transaction = owned.redemption_transaction
    balance = transaction.balance_after
    return Response({
        'detail': 'Voucher berhasil ditukar.',
        'balance': balance,
        'membership': membership_progress(balance),
        'voucher': UserVoucherSerializer(owned).data,
        'transaction': RewardTransactionSerializer(transaction).data,
    }, status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsMitraUser])
def check_voucher_code(request):
    """Cek kode voucher milik Mitra sebelum dipakai di checkout (tidak memakainya)."""
    code = request.GET.get('code', '').strip().upper()
    if not VOUCHER_CODE_PATTERN.match(code):
        return Response(
            {'detail': 'Format kode voucher harus GLV- diikuti 8–12 huruf/angka.'},
            status=status.HTTP_400_BAD_REQUEST,
        )
    owned = (
        UserVoucher.objects.filter(user=request.user, code=code)
        .select_related('voucher')
        .first()
    )
    if owned is None:
        return Response(
            {'detail': 'Kode voucher tidak ditemukan di akun kamu.'},
            status=status.HTTP_404_NOT_FOUND,
        )

    if owned.used_at is not None:
        state, message = 'used', 'Voucher ini sudah dipakai.'
    elif owned.expires_at <= timezone.now():
        state, message = 'expired', 'Masa berlaku voucher sudah habis.'
    elif owned.voucher.kind == RewardVoucher.Kind.WHOLESALE:
        state, message = 'active', 'Voucher aktif, khusus pesanan grosir B2B.'
    else:
        state, message = 'active', 'Voucher aktif dan bisa dipakai saat checkout.'
    return Response({
        'status': state,
        'detail': message,
        'voucher': UserVoucherSerializer(owned).data,
    })


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated, IsGreenLoopAdmin])
def admin_reward_vouchers(request):
    if request.method == 'GET':
        rows = RewardVoucher.objects.all()
        serializer = AdminRewardVoucherSerializer(rows, many=True)
        return Response({'results': serializer.data})

    serializer = AdminRewardVoucherSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    voucher = serializer.save()
    return Response(
        AdminRewardVoucherSerializer(voucher).data,
        status=status.HTTP_201_CREATED,
    )


@api_view(['PATCH', 'DELETE'])
@permission_classes([IsAuthenticated, IsGreenLoopAdmin])
def admin_reward_voucher_detail(request, voucher_id):
    voucher = get_object_or_404(RewardVoucher, pk=voucher_id)
    if request.method == 'DELETE':
        voucher.is_active = False
        voucher.save(update_fields=['is_active'])
        return Response({'detail': 'Voucher diarsipkan.'})

    serializer = AdminRewardVoucherSerializer(
        voucher, data=request.data, partial=True,
    )
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
    serializer.save()
    return Response(serializer.data)
