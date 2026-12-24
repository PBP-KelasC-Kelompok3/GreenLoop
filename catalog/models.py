from django.db import models
from django.contrib.auth.models import User
import uuid


class Product(models.Model):
    name = models.CharField(max_length=255)
    category = models.CharField(max_length=80, default='Lainnya')
    description = models.TextField()
    image = models.ImageField(upload_to='product_images/', blank=True, null=True)
    price_b2c = models.IntegerField(help_text="Harga Konsumen Publik (B2C)", default=10000)
    price_b2b = models.IntegerField(help_text="Harga Mitra (B2B)", default=7500)
    stock = models.IntegerField(default=0)
    weight_grams = models.PositiveIntegerField(default=500, help_text="Berat satuan untuk kalkulasi ongkir")

    def __str__(self):
        return self.name

    @property
    def has_photo(self):
        """Foto dianggap ada hanya jika berkasnya masih tersimpan di server."""
        return bool(self.image) and self.image.storage.exists(self.image.name)


class ProductFavorite(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='product_favorites')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='favorites')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=('user', 'product'), name='unique_product_favorite')]
        ordering = ('-created_at',)
class CartItem(models.Model):
    """A user's persistent shopping cart line, shared by the web and mobile APIs."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='catalog_cart_items')
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='cart_items')
    quantity = models.PositiveSmallIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('product__name',)
        constraints = [
            models.UniqueConstraint(fields=('user', 'product'), name='unique_user_cart_product'),
        ]

    def __str__(self):
        return f'{self.user.username}: {self.product.name} ? {self.quantity}'


class CheckoutPromotion(models.Model):
    class Target(models.TextChoices):
        CONSUMER = 'consumer', 'Konsumen'
        MITRA = 'mitra', 'Mitra'
        ALL = 'all', 'Semua'

    class DiscountType(models.TextChoices):
        FIXED = 'fixed', 'Potongan nominal'
        PERCENTAGE = 'percentage', 'Potongan persentase'

    code = models.SlugField(max_length=40, unique=True)
    title = models.CharField(max_length=100)
    description = models.CharField(max_length=180, blank=True)
    target = models.CharField(max_length=12, choices=Target.choices, default=Target.ALL)
    discount_type = models.CharField(max_length=12, choices=DiscountType.choices)
    discount_value = models.PositiveIntegerField()
    maximum_discount = models.PositiveIntegerField(default=0)
    minimum_subtotal = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('-is_active', 'title')

    def discount_for(self, subtotal):
        if self.discount_type == self.DiscountType.PERCENTAGE:
            amount = subtotal * self.discount_value // 100
            if self.maximum_discount:
                amount = min(amount, self.maximum_discount)
        else:
            amount = self.discount_value
        return min(max(amount, 0), subtotal)

    def __str__(self):
        return f'{self.title} ({self.code})'


class Order(models.Model):
    STATUS_CHOICES = (
        ('PENDING', 'Menunggu Pembayaran'),
        ('PAID', 'Dibayar - Sedang Diproses'),
        ('PROCESSING', 'Sedang Disiapkan'),
        ('PACKED', 'Sudah Dikemas'),
        ('READY_FOR_PICKUP', 'Siap Diambil di Pabrik'),
        ('COURIER_BOOKED', 'Siap Diserahkan ke Ekspedisi'),
        ('SHIPPED', 'Dalam Pengiriman'),
        ('DELIVERED', 'Terkirim'),
        ('PICKED_UP', 'Sudah Diambil Mitra'),
        ('CANCELLED', 'Dibatalkan'),
    )

    class FulfillmentMethod(models.TextChoices):
        COURIER = 'courier', 'Dikirim Ekspedisi'
        SELF_PICKUP = 'self_pickup', 'Ambil Sendiri di Pabrik'

    class PaymentStatus(models.TextChoices):
        PENDING = 'PENDING', 'Menunggu Pembayaran'
        PAID = 'PAID', 'Lunas'
        FAILED = 'FAILED', 'Gagal / Kedaluwarsa'
        REFUNDED = 'REFUNDED', 'Dikembalikan'

    order_id = models.CharField(max_length=100, unique=True, default=uuid.uuid4)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True)
    # Keep compatibility with existing deployments whose catalog_order table
    # still has this required legacy column. Current line items live in OrderItem.
    legacy_product_name = models.CharField(
        max_length=255, blank=True, default="", db_column="product_name",
    )
    legacy_quantity = models.PositiveIntegerField(
        default=1, db_column="quantity",
    )
    legacy_unit_price = models.PositiveIntegerField(
        default=0, db_column="unit_price",
    )
    legacy_address = models.CharField(
        max_length=255, default="", db_column="address",
    )
    subtotal = models.PositiveIntegerField(default=0)
    shipping_cost = models.PositiveIntegerField(default=0)
    goods_discount = models.PositiveIntegerField(default=0)
    shipping_discount = models.PositiveIntegerField(default=0)
    promotion_discount = models.PositiveIntegerField(default=0)
    promotion_code = models.CharField(max_length=40, blank=True)
    checkout_promotion = models.ForeignKey(
        CheckoutPromotion, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='orders',
    )
    user_voucher = models.ForeignKey(
        'waste_reward.UserVoucher',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='soap_orders',
    )
    total_amount = models.IntegerField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')
    fulfillment_method = models.CharField(
        max_length=20,
        choices=FulfillmentMethod.choices,
        default=FulfillmentMethod.COURIER,
    )
    pickup_date = models.DateField(null=True, blank=True)
    payment_status = models.CharField(max_length=12, choices=PaymentStatus.choices, default=PaymentStatus.PENDING)
    recipient_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=25, blank=True)
    shipping_address = models.TextField(blank=True)
    delivery_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    delivery_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    destination_id = models.CharField(max_length=30, blank=True)
    destination_label = models.CharField(max_length=200, blank=True)
    courier_code = models.CharField(max_length=30, blank=True)
    courier_name = models.CharField(max_length=60, blank=True)
    courier_service = models.CharField(max_length=80, blank=True)
    shipping_eta = models.CharField(max_length=80, blank=True)
    tracking_number = models.CharField(max_length=100, blank=True)
    tracking_simulated = models.BooleanField(default=False)
    snap_token = models.CharField(max_length=255, blank=True)
    stock_reserved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.order_id} - {self.user.username} - {self.status}"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True)
    product_name = models.CharField(max_length=255)
    unit_price = models.PositiveIntegerField()
    quantity = models.PositiveSmallIntegerField()

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    def __str__(self):
        return f"{self.product_name} × {self.quantity}"


class OrderReview(models.Model):
    """One consumer review per paid order that has been received."""

    order = models.OneToOneField(
        Order,
        on_delete=models.CASCADE,
        related_name='review',
    )
    rating = models.PositiveSmallIntegerField()
    comment = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.order.order_id} - {self.rating}/5"
