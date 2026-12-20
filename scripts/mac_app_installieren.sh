#!/bin/bash
# Erstellt "Auditmanager.app" in ~/Programme (~/Applications), damit die App per Symbol
# (Launchpad, Dock, Spotlight) gestartet werden kann. Nichts wird ins Internet übertragen
# (außer dem einmaligen Laden der Python-Bibliotheken von pypi.org).
#
# Das Programm wird nach ~/Library/Application Support/Auditmanager/programm kopiert,
# weil macOS Apps ohne Freigabe nicht erlaubt, Skripte aus "Dokumente", "Schreibtisch"
# oder "Downloads" auszuführen ("Operation not permitted").
# Nach einer Aktualisierung des Codes dieses Skript einfach erneut ausführen.
set -e
SRC="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="$HOME/Library/Application Support/Auditmanager"
PROG="$DATA_DIR/programm"
VENV="$DATA_DIR/venv"
TARGET="$HOME/Applications/Auditmanager.app"
LOG="$HOME/Library/Logs/Auditmanager.log"

PY="$(command -v python3 || true)"
# Apple-Silicon-Macs: Python immer nativ (arm64) ausführen. Sonst passen kompilierte Bibliotheken
# (z. B. cryptography für pdfplumber) nicht zum Prozess, wenn die App unter Rosetta (x86_64) startet.
ARCH=""
if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then ARCH="arch -arm64"; fi
if [ -z "$PY" ] || ! "$PY" -c "import sys; assert sys.version_info >= (3, 9)" 2>/dev/null; then
  echo "Python 3.9 oder neuer fehlt. Bitte zuerst ausführen: xcode-select --install"
  exit 1
fi

# Laufenden Server beenden, damit die neue Fassung geladen wird
PID=$(lsof -ti tcp:8765 -sTCP:LISTEN 2>/dev/null || true)
[ -n "$PID" ] && kill $PID 2>/dev/null && sleep 1

echo "1/3 Programm kopieren nach: $PROG"
mkdir -p "$DATA_DIR"
rm -rf "$PROG.neu"
mkdir -p "$PROG.neu"
# iCloud-Konfliktkopien („audits 2.py“, „README 3.md“) und Platzhalter überspringen: liegen sie nur in der Cloud,
# wartet das Kopieren endlos auf den Download (Ben, 20.12.2026). Kopiert wird nur, was lokal vorliegt.
for item in app config requirements.txt README.md "Auditmanager starten.command" scripts; do
  [ -e "$SRC/$item" ] || continue
  (cd "$SRC" && find "$item" \( -name '* [0-9]' -o -name '* [0-9].*' -o -name '*.icloud' -o -name '.DS_Store' \) -prune \
      -o \( -type f -o -type l \) -print) | while IFS= read -r f; do
    mkdir -p "$PROG.neu/$(dirname "$f")"
    cp -p "$SRC/$f" "$PROG.neu/$f"
  done
done
rm -rf "$PROG" && mv "$PROG.neu" "$PROG"
xattr -dr com.apple.quarantine "$PROG" 2>/dev/null || true

echo "2/3 Python-Umgebung einrichten (einmalig, ca. 1 Minute) …"
if [ ! -x "$VENV/bin/python" ]; then
  $ARCH "$PY" -m venv "$VENV"
fi
$ARCH "$VENV/bin/python" -m pip install --quiet --upgrade pip
$ARCH "$VENV/bin/python" -m pip install --quiet -r "$PROG/requirements.txt"
# Bibliotheken für die falsche Architektur (z. B. früher unter Rosetta installiert) neu installieren
if ! $ARCH "$VENV/bin/python" -c "import docx, lxml, openpyxl, pdfplumber, pdfminer.pdfdocument" 2>/dev/null; then
  echo "   Bibliotheken passen nicht zur Prozessorarchitektur – werden neu installiert …"
  $ARCH "$VENV/bin/python" -m pip install --quiet --force-reinstall --no-cache-dir -r "$PROG/requirements.txt"
fi
touch "$VENV/.installiert"
$ARCH "$VENV/bin/python" -c "import docx, lxml, openpyxl, pdfplumber, pdfminer.pdfdocument" && echo "   Bibliotheken OK"

echo "3/3 App-Symbol anlegen: $TARGET"
mkdir -p "$TARGET/Contents/MacOS" "$TARGET/Contents/Resources"
cat > "$TARGET/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Auditmanager</string>
  <key>CFBundleDisplayName</key><string>Auditmanager</string>
  <key>CFBundleIdentifier</key><string>de.local.auditmanager</string>
  <key>CFBundleVersion</key><string>1.1</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>Auditmanager</string>
  <key>LSArchitecturePriority</key><array><string>arm64</string><string>x86_64</string></array>
  <key>CFBundleIconFile</key><string>Auditmanager</string>
  <key>NSDocumentsFolderUsageDescription</key><string>Der Auditmanager liest Vorlagen und legt Auditordner in „Dokumente“ an.</string>
  <key>NSDesktopFolderUsageDescription</key><string>Der Auditmanager liest Vorlagen und legt Auditordner an.</string>
</dict></plist>
PLIST

cat > "$TARGET/Contents/MacOS/Auditmanager" <<'SH'
#!/bin/bash
# Startet den lokalen Server im Hintergrund (falls nicht schon aktiv) und öffnet die Oberfläche.
DATA_DIR="$HOME/Library/Application Support/Auditmanager"
LOG="$HOME/Library/Logs/Auditmanager.log"
URL="http://127.0.0.1:8765/"
laeuft() { curl -s -o /dev/null --max-time 2 "${URL}api/config"; }
if ! laeuft; then
  echo "--- Start $(date) ---" >>"$LOG"
  cd "$DATA_DIR/programm" || exit 1
  # Apple Silicon: Python nativ starten (nicht unter Rosetta), passend zu den installierten Bibliotheken
  ARCH=""
  if [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" = "1" ]; then ARCH="arch -arm64"; fi
  nohup $ARCH "$DATA_DIR/venv/bin/python" -m app.server --kein-browser >>"$LOG" 2>&1 &
  for i in $(seq 1 60); do
    sleep 0.5
    laeuft && break
  done
fi
if laeuft; then
  open "$URL"
else
  osascript -e 'display alert "Auditmanager konnte nicht starten" message "Details stehen in ~/Library/Logs/Auditmanager.log. Bitte scripts/mac_app_installieren.sh erneut im Terminal ausführen."' >/dev/null 2>&1
fi
SH
chmod +x "$TARGET/Contents/MacOS/Auditmanager"

ICONSET="$(mktemp -d)/Auditmanager.iconset"
mkdir -p "$ICONSET"
for s in 16 32 64 128 256 512; do
  sips -z $s $s "$PROG/app/static/icon-512.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  d=$((s*2)); [ $d -le 512 ] && sips -z $d $d "$PROG/app/static/icon-512.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$TARGET/Contents/Resources/Auditmanager.icns" || true
xattr -dr com.apple.quarantine "$TARGET" 2>/dev/null || true
touch "$TARGET"

echo ""
echo "Fertig. Starte den Auditmanager …"
open "$TARGET"
echo "Tipp: Im Finder unter ~/Programme das Symbol ins Dock ziehen."
echo "Fragt macOS, ob „Auditmanager“ auf „Dokumente“ zugreifen darf: bitte erlauben."
