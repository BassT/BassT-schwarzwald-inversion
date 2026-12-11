"""Referenzorte, nach Höhe sortiert.

Die Koordinaten liegen auf den genannten Orten. Wo der exakt genannte Punkt im
Open-Meteo-Geländemodell am Hang lag, ist er um wenige hundert Meter verschoben,
damit die gemeldete Höhe zur Ortslage passt (geprüft am DWD-ICON-Endpunkt).
Die Laufzeit rechnet mit der Höhe aus der jeweiligen API-Antwort.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Location:
    id: str
    name: str
    role: str
    latitude: float
    longitude: float
    expected_elevation_m: float

    @property
    def is_valley(self) -> bool:
        return self.role == "valley"


LOCATIONS: tuple[Location, ...] = (
    Location("karlsruhe", "Karlsruhe", "valley", 49.0069, 8.4037, 122),
    Location("dobel", "Dobel", "mountain", 48.7945, 8.4953, 716),
    Location("kaltenbronn", "Kaltenbronn", "mountain", 48.7036, 8.4369, 888),
    Location("unterstmatt", "Unterstmatt", "mountain", 48.6237, 8.2126, 931),
    Location("mehliskopf", "Mehliskopf", "mountain", 48.6482, 8.2384, 1009),
    Location("hornisgrinde", "Hornisgrinde", "mountain", 48.6061, 8.2022, 1158),
)

_ELEVATIONS = [loc.expected_elevation_m for loc in LOCATIONS]
if _ELEVATIONS != sorted(_ELEVATIONS):
    raise RuntimeError("Standorte müssen nach Höhe sortiert sein.")

VALLEY = LOCATIONS[0]
MOUNTAINS = tuple(loc for loc in LOCATIONS if not loc.is_valley)

# Öffentliche Webcams, die die Nebelobergrenze direkt zeigen.
WEBCAMS: tuple[tuple[str, str], ...] = (
    (
        "Hornisgrinde, Blick in die Rheinebene",
        "https://www.grindehuette.de/webcams",
    ),
    ("Mehliskopf", "https://mehliskopf.de/mehliskopf/media/webcam"),
    ("Dobel", "https://www.dobel.de/gemeinde-dobel/gemeinde-dobel/webcam"),
    ("Kaltenbronn", "https://www.skilifte-kaltenbronn.de/"),
)
