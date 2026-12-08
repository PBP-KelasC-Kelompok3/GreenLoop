from django.shortcuts import render
from django.core.exceptions import ObjectDoesNotExist
from rest_framework.decorators import api_view, permission_classes, renderer_classes
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from accounts.decorator import role_required
from .impact import build_live_impact_data
from catalog.models import Order, OrderReview


def home(request):
    impact = build_live_impact_data()
    try:
        profile = request.user.userprofile if request.user.is_authenticated else None
    except ObjectDoesNotExist:
        profile = None
    is_consumer = bool(profile and profile.role == 'consumer')
    consumer_orders = []
    consumer_reviews = []
    running_order_count = 0
    waiting_review_count = 0
    if is_consumer:
        user_orders = Order.objects.filter(user=request.user)
        running_order_count = user_orders.exclude(
            status__in=['DELIVERED', 'PICKED_UP', 'CANCELLED']
        ).count()
        waiting_review_count = user_orders.filter(
            status__in=['DELIVERED', 'PICKED_UP'],
            payment_status=Order.PaymentStatus.PAID,
            review__isnull=True,
        ).count()
        consumer_orders = list(
            user_orders
            .exclude(status='CANCELLED')
            .prefetch_related('items')
            .order_by('-created_at')[:2]
        )
        consumer_reviews = list(
            OrderReview.objects
            .select_related('order__user')
            .prefetch_related('order__items')
            .order_by('-created_at')[:20]
        )
    return render(request, 'index.html', {
        'impact': impact,
        'is_consumer': is_consumer,
        'consumer_orders': consumer_orders,
        'consumer_reviews': consumer_reviews,
        'running_order_count': running_order_count,
        'waiting_review_count': waiting_review_count,
    })


@api_view(['GET'])
@permission_classes([AllowAny])
@renderer_classes([JSONRenderer])
def live_impact_api(request):
    """Public JSON endpoint for Live Impact Dashboard statistics."""
    data = build_live_impact_data()
    return Response({
        'total_waste_kg': data['total_waste_kg_raw'],
        'carbon_reduction_kg': data['carbon_reduction_kg_raw'],
        'partner_count': data['partner_count'],
        'completed_pickups': data['completed_pickups'],
        'points_per_kg': data['points_per_kg'],
        'monthly': [
            {
                'label': item['label'],
                'year': item['year'],
                'month': item['month'],
                'kg': item['kg'],
                'percent': item['percent'],
            }
            for item in data['monthly']
        ],
    })


MODULE_TITLES = {
    "pickup": "Pickup",
    "courier": "Courier",
    "store": "Store",
    "rewards": "Rewards",
    "katalog": "Katalog",
    "lacak-pesanan": "Lacak Pesanan",
    "mitra-dashboard": "Dashboard Mitra",
    "courier-dashboard": "Dashboard Courier",
    "routes": "Rute Courier",
}


def coming_soon(request, module):
    title = MODULE_TITLES.get(
        module,
        module.replace("-", " ").title()
    )

    return render(
        request,
        'coming_soon.html',
        {'module_title': title}
    )

@role_required(['admin'])
def admin_dashboard(request):
    """Keep the legacy admin URL pointed at the live, shared admin dashboard."""
    from django.shortcuts import redirect
    return redirect('admin_dashboard')
