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
        "route/demo/take/",
        drf_legacy_view(
            route_views.demo_take_pickup,
            ["POST"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="demo_take_pickup",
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
    path(
        "dashboard/",
        drf_legacy_view(
            api_views.dashboard,
            ["GET"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="dashboard",
    ),
    path(
        "weather/",
        drf_legacy_view(
            api_views.weather,
            ["GET"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="weather",
    ),
    path(
        "history/",
        drf_legacy_view(
            api_views.history,
            ["GET"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="history",
    ),
    path(
        "recap/",
        drf_legacy_view(
            api_views.recap,
            ["GET"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="recap",
    ),
    path(
        "profile/",
        drf_legacy_view(
            api_views.profile,
            ["GET", "PATCH"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="profile",
    ),
    path("profile/photo/", api_views.profile_photo, name="profile_photo"),
    path(
        "profile/password/",
        drf_legacy_view(
            api_views.password,
            ["POST"],
            permissions=[IsAuthenticated, IsCourierUser],
        ),
        name="password",
    ),
]
