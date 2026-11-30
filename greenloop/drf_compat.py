"""DRF adapter for existing JSON endpoints during incremental migration.

Business logic and response payloads remain in their current Django views so
Flutter and the web app keep the same API contract while DRF handles dispatch,
HTTP method enforcement, session authentication, and CSRF checks.
"""
from functools import wraps

from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny

from rest_framework.authentication import SessionAuthentication


def drf_legacy_view(view, methods, permissions=None):
    @wraps(view)
    def dispatch(request, *args, **kwargs):
        # Keep the established Django implementation unchanged during migration.
        return view(request._request, *args, **kwargs)

    dispatch = authentication_classes([SessionAuthentication])(dispatch)
    perms = permissions if permissions is not None else [AllowAny]
    dispatch = permission_classes(perms)(dispatch)
    return api_view(methods)(dispatch)
