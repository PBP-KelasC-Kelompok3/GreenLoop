from django.db import migrations, models

from catalog.migration_compat import AddFieldIfMissing


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0024_order_legacy_quantity_compat"),
    ]

    operations = [
        AddFieldIfMissing(
            "order",
            "legacy_unit_price",
            models.PositiveIntegerField(default=0, db_column="unit_price"),
        ),
    ]
