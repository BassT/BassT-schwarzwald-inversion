"""Testdaten für Score, CLI und ntfy. Keine Netzwerkzugriffe."""

from __future__ import annotations

from schwarzwald_inversion.fetch import Forecast, HourlySeries
from schwarzwald_inversion.locations import LOCATIONS, Location
from schwarzwald_inversion.scoring import STANDARD_LAPSE_C_PER_100M, SpotWindow, UpperAir


def hourly(
    location: Location,
    day: str,
    *,
    temp: float,
    cloud: float,
    low: float,
    sun: float,
    rad: float,
    t925: float | None = None,
    t850: float | None = None,
    elev: float | None = None,
) -> HourlySeries:
    hours = range(10, 15)
    times = [f"{day}T{hour:02d}:00" for hour in hours]
    count = len(times)
    per_hour = sun / count * 3600.0
    return HourlySeries(
        location=location,
        elevation_m=location.expected_elevation_m if elev is None else elev,
        times=times,
        temperature_2m=[temp] * count,
        cloud_cover=[cloud] * count,
        cloud_cover_low=[low] * count,
        sunshine_duration=[per_hour] * count,
        direct_radiation=[rad] * count,
        temperature_925hPa=None if t925 is None else [t925] * count,
        temperature_850hPa=None if t850 is None else [t850] * count,
    )


def spot(location: Location, **overrides) -> SpotWindow:
    data = dict(
        id=location.id,
        name=location.name,
        role=location.role,
        elevation_m=location.expected_elevation_m,
        temperature_c=5.0,
        cloud_cover=50.0,
        cloud_cover_low=50.0,
        sunshine_hours=2.0,
        direct_radiation=40.0,
        window_hours=5.0,
    )
    data.update(overrides)
    return SpotWindow(**data)


def lapse_temp(valley_temp: float, valley_elev: float, elevation: float) -> float:
    return valley_temp + STANDARD_LAPSE_C_PER_100M * ((elevation - valley_elev) / 100.0)


def classic_spots() -> list[SpotWindow]:
    """Tal im Nebel, Auflösung zwischen Kaltenbronn und Unterstmatt, Höhen wärmer als das Tal."""
    profiles = {
        "karlsruhe": dict(temperature_c=1.0, cloud_cover=98, cloud_cover_low=96, sunshine_hours=0.2, direct_radiation=8),
        "dobel": dict(temperature_c=0.4, cloud_cover=92, cloud_cover_low=90, sunshine_hours=0.3, direct_radiation=12),
        "kaltenbronn": dict(temperature_c=0.6, cloud_cover=88, cloud_cover_low=85, sunshine_hours=0.4, direct_radiation=15),
        "unterstmatt": dict(temperature_c=2.4, cloud_cover=20, cloud_cover_low=15, sunshine_hours=4.2, direct_radiation=140),
        "mehliskopf": dict(temperature_c=2.0, cloud_cover=12, cloud_cover_low=8, sunshine_hours=4.5, direct_radiation=160),
        "hornisgrinde": dict(temperature_c=1.6, cloud_cover=10, cloud_cover_low=6, sunshine_hours=4.6, direct_radiation=170),
    }
    return [spot(loc, **profiles[loc.id]) for loc in LOCATIONS]


def classic_upper() -> UpperAir:
    return UpperAir(temperature_925hPa=3.0, temperature_850hPa=1.0)


def classic_series(day: str = "2026-12-13") -> list[HourlySeries]:
    profiles = {
        "karlsruhe": dict(temp=1.0, cloud=98, low=96, sun=0.2, rad=8, t925=3.0, t850=1.0),
        "dobel": dict(temp=0.4, cloud=92, low=90, sun=0.3, rad=12),
        "kaltenbronn": dict(temp=0.6, cloud=88, low=85, sun=0.4, rad=15),
        "unterstmatt": dict(temp=2.4, cloud=20, low=15, sun=4.2, rad=140),
        "mehliskopf": dict(temp=2.0, cloud=12, low=8, sun=4.5, rad=160),
        "hornisgrinde": dict(temp=1.6, cloud=10, low=6, sun=4.6, rad=170),
    }
    return [hourly(loc, day, **profiles[loc.id]) for loc in LOCATIONS]


def sunny_series(day: str = "2026-12-13") -> list[HourlySeries]:
    valley_temp = 8.0
    series = []
    for loc in LOCATIONS:
        temp = valley_temp if loc.is_valley else lapse_temp(valley_temp, 122, loc.expected_elevation_m)
        series.append(
            hourly(
                loc,
                day,
                temp=temp,
                cloud=8,
                low=4,
                sun=4.5,
                rad=160,
                t925=-2.0 if loc.is_valley else None,
                t850=-8.0 if loc.is_valley else None,
            )
        )
    return series


def make_fetch(series: list[HourlySeries], warnings: list[str] | None = None):
    def _fetch(locations, **kwargs):
        del locations, kwargs
        return Forecast(series=series, upper_levels=True, warnings=list(warnings or []))

    return _fetch
