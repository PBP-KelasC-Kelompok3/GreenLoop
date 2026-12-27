from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.messages.storage.fallback import FallbackStorage
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError
from django.db import transaction
from django.db import connection
from django.test import Client, RequestFactory, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from scheduling.models import PickupSchedule

from .models import RewardTransaction, RewardVoucher, UserVoucher
from .services import (
    InsufficientPoints,
    VoucherUnavailable,
    apply_voucher_at_checkout,
    award_verified_pickup,
    format_rupiah,
    get_balance,
    pickup_description,
    preview_voucher_at_checkout,
    redeem_voucher,
    voucher_value_error,
)
from .points import membership_progress, membership_tier, points_for_weight


User = get_user_model()
# Batas query API reward (lihat RewardApiQueryTests). Naikkan hanya dengan alasan.
# Saldo dan total poin kumulatif dihitung dalam satu agregasi (get_point_totals).
DASHBOARD_QUERIES = 8
REDEEM_QUERIES = 11


class WasteRewardTestCase(TestCase):
    def setUp(self):
        super().setUp()
        # Hitungan rate limit API disimpan di cache; jangan bocor antar test.
        cache.clear()

    def make_user(self, username, role='mitra'):
        user = User.objects.create_user(username=username, password='test-password')
        user.userprofile.role = role
        user.userprofile.save(update_fields=('role',))
        return user

    def make_voucher(
        self,
        *,
        code=None,
        title='Voucher tes',
        kind=RewardVoucher.Kind.DISCOUNT,
        value_label='Rp 10.000',
        points_cost=200,
        valid_days=30,
        is_active=True,
    ):
        code = code or f'diskon-test-{uuid4().hex[:10]}'
        return RewardVoucher.objects.create(
            code=code,
            title=title,
            kind=kind,
            value_label=value_label,
            points_cost=points_cost,
            valid_days=valid_days,
            is_active=is_active,
        )

    def add_points(self, user, points, reference='pickup-test', description='Setoran tes'):
        return RewardTransaction.objects.create(
            user=user,
            kind=RewardTransaction.Kind.PICKUP,
            points_delta=points,
            balance_after=points,
            weight_kg=Decimal('1.0'),
            description=description,
            source_reference=reference,
        )

    def make_owned_voucher(self, user, voucher, *, expires_at=None, code='GLV-TESTCODE'):
        return UserVoucher.objects.create(
            user=user,
            voucher=voucher,
            code=code,
            points_spent=voucher.points_cost,
            expires_at=expires_at or timezone.now() + timedelta(days=30),
        )


class MembershipTierTests(WasteRewardTestCase):
    def test_membership_thresholds_are_consistent(self):
        for points, expected in (
            (0, 'Bronze'), (999, 'Bronze'), (1000, 'Silver'),
            (2999, 'Silver'), (3000, 'Gold'), (4999, 'Gold'),
            (5000, 'Platinum'), (9000, 'Platinum'),
        ):
            with self.subTest(points=points):
                self.assertEqual(membership_tier(points), expected)

    def test_weight_conversion_floors_to_tenths_and_whole_points(self):
        self.assertEqual(points_for_weight('0.1'), 0)
        self.assertEqual(points_for_weight('1.29'), 6)


class PickupRewardSignalTests(WasteRewardTestCase):
    def make_pickup(self, mitra, *, status='COMPLETED', actual_weight='3.2'):
        return PickupSchedule.objects.create(
            mitra=mitra,
            estimated_weight=3.2,
            pickup_date=timezone.localdate(),
            pickup_time_slot='09:00 - 12:00',
            status=status,
            actual_weight=actual_weight,
        )

    def test_completed_weighed_pickup_awards_once_and_syncs_history_points(self):
        mitra = self.make_user('mitra-signal-complete')

        pickup = self.make_pickup(mitra)
        pickup.notes = 'Disimpan ulang setelah verifikasi'
        pickup.save(update_fields=('notes',))

        self.assertEqual(pickup.points, 16)
        self.assertEqual(get_balance(mitra), 16)
        self.assertEqual(
            RewardTransaction.objects.filter(
                source_reference=f'scheduling.pickupschedule:{pickup.pk}'
            ).count(),
            1,
        )

    def test_incomplete_or_unweighed_pickup_does_not_award_points(self):
        mitra = self.make_user('mitra-signal-pending')
        pending = self.make_pickup(mitra, status='IN_PROGRESS')
        unweighed = self.make_pickup(mitra, actual_weight=None)

        self.assertEqual(pending.points, 0)
        self.assertEqual(unweighed.points, 0)
        self.assertEqual(get_balance(mitra), 0)

    def test_signal_connection_is_optional_when_pickup_app_is_unavailable(self):
        from .signals import connect_pickup_signals

        with patch('waste_reward.signals.apps.get_model', side_effect=LookupError):
            connect_pickup_signals()


class PointServiceTests(WasteRewardTestCase):
    def test_verified_pickup_awards_five_points_per_kilogram(self):
        mitra = self.make_user('mitra-points')

        entry = award_verified_pickup(mitra, '35.29', 'PK-001')

        self.assertEqual(entry.weight_kg, Decimal('35.2'))
        self.assertEqual(entry.points_delta, 176)
        self.assertEqual(entry.balance_after, 176)
        self.assertEqual(get_balance(mitra), 176)

    def test_small_positive_pickup_is_recorded_when_rounding_yields_zero_points(self):
        mitra = self.make_user('mitra-small-pickup')

        entry = award_verified_pickup(mitra, '0.01', 'PK-SMALL')

        self.assertEqual(entry.weight_kg, Decimal('0.0'))
        self.assertEqual(entry.points_delta, 0)
        self.assertEqual(get_balance(mitra), 0)

    def test_retry_for_same_pickup_does_not_award_points_twice(self):
        mitra = self.make_user('mitra-retry')

        first = award_verified_pickup(mitra, '10', 'PK-RETRY')
        retry = award_verified_pickup(mitra, '99', 'PK-RETRY')

        self.assertEqual(retry.pk, first.pk)
        self.assertEqual(RewardTransaction.objects.filter(user=mitra).count(), 1)
        self.assertEqual(get_balance(mitra), 50)

    def test_pickup_reference_cannot_be_reused_by_another_mitra(self):
        first_mitra = self.make_user('mitra-first')
        second_mitra = self.make_user('mitra-second')
        award_verified_pickup(first_mitra, '2', 'PK-SHARED')

        with self.assertRaisesMessage(ValueError, 'sudah digunakan'):
            award_verified_pickup(second_mitra, '2', 'PK-SHARED')

    def test_invalid_weight_and_missing_reference_are_rejected(self):
        mitra = self.make_user('mitra-invalid')

        for weight in ('0', '-1', 'not-a-weight'):
            with self.subTest(weight=weight), self.assertRaises(ValueError):
                award_verified_pickup(mitra, weight, 'PK-INVALID')

        with self.assertRaisesMessage(ValueError, 'Referensi'):
            award_verified_pickup(mitra, '1', '')

    def test_non_mitra_cannot_receive_or_redeem_reward_points(self):
        consumer = self.make_user('consumer-reward', role='consumer')
        voucher = self.make_voucher()

        with self.assertRaises(PermissionDenied):
            award_verified_pickup(consumer, '1', 'PK-CONSUMER')
        with self.assertRaises(PermissionDenied):
            redeem_voucher(consumer, voucher.pk)

    def test_user_without_role_profile_cannot_receive_points(self):
        user = self.make_user('mitra-without-reward-profile')
        user.userprofile.delete()
        user._state.fields_cache.pop('userprofile', None)
        with self.assertRaises(PermissionDenied):
            award_verified_pickup(user, '1', 'PK-NO-PROFILE')


class VoucherRedemptionTests(WasteRewardTestCase):
    def test_redeeming_voucher_debits_points_and_creates_owned_voucher(self):
        mitra = self.make_user('mitra-redeem')
        voucher = self.make_voucher(points_cost=200)
        self.add_points(mitra, 500, 'PK-REDEEM')

        owned = redeem_voucher(mitra, voucher.pk)

        self.assertEqual(owned.user, mitra)
        self.assertEqual(owned.voucher, voucher)
        self.assertEqual(len(owned.code), 16)
        self.assertEqual(get_balance(mitra), 300)
        transaction_entry = RewardTransaction.objects.get(
            user=mitra,
            kind=RewardTransaction.Kind.REDEMPTION,
        )
        self.assertEqual(transaction_entry.points_delta, -200)
        self.assertEqual(transaction_entry.balance_after, 300)

    def test_insufficient_points_do_not_create_voucher_or_debit(self):
        mitra = self.make_user('mitra-low-balance')
        voucher = self.make_voucher(points_cost=200)
        self.add_points(mitra, 100, 'PK-LOW')

        with self.assertRaises(InsufficientPoints):
            redeem_voucher(mitra, voucher.pk)

        self.assertFalse(UserVoucher.objects.filter(user=mitra).exists())
        self.assertEqual(get_balance(mitra), 100)

    def test_inactive_or_missing_catalog_voucher_cannot_be_redeemed(self):
        mitra = self.make_user('mitra-inactive')
        inactive = self.make_voucher(code='inactive', is_active=False)
        self.add_points(mitra, 1000, 'PK-INACTIVE')

        with self.assertRaises(VoucherUnavailable):
            redeem_voucher(mitra, inactive.pk)
        with self.assertRaises(VoucherUnavailable):
            redeem_voucher(mitra, 99999)

    def test_owned_voucher_availability_tracks_expiration_and_use(self):
        mitra = self.make_user('mitra-voucher-availability')
        voucher = self.make_voucher()
        available = self.make_owned_voucher(mitra, voucher)
        expired = self.make_owned_voucher(
            mitra,
            voucher,
            expires_at=timezone.now() - timedelta(seconds=1),
            code='GLV-EXPIRED-PROP',
        )
        used = self.make_owned_voucher(mitra, voucher, code='GLV-USED-PROP')
        used.used_at = timezone.now()
        used.save(update_fields=('used_at',))

        self.assertTrue(available.is_available)
        self.assertFalse(expired.is_available)
        self.assertFalse(used.is_available)


class CheckoutVoucherTests(WasteRewardTestCase):
    def test_fixed_discount_is_capped_at_subtotal_and_consumes_voucher(self):
        mitra = self.make_user('mitra-checkout-fixed')
        voucher = self.make_voucher()
        owned = self.make_owned_voucher(mitra, voucher)

        result = apply_voucher_at_checkout(
            mitra, owned.code, 'ORDER-FIXED', subtotal='8000', shipping_cost='2000'
        )

        self.assertEqual(result['goods_discount'], Decimal('8000'))
        self.assertEqual(result['shipping_discount'], Decimal('0'))
        self.assertEqual(result['total_due'], Decimal('2000'))
        owned.refresh_from_db()
        self.assertIsNotNone(owned.used_at)
        self.assertEqual(owned.used_order_reference, 'ORDER-FIXED')

    def test_shipping_discount_is_capped_at_shipping_cost(self):
        mitra = self.make_user('mitra-checkout-shipping')
        voucher = self.make_voucher(
            code='gratis-ongkir-test',
            kind=RewardVoucher.Kind.SHIPPING,
            value_label='s.d. Rp 15.000',
        )
        owned = self.make_owned_voucher(mitra, voucher, code='GLV-SHIPTEST')

        result = apply_voucher_at_checkout(
            mitra, owned.code, 'ORDER-SHIP', subtotal='50000', shipping_cost='8000'
        )

        self.assertEqual(result['shipping_discount'], Decimal('8000'))
        self.assertEqual(result['total_due'], Decimal('50000'))

    def test_wholesale_discount_requires_wholesale_order(self):
        mitra = self.make_user('mitra-checkout-wholesale')
        voucher = self.make_voucher(
            code='diskon-grosir-test',
            kind=RewardVoucher.Kind.WHOLESALE,
            value_label='15%',
        )
        owned = self.make_owned_voucher(mitra, voucher, code='GLV-WHOLESALE')

        with self.assertRaisesMessage(VoucherUnavailable, 'grosir B2B'):
            apply_voucher_at_checkout(
                mitra, owned.code, 'ORDER-NOT-WHOLESALE', subtotal='1000000'
            )
        self.assertIsNone(owned.used_at)

        result = apply_voucher_at_checkout(
            mitra,
            owned.code,
            'ORDER-WHOLESALE',
            subtotal='1000001',
            wholesale_order=True,
        )
        self.assertEqual(result['goods_discount'], Decimal('150000'))
        self.assertEqual(result['total_due'], Decimal('850001'))

    def test_cannot_apply_another_voucher_to_same_order(self):
        mitra = self.make_user('mitra-one-voucher')
        first = self.make_owned_voucher(
            mitra,
            self.make_voucher(code='first-voucher'),
            code='GLV-FIRST',
        )
        second = self.make_owned_voucher(
            mitra,
            self.make_voucher(code='second-voucher'),
            code='GLV-SECOND',
        )
        apply_voucher_at_checkout(mitra, first.code, 'ORDER-ONE', subtotal='30000')

        with self.assertRaisesMessage(VoucherUnavailable, 'sudah menggunakan'):
            apply_voucher_at_checkout(mitra, second.code, 'ORDER-ONE', subtotal='30000')
        self.assertIsNone(second.used_at)

    def test_foreign_expired_used_and_non_mitra_vouchers_are_rejected(self):
        mitra = self.make_user('mitra-voucher-owner')
        other_mitra = self.make_user('mitra-voucher-other')
        consumer = self.make_user('consumer-voucher', role='consumer')
        voucher = self.make_voucher()
        foreign = self.make_owned_voucher(other_mitra, voucher, code='GLV-FOREIGN')
        expired = self.make_owned_voucher(
            mitra,
            voucher,
            expires_at=timezone.now() - timedelta(seconds=1),
            code='GLV-EXPIRED',
        )
        used = self.make_owned_voucher(mitra, voucher, code='GLV-USED')
        used.used_at = timezone.now()
        used.used_order_reference = 'ORDER-ALREADY-USED'
        used.save(update_fields=('used_at', 'used_order_reference'))
        available = self.make_owned_voucher(mitra, voucher, code='GLV-AVAILABLE')

        for user, code, order_ref in (
            (mitra, foreign.code, 'ORDER-FOREIGN'),
            (mitra, expired.code, 'ORDER-EXPIRED'),
            (mitra, used.code, 'ORDER-USED'),
        ):
            with self.subTest(code=code), self.assertRaises(VoucherUnavailable):
                apply_voucher_at_checkout(user, code, order_ref, subtotal='10000')

        # Konsumen hanya bisa memakai voucher kampanye Konsumen, bukan kode
        # voucher milik Mitra.
        with self.assertRaises(VoucherUnavailable):
            apply_voucher_at_checkout(
                consumer, available.code, 'ORDER-CONSUMER', subtotal='10000'
            )
        available.refresh_from_db()
        self.assertIsNone(available.used_at)

    def test_invalid_checkout_amount_or_reference_is_rejected_without_consumption(self):
        mitra = self.make_user('mitra-invalid-checkout')
        voucher = self.make_voucher()
        owned = self.make_owned_voucher(mitra, voucher)

        for subtotal, order_reference in (
            ('-1', 'ORDER-NEGATIVE'),
            ('NaN', 'ORDER-NAN'),
            ('not-an-amount', 'ORDER-NOT-AMOUNT'),
            ('not-an-amount', 'ORDER-NOT-AMOUNT'),
            ('10000', ''),
            ('10000', 'x' * 81),
        ):
            with self.subTest(subtotal=subtotal, order_reference=order_reference):
                with self.assertRaises(ValueError):
                    apply_voucher_at_checkout(
                        mitra, owned.code, order_reference, subtotal=subtotal
                    )
        owned.refresh_from_db()
        self.assertIsNone(owned.used_at)

    def test_malformed_and_unknown_voucher_values_are_rejected(self):
        mitra = self.make_user('mitra-malformed-voucher')
        malformed_discount = self.make_voucher(
            code='bad-discount-label', value_label='Tidak terbaca'
        )
        malformed_wholesale = self.make_voucher(
            code='bad-wholesale-label',
            kind=RewardVoucher.Kind.WHOLESALE,
            value_label='Lima belas persen',
        )
        unknown_kind = self.make_voucher(code='unknown-kind', kind='other')
        discount = self.make_owned_voucher(mitra, malformed_discount, code='GLV-BAD-DISCOUNT')
        wholesale = self.make_owned_voucher(mitra, malformed_wholesale, code='GLV-BAD-WHOLESALE')
        unknown = self.make_owned_voucher(mitra, unknown_kind, code='GLV-UNKNOWN-KIND')

        with self.assertRaises(ValueError):
            apply_voucher_at_checkout(mitra, discount.code, 'ORDER-BAD-DISCOUNT', '10000')
        with self.assertRaises(ValueError):
            apply_voucher_at_checkout(
                mitra, wholesale.code, 'ORDER-BAD-WHOLESALE', '10000', wholesale_order=True
            )
        with self.assertRaises(VoucherUnavailable):
            apply_voucher_at_checkout(mitra, unknown.code, 'ORDER-UNKNOWN', '10000')

        for owned in (discount, wholesale, unknown):
            owned.refresh_from_db()
            self.assertIsNone(owned.used_at)

    def test_unique_order_race_is_translated_to_voucher_unavailable(self):
        mitra = self.make_user('mitra-unique-race')
        other_mitra = self.make_user('mitra-unique-race-other')
        voucher = self.make_voucher()
        owned = self.make_owned_voucher(mitra, voucher, code='GLV-RACE-OWNER')
        conflict = self.make_owned_voucher(
            other_mitra, voucher, code='GLV-RACE-CONFLICT'
        )
        conflict.used_at = timezone.now()
        conflict.used_order_reference = 'ORDER-RACE-CHECK'
        conflict.save(update_fields=('used_at', 'used_order_reference'))

        with patch.object(UserVoucher.objects, 'filter') as mocked_filter:
            mocked_filter.return_value.exists.return_value = False
            with self.assertRaisesMessage(VoucherUnavailable, 'sudah menggunakan'):
                apply_voucher_at_checkout(
                    mitra, owned.code, 'ORDER-RACE-CHECK', subtotal='10000'
                )

    def test_order_rollback_also_rolls_back_voucher_consumption(self):
        mitra = self.make_user('mitra-checkout-rollback')
        voucher = self.make_voucher()
        owned = self.make_owned_voucher(mitra, voucher)

        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                apply_voucher_at_checkout(
                    mitra, owned.code, 'ORDER-ROLLBACK', subtotal='10000'
                )
                raise RuntimeError('Simulated order save failure')

        owned.refresh_from_db()
        self.assertIsNone(owned.used_at)
        self.assertIsNone(owned.used_order_reference)


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class WasteRewardViewAccessTests(WasteRewardTestCase):
    def test_dashboard_requires_mitra_role_and_returns_clear_forbidden(self):
        mitra = self.make_user('mitra-dashboard-access')
        consumer = self.make_user('consumer-dashboard-access', role='consumer')
        client = Client()

        client.force_login(mitra)
        mitra_response = client.get(reverse('waste_reward:dashboard'))
        self.assertEqual(mitra_response.status_code, 200)

        client.force_login(consumer)
        consumer_response = client.get(reverse('waste_reward:dashboard'))
        self.assertEqual(consumer_response.status_code, 403)

    def test_dashboard_denies_users_without_a_role_profile(self):
        user = self.make_user('mitra-profile-removed')
        user.userprofile.delete()
        user._state.fields_cache.pop('userprofile', None)
        client = Client()
        client.force_login(user)
        self.assertEqual(client.get(reverse('waste_reward:dashboard')).status_code, 403)

    def test_dashboard_renders_each_membership_tier(self):
        for points, expected in (
            (0, 'Bronze'), (1000, 'Silver'), (3000, 'Gold'), (5000, 'Platinum'),
        ):
            with self.subTest(points=points):
                user = self.make_user(f'mitra-tier-{points}')
                if points:
                    self.add_points(user, points, f'PK-TIER-{points}')
                client = Client()
                client.force_login(user)
                response = client.get(reverse('waste_reward:dashboard'))
                self.assertEqual(response.context['level'], expected)
                if expected == 'Platinum':
                    self.assertEqual(response.context['progress'], 100)

    def test_dashboard_searches_transactions_and_vouchers(self):
        mitra = self.make_user('mitra-dashboard-search')
        self.add_points(mitra, 50, 'PK-SEARCH', description='Setoran kopi terverifikasi')
        voucher = self.make_voucher(
            code='kopi-reward', title='Hadiah Kopi', value_label='Rp 5.000', points_cost=10
        )
        client = Client()
        client.force_login(mitra)

        transaction_match = client.get(reverse('waste_reward:dashboard'), {'q': 'kopi'})
        voucher_match = client.get(reverse('waste_reward:dashboard'), {'q': 'Hadiah Kopi'})

        self.assertEqual([item.pk for item in transaction_match.context['transactions']], [
            RewardTransaction.objects.get(source_reference='PK-SEARCH').pk
        ])
        self.assertEqual([item.pk for item in voucher_match.context['vouchers']], [voucher.pk])

    def test_dashboard_marks_owned_voucher_availability(self):
        mitra = self.make_user('mitra-dashboard-owned')
        voucher = self.make_voucher(code='dashboard-owned')
        self.make_owned_voucher(mitra, voucher, code='GLV-DASHBOARD-ACTIVE')
        self.make_owned_voucher(
            mitra, voucher,
            expires_at=timezone.now() - timedelta(days=1),
            code='GLV-DASHBOARD-EXPIRED',
        )
        client = Client()
        client.force_login(mitra)

        response = client.get(reverse('waste_reward:dashboard'))

        owned = response.context['owned_vouchers']
        self.assertEqual([item.available for item in owned], [False, True])
        self.assertEqual(response.context['available_voucher_count'], 1)

    def test_anonymous_dashboard_access_redirects_to_login(self):
        response = Client().get(reverse('waste_reward:dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/login/', response.url)

    def test_redemption_endpoint_requires_post_and_mitra_role(self):
        mitra = self.make_user('mitra-redeem-access')
        consumer = self.make_user('consumer-redeem-access', role='consumer')
        voucher = self.make_voucher()
        client = Client()

        client.force_login(mitra)
        get_response = client.get(reverse('waste_reward:redeem', args=[voucher.pk]))
        self.assertEqual(get_response.status_code, 405)

        client.force_login(consumer)
        post_response = client.post(reverse('waste_reward:redeem', args=[voucher.pk]))
        self.assertEqual(post_response.status_code, 403)

    def test_ajax_redemption_updates_balance_and_returns_voucher(self):
        mitra = self.make_user('mitra-ajax-redeem')
        voucher = self.make_voucher(points_cost=200)
        self.add_points(mitra, 500, 'PK-AJAX')
        client = Client()
        client.force_login(mitra)

        response = client.post(
            reverse('waste_reward:redeem', args=[voucher.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['status'], 'redeemed')
        self.assertEqual(payload['balance'], 300)
        self.assertTrue(payload['voucher']['code'].startswith('GLV-'))
        self.assertEqual(get_balance(mitra), 300)

    def test_ajax_redemption_keeps_platinum_progress_at_one_hundred(self):
        mitra = self.make_user('mitra-ajax-platinum')
        voucher = self.make_voucher(code='platinum-redeem', points_cost=200)
        self.add_points(mitra, 5200, 'PK-PLATINUM')
        client = Client()
        client.force_login(mitra)

        response = client.post(
            reverse('waste_reward:redeem', args=[voucher.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.json()['balance'], 5000)
        self.assertEqual(response.json()['progress'], 100)
        self.assertTrue(response.json()['is_max_level'])

    def test_ajax_insufficient_points_returns_conflict_without_spending(self):
        mitra = self.make_user('mitra-ajax-insufficient')
        voucher = self.make_voucher(points_cost=200)
        self.add_points(mitra, 100, 'PK-AJAX-LOW')
        client = Client()
        client.force_login(mitra)

        response = client.post(
            reverse('waste_reward:redeem', args=[voucher.pk]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 409)
        self.assertIn('error', response.json())
        self.assertEqual(get_balance(mitra), 100)
        self.assertFalse(UserVoucher.objects.filter(user=mitra).exists())

    def test_ajax_voucher_race_returns_a_clear_conflict(self):
        mitra = self.make_user('mitra-ajax-voucher-race')
        voucher = self.make_voucher(code='ajax-race')
        client = Client()
        client.force_login(mitra)
        with patch('waste_reward.views.redeem_voucher', side_effect=VoucherUnavailable('Voucher berubah.')):
            response = client.post(
                reverse('waste_reward:redeem', args=[voucher.pk]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['error'], 'Voucher berubah.')

    def test_sensitive_redemption_endpoint_is_rate_limited_per_mitra(self):
        mitra = self.make_user('mitra-redeem-rate-limit')
        voucher = self.make_voucher(code='rate-limited-reward')
        client = Client()
        client.force_login(mitra)
        cache.delete(f'waste_reward:redeem:{mitra.pk}')

        with patch('waste_reward.views.redeem_voucher', side_effect=InsufficientPoints):
            for _ in range(10):
                response = client.post(
                    reverse('waste_reward:redeem', args=[voucher.pk]),
                    HTTP_X_REQUESTED_WITH='XMLHttpRequest',
                )
                self.assertEqual(response.status_code, 409)

            limited = client.post(
                reverse('waste_reward:redeem', args=[voucher.pk]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(limited.status_code, 429)
        self.assertIn('error', limited.json())

    def test_rate_limiter_recovers_if_cache_counter_expires_mid_request(self):
        mitra = self.make_user('mitra-redeem-cache-reset')
        voucher = self.make_voucher(code='cache-reset-reward')
        client = Client()
        client.force_login(mitra)

        with (
            patch('waste_reward.views.cache.add', return_value=False),
            patch('waste_reward.views.cache.incr', side_effect=ValueError),
            patch('waste_reward.views.cache.set') as set_counter,
            patch('waste_reward.views.redeem_voucher', side_effect=InsufficientPoints),
        ):
            response = client.post(
                reverse('waste_reward:redeem', args=[voucher.pk]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 409)
        set_counter.assert_called_once_with(
            f'waste_reward:redeem:{mitra.pk}', 1, timeout=60
        )

    def test_html_rate_limit_redirects_with_a_message(self):
        mitra = self.make_user('mitra-redeem-html-limit')
        voucher = self.make_voucher(code='html-limit-reward')
        client = Client()
        client.force_login(mitra)

        with (
            patch('waste_reward.views.cache.add', return_value=False),
            patch('waste_reward.views.cache.incr', return_value=11),
        ):
            response = client.post(
                reverse('waste_reward:redeem', args=[voucher.pk])
            )

        self.assertRedirects(response, reverse('waste_reward:dashboard'))

    def test_transaction_history_filters_and_paginates_per_member(self):
        mitra = self.make_user('mitra-history-pagination')
        other = self.make_user('mitra-history-other')
        for index in range(12):
            self.add_points(mitra, 5, f'PK-HISTORY-{index}')
        self.add_points(other, 500, 'PK-HISTORY-OTHER')
        RewardTransaction.objects.filter(source_reference='PK-HISTORY-0').update(
            created_at=timezone.now() - timedelta(days=40)
        )
        client = Client()
        client.force_login(mitra)

        first_page = client.get(reverse('waste_reward:dashboard'), {'kind': 'pickup'})
        second_page = client.get(
            reverse('waste_reward:dashboard'), {'kind': 'pickup', 'page': 2}
        )

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(first_page.context['transaction_page'].paginator.count, 12)
        self.assertEqual(len(first_page.context['transactions']), 10)
        self.assertEqual(len(second_page.context['transactions']), 2)
        self.assertContains(first_page, 'name="kind"')
        recent = client.get(
            reverse('waste_reward:dashboard'), {'kind': 'pickup', 'period': '30'}
        )
        self.assertEqual(recent.context['transaction_page'].paginator.count, 11)

    def test_html_redemption_handles_insufficient_and_unavailable_vouchers(self):
        mitra = self.make_user('mitra-html-redemption')
        low_cost_voucher = self.make_voucher(code='not-enough-points', points_cost=200)
        inactive = self.make_voucher(code='inactive-html', is_active=False)
        self.add_points(mitra, 50, 'PK-HTML-LOW')
        client = Client()
        client.force_login(mitra)

        low = client.post(reverse('waste_reward:redeem', args=[low_cost_voucher.pk]))
        inactive_response = client.post(reverse('waste_reward:redeem', args=[inactive.pk]))

        self.assertRedirects(low, reverse('waste_reward:dashboard'))
        self.assertEqual(inactive_response.status_code, 404)
        self.assertEqual(get_balance(mitra), 50)

    def test_html_redemption_handles_service_error_and_success(self):
        mitra = self.make_user('mitra-html-redemption-result')
        voucher = self.make_voucher(code='html-redeem-result', points_cost=20)
        self.add_points(mitra, 100, 'PK-HTML-SUCCESS')
        client = Client()
        client.force_login(mitra)

        with patch('waste_reward.views.redeem_voucher', side_effect=VoucherUnavailable('Voucher berubah.')):
            unavailable = client.post(reverse('waste_reward:redeem', args=[voucher.pk]))
        success = client.post(reverse('waste_reward:redeem', args=[voucher.pk]))

        self.assertRedirects(unavailable, reverse('waste_reward:dashboard'))
        self.assertRedirects(success, reverse('waste_reward:dashboard'))
        self.assertEqual(get_balance(mitra), 80)


class RewardLedgerIntegrityTests(WasteRewardTestCase):
    def test_database_rejects_zero_cost_vouchers(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.make_voucher(code='zero-cost-voucher', points_cost=0)

    def test_database_rejects_inconsistent_reward_transaction(self):
        mitra = self.make_user('mitra-invalid-ledger')
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                RewardTransaction.objects.create(
                    user=mitra,
                    kind=RewardTransaction.Kind.PICKUP,
                    points_delta=-10,
                    balance_after=0,
                    weight_kg=Decimal('2.0'),
                    description='Invalid pickup ledger row',
                )

    def test_reward_transaction_has_a_human_readable_label(self):
        mitra = self.make_user('mitra-ledger-label')
        entry = self.add_points(mitra, 10, 'PK-LEDGER-LABEL')
        self.assertIn('10 poin', str(entry))


@override_settings(STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
})
class RewardAdminSecurityTests(WasteRewardTestCase):
    def setUp(self):
        super().setUp()
        self.staff = User.objects.create_superuser(
            username='reward-admin', email='admin@example.test', password='test-password'
        )
        self.client.force_login(self.staff)

    def test_voucher_admin_supports_catalog_crud_and_bulk_archive(self):
        # Katalog bawaan sudah dihapus lewat migration; aksi massal Django
        # admin hanya tampil bila ada minimal satu voucher.
        self.make_voucher(code='admin-list-voucher')
        response = self.client.get(reverse('admin:waste_reward_rewardvoucher_changelist'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Aktifkan voucher terpilih')
        self.assertContains(response, 'Nonaktifkan voucher terpilih')
        self.assertContains(response, 'Penukaran')

    def test_reward_ledger_and_owned_vouchers_are_read_only_in_admin(self):
        transaction_admin = admin.site._registry[RewardTransaction]
        user_voucher_admin = admin.site._registry[UserVoucher]
        request = RequestFactory().get('/admin/')
        request.user = self.staff

        for model_admin in (transaction_admin, user_voucher_admin):
            with self.subTest(model=model_admin.model.__name__):
                self.assertFalse(model_admin.has_add_permission(request))
                self.assertFalse(model_admin.has_change_permission(request))
                self.assertFalse(model_admin.has_delete_permission(request))

    def test_voucher_history_is_archived_instead_of_deleted(self):
        voucher_admin = admin.site._registry[RewardVoucher]
        request = RequestFactory().get('/admin/')
        request.user = self.staff
        self.assertTrue(voucher_admin.has_add_permission(request))
        self.assertTrue(voucher_admin.has_change_permission(request))
        self.assertFalse(voucher_admin.has_delete_permission(request))

    def test_bulk_actions_activate_and_archive_without_deleting(self):
        voucher_admin = admin.site._registry[RewardVoucher]
        request = RequestFactory().post('/admin/')
        request.user = self.staff
        request.session = {}
        request._messages = FallbackStorage(request)
        voucher = self.make_voucher(code='bulk-action-voucher')
        vouchers = RewardVoucher.objects.filter(pk=voucher.pk)

        voucher_admin.deactivate_vouchers(request, vouchers)
        voucher.refresh_from_db()
        self.assertFalse(voucher.is_active)
        voucher_admin.activate_vouchers(request, RewardVoucher.objects.filter(pk=voucher.pk))
        voucher.refresh_from_db()
        self.assertTrue(voucher.is_active)

    def test_voucher_management_page_is_only_for_greenloop_admins(self):
        response = self.client.get(reverse('waste_reward:admin_vouchers'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Katalog Voucher')
        self.assertContains(response, 'Tambah voucher')

        mitra = self.make_user('regular-mitra-management')
        self.client.force_login(mitra)
        response = self.client.get(reverse('waste_reward:admin_vouchers'))
        self.assertEqual(response.status_code, 403)

    def test_anonymous_voucher_management_redirects_to_login(self):
        self.client.logout()
        response = self.client.get(reverse('waste_reward:admin_vouchers'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_ajax_voucher_crud_validates_and_archives_without_deleting(self):
        create_url = reverse('waste_reward:create_voucher')
        payload = {
            'code': 'ajax-demo-voucher',
            'title': 'Voucher AJAX',
            'kind': RewardVoucher.Kind.DISCOUNT,
            'target': RewardVoucher.Target.MITRA,
            'value_label': 'Rp 15.000',
            'points_cost': 300,
            'minimum_subtotal': 0,
            'description': 'Voucher contoh',
            'valid_days': 14,
            'is_active': 'on',
            'sort_order': 1,
        }
        response = self.client.post(create_url, payload, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 201)
        created = response.json()['voucher']
        voucher = RewardVoucher.objects.get(pk=created['id'])

        response = self.client.get(reverse(
            'waste_reward:manage_voucher_detail', args=(voucher.pk,)
        ))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['voucher']['title'], 'Voucher AJAX')

        response = self.client.post(
            reverse('waste_reward:manage_voucher_detail', args=(voucher.pk,)),
            {**payload, 'title': 'Voucher Diperbarui'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['voucher']['title'], 'Voucher Diperbarui')

        response = self.client.post(
            create_url,
            {**payload, 'code': 'invalid-cost-voucher', 'points_cost': 0},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('points_cost', response.json()['errors'])

        response = self.client.post(
            reverse('waste_reward:archive_voucher', args=(voucher.pk,)),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 200)
        voucher.refresh_from_db()
        self.assertFalse(voucher.is_active)
        self.assertTrue(RewardVoucher.objects.filter(pk=voucher.pk).exists())


class MembershipProgressTests(TestCase):
    def test_progress_toward_next_tier(self):
        for balance, tier, next_tier, threshold, to_next, progress in (
            (0, 'Bronze', 'Silver', 1000, 1000, 0),
            (500, 'Bronze', 'Silver', 1000, 500, 50),
            (1000, 'Silver', 'Gold', 3000, 2000, 0),
            (2430, 'Silver', 'Gold', 3000, 570, 72),
            (4000, 'Gold', 'Platinum', 5000, 1000, 50),
        ):
            with self.subTest(balance=balance):
                self.assertEqual(membership_progress(balance), {
                    'tier': tier,
                    'next_tier': next_tier,
                    'next_threshold': threshold,
                    'points_to_next': to_next,
                    'progress': progress,
                    'is_max_level': False,
                })

    def test_platinum_is_max_level(self):
        result = membership_progress(9000)
        self.assertEqual(result['tier'], 'Platinum')
        self.assertEqual(result['next_tier'], 'Platinum')
        self.assertEqual(result['points_to_next'], 0)
        self.assertEqual(result['progress'], 100)
        self.assertTrue(result['is_max_level'])


class RewardApiTests(WasteRewardTestCase):
    dashboard_url = '/api/rewards/'

    def setUp(self):
        cache.clear()
        self.mitra = self.make_user('mitra-api')
        self.client.force_login(self.mitra)

    def redeem_url(self, voucher):
        return f'/api/rewards/redeem/{voucher.pk}/'

    def test_dashboard_returns_balance_membership_and_lists(self):
        self.add_points(self.mitra, 2430, description='Setoran PK-1 · 486,0 kg')
        cheap = self.make_voucher(title='Diskon Rp10.000', points_cost=200)
        pricey = self.make_voucher(title='Grosir B2B 15%', points_cost=5000)
        self.make_voucher(title='Nonaktif', is_active=False)
        self.make_owned_voucher(self.mitra, cheap)

        response = self.client.get(self.dashboard_url)

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['balance'], 2430)
        self.assertEqual(data['points_per_kg'], 6)
        self.assertEqual(data['membership_tier'], 'Silver')
        self.assertEqual(data['membership']['next_tier'], 'Gold')
        self.assertEqual(data['membership']['points_to_next'], 570)
        self.assertEqual(data['membership']['progress'], 72)
        can_redeem = {row['id']: row['can_redeem'] for row in data['vouchers']}
        self.assertTrue(can_redeem[cheap.pk])
        self.assertFalse(can_redeem[pricey.pk])
        self.assertNotIn('Nonaktif', [row['title'] for row in data['vouchers']])
        self.assertEqual(len(data['owned_vouchers']), 1)
        self.assertEqual(data['owned_vouchers'][0]['code'], 'GLV-TESTCODE')
        self.assertTrue(data['owned_vouchers'][0]['available'])
        self.assertEqual(data['transactions'][0]['points_delta'], 2430)

    def test_dashboard_rejects_non_mitra(self):
        self.client.force_login(self.make_user('konsumen-api', role='consumer'))
        self.assertEqual(self.client.get(self.dashboard_url).status_code, 403)

    def test_dashboard_requires_login(self):
        self.client.logout()
        self.assertIn(self.client.get(self.dashboard_url).status_code, (401, 403))

    def test_redeem_returns_code_balance_membership_and_transaction(self):
        self.add_points(self.mitra, 1100)
        voucher = self.make_voucher(title='Diskon Rp10.000', points_cost=200)

        response = self.client.post(self.redeem_url(voucher))

        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(data['balance'], 900)
        # Level dari total poin yang pernah didapat (1100), jadi tetap Silver
        # walaupun saldo turun ke 900 setelah penukaran.
        self.assertEqual(data['lifetime_points'], 1100)
        self.assertEqual(data['membership']['tier'], 'Silver')
        self.assertEqual(data['membership']['points_to_next'], 1900)
        owned = UserVoucher.objects.get(user=self.mitra)
        self.assertEqual(data['voucher']['code'], owned.code)
        self.assertTrue(data['voucher']['available'])
        self.assertEqual(data['transaction']['points_delta'], -200)
        self.assertEqual(data['transaction']['balance_after'], 900)
        self.assertEqual(get_balance(self.mitra), 900)

    def test_redeem_with_insufficient_points_returns_409(self):
        self.add_points(self.mitra, 100)
        voucher = self.make_voucher(points_cost=200)

        response = self.client.post(self.redeem_url(voucher))

        self.assertEqual(response.status_code, 409)
        self.assertIn('belum cukup', response.json()['detail'])
        self.assertFalse(UserVoucher.objects.filter(user=self.mitra).exists())
        self.assertEqual(get_balance(self.mitra), 100)

    def test_redeem_inactive_voucher_returns_404(self):
        self.add_points(self.mitra, 1000)
        voucher = self.make_voucher(is_active=False)

        self.assertEqual(self.client.post(self.redeem_url(voucher)).status_code, 404)
        self.assertEqual(get_balance(self.mitra), 1000)

    def test_redeem_rejects_non_mitra_and_get(self):
        voucher = self.make_voucher()
        self.assertEqual(self.client.get(self.redeem_url(voucher)).status_code, 405)
        self.client.force_login(self.make_user('konsumen-redeem', role='consumer'))
        self.assertEqual(self.client.post(self.redeem_url(voucher)).status_code, 403)


class RewardApiQueryTests(WasteRewardTestCase):
    """Jumlah query API reward tetap, tidak bertambah mengikuti jumlah data."""

    def setUp(self):
        cache.clear()
        self.mitra = self.make_user('mitra-query')
        self.client.force_login(self.mitra)

    def seed(self, count):
        start = UserVoucher.objects.filter(user=self.mitra).count()
        for index in range(start, start + count):
            voucher = self.make_voucher(title=f'Voucher {index}')
            self.make_owned_voucher(self.mitra, voucher, code=f'GLV-Q{index:07d}')
            self.add_points(self.mitra, 10, reference=f'pickup-query-{index}')

    def count_queries(self, method, url):
        with CaptureQueriesContext(connection) as context:
            response = getattr(self.client, method)(url)
        self.assertLess(response.status_code, 300)
        return len(context)

    def test_dashboard_query_count_does_not_grow_with_rows(self):
        self.seed(1)
        few = self.count_queries('get', '/api/rewards/')
        self.seed(15)
        many = self.count_queries('get', '/api/rewards/')

        self.assertEqual(few, many)

    def test_dashboard_query_count_is_fixed(self):
        self.seed(5)
        # Sesi + user + profil (izin Mitra), saldo, katalog, voucher milik +
        # vouchernya (select_related), jumlah riwayat + satu halaman riwayat.
        with self.assertNumQueries(DASHBOARD_QUERIES):
            self.client.get('/api/rewards/')

    def test_redeem_query_count_is_fixed(self):
        self.add_points(self.mitra, 1000)
        voucher = self.make_voucher(points_cost=200)

        # Sesi + user + profil, lalu di dalam transaksi: kunci user, kunci
        # voucher, saldo, cek kode unik, simpan voucher & riwayat (+ savepoint).
        with self.assertNumQueries(REDEEM_QUERIES):
            response = self.client.post(f'/api/rewards/redeem/{voucher.pk}/')
        self.assertEqual(response.status_code, 201)

    def test_two_redeems_in_a_row_charge_points_exactly_twice(self):
        self.add_points(self.mitra, 500)
        voucher = self.make_voucher(points_cost=200)
        url = f'/api/rewards/redeem/{voucher.pk}/'

        first = self.client.post(url).json()
        second = self.client.post(url).json()
        third = self.client.post(url)

        self.assertEqual(first['balance'], 300)
        self.assertEqual(second['balance'], 100)
        self.assertEqual(third.status_code, 409)
        self.assertNotEqual(first['voucher']['code'], second['voucher']['code'])
        self.assertEqual(get_balance(self.mitra), 100)
        self.assertEqual(UserVoucher.objects.filter(user=self.mitra).count(), 2)
        self.assertEqual(
            second['transaction']['balance_after'], 100,
            'Respons memuat entri riwayat milik penukaran itu sendiri.',
        )


class RewardTransactionPaginationTests(WasteRewardTestCase):
    url = '/api/rewards/transactions/'

    def setUp(self):
        cache.clear()
        self.mitra = self.make_user('mitra-history')
        self.client.force_login(self.mitra)
        # 23 setoran + 2 penukaran; makin besar indeks makin baru.
        for index in range(23):
            self.add_points(self.mitra, 10, reference=f'pickup-history-{index}')
        voucher = self.make_voucher(points_cost=10)
        redeem_voucher(self.mitra, voucher.pk)
        redeem_voucher(self.mitra, voucher.pk)

    def test_dashboard_returns_first_page_and_next_page(self):
        data = self.client.get('/api/rewards/').json()

        self.assertEqual(len(data['transactions']), 20)
        self.assertEqual(data['transactions_count'], 25)
        self.assertEqual(data['transactions_next_page'], 2)
        self.assertEqual(data['transactions'][0]['kind'], 'redemption')

    def test_pages_continue_without_overlap(self):
        first = self.client.get(self.url).json()
        second = self.client.get(self.url, {'page': 2}).json()

        self.assertEqual(first['page'], 1)
        self.assertEqual(first['next_page'], 2)
        self.assertEqual(second['page'], 2)
        self.assertIsNone(second['next_page'])
        self.assertEqual(len(second['results']), 5)
        ids = [row['id'] for row in first['results'] + second['results']]
        self.assertEqual(len(set(ids)), 25)

    def test_filter_by_kind(self):
        data = self.client.get(self.url, {'kind': 'redemption'}).json()

        self.assertEqual(data['count'], 2)
        self.assertEqual({row['kind'] for row in data['results']}, {'redemption'})

    def test_invalid_page_and_kind(self):
        self.assertEqual(self.client.get(self.url, {'page': 'abc'}).status_code, 400)
        self.assertEqual(self.client.get(self.url, {'page': 9}).status_code, 404)
        self.assertEqual(self.client.get(self.url, {'kind': 'bonus'}).status_code, 400)

    def test_only_own_history_and_mitra_only(self):
        other = self.make_user('mitra-lain')
        self.add_points(other, 999, reference='pickup-other')
        data = self.client.get(self.url, {'page': 2}).json()
        self.assertNotIn(999, [row['points_delta'] for row in data['results']])

        self.client.force_login(self.make_user('konsumen-history', role='consumer'))
        self.assertEqual(self.client.get(self.url).status_code, 403)


class VoucherCodeCheckTests(WasteRewardTestCase):
    url = '/api/rewards/vouchers/check/'

    def setUp(self):
        cache.clear()
        self.mitra = self.make_user('mitra-cek')
        self.client.force_login(self.mitra)
        self.voucher = self.make_voucher(title='Diskon Rp10.000')

    def check(self, code):
        return self.client.get(self.url, {'code': code})

    def test_active_voucher_case_insensitive_and_not_consumed(self):
        self.make_owned_voucher(self.mitra, self.voucher, code='GLV-AB12CD34EF56')

        response = self.check('  glv-ab12cd34ef56 ')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'active')
        self.assertEqual(response.json()['voucher']['code'], 'GLV-AB12CD34EF56')
        self.assertIsNone(UserVoucher.objects.get(user=self.mitra).used_at)

    def test_used_and_expired(self):
        used = self.make_owned_voucher(self.mitra, self.voucher, code='GLV-USED0001')
        used.used_at = timezone.now()
        used.save(update_fields=('used_at',))
        self.make_owned_voucher(
            self.mitra, self.voucher, code='GLV-EXPD0001',
            expires_at=timezone.now() - timedelta(days=1),
        )

        self.assertEqual(self.check('GLV-USED0001').json()['status'], 'used')
        self.assertEqual(self.check('GLV-EXPD0001').json()['status'], 'expired')

    def test_wholesale_voucher_mentions_b2b(self):
        wholesale = self.make_voucher(kind=RewardVoucher.Kind.WHOLESALE, value_label='15%')
        self.make_owned_voucher(self.mitra, wholesale, code='GLV-GROS0001')

        data = self.check('GLV-GROS0001').json()

        self.assertEqual(data['status'], 'active')
        self.assertIn('grosir', data['detail'])

    def test_invalid_format_and_unknown_code(self):
        self.assertEqual(self.check('').status_code, 400)
        self.assertEqual(self.check('DISKON10').status_code, 400)
        self.assertEqual(self.check('GLV-12').status_code, 400)
        self.assertEqual(self.check('GLV-NOTFOUND01').status_code, 404)

    def test_other_users_code_is_not_revealed(self):
        other = self.make_user('mitra-pemilik')
        self.make_owned_voucher(other, self.voucher, code='GLV-MILIKLAIN')

        self.assertEqual(self.check('GLV-MILIKLAIN').status_code, 404)

    def test_mitra_only(self):
        self.client.force_login(self.make_user('konsumen-cek', role='consumer'))
        self.assertEqual(self.check('GLV-AB12CD34EF56').status_code, 403)


class VoucherValueRuleTests(WasteRewardTestCase):
    """Label nilai voucher dihitung sama untuk Mitra dan Konsumen."""

    def test_mitra_percent_discount_is_a_percentage_not_rupiah(self):
        mitra = self.make_user('mitra-percent')
        voucher = self.make_voucher(code='diskon-persen', value_label='15%')
        owned = self.make_owned_voucher(mitra, voucher, code='GLV-PERSEN15')

        result = apply_voucher_at_checkout(
            mitra, owned.code, 'ORDER-PERSEN', subtotal='200000'
        )

        # Dulu "15%" terbaca Rp15; seharusnya 15% dari Rp200.000.
        self.assertEqual(result['goods_discount'], Decimal('30000'))
        self.assertEqual(result['total_due'], Decimal('170000'))

    def test_voucher_for_mitra_and_consumer_gives_the_same_discount(self):
        mitra = self.make_user('mitra-all-target')
        consumer = self.make_user('consumer-all-target', role='consumer')
        voucher = RewardVoucher.objects.create(
            code='promo-semua',
            title='Promo semua',
            kind=RewardVoucher.Kind.DISCOUNT,
            target=RewardVoucher.Target.ALL,
            value_label='10%',
            points_cost=100,
            minimum_subtotal=50000,
        )
        owned = self.make_owned_voucher(mitra, voucher, code='GLV-SEMUA10')

        mitra_quote = preview_voucher_at_checkout(mitra, owned.code, '100000')
        consumer_quote = preview_voucher_at_checkout(consumer, voucher.code, '100000')

        self.assertEqual(mitra_quote['goods_discount'], Decimal('10000'))
        self.assertEqual(consumer_quote['goods_discount'], Decimal('10000'))

    def test_value_label_must_match_voucher_kind(self):
        Kind = RewardVoucher.Kind
        valid = (
            (Kind.DISCOUNT, 'Rp 10.000'),
            (Kind.DISCOUNT, '15%'),
            (Kind.DISCOUNT, '12,5%'),
            (Kind.SHIPPING, 's.d. Rp 15.000'),
            (Kind.WHOLESALE, '10%'),
        )
        for kind, label in valid:
            with self.subTest(kind=kind, label=label):
                self.assertIsNone(voucher_value_error(kind, label))

        invalid = (
            (Kind.DISCOUNT, 'Gratis'),
            (Kind.DISCOUNT, '150%'),
            (Kind.SHIPPING, '50%'),
            (Kind.WHOLESALE, 'Rp 20.000'),
            (Kind.WHOLESALE, '0%'),
        )
        for kind, label in invalid:
            with self.subTest(kind=kind, label=label):
                self.assertIsNotNone(voucher_value_error(kind, label))

    def test_admin_form_and_api_reject_unusable_value_label(self):
        staff = User.objects.create_superuser(
            username='value-admin', email='value@example.test', password='test-password'
        )
        self.client.force_login(staff)
        payload = {
            'code': 'ongkir-persen',
            'title': 'Ongkir persen',
            'kind': RewardVoucher.Kind.SHIPPING,
            'target': RewardVoucher.Target.MITRA,
            'value_label': '50%',
            'points_cost': 100,
            'minimum_subtotal': 0,
            'description': '',
            'valid_days': 30,
            'is_active': 'on',
            'sort_order': 1,
        }

        response = self.client.post(
            reverse('waste_reward:create_voucher'),
            payload,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('value_label', response.json()['errors'])

        api_payload = {**payload, 'is_active': True}
        response = self.client.post(
            '/api/rewards/admin/vouchers/', api_payload, content_type='application/json'
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn('value_label', response.json())
        self.assertFalse(RewardVoucher.objects.filter(code='ongkir-persen').exists())

    def test_minimum_subtotal_applies_to_mitra_too(self):
        mitra = self.make_user('mitra-minimum')
        voucher = RewardVoucher.objects.create(
            code='promo-minimum',
            title='Promo minimum',
            kind=RewardVoucher.Kind.DISCOUNT,
            target=RewardVoucher.Target.ALL,
            value_label='Rp 10.000',
            points_cost=100,
            minimum_subtotal=50000,
        )
        owned = self.make_owned_voucher(mitra, voucher, code='GLV-MINIMUM1')

        # Pesan memakai format rupiah Indonesia (titik ribuan).
        with self.assertRaisesMessage(VoucherUnavailable, 'Minimal belanja Rp50.000'):
            apply_voucher_at_checkout(mitra, owned.code, 'ORDER-KURANG', subtotal='40000')
        owned.refresh_from_db()
        self.assertIsNone(owned.used_at)

        result = apply_voucher_at_checkout(mitra, owned.code, 'ORDER-CUKUP', subtotal='50000')
        self.assertEqual(result['goods_discount'], Decimal('10000'))


class RewardTextTests(WasteRewardTestCase):
    def test_format_rupiah_uses_dot_thousands(self):
        self.assertEqual(format_rupiah(50000), 'Rp50.000')
        self.assertEqual(format_rupiah(1250000), 'Rp1.250.000')

    def test_pickup_history_hides_internal_reference(self):
        self.assertEqual(
            pickup_description(Decimal('12.5'), 'scheduling.pickupschedule:42'),
            'Setoran limbah terverifikasi · 12,5 kg · Pikap #42',
        )
        self.assertEqual(
            pickup_description(Decimal('8.0'), 'manual-ref'),
            'Setoran limbah terverifikasi · 8 kg',
        )

        mitra = self.make_user('mitra-history-text')
        entry = award_verified_pickup(mitra, '12.5', 'scheduling.pickupschedule:7')
        self.assertNotIn('scheduling.', entry.description)
        self.assertIn('12,5 kg', entry.description)

    def test_wholesale_messages_state_minimum_items(self):
        mitra = self.make_user('mitra-wholesale-text')
        self.client.force_login(mitra)
        voucher = self.make_voucher(kind=RewardVoucher.Kind.WHOLESALE, value_label='10%')
        owned = self.make_owned_voucher(mitra, voucher, code='GLV-GROSIR24A')

        with self.assertRaisesMessage(VoucherUnavailable, 'minimal 24 produk'):
            apply_voucher_at_checkout(mitra, owned.code, 'ORDER-ECER', subtotal='100000')

        response = self.client.get(
            reverse('waste_reward_api:check_voucher'), {'code': owned.code},
        )
        self.assertIn('minimal 24 produk', response.json()['detail'])
        self.assertEqual(response.json()['voucher']['minimum_subtotal'], 0)


class RewardApiThrottleTests(WasteRewardTestCase):
    """Rate limit API Mitra: tukar 10/menit, cek kode 30/menit per akun."""

    def setUp(self):
        super().setUp()
        self.mitra = self.make_user('mitra-throttle')
        self.client.force_login(self.mitra)

    def tearDown(self):
        cache.clear()
        super().tearDown()

    def test_redeem_is_limited_per_account(self):
        voucher = self.make_voucher(points_cost=1000)  # poin tidak cukup -> 409
        url = reverse('waste_reward_api:redeem', args=(voucher.pk,))
        statuses = [self.client.post(url).status_code for _ in range(11)]
        self.assertEqual(statuses[:10], [409] * 10)
        self.assertEqual(statuses[10], 429)

        # Akun lain punya jatah sendiri.
        self.client.force_login(self.make_user('mitra-throttle-lain'))
        self.assertEqual(self.client.post(url).status_code, 409)

    def test_voucher_check_is_limited_per_account(self):
        url = reverse('waste_reward_api:check_voucher')
        statuses = [
            self.client.get(url, {'code': 'GLV-ABCDEFGH'}).status_code
            for _ in range(31)
        ]
        self.assertEqual(set(statuses[:30]), {404})
        self.assertEqual(statuses[30], 429)


class TierBenefitTests(WasteRewardTestCase):
    """Benefit level: tarif poin per kg dan voucher khusus level."""

    def setUp(self):
        super().setUp()
        self.mitra = self.make_user('mitra-benefit')

    def make_tier_voucher(self, min_tier, **kwargs):
        voucher = self.make_voucher(**kwargs)
        voucher.min_tier = min_tier
        voucher.save(update_fields=('min_tier',))
        return voucher

    def test_higher_tier_earns_more_points_per_kg(self):
        for earned, expected in ((0, 50), (1000, 60), (3000, 70), (5000, 80)):
            with self.subTest(earned=earned):
                user = self.make_user(f'mitra-rate-{earned}')
                if earned:
                    self.add_points(user, earned, f'PK-RATE-{earned}')
                entry = award_verified_pickup(user, '10', f'PK-NEXT-{earned}')
                self.assertEqual(entry.points_delta, expected)
                self.assertEqual(entry.balance_after, earned + expected)

    def test_new_rate_starts_after_the_pickup_that_levels_up(self):
        self.add_points(self.mitra, 990)

        levelling = award_verified_pickup(self.mitra, '10', 'PK-LEVEL-UP')
        following = award_verified_pickup(self.mitra, '10', 'PK-AFTER')

        self.assertEqual(levelling.points_delta, 50)
        self.assertEqual(following.points_delta, 60)
        self.assertNotIn('bonus', levelling.description)
        self.assertIn('bonus level 6 poin/kg', following.description)

    def test_retry_after_level_up_keeps_original_points(self):
        first = award_verified_pickup(self.mitra, '200', 'PK-SAME')
        retry = award_verified_pickup(self.mitra, '200', 'PK-SAME')

        self.assertEqual(first.pk, retry.pk)
        self.assertEqual(retry.points_delta, 1000)

    def test_redeeming_does_not_lower_the_rate(self):
        self.add_points(self.mitra, 1000)
        redeem_voucher(self.mitra, self.make_voucher(points_cost=900).pk)

        entry = award_verified_pickup(self.mitra, '10', 'PK-AFTER-REDEEM')

        self.assertEqual(entry.points_delta, 60)

    def test_tier_voucher_is_refused_below_its_level(self):
        voucher = self.make_tier_voucher('Gold', points_cost=100)
        self.add_points(self.mitra, 2999)
        self.client.force_login(self.mitra)

        api = self.client.post(f'/api/rewards/redeem/{voucher.pk}/')
        web = self.client.post(
            reverse('waste_reward:redeem', args=[voucher.pk]),
            headers={'x-requested-with': 'XMLHttpRequest'},
        )

        self.assertEqual(api.status_code, 403)
        self.assertIn('level Gold', api.json()['detail'])
        self.assertEqual(web.status_code, 409)
        self.assertIn('level Gold', web.json()['error'])
        self.assertEqual(get_balance(self.mitra), 2999)
        self.assertFalse(UserVoucher.objects.exists())

    def test_tier_voucher_opens_at_its_level_and_above(self):
        voucher = self.make_tier_voucher('Gold', points_cost=100)
        for earned in (3000, 5000):
            with self.subTest(earned=earned):
                user = self.make_user(f'mitra-open-{earned}')
                self.add_points(user, earned, f'PK-OPEN-{earned}')
                self.assertEqual(redeem_voucher(user, voucher.pk).points_spent, 100)

    def test_api_exposes_rate_benefits_and_locked_vouchers(self):
        self.add_points(self.mitra, 1500)
        silver = self.make_tier_voucher('Silver', points_cost=100)
        gold = self.make_tier_voucher('Gold', points_cost=100)
        self.client.force_login(self.mitra)

        data = self.client.get('/api/rewards/').json()

        self.assertEqual(data['points_per_kg'], 6)
        self.assertEqual(
            [(row['tier'], row['threshold'], row['points_per_kg']) for row in data['tier_benefits']],
            [('Bronze', 0, 5), ('Silver', 1000, 6), ('Gold', 3000, 7), ('Platinum', 5000, 8)],
        )
        vouchers = {row['id']: row for row in data['vouchers']}
        self.assertFalse(vouchers[silver.pk]['tier_locked'])
        self.assertTrue(vouchers[silver.pk]['can_redeem'])
        self.assertTrue(vouchers[gold.pk]['tier_locked'])
        self.assertFalse(vouchers[gold.pk]['can_redeem'])
        self.assertEqual(vouchers[gold.pk]['min_tier'], 'Gold')

    def test_dashboard_shows_benefits_and_locked_voucher(self):
        self.add_points(self.mitra, 1500)
        self.make_tier_voucher('Gold', points_cost=100)
        self.client.force_login(self.mitra)

        response = self.client.get(reverse('waste_reward:dashboard'))

        self.assertEqual(response.context['points_per_kg'], 6)
        self.assertContains(response, 'Benefit Tiap Level')
        self.assertContains(response, 'data-tier-locked="Gold"')
        self.assertContains(response, 'Terkunci')

    def test_level_requirement_is_only_valid_for_mitra_vouchers(self):
        admin_user = User.objects.create_superuser('admin-tier', password='test-password')
        self.client.force_login(admin_user)
        payload = {
            'code': 'khusus-gold', 'title': 'Khusus Gold', 'kind': 'discount',
            'target': 'all', 'min_tier': 'Gold', 'value_label': 'Rp 25.000',
            'points_cost': 300, 'minimum_subtotal': 100000, 'valid_days': 30,
            'sort_order': 0, 'is_active': True, 'description': '',
        }

        api = self.client.post(
            '/api/rewards/admin/vouchers/', payload, content_type='application/json',
        )
        web = self.client.post(reverse('waste_reward:create_voucher'), payload)
        self.assertEqual(api.status_code, 400)
        self.assertIn('min_tier', api.json())
        self.assertEqual(web.status_code, 400)
        self.assertIn('min_tier', web.json()['errors'])

        created = self.client.post(
            reverse('waste_reward:create_voucher'), {**payload, 'target': 'mitra'},
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()['voucher']['min_tier_display'], 'Gold ke atas')
