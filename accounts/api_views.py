from django.contrib.auth import authenticate, get_user_model, login as django_login, logout as django_logout
from django.db.models import Q
from django.db import transaction
from django.middleware.csrf import get_token

from rest_framework import status
from accounts.local_cors import LocalSessionAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from .api_serializers import (
    AccountDeactivationSerializer,
    UserProfileReadSerializer,
    UserProfileUpdateSerializer,
)
from .forms import RegisterForm
from .models import UserProfile
from courier.models import CourierAssignment


class SessionCSRFAPIView(APIView):
    """Require CSRF for session-based unsafe requests, including anonymous ones."""

    authentication_classes = (LocalSessionAuthentication,)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)

        # SessionAuthentication checks CSRF after identifying a logged-in user.
        # Login/register/logout also need a check when the request is anonymous.
        if request.method not in ('GET', 'HEAD', 'OPTIONS', 'TRACE') and not request.user.is_authenticated:
            LocalSessionAuthentication().enforce_csrf(request)


class CsrfTokenAPIView(APIView):
    """Issue a CSRF cookie and a masked token for Flutter clients."""

    authentication_classes = ()
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer,)

    def get(self, request):
        token = get_token(request._request)
        return Response({'csrf_token': token})


class RegisterAPIView(SessionCSRFAPIView):
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer,)

    def post(self, request):
        if not hasattr(request.data, 'get'):
            return Response(
                {'detail': 'Body request harus berupa object.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        form = RegisterForm(data=request.data)
        if not form.is_valid():
            return Response(
                {'errors': form.errors.get_json_data()},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            user = form.save()
            user.userprofile.role = form.cleaned_data['role']
            user.userprofile.save(update_fields=['role'])
            form.save_role_profile(user)

        # Match website behavior: a new account starts an authenticated session.
        django_login(request._request, user)
        profile_data = UserProfileReadSerializer(user.userprofile).data
        return Response(
            {
                'detail': 'Registrasi berhasil.',
                'profile': profile_data,
                # login() rotates the CSRF secret; return a token for the new session.
                'csrf_token': get_token(request._request),
            },
            status=status.HTTP_201_CREATED,
        )


class LoginAPIView(SessionCSRFAPIView):
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer,)

    def post(self, request):
        if not hasattr(request.data, 'get'):
            return Response(
                {'detail': 'Body request harus berupa object.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        username = request.data.get('username')
        password = request.data.get('password')
        user = authenticate(
            request=request._request,
            username=username,
            password=password,
        )
        if user is None:
            return Response(
                {'detail': 'Username atau password salah.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        profile = getattr(user, 'userprofile', None)
        if profile is None:
            # Do not create or guess a profile during login; the profile API
            # uses the same safe missing-profile behavior.
            return Response(
                {'detail': 'Profil pengguna tidak tersedia.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        django_login(request._request, user)
        return Response(
            {
                'detail': 'Login berhasil.',
                'profile': UserProfileReadSerializer(profile).data,
                'csrf_token': get_token(request._request),
            },
            status=status.HTTP_200_OK,
        )


class LogoutAPIView(SessionCSRFAPIView):
    permission_classes = (AllowAny,)
    renderer_classes = (JSONRenderer,)

    def post(self, request):
        django_logout(request._request)
        return Response(
            {'detail': 'Logout berhasil.'},
            status=status.HTTP_200_OK,
        )


class ReadProfileAPIView(APIView):
    """Return the profile belonging to the session-authenticated user."""

    authentication_classes = (LocalSessionAuthentication,)
    permission_classes = (IsAuthenticated,)
    renderer_classes = (JSONRenderer,)

    def get(self, request):
        try:
            profile = request.user.userprofile
        except UserProfile.DoesNotExist:
            return Response(
                {'detail': 'Profil pengguna tidak tersedia.'},
                status=404,
            )

        serializer = UserProfileReadSerializer(profile)
        return Response(serializer.data)

    def patch(self, request):
        try:
            profile = request.user.userprofile
        except UserProfile.DoesNotExist:
            return Response(
                {'detail': 'Profil pengguna tidak tersedia.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        with transaction.atomic():
            serializer = UserProfileUpdateSerializer(
                profile,
                data=request.data,
                partial=True,
            )
            serializer.is_valid(raise_exception=True)
            updated_profile = serializer.save()

        return Response(UserProfileReadSerializer(updated_profile).data)

    def delete(self, request):
        serializer = AccountDeactivationSerializer(
            data=request.data,
            context={'request': request},
        )
        serializer.is_valid(raise_exception=True)

        user = request.user
        role = getattr(getattr(user, 'userprofile', None), 'role', None)

        if role == 'courier' and CourierAssignment.objects.filter(
            courier=user,
            pickup_schedule__status__in=('PENDING', 'APPROVED', 'SCHEDULED', 'IN_PROGRESS'),
        ).exists():
            return Response(
                {'detail': 'Akun tidak dapat dinonaktifkan karena masih memiliki penjemputan aktif.'},
                status=status.HTTP_409_CONFLICT,
            )

        with transaction.atomic():
            if _is_greenloop_admin(user):
                # Serialize concurrent admin deactivations so two admins cannot
                # both pass the last-admin check at the same time.
                User = get_user_model()
                list(User.objects.select_for_update().filter(is_active=True).order_by('pk'))
                other_admin_exists = (
                    User.objects.filter(is_active=True)
                    .filter(
                        Q(is_staff=True)
                        | Q(is_superuser=True)
                        | Q(userprofile__role='admin')
                        | Q(groups__name='Petugas GreenLoop')
                    )
                    .exclude(pk=user.pk)
                    .exists()
                )
                if not other_admin_exists:
                    return Response(
                        {'detail': 'Akun admin terakhir tidak dapat dinonaktifkan.'},
                        status=status.HTTP_409_CONFLICT,
                    )

            user.is_active = False
            user.save(update_fields=('is_active',))
            # Flush the current session; other sessions will fail Django's
            # is_active check when their user is reloaded from the session.
            django_logout(request._request)

        return Response(
            {'detail': 'Akun berhasil dinonaktifkan.'},
            status=status.HTTP_200_OK,
        )


def _is_greenloop_admin(user):
    profile = getattr(user, 'userprofile', None)
    return bool(
        user.is_staff
        or user.is_superuser
        or user.groups.filter(name='Petugas GreenLoop').exists()
        or (profile and profile.role == 'admin')
    )
