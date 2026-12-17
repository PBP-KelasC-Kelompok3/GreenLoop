from django.db import migrations, models

from catalog.migration_compat import EnsureFields


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0022_merge_20261209_1553"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                EnsureFields(("catalog", "Order"), ("legacy_product_name",)),
            ],
            state_operations=[
                migrations.AddField(
                    model_name="order",
                    name="legacy_product_name",
                    field=models.CharField(
                        blank=True,
                        db_column="product_name",
                        default="",
                        max_length=255,
                    ),
                ),
            ],
        ),
    ]
