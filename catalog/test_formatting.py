from datetime import date

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from accounts.models import UserProfile
from catalog.models import CartItem, Product
from catalog.templatetags.format_id import rupiah, tanggal
from courier.tests.helpers import PLAIN_STATIC


class FormatFilterTests(SimpleTestCase):
    def test_rupiah_uses_thousand_dots(self):
        self.assertEqual([rupiah(v) for v in (0, 900, 20000, 1250000)], ["0", "900", "20.000", "1.250.000"])
        self.assertEqual(rupiah(None), "0")

    def test_dates_use_indonesian_names(self):
        self.assertEqual(tanggal(date(2026, 12, 25), "D, d M Y"), "Jum, 25 Des 2026")
        self.assertEqual(tanggal(None), "")


@override_settings(STORAGES=PLAIN_STATIC)
class ErrorPageTests(TestCase):
    def test_wrong_role_gets_a_branded_page(self):
        user = User.objects.create_user("kurir_salah", password="x")
        UserProfile.objects.filter(user=user).update(role="unknown")
        self.client.force_login(user)
        response = self.client.get(reverse("katalog:orders"))
        self.assertContains(response, "Halaman pesanan hanya untuk konsumen dan Mitra.", status_code=403)
        self.assertContains(response, "Kembali ke Beranda", status_code=403)

    def test_unknown_address_gets_a_branded_page(self):
        self.assertContains(self.client.get("/tidak-ada/"), "Halaman tidak ditemukan", status_code=404)


@override_settings(STORAGES=PLAIN_STATIC)
class CartCountTests(TestCase):
    def test_saved_cart_is_counted_outside_the_shop_pages(self):
        user = User.objects.create_user("mitra_hitung", password="x")
        UserProfile.objects.filter(user=user).update(role="mitra")
        product = Product.objects.create(name="Sabun", price_b2c=20000, price_b2b=15000, stock=5)
        CartItem.objects.create(user=user, product=product, quantity=3)
        self.client.force_login(user)
        response = self.client.get(reverse("mitra_dashboard"))
        self.assertEqual(response.context["cart_count"], 3)
