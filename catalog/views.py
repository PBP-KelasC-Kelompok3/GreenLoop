import json
import logging
import mimetypes
import re
from datetime import time
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Avg, Count, F, FloatField, IntegerField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.http import FileResponse, Http404, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from accounts.permissions import can_manage_greenloop
from media_storage.links import absolute_media_url
from scheduling.demo_mode import demo_mode_enabled
from waste_reward.models import UserVoucher
from waste_reward.services import VoucherUnavailable, apply_voucher_at_checkout

from .forms import CheckoutForm, ProductForm
from .models import CartItem, CheckoutPromotion, Order, OrderItem, OrderReview, Product, ProductFavorite
from .services import (
    ServiceError,
    calculate_shipping as get_shipping_options,
    cancel_payment,
    create_snap_token,
    fetch_transaction_status,
    geocode_address,
    search_destinations,
    snap_redirect_url,
    snap_js_url,
    track_waybill,
    valid_notification_signature,
)

checkout_logger = logging.getLogger('catalog.checkout')


def _log_checkout_errors(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        try:
            return view(request, *args, **kwargs)
        except Exception:
            checkout_logger.exception(
                'Unhandled checkout error for user_id=%s',
                getattr(getattr(request, 'user', None), 'pk', None),
            )
            return JsonResponse(
                {'error': 'Terjadi kesalahan server saat membuat pesanan. Silakan coba lagi.'},
                status=500,
            )
    return wrapped


def is_mitra(role):
    return role == "mitra"


def _user_is_mitra(user):
    profile = getattr(user, "userprofile", None) if user.is_authenticated else None
    return bool(profile and is_mitra(profile.role))


def _is_catalog_admin(user):
    return can_manage_greenloop(user)


def _can_shop(user):
    profile = getattr(user, "userprofile", None) if user.is_authenticated else None
    return bool(profile and profile.role in ("consumer", "mitra") and not _is_catalog_admin(user))


def _unit_price(user, product):
    return product.price_b2b if _user_is_mitra(user) else product.price_b2c


def _merge_session_cart(request):
    """Move any legacy browser-session cart into the signed-in user's database cart."""
    raw_cart = request.session.get("catalog_cart", {})
    if not isinstance(raw_cart, dict):
        request.session["catalog_cart"] = {}
        return
    if raw_cart:
        with transaction.atomic():
            for raw_product_id, raw_quantity in raw_cart.items():
                try:
                    product_id = int(raw_product_id)
                    quantity = int(raw_quantity)
                except (TypeError, ValueError):
                    continue
                if quantity <= 0:
                    continue
                product = Product.objects.filter(pk=product_id).first()
                if product is None or product.stock <= 0:
                    continue
                item, created = CartItem.objects.get_or_create(
                    user=request.user,
                    product=product,
                    defaults={"quantity": min(quantity, product.stock, 99)},
                )
                if not created:
                    item.quantity = min(item.quantity + quantity, product.stock, 99)
                    item.save(update_fields=["quantity", "updated_at"])
    request.session["catalog_cart"] = {}


def _cart(request):
    if not request.user.is_authenticated or not _can_shop(request.user):
        return {"items": [], "subtotal": 0, "weight_grams": 0, "count": 0}
    _merge_session_cart(request)
    cart_items = CartItem.objects.filter(user=request.user).select_related("product")
    lines = []
    subtotal = 0
    weight_grams = 0
    for item in cart_items:
        product = item.product
        if product.stock <= 0:
            item.delete()
            continue
        quantity = min(item.quantity, product.stock, 99)
        if quantity != item.quantity:
            item.quantity = quantity
            item.save(update_fields=["quantity", "updated_at"])
        unit_price = _unit_price(request.user, product)
        line_total = unit_price * quantity
        lines.append({
            "product": product,
            "quantity": quantity,
            "unit_price": unit_price,
            "line_total": line_total,
        })
        subtotal += line_total
        weight_grams += product.weight_grams * quantity
    return {
        "items": lines,
        "subtotal": subtotal,
        "weight_grams": weight_grams,
        "count": sum(line["quantity"] for line in lines),
    }


def _page_context(request, **extra):
    context = {
        "base_template": "scheduling/mitra_base.html" if _user_is_mitra(request.user) else "base.html",
        "cart_count": _cart(request)["count"] if _can_shop(request.user) else 0,
        "is_mitra": _user_is_mitra(request.user),
        "is_admin": _is_catalog_admin(request.user),
        "can_shop": _can_shop(request.user),
        "is_authenticated": request.user.is_authenticated,
        "midtrans_client_key": settings.MIDTRANS_CLIENT_KEY,
        "snap_js_url": snap_js_url(),
    }
    context.update(extra)
    return context


def _json_body(request):
    try:
        return json.loads(request.body or b"{}")
    except (TypeError, ValueError):
        return None


def katalog_page(request):
    if _is_catalog_admin(request.user):
        return redirect("katalog:admin_products")
    return render(request, "catalog/katalog.html", _page_context(request))


@login_required
def admin_products_page(request):
    if not _is_catalog_admin(request.user):
        raise PermissionDenied("Halaman ini hanya untuk Admin.")
    products = Product.objects.order_by("name")
    product_rows = [{"product": product, "form": ProductForm(instance=product)} for product in products]
    return render(request, "catalog/admin_products.html", {
        "product_rows": product_rows,
        "form": ProductForm(),
    })


@login_required
@require_POST
def add_admin_product(request):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat menambah produk.")
    form = ProductForm(request.POST, request.FILES)
    if form.is_valid():
        product = form.save()
        messages.success(request, f"Produk {product.name} berhasil ditambahkan ke katalog.")
    else:
        messages.error(request, "Produk belum tersimpan. Periksa kembali semua field dan foto.")
    return redirect("katalog:admin_products")


@login_required
@require_POST
def update_admin_product(request, product_id):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat mengubah produk.")
    product = get_object_or_404(Product, pk=product_id)
    form = ProductForm(request.POST, request.FILES, instance=product)
    if form.is_valid():
        form.save()
        messages.success(request, f"Produk {product.name} berhasil diperbarui.")
    else:
        messages.error(request, f"Produk {product.name} belum berubah. Periksa kembali field dan foto.")
    return redirect("katalog:admin_products")


@login_required
@require_POST
def delete_admin_product(request, product_id):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat menghapus produk.")
    product = get_object_or_404(Product, pk=product_id)
    product_name = product.name
    image_name = product.image.name if product.image else None
    image_storage = product.image.storage if product.image else None
    product.delete()
    if image_name:
        image_storage.delete(image_name)
    messages.success(request, f"Produk {product_name} berhasil dihapus.")
    return redirect("katalog:admin_products")


def catalog_preview(request):
    if not _is_catalog_admin(request.user):
        raise PermissionDenied("Pratinjau katalog ini hanya tersedia untuk Admin.")
    return render(request, "catalog/admin_preview.html", _page_context(
        request,
        is_admin=True,
        is_preview=True,
        is_mitra=False,
        can_shop=False,
    ))


def product_detail_preview(request, product_id):
    if not _is_catalog_admin(request.user):
        raise PermissionDenied("Pratinjau produk ini hanya tersedia untuk Admin.")
    product = get_object_or_404(Product, pk=product_id)
    return render(request, "catalog/admin_preview_detail.html", _page_context(
        request,
        product=product,
        price=product.price_b2c,
        is_admin=True,
        is_preview=True,
        is_mitra=False,
        can_shop=False,
    ))


def product_detail(request, product_id):
    if _is_catalog_admin(request.user):
        return redirect("katalog:admin_products")
    product = get_object_or_404(Product, pk=product_id)
    is_favorited = request.user.is_authenticated and ProductFavorite.objects.filter(user=request.user, product=product).exists()
    reviews = (
        OrderReview.objects
        .filter(order__items__product_id=product.pk, order__user__userprofile__role="consumer")
        .select_related("order__user")
        .order_by("-created_at")
        .distinct()[:20]
    )
    review_rows = list(reviews)
    average_rating = round(sum(row.rating for row in review_rows) / len(review_rows), 1) if review_rows else None
    return render(request, "catalog/product_detail.html", _page_context(
        request,
        product=product,
        price=_unit_price(request.user, product),
        form=ProductForm(),
        is_admin=_is_catalog_admin(request.user),
        is_favorited=is_favorited,
        reviews=review_rows,
        average_rating=average_rating,
        review_count=len(review_rows),
    ))


@login_required
def cart_page(request):
    if not _can_shop(request.user):
        if _is_catalog_admin(request.user):
            return redirect("admin_dashboard")
        raise PermissionDenied("Silakan masuk sebagai konsumen atau Mitra untuk berbelanja.")
    cart = _cart(request)
    return render(request, "catalog/cart.html", _page_context(request, **cart))


@login_required
def checkout_page(request):
    if not _can_shop(request.user):
        if _is_catalog_admin(request.user):
            return redirect("admin_dashboard")
        raise PermissionDenied("Silakan masuk sebagai konsumen atau Mitra untuk checkout.")
    cart = _cart(request)
    if not cart["items"]:
        messages.info(request, "Tambahkan produk ke keranjang sebelum checkout.")
        return redirect("katalog:cart")
    return render(request, "catalog/checkout.html", _page_context(
        request,
        **cart,
        form=CheckoutForm(),
        checkout_config={
            "subtotal": cart["subtotal"],
            "count": cart["count"],
            "isMitra": _user_is_mitra(request.user),
            "geocodeUrl": reverse("katalog:geocode_address"),
            "promotionsUrl": reverse("katalog:promotions_api"),
            "searchDestinationsUrl": reverse("katalog:search_destinations"),
            "calculateShippingUrl": reverse("katalog:calculate_shipping"),
            "createOrderUrl": reverse("katalog:create_order"),
        },
        vouchers=UserVoucher.objects.filter(
            user=request.user,
            used_at__isnull=True,
            expires_at__gt=timezone.now(),
        ).select_related("voucher") if _user_is_mitra(request.user) else [],
    ))


def _delivery_simulation_enabled():
    return settings.DEBUG or demo_mode_enabled()


def _payment_simulation_enabled():
    """Hanya di mode demo dengan Midtrans sandbox; uang sungguhan tidak pernah disimulasikan."""
    return demo_mode_enabled() and not settings.MIDTRANS_IS_PRODUCTION


@login_required
def admin_orders_page(request):
    if not _is_catalog_admin(request.user):
        raise PermissionDenied("Halaman ini hanya untuk Admin.")
    orders = Order.objects.select_related("user").prefetch_related("items__product").order_by("-created_at")
    for order in orders:
        if order.status == "PAID":
            order.next_admin_status = "PROCESSING"
        elif order.status == "PROCESSING":
            order.next_admin_status = "PACKED"
        elif order.status == "PACKED":
            order.next_admin_status = "READY_FOR_PICKUP" if order.fulfillment_method == Order.FulfillmentMethod.SELF_PICKUP else "COURIER_BOOKED"
        elif order.status in {"COURIER_BOOKED", "SHIPPED"}:
            # Carrier acceptance and delivery come from tracking scans.
            order.next_admin_status = ""
        elif order.status == "READY_FOR_PICKUP":
            order.next_admin_status = "PICKED_UP"
        else:
            order.next_admin_status = ""
        order.next_admin_label = dict(Order.STATUS_CHOICES).get(order.next_admin_status, "")
    return render(request, "catalog/admin_orders.html", _page_context(
        request, orders=orders, allow_delivery_simulation=_delivery_simulation_enabled(),
    ))


@login_required
@require_GET
def admin_orders_api(request):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat melihat pesanan.")
    orders = Order.objects.select_related("user").prefetch_related("items").order_by("-created_at")
    return JsonResponse({"results": [{
        "order_id": order.order_id,
        "username": order.user.username,
        "buyer_name": order.recipient_name or order.user.get_full_name() or order.user.username,
        "payment_status": order.payment_status,
        "status": order.status,
        "fulfillment_method": order.fulfillment_method,
        "amount": order.total_amount,
        "courier_name": order.courier_name,
        "courier_service": order.courier_service,
        "tracking_number": order.tracking_number,
        "tracking_simulated": order.tracking_simulated,
        "shipping_address": order.shipping_address,
        "destination_label": order.destination_label,
        "delivery_latitude": str(order.delivery_latitude) if order.delivery_latitude is not None else None,
        "delivery_longitude": str(order.delivery_longitude) if order.delivery_longitude is not None else None,
        "pickup_date": order.pickup_date.isoformat() if order.pickup_date else None,
        "created_at": order.created_at.isoformat(),
        "items": [{"name": item.product_name, "quantity": item.quantity} for item in order.items.all()],
    } for order in orders]})


@login_required
@require_POST
def simulate_admin_order_delivery_api(request, order_id):
    """Mark a courier order delivered without a real carrier scan (demo mode)."""
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat menjalankan simulasi pengiriman.")
    if not _delivery_simulation_enabled():
        return JsonResponse({"detail": "Simulasi pengiriman hanya aktif di mode demo."}, status=403)

    order = get_object_or_404(Order, order_id=order_id)
    if order.payment_status != Order.PaymentStatus.PAID:
        return JsonResponse({"detail": "Pesanan harus sudah dibayar sebelum status pengiriman disimulasikan."}, status=409)
    if order.fulfillment_method == Order.FulfillmentMethod.SELF_PICKUP:
        return JsonResponse({"detail": "Pesanan ambil sendiri tidak memiliki status ekspedisi."}, status=409)
    if order.status not in {"COURIER_BOOKED", "SHIPPED", "DELIVERED"}:
        return JsonResponse({"detail": "Pesanan belum siap diserahkan ke ekspedisi."}, status=409)

    if order.status != "DELIVERED" or not order.tracking_simulated:
        order.status = "DELIVERED"
        order.tracking_simulated = True
        order.tracking_number = order.tracking_number or f"DEMO-{order.pk:06d}"
        order.save(update_fields=["status", "tracking_simulated", "tracking_number"])
    return JsonResponse({
        "detail": "Simulasi selesai: pesanan ditandai terkirim dan diterima.",
        "status": order.status,
        "simulated": True,
    })


@login_required
@require_POST
def update_admin_order_api(request, order_id):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat memperbarui pesanan.")
    order = get_object_or_404(Order, order_id=order_id)
    body = _json_body(request) or {}
    new_status = (request.POST.get("status") or body.get("status") or order.status).strip()
    tracking_number = (request.POST.get("tracking_number") or body.get("tracking_number") or order.tracking_number).strip()
    allowed_next = {
        "PAID": "PROCESSING",
        "PROCESSING": "PACKED",
        "PACKED": "READY_FOR_PICKUP" if order.fulfillment_method == Order.FulfillmentMethod.SELF_PICKUP else "COURIER_BOOKED",
        "READY_FOR_PICKUP": "PICKED_UP",
    }
    if order.status == "COURIER_BOOKED" and new_status == "SHIPPED":
        if not tracking_number:
            return JsonResponse({"detail": "Masukkan nomor resi JNE/J&T sebelum memulai pelacakan."}, status=400)
        new_status = "COURIER_BOOKED"
    if new_status in {"SHIPPED", "DELIVERED"} and new_status != order.status:
        return JsonResponse({"detail": "Status pengiriman diperbarui dari scan resmi ekspedisi, bukan secara manual."}, status=400)
    if new_status != order.status and allowed_next.get(order.status) != new_status:
        return JsonResponse({"detail": "Status pesanan hanya dapat maju sesuai urutan proses."}, status=400)
    if order.status == "COURIER_BOOKED" and not tracking_number:
        return JsonResponse({"detail": "Simpan nomor resi dari JNE/J&T untuk mulai pelacakan."}, status=400)
    order.status = new_status
    order.tracking_number = tracking_number
    order.save(update_fields=["status", "tracking_number"])
    return JsonResponse({"detail": "Status pesanan diperbarui.", "status": order.status})


@login_required
@require_POST
def update_admin_order(request, order_id):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat memperbarui pesanan.")
    order = get_object_or_404(Order, order_id=order_id)
    new_status = request.POST.get("status", order.status)
    tracking_number = request.POST.get("tracking_number", "").strip()
    allowed_next = {
        "PAID": "PROCESSING",
        "PROCESSING": "PACKED",
        "PACKED": "READY_FOR_PICKUP" if order.fulfillment_method == Order.FulfillmentMethod.SELF_PICKUP else "COURIER_BOOKED",
        "READY_FOR_PICKUP": "PICKED_UP",
    }
    if order.status == "COURIER_BOOKED" and new_status == "SHIPPED":
        if not tracking_number:
            messages.error(request, "Masukkan nomor resi JNE/J&T untuk mulai pelacakan.")
            return redirect("katalog:admin_orders")
        new_status = "COURIER_BOOKED"
    if new_status in {"SHIPPED", "DELIVERED"} and new_status != order.status:
        messages.error(request, "Status pengiriman diambil dari scan resmi ekspedisi; status ini tidak dapat diubah manual.")
        return redirect("katalog:admin_orders")
    if new_status != order.status and allowed_next.get(order.status) != new_status:
        messages.error(request, "Status pesanan hanya dapat maju sesuai urutan proses.")
        return redirect("katalog:admin_orders")
    if new_status not in (order.status, *allowed_next.values()):
        messages.error(request, "Status pembayaran atau pesanan ini tidak dapat diubah dari halaman ini.")
        return redirect("katalog:admin_orders")
    order.status = new_status
    order.tracking_number = tracking_number
    order.save(update_fields=["status", "tracking_number"])
    message = (
        "Nomor resi tersimpan. Status akan bergerak mengikuti scan resmi ekspedisi."
        if order.status == "COURIER_BOOKED" and order.tracking_number
        else f"Pesanan {order.order_id[:12]} berhasil diperbarui."
    )
    messages.success(request, message)
    return redirect("katalog:admin_orders")


@login_required
@require_POST
def submit_order_review(request, order_id):
    if not _can_shop(request.user) or _user_is_mitra(request.user):
        return HttpResponseForbidden("Ulasan hanya tersedia untuk akun Konsumen.")
    order = get_object_or_404(Order, order_id=order_id, user=request.user)
    if order.payment_status != Order.PaymentStatus.PAID or order.status not in {"DELIVERED", "PICKED_UP"}:
        messages.error(request, "Ulasan bisa diberikan setelah pesanan diterima.")
        return redirect("katalog:orders")
    if hasattr(order, "review"):
        messages.info(request, "Pesanan ini sudah memiliki ulasan.")
        return redirect("katalog:orders")
    try:
        rating = int(request.POST.get("rating", ""))
    except (TypeError, ValueError):
        rating = 0
    comment = request.POST.get("comment", "").strip()
    if rating not in range(1, 6) or len(comment) > 500:
        messages.error(request, "Pilih rating 1 sampai 5 bintang dan pastikan ulasan maksimal 500 karakter.")
        return redirect("katalog:orders")
    OrderReview.objects.create(order=order, rating=rating, comment=comment)
    messages.success(request, "Terima kasih! Ulasanmu sekarang tampil di detail produk terkait.")
    return redirect("katalog:orders")


@login_required
def orders_page(request):
    if not _can_shop(request.user):
        if _is_catalog_admin(request.user):
            return redirect("admin_dashboard")
        raise PermissionDenied("Halaman pesanan hanya untuk konsumen dan Mitra.")
    orders = Order.objects.filter(user=request.user).prefetch_related("items").select_related("review").order_by("-created_at")
    return render(request, "catalog/orders.html", _page_context(request, orders=orders))


@login_required
def order_tracking(request, order_id):
    if not _can_shop(request.user):
        if _is_catalog_admin(request.user):
            return redirect("admin_dashboard")
        raise PermissionDenied("Halaman pesanan hanya untuk konsumen dan Mitra.")
    order = get_object_or_404(
        Order.objects.prefetch_related("items"),
        order_id=order_id,
        user=request.user,
    )
    is_pickup = order.fulfillment_method == Order.FulfillmentMethod.SELF_PICKUP
    packed = order.status in ("PACKED", "COURIER_BOOKED", "SHIPPED", "DELIVERED", "READY_FOR_PICKUP", "PICKED_UP")
    if is_pickup:
        steps = [
            ("Pesanan dibuat", True, "bag"),
            ("Pembayaran berhasil", order.payment_status == Order.PaymentStatus.PAID, "payment"),
            ("Pesanan dikemas", packed, "package"),
            ("Siap diambil", order.status in ("READY_FOR_PICKUP", "PICKED_UP"), "store"),
            ("Sudah diambil", order.status == "PICKED_UP", "check"),
        ]
    else:
        steps = [
            ("Pesanan dibuat", True, "bag"),
            ("Pembayaran berhasil", order.payment_status == Order.PaymentStatus.PAID, "payment"),
            ("Pesanan dikemas", packed, "package"),
            ("Pengiriman diatur", order.status in ("COURIER_BOOKED", "SHIPPED", "DELIVERED"), "truck"),
            ("Dipindai dan dijemput ekspedisi", order.status in ("SHIPPED", "DELIVERED"), "scan"),
            ("Pesanan diterima", order.status == "DELIVERED", "home"),
        ]
    current_index = next((index for index, (_, complete, _) in enumerate(steps) if not complete), len(steps) - 1)
    steps = [
        (label, complete, icon, index == current_index and order.status != "CANCELLED")
        for index, (label, complete, icon) in enumerate(steps)
    ]
    return render(request, "catalog/order_tracking.html", _page_context(
        request,
        order=order,
        steps=steps,
        allow_payment_simulation=_payment_simulation_enabled(),
        show_payment_celebration=(request.GET.get("celebration") == "1" and order.payment_status == Order.PaymentStatus.PAID),
    ))


@require_GET
def product_image(request, product_id):
    """Serve public catalog images on deployments without a MEDIA web server."""
    product = get_object_or_404(Product, pk=product_id)
    if not product.image:
        raise Http404("Foto produk tidak tersedia.")
    try:
        image = product.image.open("rb")
    except (OSError, ValueError):
        raise Http404("File foto produk tidak ditemukan.")
    content_type = mimetypes.guess_type(product.image.name)[0] or "application/octet-stream"
    response = FileResponse(image, content_type=content_type)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "public, max-age=86400"
    return response

@require_GET
def get_products(request):
    search = request.GET.get("search", "").strip()
    sort = request.GET.get("sort", "popular")
    paid_items = (
        OrderItem.objects
        .filter(product_id=OuterRef("pk"), order__payment_status=Order.PaymentStatus.PAID)
        .exclude(order__status="CANCELLED")
        .order_by()
        .values("product_id")
        .annotate(total=Sum("quantity"))
        .values("total")[:1]
    )
    completed_reviews = (
        OrderReview.objects
        .filter(
            order__items__product_id=OuterRef("pk"),
            order__payment_status=Order.PaymentStatus.PAID,
            order__status__in=("DELIVERED", "PICKED_UP"),
        )
        .order_by()
        .values("order__items__product_id")
    )
    average_rating = completed_reviews.annotate(value=Avg("rating")).values("value")[:1]
    rating_count = completed_reviews.annotate(value=Count("pk", distinct=True)).values("value")[:1]
    products = Product.objects.filter(name__icontains=search).annotate(
        favorite_count=Count("favorites", distinct=True),
        sold_count=Coalesce(Subquery(paid_items, output_field=IntegerField()), Value(0)),
        average_rating=Coalesce(Subquery(average_rating, output_field=FloatField()), Value(0.0)),
        rating_count=Coalesce(Subquery(rating_count, output_field=IntegerField()), Value(0)),
    )
    if sort == "favorites":
        products = products.order_by("-favorite_count", "name")
    elif sort == "sold":
        products = products.order_by("-sold_count", "name")
    elif sort == "rating":
        products = products.order_by("-average_rating", "-rating_count", "name")
    else:
        products = products.order_by("name")
    is_user_mitra = _user_is_mitra(request.user)
    favorite_ids = set()
    if request.user.is_authenticated:
        favorite_ids = set(ProductFavorite.objects.filter(user=request.user).values_list("product_id", flat=True))
    review_stats = {
        row['order__items__product_id']: row
        for row in OrderReview.objects.filter(
            order__payment_status=Order.PaymentStatus.PAID,
            order__status__in=['DELIVERED', 'PICKED_UP'],
            order__user__userprofile__role='consumer',
            order__items__product__in=products,
        ).values('order__items__product_id').annotate(
            average_rating=Avg('rating'), review_count=Count('pk', distinct=True),
        )
    }
    data = []
    for product in products:
        stats = review_stats.get(product.pk, {})
        item = {
            "id": product.pk,
            "name": product.name,
            "category": product.category,
            "description": product.description,
            "image_url": (absolute_media_url(request, reverse("katalog:product_image", args=[product.pk])) if product.has_photo else None),
            "price": _unit_price(request.user, product),
            "stock": product.stock,
            "weight_grams": product.weight_grams,
            "average_rating": round(stats['average_rating'], 1) if stats.get('average_rating') is not None else None,
            "review_count": stats.get('review_count', 0),
            "detail_url": reverse("katalog:product_detail", args=[product.pk]),
            "favorite_count": product.favorite_count,
            "is_favorited": product.pk in favorite_ids,
            "sold_count": product.sold_count,
            "average_rating": product.average_rating,
            "rating_count": product.rating_count,
        }
        if _is_catalog_admin(request.user):
            item["price_b2c"] = product.price_b2c
            item["price_b2b"] = product.price_b2b
        data.append(item)
    return JsonResponse({"products": data, "is_mitra": is_user_mitra})


def toggle_product_favorite(request, product_id):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Favorit hanya tersedia untuk Mitra dan konsumen.")
    product = get_object_or_404(Product, pk=product_id)
    favorite, created = ProductFavorite.objects.get_or_create(user=request.user, product=product)
    if not created:
        favorite.delete()
    return JsonResponse({
        "is_favorited": created,
        "favorite_count": ProductFavorite.objects.filter(product=product).count(),
    })


@login_required
@require_GET
def get_cart(request):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Keranjang hanya tersedia untuk Mitra dan konsumen.")
    cart = _cart(request)
    items = []
    for line in cart["items"]:
        product = line["product"]
        items.append({
            "id": product.pk,
            "name": product.name,
            "category": product.category,
            "description": product.description,
            "image_url": (absolute_media_url(request, reverse("katalog:product_image", args=[product.pk])) if product.has_photo else None),
            "unit_price": line["unit_price"],
            "quantity": line["quantity"],
            "line_total": line["line_total"],
            "stock": product.stock,
            "weight_grams": product.weight_grams,
        })
    return JsonResponse({
        "items": items,
        "count": cart["count"],
        "subtotal": cart["subtotal"],
        "weight_grams": cart["weight_grams"],
    })


@require_POST
def add_product(request):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat menambah produk.")
    form = ProductForm(request.POST, request.FILES)
    if form.is_valid():
        form.save()
        return JsonResponse({"status": "created"}, status=201)
    return JsonResponse({"status": "error", "errors": form.errors}, status=400)


@require_POST
def edit_product(request, id):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat mengedit produk.")
    product = get_object_or_404(Product, pk=id)
    form = ProductForm(request.POST, request.FILES, instance=product)
    if form.is_valid():
        form.save()
        return JsonResponse({"status": "updated"})
    return JsonResponse({"status": "error", "errors": form.errors}, status=400)


@login_required
@require_POST
def delete_product_api(request, id):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden("Hanya Admin yang dapat menghapus produk.")
    product = get_object_or_404(Product, pk=id)
    image_name = product.image.name if product.image else None
    image_storage = product.image.storage if product.image else None
    product.delete()
    if image_name:
        image_storage.delete(image_name)
    return JsonResponse({"status": "deleted"})


@login_required
@require_POST
def add_to_cart(request):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Admin tidak dapat berbelanja. Masuk sebagai konsumen atau Mitra.")
    body = _json_body(request)
    if body is None:
        return JsonResponse({"error": "Data permintaan tidak valid."}, status=400)
    product = get_object_or_404(Product, pk=body.get("product_id"))
    try:
        quantity = int(body.get("quantity", 1))
    except (TypeError, ValueError):
        return JsonResponse({"error": "Jumlah produk tidak valid."}, status=400)
    if quantity < 1 or quantity > 99:
        return JsonResponse({"error": "Jumlah harus antara 1 dan 99."}, status=400)
    _merge_session_cart(request)
    with transaction.atomic():
        item, created = CartItem.objects.select_for_update().get_or_create(
            user=request.user,
            product=product,
            defaults={"quantity": quantity},
        )
        new_quantity = quantity if created else item.quantity + quantity
        if product.stock < new_quantity or new_quantity > 99:
            if created:
                item.delete()
            return JsonResponse({"error": "Jumlah melebihi stok yang tersedia."}, status=400)
        if not created:
            item.quantity = new_quantity
            item.save(update_fields=["quantity", "updated_at"])
    return JsonResponse({"count": _cart(request)["count"], "cart_url": reverse("katalog:cart")})


@login_required
@require_POST
def update_cart_item(request, product_id):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Admin tidak dapat berbelanja. Masuk sebagai konsumen atau Mitra.")
    body = _json_body(request)
    if body is None:
        return JsonResponse({"error": "Data permintaan tidak valid."}, status=400)
    _merge_session_cart(request)
    if body.get("remove"):
        CartItem.objects.filter(user=request.user, product_id=product_id).delete()
    else:
        product = get_object_or_404(Product, pk=product_id)
        try:
            quantity = int(body.get("quantity", 1))
        except (TypeError, ValueError):
            return JsonResponse({"error": "Jumlah produk tidak valid."}, status=400)
        if quantity <= 0:
            CartItem.objects.filter(user=request.user, product=product).delete()
        elif quantity > min(product.stock, 99):
            return JsonResponse({"error": "Jumlah melebihi stok yang tersedia."}, status=400)
        else:
            CartItem.objects.update_or_create(
                user=request.user,
                product=product,
                defaults={"quantity": quantity},
            )
    return JsonResponse({"count": _cart(request)["count"], "cart_url": reverse("katalog:cart")})


@login_required
@require_GET
def search_destinations_api(request):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Checkout hanya tersedia untuk konsumen dan Mitra.")
    try:
        destinations = search_destinations(request.GET.get("q", ""))
    except ServiceError as error:
        return JsonResponse({"error": str(error)}, status=502)
    return JsonResponse({"destinations": destinations})


@login_required
@require_GET
def geocode_address_api(request):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Pencarian peta hanya tersedia saat checkout.")
    query = request.GET.get("q", "").strip()
    if len(query) < 3:
        return JsonResponse({"results": []})
    try:
        results = geocode_address(query)
    except ServiceError as error:
        return JsonResponse({"error": str(error)}, status=502)
    return JsonResponse({"results": results})


@login_required
@require_POST
def calculate_shipping_api(request):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Checkout hanya tersedia untuk konsumen dan Mitra.")
    body = _json_body(request)
    cart = _cart(request)
    if body is None or not cart["items"]:
        return JsonResponse({"error": "Keranjang kosong atau permintaan tidak valid."}, status=400)
    destination_id = str(body.get("destination_id", ""))
    if not destination_id.isdigit():
        return JsonResponse({"error": "Pilih tujuan pengiriman yang tersedia."}, status=400)
    try:
        options = get_shipping_options(destination_id, cart["weight_grams"])
    except ServiceError as error:
        return JsonResponse({"error": str(error)}, status=502)
    return JsonResponse({"options": options, "weight_grams": cart["weight_grams"]})


@login_required
@require_POST
@_log_checkout_errors
def create_order(request):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Admin tidak dapat membuat pesanan. Masuk sebagai konsumen atau Mitra.")
    form = CheckoutForm(request.POST)
    if not form.is_valid():
        return JsonResponse({"error": "Periksa kembali data penerima dan pengiriman."}, status=400)
    cart = _cart(request)
    if not cart["items"]:
        return JsonResponse({"error": "Keranjang kosong."}, status=400)
    data = form.cleaned_data
    fulfillment_method = data.get("fulfillment_method") or Order.FulfillmentMethod.COURIER
    if fulfillment_method not in Order.FulfillmentMethod.values:
        return JsonResponse({"error": "Pilih cara menerima pesanan."}, status=400)

    if fulfillment_method == Order.FulfillmentMethod.SELF_PICKUP:
        now = timezone.localtime()
        today = now.date()
        if not data.get("pickup_date") or data["pickup_date"] < today:
            return JsonResponse({"error": "Pilih tanggal pengambilan hari ini atau setelahnya."}, status=400)
        if data["pickup_date"] == today and not (time(8, 0) <= now.time() <= time(17, 0)):
            return JsonResponse({"error": "Jadwal pengambilan hari ini sudah lewat. Pilih jadwal hari lain; pengambilan di pabrik tersedia pukul 08.00-17.00 WIB."}, status=400)
        if data["pickup_date"].weekday() == 6:
            return JsonResponse({"error": "Pengambilan di pabrik tidak tersedia hari Minggu."}, status=400)
        selected = {
            "cost": 0,
            "courier_code": "",
            "courier_name": "",
            "service": "",
            "etd": "",
        }
    else:
        if not all((data.get("destination_id"), data.get("destination_label"), data.get("shipping_address", "").strip(), data.get("courier_code"), data.get("courier_service"))):
            return JsonResponse({"error": "Lengkapi alamat dan pilih layanan ekspedisi."}, status=400)
        if data.get("delivery_latitude") is None or data.get("delivery_longitude") is None:
            return JsonResponse({"error": "Pilih dan simpan titik koordinat alamat pengiriman pada peta."}, status=400)
        destination_label = data.get("destination_label", "").strip()
        if _user_is_mitra(request.user) and data.get("courier_code", "").casefold() not in {"jne", "jnt"}:
            return JsonResponse({"error": "Pengiriman produk Mitra hanya mendukung JNE atau J&T."}, status=400)
        try:
            shipping_options = get_shipping_options(data["destination_id"], cart["weight_grams"])
        except ServiceError as error:
            return JsonResponse({"error": str(error)}, status=502)
        selected = next((option for option in shipping_options if
            option["courier_code"].casefold() == data["courier_code"].casefold()
            and option["service"] == data["courier_service"]), None)
        if selected is None:
            return JsonResponse({"error": "Pilihan ongkir berubah. Hitung ulang ongkir lalu pilih kurir."}, status=400)

    locked_products = {}
    factory_address = "Jl. Prof. Dr. Sudjono D. Pusponegoro (Jl. Prof. Dr. Nugroho Notosusanto), Pondok Cina, Kecamatan Beji, Kota Depok, Jawa Barat 16424/16425"
    try:
        with transaction.atomic():
            for line in cart["items"]:
                product = Product.objects.select_for_update().get(pk=line["product"].pk)
                if product.stock < line["quantity"]:
                    return JsonResponse({"error": f"Stok {product.name} tidak mencukupi."}, status=409)
                locked_products[product.pk] = product
            first = cart["items"][0]
            order = Order.objects.create(
                user=request.user,
                product=locked_products[first["product"].pk],
                legacy_product_name=locked_products[first["product"].pk].name,
                legacy_quantity=cart["count"],
                legacy_unit_price=_unit_price(request.user, locked_products[first["product"].pk]),
                legacy_address=(
                    data.get("shipping_address", "").strip()
                    if fulfillment_method == Order.FulfillmentMethod.COURIER
                    else factory_address
                )[:255],
                subtotal=cart["subtotal"],
                shipping_cost=selected["cost"],
                total_amount=cart["subtotal"] + selected["cost"],
                recipient_name=data["recipient_name"],
                phone=data["phone"],
                shipping_address=data.get("shipping_address", "") if fulfillment_method == Order.FulfillmentMethod.COURIER else "",
                delivery_latitude=data.get("delivery_latitude") if fulfillment_method == Order.FulfillmentMethod.COURIER else None,
                delivery_longitude=data.get("delivery_longitude") if fulfillment_method == Order.FulfillmentMethod.COURIER else None,
                destination_id=data.get("destination_id", "") if fulfillment_method == Order.FulfillmentMethod.COURIER else "",
                destination_label=data.get("destination_label", "") if fulfillment_method == Order.FulfillmentMethod.COURIER else factory_address,
                courier_code=selected["courier_code"],
                courier_name=selected["courier_name"],
                courier_service=selected["service"],
                shipping_eta=selected["etd"],
                fulfillment_method=fulfillment_method,
                pickup_date=data.get("pickup_date"),
                stock_reserved=True,
            )
            voucher_code = data.get("voucher_code", "").strip()
            promotion_code = data.get("promotion_code", "").strip()
            if voucher_code and promotion_code:
                raise VoucherUnavailable("Pilih satu saja: Promo Belanja atau Voucher Reward Mitra.")
            if promotion_code:
                role = 'mitra' if _user_is_mitra(request.user) else 'consumer'
                promotion = CheckoutPromotion.objects.select_for_update().filter(
                    code__iexact=promotion_code, is_active=True,
                ).first()
                if promotion is None:
                    raise VoucherUnavailable("Promo tidak ditemukan atau sudah tidak aktif.")
                if promotion.target not in (CheckoutPromotion.Target.ALL, role):
                    raise VoucherUnavailable("Promo ini tidak berlaku untuk jenis akunmu.")
                if cart["subtotal"] < promotion.minimum_subtotal:
                    raise VoucherUnavailable("Subtotal belum memenuhi minimal belanja promo.")
                promotion_discount = promotion.discount_for(cart["subtotal"])
                order.checkout_promotion = promotion
                order.promotion_code = promotion.code
                order.promotion_discount = promotion_discount
                order.total_amount = max(0, cart["subtotal"] + selected["cost"] - promotion_discount)
                order.save(update_fields=["checkout_promotion", "promotion_code", "promotion_discount", "total_amount"])
            if voucher_code:
                voucher_result = apply_voucher_at_checkout(
                    request.user,
                    voucher_code,
                    order.order_id,
                    cart["subtotal"],
                    selected["cost"],
                    wholesale_order=cart["count"] >= 24,
                )
                order.user_voucher = voucher_result.get("user_voucher")
                order.goods_discount = int(voucher_result["goods_discount"])
                order.shipping_discount = int(voucher_result["shipping_discount"])
                order.total_amount = int(voucher_result["total_due"])
                update_fields = ["user_voucher", "goods_discount", "shipping_discount", "total_amount"]
                if voucher_result.get("campaign_voucher"):
                    order.promotion_code = voucher_code
                    order.promotion_discount = int(voucher_result["goods_discount"])
                    update_fields.extend(["promotion_code", "promotion_discount"])
                order.save(update_fields=update_fields)
            order_items = []
            for line in cart["items"]:
                product = locked_products[line["product"].pk]
                order_items.append(OrderItem(
                    order=order,
                    product=product,
                    product_name=product.name,
                    unit_price=_unit_price(request.user, product),
                    quantity=line["quantity"],
                ))
                product.stock -= line["quantity"]
                product.save(update_fields=["stock"])
            OrderItem.objects.bulk_create(order_items)
            if order.total_amount > 0:
                order.snap_token = create_snap_token(order)
                order.save(update_fields=["snap_token"])
            else:
                # Midtrans menolak transaksi Rp0; voucher sudah menutup seluruh tagihan.
                _apply_payment_status(order, {"transaction_status": "settlement"})
    except ServiceError as error:
        return JsonResponse({"error": str(error)}, status=502)
    except (VoucherUnavailable, ValueError) as error:
        return JsonResponse({"error": str(error)}, status=400)

    # Remove only quantities that went into this order; keep items added concurrently
    # from another device/session while checkout was in progress.
    with transaction.atomic():
        for line in cart["items"]:
            item = CartItem.objects.select_for_update().filter(
                user=request.user, product_id=line["product"].pk,
            ).first()
            if item is None:
                continue
            remaining = item.quantity - line["quantity"]
            if remaining > 0:
                item.quantity = remaining
                item.save(update_fields=["quantity", "updated_at"])
            else:
                item.delete()
    request.session["catalog_cart"] = {}
    return JsonResponse({
        "order_url": reverse("katalog:order_tracking", args=[order.order_id]),
        "refresh_payment_url": reverse("katalog:refresh_order_payment", args=[order.order_id]),
        "snap_token": order.snap_token,
        "snap_url": snap_redirect_url(order.snap_token) if order.snap_token else "",
        "paid": order.payment_status == Order.PaymentStatus.PAID,
        "total_amount": order.total_amount,
    }, status=201)


def _apply_payment_status(order, payload):
    status = payload.get("transaction_status")
    fraud_status = payload.get("fraud_status")
    if status in ("settlement", "capture") and (status != "capture" or fraud_status == "accept"):
        order.payment_status = Order.PaymentStatus.PAID
        if order.status == "PENDING":
            order.status = "PAID"
        order.stock_reserved = False
    elif status in ("expire", "cancel", "deny"):
        if order.payment_status == Order.PaymentStatus.PENDING and order.stock_reserved:
            for item in order.items.select_related("product"):
                if item.product_id:
                    Product.objects.filter(pk=item.product_id).update(stock=F("stock") + item.quantity)
            order.stock_reserved = False
            order.payment_status = Order.PaymentStatus.FAILED
            order.status = "CANCELLED"
            if order.user_voucher_id:
                voucher = UserVoucher.objects.select_for_update().filter(pk=order.user_voucher_id).first()
                if voucher and voucher.used_order_reference == order.order_id:
                    voucher.used_at = None
                    voucher.used_order_reference = None
                    voucher.save(update_fields=["used_at", "used_order_reference"])
    elif status in ("refund", "partial_refund"):
        order.payment_status = Order.PaymentStatus.REFUNDED
    order.save(update_fields=["payment_status", "status", "stock_reserved"])



def _promotion_json(promotion, subtotal, role):
    target_ok = promotion.target in (CheckoutPromotion.Target.ALL, role)
    meets_minimum = subtotal >= promotion.minimum_subtotal
    return {
        'id': promotion.pk,
        'code': promotion.code,
        'title': promotion.title,
        'description': promotion.description,
        'target': promotion.target,
        'discount_type': promotion.discount_type,
        'discount_value': promotion.discount_value,
        'maximum_discount': promotion.maximum_discount,
        'minimum_subtotal': promotion.minimum_subtotal,
        'discount_amount': promotion.discount_for(subtotal),
        'is_eligible': target_ok and meets_minimum,
        'ineligibility_reason': (
            ('Minimal belanja Rp' + format(promotion.minimum_subtotal, ',').replace(',', '.'))
            if target_ok and not meets_minimum else
            '' if target_ok else 'Promo ini tidak berlaku untuk jenis akunmu.'
        ),
    }


def promotions_api(request):
    if not _can_shop(request.user):
        return HttpResponseForbidden('Promo belanja hanya tersedia untuk Konsumen dan Mitra.')
    cart = _cart(request)
    role = 'mitra' if _user_is_mitra(request.user) else 'consumer'
    promotions = CheckoutPromotion.objects.filter(is_active=True, target__in=(CheckoutPromotion.Target.ALL, role))
    return JsonResponse({
        'subtotal': cart['subtotal'],
        'promotions': [_promotion_json(p, cart['subtotal'], role) for p in promotions],
    })


def _admin_promotion_payload(request, promotion=None):
    body = _json_body(request) or {}
    code = str(body.get('code', promotion.code if promotion else '')).strip().lower()
    title = str(body.get('title', promotion.title if promotion else '')).strip()
    description = str(body.get('description', promotion.description if promotion else '')).strip()
    target = str(body.get('target', promotion.target if promotion else 'all')).strip()
    discount_type = str(body.get('discount_type', promotion.discount_type if promotion else '')).strip()
    try:
        value = int(body.get('discount_value', promotion.discount_value if promotion else 0))
        maximum = int(body.get('maximum_discount', promotion.maximum_discount if promotion else 0))
        minimum = int(body.get('minimum_subtotal', promotion.minimum_subtotal if promotion else 0))
    except (TypeError, ValueError):
        return None, 'Nilai diskon dan minimal belanja harus berupa angka.'
    if not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', code) or len(code) > 40:
        return None, 'Kode promo hanya boleh berisi huruf kecil, angka, dan tanda hubung.'
    if not title or len(title) > 100 or len(description) > 180:
        return None, 'Periksa judul dan deskripsi promo.'
    if target not in CheckoutPromotion.Target.values:
        return None, 'Pilih sasaran Konsumen, Mitra, atau Semua.'
    if discount_type not in CheckoutPromotion.DiscountType.values or value <= 0:
        return None, 'Pilih tipe diskon dan isi nilainya lebih dari nol.'
    if discount_type == CheckoutPromotion.DiscountType.PERCENTAGE and value > 100:
        return None, 'Diskon persentase maksimal 100%.'
    if maximum < 0 or minimum < 0:
        return None, 'Minimal belanja dan batas diskon tidak boleh negatif.'
    if discount_type == CheckoutPromotion.DiscountType.FIXED and maximum:
        return None, 'Batas maksimal hanya berlaku untuk diskon persentase.'
    active = body.get('is_active', promotion.is_active if promotion else True)
    if not isinstance(active, bool):
        return None, 'Status aktif promo tidak valid.'
    return {
        'code': code, 'title': title, 'description': description,
        'target': target, 'discount_type': discount_type,
        'discount_value': value, 'maximum_discount': maximum,
        'minimum_subtotal': minimum, 'is_active': active,
    }, None


def _admin_promotion_json(promotion):
    return {
        'id': promotion.pk, 'code': promotion.code, 'title': promotion.title,
        'description': promotion.description, 'target': promotion.target,
        'discount_type': promotion.discount_type,
        'discount_value': promotion.discount_value,
        'maximum_discount': promotion.maximum_discount,
        'minimum_subtotal': promotion.minimum_subtotal,
        'is_active': promotion.is_active,
    }


def admin_promotions_api(request):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden('Hanya Admin GreenLoop yang dapat mengelola promo.')
    if request.method == 'GET':
        return JsonResponse({'results': [_admin_promotion_json(p) for p in CheckoutPromotion.objects.all()]})
    payload, error = _admin_promotion_payload(request)
    if error:
        return JsonResponse({'detail': error}, status=400)
    if CheckoutPromotion.objects.filter(code=payload['code']).exists():
        return JsonResponse({'detail': 'Kode promo sudah digunakan.'}, status=400)
    promotion = CheckoutPromotion.objects.create(**payload)
    return JsonResponse(_admin_promotion_json(promotion), status=201)


def admin_promotion_detail_api(request, promotion_id):
    if not _is_catalog_admin(request.user):
        return HttpResponseForbidden('Hanya Admin GreenLoop yang dapat mengelola promo.')
    promotion = get_object_or_404(CheckoutPromotion, pk=promotion_id)
    if request.method == 'DELETE':
        promotion.is_active = False
        promotion.save(update_fields=('is_active',))
        return JsonResponse({'detail': 'Promo dinonaktifkan.'})
    payload, error = _admin_promotion_payload(request, promotion)
    if error:
        return JsonResponse({'detail': error}, status=400)
    if CheckoutPromotion.objects.exclude(pk=promotion.pk).filter(code=payload['code']).exists():
        return JsonResponse({'detail': 'Kode promo sudah digunakan.'}, status=400)
    for field, value in payload.items():
        setattr(promotion, field, value)
    promotion.save()
    return JsonResponse(_admin_promotion_json(promotion))


@csrf_exempt
@require_POST
def midtrans_notification(request):
    payload = _json_body(request)
    if not payload or not valid_notification_signature(payload):
        return JsonResponse({"error": "Invalid notification signature."}, status=403)
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(order_id=payload.get("order_id")).first()
        if order is None:
            return JsonResponse({"error": "Order not found."}, status=404)
        _apply_payment_status(order, payload)
    return JsonResponse({"status": "ok"})


@login_required
@require_POST
def refresh_order_payment(request, order_id):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Halaman pesanan hanya untuk konsumen dan Mitra.")
    order = get_object_or_404(Order, order_id=order_id, user=request.user)
    if order.payment_status == Order.PaymentStatus.PENDING:
        try:
            payload = fetch_transaction_status(order.order_id)
        except ServiceError as error:
            return JsonResponse({"error": str(error)}, status=502)
        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=order.pk)
            _apply_payment_status(order, payload)
    return JsonResponse({"payment_status": order.payment_status, "status": order.status})


@login_required
@require_POST
def simulate_order_payment(request, order_id):
    """Tandai pesanan milik pembeli lunas tanpa membuka Midtrans (mode demo)."""
    if not _can_shop(request.user):
        return HttpResponseForbidden("Halaman pesanan hanya untuk konsumen dan Mitra.")
    if not _payment_simulation_enabled():
        return JsonResponse({"error": "Simulasi pembayaran hanya aktif di mode demo."}, status=403)
    with transaction.atomic():
        order = get_object_or_404(
            Order.objects.select_for_update(), order_id=order_id, user=request.user,
        )
        if order.payment_status == Order.PaymentStatus.PENDING and order.status == "PENDING":
            _apply_payment_status(order, {"transaction_status": "settlement"})
    if order.payment_status != Order.PaymentStatus.PAID:
        return JsonResponse({"error": "Pesanan ini sudah tidak bisa dibayar."}, status=409)
    return JsonResponse({"payment_status": order.payment_status, "status": order.status})


@login_required
@require_POST
def cancel_order(request, order_id):
    """Pembeli membatalkan pesanan yang belum dibayar; stok dan voucher dikembalikan."""
    if not _can_shop(request.user):
        return HttpResponseForbidden("Halaman pesanan hanya untuk konsumen dan Mitra.")
    order = get_object_or_404(Order, order_id=order_id, user=request.user)
    if order.payment_status == Order.PaymentStatus.PENDING and order.status == "PENDING":
        try:
            payload = cancel_payment(order)
        except ServiceError as error:
            return JsonResponse({"error": str(error)}, status=502)
        with transaction.atomic():
            order = Order.objects.select_for_update().get(pk=order.pk)
            if order.payment_status == Order.PaymentStatus.PENDING:
                _apply_payment_status(order, payload)
    if order.status != "CANCELLED":
        return JsonResponse(
            {"error": "Pesanan sudah dibayar atau diproses, jadi tidak bisa dibatalkan."}, status=409,
        )
    return JsonResponse({"payment_status": order.payment_status, "status": order.status})


@login_required
@require_GET
def track_order_api(request, order_id):
    is_admin = _is_catalog_admin(request.user)
    if not is_admin and not _can_shop(request.user):
        return HttpResponseForbidden("Pelacakan pesanan hanya untuk pemilik pesanan dan Admin.")
    order_query = Order.objects.filter(order_id=order_id)
    if not is_admin:
        order_query = order_query.filter(user=request.user)
    order = get_object_or_404(order_query)
    if order.fulfillment_method == Order.FulfillmentMethod.SELF_PICKUP:
        return JsonResponse({"error": "Pesanan ini diambil sendiri, tidak memiliki pelacakan ekspedisi."}, status=400)
    if not order.tracking_number:
        return JsonResponse({"error": "Admin belum memasukkan nomor resi dari ekspedisi."}, status=409)
    if order.tracking_simulated:
        return JsonResponse({
            "awb": order.tracking_number,
            "courier": order.courier_name or order.courier_code.upper(),
            "status": "Terkirim (simulasi proyek)",
            "delivered": True,
            "events": [],
            "order_status": order.status,
            "order_status_label": order.get_status_display(),
            "simulated": True,
        })
    try:
        tracking = track_waybill(order.tracking_number, order.courier_code, order.phone)
    except ServiceError as error:
        return JsonResponse({"error": str(error)}, status=502)

    if order.status not in {"CANCELLED", "DELIVERED"}:
        carrier_text = " ".join(
            [tracking.get("status", "")]
            + [event.get("description", "") for event in tracking.get("events", [])]
        ).casefold()
        delivered = tracking.get("delivered") is True or any(
            marker in carrier_text for marker in ("delivered", "terkirim", "diterima penerima")
        )
        pickup_markers = (
            "picked up", "pick up by", "picked by", "received by courier",
            "shipment received", "received at origin", "out for delivery",
            "with delivery courier", "dijemput kurir", "diambil kurir",
            "diterima oleh jne", "diterima j&t", "sedang diantar",
        )
        carrier_has_package = any(marker in carrier_text for marker in pickup_markers)
        next_status = "DELIVERED" if delivered else "SHIPPED" if carrier_has_package else None
        if next_status and next_status != order.status:
            order.status = next_status
            order.save(update_fields=["status"])
    tracking["order_status"] = order.status
    tracking["order_status_label"] = order.get_status_display()
    return JsonResponse(tracking)

@login_required
@require_GET
def get_orders(request):
    if not _can_shop(request.user):
        return HttpResponseForbidden("Halaman pesanan hanya untuk konsumen dan Mitra.")
    orders = Order.objects.filter(user=request.user).prefetch_related("items").order_by("-created_at")
    can_simulate_payment = _payment_simulation_enabled()
    data = [{
        "order_id": order.order_id,
        "can_simulate_payment": (
            can_simulate_payment
            and order.payment_status == Order.PaymentStatus.PENDING
            and order.status == "PENDING"
        ),
        "amount": order.total_amount,
        "status": order.get_status_display(),
        "status_code": order.status,
        "payment_status": order.get_payment_status_display(),
        "payment_status_code": order.payment_status,
        "fulfillment_method": order.fulfillment_method,
        "subtotal": order.subtotal,
        "shipping_cost": order.shipping_cost,
        "promotion_code": order.promotion_code,
        "promotion_discount": order.promotion_discount,
        "destination_label": order.destination_label,
        "shipping_address": order.shipping_address,
        "delivery_latitude": str(order.delivery_latitude) if order.delivery_latitude is not None else None,
        "delivery_longitude": str(order.delivery_longitude) if order.delivery_longitude is not None else None,
        "courier_name": order.courier_name,
        "courier_service": order.courier_service,
        "tracking_number": order.tracking_number,
        "tracking_simulated": order.tracking_simulated,
        "pickup_date": order.pickup_date.isoformat() if order.pickup_date else None,
        "created_at": order.created_at.isoformat(),
        "snap_url": snap_redirect_url(order.snap_token) if order.payment_status == Order.PaymentStatus.PENDING and order.snap_token else "",
        "tracking_url": reverse("katalog:order_tracking", args=[order.order_id]),
        "products": [{"name": item.product_name, "quantity": item.quantity, "unit_price": item.unit_price} for item in order.items.all()],
        "review_rating": order.review.rating if hasattr(order, "review") else None,
        "review_comment": order.review.comment if hasattr(order, "review") else "",
        "reviewed_at": order.review.created_at.isoformat() if hasattr(order, "review") else None,
    } for order in orders]
    return JsonResponse(data, safe=False)
