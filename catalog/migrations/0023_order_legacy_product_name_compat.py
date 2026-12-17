from django.db import migrations, models

from catalog.migration_compat import AddFieldIfMissing


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0022_merge_20261209_1553"),
    ]

    operations = [
        AddFieldIfMissing(
            "order",
            "legacy_product_name",
            models.CharField(
                blank=True,
                db_column="product_name",
                default="",
                max_length=255,
            ),
        ),
    ]
