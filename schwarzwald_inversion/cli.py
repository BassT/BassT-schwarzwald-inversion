"""Kommandozeile: auswerten, optional per ntfy melden."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime

from schwarzwald_inversion.config import (
    ConfigError,
    dotenv_path_from_args,
    env_with_dotenv,
    resolve_config,
)
from schwarzwald_inversion.fetch import FetchError, fetch_forecast
from schwarzwald_inversion.locations import LOCATIONS
from schwarzwald_inversion.notify import (
    NotifyError,
    render_messages,
    render_payload_preview,
    render_report,
    send_ntfy,
)
from schwarzwald_inversion.scoring import BERLIN, evaluate
from schwarzwald_inversion.state import (
    dismiss_alerts,
    evaluate_dedup,
    load_state,
    prune_state,
    record_notifications,
    save_state,
)


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="schwarzwald_inversion",
        description=(
            "Prüft, ob im Rheintal Nebel liegt und die Nordschwarzwald-Höhen "
            "darüber sonnig sind, und meldet das per ntfy."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Auswerten und die ntfy-Meldung zeigen, nichts senden und den Zustand nicht schreiben.",
    )
    parser.add_argument(
        "--force-notify",
        action="store_true",
        help="Auch ohne neue Inversionslage eine Statusmeldung senden.",
    )
    parser.add_argument(
        "--threshold",
        type=int,
        default=None,
        help="Score-Schwelle 0–100. Überschreibt INVERSION_THRESHOLD (Standard 65).",
    )
    parser.add_argument(
        "--state-file",
        default=None,
        help="JSON-Datei für die Deduplizierung. Standard: $XDG_STATE_HOME bzw. ~/.local/state/...",
    )
    parser.add_argument(
        "--env-file",
        default=None,
        help="Pfad zu einer .env-Datei. Ohne Angabe wird ./.env gelesen, falls sie existiert.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=3,
        help="Anzahl der kommenden Mittagsfenster (1–4, Standard 3).",
    )
    return parser.parse_args(argv)


def _persist_decision(state, days, decision, *, now, pruned, path) -> None:
    """Schreibt Alarm und Entwarnung erst nach erfolgreichem Versand.

    Ein Alarm aktualisiert die Inversionstage und lässt Tage außerhalb des
    Fensters stehen. Die Entwarnung entfernt nur die zusammengebrochenen Tage.
    """
    recorded = False
    if decision.kind == "alert" and any(day.is_inversion for day in days):
        record_notifications(state, days, now=now)
        recorded = True
    if decision.clears:
        dismiss_alerts(state, decision.clears)
        recorded = True
    if recorded or pruned:
        save_state(path, state)


def main(
    argv: list[str] | None = None,
    *,
    environ: dict[str, str] | None = None,
    fetch=None,
    send=None,
    now: datetime | None = None,
    stdout=None,
    stderr=None,
) -> int:
    out = stdout or sys.stdout
    err = stderr or sys.stderr
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        args = parse_args(arguments)
        base_env = env_with_dotenv(environ, dotenv_path_from_args(args))
        config = resolve_config(args, base_env)
        moment = now or datetime.now(BERLIN)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=BERLIN)
        else:
            moment = moment.astimezone(BERLIN)
        forecast = (fetch or fetch_forecast)(
            LOCATIONS,
            forecast_days=min(7, config.days + 1),
        )
        days = evaluate(forecast.series, now=moment, threshold=config.threshold, days=config.days)
        state, warning = load_state(config.state_file)
        if warning:
            print(warning, file=err)
        today = moment.date().isoformat()
        pruned = prune_state(state, today)
        decision = evaluate_dedup(days, state, force=config.force_notify, today=today)
        messages = render_messages(days, decision, threshold=config.threshold)
        print(
            render_report(days, now=moment, threshold=config.threshold, warnings=forecast.warnings),
            file=out,
        )
        print(file=out)
        print(f"Entscheidung: {decision.reason}", file=out)
        if messages:
            for message in messages:
                print(
                    render_payload_preview(
                        message,
                        server=config.server,
                        topic=config.topic,
                        token=config.token,
                    ),
                    file=out,
                )
            if config.dry_run:
                print("ntfy: nicht gesendet (dry-run).", file=out)
            else:
                if not config.topic:
                    raise ConfigError(
                        "NTFY_TOPIC fehlt. In der lokalen .env setzen, nichts wird gesendet."
                    )
                for message in messages:
                    (send or send_ntfy)(
                        message,
                        server=config.server,
                        topic=config.topic,
                        token=config.token,
                    )
                _persist_decision(
                    state,
                    days,
                    decision,
                    now=moment,
                    pruned=pruned,
                    path=config.state_file,
                )
                print("ntfy: gesendet.", file=out)
        else:
            print("ntfy: keine Meldung.", file=out)
            if pruned and not config.dry_run:
                save_state(config.state_file, state)
        return 0
    except ConfigError as exc:
        print(str(exc), file=err)
        return 1
    except FetchError as exc:
        print(f"Wetterdaten nicht verfügbar: {exc}", file=err)
        return 2
    except NotifyError as exc:
        print(f"ntfy-Versand fehlgeschlagen: {exc}", file=err)
        return 3
