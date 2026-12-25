import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse

from catalog.models import CartItem, Order, Product


class EmptyCatalogTests(TestCase):
    def test_catalog_starts_empty_until_admin_adds_products(self):
        self.assertFalse(Product.objects.exists())


class ProductPhotoTests(TestCase):
    """Produk tanpa berkas foto harus memakai placeholder, bukan gambar rusak."""

    def setUp(self):
        media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media_root)
        settings_override = override_settings(MEDIA_ROOT=media_root)
        settings_override.enable()
        self.addCleanup(settings_override.disable)

        self.no_photo = Product.objects.create(name="Tanpa Foto", description="-", stock=5)
        self.missing = Product.objects.create(
            name="File Hilang", description="-", stock=5, image="product_images/gone.png")
        self.with_photo = Product.objects.create(name="Ada Foto", description="-", stock=5)
        self.with_photo.image.save("ok.png", ContentFile(b"png"))

    def test_products_api_only_links_photos_that_exist(self):
        products = self.client.get(reverse("katalog:get_products")).json()["products"]
        urls = {product["name"]: product["image_url"] for product in products}

        self.assertIsNone(urls["Tanpa Foto"])
        self.assertIsNone(urls["File Hilang"])
        self.assertTrue(urls["Ada Foto"].endswith(
            reverse("katalog:product_image", args=[self.with_photo.pk])))

    def test_detail_page_shows_placeholder_when_file_is_missing(self):
        response = self.client.get(reverse("katalog:product_detail", args=[self.missing.pk]))

        self.assertContains(response, "Foto produk belum tersedia")
        self.assertNotContains(response, reverse("katalog:product_image", args=[self.missing.pk]))

    def test_cart_hides_missing_photo(self):
        user = get_user_model().objects.create_user("pembeli", password="Safe-test-password-123!")
        user.userprofile.role = "consumer"
        user.userprofile.save(update_fields=["role"])
        CartItem.objects.create(user=user, product=self.missing)
        CartItem.objects.create(user=user, product=self.with_photo)
        self.client.force_login(user)

        response = self.client.get(reverse("katalog:cart"))

        self.assertNotContains(response, reverse("katalog:product_image", args=[self.missing.pk]))
        self.assertContains(response, reverse("katalog:product_image", args=[self.with_photo.pk]))

    def test_public_catalog_loads_icon_font_for_placeholder(self):
        self.assertContains(self.client.get(reverse("katalog:katalog_page")), "bootstrap-icons.css")


class CatalogPageChromeTests(TestCase):
    def _login(self, username, role):
        user = get_user_model().objects.create_user(username, password="Safe-test-password-123!")
        user.userprofile.role = role
        user.userprofile.save(update_fields=["role"])
        self.client.force_login(user)

    def test_mitra_shop_header_is_not_garbled(self):
        self._login("mitra_toko", "mitra")
        response = self.client.get(reverse("katalog:katalog_page"))
        self.assertContains(response, "Harga khusus Mitra B2B · belanja")
        self.assertNotContains(response, "Â")

    def test_every_admin_page_links_to_voucher_reward(self):
        self._login("admin_menu", "admin")
        for name in ("admin_dashboard", "courier:admin_verify_couriers", "katalog:admin_products"):
            with self.subTest(page=name):
                response = self.client.get(reverse(name))
                self.assertContains(response, reverse("waste_reward:admin_vouchers"))


@override_settings(DEBUG=False)
class DeliverySimulationTests(TestCase):
    """Server live berjalan dengan DEBUG=False, jadi simulasi bergantung pada mode demo."""

    def setUp(self):
        User = get_user_model()
        self.order = Order.objects.create(
            user=User.objects.create_user("pembeli"), total_amount=20000,
            status="COURIER_BOOKED", payment_status="PAID",
        )
        self.client.force_login(User.objects.create_superuser("bos"))
        self.url = reverse("katalog:api_admin_simulate_order_delivery", args=[self.order.order_id])

    @override_settings(DEMO_MODE=True)
    def test_demo_mode_delivers_an_order_without_a_waybill(self):
        page = self.client.get(reverse("katalog:admin_orders"))
        self.assertContains(page, "Simulasikan Terkirim (Mode Demo)")
        self.assertEqual(self.client.post(self.url).status_code, 200)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "DELIVERED")
        self.assertTrue(self.order.tracking_number.startswith("DEMO-"))

    @override_settings(DEMO_MODE=True)
    def test_unpaid_order_is_not_delivered(self):
        Order.objects.filter(pk=self.order.pk).update(payment_status="PENDING")
        self.assertEqual(self.client.post(self.url).status_code, 409)

    @override_settings(DEMO_MODE=False)
    def test_simulation_is_refused_outside_demo_mode(self):
        page = self.client.get(reverse("katalog:admin_orders"))
        self.assertNotContains(page, "Mode Demo")
        self.assertEqual(self.client.post(self.url).status_code, 403)
