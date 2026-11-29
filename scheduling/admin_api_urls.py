from django.urls import path

from greenloop.drf_compat import drf_legacy_view

from . import admin_api_views
from courier import admin_api_views as courier_admin_api_views

urlpatterns = [
    path('pickups/', drf_legacy_view(admin_api_views.admin_pickups, ['GET']), name='api_admin_pickups'),
    path('pickups/<int:pickup_id>/review/', drf_legacy_view(admin_api_views.review_pickup, ['POST']), name='api_admin_review_pickup'),
    path('couriers/', drf_legacy_view(courier_admin_api_views.admin_couriers, ['GET']), name='api_admin_couriers'),
    path('couriers/<int:courier_id>/approve/', drf_legacy_view(courier_admin_api_views.approve_courier_api, ['POST']), name='api_admin_approve_courier'),
]
