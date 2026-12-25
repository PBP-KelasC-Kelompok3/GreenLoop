from django.db import models
from django.utils.functional import cached_property
from django.contrib.auth.models import User
from django.core.validators import MaxValueValidator, MinValueValidator


class PickupSchedule(models.Model):

    STATUS_CHOICES = [
        ('PENDING', 'Menunggu Verifikasi'),
        ('APPROVED', 'Disetujui'),
        ('REJECTED', 'Ditolak'),
        ('SCHEDULED', 'Dijadwalkan'),
        ('IN_PROGRESS', 'Dalam Perjalanan'),
        ('COMPLETED', 'Selesai'),
        ('CANCELLED', 'Dibatalkan'),
    ]

    WASTE_TYPE_CHOICES = [
        ('ORGANIC_FOOD', 'Sisa Makanan / Dapur'),
        ('COFFEE_GROUNDS', 'Ampas Kopi'),
        ('FRUIT_VEG', 'Sisa Buah & Sayur'),
        ('MIXED_ORGANIC', 'Organik Campuran'),
    ]

    ARMADA_CHOICES = [
        ('Motor Box', 'Motor Box'),
        ('Pickup Bak', 'Pickup Bak'),
    ]

    mitra = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='pickup_schedules'
    )

    waste_type = models.CharField(
        max_length=30,
        choices=WASTE_TYPE_CHOICES,
        default='MIXED_ORGANIC'
    )
    waste_types = models.JSONField(default=list, blank=True)

    estimated_weight = models.FloatField(
        validators=[
            MinValueValidator(
                5,
                message='Minimal berat satu pengajuan adalah 5 kg.',
            ),
            MaxValueValidator(
                120,
                message='Maksimal berat satu pengajuan adalah 120 kg. Pisahkan menjadi beberapa penjemputan.',
            ),
        ],
        help_text="Berat limbah 5-120 kg per pengajuan"
    )

    pickup_date = models.DateField()

    pickup_time_slot = models.CharField(max_length=50)

    # Pilihan Armada Pengangkut
    armada = models.CharField(
        max_length=50, 
        choices=ARMADA_CHOICES, 
        default='Pickup Bak',
        verbose_name="Jenis Armada"
    )

    waste_photo = models.ImageField(
        upload_to='pickup_photos/',
        blank=True,
        null=True,
        help_text="Foto kondisi sampah organik"
    )

    notes = models.TextField(blank=True, null=True)

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='PENDING'
    )
    cancellation_reason = models.CharField(max_length=240, blank=True, default='')

    created_at = models.DateTimeField(auto_now_add=True)
    
    # Berat Aktual dari kurir (cukup ditulis sekali saja dengan max_length & max_digits yang benar)
    actual_weight = models.DecimalField(
        max_digits=6, 
        decimal_places=2, 
        null=True, 
        blank=True, 
        verbose_name="Berat Aktual (kg)"
    )

    points = models.IntegerField(default=0, verbose_name="Poin Diperoleh")

    # Kolom untuk file sertifikat milestone
    certificate = models.FileField(
        upload_to='certificates/',
        blank=True,
        null=True,
        verbose_name="Sertifikat Kontribusi"
    )

    class Meta:
        ordering = ['-pickup_date', '-created_at']

    def get_waste_type_display(self):
        labels = dict(self.WASTE_TYPE_CHOICES)
        selected = self.waste_types or [self.waste_type]
        return ', '.join(labels.get(code, code) for code in selected)

    def save(self, *args, **kwargs):
        if not self.waste_types:
            self.waste_types = [self.waste_type]
        super().save(*args, **kwargs)

    @cached_property
    def has_waste_photo(self):
        """Foto dianggap ada hanya jika berkasnya masih tersimpan di server."""
        return bool(self.waste_photo) and self.waste_photo.storage.exists(self.waste_photo.name)

    def __str__(self):
        return f"{self.mitra.username} - {self.pickup_date} ({self.get_status_display()})"

class MitraProfile(models.Model):
    JENIS_USAHA_CHOICES = [
        ('Kafe / Coffee Shop', 'Kafe / Coffee Shop'),
        ('Restoran', 'Restoran'),
        ('Hotel', 'Hotel'),
        ('Katering', 'Katering'),
        ('Lainnya', 'Lainnya'),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    profile_photo = models.ImageField(upload_to='profile_photos/mitra/', blank=True)
    business_name = models.CharField(max_length=150, verbose_name="Nama Usaha", blank=True, null=True)
    business_type = models.CharField(max_length=50, choices=JENIS_USAHA_CHOICES, blank=True, null=True)
    pic_name = models.CharField(max_length=100, verbose_name="Nama Penanggung Jawab", blank=True, null=True)
    phone_number = models.CharField(max_length=20, verbose_name="No. WhatsApp", blank=True, null=True)
    operational_hours = models.CharField(max_length=50, verbose_name="Jam Operasional", blank=True, null=True)

    # Wilayah Penjemputan (diisi otomatis dari titik peta)
    provinsi = models.CharField(max_length=100, blank=True, null=True)
    kota = models.CharField(max_length=100, blank=True, null=True)
    kecamatan = models.CharField(max_length=100, blank=True, null=True)
    kelurahan = models.CharField(max_length=100, blank=True, null=True)
    address_detail = models.TextField(verbose_name="Alamat Detail", blank=True, null=True)

    # Titik koordinat penjemputan
    latitude = models.FloatField(blank=True, null=True)
    longitude = models.FloatField(blank=True, null=True)
    location_locked = models.BooleanField(default=False)   # True = lokasi sudah permanen

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Profil {self.business_name or self.user.username}"

    courier_notes = models.TextField(verbose_name="Catatan untuk Kurir", blank=True, null=True)
