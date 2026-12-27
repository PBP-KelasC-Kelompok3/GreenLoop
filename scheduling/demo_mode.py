"""Mode demo: semua akun bisa mencoba alur pickup sampai selesai tanpa syarat lapangan.

Selama aktif, slot hari ini selalu terbuka, titik jemput boleh di luar Depok, dan
kurir bisa menyelesaikan pikap tanpa berada di lokasi. Aktif secara default;
matikan dengan environment variable DEMO_MODE=false.
"""
from django.conf import settings


def demo_mode_enabled():
    return settings.DEMO_MODE


def demo_mode(request):
    """Context processor: `demo_mode` untuk semua template."""
    return {"demo_mode": demo_mode_enabled()}
