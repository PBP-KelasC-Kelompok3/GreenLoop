from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from waste_reward.points import POINTS_PER_KILOGRAM, points_for_weight

# Tarif Waste Points per kilogram (contoh: 58,6 kg x 5 = 293 poin)
POINTS_PER_KG = POINTS_PER_KILOGRAM


def points_for(weight_kg, awarded=None):
    """Poin yang benar-benar masuk ke ledger mitra untuk satu pikap.

    Tarif mengikuti level mitra saat pikap selesai, jadi `awarded`
    (PickupSchedule.points) dipakai bila ada; selain itu tarif dasar.
    """
    return awarded or points_for_weight(weight_kg)

class CourierProfile(models.Model):
    """Data tambahan khusus kurir (satu kurir = satu profil)."""

    # Pilihan jenis armada
    class VehicleType(models.TextChoices):
        PICKUP_BAK = "pickup_bak", "Pickup Bak"
        MOTOR_BOX = "motor_box", "Motor Box"

    # Satu user hanya punya satu profil kurir;
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="courierprofile",
    )
    profile_photo = models.ImageField(upload_to="profile_photos/courier/", blank=True)
    plate_number = models.CharField(max_length=15, blank=True)
    vehicle_type = models.CharField(
        max_length=20,
        choices=VehicleType.choices,
        default=VehicleType.PICKUP_BAK,
    )
    is_on_duty = models.BooleanField(default=False)  # Status "Sedang Bertugas"
    
    # Tambahan status verifikasi admin (False = Menunggu persetujuan, True = Disetujui/Aktif)
    is_approved = models.BooleanField(default=False)

    def __str__(self):
        status = "Aktif" if self.is_approved else "Pending"
        return f"{self.user.username} ({self.plate_number or '-'}) - {status}"


class CourierAssignment(models.Model):
    """Kurir yang ditugaskan ke satu pengajuan penjemputan."""

    pickup_schedule = models.OneToOneField(
        "scheduling.PickupSchedule",
        on_delete=models.CASCADE,
        related_name="courier_assignment",
    )
    courier = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="courier_assignments",
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["assigned_at", "pk"]

    def __str__(self):
        return f"{self.pickup_schedule_id} -> {self.courier.username}"


class WeightLog(models.Model):
    """Satu catatan timbangan hasil penjemputan. Dikelola kurir (CRUD)."""

    # Pemilik catatan; dipakai untuk memastikan kurir hanya melihat datanya sendiri
    courier = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="weight_logs",
    )
    pickup_schedule = models.OneToOneField(
        "scheduling.PickupSchedule", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="weight_log",
    )
    partner_name = models.CharField("Mitra / lokasi", max_length=120)
    collected_at = models.DateField("Tanggal")
    # Berat dengan satu angka di belakang koma, antara 0,1 sampai 5.000 kg
    weight_kg = models.DecimalField(
        "Berat bersih (kg)",
        max_digits=7,
        decimal_places=1,
        validators=[MinValueValidator(Decimal("0.1")), MaxValueValidator(Decimal("5000"))],
    )
    notes = models.CharField("Catatan", max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    # Data terbaru tampil paling atas
    class Meta:
        ordering = ["-collected_at", "-id"]

    def __str__(self):
        return f"{self.partner_name} {self.weight_kg} kg ({self.collected_at})"

    # Poin mengikuti pikap terkait; catatan tanpa pikap memakai tarif dasar
    @property
    def points(self):
        pickup = self.pickup_schedule
        return points_for(self.weight_kg, pickup.points if pickup else None)


class PickupRecord(models.Model):
    """Catatan satu penjemputan milik kurir; dibaca halaman Riwayat Pikap.

    Dibuat saat kurir menekan Mulai Perjalanan (status ongoing) dan diperbarui
    saat Selesai Pikap (status done, lengkap dengan berat aktual).
    """

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Dijadwalkan"
        ONGOING = "ongoing", "Dalam Perjalanan"
        DONE = "done", "Selesai"
        CANCELLED = "cancelled", "Dibatalkan"

    courier = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="pickup_records",
    )
    pickup_schedule = models.OneToOneField(
        "scheduling.PickupSchedule", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="courier_record",
    )
    code = models.CharField("Kode titik", max_length=20)
    date = models.DateField("Tanggal")
    slot = models.CharField("Slot", max_length=20, blank=True)
    partner_name = models.CharField("Mitra", max_length=120)
    area = models.CharField("Area", max_length=200, blank=True)
    est_kg = models.PositiveSmallIntegerField("Estimasi (kg)", default=0)
    actual_kg = models.DecimalField("Berat aktual (kg)", max_digits=7, decimal_places=1, null=True, blank=True)
    vehicle = models.CharField("Armada", max_length=30, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ONGOING)
    note = models.CharField("Catatan", max_length=200, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]
        # Satu titik hanya tercatat sekali per hari untuk satu kurir
        constraints = [
            models.UniqueConstraint(fields=["courier", "date", "code"], name="unique_pickup_per_day"),
        ]

    def __str__(self):
        return f"{self.code} {self.partner_name} ({self.date}, {self.status})"
