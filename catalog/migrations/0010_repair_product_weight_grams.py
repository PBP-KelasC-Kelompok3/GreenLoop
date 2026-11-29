from django.db import migrations
from catalog.migration_compat import EnsureFields


class Migration(migrations.Migration):
    dependencies = [
        ('catalog', '0009_alter_order_status'),
    ]

    operations = [
        EnsureFields(('catalog', 'Product'), ('weight_grams',)),
    ]
