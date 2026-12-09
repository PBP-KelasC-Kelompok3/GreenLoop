(() => {
    const dialog = document.getElementById('deactivation-dialog');
    if (!dialog) return;

    const openButton = document.getElementById('open-deactivation-dialog');
    const cancelButton = document.getElementById('cancel-deactivation');
    const form = document.getElementById('deactivation-form');
    const passwordInput = document.getElementById('deactivation-password');
    const confirmButton = document.getElementById('confirm-deactivation');
    const errorMessage = document.getElementById('deactivation-error');
    const csrfInput = form.querySelector('[name="csrfmiddlewaretoken"]');
    let requestInProgress = false;

    function showError(message) {
        errorMessage.textContent = message;
        errorMessage.hidden = false;
    }

    function clearError() {
        errorMessage.textContent = '';
        errorMessage.hidden = true;
    }

    openButton.addEventListener('click', () => {
        clearError();
        passwordInput.value = '';
        dialog.showModal();
        passwordInput.focus();
    });

    cancelButton.addEventListener('click', () => {
        if (!requestInProgress) dialog.close();
    });

    dialog.addEventListener('cancel', (event) => {
        if (requestInProgress) event.preventDefault();
    });

    form.addEventListener('submit', async (event) => {
        event.preventDefault();
        if (requestInProgress) return;
        clearError();

        if (!passwordInput.value) {
            showError('Masukkan password Anda untuk melanjutkan.');
            passwordInput.focus();
            return;
        }

        requestInProgress = true;
        confirmButton.disabled = true;
        cancelButton.disabled = true;
        confirmButton.textContent = 'Memproses...';

        try {
            const response = await fetch(dialog.dataset.endpoint, {
                method: 'DELETE',
                credentials: 'same-origin',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfInput.value,
                },
                body: JSON.stringify({ password: passwordInput.value }),
            });
            const data = await response.json().catch(() => ({}));

            if (!response.ok) {
                const passwordError = Array.isArray(data.password) ? data.password[0] : data.password;
                showError(passwordError || data.detail || 'Akun belum dapat dinonaktifkan. Silakan coba lagi.');
                return;
            }

            window.location.assign(dialog.dataset.loginUrl);
        } catch (_error) {
            showError('Tidak dapat terhubung ke server. Periksa koneksi Anda lalu coba lagi.');
        } finally {
            requestInProgress = false;
            confirmButton.disabled = false;
            cancelButton.disabled = false;
            confirmButton.textContent = 'Nonaktifkan Akun';
        }
    });
})();
