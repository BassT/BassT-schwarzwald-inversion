#!/usr/bin/env bash
# Bringt den Checkout per Fast-Forward auf origin/main.
# Netzausfall, lokale Änderungen und ein nicht-fast-forward Stand werden
# nur gewarnt. systemd startet den Check danach trotzdem (ExecStartPre=-).
# Das Skript setzt nichts zurück, verwirft keine lokalen Änderungen und
# liest oder schreibt .env nicht.
set -uo pipefail

warn() {
  printf 'schwarzwald-inversion: Warnung: %s\n' "$*" >&2
}

info() {
  printf 'schwarzwald-inversion: %s\n' "$*"
}

if [[ $# -gt 1 ]]; then
  printf 'Nutzung: %s [REPO_ROOT]\n' "$0" >&2
  exit 1
fi

if [[ $# -eq 1 ]]; then
  ROOT=$1
else
  ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
fi

# EnvironmentFile der Unit darf Git nicht auf ein anderes Verzeichnis lenken.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_NAMESPACE GIT_COMMON_DIR GIT_PREFIX

# Keine Abfrage, die den Timer bis zum Start-Timeout blockieren würde.
export GIT_TERMINAL_PROMPT=0
export GIT_MERGE_AUTOEDIT=no
export GIT_EDITOR=true
export GIT_ASKPASS=true
export GIT_SSH_COMMAND='ssh -o BatchMode=yes -o ConnectTimeout=10'

if ! cd -- "$ROOT" 2>/dev/null; then
  warn "Repo-Verzeichnis nicht erreichbar, Update übersprungen."
  exit 0
fi

if ! command -v git >/dev/null 2>&1; then
  warn "git nicht gefunden, Update übersprungen."
  exit 0
fi

if ! command -v timeout >/dev/null 2>&1; then
  warn "timeout nicht gefunden, Update übersprungen."
  exit 0
fi

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  warn "kein Git-Checkout, Update übersprungen."
  exit 0
fi

branch=$(git symbolic-ref --quiet --short HEAD || true)
if [[ "$branch" != "main" ]]; then
  warn "HEAD ist nicht main (${branch:-detached}), Update übersprungen."
  exit 0
fi

# Ignorierte Dateien wie die lokale .env zählen nicht als Änderung.
tracked_changes() {
  if ! git diff --quiet --; then
    return 0
  fi
  if ! git diff --cached --quiet --; then
    return 0
  fi
  return 1
}

if git ls-files --error-unmatch -- .env >/dev/null 2>&1; then
  warn ".env ist versioniert, Update übersprungen."
  exit 0
fi

if tracked_changes; then
  warn "lokale Änderungen an versionierten Dateien, Update übersprungen."
  exit 0
fi

if ! git remote get-url origin >/dev/null 2>&1; then
  warn "Remote origin fehlt, Update übersprungen."
  exit 0
fi

# Das + gilt nur für die Remote-Tracking-Ref, nie für den lokalen Branch.
if ! timeout 20s git fetch --quiet --no-tags origin '+refs/heads/main:refs/remotes/origin/main'; then
  warn "git fetch fehlgeschlagen, Update übersprungen."
  exit 0
fi

if ! git rev-parse --verify --quiet refs/remotes/origin/main >/dev/null; then
  warn "origin/main fehlt, Update übersprungen."
  exit 0
fi

# Existenz prüfen, Inhalt nicht ausgeben. Ein versehentlich versioniertes
# .env darf weder angelegt noch überschrieben werden.
if git cat-file -e 'refs/remotes/origin/main:.env' 2>/dev/null; then
  warn "origin/main enthält .env, Update übersprungen."
  exit 0
fi

if git ls-files --error-unmatch -- .env >/dev/null 2>&1; then
  warn ".env ist versioniert, Update übersprungen."
  exit 0
fi

if tracked_changes; then
  warn "lokale Änderungen an versionierten Dateien, Update übersprungen."
  exit 0
fi

if git merge-base --is-ancestor refs/remotes/origin/main HEAD; then
  info "origin/main ist bereits enthalten."
  exit 0
fi

if ! git merge-base --is-ancestor HEAD refs/remotes/origin/main; then
  warn "kein Fast-Forward auf origin/main, Update übersprungen."
  exit 0
fi

if ! git merge --ff-only --no-edit refs/remotes/origin/main; then
  warn "Fast-Forward fehlgeschlagen, Update übersprungen."
  exit 0
fi

info "auf origin/main aktualisiert ($(git rev-parse --short HEAD))."
exit 0
