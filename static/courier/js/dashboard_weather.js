(function () {
    "use strict";

    var card = document.getElementById("courier-weather-card");
    if (!card || !navigator.geolocation) return;

    function iconMarkup(isRain) {
        if (isRain) {
            return '<svg viewBox="0 0 24 24" focusable="false"><path d="M7.5 16.5h9a4 4 0 0 0 .4-8 5.5 5.5 0 0 0-10.5 1.2 3.5 3.5 0 0 0 1.1 6.8Z"/><path d="m9 18-1 2m5-2-1 2m5-2-1 2"/></svg>';
        }
        return '<svg viewBox="0 0 24 24" focusable="false"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M2 12h2m16 0h2M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42"/></svg>';
    }

    navigator.geolocation.getCurrentPosition(function (position) {
        var url = new URL(card.dataset.weatherUrl, window.location.origin);
        url.searchParams.set("lat", position.coords.latitude);
        url.searchParams.set("lng", position.coords.longitude);

        fetch(url.toString(), {
            credentials: "same-origin",
            headers: { "X-Requested-With": "XMLHttpRequest" }
        })
            .then(function (response) {
                if (!response.ok) throw new Error("Weather request failed");
                return response.json();
            })
            .then(function (payload) {
                var weather = payload && payload.weather;
                if (!payload || !payload.ok || !weather) return;

                var summary = card.querySelector("[data-weather-summary]");
                var caption = card.querySelector("[data-weather-caption]");
                var status = card.querySelector("[data-weather-status]");
                var icon = card.querySelector("[data-weather-icon]");
                var location = weather.location || "Lokasi saat ini";
                var raining = Boolean(weather.rain);

                if (summary) summary.textContent = location + " · " + weather.temperature + "° " + weather.text;
                if (caption) caption.textContent = (raining ? "Cuaca hujan" : "Cuaca terkini") + " · via Open-Meteo";
                if (status) {
                    status.textContent = raining ? "Waspada" : "Aman";
                    status.classList.toggle("is-warn", raining);
                }
                if (icon) icon.innerHTML = iconMarkup(raining);
                card.title = raining ? "Sedang hujan, berkendara hati-hati" : "Cuaca " + location;
            })
            .catch(function () {
                // Keep the server-rendered Depok weather when GPS or the API is unavailable.
            });
    }, function () {
        // Location is optional; the server-rendered Depok weather remains visible.
    }, {
        enableHighAccuracy: false,
        maximumAge: 60000,
        timeout: 10000
    });
})();
