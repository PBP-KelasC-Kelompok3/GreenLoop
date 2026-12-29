from django.urls import path
from rest_framework.permissions import IsAuthenticated

from accounts.permissions import IsGreenLoopAdmin
from greenloop.drf_compat import drf_legacy_view

from . import admin_api_views
from courier import admin_api_views as courier_admin_api_views

urlpatterns = [
    path('pickups/', drf_legacy_view(admin_api_views.admin_pickups, ['GET'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='api_admin_pickups'),
    path('pickups/<int:pickup_id>/review/', drf_legacy_view(admin_api_views.review_pickup, ['POST'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='api_admin_review_pickup'),
    path('couriers/', drf_legacy_view(courier_admin_api_views.admin_couriers, ['GET'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='api_admin_couriers'),
    path('couriers/<int:courier_id>/approve/', drf_legacy_view(courier_admin_api_views.approve_courier_api, ['POST'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='api_admin_approve_courier'),
    path('couriers/<int:courier_id>/active/', drf_legacy_view(courier_admin_api_views.set_courier_active_api, ['POST'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='api_admin_set_courier_active'),
]
