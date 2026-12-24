from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_DOWN
import re

from django.contrib.auth import get_user_model
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from .models import RewardTransaction, RewardVoucher, UserVoucher
from .points import (
    POINTS_PER_KILOGRAM, membership_tier, points_for_weight, points_per_kg_for,
    tier_reached,
)


# Harus sama dengan aturan pesanan grosir di catalog (cart["count"] >= 24).
WHOLESALE_MIN_ITEMS = 24


def format_rupiah(amount):
    """Rp dengan titik ribuan ala Indonesia: format_rupiah(50000) -> "Rp50.000"."""
    return 'Rp' + f'{int(amount):,}'.replace(',', '.')


def pickup_description(weight_kg, pickup_reference, points_per_kg=POINTS_PER_KILOGRAM):
    """Teks riwayat poin untuk Mitra, tanpa referensi internal database."""
    kg = f'{weight_kg:.1f}'
    if kg.endswith('.0'):
        kg = kg[:-2]
    text = f'Setoran limbah terverifikasi · {kg.replace(".", ",")} kg'
    match = re.fullmatch(r'scheduling\.pickupschedule:(\d+)', str(pickup_reference))
    if match:
        text += f' · Pikap #{match.group(1)}'
    if points_per_kg > POINTS_PER_KILOGRAM:
        text += f' · bonus level {points_per_kg} poin/kg'
    return text


class InsufficientPoints(Exception):
    """Raised when a member does not have enough points for a voucher."""


class VoucherUnavailable(Exception):
    """Raised when a member voucher is missing, expired, or already used."""


class TierRequired(VoucherUnavailable):
    """Raised when a voucher is reserved for a higher membership tier."""


def _require_mitra(user):
    try:
        profile = user.userprofile
    except (AttributeError, ObjectDoesNotExist):
        profile = None
    if (
        not getattr(user, 'is_authenticated', False)
        or not profile
        or profile.role != 'mitra'
    ):
        raise PermissionDenied('Fitur Waste & Reward hanya tersedia untuk mitra B2B.')


def get_balance(user):
    return user.reward_transactions.aggregate(total=Sum('points_delta'))['total'] or 0


def get_point_totals(user):
    """Saldo dan total poin kumulatif dalam SATU query agregasi.

    Pengganti memanggil get_balance() lalu get_lifetime_points() (dua query).
    """
    totals = user.reward_transactions.aggregate(
        balance=Sum('points_delta'),
        lifetime=Sum(
            'points_delta',
            filter=Q(kind=RewardTransaction.Kind.PICKUP, points_delta__gt=0),
        ),
    )
    return totals['balance'] or 0, totals['lifetime'] or 0


def get_lifetime_points(user):
    """Total earned pickup points; voucher redemptions do not reduce it."""
    return user.reward_transactions.filter(
        kind=RewardTransaction.Kind.PICKUP,
        points_delta__gt=0,
    ).aggregate(total=Sum('points_delta'))['total'] or 0


def get_points_per_kg_by_user(user_ids):
    """Tarif poin per kilogram untuk banyak Mitra dalam satu query."""
    user_ids = set(user_ids)
    lifetime = dict(
        RewardTransaction.objects.filter(
            user_id__in=user_ids,
            kind=RewardTransaction.Kind.PICKUP,
            points_delta__gt=0,
        ).order_by().values('user_id').annotate(total=Sum('points_delta'))
        .values_list('user_id', 'total')
    )
    return {user_id: points_per_kg_for(lifetime.get(user_id, 0)) for user_id in user_ids}


@transaction.atomic
def award_verified_pickup(user, kilograms, pickup_reference):
    """Award points for a verified pickup; a stable reference makes retries safe."""
    _require_mitra(user)
    try:
        raw_weight = Decimal(str(kilograms))
        weight = raw_weight.quantize(
            Decimal('0.1'),
            rounding=ROUND_DOWN,
        )
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError('Berat limbah harus berupa angka yang valid.') from exc

    if not raw_weight.is_finite() or raw_weight <= 0:
        raise ValueError('Berat limbah harus lebih dari 0 kg.')
    if not pickup_reference:
        raise ValueError('Referensi penjemputan wajib diisi.')

    User = get_user_model()
    User.objects.select_for_update().get(pk=user.pk)

    existing = RewardTransaction.objects.filter(
        source_reference=pickup_reference,
        kind=RewardTransaction.Kind.PICKUP,
    ).first()
    if existing:
        if existing.user_id != user.pk:
            raise ValueError('Referensi penjemputan sudah digunakan mitra lain.')
        return existing

    # Tarif mengikuti level SEBELUM setoran ini; kenaikan level berlaku mulai
    # setoran berikutnya dan poin lama tidak dihitung ulang.
    balance, lifetime_points = get_point_totals(user)
    points_per_kg = points_per_kg_for(lifetime_points)
    points = points_for_weight(weight, points_per_kg)
    return RewardTransaction.objects.create(
        user=user,
        kind=RewardTransaction.Kind.PICKUP,
        points_delta=points,
        balance_after=balance + points,
        weight_kg=weight,
        description=pickup_description(weight, pickup_reference, points_per_kg),
        source_reference=pickup_reference,
    )


@transaction.atomic
def redeem_voucher(user, voucher_id):
    """Spend a member's points and issue a time-limited voucher atomically."""
    _require_mitra(user)
    User = get_user_model()
    User.objects.select_for_update().get(pk=user.pk)

    try:
        voucher = RewardVoucher.objects.select_for_update().get(
            pk=voucher_id,
            is_active=True,
        )
    except RewardVoucher.DoesNotExist as exc:
        raise VoucherUnavailable('Voucher tidak tersedia.') from exc
    if voucher.target == RewardVoucher.Target.CONSUMER:
        raise VoucherUnavailable('Voucher ini khusus untuk Konsumen.')
    balance, lifetime_points = get_point_totals(user)
    if not tier_reached(membership_tier(lifetime_points), voucher.min_tier):
        raise TierRequired(f'Voucher ini terbuka mulai level {voucher.min_tier}.')
    if balance < voucher.points_cost:
        raise InsufficientPoints

    new_balance = balance - voucher.points_cost
    user_voucher = UserVoucher.objects.create(
        user=user,
        voucher=voucher,
        points_spent=voucher.points_cost,
        expires_at=timezone.now() + timedelta(days=voucher.valid_days),
    )
    # Disimpan di objek hasil agar pemanggil (mis. API) tidak perlu query ulang.
    user_voucher.redemption_transaction = RewardTransaction.objects.create(
        user=user,
        kind=RewardTransaction.Kind.REDEMPTION,
        points_delta=-voucher.points_cost,
        balance_after=new_balance,
        description=f'Tukar voucher {voucher.value_label}',
        source_reference=f'redemption:{user_voucher.pk}',
    )
    # Penukaran tidak mengubah total poin kumulatif (dasar level).
    user_voucher.lifetime_points = lifetime_points
    return user_voucher


def _checkout_amount(value, field_name):
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f'{field_name} harus berupa angka yang valid.') from exc

    if not amount.is_finite() or amount < 0:
        raise ValueError(f'{field_name} tidak boleh negatif.')
    return amount


def _label_amount(value_label):
    digits = ''.join(re.findall(r'\d', value_label))
    if not digits:
        raise ValueError('Nilai voucher tidak dapat dibaca.')
    return Decimal(digits)


_NUMBER = re.compile(r'\d+(?:[,.]\d+)?')


def _percentage(value_label):
    match = _NUMBER.search(value_label)
    if not match:
        raise ValueError('Persentase voucher tidak dapat dibaca.')
    percentage = Decimal(match.group().replace(',', '.'))
    if percentage <= 0 or percentage > 100:
        raise ValueError('Persentase voucher harus di antara 1% dan 100%.')
    return percentage


def _percent_of(subtotal, percentage):
    return (subtotal * percentage / Decimal('100')).quantize(
        Decimal('1'), rounding=ROUND_DOWN,
    )


def _goods_discount(value_label, subtotal):
    """Diskon barang dari label: nominal ("Rp 10.000") atau persen ("15%").

    Satu aturan untuk voucher Mitra maupun Konsumen, jadi voucher "Mitra dan
    Konsumen" memberi potongan yang sama ke keduanya.
    """
    label = value_label.strip()
    if '%' in label:
        return _percent_of(subtotal, _percentage(label))
    return min(subtotal, _label_amount(label))


def voucher_value_error(kind, value_label):
    """Pesan kesalahan bila label nilai tidak cocok dengan jenis voucher.

    Dipakai form admin web dan API admin agar voucher yang tidak bisa dihitung
    saat checkout tidak pernah tersimpan. Mengembalikan None bila valid.
    """
    label = (value_label or '').strip()
    try:
        if kind == RewardVoucher.Kind.SHIPPING:
            if '%' in label:
                return 'Voucher gratis ongkir harus berupa nominal, mis. Rp 15.000.'
            _label_amount(label)
        elif kind == RewardVoucher.Kind.WHOLESALE:
            if '%' not in label:
                return 'Voucher grosir B2B harus berupa persen, mis. 10%.'
            _percentage(label)
        elif '%' in label:
            _percentage(label)
        else:
            _label_amount(label)
    except ValueError as error:
        return str(error)
    return None


def voucher_tier_error(target, min_tier):
    """Level hanya dimiliki Mitra, jadi syarat level hanya untuk voucher Mitra."""
    if min_tier != RewardVoucher.MinTier.BRONZE and target != RewardVoucher.Target.MITRA:
        return 'Syarat level hanya bisa dipakai untuk voucher Khusus Mitra.'
    return None


def _require_minimum_subtotal(voucher, subtotal):
    if subtotal < voucher.minimum_subtotal:
        raise VoucherUnavailable(
            f'Minimal belanja {format_rupiah(voucher.minimum_subtotal)} '
            'untuk memakai voucher ini.'
        )


def _voucher_discounts(voucher, subtotal, shipping_cost, wholesale_order):
    if voucher.target == RewardVoucher.Target.CONSUMER:
        raise VoucherUnavailable('Voucher ini khusus untuk Konsumen.')
    # Minimal belanja berlaku sama untuk Mitra dan Konsumen (voucher "Semua").
    _require_minimum_subtotal(voucher, subtotal)
    goods_discount = Decimal('0')
    shipping_discount = Decimal('0')

    if voucher.kind == RewardVoucher.Kind.DISCOUNT:
        goods_discount = _goods_discount(voucher.value_label, subtotal)
    elif voucher.kind == RewardVoucher.Kind.SHIPPING:
        shipping_discount = min(shipping_cost, _label_amount(voucher.value_label))
    elif voucher.kind == RewardVoucher.Kind.WHOLESALE:
        if not wholesale_order:
            raise VoucherUnavailable(
                'Voucher ini hanya berlaku untuk pesanan grosir B2B '
                f'(minimal {WHOLESALE_MIN_ITEMS} produk).'
            )
        goods_discount = _percent_of(subtotal, _percentage(voucher.value_label))
    else:
        raise VoucherUnavailable('Jenis voucher ini belum dapat digunakan saat checkout.')

    return goods_discount, shipping_discount


def _consumer_profile(user):
    try:
        profile = user.userprofile
    except (AttributeError, ObjectDoesNotExist):
        profile = None
    if not getattr(user, 'is_authenticated', False) or not profile or profile.role != 'consumer':
        raise PermissionDenied('Promo voucher ini hanya tersedia untuk Konsumen.')


def _consumer_campaign_quote(voucher, subtotal, shipping_cost):
    if voucher.target not in (RewardVoucher.Target.CONSUMER, RewardVoucher.Target.ALL):
        raise VoucherUnavailable('Voucher ini tidak berlaku untuk Konsumen.')
    if voucher.kind != RewardVoucher.Kind.DISCOUNT:
        raise VoucherUnavailable('Jenis voucher ini belum dapat digunakan Konsumen.')
    _require_minimum_subtotal(voucher, subtotal)
    goods_discount = _goods_discount(voucher.value_label, subtotal)
    return {
        'voucher': voucher,
        'user_voucher': None,
        'goods_discount': goods_discount,
        'shipping_discount': Decimal('0'),
        'subtotal': subtotal,
        'shipping_cost': shipping_cost,
        'total_due': max(Decimal('0'), subtotal - goods_discount + shipping_cost),
        'campaign_voucher': True,
    }


def preview_voucher_at_checkout(
    user,
    voucher_code,
    subtotal,
    shipping_cost=0,
    wholesale_order=False,
):
    """Quote an owned Mitra reward or an eligible Konsumen campaign voucher."""
    voucher_code = str(voucher_code or '').strip().upper()
    if not voucher_code:
        raise VoucherUnavailable('Masukkan kode voucher terlebih dahulu.')
    subtotal = _checkout_amount(subtotal, 'Subtotal')
    shipping_cost = _checkout_amount(shipping_cost, 'Ongkos kirim')

    try:
        role = user.userprofile.role
    except (AttributeError, ObjectDoesNotExist):
        role = None
    if role == 'consumer':
        _consumer_profile(user)
        voucher = RewardVoucher.objects.filter(
            code__iexact=voucher_code,
            is_active=True,
        ).first()
        if voucher is None:
            raise VoucherUnavailable('Voucher tidak ditemukan atau sudah tidak aktif.')
        return _consumer_campaign_quote(voucher, subtotal, shipping_cost)

    _require_mitra(user)
    try:
        user_voucher = UserVoucher.objects.select_related('voucher').get(
            user=user,
            code__iexact=voucher_code,
        )
    except UserVoucher.DoesNotExist as exc:
        raise VoucherUnavailable('Voucher tidak ditemukan untuk akun ini.') from exc

    if user_voucher.used_at is not None:
        raise VoucherUnavailable('Voucher ini sudah pernah digunakan.')
    if user_voucher.expires_at <= timezone.now():
        raise VoucherUnavailable('Masa berlaku voucher sudah habis.')

    goods_discount, shipping_discount = _voucher_discounts(
        user_voucher.voucher, subtotal, shipping_cost, wholesale_order,
    )
    total_due = max(Decimal('0'), subtotal - goods_discount + shipping_cost - shipping_discount)
    return {
        'voucher': user_voucher,
        'user_voucher': user_voucher,
        'goods_discount': goods_discount,
        'shipping_discount': shipping_discount,
        'subtotal': subtotal,
        'shipping_cost': shipping_cost,
        'total_due': total_due,
        'campaign_voucher': False,
    }


@transaction.atomic
def apply_voucher_at_checkout(
    user,
    voucher_code,
    order_reference,
    subtotal,
    shipping_cost=0,
    wholesale_order=False,
):
    """Validate and consume a member voucher while calculating checkout totals.

    Call this inside the checkout's outer transaction together with order creation,
    so an invalid voucher rolls back the order as well.
    """
    order_reference = str(order_reference or '').strip()
    if not order_reference:
        raise ValueError('Referensi pesanan wajib diisi.')
    if len(order_reference) > 80:
        raise ValueError('Referensi pesanan maksimal 80 karakter.')

    subtotal = _checkout_amount(subtotal, 'Subtotal')
    shipping_cost = _checkout_amount(shipping_cost, 'Ongkos kirim')

    try:
        role = user.userprofile.role
    except (AttributeError, ObjectDoesNotExist):
        role = None
    if role == 'consumer':
        _consumer_profile(user)
        voucher = RewardVoucher.objects.select_for_update().filter(
            code__iexact=str(voucher_code or '').strip(), is_active=True,
        ).first()
        if voucher is None:
            raise VoucherUnavailable('Voucher tidak ditemukan atau sudah tidak aktif.')
        if UserVoucher.objects.filter(used_order_reference=order_reference).exists():
            raise VoucherUnavailable('Pesanan ini sudah menggunakan voucher.')
        return _consumer_campaign_quote(voucher, subtotal, shipping_cost)

    _require_mitra(user)
    try:
        user_voucher = UserVoucher.objects.select_for_update().select_related(
            'voucher'
        ).get(user=user, code=voucher_code)
    except UserVoucher.DoesNotExist as exc:
        raise VoucherUnavailable('Voucher tidak ditemukan untuk akun ini.') from exc

    current_time = timezone.now()
    if user_voucher.used_at is not None:
        raise VoucherUnavailable('Voucher ini sudah pernah digunakan.')
    if user_voucher.expires_at <= current_time:
        raise VoucherUnavailable('Masa berlaku voucher sudah habis.')
    if UserVoucher.objects.filter(used_order_reference=order_reference).exists():
        raise VoucherUnavailable('Pesanan ini sudah menggunakan voucher.')

    voucher = user_voucher.voucher
    goods_discount, shipping_discount = _voucher_discounts(
        voucher,
        subtotal,
        shipping_cost,
        wholesale_order,
    )
    total_due = max(
        Decimal('0'),
        subtotal - goods_discount + shipping_cost - shipping_discount,
    )
    user_voucher.used_at = current_time
    user_voucher.used_order_reference = order_reference
    try:
        with transaction.atomic():
            user_voucher.save(update_fields=('used_at', 'used_order_reference'))
    except IntegrityError as exc:
        raise VoucherUnavailable('Pesanan ini sudah menggunakan voucher.') from exc

    return {
        'user_voucher': user_voucher,
        'goods_discount': goods_discount,
        'shipping_discount': shipping_discount,
        'subtotal': subtotal,
        'shipping_cost': shipping_cost,
        'total_due': total_due,
    }
