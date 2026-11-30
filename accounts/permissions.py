from rest_framework.permissions import BasePermission


def can_manage_greenloop(user):
    """Akses admin GreenLoop yang dipakai lintas aplikasi."""
    if not user or not user.is_authenticated:
        return False
    profile = getattr(user, "userprofile", None)
    return bool(
        user.is_superuser
        or user.is_staff
        or user.groups.filter(name="Petugas GreenLoop").exists()
        or (profile and profile.role == "admin")
    )


def get_user_role(user):
    """Mengambil role user dari UserProfile jika terautentikasi."""
    if not user or not user.is_authenticated:
        return None
    profile = getattr(user, "userprofile", None)
    return profile.role if profile else None


def is_greenloop_admin(user):
    return can_manage_greenloop(user)


def is_mitra_user(user):
    return bool(user and user.is_authenticated and get_user_role(user) == "mitra")


def is_courier_user(user):
    return bool(user and user.is_authenticated and get_user_role(user) == "courier")


def is_consumer_user(user):
    return bool(user and user.is_authenticated and get_user_role(user) == "consumer")


class IsGreenLoopAdmin(BasePermission):
    """Hanya mengizinkan akses untuk administrator GreenLoop."""
    message = "Fitur ini hanya tersedia untuk admin."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and can_manage_greenloop(request.user))


class IsMitraUser(BasePermission):
    """Hanya mengizinkan akses untuk akun dengan role 'mitra'."""
    message = "Fitur ini hanya tersedia untuk akun Mitra."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and get_user_role(request.user) == "mitra")


class IsCourierUser(BasePermission):
    """Hanya mengizinkan akses untuk akun dengan role 'courier'."""
    message = "Fitur ini hanya tersedia untuk akun Courier."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and get_user_role(request.user) == "courier")


class IsConsumerUser(BasePermission):
    """Hanya mengizinkan akses untuk akun dengan role 'consumer'."""
    message = "Fitur ini hanya tersedia untuk akun Consumer."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and get_user_role(request.user) == "consumer")


class IsConsumerOrMitraUser(BasePermission):
    """Mengizinkan akses untuk akun Consumer dan Mitra (bukan admin)."""
    message = "Fitur ini hanya tersedia untuk konsumen dan Mitra."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if can_manage_greenloop(request.user):
            return False
        return get_user_role(request.user) in ("consumer", "mitra")
