"""Dry-run, Deduplizierung und erzwungene Statusmeldung ohne Netzwerk."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from io import StringIO
from pathlib import Path

from schwarzwald_inversion.cli import main
from schwarzwald_inversion.fetch import FetchError
from schwarzwald_inversion.notify import NotifyError
from schwarzwald_inversion.scoring import BERLIN
from schwarzwald_inversion.state import save_state
from tests.helpers import classic_series, make_fetch, sunny_series

NOW = datetime(2026, 12, 13, 8, 0, tzinfo=BERLIN)
DAY = "2026-12-13"


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "state.json"
        self.missing_env = str(Path(self.tmp.name) / "missing.env")

    def run_cli(self, extra, *, fetch, send=None, environ=None, now=None):
        stdout = StringIO()
        stderr = StringIO()
        code = main(
            [
                "--state-file",
                str(self.state),
                "--env-file",
                self.missing_env,
                *extra,
            ],
            environ={} if environ is None else environ,
            fetch=fetch,
            send=send,
            now=NOW if now is None else now,
            stdout=stdout,
            stderr=stderr,
        )
        return code, stdout.getvalue(), stderr.getvalue()

    def test_dry_run_prints_payload_without_sending_or_writing_state(self):
        def send(message, **kwargs):
            del message, kwargs
            raise AssertionError("dry-run darf nicht senden")

        code, out, err = self.run_cli(
            ["--dry-run"],
            fetch=make_fetch(classic_series(DAY)),
            send=send,
            environ={"NTFY_TOPIC": "schwarzwald-inversion-ka7m", "NTFY_TOKEN": "super-secret"},
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Nebelobergrenze", out)
        self.assertIn("Karlsruhe", out)
        self.assertIn("zwischen Kaltenbronn und Unterstmatt", out)
        self.assertIn("POST https://ntfy.sh/schwarzwald-inversion-ka7m", out)
        self.assertIn("ntfy: nicht gesendet (dry-run).", out)
        self.assertIn("Bearer gesetzt", out)
        self.assertNotIn("super-secret", out)
        self.assertIn("neuer Termin", out)
        self.assertFalse(self.state.exists())
        self.assertEqual(err, "")

    def test_notify_then_dedup_then_score_and_tier_changes(self):
        sent = []

        def send(message, **kwargs):
            sent.append((message, kwargs))

        env = {"NTFY_TOPIC": "schwarzwald-inversion-ka7m"}
        code, out, err = self.run_cli([], fetch=make_fetch(classic_series(DAY)), send=send, environ=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sent), 1)
        self.assertNotIn("NTFY_TOKEN", sent[0][1] or {})
        self.assertEqual(sent[0][1]["topic"], "schwarzwald-inversion-ka7m")
        self.assertIn("ntfy: gesendet.", out)
        stored = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertIn(DAY, stored["dates"])
        self.assertEqual(stored["dates"][DAY]["sunny_tier"], "unterstmatt")
        score = stored["dates"][DAY]["score"]

        sent.clear()
        code, out, err = self.run_cli([], fetch=make_fetch(classic_series(DAY)), send=send, environ=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(sent, [])
        self.assertIn("bereits gemeldet", out)
        self.assertIn("ntfy: keine Meldung.", out)

        stored["dates"][DAY]["score"] = score - 30
        save_state(self.state, stored)
        code, out, err = self.run_cli([], fetch=make_fetch(classic_series(DAY)), send=send, environ=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sent), 1)
        self.assertIn("Score", out)

        sent.clear()
        stored = json.loads(self.state.read_text(encoding="utf-8"))
        stored["dates"][DAY]["sunny_tier"] = "dobel"
        stored["dates"][DAY]["score"] = score
        save_state(self.state, stored)
        code, out, err = self.run_cli([], fetch=make_fetch(classic_series(DAY)), send=send, environ=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sent), 1)
        self.assertIn("Höhenstufe", out)

    def test_all_clear_once_then_silence_then_realert(self):
        sent = []

        def send(message, **kwargs):
            del kwargs
            sent.append(message)

        env = {"NTFY_TOPIC": "schwarzwald-inversion-ka7m"}
        code, out, err = self.run_cli([], fetch=make_fetch(classic_series(DAY)), send=send, environ=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].title, "Schwarzwald-Inversion erwartet")
        self.assertIn(DAY, json.loads(self.state.read_text(encoding="utf-8"))["dates"])

        sent.clear()
        code, out, err = self.run_cli([], fetch=make_fetch(sunny_series(DAY)), send=send, environ=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].title, "Schwarzwald: Entwarnung")
        self.assertEqual(sent[0].actions, "")
        self.assertIn("Entwarnung", sent[0].body)
        self.assertIn("So 13.12.", sent[0].body)
        self.assertIn("Karlsruhe", sent[0].body)
        self.assertIn("unter der Schwelle", sent[0].body)
        self.assertIn("Entwarnung", out)
        self.assertIn("ntfy: gesendet.", out)
        self.assertNotIn(DAY, json.loads(self.state.read_text(encoding="utf-8"))["dates"])

        sent.clear()
        code, out, err = self.run_cli([], fetch=make_fetch(sunny_series(DAY)), send=send, environ=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(sent, [])
        self.assertIn("keine Meldung", out)
        self.assertNotIn("Entwarnung", out)

        sent.clear()
        code, out, err = self.run_cli([], fetch=make_fetch(classic_series(DAY)), send=send, environ=env)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].title, "Schwarzwald-Inversion erwartet")
        self.assertIn("neuer Termin", out)
        self.assertIn(DAY, json.loads(self.state.read_text(encoding="utf-8"))["dates"])

    def test_dry_run_prints_all_clear_without_sending_or_writing_state(self):
        save_state(
            self.state,
            {"version": 1, "dates": {DAY: {"score": 92, "sunny_tier": "unterstmatt"}}},
        )
        before = self.state.read_text(encoding="utf-8")

        def send(message, **kwargs):
            del message, kwargs
            raise AssertionError("dry-run darf keine Entwarnung senden")

        code, out, err = self.run_cli(
            ["--dry-run"],
            fetch=make_fetch(sunny_series(DAY)),
            send=send,
            environ={"NTFY_TOPIC": "topic"},
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Schwarzwald: Entwarnung", out)
        self.assertIn("ntfy: nicht gesendet (dry-run).", out)
        self.assertNotIn("Click:", out)
        self.assertEqual(self.state.read_text(encoding="utf-8"), before)

    def test_evening_run_does_not_all_clear_a_finished_day(self):
        save_state(
            self.state,
            {"version": 1, "dates": {DAY: {"score": 96, "sunny_tier": "unterstmatt"}}},
        )
        before = self.state.read_text(encoding="utf-8")
        sent = []

        def send(message, **kwargs):
            del kwargs
            sent.append(message)

        evening = datetime(2026, 12, 13, 18, 0, tzinfo=BERLIN)
        code, out, err = self.run_cli(
            [],
            fetch=make_fetch(classic_series(DAY)),
            send=send,
            environ={"NTFY_TOPIC": "topic"},
            now=evening,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(sent, [])
        self.assertIn("keine Meldung", out)
        self.assertNotIn("Entwarnung", out)
        self.assertEqual(self.state.read_text(encoding="utf-8"), before)

    def test_alert_keeps_a_future_day_that_has_no_fresh_data(self):
        save_state(
            self.state,
            {"version": 1, "dates": {"2026-12-14": {"score": 88, "sunny_tier": "dobel"}}},
        )
        sent = []

        def send(message, **kwargs):
            del kwargs
            sent.append(message)

        code, out, err = self.run_cli(
            [],
            fetch=make_fetch(classic_series(DAY)),
            send=send,
            environ={"NTFY_TOPIC": "topic"},
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0].title, "Schwarzwald-Inversion erwartet")
        self.assertNotIn("Entwarnung", out)
        stored = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertIn(DAY, stored["dates"])
        self.assertEqual(stored["dates"]["2026-12-14"]["score"], 88)

    def test_force_and_all_clear_send_both_messages(self):
        save_state(
            self.state,
            {
                "version": 1,
                "dates": {
                    DAY: {"score": 90, "sunny_tier": "unterstmatt"},
                    "2026-12-20": {"score": 77, "sunny_tier": "dobel"},
                },
            },
        )
        sent = []

        def send(message, **kwargs):
            del kwargs
            sent.append(message)

        code, _out, err = self.run_cli(
            ["--force-notify"],
            fetch=make_fetch(sunny_series(DAY)),
            send=send,
            environ={"NTFY_TOPIC": "topic"},
        )
        self.assertEqual(code, 0, err)
        self.assertEqual([message.title for message in sent], [
            "Schwarzwald: keine Inversion",
            "Schwarzwald: Entwarnung",
        ])
        stored = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertNotIn(DAY, stored["dates"])
        self.assertIn("2026-12-20", stored["dates"])

    def test_force_status_does_not_drop_a_future_alert(self):
        save_state(
            self.state,
            {
                "version": 1,
                "dates": {
                    "2026-12-01": {"score": 70, "sunny_tier": "dobel"},
                    "2026-12-20": {"score": 77, "sunny_tier": "dobel"},
                },
            },
        )
        sent = []

        def send(message, **kwargs):
            sent.append(message.body)

        code, out, err = self.run_cli(
            ["--force-notify"],
            fetch=make_fetch(sunny_series(DAY)),
            send=send,
            environ={"NTFY_TOPIC": "schwarzwald-inversion-ka7m"},
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sent), 1)
        self.assertIn("Keine Inversionslage", sent[0])
        self.assertIn("ntfy: gesendet.", out)
        stored = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertNotIn("2026-12-01", stored["dates"])
        self.assertIn("2026-12-20", stored["dates"])

    def test_dry_run_does_not_prune_the_state_file(self):
        save_state(self.state, {"version": 1, "dates": {"2020-01-01": {"score": 1}}})
        before = self.state.read_text(encoding="utf-8")

        def send(message, **kwargs):
            del message, kwargs
            raise AssertionError("dry-run")

        code, _out, err = self.run_cli(
            ["--dry-run", "--force-notify"],
            fetch=make_fetch(sunny_series(DAY)),
            send=send,
            environ={"NTFY_TOPIC": "topic"},
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(self.state.read_text(encoding="utf-8"), before)

    def test_missing_topic_does_not_send(self):
        def send(message, **kwargs):
            del message, kwargs
            raise AssertionError("ohne Topic darf nichts gesendet werden")

        code, _out, err = self.run_cli([], fetch=make_fetch(classic_series(DAY)), send=send, environ={})
        self.assertEqual(code, 1)
        self.assertIn("NTFY_TOPIC", err)
        self.assertFalse(self.state.exists())

    def test_threshold_flag_overrides_environment(self):
        code, out, err = self.run_cli(
            ["--dry-run", "--threshold", "80"],
            fetch=make_fetch(classic_series(DAY)),
            environ={"INVERSION_THRESHOLD": "10", "NTFY_TOPIC": "topic"},
        )
        self.assertEqual(code, 0, err)
        self.assertIn("Schwelle 80", out)

    def test_bad_threshold_and_fetch_and_notify_errors(self):
        code, _out, err = self.run_cli(["--threshold", "140"], fetch=make_fetch(classic_series(DAY)))
        self.assertEqual(code, 1)
        self.assertIn("INVERSION_THRESHOLD", err)

        def broken_fetch(locations, **kwargs):
            del locations, kwargs
            raise FetchError("timeout")

        code, _out, err = self.run_cli([], fetch=broken_fetch)
        self.assertEqual(code, 2)
        self.assertIn("timeout", err)

        def broken_send(message, **kwargs):
            del message, kwargs
            raise NotifyError("ntfy HTTP 503")

        code, _out, err = self.run_cli(
            [],
            fetch=make_fetch(classic_series(DAY)),
            send=broken_send,
            environ={"NTFY_TOPIC": "topic", "NTFY_TOKEN": "secret-token"},
        )
        self.assertEqual(code, 3)
        self.assertIn("503", err)
        self.assertNotIn("secret-token", err)
        self.assertFalse(self.state.exists())
