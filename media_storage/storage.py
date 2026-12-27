import posixpath
import uuid
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible
from PIL import Image, ImageOps

MAX_IMAGE_SIDE = 1600
# Foto dari beberapa ponsel terbaca sebagai MPO, yaitu JPEG dengan gambar tambahan.
OUTPUT_FORMATS = {'JPEG': 'JPEG', 'MPO': 'JPEG', 'PNG': 'PNG', 'WEBP': 'WEBP'}


def shrink_image(data):
    """Perkecil foto yang terlalu besar; berkas lain dikembalikan apa adanya."""
    try:
        with Image.open(BytesIO(data)) as image:
            output_format = OUTPUT_FORMATS.get(image.format)
            animated = image.format != 'MPO' and getattr(image, 'is_animated', False)
            if not output_format or animated or max(image.size) <= MAX_IMAGE_SIDE:
                return data
            icc_profile = image.info.get('icc_profile')
            resized = ImageOps.exif_transpose(image)
            resized.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            output = BytesIO()
            resized.save(output, output_format, quality=85, icc_profile=icc_profile, exif=b'')
            return output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return data


@deconstructible
class DatabaseMediaStorage(FileSystemStorage):
    """Simpan unggahan di database, karena disk container dibuat ulang setiap deploy.

    Berkas lama dan berkas bawaan repo di MEDIA_ROOT (misalnya sertifikat) tetap
    bisa dibaca dari disk, tetapi berkas baru selalu masuk ke database.
    """

    @staticmethod
    def _files():
        from .models import StoredFile

        return StoredFile.objects

    def get_available_name(self, name, max_length=None):
        # Nama acak: URL foto tidak bisa ditebak dan aman di-cache selamanya.
        directory, filename = posixpath.split(str(name).replace('\\', '/'))
        extension = posixpath.splitext(filename)[1].lower()[:10]
        return posixpath.join(directory, f'{uuid.uuid4().hex}{extension}')

    def _save(self, name, content):
        content.seek(0)
        data = shrink_image(content.read())
        self._files().create(name=name, content=data, size=len(data))
        return name

    def _open(self, name, mode='rb'):
        if mode != 'rb':
            raise ValueError('Berkas unggahan hanya bisa dibuka dengan mode "rb".')
        data = self._files().filter(name=name).values_list('content', flat=True).first()
        if data is None:
            return super()._open(name, mode)
        return ContentFile(bytes(data), name=name)

    def exists(self, name):
        return self._files().filter(name=name).exists() or super().exists(name)

    def size(self, name):
        size = self._files().filter(name=name).values_list('size', flat=True).first()
        return super().size(name) if size is None else size

    def delete(self, name):
        if not name:
            raise ValueError('The name must be given to delete().')
        deleted, _ = self._files().filter(name=name).delete()
        if not deleted:
            super().delete(name)
