
const checkoutConfig = JSON.parse(document.getElementById('checkoutConfig').textContent);
const checkoutForm = document.getElementById('checkoutForm');
const csrf = checkoutForm.querySelector('[name=csrfmiddlewaretoken]').value;
const destinationInput = document.getElementById('destinationSearch');
const destinationResults = document.getElementById('destinationResults');
const mapGeocodeUrl = checkoutConfig.geocodeUrl;
let destinationTimer;
let selectedShipping = null;
let selectedPromotion = null;
let promotionDiscount = 0;
let deliveryMap = null;
let deliveryMarker = null;
let candidatePin = null;
let pinSaved = false;
const subtotal = checkoutConfig.subtotal;
const cartItemCount = checkoutConfig.count;
const promotionSelect = document.getElementById('promotionCode');
const voucherSelect = document.getElementById('voucherCode');
const voucherHint = document.getElementById('voucherHint');
const promotionByCode = new Map();
let voucherQuote = null;
let voucherPreviewTimer = null;

// "20000" -> "Rp 20.000"; label yang sudah lengkap ("15%") tidak diubah.
function voucherValue(label) {
    const text = String(label ?? '').trim();
    if (!/^(\d+|\d{1,3}(\.\d{3})+)$/.test(text)) return text;
    return `Rp ${Number(text.replaceAll('.', '')).toLocaleString('id-ID')}`;
}

async function loadPromotions() {
    try {
        const response = await fetch(checkoutConfig.promotionsUrl);
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Promo tidak dapat dimuat.');
        promotionSelect.replaceChildren(new Option('Tanpa promo', ''));
        (data.promotions || []).forEach(promo => {
            promotionByCode.set(promo.code, promo);
            const option = new Option('', promo.code);
            const discountLabel = promo.discount_type === 'percentage' ? `${promo.discount_value}%` : `Rp ${Number(promo.discount_value).toLocaleString('id-ID')}`;
            option.textContent = `${promo.title} - ${discountLabel}${promo.is_eligible ? '' : ` (${promo.ineligibility_reason || 'Belum memenuhi syarat'})`}`;
            option.disabled = !promo.is_eligible;
            promotionSelect.add(option);
        });
        if (!data.promotions?.length) document.getElementById('promotionHint').textContent = 'Belum ada promo aktif untuk akunmu.';
    } catch (error) {
        promotionSelect.replaceChildren(new Option('Promo tidak tersedia', ''));
        document.getElementById('promotionHint').textContent = error.message;
    }
}
promotionSelect.addEventListener('change', () => {
    selectedPromotion = promotionByCode.get(promotionSelect.value) || null;
    promotionDiscount = selectedPromotion ? Number(selectedPromotion.discount_amount || 0) : 0;
    if (selectedPromotion && voucherSelect) { voucherSelect.value = ''; voucherQuote = null; }
    if (!selectedPromotion && voucherSelect.value) previewVoucher();
    document.getElementById('promotionHint').textContent = selectedPromotion
        ? `${selectedPromotion.title} diterapkan: -Rp ${promotionDiscount.toLocaleString('id-ID')}`
        : 'Promo dihitung dan divalidasi ulang oleh server.';
    updateCheckoutTotal();
});
async function loadConsumerVouchers() {
    if (!checkoutConfig.isMitra) {
    try {
        const response = await fetch(`/api/rewards/consumer-vouchers/?subtotal=${subtotal}`);
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Voucher konsumen tidak dapat dimuat.');
        (data.results || []).forEach(voucher => {
            const option = new Option('', voucher.code);
            option.textContent = `${voucher.title} - ${voucherValue(voucher.value_label)}${voucher.is_eligible ? '' : ` (minimal Rp ${Number(voucher.minimum_subtotal).toLocaleString('id-ID')})`}`;
            option.disabled = !voucher.is_eligible;
            voucherSelect.add(option);
        });
        if (!data.results?.length) voucherHint.textContent = 'Belum ada voucher konsumen yang aktif.';
    } catch (error) { voucherHint.textContent = error.message; }
    }
}
async function previewVoucher() {
    if (!voucherSelect.value) { voucherQuote = null; voucherHint.textContent = (checkoutConfig.isMitra ? 'Voucher milik Mitra tervalidasi kembali oleh server.' : 'Voucher konsumen tanpa biaya poin.'); updateCheckoutTotal(); return; }
    const fulfillment = checkoutForm.querySelector('[name="fulfillment_method"]:checked').value;
    if (fulfillment !== 'self_pickup' && !selectedShipping) { voucherQuote = null; voucherHint.textContent = 'Pilih layanan kurir untuk menghitung diskon dan total akhir.'; updateCheckoutTotal(); return; }
    voucherHint.textContent = 'Memeriksa syarat voucher...';
    try {
        const shipping = fulfillment === 'self_pickup' ? 0 : Number(selectedShipping.cost);
        const response = await fetch('/api/rewards/preview/', {
            method:'POST', headers:{'Content-Type':'application/json','X-CSRFToken':csrf},
            body:JSON.stringify({voucher_code:voucherSelect.value, subtotal, shipping_cost:shipping, wholesale_order:cartItemCount >= 24})
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || 'Voucher tidak dapat digunakan.');
        voucherQuote = data;
        voucherHint.textContent = `${data.voucher_title} diterapkan: potongan Rp ${Number(data.goods_discount).toLocaleString('id-ID')}${Number(data.shipping_discount) ? ` + ongkir Rp ${Number(data.shipping_discount).toLocaleString('id-ID')}` : ''}.`;
        updateCheckoutTotal();
    } catch (error) { voucherQuote = null; voucherHint.textContent = error.message; updateCheckoutTotal(); }
}
voucherSelect.addEventListener('change', () => {
    if (voucherSelect.value && promotionSelect.value) {
        promotionSelect.value = '';
        selectedPromotion = null;
        promotionDiscount = 0;
        document.getElementById('promotionHint').textContent = 'Pilih promo belanja atau voucher reward, satu saja per pesanan.';
    }
    clearTimeout(voucherPreviewTimer);
    voucherPreviewTimer = setTimeout(previewVoucher, 120);
});
loadPromotions();
loadConsumerVouchers();

destinationInput.addEventListener('input', () => {
    clearTimeout(destinationTimer);
    document.getElementById('destinationId').value = '';
    document.getElementById('destinationLabel').value = '';
    document.getElementById('shippingOptions').innerHTML = '<p class="shipping-placeholder">Pilih tujuan pengiriman untuk melihat pilihan kurir.</p>';
    selectedShipping = null;
    document.getElementById('courierCode').value = '';
    document.getElementById('courierService').value = '';
    updateCheckoutTotal();
    clearDeliveryPin();
    destinationTimer = setTimeout(searchDestinations, 350);
});
async function searchDestinations() {
    const query = destinationInput.value.trim();
    if (query.length < 2) { destinationResults.innerHTML = ''; return; }
    try {
        const response = await fetch(`${checkoutConfig.searchDestinationsUrl}?q=${encodeURIComponent(query)}`);
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Pencarian tujuan gagal.');
        destinationResults.innerHTML = data.destinations.map(item => `<button class="destination-option" type="button" data-id="${item.id}" data-label="${item.label.replaceAll('"','&quot;')}">${item.label}</button>`).join('') || '<p class="destination-empty">Tujuan tidak ditemukan.</p>';
        destinationResults.querySelectorAll('.destination-option').forEach(option => option.addEventListener('click', () => chooseDestination(option.dataset.id, option.dataset.label)));
    } catch (error) { showCheckoutError(error.message); }
}
async function chooseDestination(id, label) {
    document.getElementById('destinationId').value = id;
    document.getElementById('destinationLabel').value = label;
    destinationInput.value = label;
    destinationResults.innerHTML = '';
    await Promise.all([loadShippingOptions(id), centerMapOnDestination(label)]);
}
async function loadShippingOptions(destinationId) {
    const container = document.getElementById('shippingOptions');
    container.innerHTML = '<p class="shipping-placeholder">Menghitung pilihan ongkir...</p>';
    try {
        const response = await fetch(checkoutConfig.calculateShippingUrl, {
            method:'POST', headers:{'Content-Type':'application/json','X-CSRFToken':csrf},
            body:JSON.stringify({destination_id:destinationId})
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Ongkir tidak dapat dihitung.');
        if (!data.options.length) { container.innerHTML = '<p class="shipping-placeholder">Belum ada kurir untuk tujuan ini.</p>'; return; }
        container.innerHTML = data.options.map((option, index) => `<label class="shipping-option"><input type="radio" name="shippingChoice" value="${index}"><span class="shipping-radio"></span><strong>${option.courier_name} <small>${option.courier_code.toUpperCase()}</small></strong><span class="shipping-service">${option.service}<small>${option.etd ? `Estimasi ${option.etd.replace(/\s*\bdays?\b/i, ' hari')}` : ''}</small></span><b>Rp ${Number(option.cost).toLocaleString('id-ID')}</b></label>`).join('');
        container.querySelectorAll('input[name=shippingChoice]').forEach((radio, index) => radio.addEventListener('change', () => {
            selectedShipping = data.options[index];
            document.getElementById('courierCode').value = selectedShipping.courier_code;
            document.getElementById('courierService').value = selectedShipping.service;
            document.getElementById('checkoutShippingCost').textContent = `Rp ${Number(selectedShipping.cost).toLocaleString('id-ID')}`;
            updateCheckoutTotal();
            if (voucherSelect.value) previewVoucher();
        }));
        const first = container.querySelector('input[name=shippingChoice]');
        if (first) { first.checked = true; first.dispatchEvent(new Event('change')); }
    } catch (error) { container.innerHTML = `<p class="shipping-error">${error.message}</p>`; }
}
function showCheckoutError(message) { document.getElementById('checkoutError').textContent = message; }
async function readCheckoutResponse(response) {
    const contentType = response.headers.get('content-type') || '';
    if (contentType.includes('application/json')) return response.json();

    // Django may return an HTML login, CSRF, or server error page. Avoid
    // throwing a confusing "Unexpected token '<'" JSON parsing error.
    if (response.redirected && /\/login(?:\/|\?|$)/.test(new URL(response.url).pathname + new URL(response.url).search)) {
        window.location.href = response.url;
        throw new Error('Sesi login berakhir. Mengalihkan ke halaman masuk...');
    }
    if (response.status === 403) {
        throw new Error('Permintaan ditolak. Muat ulang halaman checkout lalu coba lagi.');
    }
    if (response.status >= 500) {
        throw new Error('Server sedang bermasalah saat membuat pesanan. Coba lagi beberapa saat.');
    }
    throw new Error(`Server mengirim respons yang tidak dikenali (HTTP ${response.status}). Muat ulang checkout lalu coba lagi.`);
}
checkoutForm.addEventListener('submit', async event => {
    event.preventDefault();
    const fulfillment = checkoutForm.querySelector('[name="fulfillment_method"]:checked').value;
    if (fulfillment === 'self_pickup') {
        const dateInput = document.getElementById('pickupDate');
        if (!dateInput.value) { showCheckoutError('Pilih tanggal pengambilan.'); return; }
        const now = new Date();
        const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
        if (dateInput.value === today && now.getHours() >= 17) { showCheckoutError('Jadwal pengambilan hari ini sudah lewat. Pilih jadwal hari lain.'); return; }
        if (new Date(`${dateInput.value}T00:00:00`).getDay() === 0) { showCheckoutError('Pengambilan di pabrik tidak tersedia hari Minggu.'); return; }
    } else if (!document.getElementById('destinationId').value || !selectedShipping || !pinSaved) { showCheckoutError('Pilih tujuan, titik alamat, dan layanan kurir terlebih dahulu.'); return; }
    const button = document.getElementById('createOrderButton');
    button.disabled = true;
    showCheckoutError('Membuat pesanan dan menyiapkan pembayaran...');
    try {
        const response = await fetch(checkoutConfig.createOrderUrl, {method:'POST',headers:{'X-CSRFToken':csrf},body:new FormData(checkoutForm)});
        const data = await readCheckoutResponse(response);
        if (!response.ok) throw new Error(data.error || 'Pesanan gagal dibuat.');
        document.getElementById('checkoutTotal').textContent = 'Rp ' + Number(data.total_amount).toLocaleString('id-ID');
        if (data.paid) { window.location.href = `${data.order_url}?celebration=1`; return; }
        if (!window.snap) { window.location.href = data.order_url; return; }
        window.snap.pay(data.snap_token, {
            onSuccess: async () => {
                const url = new URL(data.order_url, window.location.href);
                try {
                    const statusResponse = await fetch(data.refresh_payment_url, {method:'POST', headers:{'X-CSRFToken':csrf}});
                    const statusData = await statusResponse.json();
                    if (statusResponse.ok && statusData.payment_status === 'PAID') url.searchParams.set('celebration', '1');
                } catch (_) { /* Payment confirmation remains available on the tracking page. */ }
                window.location.href = url.toString();
            },
            onPending: () => window.location.href = data.order_url,
            onError: () => window.location.href = data.order_url,
            onClose: () => window.location.href = data.order_url
        });
    } catch (error) { showCheckoutError(error.message); button.disabled = false; }
});

function updateCheckoutTotal() {
    const shipping = checkoutForm.querySelector('[name="fulfillment_method"]:checked').value === 'self_pickup' ? 0 : Number(selectedShipping?.cost || 0);
    const discount = Math.min(promotionDiscount, subtotal);
    const voucherDiscount = voucherQuote ? Number(voucherQuote.goods_discount || 0) + Number(voucherQuote.shipping_discount || 0) : 0;
    document.getElementById('checkoutShippingCost').textContent = shipping ? `Rp ${shipping.toLocaleString('id-ID')}` : (checkoutForm.querySelector('[name="fulfillment_method"]:checked').value === 'self_pickup' ? 'Gratis' : 'Pilih kurir');
    document.getElementById('checkoutDiscountRow').hidden = !discount;
    document.getElementById('checkoutDiscount').textContent = `- Rp ${discount.toLocaleString('id-ID')}`;
    document.getElementById('checkoutVoucherDiscountRow').hidden = !voucherDiscount;
    document.getElementById('checkoutVoucherDiscount').textContent = `- Rp ${voucherDiscount.toLocaleString('id-ID')}`;
    document.getElementById('checkoutTotal').textContent = `Rp ${Math.max(0, subtotal + shipping - discount - voucherDiscount).toLocaleString('id-ID')}`;
}
checkoutForm.querySelectorAll('[name="fulfillment_method"]').forEach(input => input.addEventListener('change', () => {
    const pickup = input.checked && input.value === 'self_pickup';
    if (!input.checked) return;
    document.getElementById('courierCheckoutFields').hidden = pickup;
    document.getElementById('selfPickupFields').hidden = !pickup;
    if (!pickup && deliveryMap) setTimeout(() => deliveryMap.invalidateSize(), 0);
    document.querySelector('[name="shipping_address"]').required = !pickup;
    updateCheckoutTotal();
    if (voucherSelect.value) previewVoucher();
}));
const pickupDateInput = document.getElementById('pickupDate');
if (new Date().getHours() >= 17) {
    const nextDay = new Date(); nextDay.setDate(nextDay.getDate() + 1);
    pickupDateInput.min = `${nextDay.getFullYear()}-${String(nextDay.getMonth() + 1).padStart(2, '0')}-${String(nextDay.getDate()).padStart(2, '0')}`;
}
pickupDateInput.addEventListener('input', event => {
    if (event.target.value && new Date(`${event.target.value}T00:00:00`).getDay() === 0) {
        showCheckoutError('Pengambilan di pabrik tidak tersedia hari Minggu. Pilih tanggal Senin-Sabtu.');
        event.target.value = '';
    } else showCheckoutError('');
});

function clearDeliveryPin() {
    pinSaved = false; candidatePin = null;
    document.getElementById('deliveryLatitude').value = '';
    document.getElementById('deliveryLongitude').value = '';
    if (deliveryMarker && deliveryMap) deliveryMap.removeLayer(deliveryMarker);
    deliveryMarker = null;
    document.getElementById('pinCoordinates').textContent = 'Titik belum dipilih.';
    document.getElementById('confirmDeliveryPin').textContent = 'Gunakan titik ini';
    document.getElementById('confirmDeliveryPin').disabled = true;
}
function updatePin(latlng, label) {
    candidatePin = L.latLng(latlng.lat, latlng.lng);
    pinSaved = false;
    document.getElementById('deliveryLatitude').value = '';
    document.getElementById('deliveryLongitude').value = '';
    if (deliveryMarker) {
        deliveryMarker.setLatLng(candidatePin);
    } else {
        deliveryMarker = L.marker(candidatePin, {draggable:true}).addTo(deliveryMap);
        deliveryMarker.on('dragend', () => updatePin(deliveryMarker.getLatLng()));
    }
    setMapLocked(false);
    document.getElementById('pinCoordinates').textContent = `Koordinat pilihan: ${candidatePin.lat.toFixed(6)}, ${candidatePin.lng.toFixed(6)} (belum disimpan)`;
    document.getElementById('pinAddressPreview').textContent = label || 'Mencari nama jalan dari titik peta...';
    document.getElementById('confirmDeliveryPin').disabled = false;
    reverseGeocode(candidatePin);
}
async function reverseGeocode(point) {
    try {
        const url = `https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${point.lat}&lon=${point.lng}&zoom=18&addressdetails=1`;
        const response = await fetch(url, {headers:{'Accept-Language':'id'}});
        if (!response.ok) return;
        const data = await response.json();
        if (candidatePin === point || (candidatePin && Math.abs(candidatePin.lat-point.lat)<0.000001 && Math.abs(candidatePin.lng-point.lng)<0.000001)) {
            document.getElementById('pinAddressPreview').textContent = data.display_name || 'Alamat jalan tidak ditemukan; koordinat tetap dapat dipakai.';
        }
    } catch (_) { document.getElementById('pinAddressPreview').textContent = 'Nama jalan tidak tersedia. Koordinat pin tetap dapat dipilih.'; }
}
async function findMapLocation(query) {
    const region = document.getElementById('destinationLabel')?.value || '';
    const searches = [region ? `${query}, ${region}` : '', `${query}, Depok, Jawa Barat`, query]
        .filter((value, index, values) => value && values.indexOf(value) === index);
    for (const search of searches) {
        const response = await fetch(`${mapGeocodeUrl}?q=${encodeURIComponent(search)}`, {credentials:'same-origin'});
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'Pencarian lokasi gagal.');
        const result = data.results && data.results[0];
        if (result) return {point:L.latLng(Number(result.lat), Number(result.lon)), label:result.label};
    }
    return null;
}
async function geocodeAddress(query) {
    const parts = query.split(/[\s,]+/).map(part => part.trim()).filter(Boolean);
    const candidates = [query, parts.slice(0, 3).join(', '), parts.slice(-3).join(', '), ...parts.map((_, index) => parts.slice(index, index + 3).join(', '))]
        .filter((value, index, values) => value.length >= 3 && values.indexOf(value) === index);
    let result = null;
    for (const candidate of candidates) {
        result = await findMapLocation(candidate);
        if (result) break;
    }
    if (!result) throw new Error('Lokasi tidak ditemukan. Coba nama jalan, kecamatan, atau kota.');
    deliveryMap.setView(result.point, 18);
    updatePin(result.point, result.label);
}
async function centerMapOnDestination(label) {
    if (!deliveryMap) return;
    try {
        const parts = label.split(',').map(part => part.trim()).filter(Boolean);
        const candidates = [label, parts.slice(0, 3).join(', '), parts.slice(0, 2).join(', ')];
        for (const candidate of candidates) {
            if (!candidate) continue;
            const result = await findMapLocation(candidate);
            if (result) {
                deliveryMap.setView(result.point, 15);
                updatePin(result.point, result.label);
                document.getElementById('pinSearch').value = candidate;
                return;
            }
        }
        document.getElementById('pinAddressPreview').textContent = 'Wilayah tujuan dipilih. Cari nama jalan atau klik peta untuk menentukan pin rumah.';
    } catch (_) { document.getElementById('pinAddressPreview').textContent = 'Wilayah tujuan dipilih. Cari nama jalan atau klik peta untuk menentukan pin rumah.'; }
}
function setMapLocked(locked) {
    if (!deliveryMap) return;
    const methods = ['dragging','touchZoom','scrollWheelZoom','doubleClickZoom','boxZoom','keyboard'];
    methods.forEach(name => { const handler = deliveryMap[name]; if (handler) locked ? handler.disable() : handler.enable(); });
    if (deliveryMarker && deliveryMarker.dragging) locked ? deliveryMarker.dragging.disable() : deliveryMarker.dragging.enable();
    deliveryMap.getContainer().style.cursor = locked ? 'default' : 'crosshair';
}
document.getElementById('confirmDeliveryPin').addEventListener('click', event => {
    const button = event.currentTarget;
    if (pinSaved) {
        pinSaved = false;
        document.getElementById('deliveryLatitude').value = '';
        document.getElementById('deliveryLongitude').value = '';
        document.getElementById('pinCoordinates').textContent = candidatePin ? `Titik baru belum disimpan: ${candidatePin.lat.toFixed(6)}, ${candidatePin.lng.toFixed(6)}` : 'Pilih titik baru di peta.';
        button.textContent = 'Simpan titik ini';
        setMapLocked(false);
        return;
    }
    if (!candidatePin) return;
    pinSaved = true;
    document.getElementById('deliveryLatitude').value = candidatePin.lat.toFixed(6);
    document.getElementById('deliveryLongitude').value = candidatePin.lng.toFixed(6);
    document.getElementById('pinCoordinates').textContent = `Titik tersimpan bersama pesanan: ${candidatePin.lat.toFixed(6)}, ${candidatePin.lng.toFixed(6)}`;
    button.textContent = 'Ubah titik alamat';
    setMapLocked(true);
    showCheckoutError('');
});
document.getElementById('pinSearchButton').addEventListener('click', async () => {
    const query = document.getElementById('pinSearch').value.trim();
    if (query.length < 3) { showCheckoutError('Ketik nama jalan atau alamat yang lebih lengkap.'); return; }
    const button = document.getElementById('pinSearchButton');
    button.disabled = true;
    document.getElementById('pinAddressPreview').textContent = 'Sedang mencari lokasi...';
    try { await geocodeAddress(query); showCheckoutError(''); }
    catch (error) {
        document.getElementById('pinAddressPreview').textContent = error.message;
        showCheckoutError(error.message);
    }
    finally { button.disabled = false; }
});
document.getElementById('pinSearch').addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); document.getElementById('pinSearchButton').click(); } });
if (window.L) {
    deliveryMap = L.map('deliveryMap').setView([-2.5, 118], 5);
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
        maxZoom: 19,
        referrerPolicy: 'strict-origin-when-cross-origin',
        attribution: '&copy; OpenStreetMap contributors'
    }).addTo(deliveryMap);
    deliveryMap.on('click', event => updatePin(event.latlng));
}

