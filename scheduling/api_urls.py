from django.urls import path
from rest_framework.permissions import IsAuthenticated

from accounts.permissions import IsMitraUser
from greenloop.drf_compat import drf_legacy_view

from . import api_views

urlpatterns = [
    path('', drf_legacy_view(api_views.pickups, ['GET', 'POST'], permissions=[IsAuthenticated, IsMitraUser]), name='api_pickups'),
    path('certificate/download/', drf_legacy_view(api_views.download_certificate, ['GET'], permissions=[IsAuthenticated, IsMitraUser]), name='api_pickup_certificate_download'),
    path('<int:pickup_id>/reschedule/', drf_legacy_view(api_views.reschedule_pickup, ['POST'], permissions=[IsAuthenticated, IsMitraUser]), name='api_reschedule_pickup'),
    path('<int:pickup_id>/cancel/', drf_legacy_view(api_views.cancel_pickup, ['POST'], permissions=[IsAuthenticated, IsMitraUser]), name='api_cancel_pickup'),
]
