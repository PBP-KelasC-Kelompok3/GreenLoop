from django.urls import path

from accounts.permissions import IsCourierUser
from greenloop.drf_compat import drf_legacy_view
from rest_framework.permissions import IsAuthenticated

from . import api_views, route_views

app_name = "courier_api"

urlpatterns = [
    path(
        "route/data/",
        drf_legacy_view(
            route_views.route_data,
            ["GET"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="route_data",
    ),
    path(
        "route/<int:pk>/start/",
        drf_legacy_view(
            route_views.start_pickup,
            ["POST"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="start_pickup",
    ),
    path(
        "route/<int:pk>/finish/",
        drf_legacy_view(
            route_views.finish_pickup,
            ["POST"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="finish_pickup",
    ),
    path(
        "duty/",
        drf_legacy_view(
            route_views.toggle_duty,
            ["POST"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="toggle_duty",
    ),
    path("dashboard/", api_views.dashboard, name="dashboard"),
    path("history/", api_views.history, name="history"),
    path("recap/", api_views.recap, name="recap"),
    path("profile/", api_views.profile, name="profile"),
    path("profile/photo/", api_views.profile_photo, name="profile_photo"),
    path("profile/password/", api_views.password, name="password"),
]
