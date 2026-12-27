from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ObjectDoesNotExist, PermissionDenied
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.timezone import localtime, now
from django.views.decorators.http import require_POST, require_http_methods

from accounts.permissions import can_manage_greenloop
from catalog.templatetags.format_id import nilai_voucher, tanggal
from .points import (
    POINTS_PER_KG_BY_TIER, membership_progress, tier_benefits, tier_reached,
)

from .forms import RewardVoucherForm
from .models import RewardTransaction, RewardVoucher, UserVoucher
from .services import (
    InsufficientPoints,
    VoucherUnavailable,
    get_point_totals,
    redeem_voucher,
)


def _format_points(value):
    return f'{value:,}'.replace(',', '.')


def reward_rate_limit(max_requests=10, window_seconds=60):
    """Cap voucher-redemption attempts per authenticated mitra in a short window."""
    def decorator(view_func):
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            key = f'waste_reward:redeem:{request.user.pk}'
            if cache.add(key, 1, timeout=window_seconds):
                attempts = 1
            else:
                try:
                    attempts = cache.incr(key)
                except ValueError:
                    cache.set(key, 1, timeout=window_seconds)
                    attempts = 1

            if attempts > max_requests:
                message = 'Terlalu banyak percobaan. Coba lagi dalam satu menit.'
                if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                    return JsonResponse({'error': message}, status=429)
                messages.error(request, message)
                return redirect('waste_reward:dashboard')
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


def mitra_required(view_func):
    """Require an authenticated mitra and return a real 403 for other roles."""
    @login_required
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        try:
            profile = request.user.userprofile
        except (AttributeError, ObjectDoesNotExist):
            profile = None
        if profile is None or profile.role != 'mitra':
            raise PermissionDenied('Waste & Reward hanya dapat diakses oleh mitra B2B.')
        return view_func(request, *args, **kwargs)

    return wrapped


def greenloop_admin_required(view_func):
    """Allow catalog management only to staff authorized for GreenLoop admin."""
    @login_required
    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        if not can_manage_greenloop(request.user):
            raise PermissionDenied('Hanya admin GreenLoop yang dapat mengelola katalog voucher.')
        return view_func(request, *args, **kwargs)

    return wrapped


def _voucher_json(voucher):
    return {
        'id': voucher.pk,
        'code': voucher.code,
        'title': voucher.title,
        'kind': voucher.kind,
        'kind_display': voucher.get_kind_display(),
        'target': voucher.target,
        'target_display': voucher.get_target_display(),
        'min_tier': voucher.min_tier,
        'min_tier_display': voucher.get_min_tier_display(),
        'value_label': voucher.value_label,
        'points_cost': voucher.points_cost,
        'description': voucher.description,
        'valid_days': voucher.valid_days,
        'is_active': voucher.is_active,
        'sort_order': voucher.sort_order,
    }


@greenloop_admin_required
def manage_vouchers(request):
    query = request.GET.get('q', '').strip()[:100]
    vouchers = RewardVoucher.objects.annotate(redemption_count=Count('redemptions'))
    if query:
        vouchers = vouchers.filter(
            Q(title__icontains=query)
            | Q(code__icontains=query)
            | Q(value_label__icontains=query)
        )
    return render(request, 'waste_reward/admin_vouchers.html', {
        'vouchers': vouchers,
        'query': query,
        'form': RewardVoucherForm(),
    })


@greenloop_admin_required
@require_http_methods(['GET', 'POST'])
def manage_voucher_detail(request, voucher_id):
    voucher = get_object_or_404(RewardVoucher, pk=voucher_id)
    if request.method == 'GET':
        return JsonResponse({'voucher': _voucher_json(voucher)})

    form = RewardVoucherForm(request.POST, instance=voucher)
    if not form.is_valid():
        return JsonResponse({'errors': form.errors.get_json_data()}, status=400)
    voucher = form.save()
    return JsonResponse({'status': 'updated', 'voucher': _voucher_json(voucher)})


@greenloop_admin_required
@require_POST
def create_voucher(request):
    form = RewardVoucherForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'errors': form.errors.get_json_data()}, status=400)
    voucher = form.save()
    return JsonResponse({'status': 'created', 'voucher': _voucher_json(voucher)}, status=201)


@greenloop_admin_required
@require_POST
def archive_voucher(request, voucher_id):
    voucher = get_object_or_404(RewardVoucher, pk=voucher_id)
    if not voucher.is_active:
        return JsonResponse({'error': 'Voucher sudah diarsipkan.'}, status=409)
    voucher.is_active = False
    voucher.save(update_fields=('is_active',))
    return JsonResponse({'status': 'archived', 'voucher': _voucher_json(voucher)})


@mitra_required
def dashboard(request):
    balance, lifetime_points = get_point_totals(request.user)
    query = request.GET.get('q', '').strip()[:100]

    membership = membership_progress(lifetime_points)
    level = membership['tier']
    next_level = membership['next_tier']
    next_threshold = membership['next_threshold']
    progress = membership['progress']

    transactions_query = RewardTransaction.objects.filter(user=request.user)
    vouchers_query = RewardVoucher.objects.filter(
        is_active=True,
        target__in=(RewardVoucher.Target.MITRA, RewardVoucher.Target.ALL),
    )
    if query:
        transactions_query = transactions_query.filter(description__icontains=query)
        vouchers_query = vouchers_query.filter(
            Q(title__icontains=query)
            | Q(value_label__icontains=query)
            | Q(description__icontains=query)
        )

    vouchers = list(vouchers_query)
    for voucher in vouchers:
        voucher.tier_locked = not tier_reached(level, voucher.min_tier)
        voucher.can_redeem = not voucher.tier_locked and balance >= voucher.points_cost
        voucher.points_cost_display = _format_points(voucher.points_cost)

    transaction_kind = request.GET.get('kind', '')
    if transaction_kind in RewardTransaction.Kind.values:
        transactions_query = transactions_query.filter(kind=transaction_kind)
    else:
        transaction_kind = ''

    period = request.GET.get('period', 'all')
    if period in {'30', '90'}:
        transactions_query = transactions_query.filter(
            created_at__gte=now() - timedelta(days=int(period))
        )
    else:
        period = 'all'

    transaction_page = Paginator(
        transactions_query.select_related('user'), 10
    ).get_page(request.GET.get('page'))
    transactions = list(transaction_page.object_list)
    for item in transactions:
        item.points_display = _format_points(abs(item.points_delta))
        item.balance_display = _format_points(item.balance_after)
        item.is_credit = item.points_delta >= 0
        item.weight_display = (
            f'{item.weight_kg:.1f} kg'.replace('.', ',')
            if item.weight_kg is not None
            else '—'
        )

    owned_query = UserVoucher.objects.filter(user=request.user)
    current_time = now()
    owned_vouchers = list(owned_query.select_related('voucher')[:4])
    for owned in owned_vouchers:
        owned.available = owned.used_at is None and owned.expires_at > current_time

    context = {
        'balance_value': balance,
        'balance': _format_points(balance),
        'membership_points': _format_points(lifetime_points),
        'points_per_kg': POINTS_PER_KG_BY_TIER[level],
        'tier_benefits': [
            {**benefit, 'threshold': _format_points(benefit['threshold']),
             'is_current': benefit['tier'] == level}
            for benefit in tier_benefits()
        ],
        'level': level,
        'next_level': next_level,
        'next_threshold': _format_points(next_threshold),
        'progress': progress,
        'points_to_next': _format_points(membership['points_to_next']),
        'vouchers': vouchers,
        'transactions': transactions,
        'transaction_page': transaction_page,
        'transaction_kind': transaction_kind,
        'transaction_period': period,
        'query_without_page': request.GET.copy(),
        'owned_vouchers': owned_vouchers,
        'available_voucher_count': owned_query.filter(
            used_at__isnull=True,
            expires_at__gt=current_time,
        ).count(),
        'initials': (request.user.get_full_name() or request.user.username)[:2].upper(),
    }
    context['query_without_page'].pop('page', None)
    return render(request, 'waste_reward/dashboard.html', context)


@mitra_required
@require_POST
@reward_rate_limit(max_requests=10, window_seconds=60)
def redeem(request, voucher_id):
    voucher = get_object_or_404(RewardVoucher, pk=voucher_id, is_active=True)
    try:
        owned = redeem_voucher(request.user, voucher.pk)
    except InsufficientPoints:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'error': 'Poin kamu belum cukup untuk menukar voucher ini.'}, status=409)
        messages.error(request, 'Poin kamu belum cukup untuk menukar voucher ini.')
    except VoucherUnavailable as exc:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'error': str(exc)}, status=409)
        messages.error(request, str(exc))
    else:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            # Saldo dan total poin sudah dihitung di redeem_voucher; tanpa query ulang.
            balance = owned.redemption_transaction.balance_after
            membership_points = owned.lifetime_points
            membership = membership_progress(membership_points)
            return JsonResponse({
                'status': 'redeemed',
                'balance': balance,
                'balance_display': _format_points(balance),
                'membership_points_display': _format_points(membership_points),
                'level': membership['tier'],
                'next_level': membership['next_tier'],
                'next_threshold': _format_points(membership['next_threshold']),
                'points_to_next': _format_points(membership['points_to_next']),
                'progress': membership['progress'],
                'is_max_level': membership['is_max_level'],
                'voucher': {
                    'code': owned.code,
                    'title': owned.voucher.title,
                    'value_label': nilai_voucher(owned.voucher.value_label),
                    'expires_at': owned.expires_at.isoformat(),
                    'expires_display': tanggal(localtime(owned.expires_at)),
                },
                'transaction': {
                    'description': f'Tukar voucher {nilai_voucher(owned.voucher.value_label)}',
                    'points_spent': owned.points_spent,
                    'points_display': _format_points(owned.points_spent),
                },
            })
        messages.success(request, f'Voucher {nilai_voucher(voucher.value_label)} berhasil ditambahkan.')
    return redirect('waste_reward:dashboard')
