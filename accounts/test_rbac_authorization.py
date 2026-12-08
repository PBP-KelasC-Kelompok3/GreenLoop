import json
from datetime import date

from django.contrib.auth.models import Group, User
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.models import UserProfile
from courier.models import CourierAssignment, CourierProfile
from scheduling.models import MitraProfile, PickupSchedule


class RBACTestCaseBase(TestCase):
    def setUp(self):
        self.client = Client()

        # 1. Consumer user
        self.consumer = User.objects.create_user(
            username='test_consumer',
            email='consumer@greenloop.test',
            password='Password123!',
        )
        self.consumer_profile = self.consumer.userprofile
        self.consumer_profile.role = 'consumer'
        self.consumer_profile.save(update_fields=['role'])

        # 2. Mitra A user
        self.mitra_a = User.objects.create_user(
            username='test_mitra_a',
            email='mitra_a@greenloop.test',
            password='Password123!',
        )
        self.mitra_a_profile = self.mitra_a.userprofile
        self.mitra_a_profile.role = 'mitra'
        self.mitra_a_profile.save(update_fields=['role'])
        self.mitra_a_business = MitraProfile.objects.create(
            user=self.mitra_a,
            business_name='Warung Kopi A',
            business_type='cafe',
            pic_name='Budi',
            phone_number='081234567890',
            provinsi='Jawa Barat',
            kota='Kota Depok',
            kecamatan='Beji',
            kelurahan='Pondok Cina',
            address_detail='Jl. Margonda No. 10',
            latitude=-6.368,
            longitude=106.833,
        )

        # 3. Mitra B user
        self.mitra_b = User.objects.create_user(
            username='test_mitra_b',
            email='mitra_b@greenloop.test',
            password='Password123!',
        )
        self.mitra_b_profile = self.mitra_b.userprofile
        self.mitra_b_profile.role = 'mitra'
        self.mitra_b_profile.save(update_fields=['role'])
        self.mitra_b_business = MitraProfile.objects.create(
            user=self.mitra_b,
            business_name='Resto B',
            business_type='restaurant',
            pic_name='Siti',
            phone_number='081234567891',
            provinsi='Jawa Barat',
            kota='Kota Depok',
            kecamatan='Beji',
            kelurahan='Pondok Cina',
            address_detail='Jl. Margonda No. 20',
            latitude=-6.369,
            longitude=106.834,
        )

        # 4. Courier A user
        self.courier_a = User.objects.create_user(
            username='test_courier_a',
            email='courier_a@greenloop.test',
            password='Password123!',
        )
        self.courier_a_profile = self.courier_a.userprofile
        self.courier_a_profile.role = 'courier'
        self.courier_a_profile.save(update_fields=['role'])
        self.courier_a_courierprofile = CourierProfile.objects.create(
            user=self.courier_a,
            plate_number='B 1234 ABC',
            vehicle_type='motor_box',
            is_approved=True,
            is_on_duty=True,
        )

        # 5. Courier B user
        self.courier_b = User.objects.create_user(
            username='test_courier_b',
            email='courier_b@greenloop.test',
            password='Password123!',
        )
        self.courier_b_profile = self.courier_b.userprofile
        self.courier_b_profile.role = 'courier'
        self.courier_b_profile.save(update_fields=['role'])
        self.courier_b_courierprofile = CourierProfile.objects.create(
            user=self.courier_b,
            plate_number='B 5678 DEF',
            vehicle_type='pickup_bak',
            is_approved=True,
            is_on_duty=True,
        )

        # 6. Admin user (role='admin')
        self.admin_user = User.objects.create_user(
            username='test_admin',
            email='admin@greenloop.test',
            password='Password123!',
        )
        self.admin_profile = self.admin_user.userprofile
        self.admin_profile.role = 'admin'
        self.admin_profile.save(update_fields=['role'])

        # 7. Staff user (is_staff=True)
        self.staff_user = User.objects.create_user(
            username='test_staff',
            email='staff@greenloop.test',
            password='Password123!',
            is_staff=True,
        )

        # 8. Group "Petugas GreenLoop" user
        self.petugas_group, _ = Group.objects.get_or_create(name='Petugas GreenLoop')
        self.petugas_user = User.objects.create_user(
            username='test_petugas',
            email='petugas@greenloop.test',
            password='Password123!',
        )
        self.petugas_user.groups.add(self.petugas_group)

        # 9. Unknown role user
        self.unknown_user = User.objects.create_user(
            username='test_unknown',
            email='unknown@greenloop.test',
            password='Password123!',
        )
        self.unknown_profile = self.unknown_user.userprofile
        self.unknown_profile.role = 'unknown_role'
        self.unknown_profile.save(update_fields=['role'])


class AnonymousAccessTests(RBACTestCaseBase):
    def test_anonymous_denied_on_protected_endpoints(self):
        """Anonymous user harus ditolak (HTTP 401 atau 403) pada semua endpoint protected."""
        protected_endpoints = [
            ('/api/auth/profile/', 'get'),
            ('/api/pickups/', 'get'),
            ('/api/mitra/dashboard/', 'get'),
            ('/api/rewards/', 'get'),
            ('/api/admin/pickups/', 'get'),
            ('/api/admin/couriers/', 'get'),
            ('/courier/route/data/', 'get'),
            ('/katalog/api/cart/', 'get'),
            ('/katalog/api/admin/orders/', 'get'),
        ]

        for url, method in protected_endpoints:
            with self.subTest(url=url, method=method):
                response = getattr(self.client, method)(url)
                self.assertIn(
                    response.status_code,
                    (401, 403),
                    f"Anonymous user should be denied with 401 or 403 on {url}, got {response.status_code}",
                )


class RoleCrossAccessTests(RBACTestCaseBase):
    def test_consumer_denied_on_mitra_endpoints(self):
        """Consumer tidak boleh mengakses endpoint khusus Mitra (HTTP 403)."""
        self.client.force_login(self.consumer)

        endpoints = [
            '/api/pickups/',
            '/api/mitra/dashboard/',
            '/api/rewards/',
        ]
        for url in endpoints:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(
                    response.status_code,
                    403,
                    f"Consumer should receive 403 on {url}, got {response.status_code}",
                )

    def test_consumer_denied_on_courier_endpoints(self):
        """Consumer tidak boleh mengakses endpoint operasional Courier (HTTP 403)."""
        self.client.force_login(self.consumer)

        response = self.client.get('/courier/route/data/')
        self.assertEqual(response.status_code, 403)

        response = self.client.post('/courier/duty/', {'on_duty': 'true'})
        self.assertEqual(response.status_code, 403)

    def test_mitra_denied_on_courier_endpoints(self):
        """Mitra tidak boleh mengakses endpoint operasional Courier (HTTP 403)."""
        self.client.force_login(self.mitra_a)

        response = self.client.get('/courier/route/data/')
        self.assertEqual(response.status_code, 403)

        response = self.client.post('/courier/duty/', {'on_duty': 'true'})
        self.assertEqual(response.status_code, 403)

    def test_mitra_denied_on_admin_endpoints(self):
        """Mitra tidak boleh mengakses endpoint administratif Admin (HTTP 403)."""
        self.client.force_login(self.mitra_a)

        endpoints = [
            ('/api/admin/pickups/', 'get'),
            ('/api/admin/couriers/', 'get'),
            ('/api/rewards/admin/vouchers/', 'get'),
            ('/katalog/api/admin/orders/', 'get'),
        ]
        for url, method in endpoints:
            with self.subTest(url=url):
                response = getattr(self.client, method)(url)
                self.assertEqual(
                    response.status_code,
                    403,
                    f"Mitra should receive 403 on {url}, got {response.status_code}",
                )

    def test_courier_denied_on_admin_endpoints(self):
        """Courier tidak boleh mengakses endpoint administratif Admin (HTTP 403)."""
        self.client.force_login(self.courier_a)

        endpoints = [
            ('/api/admin/pickups/', 'get'),
            ('/api/admin/couriers/', 'get'),
            ('/api/rewards/admin/vouchers/', 'get'),
            ('/katalog/api/admin/orders/', 'get'),
        ]
        for url, method in endpoints:
            with self.subTest(url=url):
                response = getattr(self.client, method)(url)
                self.assertEqual(
                    response.status_code,
                    403,
                    f"Courier should receive 403 on {url}, got {response.status_code}",
                )

    def test_admin_authorized_on_administrative_endpoints(self):
        """Admin (role=admin, is_staff, Petugas GreenLoop) dapat mengakses endpoint administratif."""
        admin_variants = [
            ('role=admin', self.admin_user),
            ('is_staff', self.staff_user),
            ('Petugas GreenLoop', self.petugas_user),
        ]

        for label, user in admin_variants:
            with self.subTest(admin_type=label):
                self.client.force_login(user)

                res = self.client.get('/api/admin/pickups/')
                self.assertEqual(res.status_code, 200)

                res = self.client.get('/api/admin/couriers/')
                self.assertEqual(res.status_code, 200)

                res = self.client.get('/api/rewards/admin/vouchers/')
                self.assertEqual(res.status_code, 200)

    def test_unknown_role_fails_closed(self):
        """Role yang tidak dikenal tidak boleh dianggap sebagai Consumer dan harus ditolak (HTTP 403)."""
        self.client.force_login(self.unknown_user)

        # Tidak bisa akses mitra
        res = self.client.get('/api/pickups/')
        self.assertEqual(res.status_code, 403)

        # Tidak bisa akses kurir
        res = self.client.get('/courier/route/data/')
        self.assertEqual(res.status_code, 403)

        # Tidak bisa akses admin
        res = self.client.get('/api/admin/pickups/')
        self.assertEqual(res.status_code, 403)

        # Tidak bisa belanja di keranjang katalog
        res = self.client.get('/katalog/api/cart/')
        self.assertEqual(res.status_code, 403)


class ResourceOwnershipTests(RBACTestCaseBase):
    def test_mitra_cannot_access_or_modify_other_mitra_pickup(self):
        """Mitra A tidak dapat membatalkan atau menjadwal ulang pickup milik Mitra B."""
        pickup_b = PickupSchedule.objects.create(
            mitra=self.mitra_b,
            waste_type='ORGANIC_FOOD',
            estimated_weight=20.0,
            pickup_date=date.today(),
            pickup_time_slot='09:00 - 11:00',
            armada='Motor Box',
            status='PENDING',
        )

        # Login sebagai Mitra A
        self.client.force_login(self.mitra_a)

        # Mitra A mencoba reschedule pickup milik Mitra B
        res = self.client.post(
            f'/api/pickups/{pickup_b.pk}/reschedule/',
            {
                'pickup_date': date.today().isoformat(),
                'pickup_time_slot': '13:00 - 15:00',
                'armada': 'Motor Box',
                'waste_type': 'ORGANIC_FOOD',
                'estimated_weight': '20.0',
            },
        )
        self.assertEqual(res.status_code, 404, "Reschedule pickup milik mitra lain harus mengembalikan 404")

        # Mitra A mencoba membatalkan pickup milik Mitra B
        res = self.client.post(f'/api/pickups/{pickup_b.pk}/cancel/')
        self.assertEqual(res.status_code, 404, "Cancel pickup milik mitra lain harus mengembalikan 404")

    def test_courier_cannot_act_on_other_courier_assignment(self):
        """Courier A tidak dapat memulai penjemputan yang ditugaskan ke Courier B."""
        pickup = PickupSchedule.objects.create(
            mitra=self.mitra_b,
            waste_type='ORGANIC_FOOD',
            estimated_weight=15.0,
            pickup_date=date.today(),
            pickup_time_slot='09:00 - 11:00',
            armada='Motor Box',
            status='SCHEDULED',
        )
        # Tugaskan ke Courier B
        CourierAssignment.objects.create(
            pickup_schedule=pickup,
            courier=self.courier_b,
        )

        # Login sebagai Courier A
        self.client.force_login(self.courier_a)

        # Courier A mencoba start pickup tugas Courier B
        res = self.client.post(f'/courier/route/{pickup.pk}/start/')
        self.assertIn(
            res.status_code,
            (404, 400),
            "Courier A tidak boleh memulai pickup yang ditugaskan ke Courier B",
        )


class RoleTamperingPreventionTests(RBACTestCaseBase):
    def test_user_cannot_change_role_via_profile_patch(self):
        """User tidak dapat mengelevasi atau mengubah role melalui PATCH /api/auth/profile/."""
        self.client.force_login(self.consumer)

        res = self.client.patch(
            '/api/auth/profile/',
            data=json.dumps({'role': 'admin'}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn('role', res.json())

        # Pastikan role di database tetap 'consumer'
        self.consumer_profile.refresh_from_db()
        self.assertEqual(self.consumer_profile.role, 'consumer')

    def test_user_cannot_register_as_admin_via_public_registration(self):
        """Pendaftaran publik dengan role 'admin' harus ditolak."""
        payload = {
            'username': 'attacker_admin',
            'email': 'attacker@greenloop.test',
            'password': 'Password123!',
            'role': 'admin',
        }
        res = self.client.post('/api/auth/register/', data=payload)
        self.assertEqual(res.status_code, 400)

        # Pastikan user tidak terbuat
        self.assertFalse(User.objects.filter(username='attacker_admin').exists())


@override_settings(
    STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    }
)
class CourierApprovalMiddlewareTests(RBACTestCaseBase):
    def setUp(self):
        super().setUp()
        self.pending_courier = User.objects.create_user(
            username='pending_courier_rbac',
            email='pending_courier@greenloop.test',
            password='Password123!',
        )
        self.pending_courier.userprofile.role = 'courier'
        self.pending_courier.userprofile.save(update_fields=['role'])
        CourierProfile.objects.create(
            user=self.pending_courier,
            plate_number='B 7777 PND',
            vehicle_type='motor_box',
            is_approved=False,
            is_on_duty=False,
        )

    def test_pending_courier_gets_json_403_on_api_endpoints(self):
        self.client.force_login(self.pending_courier)

        api_calls = [
            ('get', '/api/courier/dashboard/'),
            ('get', '/api/courier/history/'),
            ('get', '/api/courier/recap/'),
            ('get', '/api/courier/profile/'),
            ('get', '/courier/route/data/'),
            ('post', '/courier/duty/'),
            ('post', '/courier/route/1/start/'),
        ]
        for method, url in api_calls:
            with self.subTest(method=method, url=url):
                res = getattr(self.client, method)(url, HTTP_ACCEPT='application/json')
                self.assertEqual(res.status_code, 403)
                self.assertTrue(res['Content-Type'].startswith('application/json'))
                self.assertEqual(res.json(), {'detail': 'Akun kurir belum disetujui admin.'})

    def test_pending_courier_redirects_to_verification_on_web_routes(self):
        self.client.force_login(self.pending_courier)

        for url in ('/courier/', '/courier/route/', '/courier/profile/'):
            with self.subTest(url=url):
                res = self.client.get(url)
                self.assertEqual(res.status_code, 302)
                self.assertIn('/courier/pending-verification/', res.url)

    def test_pending_courier_can_use_allowed_auth_and_pending_endpoints(self):
        self.client.force_login(self.pending_courier)

        self.assertEqual(self.client.get('/courier/pending-verification/').status_code, 200)
        csrf_res = self.client.get('/api/auth/csrf/', HTTP_ACCEPT='application/json')
        self.assertEqual(csrf_res.status_code, 200)
        csrf_token = csrf_res.json()['csrf_token']

        profile_res = self.client.get('/api/auth/profile/', HTTP_ACCEPT='application/json')
        self.assertEqual(profile_res.status_code, 200)
        self.assertFalse(profile_res.json()['courier_profile']['is_approved'])

        patch_res = self.client.patch(
            '/api/auth/profile/',
            data=json.dumps({'first_name': 'Pending'}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(patch_res.status_code, 200)

        logout_res = self.client.post(
            '/api/auth/logout/',
            data=json.dumps({}),
            content_type='application/json',
            HTTP_X_CSRFTOKEN=csrf_token,
        )
        self.assertEqual(logout_res.status_code, 200)

    def test_approved_courier_is_not_blocked_by_middleware(self):
        self.client.force_login(self.courier_a)

        self.assertEqual(self.client.get('/api/courier/dashboard/', HTTP_ACCEPT='application/json').status_code, 200)
        self.assertEqual(self.client.get('/courier/route/data/', HTTP_ACCEPT='application/json').status_code, 200)
        self.assertEqual(self.client.get('/courier/').status_code, 200)
