"""Deduplizierung: neuer Tag, Score-Sprung, Höhenstufe, abgelaufene Einträge."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from schwarzwald_inversion.scoring import BERLIN
from schwarzwald_inversion.state import (
    dismiss_alerts,
    evaluate_dedup,
    load_state,
    prune_state,
    record_notifications,
    save_state,
)


class Day:
    def __init__(self, date, score, inversion=True, tier="unterstmatt", ceiling=910, available=True):
        self.date = date
        self.score = score
        self.is_inversion = inversion
        self.sunny_tier = tier
        self.ceiling_m = ceiling
        self.available = available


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
        record_notifications(
            state,
            [Day("2026-12-13", 10, inversion=False)],
            now=datetime(2026, 12, 13, 8, tzinfo=BERLIN),
        )
        # Keine Inversion wird eingetragen, Tage außerhalb der Liste bleiben.
        # Entwarnungen löscht erst dismiss_alerts.
        self.assertNotIn("2026-12-13", state["dates"])
        self.assertIn("2026-12-20", state["dates"])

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

    def test_all_clear_once_then_realert_then_all_clear_again(self):
        state = {"version": 1, "dates": {}}
        alerted = Day("2026-12-16", 92)
        now = datetime(2026, 12, 15, 18, 0, tzinfo=BERLIN)
        first = evaluate_dedup([alerted], state, force=False, today="2026-12-15")
        self.assertEqual(first.kind, "alert")
        self.assertEqual(first.clears, [])
        record_notifications(state, [alerted], now=now)

        collapsed = Day("2026-12-16", 0, inversion=False, tier=None)
        cleared = evaluate_dedup([collapsed], state, force=False, today="2026-12-15")
        self.assertTrue(cleared.send)
        self.assertEqual(cleared.kind, "all_clear")
        self.assertEqual([day.date for day in cleared.clears], ["2026-12-16"])
        self.assertIn("Entwarnung", cleared.reason)
        self.assertIn("Mi 16.12.", cleared.reason)
        self.assertIn("Score 0", cleared.reason)
        dismiss_alerts(state, cleared.clears)
        self.assertEqual(state["dates"], {})

        again = evaluate_dedup([collapsed], state, force=False, today="2026-12-16")
        self.assertFalse(again.send)
        self.assertEqual(again.kind, "none")
        self.assertEqual(again.clears, [])

        returned = Day("2026-12-16", 88)
        realert = evaluate_dedup([returned], state, force=False, today="2026-12-16")
        self.assertTrue(realert.send)
        self.assertEqual(realert.kind, "alert")
        self.assertIn("neuer Termin", realert.reason)
        self.assertEqual(realert.clears, [])
        record_notifications(state, [returned], now=datetime(2026, 12, 16, 7, 0, tzinfo=BERLIN))

        second_drop = Day("2026-12-16", 4, inversion=False, tier=None)
        second_clear = evaluate_dedup([second_drop], state, force=False, today="2026-12-16")
        self.assertEqual(second_clear.kind, "all_clear")
        self.assertEqual([day.date for day in second_clear.clears], ["2026-12-16"])
        dismiss_alerts(state, second_clear.clears)
        self.assertNotIn("2026-12-16", state["dates"])

    def test_all_clear_ignores_past_dates_and_dates_outside_the_window(self):
        state = {
            "version": 1,
            "dates": {
                "2026-12-13": {"score": 90, "sunny_tier": "unterstmatt"},
                "2026-12-20": {"score": 77, "sunny_tier": "dobel"},
            },
        }
        decision = evaluate_dedup(
            [Day("2026-12-14", 5, inversion=False, tier=None)],
            state,
            force=False,
            today="2026-12-13",
        )
        self.assertFalse(decision.send)
        self.assertEqual(decision.clears, [])
        self.assertIn("2026-12-13", state["dates"])
        self.assertIn("2026-12-20", state["dates"])

    def test_missing_data_does_not_all_clear(self):
        state = {"version": 1, "dates": {"2026-12-14": {"score": 88, "sunny_tier": "dobel"}}}
        decision = evaluate_dedup(
            [Day("2026-12-14", 0, inversion=False, tier=None, available=False)],
            state,
            force=False,
            today="2026-12-13",
        )
        self.assertFalse(decision.send)
        self.assertEqual(decision.clears, [])
        self.assertIn("2026-12-14", state["dates"])

    def test_collapse_beside_an_unchanged_inversion_is_only_the_all_clear(self):
        state = {
            "version": 1,
            "dates": {
                "2026-12-16": {"score": 80, "sunny_tier": "unterstmatt"},
                "2026-12-17": {"score": 80, "sunny_tier": "unterstmatt"},
            },
        }
        decision = evaluate_dedup(
            [
                Day("2026-12-16", 0, inversion=False, tier=None),
                Day("2026-12-17", 82),
            ],
            state,
            force=False,
            today="2026-12-15",
        )
        self.assertTrue(decision.send)
        self.assertEqual(decision.kind, "all_clear")
        self.assertEqual([day.date for day in decision.clears], ["2026-12-16"])
        dismiss_alerts(state, decision.clears)
        self.assertNotIn("2026-12-16", state["dates"])
        self.assertEqual(state["dates"]["2026-12-17"]["score"], 80)

    def test_score_jump_and_collapse_travel_together(self):
        state = {
            "version": 1,
            "dates": {
                "2026-12-16": {"score": 80, "sunny_tier": "unterstmatt"},
                "2026-12-17": {"score": 70, "sunny_tier": "unterstmatt"},
            },
        }
        decision = evaluate_dedup(
            [
                Day("2026-12-16", 8, inversion=False, tier=None),
                Day("2026-12-17", 96),
            ],
            state,
            force=False,
            today="2026-12-15",
        )
        self.assertEqual(decision.kind, "alert")
        self.assertIn("Score", decision.reason)
        self.assertIn("Entwarnung", decision.reason)
        self.assertEqual([day.date for day in decision.clears], ["2026-12-16"])

    def test_dismiss_alerts_removes_only_the_named_dates(self):
        state = {
            "version": 1,
            "dates": {
                "2026-12-16": {"score": 90},
                "2026-12-20": {"score": 77},
            },
        }
        dismiss_alerts(state, [Day("2026-12-16", 0, inversion=False)])
        self.assertEqual(list(state["dates"]), ["2026-12-20"])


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
