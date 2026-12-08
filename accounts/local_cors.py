from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.utils.cache import patch_vary_headers
from rest_framework import exceptions
from rest_framework.authentication import SessionAuthentication


def _is_api_path(path):
    return path.startswith('/api/') or path.startswith('/katalog/api/')


def _is_dynamic_local_api_origin(request):
    origin = request.META.get('HTTP_ORIGIN', '')
    return (
        settings.DEBUG
        and LocalFlutterCorsMiddleware._is_local_origin(origin)
        and _is_api_path(request.path)
    )


class LocalFlutterCorsMiddleware:
    """Development CORS for Flutter Web running on local ports."""

    def __init__(self, get_response):
        self.get_response = get_response

    @staticmethod
    def _is_local_origin(origin):
        try:
            parsed = urlsplit(origin)
        except ValueError:
            return False
        return parsed.scheme == 'http' and parsed.hostname in {'localhost', '127.0.0.1'}

    def __call__(self, request):
        origin = request.headers.get('Origin', '')
        allowed = settings.DEBUG and self._is_local_origin(origin)
        api_path = _is_api_path(request.path)
        if allowed and request.method == 'OPTIONS' and api_path:
            response = HttpResponse(status=204)
        else:
            response = self.get_response(request)

        cors_path = api_path or request.path.startswith('/media/')
        if allowed and cors_path:
            response['Access-Control-Allow-Origin'] = origin
            response['Access-Control-Allow-Credentials'] = 'true'
            response['Access-Control-Allow-Methods'] = 'GET, POST, PUT, PATCH, DELETE, OPTIONS'
            response['Access-Control-Allow-Headers'] = 'Accept, Content-Type, X-CSRFToken'
            response['Access-Control-Max-Age'] = '600'
            patch_vary_headers(response, ('Origin',))
        return response


class LocalFlutterCsrfMiddleware(CsrfViewMiddleware):
    """Trust Flutter's dynamic localhost port for API calls in development."""

    def _origin_verified(self, request):
        if _is_dynamic_local_api_origin(request):
            return True
        return super()._origin_verified(request)


class LocalFlutterCSRFCheck(CsrfViewMiddleware):
    """CSRF origin check used by DRF session authentication for local Flutter."""

    def _reject(self, request, reason):
        return reason

    def _origin_verified(self, request):
        if _is_dynamic_local_api_origin(request):
            return True
        return super()._origin_verified(request)


class LocalSessionAuthentication(SessionAuthentication):
    """Session auth that keeps CSRF token checks and trusts dynamic local ports."""

    def enforce_csrf(self, request):
        check = LocalFlutterCSRFCheck(lambda _request: None)
        check.process_request(request)
        reason = check.process_view(request, None, (), {})
        if reason:
            raise exceptions.PermissionDenied(f'CSRF Failed: {reason}')
