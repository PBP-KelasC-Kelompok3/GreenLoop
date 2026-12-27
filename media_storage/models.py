from django.db import models


class StoredFile(models.Model):
    """Isi satu berkas unggahan. Disimpan di database supaya tidak hilang saat deploy."""

    name = models.CharField(max_length=255, unique=True)
    content = models.BinaryField()
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name
