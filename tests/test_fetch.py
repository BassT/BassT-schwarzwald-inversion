"""Parser und der Rückfall, wenn Druckflächen nicht akzeptiert werden."""

from __future__ import annotations

import io
import json
import unittest
import urllib.error

from schwarzwald_inversion.fetch import FetchError, fetch_forecast
from schwarzwald_inversion.locations import LOCATIONS


def _payload(location, *, upper=False):
    times = [f"2026-12-13T{hour:02d}:00" for hour in range(10, 15)]
    hourly = {
        "time": times,
        "temperature_2m": [1.0] * 5,
        "cloud_cover": [10] * 5,
        "cloud_cover_low": [8] * 5,
        "sunshine_duration": [1800.0] * 5,
        "direct_radiation": [40.0] * 5,
    }
    if upper:
        hourly["temperature_925hPa"] = [0.5] * 5
        hourly["temperature_850hPa"] = [-4.0] * 5
    return {
        "latitude": location.latitude,
        "longitude": location.longitude,
        "elevation": location.expected_elevation_m,
        "hourly": hourly,
    }


class Response:
    def __init__(self, payload):
        self.status = 200
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FetchTests(unittest.TestCase):
    def test_parses_upper_levels_for_a_single_object(self):
        location = LOCATIONS[0]
        seen = []

        def opener(request, timeout=30):
            del timeout
            seen.append(request.full_url)
            return Response(_payload(location, upper=True))

        forecast = fetch_forecast([location], opener=opener, sleep=lambda _seconds: None)
        self.assertEqual(len(seen), 1)
        self.assertIn("temperature_925hPa", seen[0])
        self.assertTrue(forecast.upper_levels)
        self.assertEqual(forecast.series[0].elevation_m, 122)
        self.assertEqual(forecast.series[0].temperature_925hPa[0], 0.5)
        self.assertEqual(forecast.warnings, [])

    def test_http_400_retries_without_pressure_levels(self):
        location = LOCATIONS[0]
        seen = []

        def opener(request, timeout=30):
            del timeout
            seen.append(request.full_url)
            if "temperature_925hPa" in request.full_url:
                raise urllib.error.HTTPError(
                    url=request.full_url,
                    code=400,
                    msg="bad",
                    hdrs=None,
                    fp=io.BytesIO(b'{"reason":"unknown"}'),
                )
            return Response(_payload(location, upper=False))

        forecast = fetch_forecast([location], opener=opener, sleep=lambda _seconds: None)
        self.assertEqual(len(seen), 2)
        self.assertNotIn("temperature_925hPa", seen[1])
        self.assertFalse(forecast.upper_levels)
        self.assertIsNone(forecast.series[0].temperature_925hPa)
        self.assertTrue(forecast.warnings)

    def test_network_errors_are_retried_then_raised(self):
        sleeps = []

        def opener(request, timeout=30):
            del request, timeout
            raise urllib.error.URLError("timed out")

        with self.assertRaises(FetchError):
            fetch_forecast(
                [LOCATIONS[0]],
                opener=opener,
                sleep=lambda seconds: sleeps.append(seconds),
            )
        self.assertEqual(sleeps, [2, 4])

    def test_retries_then_succeeds(self):
        calls = {"n": 0}

        def opener(request, timeout=30):
            del request, timeout
            calls["n"] += 1
            if calls["n"] < 3:
                raise urllib.error.URLError("timed out")
            return Response(_payload(LOCATIONS[0], upper=True))

        forecast = fetch_forecast([LOCATIONS[0]], opener=opener, sleep=lambda _seconds: None)
        self.assertEqual(calls["n"], 3)
        self.assertEqual(len(forecast.series), 1)

    def test_location_count_mismatch(self):
        def opener(request, timeout=30):
            del request, timeout
            return Response([_payload(LOCATIONS[0], upper=True)])

        with self.assertRaises(FetchError):
            fetch_forecast(LOCATIONS[:2], opener=opener, sleep=lambda _seconds: None)

    def test_elevation_drift_warns(self):
        location = LOCATIONS[0]
        payload = _payload(location, upper=True)
        payload["elevation"] = 400

        def opener(request, timeout=30):
            del request, timeout
            return Response(payload)

        forecast = fetch_forecast([location], opener=opener, sleep=lambda _seconds: None)
        self.assertTrue(any("400" in warning for warning in forecast.warnings))
