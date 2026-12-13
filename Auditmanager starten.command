#!/bin/bash
# Auditmanager starten (Doppelklick im Finder). Läuft nur lokal auf diesem Mac.
set -e
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
DATA_DIR="${AUDITMANAGER_DATA:-$HOME/Library/Application Support/Auditmanager}"
VENV="$DATA_DIR/venv"
mkdir -p "$DATA_DIR"

PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then
  osascript -e 'display alert "Python 3 fehlt" message "Bitte einmalig im Terminal ausführen: xcode-select --install"' >/dev/null 2>&1 || true
  echo "Python 3 fehlt. Bitte im Terminal ausführen: xcode-select --install"
  exit 1
fi

# Apple Silicon: Python nativ (arm64) ausführen, passend zu den installierten Bibliotheken
ARCH=""
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then ARCH="arch -arm64"; fi

# Einmalige Einrichtung bzw. nach Aktualisierung der Abhängigkeiten
if [ ! -x "$VENV/bin/python" ] || [ "$APP_DIR/requirements.txt" -nt "$VENV/.installiert" ]; then
  echo "Einrichtung der Python-Umgebung (einmalig, ca. 1 Minute) …"
  $ARCH "$PY" -m venv "$VENV"
  $ARCH "$VENV/bin/python" -m pip install --quiet --upgrade pip
  $ARCH "$VENV/bin/python" -m pip install --quiet -r "$APP_DIR/requirements.txt"
  touch "$VENV/.installiert"
fi

cd "$APP_DIR"
exec $ARCH "$VENV/bin/python" -m app.server "$@"
