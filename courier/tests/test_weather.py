import json
from io import BytesIO
from unittest.mock import patch

from django.core.cache import cache
from django.test import RequestFactory, SimpleTestCase

from courier.api_views import weather as dashboard_weather
from courier.weather import current_weather, location_name


class WeatherLocationTests(SimpleTestCase):
    def test_dashboard_weather_endpoint_uses_browser_coordinates(self):
        request = RequestFactory().get(
            "/api/courier/weather/",
            {"lat": "-6.59", "lng": "106.79"},
        )
        expected = {
            "location": "Bogor",
            "temperature": 27,
            "text": "Berawan sebagian",
            "icon": "cloud-sun",
            "rain": False,
        }

        with (
            patch("courier.api_views.weather_coordinates", return_value=(-6.59, 106.79)),
            patch("courier.api_views.current_weather", return_value=expected) as current,
        ):
            response = dashboard_weather(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(response.content)["weather"], expected)
        current.assert_called_once_with(-6.59, 106.79)

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    @patch("courier.weather.urllib.request.urlopen")
    def test_location_name_uses_city_from_reverse_geocoding(self, urlopen):
        urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "address": {"city": "Bogor", "county": "Bogor"},
        }).encode()

        self.assertEqual(location_name(-6.59, 106.79), "Bogor")
        urlopen.assert_called_once()

    @patch("courier.weather.urllib.request.urlopen", side_effect=TimeoutError)
    def test_reverse_geocoding_failure_does_not_raise(self, _urlopen):
        self.assertIsNone(location_name(-6.59, 106.79))

    @patch("courier.weather.location_name", return_value="Bogor")
    @patch("courier.weather.urllib.request.urlopen")
    def test_weather_payload_uses_reverse_geocoded_name(self, urlopen, _location_name):
        urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "current": {"temperature_2m": 27.4, "weather_code": 2, "precipitation": 0},
        }).encode()

        weather = current_weather(-6.59, 106.79)

        self.assertEqual(weather["location"], "Bogor")
        self.assertEqual(weather["temperature"], 27)

    @patch("courier.weather.location_name", return_value=None)
    @patch("courier.weather.urllib.request.urlopen")
    def test_weather_falls_back_when_location_name_is_unavailable(self, urlopen, _location_name):
        urlopen.return_value.__enter__.return_value.read.return_value = json.dumps({
            "current": {"temperature_2m": 27, "weather_code": 2, "precipitation": 0},
        }).encode()

        weather = current_weather(-6.59, 106.79)

        self.assertEqual(weather["location"], "Lokasi saat ini")
