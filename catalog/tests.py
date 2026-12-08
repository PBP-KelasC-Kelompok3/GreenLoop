from django.test import TestCase

from catalog.models import Product


class EmptyCatalogTests(TestCase):
    def test_catalog_starts_empty_until_admin_adds_products(self):
        self.assertFalse(Product.objects.exists())
