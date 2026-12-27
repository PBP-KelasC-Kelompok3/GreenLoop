from django.db.models import Sum
from django.utils.functional import SimpleLazyObject

from .models import CartItem


def _count(request):
    raw_cart = request.session.get("catalog_cart", {})
    count = 0
    if isinstance(raw_cart, dict):
        for quantity in raw_cart.values():
            try:
                count += max(0, int(quantity))
            except (TypeError, ValueError):
                continue
    # Keranjang akun yang sudah masuk disimpan di database, bukan di session
    if request.user.is_authenticated:
        saved = CartItem.objects.filter(user=request.user, product__stock__gt=0).aggregate(total=Sum("quantity"))
        count += saved["total"] or 0
    return count


def cart_count(request):
    return {"cart_count": SimpleLazyObject(lambda: _count(request))}
