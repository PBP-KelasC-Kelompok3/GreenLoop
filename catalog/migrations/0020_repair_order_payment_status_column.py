from django.db import migrations

from catalog.migration_compat import EnsureFields


class Migration(migrations.Migration):
    """Repair PWS databases where migration history omitted this column."""

    dependencies = [
        ("catalog", "0019_remove_seeded_catalog_products"),
    ]

    operations = [
        EnsureFields(("catalog", "Order"), ("payment_status",)),
    ]
