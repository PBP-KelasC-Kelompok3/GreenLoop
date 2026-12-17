from django.db import migrations, models

from catalog.migration_compat import AddFieldIfMissing


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0025_order_legacy_unit_price_compat"),
    ]

    operations = [
        AddFieldIfMissing(
            "order",
            "legacy_address",
            models.CharField(max_length=255, default="", db_column="address"),
        ),
    ]
