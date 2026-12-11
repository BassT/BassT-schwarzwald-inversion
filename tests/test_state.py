"""Deduplizierung: neuer Tag, Score-Sprung, Höhenstufe, abgelaufene Einträge."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from schwarzwald_inversion.scoring import BERLIN
from schwarzwald_inversion.state import (
    evaluate_dedup,
    load_state,
    prune_state,
    record_notifications,
    save_state,
)


class Day:
    def __init__(self, date, score, inversion=True, tier="unterstmatt", ceiling=910):
        self.date = date
        self.score = score
        self.is_inversion = inversion
        self.sunny_tier = tier
        self.ceiling_m = ceiling


class DedupTests(unittest.TestCase):
    def test_new_date_notifies_and_repeat_does_not(self):
        state = {"version": 1, "dates": {}}
        day = Day("2026-12-13", 84)
        first = evaluate_dedup([day], state, force=False, today="2026-12-11")
        self.assertTrue(first.send)
        self.assertEqual(first.kind, "alert")
        self.assertIn("neuer Termin", first.reason)
        self.assertIn("So 13.12.", first.reason)

        record_notifications(state, [day], now=datetime(2026, 12, 11, 18, 0, tzinfo=BERLIN))
        second = evaluate_dedup([day], state, force=False, today="2026-12-11")
        self.assertFalse(second.send)
        self.assertIn("bereits gemeldet", second.reason)

    def test_score_delta_of_15_notifies_14_does_not(self):
        state = {"version": 1, "dates": {"2026-12-13": {"score": 70, "sunny_tier": "unterstmatt"}}}
        quiet = evaluate_dedup([Day("2026-12-13", 84)], state, force=False, today="2026-12-11")
        loud = evaluate_dedup([Day("2026-12-13", 85)], state, force=False, today="2026-12-11")
        self.assertFalse(quiet.send)
        self.assertTrue(loud.send)
        self.assertIn("Score", loud.reason)
        self.assertIn("70", loud.reason)
        self.assertIn("85", loud.reason)

    def test_tier_change_notifies(self):
        state = {"version": 1, "dates": {"2026-12-13": {"score": 80, "sunny_tier": "unterstmatt"}}}
        decision = evaluate_dedup(
            [Day("2026-12-13", 82, tier="hornisgrinde")],
            state,
            force=False,
            today="2026-12-11",
        )
        self.assertTrue(decision.send)
        self.assertIn("Höhenstufe", decision.reason)
        self.assertIn("unterstmatt", decision.reason)
        self.assertIn("hornisgrinde", decision.reason)

    def test_no_inversion_without_force_is_silent(self):
        decision = evaluate_dedup(
            [Day("2026-12-13", 20, inversion=False, tier=None)],
            {"version": 1, "dates": {}},
            force=False,
            today="2026-12-11",
        )
        self.assertFalse(decision.send)
        self.assertEqual(decision.kind, "none")

    def test_force_without_inversion_is_status_and_does_not_invent_dates(self):
        state = {"version": 1, "dates": {"2026-12-20": {"score": 77, "sunny_tier": "dobel"}}}
        decision = evaluate_dedup(
            [Day("2026-12-13", 10, inversion=False, tier=None)],
            state,
            force=True,
            today="2026-12-13",
        )
        self.assertTrue(decision.send)
        self.assertEqual(decision.kind, "status")
        record_notifications(state, [Day("2026-12-13", 10, inversion=False)], now=datetime(2026, 12, 13, 8, tzinfo=BERLIN))
        # record_notifications ersetzt die Map durch die aktuellen Inversionstage.
        # Der CLI-Pfad ruft es bei einer reinen Statusmeldung nicht auf.
        self.assertEqual(state["dates"], {})

    def test_prune_drops_past_dates_only(self):
        state = {
            "version": 1,
            "dates": {
                "2026-12-10": {"score": 70},
                "2026-12-13": {"score": 80},
            },
        }
        self.assertTrue(prune_state(state, "2026-12-11"))
        self.assertEqual(list(state["dates"]), ["2026-12-13"])
        self.assertFalse(prune_state(state, "2026-12-11"))


class StateFileTests(unittest.TestCase):
    def test_roundtrip_and_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "state.json"
            save_state(path, {"version": 1, "dates": {"2026-12-13": {"score": 81, "sunny_tier": "unterstmatt"}}})
            loaded, warning = load_state(path)
            self.assertIsNone(warning)
            self.assertEqual(loaded["dates"]["2026-12-13"]["score"], 81)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["version"], 1)

            path.write_text("{not json", encoding="utf-8")
            fresh, warning = load_state(path)
            self.assertEqual(fresh["dates"], {})
            self.assertIsNotNone(warning)

            missing, missing_warning = load_state(path.with_name("absent.json"))
            self.assertEqual(missing["dates"], {})
            self.assertIsNone(missing_warning)
