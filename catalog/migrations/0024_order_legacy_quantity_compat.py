from django.db import migrations, models

from catalog.migration_compat import AddFieldIfMissing


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0023_order_legacy_product_name_compat"),
    ]

    operations = [
        AddFieldIfMissing(
            "order",
            "legacy_quantity",
            models.PositiveIntegerField(default=1, db_column="quantity"),
        ),
    ]
