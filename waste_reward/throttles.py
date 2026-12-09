"""Batas laju (rate limit) API reward untuk Mitra.

Rate ditulis di kelas agar tidak bergantung pada setting global DRF; dihitung
per akun (UserRateThrottle) dan disimpan di cache Django.
"""
from rest_framework.throttling import UserRateThrottle


class RedeemRateThrottle(UserRateThrottle):
    """Tukar voucher: cegah spam tombol / skrip yang menguras poin."""

    scope = 'reward_redeem'
    rate = '10/min'


class VoucherCheckRateThrottle(UserRateThrottle):
    """Cek kode voucher: cegah tebak-tebakan kode secara massal."""

    scope = 'reward_voucher_check'
    rate = '30/min'
