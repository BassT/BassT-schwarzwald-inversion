"""JSON-Zustand, damit zweimal tägliche Läufe dieselbe Lage nicht erneut melden."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from schwarzwald_inversion.text import german_date

SCORE_DELTA = 15


@dataclass
class Decision:
    send: bool
    kind: str
    reason: str


def load_state(path: Path) -> tuple[dict, str | None]:
    if not path.exists():
        return {"version": 1, "dates": {}}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return (
            {"version": 1, "dates": {}},
            f"Zustandsdatei {path} ist unlesbar und wird für diesen Lauf ignoriert.",
        )
    if not isinstance(data, dict) or not isinstance(data.get("dates"), dict):
        return (
            {"version": 1, "dates": {}},
            f"Zustandsdatei {path} hat ein unbekanntes Format und wird ignoriert.",
        )
    data.setdefault("version", 1)
    return data, None


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def prune_state(state: dict, today: str) -> bool:
    """Entfernt Tage vor `today`. Gibt True zurück, wenn sich etwas geändert hat."""
    dates = state.get("dates")
    if not isinstance(dates, dict):
        state["dates"] = {}
        return True
    stale = [key for key in dates if not isinstance(key, str) or key < today]
    for key in stale:
        del dates[key]
    return bool(stale)


def evaluate_dedup(
    days,
    state: dict,
    *,
    force: bool,
    today: str,
    score_delta: int = SCORE_DELTA,
) -> Decision:
    """Neue Inversionstage, Score-Sprünge und Wechsel der sonnigen Höhenstufe.

    `today` dokumentiert den Aufrufer (Prune passiert vorher) und bleibt ungenutzt.
    """
    del today
    dates = state.setdefault("dates", {})
    inversion = [day for day in days if day.is_inversion]
    if not inversion:
        if force:
            return Decision(True, "status", "erzwungene Statusmeldung, keine Inversionslage")
        return Decision(False, "none", "keine Inversionslage über der Schwelle")

    changes: list[str] = []
    for day in inversion:
        label = german_date(day.date)
        previous = dates.get(day.date)
        if not isinstance(previous, dict):
            changes.append(f"neuer Termin {label} (Score {day.score})")
            continue
        previous_score = _score(previous)
        if previous_score is None:
            changes.append(f"neuer Termin {label} (Score {day.score})")
            continue
        if abs(day.score - previous_score) >= score_delta:
            changes.append(f"Score {label} von {previous_score} auf {day.score}")
            continue
        if previous.get("sunny_tier") != day.sunny_tier:
            before = previous.get("sunny_tier") or "keine"
            after = day.sunny_tier or "keine"
            changes.append(f"Höhenstufe {label} von {before} auf {after}")
    if changes:
        return Decision(True, "alert", "; ".join(changes))
    if force:
        return Decision(True, "alert", "erzwungene Meldung, Lage unverändert")
    stable = ", ".join(german_date(day.date) for day in inversion)
    return Decision(False, "none", f"bereits gemeldet, keine wesentliche Änderung ({stable})")


def record_notifications(state: dict, days, *, now: datetime) -> dict:
    """Speichert die aktuell gemeldeten Inversionstage. Andere Einträge fallen weg."""
    stamp = now.isoformat(timespec="minutes")
    dates = {}
    for day in days:
        if not day.is_inversion:
            continue
        dates[day.date] = {
            "score": day.score,
            "sunny_tier": day.sunny_tier,
            "fog_ceiling_m": day.ceiling_m,
            "notified_at": stamp,
        }
    state["version"] = 1
    state["dates"] = dates
    return state


def _score(entry: dict) -> int | None:
    try:
        return int(entry.get("score"))
    except (TypeError, ValueError):
        return None
