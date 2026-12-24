import shutil
import tempfile
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from catalog.models import Product
from courier.models import CourierProfile
from media_storage.links import absolute_media_url
from media_storage.models import StoredFile
from media_storage.storage import MAX_IMAGE_SIDE


def image_bytes(size=(40, 30), image_format='JPEG', **options):
    output = BytesIO()
    Image.new('RGB', size, 'green').save(output, image_format, **options)
    return output.getvalue()


class DatabaseMediaStorageTests(TestCase):
    def setUp(self):
        self.media_root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media_root)
        override.enable()
        self.addCleanup(override.disable)

    def _user(self, username, role, **extra):
        user = get_user_model().objects.create_user(username, password='Safe-test-password-123!', **extra)
        user.userprofile.role = role
        user.userprofile.save(update_fields=['role'])
        return user

    def _files_on_disk(self):
        return [path for path in self.media_root.rglob('*') if path.is_file()]

    def test_product_photo_survives_a_wiped_media_folder(self):
        admin = get_user_model().objects.create_superuser('admin1', password='Safe-test-password-123!')
        self.client.force_login(admin)
        photo = image_bytes()

        self.client.post(reverse('katalog:add_admin_product'), {
            'name': 'Sabun', 'category': 'Sabun', 'description': 'Wangi',
            'price_b2c': 10000, 'price_b2b': 8000, 'stock': 3, 'weight_grams': 500,
            'image': SimpleUploadedFile('sabun.jpg', photo, 'image/jpeg'),
        })
        self.assertEqual(self._files_on_disk(), [])
        shutil.rmtree(self.media_root)  # yang terjadi pada disk container saat deploy

        product = Product.objects.get()
        response = self.client.get(reverse('katalog:product_image', args=[product.pk]))
        self.assertEqual(b''.join(response.streaming_content), photo)
        listed = self.client.get(reverse('katalog:get_products')).json()['products'][0]
        self.assertIsNotNone(listed['image_url'])

    def test_new_courier_photo_replaces_the_old_one_and_loads_without_login(self):
        courier = self._user('kurir1', 'courier')
        CourierProfile.objects.update_or_create(user=courier, defaults={'is_approved': True})
        self.client.force_login(courier)
        url = reverse('courier:update_profile_photo')

        self.client.post(url, {'profile_photo': SimpleUploadedFile('a.jpg', image_bytes(), 'image/jpeg')})
        response = self.client.post(
            url, {'profile_photo': SimpleUploadedFile('b.png', image_bytes(image_format='PNG'), 'image/png')})

        self.assertEqual(StoredFile.objects.count(), 1)
        self.client.logout()
        photo = self.client.get(response.json()['photo_url'])
        self.assertEqual(photo.status_code, 200)
        self.assertEqual(photo['Content-Type'], 'image/png')

    def test_large_photo_is_shrunk_and_turned_upright_without_gps(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # foto diambil miring
        exif.get_ifd(0x8825)[1] = 'S'
        name = default_storage.save(
            'pickup_photos/besar.jpg', ContentFile(image_bytes((4000, 3000), exif=exif)))

        with Image.open(default_storage.open(name)) as image:
            self.assertEqual(max(image.size), MAX_IMAGE_SIDE)
            self.assertLess(image.width, image.height)
            self.assertFalse(image.getexif())

    def test_files_already_on_disk_can_still_be_read(self):
        folder = self.media_root / 'certificates'
        folder.mkdir()
        (folder / 'Certificate.png').write_bytes(b'sertifikat')

        self.assertTrue(default_storage.exists('certificates/Certificate.png'))
        self.assertEqual(default_storage.open('certificates/Certificate.png').read(), b'sertifikat')

    def test_names_are_random_and_missing_or_outside_files_are_not_served(self):
        name = default_storage.save('pickup_photos/sampah.jpg', ContentFile(b'x'))

        self.assertNotIn('sampah', name)
        self.assertEqual(self.client.get('/media/pickup_photos/sampah.jpg').status_code, 404)
        self.assertIn(self.client.get('/media/../manage.py').status_code, (400, 404))

    def test_non_image_is_downloaded_instead_of_opened(self):
        name = default_storage.save('certificates/x.html', ContentFile(b'<script></script>'))

        response = self.client.get(settings.MEDIA_URL + name)

        self.assertEqual(response['Content-Type'], 'application/octet-stream')
        self.assertIn('attachment', response['Content-Disposition'])

    def test_photo_links_use_https_only_on_the_deployment(self):
        request = RequestFactory().get('/')
        self.assertEqual(absolute_media_url(request, '/media/a.jpg'), 'http://testserver/media/a.jpg')
        with override_settings(IS_DEPLOYMENT=True):
            self.assertEqual(absolute_media_url(request, '/media/a.jpg'), 'https://testserver/media/a.jpg')
