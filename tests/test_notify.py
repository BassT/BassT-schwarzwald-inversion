"""Deutscher Meldungstext und der HTTP-Aufruf an ntfy."""

from __future__ import annotations

import io
import unittest
import urllib.error
from datetime import datetime

from schwarzwald_inversion.locations import LOCATIONS
from schwarzwald_inversion.notify import (
    render_alert,
    render_all_clear,
    render_message,
    render_messages,
    render_payload_preview,
    render_report,
    render_status,
    send_ntfy,
)
from schwarzwald_inversion.scoring import BERLIN, UpperAir, assess_day, is_sunny
from schwarzwald_inversion.state import Decision
from schwarzwald_inversion.text import german_date
from tests.helpers import classic_spots, classic_upper, spot


class Response:
    def __init__(self, status=200, body=b"ok"):
        self.status = status
        self._body = body

    def read(self):
        return self._body

    def getcode(self):
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class MessageTests(unittest.TestCase):
    def setUp(self):
        self.day = assess_day("2026-12-13", classic_spots(), upper=classic_upper(), threshold=65)

    def test_german_date(self):
        self.assertEqual(german_date("2026-12-11"), "Fr 11.12.")
        self.assertEqual(german_date("2026-12-13"), "So 13.12.")

    def test_alert_contains_score_ceiling_valley_and_webcams(self):
        message = render_alert([self.day])
        weather = message.body.split("Webcams:")[0]
        self.assertEqual(message.title, "Schwarzwald-Inversion erwartet")
        self.assertEqual(message.priority, 4)
        self.assertEqual(message.actions.count("view, "), 3)
        self.assertNotIn("skilifte-kaltenbronn", message.actions)
        self.assertIn(f"Score {self.day.score}/100", message.body)
        self.assertIn("Nebelobergrenze", message.body)
        self.assertIn("zwischen Kaltenbronn und Unterstmatt", message.body)
        self.assertIn("Karlsruhe", message.body)
        self.assertIn("Höhen:", weather)
        self.assertNotIn("Sonnig:", weather)
        self.assertIn("Dobel (716 m): Nebel/bedeckt", weather)
        self.assertIn("Unterstmatt (931 m): sonnig", weather)
        self.assertIn("Hornisgrinde (1158 m): sonnig", weather)
        self.assertIn("https://www.grindehuette.de/webcams", message.body)
        self.assertIn("https://www.skilifte-kaltenbronn.de/", message.body)
        self.assertIn("stützt die Inversion", message.body)

    def test_high_clouds_above_the_fog_are_listed(self):
        # Wie am 16.12.2026: nur Dobel ist sonnig, darüber hohe Wolken bei 0 % tiefer Bewölkung.
        profiles = {
            "karlsruhe": dict(
                temperature_c=5.5, cloud_cover=97, cloud_cover_low=96, sunshine_hours=0.2, direct_radiation=13
            ),
            "dobel": dict(
                temperature_c=6.4, cloud_cover=37, cloud_cover_low=12, sunshine_hours=5.0, direct_radiation=138
            ),
            "kaltenbronn": dict(
                temperature_c=6.8, cloud_cover=41, cloud_cover_low=0, sunshine_hours=5.0, direct_radiation=142
            ),
            "unterstmatt": dict(
                temperature_c=6.3, cloud_cover=50, cloud_cover_low=0, sunshine_hours=5.0, direct_radiation=146
            ),
            "mehliskopf": dict(
                temperature_c=6.4, cloud_cover=55, cloud_cover_low=0, sunshine_hours=5.0, direct_radiation=136
            ),
            "hornisgrinde": dict(
                temperature_c=4.8, cloud_cover=50, cloud_cover_low=0, sunshine_hours=5.0, direct_radiation=146
            ),
        }
        day = assess_day(
            "2026-12-16",
            [spot(loc, **profiles[loc.id]) for loc in LOCATIONS],
            upper=UpperAir(6.3, 6.7),
            threshold=65,
        )
        self.assertEqual(day.sunny_tier, "dobel")
        self.assertEqual([item.name for item in day.spots if is_sunny(item)], ["Dobel"])
        message = render_alert([day])
        weather = message.body.split("Webcams:")[0]
        self.assertIn("Dobel (716 m): sonnig, 6,4°C, Sonne 5,0 h, Wolken 37 %, tief 12 %", weather)
        self.assertIn("Kaltenbronn (888 m): bewölkt, 6,8°C, Sonne 5,0 h, Wolken 41 %, tief 0 %", weather)
        self.assertIn("Unterstmatt (931 m): bewölkt, 6,3°C, Sonne 5,0 h, Wolken 50 %, tief 0 %", weather)
        self.assertIn("Mehliskopf (1009 m): bewölkt, 6,4°C, Sonne 5,0 h, Wolken 55 %, tief 0 %", weather)
        self.assertIn("Hornisgrinde (1158 m): bewölkt, 4,8°C, Sonne 5,0 h, Wolken 50 %, tief 0 %", weather)
        report = render_report(
            [day],
            now=datetime(2026, 12, 13, 19, 40, tzinfo=BERLIN),
            threshold=65,
            warnings=[],
        )
        self.assertIn("bewölkt", report)
        self.assertIn("sonnig", report)

    def test_thin_cloud_without_enough_sun_stays_wechselnd(self):
        spots = []
        for loc in LOCATIONS:
            if loc.id == "dobel":
                spots.append(
                    spot(
                        loc,
                        cloud_cover=30,
                        cloud_cover_low=20,
                        sunshine_hours=1.0,
                        direct_radiation=40,
                    )
                )
            elif loc.is_valley:
                spots.append(
                    spot(
                        loc,
                        cloud_cover=98,
                        cloud_cover_low=96,
                        sunshine_hours=0.1,
                        direct_radiation=5,
                    )
                )
            else:
                spots.append(
                    spot(
                        loc,
                        temperature_c=4.0,
                        cloud_cover=15,
                        cloud_cover_low=5,
                        sunshine_hours=4.5,
                        direct_radiation=150,
                    )
                )
        day = assess_day("2026-12-16", spots, threshold=65)
        message = render_alert([day])
        self.assertIn("Dobel (716 m): wechselnd", message.body)
        self.assertIn("Kaltenbronn (888 m): sonnig", message.body)

    def test_two_days_are_both_listed(self):
        other = assess_day("2026-12-14", classic_spots(), upper=classic_upper(), threshold=65)
        message = render_message(
            [self.day, other],
            Decision(True, "alert", "neuer Termin"),
            threshold=65,
        )
        assert message is not None
        self.assertIn("2 Tage", message.body)
        self.assertIn("So 13.12.", message.body)
        self.assertIn("Mo 14.12.", message.body)

    def test_status_message_is_low_priority(self):
        quiet = assess_day("2026-12-13", classic_spots(), threshold=100)
        # Schwelle 100 lässt die klassische Lage knapp unter oder über der Grenze.
        # Für den Statustext zählt nur, dass keine Inversion übergeben wird.
        quiet.is_inversion = False
        message = render_status([quiet], 65)
        self.assertEqual(message.priority, 2)
        self.assertEqual(message.actions, "")
        self.assertIn("Keine Inversionslage", message.body)
        self.assertIn("Score", message.body)
        self.assertIn("Erzwungene Statusmeldung", message.body)

    def test_report_lists_components(self):
        report = render_report(
            [self.day],
            now=datetime(2026, 12, 13, 8, 0, tzinfo=BERLIN),
            threshold=65,
            warnings=["Hinweis vom Test"],
        )
        self.assertIn("Schwelle 65", report)
        self.assertIn("Inversion", report)
        self.assertIn("Tal ", report)
        self.assertIn("Hinweis vom Test", report)
        self.assertIn("sonnig", report)
        self.assertIn("Nebel/bedeckt", report)

    def test_preview_hides_the_token(self):
        message = render_alert([self.day])
        preview = render_payload_preview(
            message,
            server="https://ntfy.sh",
            topic="schwarzwald-inversion-ka7m",
            token="super-secret",
        )
        self.assertIn("POST https://ntfy.sh/schwarzwald-inversion-ka7m", preview)
        self.assertIn("Bearer gesetzt", preview)
        self.assertNotIn("super-secret", preview)
        self.assertIn("Actions: view, Hornisgrinde, https://www.grindehuette.de/webcams; ", preview)
        self.assertNotIn("Click:", preview)
        self.assertNotIn("skilifte-kaltenbronn", preview.split("\n\n", 1)[0])
        missing = render_payload_preview(message, server="https://ntfy.sh", topic="", token="")
        self.assertIn("NTFY_TOPIC fehlt", missing)
        self.assertIn("kein Token", missing)


class AllClearTests(unittest.TestCase):
    def _sunny_valley(self):
        profiles = {
            "karlsruhe": dict(
                temperature_c=7.8,
                cloud_cover=16,
                cloud_cover_low=16,
                sunshine_hours=5.0,
                direct_radiation=170,
            ),
        }
        spots = []
        for loc in LOCATIONS:
            if loc.id in profiles:
                spots.append(spot(loc, **profiles[loc.id]))
            else:
                spots.append(
                    spot(
                        loc,
                        temperature_c=12.0,
                        cloud_cover=10,
                        cloud_cover_low=5,
                        sunshine_hours=5.0,
                        direct_radiation=180,
                    )
                )
        return assess_day("2026-12-16", spots, upper=UpperAir(12.0, 8.0), threshold=65)

    def test_all_clear_names_the_date_score_valley_and_heights(self):
        day = self._sunny_valley()
        self.assertLessEqual(day.score, 5)
        message = render_all_clear([day], threshold=65)
        self.assertEqual(message.title, "Schwarzwald: Entwarnung")
        self.assertEqual(message.priority, 4)
        self.assertEqual(message.actions, "")
        self.assertIn("Entwarnung: Mi 16.12. ist keine Inversion mehr.", message.body)
        self.assertIn(f"Score {day.score}/100, unter der Schwelle (65).", message.body)
        self.assertIn("Karlsruhe (122 m): sonnig, 7,8°C, Sonne 5,0 h, Wolken 16 %, tief 16 %", message.body)
        self.assertIn("Höhen:", message.body)
        self.assertIn("Hornisgrinde (1158 m): sonnig, 12,0°C", message.body)
        self.assertIn("Das Tal ist nicht grau oder neblig, deshalb keine Inversion.", message.body)
        preview = render_payload_preview(message, server="https://ntfy.sh", topic="topic", token="")
        self.assertNotIn("Click:", preview)
        self.assertNotIn("Actions:", preview)

    def test_alert_and_all_clear_are_two_messages(self):
        classic = assess_day("2026-12-17", classic_spots(), upper=classic_upper(), threshold=65)
        cleared = self._sunny_valley()
        messages = render_messages(
            [cleared, classic],
            Decision(True, "alert", "neuer Termin", [cleared]),
            threshold=65,
        )
        self.assertEqual([message.title for message in messages], [
            "Schwarzwald-Inversion erwartet",
            "Schwarzwald: Entwarnung",
        ])
        self.assertIn("Do 17.12.", messages[0].body)
        self.assertIn("Mi 16.12.", messages[1].body)

    def test_two_days_share_one_all_clear(self):
        first = self._sunny_valley()
        second = assess_day("2026-12-17", classic_spots(), threshold=100)
        second.is_inversion = False
        message = render_all_clear([first, second], threshold=65)
        self.assertIn("Mi 16.12., Do 17.12. sind keine Inversion mehr.", message.body)
        self.assertIn("Mi 16.12.  Score", message.body)
        self.assertIn("Do 17.12.  Score", message.body)


class SendTests(unittest.TestCase):
    def test_post_headers_and_bearer(self):
        message = render_alert([assess_day("2026-12-13", classic_spots(), upper=classic_upper())])
        captured = []

        def opener(request, timeout=30):
            del timeout
            captured.append(request)
            return Response()

        send_ntfy(
            message,
            server="https://ntfy.sh/",
            topic="schwarzwald-inversion-ka7m",
            token="secret-token",
            opener=opener,
        )
        request = captured[0]
        self.assertEqual(request.full_url, "https://ntfy.sh/schwarzwald-inversion-ka7m")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.get_header("Authorization"), "Bearer secret-token")
        self.assertEqual(request.get_header("Title"), "Schwarzwald-Inversion erwartet")
        self.assertEqual(request.get_header("Priority"), "4")
        self.assertIsNone(request.get_header("Click"))
        self.assertEqual(request.get_header("Actions"), message.actions)
        self.assertEqual(message.actions.count("view, "), 3)
        self.assertNotIn("skilifte-kaltenbronn", message.actions)
        self.assertIn("Nebelobergrenze".encode("utf-8"), request.data)

    def test_all_clear_has_no_click_and_no_actions(self):
        day = assess_day("2026-12-16", classic_spots(), threshold=100)
        day.is_inversion = False
        message = render_all_clear([day], threshold=65)
        captured = []

        def opener(request, timeout=30):
            del timeout
            captured.append(request)
            return Response()

        send_ntfy(message, server="https://ntfy.sh", topic="topic", token="", opener=opener)
        request = captured[0]
        self.assertEqual(request.get_header("Title"), "Schwarzwald: Entwarnung")
        self.assertEqual(request.get_header("Priority"), "4")
        self.assertIsNone(request.get_header("Click"))
        self.assertIsNone(request.get_header("Actions"))
        self.assertIn("Entwarnung".encode("utf-8"), request.data)

    def test_without_token_there_is_no_authorization_header(self):
        message = render_status([], 65)
        captured = []

        def opener(request, timeout=30):
            del timeout
            captured.append(request)
            return Response()

        send_ntfy(message, server="https://ntfy.example", topic="topic", token="", opener=opener)
        self.assertIsNone(captured[0].get_header("Authorization"))
        self.assertIsNone(captured[0].get_header("Click"))
        self.assertIsNone(captured[0].get_header("Actions"))

    def test_http_error_does_not_include_the_token(self):
        message = render_alert([assess_day("2026-12-13", classic_spots(), upper=classic_upper())])

        def opener(request, timeout=30):
            del request, timeout
            raise urllib.error.HTTPError(
                url="https://ntfy.sh/topic",
                code=403,
                msg="forbidden",
                hdrs=None,
                fp=io.BytesIO(b"no"),
            )

        with self.assertRaises(Exception) as caught:
            send_ntfy(message, server="https://ntfy.sh", topic="topic", token="secret-token", opener=opener)
        self.assertIn("403", str(caught.exception))
        self.assertNotIn("secret-token", str(caught.exception))
