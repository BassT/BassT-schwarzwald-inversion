"""Inversionsscore für das Mittagsfenster 10–15 Uhr Europe/Berlin.

Der Score (0–100) setzt sich aus drei Teilen zusammen:

- Talnebel Karlsruhe (0–40): hohe tiefe Bewölkung, wenig Sonne
- Bergsonne (0–35): klare und strahlungsreiche Höhenlagen
- Temperatur (0–25): deutlich wärmere Höhen wiegen stark, ein flacher
  oder negativer Gradient bleibt klein; plus ein kleiner Bonus aus
  925 hPa / 850 hPa über Karlsruhe

Berg- und Temperaturpunkte werden mit dem Talnebel gewichtet. Volle
Wertung ab einer geschlossenen tiefen Wolkendecke (28 Talpunkte),
darunter quadratisch gegen null. Ein sonniges oder nur locker bewölktes
Tal bleibt so bei 0, auch wenn die Höhen klar und wärmer sind.

Gemeldet wird nur, wenn der Score die Schwelle erreicht, Tal und Berge
jeweils mindestens 15 Punkte beitragen und mindestens eine Höhenlage
klar sonnig ist. So löst eine geschlossene Wolkendecke ohne Sonne auf
den Höhen keine Meldung aus.

DWD-ICON setzt `sunshine_duration` gelegentlich auf eine volle Stunde,
obwohl die Bewölkung hoch ist. Sonnig ist eine Lage deshalb nur bei
niedriger Bewölkung und passender Direktstrahlung.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from schwarzwald_inversion.fetch import HourlySeries
from schwarzwald_inversion.locations import LOCATIONS

BERLIN = ZoneInfo("Europe/Berlin")
WINDOW_START_HOUR = 10
WINDOW_END_HOUR = 15
STANDARD_LAPSE_C_PER_100M = -0.65
VALLEY_GATE = 15.0
MOUNTAIN_GATE = 15.0
# 28 Punkte sind die Wolkenkomponente bei geschlossener tiefer Bewölkung
# (ab etwa 95 %). Ab hier zählen Berge und Temperatur voll — auch wenn
# ICON gleichzeitig eine volle Sonnenscheindauer meldet.
VALLEY_FULL_CREDIT = 28.0
# Isothermie bleibt bei 8 Punkten. Ein warmes Polster kommt dazu und ist
# bei +0,40 °C/100 m voll (14 Punkte, zusammen 22). Der Höhenbonus füllt
# bis zur Decke von 25 auf.
ISOTHERMAL_POINTS = 8.0
WARM_LAYER_POINTS = 14.0
WARM_LAPSE_FULL_C_PER_100M = 0.40
GRADIENT_CAP = 22.0
HEIGHT_925_M = 760.0
HEIGHT_850_M = 1450.0
CEILING_GAP_M = 350.0


@dataclass
class SpotWindow:
    id: str
    name: str
    role: str
    elevation_m: float
    temperature_c: float | None
    cloud_cover: float | None
    cloud_cover_low: float | None
    sunshine_hours: float | None
    direct_radiation: float | None
    window_hours: float = 5.0


@dataclass
class UpperAir:
    temperature_925hPa: float | None = None
    temperature_850hPa: float | None = None


@dataclass
class DayAssessment:
    date: str
    available: bool
    score: int
    valley_points: float
    mountain_points: float
    thermal_points: float
    is_inversion: bool
    ceiling_m: int | None
    ceiling_text: str
    sunny_tier: str | None
    spots: list[SpotWindow]
    upper_925: float | None
    upper_850: float | None
    upper_bonus: float
    note: str


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def valley_fog_factor(valley_points: float) -> float:
    """0–1. Sonne und Wärme auf den Höhen zählen erst bei grauem Tal.

    Volle Wertung ab `VALLEY_FULL_CREDIT`. Darunter quadratisch, damit ein
    sonniges Karlsruhe nicht mehr bei etwa 60 liegt, nur weil die Höhen
    klar und etwas wärmer sind.
    """
    if VALLEY_FULL_CREDIT <= 0:
        return 0.0
    ratio = clamp(valley_points / VALLEY_FULL_CREDIT)
    return ratio * ratio


def valley_fog_points(
    low_cloud: float | None,
    sunshine_hours: float | None,
    window_hours: float = 5.0,
) -> float:
    """0–40. Hohe tiefe Bewölkung trägt den Großteil, wenig Sonne den Rest."""
    if low_cloud is None:
        cloud_pts = 0.0
    else:
        cloud_pts = clamp((low_cloud - 45.0) / 50.0) * 28.0
    if sunshine_hours is None or window_hours <= 0:
        sun_pts = 0.0
    else:
        half_window = 0.5 * window_hours
        sun_pts = clamp(1.0 - (sunshine_hours / half_window)) * 12.0
    return min(40.0, cloud_pts + sun_pts)


def sky_quality(spot: SpotWindow) -> float:
    """0–1. Hohe Bewölkung deckelt den Wert, auch wenn die Sonnenscheindauer voll ist."""
    cloud = 100.0 if spot.cloud_cover is None else spot.cloud_cover
    window = spot.window_hours if spot.window_hours > 0 else 5.0
    sunshine = 0.0 if spot.sunshine_hours is None else spot.sunshine_hours
    sun_q = clamp((sunshine / window) / 0.6)
    if spot.direct_radiation is None:
        rad_q = sun_q
    else:
        rad_q = clamp(spot.direct_radiation / 100.0)
    clear = clamp((70.0 - cloud) / 50.0)
    return clear * (0.65 * sun_q + 0.35 * rad_q)


def is_sunny(spot: SpotWindow) -> bool:
    cloud = 100.0 if spot.cloud_cover is None else spot.cloud_cover
    if cloud > 45.0:
        return False
    if spot.direct_radiation is not None and spot.direct_radiation < 60.0:
        return False
    return sky_quality(spot) >= 0.60


def is_foggy(spot: SpotWindow) -> bool:
    low = spot.cloud_cover_low if spot.cloud_cover_low is not None else spot.cloud_cover
    if low is None or low < 70.0:
        return False
    if spot.direct_radiation is not None and spot.direct_radiation >= 80.0:
        return False
    return True


def mountain_sun_points(mountains: list[SpotWindow]) -> float:
    """0–35. Der sonnigste Punkt trägt 25, mehrere klare Höhen bis zu 10 weitere."""
    if not mountains:
        return 0.0
    best = max(sky_quality(spot) for spot in mountains)
    sunny_count = sum(1 for spot in mountains if is_sunny(spot))
    breadth = min(sunny_count, 3) / 3.0 * 10.0
    return min(35.0, best * 25.0 + breadth)


def upper_air_bonus(
    valley_temp: float | None,
    valley_elev: float,
    upper: UpperAir | None,
) -> float:
    """0–5. Nur über dem Tal: 925 hPa und 850 hPa liegen dort über dem Boden."""
    if upper is None or valley_temp is None:
        return 0.0
    bonus = 0.0
    if upper.temperature_925hPa is not None and valley_elev + 200 < HEIGHT_925_M:
        expected = valley_temp + STANDARD_LAPSE_C_PER_100M * ((HEIGHT_925_M - valley_elev) / 100.0)
        anomaly = upper.temperature_925hPa - expected
        if upper.temperature_925hPa >= valley_temp + 0.5:
            bonus += 4.0
        elif anomaly >= 3.0:
            bonus += 3.0
        elif anomaly >= 1.5:
            bonus += 1.5
    if (
        upper.temperature_850hPa is not None
        and upper.temperature_925hPa is not None
        and upper.temperature_850hPa >= upper.temperature_925hPa
    ):
        bonus += 2.0
    return min(5.0, bonus)


def gradient_points(lapse: float) -> float:
    """0–22 aus dem Höhengradienten in °C/100 m.

    Der Standardgradient ist 0. Isothermie bleibt im unteren Bereich
    (`ISOTHERMAL_POINTS`). Erst ein deutlich positives Gefälle — Höhen
    wärmer als das kalte Tal — schöpft den Wärmeanteil aus.
    """
    anomaly = lapse - STANDARD_LAPSE_C_PER_100M
    if anomaly <= 0:
        return 0.0
    base = clamp(anomaly / abs(STANDARD_LAPSE_C_PER_100M)) * ISOTHERMAL_POINTS
    if lapse <= 0:
        return base
    warm = clamp(lapse / WARM_LAPSE_FULL_C_PER_100M) * WARM_LAYER_POINTS
    return min(GRADIENT_CAP, base + warm)


def thermal_points(valley: SpotWindow, mountains: list[SpotWindow], upper: UpperAir | None = None) -> float:
    """0–25. Deutlich wärmere Höhen wiegen stark, ein flacher Gradient bleibt klein."""
    best = 0.0
    if valley.temperature_c is not None:
        for mountain in mountains:
            if mountain.temperature_c is None:
                continue
            dh_100 = (mountain.elevation_m - valley.elevation_m) / 100.0
            if dh_100 < 3.0:
                continue
            lapse = (mountain.temperature_c - valley.temperature_c) / dh_100
            best = max(best, gradient_points(lapse))
    bonus = upper_air_bonus(valley.temperature_c, valley.elevation_m, upper)
    return min(25.0, best + bonus)


def estimate_ceiling(valley: SpotWindow, mountains: list[SpotWindow]) -> tuple[int | None, str, str | None]:
    """Höhe, Text und Id der untersten klar sonnigen Lage (Nebelobergrenze)."""
    if not is_foggy(valley):
        return None, "keine Nebeldecke im Rheintal", None
    sunny = [spot for spot in mountains if is_sunny(spot)]
    if not sunny:
        top = mountains[-1]
        text = f"keine Auflösung bis {top.name} ({_fmt_m(top.elevation_m)} m)"
        return None, text, None
    first = sunny[0]
    below = [spot for spot in mountains if spot.elevation_m < first.elevation_m]
    if below:
        lower_name = below[-1].name
        lower_elev = below[-1].elevation_m
    else:
        lower_name = valley.name
        lower_elev = valley.elevation_m
    gap = first.elevation_m - lower_elev
    if gap > CEILING_GAP_M:
        text = f"spätestens auf {first.name}-Höhe ({_fmt_m(first.elevation_m)} m)"
        return int(round(first.elevation_m)), text, first.id
    midpoint = (lower_elev + first.elevation_m) / 2.0
    mid = int(round(midpoint / 10.0) * 10)
    text = f"ca. {mid} m (zwischen {lower_name} und {first.name})"
    return mid, text, first.id


def assess_day(
    date: str,
    spots: list[SpotWindow],
    *,
    upper: UpperAir | None = None,
    threshold: int = 65,
) -> DayAssessment:
    valley_spots = [spot for spot in spots if spot.role == "valley"]
    mountains = sorted(
        (spot for spot in spots if spot.role != "valley"),
        key=lambda spot: spot.elevation_m,
    )
    if not valley_spots or not mountains:
        return empty_day(date, "keine ausreichenden Stundendaten")
    valley = valley_spots[0]
    low_cloud = valley.cloud_cover_low if valley.cloud_cover_low is not None else valley.cloud_cover
    valley_pts = valley_fog_points(low_cloud, valley.sunshine_hours, valley.window_hours)
    mountain_raw = mountain_sun_points(mountains)
    thermal_raw = thermal_points(valley, mountains, upper)
    # Ohne graues Tal dürfen sonnige Höhen und ein Wärmeüberschuss den
    # Score nicht mehr auf ~60 heben. Die Alarmtore sehen die Rohsignale,
    # der veröffentlichte Score die gewichteten Punkte.
    factor = valley_fog_factor(valley_pts)
    mountain_pts = mountain_raw * factor
    thermal_pts = thermal_raw * factor
    raw = valley_pts + mountain_pts + thermal_pts
    score = int(round(max(0.0, min(100.0, raw))))
    ceiling_m, ceiling_text, sunny_tier = estimate_ceiling(valley, mountains)
    inversion = (
        score >= threshold
        and valley_pts >= VALLEY_GATE
        and mountain_raw >= MOUNTAIN_GATE
        and sunny_tier is not None
    )
    upper_925 = None if upper is None else upper.temperature_925hPa
    upper_850 = None if upper is None else upper.temperature_850hPa
    bonus = upper_air_bonus(valley.temperature_c, valley.elevation_m, upper)
    return DayAssessment(
        date=date,
        available=True,
        score=score,
        valley_points=valley_pts,
        mountain_points=mountain_pts,
        thermal_points=thermal_pts,
        is_inversion=inversion,
        ceiling_m=ceiling_m,
        ceiling_text=ceiling_text,
        sunny_tier=sunny_tier,
        spots=[valley, *mountains],
        upper_925=upper_925,
        upper_850=upper_850,
        upper_bonus=bonus,
        note="",
    )


def empty_day(date: str, note: str) -> DayAssessment:
    return DayAssessment(
        date=date,
        available=False,
        score=0,
        valley_points=0.0,
        mountain_points=0.0,
        thermal_points=0.0,
        is_inversion=False,
        ceiling_m=None,
        ceiling_text=note,
        sunny_tier=None,
        spots=[],
        upper_925=None,
        upper_850=None,
        upper_bonus=0.0,
        note=note,
    )


def as_berlin(now: datetime) -> datetime:
    if now.tzinfo is None:
        return now.replace(tzinfo=BERLIN)
    return now.astimezone(BERLIN)


def upcoming_dates(now: datetime, count: int = 3) -> list[str]:
    """Die nächsten `count` Mittagsfenster. Nach 15 Uhr zählt der heutige Tag nicht mehr."""
    local = as_berlin(now)
    start = local.date()
    if local.hour >= WINDOW_END_HOUR:
        start += timedelta(days=1)
    return [(start + timedelta(days=offset)).isoformat() for offset in range(count)]


def evaluate(
    series_list: list[HourlySeries],
    *,
    now: datetime,
    threshold: int,
    days: int = 3,
) -> list[DayAssessment]:
    by_id = {series.location.id: series for series in series_list}
    assessments: list[DayAssessment] = []
    for day in upcoming_dates(now, days):
        spots: list[SpotWindow] = []
        missing = False
        for location in LOCATIONS:
            series = by_id.get(location.id)
            if series is None:
                missing = True
                break
            spot = aggregate_spot(series, day)
            if spot is None:
                missing = True
                break
            spots.append(spot)
        if missing:
            assessments.append(empty_day(day, "keine ausreichenden Stundendaten"))
            continue
        valley_series = by_id[LOCATIONS[0].id]
        assessments.append(
            assess_day(day, spots, upper=aggregate_upper(valley_series, day), threshold=threshold)
        )
    return assessments


def aggregate_spot(series: HourlySeries, day: str) -> SpotWindow | None:
    indexes = [index for index, stamp in enumerate(series.times) if in_window(stamp, day)]
    if len(indexes) < 3:
        return None
    sunshine_values = _picked(series.sunshine_duration, indexes)
    sunshine_hours = None if not sunshine_values else sum(sunshine_values) / 3600.0
    return SpotWindow(
        id=series.location.id,
        name=series.location.name,
        role=series.location.role,
        elevation_m=series.elevation_m,
        temperature_c=_mean(series.temperature_2m, indexes),
        cloud_cover=_mean(series.cloud_cover, indexes),
        cloud_cover_low=_mean(series.cloud_cover_low, indexes),
        sunshine_hours=sunshine_hours,
        direct_radiation=_mean(series.direct_radiation, indexes),
        window_hours=float(len(indexes)),
    )


def aggregate_upper(series: HourlySeries, day: str) -> UpperAir:
    indexes = [index for index, stamp in enumerate(series.times) if in_window(stamp, day)]
    return UpperAir(
        temperature_925hPa=_mean(series.temperature_925hPa, indexes),
        temperature_850hPa=_mean(series.temperature_850hPa, indexes),
    )


def in_window(stamp: str, day: str) -> bool:
    stamp_day, hour = _split_stamp(stamp)
    return stamp_day == day and WINDOW_START_HOUR <= hour < WINDOW_END_HOUR


def _split_stamp(stamp: str) -> tuple[str, int]:
    day, clock = stamp.split("T", 1)
    return day, int(clock[:2])


def _picked(values: list | None, indexes: list[int]) -> list[float]:
    if not values:
        return []
    return [float(values[index]) for index in indexes if values[index] is not None]


def _mean(values: list | None, indexes: list[int]) -> float | None:
    picked = _picked(values, indexes)
    if not picked:
        return None
    return sum(picked) / len(picked)


def _fmt_m(value: float) -> str:
    return str(int(round(value)))
