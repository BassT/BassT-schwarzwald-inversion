#!/usr/bin/env bash
# Richtet den Benutzer-Timer für den Inversionscheck ein. Mehrfach aufrufbar.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DRY_RUN=0
if [[ "${1:-}" == "--dry-run" ]]; then
  DRY_RUN=1
elif [[ $# -gt 0 ]]; then
  echo "Nutzung: $0 [--dry-run]" >&2
  exit 1
fi

if ! PYTHON="$(command -v python3)"; then
  echo "python3 nicht gefunden." >&2
  exit 1
fi

if [[ ! -x "$ROOT/deploy/update-checkout.sh" ]]; then
  echo "deploy/update-checkout.sh fehlt oder ist nicht ausführbar." >&2
  exit 1
fi

SERVICE_TEMPLATE="$ROOT/deploy/systemd/schwarzwald-inversion.service.in"
TIMER_TEMPLATE="$ROOT/deploy/systemd/schwarzwald-inversion.timer"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/schwarzwald-inversion"

render_service() {
  local dest="$1"
  python3 - "$ROOT" "$PYTHON" "$SERVICE_TEMPLATE" "$dest" << 'PY'
import pathlib
import sys

root, python, template, dest = sys.argv[1:5]
text = pathlib.Path(template).read_text(encoding="utf-8")
text = text.replace("@REPO_ROOT@", root).replace("@PYTHON@", python)
if "@" in text and ("@REPO_ROOT@" in text or "@PYTHON@" in text):
    raise SystemExit("Platzhalter im Service-Unit wurden nicht ersetzt")
if dest == "-":
    sys.stdout.write(text)
    if not text.endswith("\n"):
        sys.stdout.write("\n")
else:
    path = pathlib.Path(dest)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
PY
}

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "Dry-run, es wird nichts installiert."
  echo "Repo: $ROOT"
  echo "Python: $PYTHON"
  echo "Units würden nach $UNIT_DIR geschrieben."
  echo
  echo "===== schwarzwald-inversion.service ====="
  render_service -
  echo "===== schwarzwald-inversion.timer ====="
  cat "$TIMER_TEMPLATE"
  if [[ ! -f "$ROOT/.env" ]]; then
    echo "Hinweis: $ROOT/.env fehlt. cp .env.example .env && chmod 600 .env"
  fi
  exit 0
fi

mkdir -p "$UNIT_DIR" "$STATE_DIR"
render_service "$UNIT_DIR/schwarzwald-inversion.service"
cp "$TIMER_TEMPLATE" "$UNIT_DIR/schwarzwald-inversion.timer"
if [[ -f "$ROOT/.env" ]]; then
  chmod 600 "$ROOT/.env"
else
  echo "Hinweis: $ROOT/.env fehlt noch. cp .env.example .env && chmod 600 .env" >&2
fi

if [[ -z "${XDG_RUNTIME_DIR:-}" && -d "/run/user/$(id -u)" ]]; then
  export XDG_RUNTIME_DIR="/run/user/$(id -u)"
fi

systemctl --user daemon-reload
systemctl --user enable --now schwarzwald-inversion.timer
echo "Timer aktiv. Vor jedem Lauf Fast-Forward auf origin/main; bei Problemen Warnung und Check mit dem vorhandenen Code."
systemctl --user list-timers schwarzwald-inversion.timer --no-pager || true
echo
echo "Damit der Timer auch ohne angemeldete Sitzung läuft:"
echo "  sudo loginctl enable-linger \"$USER\""
echo
echo "Einmallauf: systemctl --user start schwarzwald-inversion.service"
echo "Protokoll:  journalctl --user -u schwarzwald-inversion.service -n 50 --no-pager"
