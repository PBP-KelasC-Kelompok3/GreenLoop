"""Tes mode demo: alur pickup penuh di luar jam dan lokasi, hanya untuk akun demo."""
from datetime import datetime, time, timedelta
from io import BytesIO
from unittest.mock import patch

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from accounts.models import UserProfile
from courier.dispatch import dispatch_pickup
from courier.maps import RoutingError
from courier.models import CourierAssignment, CourierProfile
from courier.tests.helpers import PLAIN_STATIC, make_approved_courier, make_user
from scheduling.models import MitraProfile, PickupSchedule
from scheduling.pickup_expiry import expire_missed_pickups

MORNING_SLOT = "08:00 - 10:00 WIB"
FAR_AWAY = {"lat": "-6.2000", "lng": "106.8000"}  # Jakarta, di luar Depok


def make_mitra(username):
    user = make_user(username, role="mitra")
    MitraProfile.objects.create(
        user=user, business_name=f"Kafe {username}", kota="Depok",
        latitude=-6.3700, longitude=106.8250, location_locked=True,
    )
    return user


def make_courier(username):
    user = make_approved_courier(username)
    CourierProfile.objects.filter(user=user).update(
        is_on_duty=True, vehicle_type=CourierProfile.VehicleType.PICKUP_BAK,
    )
    return user


def photo():
    buffer = BytesIO()
    Image.new("RGB", (4, 4), "green").save(buffer, "PNG")
    return SimpleUploadedFile("limbah.png", buffer.getvalue(), content_type="image/png")


@override_settings(STORAGES=PLAIN_STATIC, DEMO_ACCOUNTS=frozenset({"demo_mitra", "demo_kurir"}))
class DemoModeTests(TestCase):
    """Jam server dibuat 20.00, saat semua slot hari ini sudah berakhir."""

    def setUp(self):
        cache.clear()
        night = timezone.make_aware(datetime.combine(timezone.localdate(), time(20, 0)))
        for p in (
            patch("django.utils.timezone.now", return_value=night),
            patch("courier.maps._fetch_json", side_effect=RoutingError("offline")),
            patch("courier.route_views.current_weather", return_value=None),
            patch("django.core.files.storage.FileSystemStorage._save", return_value="pickup_photos/x.png"),
        ):
            p.start()
            self.addCleanup(p.stop)
        self.demo_mitra = make_mitra("demo_mitra")
        self.real_mitra = make_mitra("asli_mitra")
        # Kurir asli dibuat lebih dulu supaya urutan dispatch biasa akan memilihnya.
        self.real_courier = make_courier("asli_kurir")
        self.demo_courier = make_courier("demo_kurir")
        self.admin = make_user("bos", role="admin", is_staff=True, is_superuser=True)

    def book(self, user, day=None):
        self.client.force_login(user)
        return self.client.post("/api/pickups/", {
            "waste_type": "MIXED_ORGANIC", "estimated_weight": "10",
            "pickup_date": (day or timezone.localdate()).isoformat(),
            "pickup_time_slot": MORNING_SLOT, "armada": "Motor Box",
            "waste_photo": photo(),
        })

    def pickup(self, mitra, day=None, **extra):
        return PickupSchedule.objects.create(
            mitra=mitra, estimated_weight=10, armada="Motor Box",
            pickup_date=day or timezone.localdate(),
            pickup_time_slot=MORNING_SLOT, **{"status": "APPROVED", **extra},
        )

    def run_full_flow(self):
        booked = self.book(self.demo_mitra)
        self.assertEqual(booked.status_code, 201, booked.content)
        pk = booked.json()["pickup"]["id"]

        self.client.force_login(self.admin)
        approved = self.client.post(f"/api/admin/pickups/{pk}/review/", {"action": "approve"})
        self.assertEqual(approved.status_code, 200, approved.content)
        self.assertEqual(CourierAssignment.objects.get(pickup_schedule_id=pk).courier, self.demo_courier)

        self.client.force_login(self.demo_courier)
        plan = self.client.get("/api/courier/route/data/").json()["plan"]
        self.assertTrue(next(s for s in plan["stops"] if s["id"] == pk)["isDemo"])
        started = self.client.post(f"/api/courier/route/{pk}/start/")
        self.assertEqual(started.status_code, 200, started.content)
        finished = self.client.post(f"/api/courier/route/{pk}/finish/", {"weight_kg": "9.5", **FAR_AWAY})
        self.assertEqual(finished.status_code, 200, finished.content)

        pickup = PickupSchedule.objects.get(pk=pk)
        self.assertEqual((pickup.status, pickup.points), ("COMPLETED", 47))

    def test_full_flow_works_outside_slot_and_far_away_repeatedly(self):
        # Lebih dari tiga kali: batas tiga titik per rute tidak boleh menghentikan gladi demo.
        for _ in range(5):
            self.run_full_flow()

    def test_demo_finish_works_without_gps_but_still_needs_start(self):
        pickup = self.pickup(self.demo_mitra)
        dispatch_pickup(pickup)
        self.client.force_login(self.demo_courier)
        url = f"/api/courier/route/{pickup.pk}"
        self.assertEqual(self.client.post(f"{url}/finish/", {"weight_kg": "9"}).status_code, 400)
        self.assertEqual(self.client.post(f"{url}/start/").status_code, 200)
        self.assertEqual(self.client.post(f"{url}/finish/", {"weight_kg": "9"}).status_code, 200)

    def test_real_mitra_keeps_normal_rules(self):
        self.assertEqual(self.book(self.real_mitra).status_code, 400)
        pickup = self.pickup(self.real_mitra, status="SCHEDULED")
        CourierAssignment.objects.create(pickup_schedule=pickup, courier=self.real_courier)
        self.client.force_login(self.real_courier)
        self.assertEqual(self.client.post(f"/api/courier/route/{pickup.pk}/start/").status_code, 409)
        pickup.refresh_from_db()
        self.assertEqual(pickup.status, "CANCELLED")

    def test_real_pickup_never_goes_to_demo_courier(self):
        CourierProfile.objects.filter(user=self.real_courier).update(is_on_duty=False)
        result = dispatch_pickup(self.pickup(self.real_mitra))
        self.assertEqual((result.assignment, result.reason), (None, "no_available_courier"))

    def test_past_dates_are_still_rejected_and_expired(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        self.assertEqual(self.book(self.demo_mitra, yesterday).status_code, 400)
        pickup = self.pickup(self.demo_mitra, yesterday)
        self.assertEqual(expire_missed_pickups(), [pickup.pk])

    @override_settings(DEMO_ACCOUNTS=frozenset())
    def test_off_by_default_for_the_same_accounts(self):
        self.assertEqual(self.book(self.demo_mitra).status_code, 400)
        pickup = self.pickup(self.demo_mitra)
        self.assertEqual(expire_missed_pickups(), [pickup.pk])

    def test_profile_tells_the_app_which_accounts_are_demo(self):
        for user, expected in ((self.demo_mitra, True), (self.real_mitra, False)):
            self.client.force_login(user)
            self.assertIs(self.client.get("/api/auth/profile/").json()["is_demo"], expected)


class SeederTests(TestCase):
    def test_first_run_on_empty_database_succeeds(self):
        call_command("seed_initial_data", verbosity=0)
        self.assertEqual(UserProfile.objects.filter(role="mitra").count(), 20)
        self.assertEqual(PickupSchedule.objects.filter(status="COMPLETED").count(), 4)
