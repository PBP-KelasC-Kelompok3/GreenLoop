"""Clients for RajaOngkir shipping quotes and Midtrans Snap payments."""
import hashlib
import hmac

import requests
from django.conf import settings


class ServiceError(Exception):
    """Raised when an upstream API fails with a safe user-facing message."""


def _ro_headers():
    if not settings.RAJAONGKIR_API_KEY:
        raise ServiceError("Ongkir belum dikonfigurasi. Tambahkan RAJAONGKIR_API_KEY.")
    return {"key": settings.RAJAONGKIR_API_KEY}


def search_destinations(term, limit=10):
    term = (term or "").strip()
    if len(term) < 2:
        return []
    try:
        response = requests.get(
            f"{settings.RAJAONGKIR_BASE_URL.rstrip('/')}/destination/domestic-destination",
            params={"search": term, "limit": limit, "offset": 0},
            headers=_ro_headers(),
            timeout=15,
        )
        body = response.json()
    except (requests.RequestException, ValueError):
        raise ServiceError("Layanan pencarian alamat sedang tidak dapat dihubungi.")
    if response.status_code != 200:
        raise ServiceError(_ro_message(body, "Pencarian tujuan gagal."))
    results = []
    for item in body.get("data") or []:
        label = item.get("label") or ", ".join(
            str(part) for part in (
                item.get("subdistrict_name"), item.get("district_name"),
                item.get("city_name"), item.get("province_name"), item.get("zip_code"),
            ) if part
        )
        results.append({"id": str(item["id"]), "label": label})
    return results


def geocode_address(query):
    """Resolve an Indonesian address server-side so browser CORS does not block map search."""
    query = (query or "").strip()[:200]
    if len(query) < 3:
        return []

    try:
        response = requests.get(
            "https://photon.komoot.io/api/",
            params={
                "q": f"{query}, Indonesia",
                "lat": -6.3,
                "lon": 106.8,
                "zoom": 10,
                "limit": 3,
                "lang": "id",
            },
            headers={"User-Agent": "GreenLoop/1.0 (address search)"},
            timeout=6,
        )
        response.raise_for_status()
        features = response.json().get("features") or []
    except (requests.RequestException, ValueError):
        features = []

    results = []
    for feature in features:
        coordinates = (feature.get("geometry") or {}).get("coordinates") or []
        if len(coordinates) < 2:
            continue
        properties = feature.get("properties") or {}
        country = str(properties.get("countrycode") or properties.get("country") or "").casefold()
        if country and country not in {"id", "indonesia"}:
            continue
        label = ", ".join(dict.fromkeys(
            str(part).strip() for part in (
                properties.get("name"), properties.get("street"),
                properties.get("district"), properties.get("city"),
                properties.get("state"),
            ) if part and str(part).strip()
        ))
        results.append({"lat": coordinates[1], "lon": coordinates[0], "label": label or query})
    if results:
        return results

    try:
        response = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"format": "jsonv2", "countrycodes": "id", "limit": 3, "q": query},
            headers={"Accept-Language": "id", "User-Agent": "GreenLoop/1.0 (address search)"},
            timeout=6,
        )
        response.raise_for_status()
        return [
            {"lat": item["lat"], "lon": item["lon"], "label": item.get("display_name") or query}
            for item in response.json()
        ]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        raise ServiceError("Pencarian peta sedang tidak dapat dihubungi. Coba lagi sebentar.")


def calculate_shipping(destination_id, weight_grams):
    if not settings.RAJAONGKIR_ORIGIN_ID:
        raise ServiceError("Lokasi asal pengiriman belum dikonfigurasi.")
    try:
        response = requests.post(
            f"{settings.RAJAONGKIR_BASE_URL.rstrip('/')}/calculate/domestic-cost",
            headers={**_ro_headers(), "Content-Type": "application/x-www-form-urlencoded"},
            data={
                "origin": settings.RAJAONGKIR_ORIGIN_ID,
                "destination": destination_id,
                "weight": max(1, int(weight_grams)),
                "courier": ":".join(settings.RAJAONGKIR_COURIERS),
                "price": "lowest",
            },
            timeout=20,
        )
        body = response.json()
    except (requests.RequestException, ValueError):
        raise ServiceError("Layanan ongkir sedang tidak dapat dihubungi.")
    if response.status_code != 200:
        raise ServiceError(_ro_message(body, "Tidak ada pilihan pengiriman untuk tujuan ini."))
    options = []
    cargo_markers = ("JTR", "KARGO", "CARGO", "TRUCKING")
    for item in body.get("data") or []:
        service = str(item.get("service") or "").strip()
        description = str(item.get("description") or "").strip()
        # Barang GreenLoop dibeli per produk; layanan trucking/kargo dengan
        # tarif minimum besar tidak cocok untuk paket sabun konsumen.
        # Harga layanan reguler tetap persis dari respons RajaOngkir.
        service_label = f"{service} {description}".upper()
        if any(marker in service_label for marker in cargo_markers):
            continue
        try:
            cost = int(item["cost"])
        except (KeyError, TypeError, ValueError):
            continue
        if cost <= 0:
            continue
        options.append({
            "courier_code": item.get("code", ""),
            "courier_name": item.get("name", item.get("code", "Kurir")),
            "service": service,
            "description": description,
            "etd": item.get("etd", ""),
            "cost": cost,
        })
    return sorted(options, key=lambda option: option["cost"])


def track_waybill(awb, courier_code, last_phone_number):
    """Fetch carrier scan events through RajaOngkir Shipping Cost Tracking."""
    awb = (awb or "").strip()
    courier_code = (courier_code or "").strip().lower()
    phone_digits = "".join(character for character in str(last_phone_number or "") if character.isdigit())
    if not awb or not courier_code or len(phone_digits) < 5:
        raise ServiceError("Nomor resi, kurir, dan lima digit terakhir nomor penerima diperlukan.")
    try:
        response = requests.post(
            f"{settings.RAJAONGKIR_BASE_URL.rstrip('/')}/track/waybill",
            params={"awb": awb, "courier": courier_code},
            data={"last_phone_number": phone_digits[-5:]},
            headers=_ro_headers(),
            timeout=20,
        )
        body = response.json()
    except (requests.RequestException, ValueError):
        raise ServiceError("Pelacakan resi sedang tidak dapat dihubungi.")
    if response.status_code != 200 or not isinstance(body, dict) or not body.get("data"):
        raise ServiceError(_ro_message(body, "Riwayat resi belum tersedia dari pihak ekspedisi."))
    data = body["data"]
    summary = data.get("summary") or {}
    events = []
    for item in data.get("manifest") or []:
        events.append({
            "description": str(item.get("manifest_description") or item.get("manifest_code") or "Pembaruan status"),
            "date": str(item.get("manifest_date") or ""),
            "time": str(item.get("manifest_time") or ""),
            "location": str(item.get("city_name") or ""),
        })
    return {
        "awb": str(summary.get("waybill_number") or awb),
        "courier": str(summary.get("courier_name") or courier_code.upper()),
        "status": str(summary.get("status") or ""),
        "delivered": bool(data.get("delivered")),
        "events": events,
    }

def _ro_message(body, fallback):
    if not isinstance(body, dict):
        return fallback
    return (body.get("meta") or {}).get("message") or body.get("message") or fallback


def _midtrans_hosts():
    """Return the Snap frontend host and Midtrans API host for the active env."""
    if settings.MIDTRANS_IS_PRODUCTION:
        return "https://app.midtrans.com", "https://api.midtrans.com"
    return "https://app.sandbox.midtrans.com", "https://api.sandbox.midtrans.com"


def snap_js_url():
    return _midtrans_hosts()[0] + "/snap/snap.js"


def snap_redirect_url(token):
    return _midtrans_hosts()[0] + "/snap/v2/vtweb/" + token


def create_snap_token(order):
    if not settings.MIDTRANS_SERVER_KEY:
        raise ServiceError("Pembayaran belum dikonfigurasi. Tambahkan MIDTRANS_SERVER_KEY.")
    items = [
        {
            "id": str(item.product_id or item.pk)[:50],
            "price": item.unit_price,
            "quantity": item.quantity,
            "name": item.product_name[:50],
        }
        for item in order.items.all()
    ]
    if order.shipping_cost:
        items.append({
            "id": "shipping",
            "price": order.shipping_cost,
            "quantity": 1,
            "name": f"Ongkir {order.courier_code.upper()} {order.courier_service}"[:50],
        })
    # Build one adjustment from the final persisted amount. Consumer campaign
    # discounts are mirrored in both promotion_discount and goods_discount,
    # so summing those columns would count the same voucher twice.
    item_details_total = sum(item["price"] * item["quantity"] for item in items)
    adjustment = order.total_amount - item_details_total
    if adjustment:
        if adjustment < 0:
            adjustment_name = (
                f"Promo {order.promotion_code}"
                if order.promotion_code
                else "Voucher Waste Points"
            )
        else:
            adjustment_name = "Penyesuaian pesanan"
        items.append({
            "id": "order-adjustment",
            "price": adjustment,
            "quantity": 1,
            "name": adjustment_name[:50],
        })
    item_details_total = sum(item["price"] * item["quantity"] for item in items)
    if item_details_total != order.total_amount:
        raise ServiceError(
            "Rincian pembayaran tidak sama dengan total pesanan. "
            "Periksa kembali harga, ongkir, dan diskon."
        )
    payload = {
        "transaction_details": {"order_id": str(order.order_id), "gross_amount": order.total_amount},
        "item_details": items,
        "expiry": {"unit": "hours", "duration": 24},
        "customer_details": {
            "first_name": order.recipient_name[:50],
            "email": order.user.email,
            "phone": order.phone[:19],
            "shipping_address": {
                "first_name": order.recipient_name[:50],
                "phone": order.phone[:19],
                "address": order.shipping_address[:200],
                "city": order.destination_label[:50],
            },
        },
    }
    try:
        response = requests.post(
            _midtrans_hosts()[1] + "/snap/v1/transactions",
            json=payload,
            auth=(settings.MIDTRANS_SERVER_KEY, ""),
            headers={"Accept": "application/json"},
            timeout=20,
        )
        body = response.json()
    except (requests.RequestException, ValueError):
        raise ServiceError("Layanan pembayaran sedang tidak dapat dihubungi.")
    if not isinstance(body, dict):
        raise ServiceError("Respons layanan pembayaran tidak valid. Coba lagi sebentar.")
    token = body.get("token")
    if response.status_code not in (200, 201) or not token:
        messages = body.get("error_messages") or []
        raise ServiceError("; ".join(messages) or "Pembayaran tidak dapat dimulai.")
    return token


def fetch_transaction_status(midtrans_order_id):
    if not settings.MIDTRANS_SERVER_KEY:
        raise ServiceError("Pembayaran belum dikonfigurasi. Tambahkan MIDTRANS_SERVER_KEY.")
    try:
        response = requests.get(
            f"{_midtrans_hosts()[1]}/v2/{midtrans_order_id}/status",
            auth=(settings.MIDTRANS_SERVER_KEY, ""),
            headers={"Accept": "application/json"},
            timeout=15,
        )
        body = response.json()
    except (requests.RequestException, ValueError):
        raise ServiceError("Status pembayaran sedang tidak dapat diperiksa.")
    if response.status_code != 200:
        raise ServiceError(_ro_message(body, "Status pembayaran tidak ditemukan."))
    return body


def cancel_payment(order):
    """Tutup pembayaran di Midtrans supaya pesanan yang dibatalkan tidak bisa dibayar lagi.

    Hasilnya payload status Midtrans. Bila ternyata sudah lunas, payload lunas itu
    dikembalikan apa adanya. ServiceError berarti pembatalan belum pasti berhasil.
    """
    if not order.snap_token:
        return {"transaction_status": "cancel"}
    if not settings.MIDTRANS_SERVER_KEY:
        raise ServiceError("Pembayaran belum dikonfigurasi. Tambahkan MIDTRANS_SERVER_KEY.")

    snap_host, api_host = _midtrans_hosts()
    request_options = {
        "auth": (settings.MIDTRANS_SERVER_KEY, ""),
        "headers": {"Accept": "application/json", "Content-Type": "application/json"},
        "timeout": 15,
    }
    failure = ServiceError("Pembatalan pembayaran sedang tidak dapat diproses. Coba lagi sebentar.")
    try:
        status_response = requests.get(f"{api_host}/v2/{order.order_id}/status", **request_options)
        status_body = status_response.json()
        if not isinstance(status_body, dict):
            raise failure
        # Kode status bisa ada di HTTP maupun di dalam body.
        found = bool(status_body.get("transaction_status"))
        code = str(status_body.get("status_code") or status_response.status_code)
        if not found and code != "404":
            raise failure
        current = status_body.get("transaction_status")
        if current in ("settlement", "capture", "refund", "partial_refund", "cancel", "expire"):
            return status_body
        if current in ("pending", "authorize"):
            cancel_response = requests.post(f"{api_host}/v2/{order.order_id}/cancel", **request_options)
            cancel_body = cancel_response.json()
            if not isinstance(cancel_body, dict) or cancel_body.get("transaction_status") != "cancel":
                raise failure
            return cancel_body

        # Metode pembayaran belum dipilih, jadi yang ditutup adalah halaman Snap-nya.
        snap_response = requests.post(
            f"{snap_host}/snap/v1/transactions/{order.snap_token}/cancel", **request_options,
        )
        snap_body = snap_response.json()
    except (requests.RequestException, ValueError) as error:
        raise failure from error
    if not isinstance(snap_body, dict):
        raise failure
    errors = " ".join(str(message) for message in snap_body.get("error_messages") or []).casefold()
    closed = snap_body.get("canceled_at") or "already canceled" in errors or "token not found" in errors
    if not closed:
        raise failure
    return {"transaction_status": "cancel"}


def valid_notification_signature(payload):
    if not settings.MIDTRANS_SERVER_KEY:
        return False
    raw = (
        str(payload.get("order_id", ""))
        + str(payload.get("status_code", ""))
        + str(payload.get("gross_amount", ""))
        + (settings.MIDTRANS_SERVER_KEY or "")
    )
    expected = hashlib.sha512(raw.encode()).hexdigest()
    return hmac.compare_digest(expected, str(payload.get("signature_key", "")))
