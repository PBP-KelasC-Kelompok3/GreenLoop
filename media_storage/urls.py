from django.urls import path

from .views import serve_media

urlpatterns = [
    path('<path:name>', serve_media, name='media_file'),
]
