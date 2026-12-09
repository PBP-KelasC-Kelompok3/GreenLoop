from django.db import migrations

from catalog.migration_compat import EnsureFields


class Migration(migrations.Migration):
    """Repair order columns missing from databases with old migration history."""

    dependencies = [
        ("catalog", "0020_repair_order_payment_status_column"),
    ]

    operations = [
        EnsureFields(
            ("catalog", "Order"),
            (
                "order_id",
                "product",
                "subtotal",
                "shipping_cost",
                "goods_discount",
                "shipping_discount",
                "promotion_discount",
                "promotion_code",
                "checkout_promotion",
                "user_voucher",
                "status",
                "fulfillment_method",
                "pickup_date",
                "payment_status",
                "recipient_name",
                "phone",
                "shipping_address",
                "delivery_latitude",
                "delivery_longitude",
                "destination_id",
                "destination_label",
                "courier_code",
                "courier_name",
                "courier_service",
                "shipping_eta",
                "tracking_number",
                "tracking_simulated",
                "snap_token",
                "stock_reserved",
                "created_at",
            ),
        ),
    ]
