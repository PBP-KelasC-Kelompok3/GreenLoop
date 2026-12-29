from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.shortcuts import get_object_or_404, redirect, render

from accounts.permissions import can_manage_greenloop

from .dispatch import dispatch_pending_pickups, dispatch_pickup, dispatch_wait_message
from .models import CourierProfile


@login_required
def admin_verify_couriers(request):
    if not can_manage_greenloop(request.user):
        return redirect("home")

    context = {
        "pending_couriers": CourierProfile.objects.filter(
            is_approved=False,
        ).select_related("user"),
        "approved_couriers": CourierProfile.objects.filter(
            is_approved=True,
        ).select_related("user"),
    }
    return render(request, "courier/admin_verify_couriers.html", context)


@login_required
def approve_courier(request, courier_id):
    if not can_manage_greenloop(request.user):
        return redirect("home")

    profile = get_object_or_404(CourierProfile, pk=courier_id)
    profile.is_approved = True
    profile.save(update_fields=["is_approved"])
    if profile.is_on_duty:
        dispatch_pending_pickups()
    messages.success(request, f"Akun kurir {profile.user.username} disetujui.")
    return redirect("courier:admin_verify_couriers")


@login_required
@require_POST
def set_courier_active(request, courier_id):
    """Enable or disable a courier account without deleting its history."""
    if not can_manage_greenloop(request.user):
        return redirect("home")

    profile = get_object_or_404(CourierProfile.objects.select_related("user"), pk=courier_id)
    user = profile.user
    should_activate = request.POST.get("active") == "1"

    if not should_activate and profile.is_approved and user.courier_assignments.filter(
        pickup_schedule__status__in=("PENDING", "APPROVED", "SCHEDULED", "IN_PROGRESS")
    ).exists():
        messages.error(
            request,
            f"{user.username} masih memiliki penjemputan aktif. Selesaikan atau batalkan penjemputannya dulu.",
        )
        return redirect("courier:admin_verify_couriers")

    user.is_active = should_activate
    user.save(update_fields=["is_active"])
    if not should_activate:
        profile.is_on_duty = False
        profile.save(update_fields=["is_on_duty"])
        messages.success(request, f"Akun kurir {user.username} dinonaktifkan. Riwayatnya tetap tersimpan.")
    else:
        messages.success(request, f"Akun kurir {user.username} diaktifkan kembali.")
    return redirect("courier:admin_verify_couriers")


@login_required
def redispatch_pickup(request, pickup_id):
    if not can_manage_greenloop(request.user):
        return redirect("home")

    result = dispatch_pickup(pickup_id)
    if result.assignment:
        name = result.assignment.courier.get_full_name() or result.assignment.courier.username
        messages.success(request, f"Pickup ditugaskan kepada {name}.")
    else:
        messages.warning(request, dispatch_wait_message(result.reason))
    return redirect("admin_dashboard")
