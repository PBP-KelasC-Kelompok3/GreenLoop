from django.db import migrations


SEEDED_PRODUCT_NAMES = (
    "Sabun Batang Eco-Enzyme Jeruk Nipis 80 g",
    "Sabun Batang Eco-Enzyme Lemon 80 g",
    "Sabun Batang Eco-Enzyme Serai 80 g",
    "Sabun Batang Eco-Enzyme Lavender 80 g",
    "Sabun Batang Eco-Enzyme Peppermint 80 g",
    "Sabun Batang Eco-Enzyme Kopi 80 g",
    "Sabun Batang Eco-Enzyme Arang Aktif 80 g",
    "Sabun Batang Eco-Enzyme Oat 80 g",
    "Sabun Batang Eco-Enzyme Mawar 80 g",
    "Sabun Batang Eco-Enzyme Tea Tree 80 g",
    "Sabun Batang Eco-Enzyme Calendula 80 g",
    "Sabun Batang Eco-Enzyme Rosemary 80 g",
    "Sabun Batang Eco-Enzyme Green Tea 80 g",
    "Sabun Batang Eco-Enzyme Kelapa 80 g",
    "Sabun Batang Eco-Enzyme Tanpa Pewangi 80 g",
    "Sabun Batang Eco-Enzyme Citrus Mint 80 g",
    "Sabun Batang Eco-Enzyme Kopi Kakao 80 g",
    "Sabun Batang Eco-Enzyme Rice Bran 80 g",
    "Sabun Batang Eco-Enzyme Citrus 100 g",
    "Sabun Batang Eco-Enzyme Travel 40 g",
    "Sabun Cuci Piring Eco-Enzyme Jeruk 500 ml",
    "Sabun Cuci Piring Eco-Enzyme Jeruk 1 L",
    "Sabun Cuci Piring Eco-Enzyme Serai 500 ml",
    "Sabun Cuci Piring Eco-Enzyme Serai 1 L",
    "Sabun Cuci Piring Eco-Enzyme Lemon 500 ml",
    "Sabun Cuci Piring Eco-Enzyme Lemon 1 L",
    "Sabun Cuci Piring Eco-Enzyme Mint 500 ml",
    "Sabun Cuci Piring Eco-Enzyme Mint 1 L",
    "Sabun Cuci Piring Eco-Enzyme Pandan 500 ml",
    "Sabun Cuci Piring Eco-Enzyme Pandan 1 L",
    "Pembersih Serbaguna Eco-Enzyme Citrus 500 ml",
    "Pembersih Serbaguna Eco-Enzyme Citrus 1 L",
    "Pembersih Serbaguna Eco-Enzyme Serai 500 ml",
    "Pembersih Serbaguna Eco-Enzyme Serai 1 L",
    "Pembersih Serbaguna Eco-Enzyme Lavender 500 ml",
    "Pembersih Serbaguna Eco-Enzyme Lavender 1 L",
    "Pembersih Serbaguna Eco-Enzyme Tanpa Pewangi 500 ml",
    "Pembersih Serbaguna Eco-Enzyme Tanpa Pewangi 1 L",
    "Pembersih Lantai Eco-Enzyme Jeruk 500 ml",
    "Pembersih Lantai Eco-Enzyme Jeruk 1 L",
    "Pembersih Lantai Eco-Enzyme Serai 500 ml",
    "Pembersih Lantai Eco-Enzyme Serai 1 L",
    "Pembersih Kaca Eco-Enzyme 500 ml",
    "Pembersih Kamar Mandi Eco-Enzyme 500 ml",
    "Pembersih Dapur Eco-Enzyme 500 ml",
    "Pencuci Buah dan Sayur Eco-Enzyme 500 ml",
    "Paket Sabun Batang Eco-Enzyme Isi 3",
    "Paket Cuci Dapur Eco-Enzyme",
    "Paket Perawatan Rumah Eco-Enzyme",
    "Paket Coba Produk GreenLoop",
)


def remove_seeded_products(apps, schema_editor):
    Product = apps.get_model("catalog", "Product")
    Product.objects.using(schema_editor.connection.alias).filter(
        name__in=SEEDED_PRODUCT_NAMES,
    ).delete()


class Migration(migrations.Migration):
    dependencies = [("catalog", "0018_order_tracking_simulated")]

    operations = [
        migrations.RunPython(remove_seeded_products, migrations.RunPython.noop),
    ]
