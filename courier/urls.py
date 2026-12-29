from django.urls import path
from rest_framework.permissions import IsAuthenticated
from accounts.permissions import IsCourierUser
from greenloop.drf_compat import drf_legacy_view
from . import admin_views, route_views, views

app_name = "courier"

urlpatterns = [
    path("admin/verify/", admin_views.admin_verify_couriers, name="admin_verify_couriers"),
    path("admin/verify/approve/<int:courier_id>/", admin_views.approve_courier, name="approve_courier"),
    path("admin/verify/active/<int:courier_id>/", admin_views.set_courier_active, name="set_courier_active"),
    path("admin/dispatch/<int:pickup_id>/", admin_views.redispatch_pickup, name="redispatch_pickup"),
    path("pending-verification/", views.pending_verification, name="pending_verification"),
    path("", views.show_dashboard, name="show_dashboard"),
    path("route/", route_views.show_route_today, name="show_route_today"),
    path("route/data/", drf_legacy_view(route_views.route_data, ['GET'], permissions=[IsAuthenticated, IsCourierUser]), name="route_data"),
    path("route/<int:pk>/start/", drf_legacy_view(route_views.start_pickup, ['POST'], permissions=[IsAuthenticated, IsCourierUser]), name="start_pickup"),
    path("route/<int:pk>/finish/", drf_legacy_view(route_views.finish_pickup, ['POST'], permissions=[IsAuthenticated, IsCourierUser]), name="finish_pickup"),
    path("duty/", drf_legacy_view(route_views.toggle_duty, ['POST'], permissions=[IsAuthenticated, IsCourierUser]), name="toggle_duty"),
    path("history/", views.show_history, name="show_history"),
    path("recap/", views.show_recap, name="show_recap"),
    path("recap/list/", views.recap_list, name="recap_list"),
    path("recap/create/", views.create_weight_log, name="create_weight_log"),
    path("recap/<int:pk>/update/", views.update_weight_log, name="update_weight_log"),
    path("recap/<int:pk>/delete/", views.delete_weight_log, name="delete_weight_log"),
    path("profile/", views.show_profile, name="show_profile"),
    path("profile/edit/", views.update_profile, name="update_profile"),
    path("profile/photo/", views.update_profile_photo, name="update_profile_photo"),
    path("profile/password/", views.change_password, name="change_password"),
]
