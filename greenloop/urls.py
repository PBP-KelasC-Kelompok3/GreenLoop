from django.contrib import admin
from django.urls import include, path
from django.conf import settings
from django.conf.urls.static import static

from .views import home, coming_soon, admin_dashboard, live_impact_api

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/impact/', live_impact_api, name='api_live_impact'),
    path('api/auth/', include('accounts.api_urls')),
    path('api/pickups/', include('scheduling.api_urls')),
    path('api/admin/', include('scheduling.admin_api_urls')) ,
    path('api/mitra/', include('scheduling.mitra_api_urls')) ,
    path('api/rewards/', include('waste_reward.api_urls')),
    path('api/courier/', include('courier.api_urls')),
    path('', home, name='home'),
    path('accounts/', include('accounts.urls')),
    path('courier/', include('courier.urls')),
    path('scheduling/', include('scheduling.urls')),
    path('mitra/waste-reward/', include('waste_reward.urls')),
    path('katalog/', include('catalog.urls')),
    path('admin-dashboard/', admin_dashboard, name='site_admin_dashboard'),
    path('coming-soon/<slug:module>/', coming_soon, name='coming_soon'),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT,
    )
