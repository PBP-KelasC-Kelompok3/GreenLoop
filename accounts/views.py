from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.permissions import can_manage_greenloop
from waste_reward.points import POINTS_PER_KILOGRAM

from .forms import RegisterForm, UserAccountEditForm


def redirect_after_login(user):
    """Send each account to the dashboard for its role."""
    profile = getattr(user, 'userprofile', None)
    role = profile.role if profile else None
    is_petugas = user.groups.filter(name='Petugas GreenLoop').exists()

    if user.is_superuser or user.is_staff or is_petugas or role == 'admin':
        return redirect('/scheduling/admin-panel/')
    if role == 'courier':
        return redirect('courier:show_dashboard')
    if role == 'mitra':
        return redirect('mitra_dashboard')
    return redirect('home')


def register(request):
    if request.method == 'POST':
        form = RegisterForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                user = form.save()
                user.userprofile.role = form.cleaned_data['role']
                user.userprofile.save(update_fields=['role'])
                form.save_role_profile(user)

            login(request, user)
            messages.success(request, 'Registrasi berhasil. Selamat datang di GreenLoop!')
            return redirect_after_login(user)
    else:
        initial_role = request.GET.get('role')
        initial = {'role': initial_role} if initial_role in ('consumer', 'mitra', 'courier') else {}
        form = RegisterForm(initial=initial)

    return render(request, 'accounts/register.html', {
        'form': form,
        'points_per_kg': POINTS_PER_KILOGRAM,
    })


def login_view(request):
    if request.method == 'POST':
        user = authenticate(
            request,
            username=request.POST.get('username'),
            password=request.POST.get('password'),
        )
        if user is not None:
            login(request, user)
            if can_manage_greenloop(user):
                return redirect('admin_dashboard')
            redirect_to = request.POST.get('next') or request.GET.get('next')
            if redirect_to and url_has_allowed_host_and_scheme(redirect_to, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
                return redirect(redirect_to)
            return redirect_after_login(user)

        return render(
            request,
            'accounts/login.html',
            {'error': 'Username atau password salah.', 'next': request.POST.get('next') or request.GET.get('next', '')},
        )

    return render(request, 'accounts/login.html', {'next': request.GET.get('next', '')})


@require_POST
def logout_view(request):
    logout(request)
    return redirect('login')


# Nama peran di layar; pilihan di model tetap berbahasa Inggris.
ROLE_LABELS = {'consumer': 'Konsumen', 'courier': 'Kurir'}


@login_required
def profile(request):
    user_profile = getattr(request.user, 'userprofile', None)
    is_admin = can_manage_greenloop(request.user)
    role_display = "Admin" if is_admin else (ROLE_LABELS.get(user_profile.role, user_profile.get_role_display()) if user_profile else "Pengguna")

    if request.method == 'POST':
        form = UserAccountEditForm(request.POST, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, 'Profil akun berhasil diperbarui.')
            return redirect('profile')
        messages.error(request, 'Periksa kembali data profil yang Anda masukkan.')
    else:
        form = UserAccountEditForm(instance=request.user)

    context = {
        "profile": user_profile,
        "role_display": role_display,
        "form": form,
    }
    template = "accounts/admin_profile.html" if is_admin else "accounts/profile.html"
    return render(request, template, context)
