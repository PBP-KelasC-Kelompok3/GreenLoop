document.addEventListener("DOMContentLoaded", function () {

    /* ===== Akordeon (panah berputar ketika membuka/menutup panel) ===== */
    document.querySelectorAll("[data-accordion-toggle]").forEach(function (btn) {
        btn.addEventListener("click", function () {
            var panel = document.getElementById(btn.getAttribute("aria-controls"));
            var isOpen = btn.getAttribute("aria-expanded") === "true";

            btn.setAttribute("aria-expanded", String(!isOpen));
            panel.hidden = isOpen;
        });
    });

    /* ===== Helper tampilan ===== */
    function showMessage(form, text, type) {
        var box = form.querySelector("[data-form-message]");
        if (!box) return;

        box.className = "form-message " + (type === "ok" ? "is-ok" : "is-error");
        box.textContent = text;
        box.hidden = false;
    }

    function clearFeedback(form) {
        var box = form.querySelector("[data-form-message]");
        if (box) box.hidden = true;

        form.querySelectorAll("[data-error-for]").forEach(function (el) {
            el.textContent = "";
            el.hidden = true;
        });
        form.querySelectorAll(".is-invalid").forEach(function (el) {
            el.classList.remove("is-invalid");
            el.removeAttribute("aria-invalid");
            delete el.dataset.clientInvalid;
        });
    }

    function showErrors(form, errors) {
        var general = [];

        Object.keys(errors).forEach(function (field) {
            var text = errors[field].join(" ");
            var slot = form.querySelector('[data-error-for="' + field + '"]');
            var input = form.querySelector('[name="' + field + '"]');

            if (slot) {
                slot.textContent = text;
                slot.hidden = false;
                if (input) {
                    input.classList.add("is-invalid");
                    input.setAttribute("aria-invalid", "true");
                }
            } else {
                general.push(text);
            }
        });

        showMessage(
            form,
            general.length ? general.join(" ") : "Periksa kembali isian yang bertanda merah.",
            "error"
        );
    }

    // Isi ulang teks di halaman (nama, plat, dll.) setelah profil berubah
    function applyBindings(data) {
        Object.keys(data).forEach(function (key) {
            if (key === "initials" && document.querySelector("[data-profile-avatar] img")) return;
            document.querySelectorAll('[data-bind="' + key + '"]').forEach(function (el) {
                el.textContent = data[key];
            });
        });

        if (typeof data.is_on_duty === "boolean") {
            var dutyBadge = document.querySelector("[data-duty-status]");
            if (dutyBadge) {
                dutyBadge.classList.toggle("pill--ok", data.is_on_duty);
                dutyBadge.classList.toggle("pill--off", !data.is_on_duty);
            }
        }
    }

    function profileSnapshot(form) {
        return ["full_name", "username", "email", "plate_number", "vehicle_type"]
            .map(function (name) { return form.elements[name].value.trim(); })
            .join("\u0000");
    }

    function clientError(form, name, message, touched) {
        var input = form.elements[name];
        var slot = form.querySelector('[data-error-for="' + name + '"]');
        if (!input || !slot || !touched) return;
        if (message) {
            slot.textContent = message;
            slot.hidden = false;
            input.classList.add("is-invalid");
            input.setAttribute("aria-invalid", "true");
            input.dataset.clientInvalid = "true";
        } else if (input.dataset.clientInvalid === "true") {
            slot.textContent = "";
            slot.hidden = true;
            input.classList.remove("is-invalid");
            input.removeAttribute("aria-invalid");
            delete input.dataset.clientInvalid;
        }
    }

    function refreshFormState(form) {
        var button = form.querySelector('button[type="submit"]');
        if (!button) return;
        var ready = false;

        if (form.dataset.validate === "profile") {
            var values = {
                full_name: form.elements.full_name.value.trim(),
                username: form.elements.username.value.trim(),
                email: form.elements.email.value.trim(),
                plate_number: form.elements.plate_number.value.trim(),
                vehicle_type: form.elements.vehicle_type.value
            };
            var errors = {
                full_name: !values.full_name ? "Nama lengkap wajib diisi." :
                    (values.full_name.length > 150 ? "Nama maksimal 150 karakter." :
                    (/^[\p{L}][\p{L}\s'.-]*$/u.test(values.full_name) ? "" : "Nama lengkap hanya boleh berisi huruf, spasi, tanda hubung, apostrof, atau titik.")),
                username: values.username ? (values.username.length > 150 ? "Username maksimal 150 karakter." : "") : "Username wajib diisi.",
                email: values.email ? (/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(values.email) ? "" : "Format email tidak valid.") : "Email wajib diisi.",
                plate_number: values.plate_number ? (/^[A-Za-z]{1,2}\s?\d{1,4}\s?[A-Za-z]{0,3}$/.test(values.plate_number) ? "" : "Format plat nomor tidak valid. Contoh: B 1234 KZT.") : "Plat nomor wajib diisi.",
                vehicle_type: values.vehicle_type ? "" : "Jenis armada wajib dipilih."
            };
            var usernameValid = /^[\p{L}\p{N}_@.+-]+$/u.test(values.username);
            if (values.username && !usernameValid && !errors.username) {
                errors.username = "Username berisi karakter yang tidak didukung.";
            }
            Object.keys(errors).forEach(function (name) {
                clientError(form, name, errors[name], form.elements[name].dataset.touched === "true");
            });
            ready = Object.keys(errors).every(function (name) { return !errors[name]; }) &&
                profileSnapshot(form) !== form.dataset.initialSnapshot;
        } else if (form.dataset.validate === "password") {
            var oldPassword = form.elements.old_password.value;
            var newPassword = form.elements.new_password1.value;
            var confirmation = form.elements.new_password2.value;
            var errors = {
                old_password: oldPassword ? "" : "Kata sandi saat ini wajib diisi.",
                new_password1: !newPassword ? "Kata sandi baru wajib diisi." :
                    (newPassword.length < 8 ? "Kata sandi minimal 8 karakter." :
                    (newPassword === oldPassword ? "Kata sandi baru harus berbeda dari kata sandi saat ini." : "")),
                new_password2: !confirmation ? "Konfirmasi kata sandi wajib diisi." :
                    (confirmation === newPassword ? "" : "Kata sandi baru tidak sama.")
            };
            Object.keys(errors).forEach(function (name) {
                clientError(form, name, errors[name], form.elements[name].dataset.touched === "true");
            });
            ready = Object.keys(errors).every(function (name) { return !errors[name]; });
        }

        button.disabled = !ready || form.dataset.submitting === "true";
    }

    document.querySelectorAll("form[data-validate]").forEach(function (form) {
        if (form.dataset.validate === "profile") {
            form.dataset.initialSnapshot = profileSnapshot(form);
        }
        Array.from(form.elements).forEach(function (field) {
            if (!field.name) return;
            ["input", "change", "blur"].forEach(function (eventName) {
                field.addEventListener(eventName, function () {
                    field.dataset.touched = "true";
                    if (eventName !== "blur") {
                        var slot = form.querySelector('[data-error-for="' + field.name + '"]');
                        if (slot && field.dataset.clientInvalid !== "true") {
                            slot.textContent = "";
                            slot.hidden = true;
                            field.classList.remove("is-invalid");
                            field.removeAttribute("aria-invalid");
                        }
                    }
                    refreshFormState(form);
                });
            });
        });
        refreshFormState(form);
    });

    var photoAvatar = document.querySelector("[data-profile-avatar]");
    var photoInput = document.getElementById("profile-photo-input");
    var photoMessage = document.getElementById("profile-photo-message");
    if (photoAvatar && photoInput) {
        var openPhotoPicker = function () {
            if (photoAvatar.getAttribute("aria-disabled") !== "true") photoInput.click();
        };
        photoAvatar.addEventListener("click", openPhotoPicker);
        photoAvatar.addEventListener("keydown", function (event) {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                openPhotoPicker();
            }
        });
        photoInput.addEventListener("change", function () {
            var file = photoInput.files && photoInput.files[0];
            if (!file) return;
            var form = document.querySelector("form[data-ajax-form] [name=csrfmiddlewaretoken]").form;
            var payload = new FormData();
            payload.append("profile_photo", file);
            payload.append("csrfmiddlewaretoken", form.querySelector('[name="csrfmiddlewaretoken"]').value);
            photoAvatar.setAttribute("aria-disabled", "true");
            if (photoMessage) { photoMessage.hidden = true; }

            fetch(photoAvatar.dataset.photoUrl, {
                method: "POST",
                body: payload,
                credentials: "same-origin",
                headers: { "X-Requested-With": "XMLHttpRequest" }
            })
                .then(function (response) {
                    return response.json().then(function (result) {
                        if (!response.ok || !result.ok) throw new Error(result.errors?.profile_photo?.[0] || "Foto tidak dapat disimpan.");
                        return result;
                    });
                })
                .then(function (result) {
                    var avatar = document.querySelector("[data-profile-avatar]");
                    var image = avatar.querySelector("img");
                    if (!image) {
                        image = document.createElement("img");
                        image.alt = "Foto profil kurir";
                        var initials = avatar.querySelector("[data-bind=initials]");
                        if (initials) initials.remove();
                        avatar.insertBefore(image, avatar.querySelector(".profile-photo-trigger"));
                    }
                    image.src = result.photo_url;
                    avatar.classList.remove("profile-avatar--empty");
                    if (photoMessage) {
                        photoMessage.textContent = "Foto profil berhasil diperbarui.";
                        photoMessage.hidden = false;
                    }
                })
                .catch(function (error) {
                    if (photoMessage) {
                        photoMessage.textContent = error.message || "Foto tidak dapat disimpan. Coba lagi.";
                        photoMessage.hidden = false;
                    }
                })
                .finally(function () {
                    photoAvatar.removeAttribute("aria-disabled");
                    photoInput.value = "";
                });
        });
    }

    /* ===== Kirim form lewat AJAX ===== */
    document.querySelectorAll("form[data-ajax-form]").forEach(function (form) {
        form.addEventListener("submit", function (event) {
            event.preventDefault();
            clearFeedback(form);

            var submitBtn = form.querySelector('button[type="submit"]');
            submitBtn.disabled = true;
            form.dataset.submitting = "true";

            fetch(form.action, {
                method: "POST",
                body: new FormData(form),
                credentials: "same-origin",
                headers: { "X-Requested-With": "XMLHttpRequest" }
            })
                .then(function (response) {
                    // Sesi habis -> Django mengarahkan ke halaman login
                    if (response.redirected) {
                        window.location.href = response.url;
                        return null;
                    }
                    return response.json().then(function (payload) {
                        return { status: response.status, payload: payload };
                    });
                })
                .then(function (result) {
                    if (!result) return;

                    if (result.payload.ok) {
                        showMessage(form, result.payload.message, "ok");
                        if (result.payload.data) applyBindings(result.payload.data);
                        if (form.dataset.validate === "profile") {
                            form.dataset.initialSnapshot = profileSnapshot(form);
                        }
                        if (form.hasAttribute("data-reset-on-success")) {
                            form.reset();
                            Array.from(form.elements).forEach(function (field) {
                                delete field.dataset.touched;
                                delete field.dataset.clientInvalid;
                                field.classList.remove("is-invalid");
                                field.removeAttribute("aria-invalid");
                            });
                            form.querySelectorAll("[data-error-for]").forEach(function (slot) {
                                slot.textContent = "";
                                slot.hidden = true;
                            });
                        }
                    } else {
                        showErrors(form, result.payload.errors || {});
                    }
                })
                .catch(function () {
                    showMessage(form, "Terjadi gangguan. Periksa koneksi lalu coba lagi.", "error");
                })
                .finally(function () {
                    form.dataset.submitting = "false";
                    refreshFormState(form);
                });
        });
    });
});
