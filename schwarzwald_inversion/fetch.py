"""Open-Meteo DWD-ICON, nur mit der Python-Standardbibliothek."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from schwarzwald_inversion.locations import Location

API_URL = "https://api.open-meteo.com/v1/dwd-icon"
USER_AGENT = "schwarzwald-inversion/1.0 (local weather alert)"
HOURLY_BASE = (
    "temperature_2m",
    "cloud_cover",
    "cloud_cover_low",
    "sunshine_duration",
    "direct_radiation",
)
HOURLY_UPPER = ("temperature_925hPa", "temperature_850hPa")
TIMEZONE = "Europe/Berlin"


class FetchError(Exception):
    """Wetterdaten konnten nicht gelesen werden."""


class ApiRejected(FetchError):
    """Die API lehnt die Variablenliste ab (HTTP 400 oder error-Objekt)."""


@dataclass
class HourlySeries:
    location: Location
    elevation_m: float
    times: list[str]
    temperature_2m: list[float | None]
    cloud_cover: list[float | None]
    cloud_cover_low: list[float | None]
    sunshine_duration: list[float | None]
    direct_radiation: list[float | None]
    temperature_925hPa: list[float | None] | None = None
    temperature_850hPa: list[float | None] | None = None


@dataclass
class Forecast:
    series: list[HourlySeries]
    upper_levels: bool
    warnings: list[str] = field(default_factory=list)


def fetch_forecast(
    locations: list[Location] | tuple[Location, ...],
    *,
    forecast_days: int = 4,
    opener=urllib.request.urlopen,
    sleep=None,
    timeout: float = 30,
) -> Forecast:
    """Lädt alle Orte in einem Aufruf. Druckflächen sind ein Bonus, kein Abbruch."""
    if sleep is None:
        import time

        sleep = time.sleep
    try:
        payload = _get_json(
            _build_url(locations, include_upper=True, forecast_days=forecast_days),
            opener=opener,
            sleep=sleep,
            timeout=timeout,
        )
        return _parse(payload, locations, upper_requested=True)
    except ApiRejected:
        payload = _get_json(
            _build_url(locations, include_upper=False, forecast_days=forecast_days),
            opener=opener,
            sleep=sleep,
            timeout=timeout,
        )
        forecast = _parse(payload, locations, upper_requested=False)
        forecast.warnings.insert(
            0,
            "Druckflächen-Temperaturen (925/850 hPa) werden nicht geliefert, "
            "der Score nutzt nur den Höhengradienten.",
        )
        return forecast


def _build_url(locations, *, include_upper: bool, forecast_days: int) -> str:
    hourly = list(HOURLY_BASE)
    if include_upper:
        hourly.extend(HOURLY_UPPER)
    params = {
        "latitude": ",".join(f"{loc.latitude:.5f}" for loc in locations),
        "longitude": ",".join(f"{loc.longitude:.5f}" for loc in locations),
        "hourly": ",".join(hourly),
        "timezone": TIMEZONE,
        "forecast_days": str(forecast_days),
    }
    return API_URL + "?" + urllib.parse.urlencode(params)


def _get_json(url: str, *, opener, sleep, timeout: float, attempts: int = 3):
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            payload = _request(url, opener=opener, timeout=timeout)
        except ApiRejected:
            raise
        except FetchError as exc:
            last = exc
        except json.JSONDecodeError as exc:
            last = FetchError(f"Ungültige JSON-Antwort: {exc}")
        else:
            if isinstance(payload, dict) and payload.get("error"):
                raise ApiRejected(str(payload.get("reason") or "API-Fehler"))
            return payload
        if attempt < attempts:
            sleep(min(2 * attempt, 8))
    assert last is not None
    raise last


def _request(url: str, *, opener, timeout: float):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        with opener(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 400:
            raise ApiRejected(f"HTTP 400") from exc
        raise FetchError(f"HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise FetchError(f"Netzwerkfehler: {exc.reason}") from exc
    except (TimeoutError, OSError) as exc:
        raise FetchError(f"Netzwerkfehler: {exc}") from exc
    return json.loads(raw.decode("utf-8"))


def _parse(payload, locations, *, upper_requested: bool) -> Forecast:
    if isinstance(payload, dict):
        items = [payload]
    elif isinstance(payload, list):
        items = payload
    else:
        raise FetchError("Unerwartetes Antwortformat von Open-Meteo.")
    if len(items) != len(locations):
        raise FetchError(
            f"Open-Meteo lieferte {len(items)} Orte, erwartet {len(locations)}."
        )
    series: list[HourlySeries] = []
    warnings: list[str] = []
    for location, item in zip(locations, items):
        series.append(_parse_location(location, item, warnings, upper_requested))
    upper_levels = any(
        series_item.temperature_925hPa or series_item.temperature_850hPa
        for series_item in series
    )
    if upper_requested and not upper_levels:
        warnings.append("Druckflächen-Temperaturen fehlen in der Antwort.")
    return Forecast(series=series, upper_levels=upper_levels, warnings=warnings)


def _parse_location(location: Location, item, warnings: list[str], upper_requested: bool) -> HourlySeries:
    if not isinstance(item, dict):
        raise FetchError(f"Ungültiger Datensatz für {location.name}.")
    if item.get("error"):
        raise FetchError(f"{location.name}: {item.get('reason') or 'API-Fehler'}")
    grid_lat = item.get("latitude")
    grid_lon = item.get("longitude")
    if isinstance(grid_lat, (int, float)) and isinstance(grid_lon, (int, float)):
        if abs(grid_lat - location.latitude) > 0.2 or abs(grid_lon - location.longitude) > 0.2:
            warnings.append(
                f"{location.name}: Wettergitter {grid_lat:.3f},{grid_lon:.3f} "
                "liegt weit vom angefragten Punkt."
            )
    elevation = item.get("elevation")
    if not isinstance(elevation, (int, float)):
        elevation = location.expected_elevation_m
        warnings.append(f"{location.name}: keine Höhe in der Antwort, nutze {elevation:.0f} m.")
    elif abs(elevation - location.expected_elevation_m) > 80:
        warnings.append(
            f"{location.name}: Open-Meteo-Höhe {elevation:.0f} m weicht von "
            f"erwartet {location.expected_elevation_m:.0f} m ab."
        )
    hourly = item.get("hourly") or {}
    times = list(hourly.get("time") or [])
    if not times:
        raise FetchError(f"{location.name}: keine Stundendaten.")

    def column(name: str, *, required: bool) -> list | None:
        values = hourly.get(name)
        if values is None:
            if required:
                raise FetchError(f"{location.name}: Variable {name} fehlt.")
            return None
        if len(values) != len(times):
            raise FetchError(f"{location.name}: Stundewerte für {name} passen nicht zur Zeitachse.")
        return list(values)

    return HourlySeries(
        location=location,
        elevation_m=float(elevation),
        times=times,
        temperature_2m=column("temperature_2m", required=True),
        cloud_cover=column("cloud_cover", required=True),
        cloud_cover_low=column("cloud_cover_low", required=True),
        sunshine_duration=column("sunshine_duration", required=True),
        direct_radiation=column("direct_radiation", required=True),
        temperature_925hPa=column("temperature_925hPa", required=False) if upper_requested else None,
        temperature_850hPa=column("temperature_850hPa", required=False) if upper_requested else None,
    )
