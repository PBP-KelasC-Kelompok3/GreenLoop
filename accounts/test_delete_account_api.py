from datetime import date
from datetime import timedelta

from django.contrib.auth import authenticate, get_user_model
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from catalog.models import Order, OrderItem, Product
from courier.models import CourierAssignment, CourierProfile
from scheduling.models import MitraProfile, PickupSchedule
from waste_reward.models import RewardTransaction, RewardVoucher, UserVoucher


PASSWORD = 'Valid-delete-account-password-93!'


class DeleteAccountAPITests(APITestCase):
    def setUp(self):
        self.client = APIClient(enforce_csrf_checks=True)
        self.url = reverse('accounts_api:profile')
        self.csrf_url = reverse('accounts_api:csrf')

    def make_user(self, username, role='consumer', **flags):
        User = get_user_model()
        user = User.objects.create_user(
            username=username,
            email=f'{username}@example.com',
            password=PASSWORD,
            **flags,
        )
        user.userprofile.role = role
        user.userprofile.save(update_fields=('role',))
        return user

    def csrf(self):
        response = self.client.get(self.csrf_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        return response.json()['csrf_token']

    def delete_as(self, user, password=PASSWORD, **extra):
        self.client.force_login(user)
        token = self.csrf()
        return self.client.delete(
            self.url,
            {'password': password, **extra},
            format='json',
            HTTP_X_CSRFTOKEN=token,
        )

    def test_consumer_deactivation_keeps_account_profile_and_history(self):
        user = self.make_user('delete_consumer')
        product = Product.objects.create(name='Kompos', description='Pupuk organik')
        order = Order.objects.create(user=user, total_amount=12000)
        item = OrderItem.objects.create(
            order=order,
            product=product,
            product_name=product.name,
            unit_price=12000,
            quantity=1,
        )
        voucher = RewardVoucher.objects.create(
            code='DELETE-TEST',
            title='Voucher uji',
            kind=RewardVoucher.Kind.DISCOUNT,
            value_label='10%',
            points_cost=10,
        )
        user_voucher = UserVoucher.objects.create(
            user=user,
            voucher=voucher,
            points_spent=10,
            expires_at=timezone.now() + timedelta(days=30),
        )
        reward = RewardTransaction.objects.create(
            user=user,
            kind=RewardTransaction.Kind.PICKUP,
            points_delta=5,
            balance_after=5,
            weight_kg='1.0',
            description='Riwayat uji',
            source_reference='delete-account-test',
        )

        response = self.delete_as(user)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.json(), {'detail': 'Akun berhasil dinonaktifkan.'})
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertTrue(user.userprofile)
        self.assertTrue(Order.objects.filter(pk=order.pk, user=user).exists())
        self.assertTrue(OrderItem.objects.filter(pk=item.pk, order=order).exists())
        self.assertTrue(UserVoucher.objects.filter(pk=user_voucher.pk, user=user).exists())
        self.assertTrue(RewardTransaction.objects.filter(pk=reward.pk, user=user).exists())
        self.assertEqual(
            self.client.get(self.url).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertIsNone(authenticate(username='delete_consumer', password=PASSWORD))

    def test_mitra_deactivation_preserves_profile_and_pickup(self):
        user = self.make_user('delete_mitra', role='mitra')
        profile = MitraProfile.objects.create(user=user, business_name='Mitra Uji')
        pickup = PickupSchedule.objects.create(
            mitra=user,
            estimated_weight=1,
            pickup_date=date.today() + timedelta(days=1),
            pickup_time_slot='08:00-10:00',
        )

        response = self.delete_as(user)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertTrue(MitraProfile.objects.filter(pk=profile.pk, user=user).exists())
        self.assertTrue(PickupSchedule.objects.filter(pk=pickup.pk, mitra=user).exists())

    def test_courier_without_active_assignment_can_deactivate_and_keeps_profile(self):
        user = self.make_user('delete_courier', role='courier')
        profile = CourierProfile.objects.create(user=user)

        response = self.delete_as(user)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertTrue(CourierProfile.objects.filter(pk=profile.pk, user=user).exists())

    def test_courier_with_active_assignment_is_blocked(self):
        courier = self.make_user('busy_courier', role='courier')
        mitra = self.make_user('busy_mitra', role='mitra')
        pickup = PickupSchedule.objects.create(
            mitra=mitra,
            estimated_weight=1,
            pickup_date=date.today() + timedelta(days=1),
            pickup_time_slot='08:00-10:00',
            status='IN_PROGRESS',
        )
        assignment = CourierAssignment.objects.create(
            pickup_schedule=pickup,
            courier=courier,
        )

        response = self.delete_as(courier)

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertIn('penjemputan aktif', response.json()['detail'])
        courier.refresh_from_db()
        self.assertTrue(courier.is_active)
        self.assertTrue(CourierAssignment.objects.filter(pk=assignment.pk).exists())

    def test_anonymous_request_is_rejected(self):
        response = self.client.delete(self.url, {'password': PASSWORD}, format='json')
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_wrong_password_does_not_change_account(self):
        user = self.make_user('wrong_password_user')
        response = self.delete_as(user, password='wrong password')

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('password', response.json())
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    def test_authenticated_delete_requires_csrf(self):
        user = self.make_user('csrf_delete_user')
        self.client.force_login(user)

        response = self.client.delete(self.url, {'password': PASSWORD}, format='json')

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        user.refresh_from_db()
        self.assertTrue(user.is_active)

    def test_request_cannot_target_another_user(self):
        user = self.make_user('self_delete_user')
        other = self.make_user('other_delete_user')

        response = self.delete_as(user, user_id=other.pk)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        user.refresh_from_db()
        other.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertTrue(other.is_active)

    def test_last_active_admin_cannot_deactivate(self):
        admin = self.make_user('only_admin', role='admin', is_staff=True)
        response = self.delete_as(admin)

        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        admin.refresh_from_db()
        self.assertTrue(admin.is_active)

    def test_admin_can_deactivate_when_another_active_admin_exists(self):
        admin = self.make_user('admin_one', role='admin', is_staff=True)
        self.make_user('admin_two', role='admin', is_staff=True)

        response = self.delete_as(admin)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        admin.refresh_from_db()
        self.assertFalse(admin.is_active)
