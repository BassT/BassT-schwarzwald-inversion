"""Score, Nebelobergrenze und die drei kommenden Mittagsfenster."""

from __future__ import annotations

import unittest
from datetime import datetime

from schwarzwald_inversion.locations import LOCATIONS
from schwarzwald_inversion.scoring import (
    BERLIN,
    VALLEY_FULL_CREDIT,
    UpperAir,
    aggregate_spot,
    assess_day,
    empty_day,
    evaluate,
    is_foggy,
    is_sunny,
    thermal_points,
    upcoming_dates,
    valley_fog_factor,
    valley_fog_points,
)
from tests.helpers import classic_series, classic_spots, classic_upper, hourly, lapse_temp, spot


class ValleyPointsTests(unittest.TestCase):
    def test_full_fog_and_clear_sky(self):
        self.assertEqual(valley_fog_points(100, 0, 5), 40)
        self.assertEqual(valley_fog_points(10, 4.5, 5), 0)

    def test_high_cloud_still_counts_when_sunshine_duration_is_contradictory(self):
        # ICON setzt die Sonnenscheindauer gelegentlich auf eine volle Stunde,
        # obwohl die Bewölkung geschlossen ist. Die tiefe Wolke bleibt dann der Träger.
        points = valley_fog_points(100, 5, 5)
        self.assertGreaterEqual(points, 25)
        self.assertLess(points, 40)


class ThermalTests(unittest.TestCase):
    def test_isothermal_and_real_inversion_and_standard_lapse(self):
        # 1000 m Höhenunterschied. Isothermie bleibt klein, ein warmes
        # Polster (+4 °C) schöpft den Gradienten aus, der Standardgradient ist 0.
        valley = spot(LOCATIONS[0], temperature_c=0.0, elevation_m=122)
        level = spot(LOCATIONS[5], elevation_m=1122, role="mountain")

        level.temperature_c = 0.0
        self.assertEqual(thermal_points(valley, [level]), 8)

        level.temperature_c = 2.0
        self.assertEqual(thermal_points(valley, [level]), 15)

        level.temperature_c = 4.0
        self.assertEqual(thermal_points(valley, [level]), 22)

        level.temperature_c = -6.5
        self.assertEqual(thermal_points(valley, [level]), 0)

    def test_upper_air_adds_bonus_inside_the_cap(self):
        valley = spot(LOCATIONS[0], temperature_c=1.0)
        mountain = spot(LOCATIONS[5], temperature_c=2.0)
        without = thermal_points(valley, [mountain])
        with_upper = thermal_points(valley, [mountain], UpperAir(3.0, -4.0))
        self.assertGreater(with_upper, without)
        self.assertLessEqual(with_upper, 25)


class ValleyFactorTests(unittest.TestCase):
    def test_factor_is_zero_without_fog_and_full_once_the_deck_is_closed(self):
        self.assertEqual(valley_fog_factor(0), 0.0)
        self.assertEqual(valley_fog_factor(VALLEY_FULL_CREDIT), 1.0)
        self.assertEqual(valley_fog_factor(VALLEY_FULL_CREDIT + 12), 1.0)
        self.assertAlmostEqual(valley_fog_factor(VALLEY_FULL_CREDIT / 2), 0.25)


class ScenarioTests(unittest.TestCase):
    def test_classic_inversion_breaks_out_above_kaltenbronn(self):
        day = assess_day("2026-12-13", classic_spots(), upper=classic_upper(), threshold=65)
        self.assertTrue(day.is_inversion)
        self.assertGreaterEqual(day.score, 85)
        self.assertLessEqual(day.score, 100)
        self.assertEqual(day.score, round(min(100, day.valley_points + day.mountain_points + day.thermal_points)))
        self.assertEqual(day.sunny_tier, "unterstmatt")
        self.assertEqual(day.ceiling_m, 910)
        self.assertIn("zwischen Kaltenbronn und Unterstmatt", day.ceiling_text)
        self.assertGreaterEqual(day.valley_points, 15)
        self.assertGreaterEqual(day.mountain_points, 15)
        self.assertGreaterEqual(day.upper_bonus, 3)

    def test_overcast_everywhere_does_not_alert_even_if_the_air_is_inverted(self):
        spots = []
        for loc in LOCATIONS:
            spots.append(
                spot(
                    loc,
                    temperature_c=0.0 if loc.is_valley else 5.0,
                    cloud_cover=100,
                    cloud_cover_low=100,
                    sunshine_hours=0.0,
                    direct_radiation=5,
                )
            )
        day = assess_day("2026-12-13", spots, upper=UpperAir(4.0, 1.0), threshold=65)
        self.assertGreaterEqual(day.score, 65)
        self.assertFalse(day.is_inversion)
        self.assertIsNone(day.sunny_tier)
        self.assertIn("Hornisgrinde", day.ceiling_text)
        self.assertIn("keine Auflösung", day.ceiling_text)

    def test_december_16_sunny_valley_collapses_toward_zero(self):
        # Di 15.12. 18:00 und Mi 16.12. 07:00: das Tal wurde sonnig, der Score
        # blieb früher bei etwa 60, weil die Höhen klar und wärmer waren.
        evening = _sunny_valley_spots(
            valley_temp=7.8,
            cloud=16,
            low=16,
            sunshine=5.0,
            mountain_temp=12.0,
        )
        evening_day = assess_day(
            "2026-12-16",
            evening,
            upper=UpperAir(12.0, 8.0),
            threshold=65,
        )
        self.assertEqual(evening_day.valley_points, 0)
        self.assertLessEqual(evening_day.score, 5)
        self.assertFalse(evening_day.is_inversion)
        self.assertTrue(any(is_sunny(item) for item in evening_day.spots if item.role != "valley"))
        self.assertGreater(evening_day.spots[-1].temperature_c, evening_day.spots[0].temperature_c)

        morning = _sunny_valley_spots(
            valley_temp=6.0,
            cloud=42,
            low=42,
            sunshine=3.7,
            mountain_temp=12.0,
        )
        morning_day = assess_day(
            "2026-12-16",
            morning,
            upper=UpperAir(10.0, 6.0),
            threshold=65,
        )
        self.assertEqual(morning_day.valley_points, 0)
        self.assertLessEqual(morning_day.score, 5)
        self.assertFalse(morning_day.is_inversion)
        self.assertEqual(morning_day.ceiling_text, "keine Nebeldecke im Rheintal")

    def test_warm_heights_score_higher_than_a_weak_or_negative_gradient(self):
        warm = _foggy_valley(mountain_temperature=lambda loc: 7.0)
        weak = _foggy_valley(mountain_temperature=lambda loc: 1.0)
        cold = _foggy_valley(
            mountain_temperature=lambda loc: lapse_temp(1.0, 122, loc.expected_elevation_m)
        )
        self.assertTrue(warm.is_inversion)
        self.assertGreaterEqual(warm.score, 85)
        self.assertGreaterEqual(warm.thermal_points, 20)
        self.assertLessEqual(weak.thermal_points, 12)
        self.assertLess(cold.thermal_points, 1)
        self.assertGreaterEqual(warm.score - weak.score, 10)
        self.assertGreaterEqual(warm.thermal_points - weak.thermal_points, 10)
        self.assertGreaterEqual(warm.score - cold.score, 15)
        self.assertGreater(warm.score, weak.score)
        self.assertGreater(weak.score, cold.score)

    def test_closed_valley_cloud_keeps_the_score_despite_icon_sunshine(self):
        spots = []
        for loc in LOCATIONS:
            if loc.is_valley:
                spots.append(
                    spot(
                        loc,
                        temperature_c=1.0,
                        cloud_cover=100,
                        cloud_cover_low=100,
                        sunshine_hours=5.0,
                        direct_radiation=10,
                    )
                )
            else:
                spots.append(
                    spot(
                        loc,
                        temperature_c=6.0,
                        cloud_cover=10,
                        cloud_cover_low=5,
                        sunshine_hours=4.5,
                        direct_radiation=160,
                    )
                )
        day = assess_day("2026-12-16", spots, threshold=65)
        self.assertGreaterEqual(day.valley_points, 25)
        self.assertGreaterEqual(day.score, 65)
        self.assertTrue(day.is_inversion)
        self.assertTrue(is_foggy(day.spots[0]))

    def test_sunny_everywhere_is_not_an_inversion(self):
        spots = []
        for loc in LOCATIONS:
            temp = 8.0 if loc.is_valley else lapse_temp(8.0, 122, loc.expected_elevation_m)
            spots.append(
                spot(
                    loc,
                    temperature_c=temp,
                    cloud_cover=8,
                    cloud_cover_low=4,
                    sunshine_hours=4.5,
                    direct_radiation=160,
                )
            )
        day = assess_day("2026-12-13", spots, upper=UpperAir(-2.0, -8.0), threshold=65)
        self.assertFalse(day.is_inversion)
        self.assertEqual(day.valley_points, 0)
        self.assertLess(day.score, 65)
        self.assertEqual(day.ceiling_text, "keine Nebeldecke im Rheintal")
        self.assertTrue(all(is_sunny(spot_window) for spot_window in day.spots))

    def test_partial_inversion_ceiling_between_dobel_and_kaltenbronn(self):
        spots = []
        for loc in LOCATIONS:
            foggy = loc.id in {"karlsruhe", "dobel"}
            if foggy:
                spots.append(
                    spot(
                        loc,
                        temperature_c=1.0,
                        cloud_cover=95,
                        cloud_cover_low=92,
                        sunshine_hours=0.2,
                        direct_radiation=10,
                    )
                )
            else:
                spots.append(
                    spot(
                        loc,
                        temperature_c=3.0,
                        cloud_cover=15,
                        cloud_cover_low=10,
                        sunshine_hours=4.2,
                        direct_radiation=150,
                    )
                )
        day = assess_day("2026-12-13", spots, threshold=65)
        self.assertTrue(day.is_inversion)
        self.assertEqual(day.sunny_tier, "kaltenbronn")
        self.assertEqual(day.ceiling_m, 800)
        self.assertIn("zwischen Dobel und Kaltenbronn", day.ceiling_text)

    def test_valley_fog_with_all_mountains_sunny_names_dobel(self):
        spots = []
        for loc in LOCATIONS:
            if loc.is_valley:
                spots.append(
                    spot(
                        loc,
                        temperature_c=1.0,
                        cloud_cover=98,
                        cloud_cover_low=96,
                        sunshine_hours=0.2,
                        direct_radiation=8,
                    )
                )
            else:
                spots.append(
                    spot(
                        loc,
                        temperature_c=2.0,
                        cloud_cover=12,
                        cloud_cover_low=8,
                        sunshine_hours=4.4,
                        direct_radiation=150,
                    )
                )
        day = assess_day("2026-12-13", spots, threshold=65)
        self.assertEqual(day.sunny_tier, "dobel")
        self.assertIn("spätestens auf Dobel-Höhe (716 m)", day.ceiling_text)

    def test_contradictory_sunshine_does_not_look_sunny(self):
        valley = spot(
            LOCATIONS[0],
            cloud_cover=100,
            cloud_cover_low=100,
            sunshine_hours=5,
            direct_radiation=10,
        )
        self.assertTrue(is_foggy(valley))
        self.assertFalse(is_sunny(valley))
        self.assertGreaterEqual(valley_fog_points(100, 5, 5), 25)


class WindowTests(unittest.TestCase):
    def test_upcoming_dates_include_today_until_15_00(self):
        morning = datetime(2026, 12, 11, 8, 0, tzinfo=BERLIN)
        afternoon = datetime(2026, 12, 11, 14, 59, tzinfo=BERLIN)
        evening = datetime(2026, 12, 11, 15, 0, tzinfo=BERLIN)
        self.assertEqual(upcoming_dates(morning, 3), ["2026-12-11", "2026-12-12", "2026-12-13"])
        self.assertEqual(upcoming_dates(afternoon, 3)[0], "2026-12-11")
        self.assertEqual(upcoming_dates(evening, 3), ["2026-12-12", "2026-12-13", "2026-12-14"])

    def test_aggregate_uses_only_the_midday_window(self):
        series = hourly(LOCATIONS[0], "2026-12-13", temp=2, cloud=10, low=10, sun=1, rad=20)
        series.times = ["2026-12-13T09:00", *series.times, "2026-12-13T15:00"]
        series.temperature_2m = [100.0, *series.temperature_2m, -100.0]
        for name in ("cloud_cover", "cloud_cover_low", "sunshine_duration", "direct_radiation"):
            values = getattr(series, name)
            setattr(series, name, [0.0, *values, 0.0])
        spot_window = aggregate_spot(series, "2026-12-13")
        self.assertIsNotNone(spot_window)
        assert spot_window is not None
        self.assertEqual(spot_window.temperature_c, 2)
        self.assertEqual(spot_window.window_hours, 5)
        self.assertAlmostEqual(spot_window.sunshine_hours, 1.0)

    def test_aggregate_ignores_missing_samples_and_needs_three_hours(self):
        series = hourly(LOCATIONS[0], "2026-12-13", temp=4, cloud=10, low=10, sun=2, rad=30)
        series.temperature_2m = [1.0, None, 3.0, 5.0, 7.0]
        spot_window = aggregate_spot(series, "2026-12-13")
        assert spot_window is not None
        self.assertEqual(spot_window.temperature_c, 4)

        series.times = series.times[:2]
        series.temperature_2m = series.temperature_2m[:2]
        self.assertIsNone(aggregate_spot(series, "2026-12-13"))

    def test_evaluate_keeps_three_windows_and_skips_today_after_15(self):
        series = classic_series("2026-12-13")
        morning = datetime(2026, 12, 13, 8, 0, tzinfo=BERLIN)
        days = evaluate(series, now=morning, threshold=65, days=3)
        self.assertEqual([day.date for day in days], ["2026-12-13", "2026-12-14", "2026-12-15"])
        self.assertTrue(days[0].is_inversion)
        self.assertFalse(days[1].available)
        self.assertFalse(days[2].available)

        evening = datetime(2026, 12, 13, 18, 0, tzinfo=BERLIN)
        later = evaluate(series, now=evening, threshold=65, days=3)
        self.assertEqual([day.date for day in later], ["2026-12-14", "2026-12-15", "2026-12-16"])
        self.assertTrue(all(not day.available for day in later))
        self.assertEqual(empty_day("2026-12-14", "x").score, 0)


def _sunny_valley_spots(*, valley_temp, cloud, low, sunshine, mountain_temp):
    """Klares, warmes Tal und sonnige, wärmere Höhen. Früher Score nahe 60."""
    spots = []
    for loc in LOCATIONS:
        if loc.is_valley:
            spots.append(
                spot(
                    loc,
                    temperature_c=valley_temp,
                    cloud_cover=cloud,
                    cloud_cover_low=low,
                    sunshine_hours=sunshine,
                    direct_radiation=170,
                )
            )
        else:
            spots.append(
                spot(
                    loc,
                    temperature_c=mountain_temp,
                    cloud_cover=10,
                    cloud_cover_low=5,
                    sunshine_hours=5.0,
                    direct_radiation=180,
                )
            )
    return spots


def _foggy_valley(*, mountain_temperature):
    spots = []
    for loc in LOCATIONS:
        if loc.is_valley:
            spots.append(
                spot(
                    loc,
                    temperature_c=1.0,
                    cloud_cover=98,
                    cloud_cover_low=96,
                    sunshine_hours=0.2,
                    direct_radiation=8,
                )
            )
        else:
            spots.append(
                spot(
                    loc,
                    temperature_c=mountain_temperature(loc),
                    cloud_cover=12,
                    cloud_cover_low=8,
                    sunshine_hours=4.5,
                    direct_radiation=160,
                )
            )
    return assess_day("2026-12-16", spots, threshold=65)
