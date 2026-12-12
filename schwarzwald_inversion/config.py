"""Konfiguration aus CLI, Prozessumgebung und optionaler .env-Datei."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class ConfigError(Exception):
    """Die Aufrufparameter oder die .env sind unbrauchbar."""


DEFAULT_THRESHOLD = 65
DEFAULT_SERVER = "https://ntfy.sh"


@dataclass
class Config:
    topic: str
    server: str
    token: str
    threshold: int
    state_file: Path
    dry_run: bool
    force_notify: bool
    days: int


def load_dotenv(path: Path, environ: dict[str, str]) -> None:
    """Liest KEY=VALUE in `environ`, ohne vorhandene Einträge zu überschreiben.

    Reicht für lokale Läufe. Unter systemd übernimmt `EnvironmentFile=` das,
    bevor der Prozess startet; diese Funktion fasst die Datei dann nicht mehr an.
    """
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        if key and key not in environ:
            environ[key] = value


def parse_threshold(raw: str | None) -> int:
    if raw is None or not str(raw).strip():
        return DEFAULT_THRESHOLD
    try:
        value = int(str(raw).strip())
    except ValueError as exc:
        raise ConfigError(f"INVERSION_THRESHOLD ist keine ganze Zahl: {raw}") from exc
    if not 0 <= value <= 100:
        raise ConfigError("INVERSION_THRESHOLD muss zwischen 0 und 100 liegen.")
    return value


def resolve_state_file(raw: str | None, environ: dict[str, str]) -> Path:
    if raw and str(raw).strip():
        return Path(str(raw).strip()).expanduser()
    base = environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base).expanduser() / "schwarzwald-inversion" / "state.json"


def resolve_config(args, environ: dict[str, str]) -> Config:
    if args.threshold is not None:
        threshold = parse_threshold(str(args.threshold))
    else:
        threshold = parse_threshold(environ.get("INVERSION_THRESHOLD"))
    if not 1 <= args.days <= 4:
        raise ConfigError("--days muss zwischen 1 und 4 liegen.")
    topic = (environ.get("NTFY_TOPIC") or "").strip()
    server = (environ.get("NTFY_SERVER") or DEFAULT_SERVER).strip() or DEFAULT_SERVER
    token = (environ.get("NTFY_TOKEN") or "").strip()
    state_raw = args.state_file if args.state_file is not None else environ.get("STATE_FILE")
    return Config(
        topic=topic,
        server=server.rstrip("/"),
        token=token,
        threshold=threshold,
        state_file=resolve_state_file(state_raw, environ),
        dry_run=bool(args.dry_run),
        force_notify=bool(args.force_notify),
        days=args.days,
    )


def dotenv_path_from_args(args) -> Path | None:
    if args.env_file:
        return Path(args.env_file).expanduser()
    candidate = Path.cwd() / ".env"
    if candidate.is_file():
        return candidate
    return None


def env_with_dotenv(environ: dict[str, str] | None, dotenv: Path | None) -> dict[str, str]:
    merged = dict(os.environ if environ is None else environ)
    if dotenv is not None:
        load_dotenv(dotenv, merged)
    return merged
