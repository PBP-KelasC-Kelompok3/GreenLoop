from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.http import JsonResponse
from django.shortcuts import redirect

from accounts.permissions import can_manage_greenloop


def _is_json_request(request):
    """Mendeteksi apakah request berasal dari API client, AJAX, atau mengharapkan JSON."""
    accept = request.headers.get('accept', '')
    content_type = request.content_type or ''
    return bool(
        request.path.startswith('/api/')
        or request.path.startswith('/katalog/api/')
        or request.path.startswith('/courier/route/data')
        or request.path.startswith('/courier/duty')
        or (
            request.path.startswith('/courier/route/')
            and request.path.endswith(('/start/', '/finish/'))
        )
        or request.headers.get('x-requested-with') == 'XMLHttpRequest'
        or 'application/json' in accept
        or 'application/json' in content_type
    )


def role_required(allowed_roles):
    """Decorator untuk membatasi view berdasarkan role.

    Mengembalikan JSON 401/403 jika request adalah API/AJAX,
    atau redirect ke login/home jika request browser reguler.
    """
    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            if not request.user.is_authenticated:
                if _is_json_request(request):
                    return JsonResponse(
                        {'detail': 'Silakan login terlebih dahulu.'},
                        status=401,
                    )
                return redirect_to_login(request.get_full_path())

            profile = getattr(request.user, 'userprofile', None)
            user_role = profile.role if profile else None

            # Pemeriksaan role:
            # Jika 'admin' diperbolehkan, user yang lolos can_manage_greenloop berhak mengakses.
            has_access = False
            if 'admin' in allowed_roles and can_manage_greenloop(request.user):
                has_access = True
            elif user_role and user_role in allowed_roles:
                has_access = True

            if not has_access:
                if _is_json_request(request):
                    return JsonResponse(
                        {'detail': 'Akses ditolak. Fitur ini tidak tersedia untuk peran Anda.'},
                        status=403,
                    )
                return redirect('home')

            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator
