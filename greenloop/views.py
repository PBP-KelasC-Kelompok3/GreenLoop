from django.shortcuts import render
from rest_framework.decorators import api_view, permission_classes, renderer_classes
from rest_framework.permissions import AllowAny
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from accounts.decorator import role_required
from .impact import build_live_impact_data


def home(request):
    impact = build_live_impact_data()
    return render(
        request,
        'index.html',
        {'impact': impact}
    )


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
    return render(request, 'admin/dashboard.html')
