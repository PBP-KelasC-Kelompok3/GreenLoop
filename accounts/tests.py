from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import UserAccountEditForm
from .models import UserProfile
from courier.models import CourierProfile
from scheduling.models import MitraProfile, PickupSchedule
from waste_reward.points import POINTS_PER_KILOGRAM


PLAIN_STATIC = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage"
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
    },
}


def make_user(username, role, password="pw12345!"):
    user = User.objects.create_user(
        username=username,
        password=password,
    )
    UserProfile.objects.filter(user=user).update(role=role)
    user.userprofile.refresh_from_db()
    return user


@override_settings(STORAGES=PLAIN_STATIC)
class LoginRedirectTests(TestCase):

    def login(self, username, password="pw12345!"):
        return self.client.post(
            reverse("login"),
            {
                "username": username,
                "password": password,
            },
        )

    def test_admin_redirects_to_admin_dashboard(self):
        user = make_user("adminuser", "admin")

        response = self.login(user.username)

        self.assertRedirects(
            response,
            reverse("admin_dashboard"),
            fetch_redirect_response=False,
        )

    def test_pending_courier_goes_to_approval_page(self):
        make_user("courieruser", "courier")

        response = self.login("courieruser")

        self.assertRedirects(
            response,
            reverse("courier:show_dashboard"),
            fetch_redirect_response=False,
        )
        pending = self.client.get(response.url)
        self.assertRedirects(
            pending,
            reverse("courier:pending_verification"),
            fetch_redirect_response=False,
        )

    def test_courier_dashboard_opens_after_login(self):
        courier = make_user("courierdashboard", "courier")
        CourierProfile.objects.create(user=courier, is_approved=True)

        response = self.client.post(
            reverse("login"),
            {
                "username": "courierdashboard",
                "password": "pw12345!",
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response,
            "courier/dashboard.html",
        )

    def test_other_roles_go_home(self):
        for role in ("consumer", "mitra"):
            with self.subTest(role=role):
                make_user(f"user_{role}", role)

                response = self.login(f"user_{role}")

                self.assertRedirects(
                    response,
                    reverse("mitra_dashboard") if role == "mitra" else reverse("home"),
                    fetch_redirect_response=False,
                )

                self.client.logout()

    def test_wrong_password_stays_on_login(self):
        make_user("wrongpassuser", "consumer")

        response = self.login(
            "wrongpassuser",
            password="wrongpassword",
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Username atau password salah.",
        )

    def test_register_courier(self):
        response = self.client.post(
            reverse("register"),
            {
                "username": "newcourier",
                "email": "courier@example.com",
                "password1": "testpass123",
                "password2": "testpass123",
                "role": "courier",
                "full_name": "Kurir Baru",
                "plate_number": "B 1234 KZT",
                "vehicle_type": "motor",
            },
        )

        self.assertRedirects(
            response,
            reverse("courier:show_dashboard"),
            fetch_redirect_response=False,
        )

        user = User.objects.get(username="newcourier")
        self.assertEqual(
            user.userprofile.role,
            "courier",
        )
        pending = self.client.get(response.url)
        self.assertRedirects(
            pending,
            reverse("courier:pending_verification"),
            fetch_redirect_response=False,
        )

    def test_register_consumer(self):
        response = self.client.post(
            reverse("register"),
            {
                "username": "newconsumer",
                "email": "consumer@example.com",
                "password1": "testpass123",
                "password2": "testpass123",
                "role": "consumer",
            },
        )

        self.assertRedirects(
            response,
            reverse("home"),
            fetch_redirect_response=False,
        )

        user = User.objects.get(username="newconsumer")
        self.assertEqual(
            user.userprofile.role,
            "consumer",
        )


MITRA_DATA = {
    "business_name": "Green Business",
    "business_type": "restaurant",
    "pic_name": "Afiqah",
    "phone_number": "08123456789",
    "provinsi": "Jawa Barat",
    "kota": "Depok",
    "kecamatan": "Beji",
    "kelurahan": "Pondok Cina",
    "address_detail": "Jl. Margonda Raya",
}


@override_settings(STORAGES=PLAIN_STATIC)
class RegisterProfileTests(TestCase):

    def test_admin_not_available_in_public_registration(self):
        from .forms import RegisterForm

        form = RegisterForm()

        role_choices = [
            value
            for value, label in form.fields["role"].choices
        ]

        self.assertNotIn(
            "admin",
            role_choices,
        )

    def test_mitra_profile_saves(self):
        data = {
            "username": "mitrauser",
            "email": "mitra@example.com",
            "password1": "testpass123",
            "password2": "testpass123",
            "role": "mitra",
            **MITRA_DATA,
        }

        response = self.client.post(
            reverse("register"),
            data,
        )

        self.assertEqual(response.status_code, 302)

        user = User.objects.get(
            username="mitrauser"
        )

        self.assertEqual(
            user.userprofile.role,
            "mitra",
        )

    def test_mitra_depok_restriction(self):
        data = {
            "username": "mitraoutside",
            "email": "outside@example.com",
            "password1": "testpass123",
            "password2": "testpass123",
            "role": "mitra",
            **MITRA_DATA,
            "kota": "Jakarta Selatan",
        }

        response = self.client.post(
            reverse("register"),
            data,
        )

        self.assertEqual(
            response.status_code,
            200,
        )

    def test_mitra_business_fields_required(self):
        from .forms import RegisterForm

        form = RegisterForm(
            data={
                "username": "mitrarequired",
                "email": "required@example.com",
                "password1": "testpass123",
                "password2": "testpass123",
                "role": "mitra",
            }
        )

        self.assertFalse(
            form.is_valid()
        )

    def test_courier_vehicle_data(self):
        data = {
            "username": "couriervehicle",
            "email": "vehicle@example.com",
            "password1": "testpass123",
            "password2": "testpass123",
            "role": "courier",
            "vehicle_type": "motor",
            "plate_number": "B1234XY",
        }

        response = self.client.post(
            reverse("register"),
            data,
        )

        self.assertEqual(
            response.status_code,
            302,
        )

    def test_invalid_plate(self):
        from .forms import RegisterForm

        data = {
            "username": "invalidplate",
            "email": "invalid@example.com",
            "password1": "testpass123",
            "password2": "testpass123",
            "role": "courier",
            "vehicle_type": "motor",
            "plate_number": "INVALID",
        }

        form = RegisterForm(data=data)

        self.assertFalse(
            form.is_valid()
        )


@override_settings(STORAGES=PLAIN_STATIC)
class PublicPagesTests(TestCase):

    def test_home_contains_impact_context(self):
        mitra = make_user("impact_mitra", "mitra")
        today = timezone.localdate()
        PickupSchedule.objects.create(
            mitra=mitra,
            estimated_weight=100,
            actual_weight=Decimal("1250.00"),
            pickup_date=today,
            pickup_time_slot="08:00 - 10:00 WIB",
            status="COMPLETED",
        )
        # Non-completed and null-weight pickups must not be counted.
        PickupSchedule.objects.create(
            mitra=mitra,
            estimated_weight=50,
            actual_weight=Decimal("500.00"),
            pickup_date=today,
            pickup_time_slot="08:00 - 10:00 WIB",
            status="PENDING",
        )
        PickupSchedule.objects.create(
            mitra=mitra,
            estimated_weight=50,
            actual_weight=None,
            pickup_date=today,
            pickup_time_slot="08:00 - 10:00 WIB",
            status="COMPLETED",
        )

        response = self.client.get(reverse("home"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["impact"]["total_waste_kg"], "1.250")
        self.assertEqual(response.context["impact"]["carbon_reduction_kg"], "625")
        self.assertEqual(response.context["impact"]["partner_count"], 1)
        self.assertContains(response, "1.250")
        self.assertContains(response, "625")

    def test_guest_navigation_only_shows_catalog(self):
        response = self.client.get(
            reverse("home")
        )

        self.assertContains(
            response,
            "Katalog",
        )

        self.assertNotContains(
            response,
            "Dashboard Mitra",
        )

        self.assertNotContains(
            response,
            "Dashboard Courier",
        )

        self.assertNotContains(
            response,
            "Rewards",
        )

    def test_role_navigation_preserved(self):
        courier = make_user(
            "navcourier",
            "courier",
        )
        CourierProfile.objects.create(user=courier, is_approved=True)

        self.client.force_login(courier)

        response = self.client.get(
            reverse("home")
        )

        self.assertContains(
            response,
            reverse("courier:show_dashboard"),
        )

        self.client.logout()

        mitra = make_user(
            "navmitra",
            "mitra",
        )

        self.client.force_login(mitra)

        response = self.client.get(
            reverse("home")
        )

        self.assertContains(
            response,
            reverse("mitra_dashboard"),
        )

    def test_login_page(self):
        response = self.client.get(
            reverse("login")
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertContains(
            response,
            "Masuk",
        )

    def test_login_error(self):
        response = self.client.post(
            reverse("login"),
            {
                "username": "doesnotexist",
                "password": "wrongpassword",
            },
        )

        self.assertEqual(
            response.status_code,
            200,
        )

        self.assertContains(
            response,
            "Username atau password salah.",
        )


@override_settings(STORAGES=PLAIN_STATIC)
class LiveImpactAPITests(TestCase):
    def test_live_impact_api_empty_database_returns_zero_metrics(self):
        response = self.client.get(reverse("api_live_impact"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/json")
        payload = response.json()
        self.assertEqual(payload["total_waste_kg"], 0.0)
        self.assertEqual(payload["carbon_reduction_kg"], 0.0)
        self.assertEqual(payload["partner_count"], 0)
        self.assertEqual(payload["completed_pickups"], 0)
        self.assertEqual(payload["points_per_kg"], POINTS_PER_KILOGRAM)
        self.assertEqual(len(payload["monthly"]), 6)
        self.assertTrue(all(item["kg"] == 0 and item["percent"] == 0 for item in payload["monthly"]))

    def test_live_impact_api_aggregates_only_valid_completed_pickups(self):
        mitra = make_user("api_impact_mitra", "mitra")
        make_user("api_impact_consumer", "consumer")
        today = timezone.localdate()
        prev_month = today.replace(day=1) - timedelta(days=1)

        PickupSchedule.objects.create(
            mitra=mitra,
            estimated_weight=20,
            actual_weight=Decimal("10.00"),
            pickup_date=prev_month,
            pickup_time_slot="08:00 - 10:00 WIB",
            status="COMPLETED",
        )
        PickupSchedule.objects.create(
            mitra=mitra,
            estimated_weight=20,
            actual_weight=Decimal("20.50"),
            pickup_date=today,
            pickup_time_slot="10:00 - 12:00 WIB",
            status="COMPLETED",
        )
        # Ignored records
        PickupSchedule.objects.create(
            mitra=mitra,
            estimated_weight=30,
            actual_weight=Decimal("99.00"),
            pickup_date=today,
            pickup_time_slot="10:00 - 12:00 WIB",
            status="IN_PROGRESS",
        )
        PickupSchedule.objects.create(
            mitra=mitra,
            estimated_weight=30,
            actual_weight=None,
            pickup_date=today,
            pickup_time_slot="10:00 - 12:00 WIB",
            status="COMPLETED",
        )

        response = self.client.get(reverse("api_live_impact"))

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["total_waste_kg"], 30.5)
        self.assertEqual(payload["carbon_reduction_kg"], 15.3)
        self.assertEqual(payload["partner_count"], 1)
        self.assertEqual(payload["completed_pickups"], 2)
        self.assertEqual(payload["points_per_kg"], POINTS_PER_KILOGRAM)
        self.assertEqual(len(payload["monthly"]), 6)
        self.assertEqual(payload["monthly"][-1]["kg"], 20.5)
        self.assertEqual(payload["monthly"][-1]["percent"], 100)
        self.assertEqual(payload["monthly"][-2]["kg"], 10)
        self.assertEqual(payload["monthly"][-2]["percent"], 49)


@override_settings(STORAGES=PLAIN_STATIC)
class ProfileWebEditTests(TestCase):
    def setUp(self):
        self.url = reverse("profile")
        self.user = make_user("web_profile_user", "consumer")
        self.user.email = "webuser@example.com"
        self.user.save(update_fields=["email"])

    def test_anonymous_user_is_redirected_to_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response.url)

    def test_get_profile_uses_role_appropriate_template(self):
        self.client.force_login(self.user)
        consumer_res = self.client.get(self.url)
        self.assertEqual(consumer_res.status_code, 200)
        self.assertTemplateUsed(consumer_res, "accounts/profile.html")

        admin = make_user("web_admin_user", "admin")
        admin.email = "admin@example.com"
        admin.save(update_fields=["email"])
        self.client.force_login(admin)
        admin_res = self.client.get(self.url)
        self.assertEqual(admin_res.status_code, 200)
        self.assertTemplateUsed(admin_res, "accounts/admin_profile.html")

    def test_user_can_update_own_account_fields_without_altering_role_profile(self):
        mitra = make_user("web_mitra_user", "mitra")
        mitra.email = "mitra_old@example.com"
        mitra.save(update_fields=["email"])
        mitra_profile = MitraProfile.objects.create(
            user=mitra,
            business_name="Kopi Web",
            kota="Depok",
        )
        other = make_user("untouched_other", "consumer")
        other.email = "other@example.com"
        other.save(update_fields=["email"])

        self.client.force_login(mitra)
        response = self.client.post(
            self.url,
            {
                "username": "  web_mitra_renamed  ",
                "email": "  MITRA_NEW@Example.COM ",
                "first_name": "  Budi ",
                "last_name": " Santoso ",
                "role": "admin",
                "user_id": other.pk,
            },
        )

        self.assertRedirects(response, self.url)
        mitra.refresh_from_db()
        self.assertEqual(mitra.username, "web_mitra_renamed")
        self.assertEqual(mitra.email, "mitra_new@example.com")
        self.assertEqual(mitra.first_name, "Budi")
        self.assertEqual(mitra.last_name, "Santoso")
        mitra.userprofile.refresh_from_db()
        self.assertEqual(mitra.userprofile.role, "mitra")
        mitra_profile.refresh_from_db()
        self.assertEqual(mitra_profile.business_name, "Kopi Web")
        other.refresh_from_db()
        self.assertEqual(other.username, "untouched_other")
        self.assertEqual(other.email, "other@example.com")

    def test_whitespace_username_duplicate_username_and_duplicate_email_are_rejected(self):
        other = make_user("existing_web_user", "consumer")
        other.email = "taken_web@example.com"
        other.save(update_fields=["email"])
        self.client.force_login(self.user)

        whitespace_form = UserAccountEditForm(
            data={
                "username": "   ",
                "email": "webuser@example.com",
                "first_name": "",
                "last_name": "",
            },
            instance=self.user,
        )
        self.assertFalse(whitespace_form.is_valid())
        self.assertIn("username", whitespace_form.errors)

        dup_username_res = self.client.post(
            self.url,
            {
                "username": "EXISTING_WEB_USER",
                "email": "webuser@example.com",
                "first_name": "",
                "last_name": "",
            },
        )
        self.assertEqual(dup_username_res.status_code, 200)
        self.assertContains(dup_username_res, "Username sudah dipakai akun lain.")

        dup_email_res = self.client.post(
            self.url,
            {
                "username": "web_profile_user",
                "email": "TAKEN_WEB@example.com",
                "first_name": "",
                "last_name": "",
            },
        )
        self.assertEqual(dup_email_res.status_code, 200)
        self.assertContains(dup_email_res, "Email sudah dipakai akun lain.")

        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "web_profile_user")
        self.assertEqual(self.user.email, "webuser@example.com")

    def test_post_profile_enforces_csrf(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)

        response = csrf_client.post(
            self.url,
            {
                "username": "csrf_blocked",
                "email": "webuser@example.com",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertEqual(self.user.username, "web_profile_user")
