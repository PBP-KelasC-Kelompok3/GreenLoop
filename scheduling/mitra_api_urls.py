from django.urls import path
from rest_framework.permissions import IsAuthenticated

from accounts.permissions import IsMitraUser
from greenloop.drf_compat import drf_legacy_view

from . import mitra_api_views

urlpatterns = [
    path('dashboard/', drf_legacy_view(mitra_api_views.mitra_dashboard, ['GET'], permissions=[IsAuthenticated, IsMitraUser]), name='api_mitra_dashboard'),
]