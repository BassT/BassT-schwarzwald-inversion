"""Deutscher Meldungstext und der HTTP-Aufruf an ntfy."""

from __future__ import annotations

import io
import unittest
import urllib.error
from datetime import datetime

from schwarzwald_inversion.notify import (
    render_alert,
    render_message,
    render_payload_preview,
    render_report,
    render_status,
    send_ntfy,
)
from schwarzwald_inversion.scoring import BERLIN, assess_day
from schwarzwald_inversion.state import Decision
from schwarzwald_inversion.text import german_date
from tests.helpers import classic_spots, classic_upper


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
        self.assertEqual(message.title, "Schwarzwald-Inversion erwartet")
        self.assertEqual(message.priority, 4)
        self.assertIn(f"Score {self.day.score}/100", message.body)
        self.assertIn("Nebelobergrenze", message.body)
        self.assertIn("zwischen Kaltenbronn und Unterstmatt", message.body)
        self.assertIn("Karlsruhe", message.body)
        self.assertIn("Unterstmatt", message.body)
        self.assertIn("Hornisgrinde", message.body)
        self.assertIn("https://www.grindehuette.de/webcams", message.body)
        self.assertIn("stützt die Inversion", message.body)
        self.assertNotIn("Dobel", message.body.split("Webcams:")[0])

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
        missing = render_payload_preview(message, server="https://ntfy.sh", topic="", token="")
        self.assertIn("NTFY_TOPIC fehlt", missing)
        self.assertIn("kein Token", missing)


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
        self.assertIn("Nebelobergrenze".encode("utf-8"), request.data)

    def test_without_token_there_is_no_authorization_header(self):
        message = render_status([], 65)
        captured = []

        def opener(request, timeout=30):
            del timeout
            captured.append(request)
            return Response()

        send_ntfy(message, server="https://ntfy.example", topic="topic", token="", opener=opener)
        self.assertIsNone(captured[0].get_header("Authorization"))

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
