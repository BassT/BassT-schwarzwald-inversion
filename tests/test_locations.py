"""Die Höhenstaffel bleibt in der Reihenfolge, mit der die Nebelobergrenze geschätzt wird."""

from __future__ import annotations

import unittest

from schwarzwald_inversion.locations import LOCATIONS, MOUNTAINS, VALLEY, WEBCAMS


class LocationTests(unittest.TestCase):
    def test_verified_coordinates_and_elevations(self):
        self.assertEqual(
            [(loc.id, loc.latitude, loc.longitude, loc.expected_elevation_m, loc.role) for loc in LOCATIONS],
            [
                ("karlsruhe", 49.0069, 8.4037, 122, "valley"),
                ("dobel", 48.7945, 8.4953, 716, "mountain"),
                ("kaltenbronn", 48.7036, 8.4369, 888, "mountain"),
                ("unterstmatt", 48.6237, 8.2126, 931, "mountain"),
                ("mehliskopf", 48.6482, 8.2384, 1009, "mountain"),
                ("hornisgrinde", 48.6061, 8.2022, 1158, "mountain"),
            ],
        )

    def test_elevations_increase(self):
        elevations = [loc.expected_elevation_m for loc in LOCATIONS]
        self.assertEqual(elevations, sorted(elevations))
        self.assertIs(VALLEY, LOCATIONS[0])
        self.assertEqual([loc.id for loc in MOUNTAINS], [loc.id for loc in LOCATIONS if loc.role == "mountain"])

    def test_webcams_are_https(self):
        self.assertGreaterEqual(len(WEBCAMS), 3)
        for _label, url in WEBCAMS:
            self.assertTrue(url.startswith("https://"))
