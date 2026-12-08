from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from accounts.local_cors import LocalSessionAuthentication
from accounts.permissions import IsGreenLoopAdmin, IsMitraUser, can_manage_greenloop
from .api_serializers import (
    AdminRewardVoucherSerializer, RewardTransactionSerializer,
    RewardVoucherSerializer, UserVoucherSerializer,
)
from .models import RewardTransaction, RewardVoucher, UserVoucher
from .points import POINTS_PER_KILOGRAM, membership_progress
from .services import (
    InsufficientPoints, VoucherUnavailable, get_balance, get_lifetime_points,
    preview_voucher_at_checkout, redeem_voucher,
)


def _forbidden(detail):
    return Response({'detail': detail}, status=status.HTTP_403_FORBIDDEN)


@api_view(['GET'])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated, IsMitraUser])
def reward_dashboard(request):
    balance = get_balance(request.user)
    lifetime_points = get_lifetime_points(request.user)
    membership = membership_progress(lifetime_points)
    vouchers = RewardVoucher.objects.filter(
        is_active=True,
        target__in=(RewardVoucher.Target.MITRA, RewardVoucher.Target.ALL),
    )
    owned = UserVoucher.objects.filter(user=request.user).select_related('voucher')
    transactions = RewardTransaction.objects.filter(user=request.user)[:50]
    return Response({
        'balance': balance,
        'points_per_kg': POINTS_PER_KILOGRAM,
        'lifetime_points': lifetime_points,
        'membership_tier': membership['tier'],
        'membership': membership,
        'vouchers': RewardVoucherSerializer(
            vouchers, many=True, context={'balance': balance},
        ).data,
        'owned_vouchers': UserVoucherSerializer(owned, many=True).data,
        'transactions': RewardTransactionSerializer(transactions, many=True).data,
    })


@api_view(['POST'])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated, IsMitraUser])
def redeem_reward_voucher(request, voucher_id):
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

    balance = get_balance(request.user)
    lifetime_points = get_lifetime_points(request.user)
    transaction = get_object_or_404(
        RewardTransaction,
        user=request.user,
        source_reference=f'redemption:{owned.pk}',
    )
    membership = membership_progress(lifetime_points)
    return Response({
        'detail': 'Voucher berhasil ditukar.',
        'balance': balance,
        'lifetime_points': lifetime_points,
        'membership_tier': membership['tier'],
        'membership': membership,
        'voucher': UserVoucherSerializer(owned).data,
        'transaction': RewardTransactionSerializer(transaction).data,
    }, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated])
def preview_reward_voucher(request):
    try:
        quote = preview_voucher_at_checkout(
            request.user,
            request.data.get('voucher_code'),
            request.data.get('subtotal'),
            request.data.get('shipping_cost', 0),
            wholesale_order=request.data.get('wholesale_order') is True,
        )
    except PermissionDenied as error:
        return _forbidden(str(error))
    except (VoucherUnavailable, ValueError) as error:
        return Response({'detail': str(error)}, status=status.HTTP_400_BAD_REQUEST)

    voucher_object = quote['voucher']
    voucher_title = getattr(getattr(voucher_object, 'voucher', None), 'title', None) or voucher_object.title
    return Response({
        'voucher_title': voucher_title,
        'goods_discount': int(quote['goods_discount']),
        'shipping_discount': int(quote['shipping_discount']),
        'subtotal': int(quote['subtotal']),
        'shipping_cost': int(quote['shipping_cost']),
        'total_due': int(quote['total_due']),
    })


@api_view(['GET', 'POST'])
@authentication_classes([LocalSessionAuthentication])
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
@authentication_classes([LocalSessionAuthentication])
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


@api_view(['GET'])
@authentication_classes([LocalSessionAuthentication])
@permission_classes([IsAuthenticated])
def consumer_checkout_vouchers(request):
    try:
        role = request.user.userprofile.role
    except Exception:
        role = None
    if role != 'consumer':
        return _forbidden('Daftar voucher checkout ini hanya untuk Konsumen.')
    try:
        subtotal = int(request.query_params.get('subtotal', 0) or 0)
    except (TypeError, ValueError):
        return Response({'detail': 'Subtotal harus berupa angka.'}, status=status.HTTP_400_BAD_REQUEST)
    if subtotal < 0:
        return Response({'detail': 'Subtotal tidak boleh negatif.'}, status=status.HTTP_400_BAD_REQUEST)
    vouchers = RewardVoucher.objects.filter(
        is_active=True,
        target__in=(RewardVoucher.Target.CONSUMER, RewardVoucher.Target.ALL),
        kind=RewardVoucher.Kind.DISCOUNT,
    )
    return Response({'results': [{
        'id': voucher.pk,
        'code': voucher.code,
        'title': voucher.title,
        'description': voucher.description,
        'value_label': voucher.value_label,
        'minimum_subtotal': voucher.minimum_subtotal,
        'is_eligible': subtotal >= voucher.minimum_subtotal,
    } for voucher in vouchers]})
