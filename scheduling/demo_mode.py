"""Mode demo: melonggarkan aturan jam dan lokasi pickup khusus untuk akun demo.

Aktif hanya untuk username yang ditulis di environment variable DEMO_ACCOUNTS
(dipisah koma). Bila kosong, mode demo mati dan semua akun mengikuti aturan biasa.
"""
from django.conf import settings


def is_demo_user(user):
    return bool(settings.DEMO_ACCOUNTS) and user.username in settings.DEMO_ACCOUNTS


def is_demo_pickup(pickup):
    """Pickup mengikuti aturan demo bila diajukan oleh mitra demo."""
    return bool(settings.DEMO_ACCOUNTS) and is_demo_user(pickup.mitra)
