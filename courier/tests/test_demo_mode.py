"""Tes mode demo: semua akun bisa menjalankan alur pickup penuh di luar jam dan lokasi."""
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
from courier.dispatch import dispatch_pending_pickups, dispatch_pickup
from courier.maps import RoutingError
from courier.models import CourierAssignment, CourierProfile
from courier.tests.helpers import PLAIN_STATIC, make_approved_courier, make_user
from scheduling.models import MitraProfile, PickupSchedule
from scheduling.pickup_expiry import expire_missed_pickups

MORNING_SLOT = "08:00 - 10:00 WIB"
FAR_AWAY = {"lat": "-6.2000", "lng": "106.8000"}  # Jakarta, di luar Depok
BANDUNG = (-6.9175, 107.6191)


def make_mitra(username, latitude=-6.3700, longitude=106.8250):
    user = make_user(username, role="mitra")
    MitraProfile.objects.create(
        user=user, business_name=f"Kafe {username}", kota="Depok",
        latitude=latitude, longitude=longitude, location_locked=True,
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


@override_settings(STORAGES=PLAIN_STATIC, DEMO_MODE=True)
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
        self.mitra = make_mitra("mitra_bandung", *BANDUNG)
        self.courier = make_courier("kurir_a")
        self.admin = make_user("bos", role="admin", is_staff=True, is_superuser=True)

    def book(self, user, day=None):
        self.client.force_login(user)
        return self.client.post("/api/pickups/", {
            "waste_type": "MIXED_ORGANIC", "estimated_weight": "10",
            "pickup_date": (day or timezone.localdate()).isoformat(),
            "pickup_time_slot": MORNING_SLOT, "armada": "Motor Box",
            "waste_photo": photo(),
        })

    def pickup(self, mitra=None, day=None, **extra):
        return PickupSchedule.objects.create(
            mitra=mitra or self.mitra, estimated_weight=10, armada="Motor Box",
            pickup_date=day or timezone.localdate(),
            pickup_time_slot=MORNING_SLOT, **{"status": "APPROVED", **extra},
        )

    def run_courier(self, courier, pk):
        self.client.force_login(courier)
        started = self.client.post(f"/api/courier/route/{pk}/start/")
        self.assertEqual(started.status_code, 200, started.content)
        finished = self.client.post(f"/api/courier/route/{pk}/finish/", {"weight_kg": "9.5", **FAR_AWAY})
        self.assertEqual(finished.status_code, 200, finished.content)
        pickup = PickupSchedule.objects.get(pk=pk)
        self.assertEqual((pickup.status, pickup.points), ("COMPLETED", 47))

    def test_full_flow_outside_depok_outside_slot_repeatedly(self):
        # Lebih dari tiga kali: batas tiga titik per rute tidak boleh menghentikan demo.
        for _ in range(5):
            booked = self.book(self.mitra)
            self.assertEqual(booked.status_code, 201, booked.content)
            pk = booked.json()["pickup"]["id"]
            self.client.force_login(self.admin)
            approved = self.client.post(f"/api/admin/pickups/{pk}/review/", {"action": "approve"})
            self.assertEqual(approved.status_code, 200, approved.content)
            self.assertEqual(CourierAssignment.objects.get(pickup_schedule_id=pk).courier, self.courier)
            self.client.force_login(self.courier)
            plan = self.client.get("/api/courier/route/data/", FAR_AWAY).json()["plan"]
            self.assertTrue(next(s for s in plan["stops"] if s["id"] == pk)["isDemo"])
            self.assertEqual((plan["boundary"], plan["locationNote"]), ([], None))
            self.assertIsNotNone(plan["origin"])
            self.run_courier(self.courier, pk)

    def test_unfinished_far_apart_pickups_all_get_a_courier(self):
        for i in range(5):
            result = dispatch_pickup(self.pickup(make_mitra(f"m{i}", -6.2 - i, 106.8)))
            self.assertIsNotNone(result.assignment, result.reason)

    def test_finish_works_without_gps_but_still_needs_start(self):
        pickup = self.pickup()
        dispatch_pickup(pickup)
        self.client.force_login(self.courier)
        url = f"/api/courier/route/{pickup.pk}"
        self.assertEqual(self.client.post(f"{url}/finish/", {"weight_kg": "9"}).status_code, 400)
        self.assertEqual(self.client.post(f"{url}/start/").status_code, 200)
        self.assertEqual(self.client.post(f"{url}/finish/", {"weight_kg": "9"}).status_code, 200)

    def test_pickup_for_a_later_date_can_be_run_now(self):
        pickup = self.pickup(day=timezone.localdate() + timedelta(days=3))
        dispatch_pickup(pickup)
        self.client.force_login(self.courier)
        stop = self.client.get("/api/courier/route/data/").json()["plan"]["stops"][0]
        self.assertTrue(stop["slot"].endswith("· 08.00–10.00"), stop["slot"])
        self.run_courier(self.courier, pickup.pk)

    def test_any_courier_can_take_a_waiting_pickup(self):
        pickup = self.pickup()
        dispatch_pickup(pickup)
        other = make_courier("kurir_b")
        self.client.force_login(other)
        taken = self.client.post("/api/courier/route/demo/take/")
        self.assertEqual(taken.status_code, 200, taken.content)
        self.assertEqual([s["id"] for s in taken.json()["plan"]["stops"]], [pickup.pk])
        self.run_courier(other, pickup.pk)
        self.assertEqual(CourierAssignment.objects.get(pickup_schedule=pickup).courier, other)

    def test_taken_pickup_stays_and_admin_shows_the_same_courier(self):
        pickup = self.pickup()
        dispatch_pickup(pickup)
        other = make_courier("kurir_b")
        CourierProfile.objects.filter(user=other).update(is_on_duty=False)
        self.client.force_login(other)
        self.assertEqual(self.client.post("/api/courier/route/demo/take/").status_code, 200)

        def assert_admin_shows_other():
            # Membuka halaman admin juga menjalankan penugasan otomatis.
            self.client.force_login(self.admin)
            self.assertContains(self.client.get("/scheduling/admin-panel/"), "Kurir: <strong>kurir_b</strong>")
            rows = self.client.get("/api/admin/pickups/").json()["results"]
            self.assertEqual([r["courier_name"] for r in rows if r["id"] == pickup.pk], ["kurir_b"])
            self.assertEqual(CourierAssignment.objects.get(pickup_schedule=pickup).courier, other)

        assert_admin_shows_other()
        self.run_courier(other, pickup.pk)
        assert_admin_shows_other()

    def test_taking_a_pickup_puts_the_courier_on_duty_so_it_is_not_reassigned(self):
        pickup = self.pickup()
        dispatch_pickup(pickup)
        other = make_courier("kurir_b")
        CourierProfile.objects.filter(user=other).update(is_on_duty=False)
        self.client.force_login(other)
        self.assertEqual(self.client.post("/api/courier/route/demo/take/").status_code, 200)
        self.assertTrue(CourierProfile.objects.get(user=other).is_on_duty)
        dispatch_pending_pickups()
        self.assertEqual(CourierAssignment.objects.get(pickup_schedule=pickup).courier, other)

    def test_nothing_to_take_leaves_duty_unchanged(self):
        CourierProfile.objects.filter(user=self.courier).update(is_on_duty=False)
        self.client.force_login(self.courier)
        self.assertEqual(self.client.post("/api/courier/route/demo/take/").status_code, 404)
        self.assertFalse(CourierProfile.objects.get(user=self.courier).is_on_duty)

    def test_take_ignores_pending_running_and_finished_pickups(self):
        for status in ("PENDING", "IN_PROGRESS", "COMPLETED"):
            row = self.pickup(status=status)
            CourierAssignment.objects.create(pickup_schedule=row, courier=self.courier)
        self.client.force_login(make_courier("kurir_b"))
        response = self.client.post("/api/courier/route/demo/take/")
        self.assertEqual(response.status_code, 404)
        self.assertIn("setujui dari akun Admin", response.json()["errors"]["__all__"][0])

    def test_unapproved_courier_and_other_roles_cannot_take(self):
        self.pickup()
        newcomer = make_courier("kurir_baru")
        CourierProfile.objects.filter(user=newcomer).update(is_approved=False)
        for user in (newcomer, self.mitra):
            self.client.force_login(user)
            self.assertEqual(self.client.post("/api/courier/route/demo/take/").status_code, 403)

    def test_past_dates_are_still_rejected_and_expired(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        self.assertEqual(self.book(self.mitra, yesterday).status_code, 400)
        pickup = self.pickup(day=yesterday)
        self.assertEqual(expire_missed_pickups(), [pickup.pk])

    def test_mitra_can_save_a_location_outside_depok(self):
        user = make_mitra("mitra_baru")  # titik lama di Depok, sudah dikunci
        self.client.force_login(user)
        response = self.client.patch(
            "/api/auth/profile/", {"latitude": BANDUNG[0], "longitude": BANDUNG[1]},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(MitraProfile.objects.get(user=user).latitude, BANDUNG[0])
        invalid = self.client.patch(
            "/api/auth/profile/", {"latitude": 95, "longitude": 107}, content_type="application/json",
        )
        self.assertEqual(invalid.status_code, 400)

    def test_route_header_counts_a_pickup_for_tomorrow(self):
        self.client.force_login(self.courier)
        self.assertContains(self.client.get("/courier/route/"), 'Ditugaskan: <span id="route-total">0</span> penjemputan · Selesai: <span id="route-completed">0</span>')
        dispatch_pickup(self.pickup(day=timezone.localdate() + timedelta(days=1)))
        self.assertContains(self.client.get("/courier/route/"), 'Ditugaskan: <span id="route-total">1</span> penjemputan · Selesai: <span id="route-completed">0</span>')

    def test_missing_photo_files_show_a_placeholder(self):
        pickup = self.pickup(waste_photo="pickup_photos/sudah-hilang.png", status="CANCELLED")
        self.client.force_login(self.admin)
        page = self.client.get("/scheduling/admin-panel/")
        self.assertContains(page, "Foto sudah tidak tersedia")
        self.assertNotContains(page, f"/pickup/{pickup.pk}/foto/")
        self.client.force_login(self.mitra)
        self.assertNotContains(self.client.get("/scheduling/pickup/history/"), "sudah-hilang.png")
        with patch("django.core.files.storage.FileSystemStorage.exists", return_value=True):
            self.client.force_login(self.admin)
            self.assertContains(self.client.get("/scheduling/admin-panel/"), f"/pickup/{pickup.pk}/foto/")

    def test_pages_say_demo_mode_and_show_the_buttons(self):
        self.client.force_login(self.courier)
        self.assertContains(self.client.get("/courier/route/"), "Ambil Penjemputan (Mode Demo)")
        self.client.force_login(self.mitra)
        for url in ("/mitra/dashboard/", "/mitra/profile/"):
            page = self.client.get(url, follow=True)
            if page.status_code == 200:
                self.assertNotContains(page, "khusus wilayah Kota Depok")

    @override_settings(DEMO_MODE=False)
    def test_field_rules_return_when_switched_off(self):
        self.assertEqual(self.book(self.mitra).status_code, 400)
        self.assertEqual(dispatch_pickup(self.pickup(status="APPROVED")).reason, "outside_area")
        depok = make_mitra("mitra_depok")
        pickup = self.pickup(depok, status="SCHEDULED")
        CourierAssignment.objects.create(pickup_schedule=pickup, courier=self.courier)
        self.client.force_login(self.courier)
        self.assertEqual(self.client.post("/api/courier/route/demo/take/").status_code, 403)
        self.assertEqual(self.client.post(f"/api/courier/route/{pickup.pk}/start/").status_code, 409)
        pickup.refresh_from_db()
        self.assertEqual(pickup.status, "CANCELLED")
        self.assertNotContains(self.client.get("/courier/route/"), "Mode demo aktif")

    def test_profile_tells_the_app_about_demo_mode(self):
        self.client.force_login(self.mitra)
        for on in (True, False):
            with override_settings(DEMO_MODE=on):
                self.assertIs(self.client.get("/api/auth/profile/").json()["is_demo"], on)


class SeederTests(TestCase):
    def test_first_run_on_empty_database_succeeds(self):
        call_command("seed_initial_data", verbosity=0)
        self.assertEqual(UserProfile.objects.filter(role="mitra").count(), 20)
        self.assertEqual(PickupSchedule.objects.filter(status="COMPLETED").count(), 4)
