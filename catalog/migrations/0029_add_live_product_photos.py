from pathlib import Path

from django.core.files.base import ContentFile
from django.db import migrations

PHOTO_DIR = Path(__file__).parent / "product_photos"

# (id, nama, harga konsumen, berkas). Hanya produk yang ketiganya cocok yang diisi,
# jadi database lain yang memakai id sama untuk produk berbeda tidak tersentuh.
PRODUCT_PHOTOS = (
    (1, "Sabun", 10000, "1-sabun-10rb.jpg"),
    (52, "sabun", 40000, "2-sabun-40rb.jpg"),
    (54, "Sabun Ecoenzyme", 20000, "3-eco-20rb.jpg"),
    (53, "Sabun Ecoenzyme", 45000, "4-eco-45rb.jpg"),
)


def add_photos(apps, schema_editor):
    Product = apps.get_model("catalog", "Product")
    products = Product.objects.using(schema_editor.connection.alias)
    for product_id, name, price, filename in PRODUCT_PHOTOS:
        product = products.filter(pk=product_id, name=name, price_b2c=price).first()
        if product is None:
            continue
        if product.image and product.image.storage.exists(product.image.name):
            continue  # admin sudah memasang foto yang berfungsi
        product.image.save(filename, ContentFile((PHOTO_DIR / filename).read_bytes()), save=False)
        product.save(update_fields=["image"])


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0028_indonesian_status_labels"),
        ("media_storage", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(add_photos, migrations.RunPython.noop),
    ]
