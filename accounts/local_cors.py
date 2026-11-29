from urllib.parse import urlsplit

from django.http import HttpResponse
from django.utils.cache import patch_vary_headers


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
        allowed = self._is_local_origin(origin)
        courier_api_path = (
            request.path in {'/courier/route/data/', '/courier/duty/'}
            or (
                request.path.startswith('/courier/route/')
                and request.path.endswith(('/start/', '/finish/'))
            )
        )
        catalog_api_path = request.path.startswith('/katalog/api/')
        api_path = request.path.startswith('/api/') or courier_api_path or catalog_api_path
        if allowed and request.method == 'OPTIONS' and api_path:
            response = HttpResponse(status=204)
        else:
            response = self.get_response(request)

        cors_path = api_path or request.path.startswith('/media/')
        if allowed and cors_path:
            response['Access-Control-Allow-Origin'] = origin
            response['Access-Control-Allow-Credentials'] = 'true'
            response['Access-Control-Allow-Methods'] = 'GET, POST, PATCH, OPTIONS'
            response['Access-Control-Allow-Headers'] = 'Accept, Content-Type, X-CSRFToken'
            response['Access-Control-Max-Age'] = '600'
            patch_vary_headers(response, ('Origin',))
        return response
