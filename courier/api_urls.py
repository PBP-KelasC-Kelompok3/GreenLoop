from django.urls import path

from . import api_views

app_name = "courier_api"

urlpatterns = [
    path("dashboard/", api_views.dashboard, name="dashboard"),
    path("history/", api_views.history, name="history"),
    path("recap/", api_views.recap, name="recap"),
    path("profile/", api_views.profile, name="profile"),
    path("profile/photo/", api_views.profile_photo, name="profile_photo"),
    path("profile/password/", api_views.password, name="password"),
]
