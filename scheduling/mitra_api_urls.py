from django.urls import path

from greenloop.drf_compat import drf_legacy_view

from . import mitra_api_views

urlpatterns = [
    path('dashboard/', drf_legacy_view(mitra_api_views.mitra_dashboard, ['GET']), name='api_mitra_dashboard'),
]