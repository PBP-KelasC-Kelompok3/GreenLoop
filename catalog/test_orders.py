from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from catalog.models import CartItem, Order, Product
from waste_reward.models import RewardVoucher, UserVoucher


class FakeResponse:
    def __init__(self, body, status_code=200):
        self.body = body
        self.status_code = status_code

    def json(self):
        return self.body


NOT_FOUND = FakeResponse({"status_code": "404", "status_message": "Transaction doesn't exist."}, 404)
PENDING = FakeResponse({"status_code": "201", "transaction_status": "pending"})
PAID = FakeResponse({"status_code": "200", "transaction_status": "settlement"})
SNAP_CANCELED = FakeResponse({"canceled_at": "2026-12-25T06:00:00.000Z"})


@override_settings(MIDTRANS_SERVER_KEY="kunci-tes", MIDTRANS_IS_PRODUCTION=False)
class OrderPaymentTests(TestCase):
    def setUp(self):
        self.user = self.make_user("mitra_toko", "mitra")
        self.product = Product.objects.create(
            name="Sabun", description="-", stock=5, price_b2c=20000, price_b2b=15000)
        self.client.force_login(self.user)

    def make_user(self, username, role):
        user = get_user_model().objects.create_user(username, password="Safe-test-password-123!")
        user.userprofile.role = role
        user.userprofile.save(update_fields=["role"])
        return user

    def make_voucher(self, value_label):
        voucher = RewardVoucher.objects.create(
            code="potongan", title="Potongan", kind="discount", value_label=value_label, points_cost=20)
        return UserVoucher.objects.create(
            user=self.user, voucher=voucher, points_spent=20,
            expires_at=timezone.now() + timedelta(days=30))

    def checkout(self, voucher_code=""):
        CartItem.objects.create(user=self.user, product=self.product, quantity=1)
        pickup_date = timezone.localdate() + timedelta(days=1)
        if pickup_date.weekday() == 6:
            pickup_date += timedelta(days=1)
        with patch("catalog.services.requests.post",
                   return_value=FakeResponse({"token": "tok-1"}, 201)) as post:
            response = self.client.post(reverse("katalog:create_order"), {
                "fulfillment_method": "self_pickup",
                "recipient_name": "Budi",
                "phone": "081234567890",
                "pickup_date": pickup_date.isoformat(),
                "voucher_code": voucher_code,
            })
        return response, post

    def cancel(self, order, get, post=None):
        with patch("catalog.services.requests.get", **get) as status_call, \
                patch("catalog.services.requests.post", **(post or {})) as cancel_call:
            response = self.client.post(reverse("katalog:cancel_order", args=[order.order_id]))
        order.refresh_from_db()
        self.product.refresh_from_db()
        return response, status_call, cancel_call

    def test_voucher_covering_whole_order_is_paid_without_midtrans(self):
        response, post = self.checkout(self.make_voucher("Rp20.000").code)

        self.assertEqual(response.status_code, 201)
        post.assert_not_called()
        body = response.json()
        self.assertTrue(body["paid"])
        self.assertEqual(body["snap_url"], "")
        order = Order.objects.get()
        self.assertEqual((order.total_amount, order.payment_status, order.status), (0, "PAID", "PAID"))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 4)

    def test_order_with_remaining_total_still_goes_to_midtrans(self):
        response, post = self.checkout(self.make_voucher("Rp10.000").code)

        self.assertFalse(response.json()["paid"])
        self.assertTrue(response.json()["snap_url"].endswith("/tok-1"))
        self.assertEqual(post.call_args.kwargs["json"]["transaction_details"]["gross_amount"], 5000)

    def test_cancel_before_choosing_payment_restores_stock_and_voucher(self):
        voucher = self.make_voucher("Rp10.000")
        self.checkout(voucher.code)
        order = Order.objects.get()

        response, _, post = self.cancel(order, {"return_value": NOT_FOUND}, {"return_value": SNAP_CANCELED})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(post.call_args.args[0].endswith("/snap/v1/transactions/tok-1/cancel"))
        self.assertEqual((order.status, order.payment_status), ("CANCELLED", "FAILED"))
        self.assertEqual(self.product.stock, 5)
        voucher.refresh_from_db()
        self.assertIsNone(voucher.used_at)

    def test_cancel_pending_transaction_uses_midtrans_cancel(self):
        self.checkout()
        order = Order.objects.get()

        response, _, post = self.cancel(order, {"return_value": PENDING}, {
            "return_value": FakeResponse({"status_code": "200", "transaction_status": "cancel"})})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(post.call_args.args[0].endswith(f"/v2/{order.order_id}/cancel"))
        self.assertEqual(self.product.stock, 5)

    def test_cancel_refused_when_midtrans_says_paid(self):
        self.checkout()
        order = Order.objects.get()

        response, _, post = self.cancel(order, {"return_value": PAID})

        self.assertEqual(response.status_code, 409)
        post.assert_not_called()
        self.assertEqual((order.status, order.payment_status), ("PAID", "PAID"))
        self.assertEqual(self.product.stock, 4)

    def test_order_stays_open_when_midtrans_cannot_confirm(self):
        self.checkout()
        order = Order.objects.get()
        denied = FakeResponse({"error_messages": ["Transaction is on progress"]}, 400)
        unauthorized = FakeResponse({"status_code": "401"}, 401)

        for get, post in (
            ({"return_value": NOT_FOUND}, {"return_value": denied}),
            ({"return_value": unauthorized}, {"return_value": SNAP_CANCELED}),
        ):
            with self.subTest(get=get):
                response, _, _ = self.cancel(order, get, post)
                self.assertEqual(response.status_code, 502)
                self.assertEqual(order.status, "PENDING")
                self.assertEqual(self.product.stock, 4)

    def test_cancelling_twice_does_not_restore_stock_twice(self):
        self.checkout()
        order = Order.objects.get()
        self.cancel(order, {"return_value": NOT_FOUND}, {"return_value": SNAP_CANCELED})

        response, status_call, _ = self.cancel(order, {"return_value": NOT_FOUND})

        self.assertEqual(response.status_code, 200)
        status_call.assert_not_called()
        self.assertEqual(self.product.stock, 5)

    def test_other_users_cannot_cancel(self):
        self.checkout()
        order = Order.objects.get()
        self.client.force_login(self.make_user("orang_lain", "consumer"))

        response, _, _ = self.cancel(order, {"return_value": NOT_FOUND})

        self.assertEqual(response.status_code, 404)
        self.assertEqual(order.status, "PENDING")

    def simulate(self, order):
        return self.client.post(reverse("katalog:simulate_order_payment", args=[order.order_id]))

    @override_settings(DEMO_MODE=True)
    def test_demo_mode_pays_an_order_without_midtrans(self):
        self.checkout()
        order = Order.objects.get()
        self.assertContains(
            self.client.get(reverse("katalog:order_tracking", args=[order.order_id])),
            "Simulasikan Pembayaran (Mode Demo)")
        self.assertTrue(self.client.get(reverse("katalog:get_orders")).json()[0]["can_simulate_payment"])

        with patch("catalog.services.requests.get") as get, patch("catalog.services.requests.post") as post:
            self.assertEqual(self.simulate(order).status_code, 200)
        get.assert_not_called()
        post.assert_not_called()

        order.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual((order.payment_status, order.status, order.stock_reserved), ("PAID", "PAID", False))
        self.assertEqual(self.product.stock, 4)
        self.assertFalse(self.client.get(reverse("katalog:get_orders")).json()[0]["can_simulate_payment"])

    @override_settings(DEMO_MODE=True)
    def test_cancelled_or_foreign_orders_cannot_be_simulated(self):
        self.checkout()
        order = Order.objects.get()
        Order.objects.filter(pk=order.pk).update(status="CANCELLED", payment_status="FAILED")
        self.assertEqual(self.simulate(order).status_code, 409)
        self.client.force_login(self.make_user("orang_lain", "consumer"))
        self.assertEqual(self.simulate(order).status_code, 404)

    def test_simulation_is_refused_with_real_money_or_without_demo_mode(self):
        self.checkout()
        order = Order.objects.get()
        for demo, production in ((False, False), (True, True)):
            with override_settings(DEMO_MODE=demo, MIDTRANS_IS_PRODUCTION=production):
                self.assertEqual(self.simulate(order).status_code, 403)
                self.assertNotContains(
                    self.client.get(reverse("katalog:order_tracking", args=[order.order_id])),
                    "Simulasikan Pembayaran")
        order.refresh_from_db()
        self.assertEqual(order.payment_status, "PENDING")
