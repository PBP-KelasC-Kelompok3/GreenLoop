from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.permissions import can_manage_greenloop
from .api_serializers import (
    AdminRewardVoucherSerializer, RewardTransactionSerializer,
    RewardVoucherSerializer, UserVoucherSerializer,
)
from .models import RewardTransaction, RewardVoucher, UserVoucher
from .points import membership_tier
from .services import (
    InsufficientPoints, VoucherUnavailable, get_balance, redeem_voucher,
)


def _is_mitra(user):
    profile = getattr(user, 'userprofile', None)
    return bool(profile and profile.role == 'mitra')


def _forbidden(detail):
    return Response({'detail': detail}, status=status.HTTP_403_FORBIDDEN)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def reward_dashboard(request):
    if not _is_mitra(request.user):
        return _forbidden('Waste & Reward hanya tersedia untuk akun Mitra.')

    balance = get_balance(request.user)
    vouchers = RewardVoucher.objects.filter(is_active=True)
    owned = UserVoucher.objects.filter(user=request.user).select_related('voucher')
    transactions = RewardTransaction.objects.filter(user=request.user)[:50]
    return Response({
        'balance': balance,
        'points_per_kg': 5,
        'membership_tier': membership_tier(balance),
        'vouchers': RewardVoucherSerializer(
            vouchers, many=True, context={'balance': balance},
        ).data,
        'owned_vouchers': UserVoucherSerializer(owned, many=True).data,
        'transactions': RewardTransactionSerializer(transactions, many=True).data,
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def redeem_reward_voucher(request, voucher_id):
    if not _is_mitra(request.user):
        return _forbidden('Penukaran Waste Points hanya tersedia untuk akun Mitra.')
    voucher = get_object_or_404(RewardVoucher, pk=voucher_id, is_active=True)
    try:
        owned = redeem_voucher(request.user, voucher.pk)
    except InsufficientPoints:
        return Response(
            {'detail': 'Poin kamu belum cukup untuk menukar voucher ini.'},
            status=status.HTTP_409_CONFLICT,
        )
    except VoucherUnavailable as error:
        return Response({'detail': str(error)}, status=status.HTTP_409_CONFLICT)
    except PermissionDenied as error:
        return Response({'detail': str(error)}, status=status.HTTP_403_FORBIDDEN)

    return Response({
        'detail': 'Voucher berhasil ditukar.',
        'balance': get_balance(request.user),
        'voucher': UserVoucherSerializer(owned).data,
    }, status=status.HTTP_201_CREATED)


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def admin_reward_vouchers(request):
    if not can_manage_greenloop(request.user):
        return _forbidden('Fitur ini hanya tersedia untuk admin.')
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
@permission_classes([IsAuthenticated])
def admin_reward_voucher_detail(request, voucher_id):
    if not can_manage_greenloop(request.user):
        return _forbidden('Fitur ini hanya tersedia untuk admin.')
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
