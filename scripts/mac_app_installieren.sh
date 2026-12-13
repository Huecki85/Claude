#!/bin/bash
# Erstellt "Auditmanager.app" in ~/Programme (~/Applications), damit die App per Symbol
# (Launchpad, Dock, Spotlight) gestartet werden kann. Nichts wird ins Internet übertragen.
set -e
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TARGET="$HOME/Applications/Auditmanager.app"
mkdir -p "$TARGET/Contents/MacOS" "$TARGET/Contents/Resources"

cat > "$TARGET/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Auditmanager</string>
  <key>CFBundleDisplayName</key><string>Auditmanager</string>
  <key>CFBundleIdentifier</key><string>de.local.auditmanager</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>Auditmanager</string>
  <key>CFBundleIconFile</key><string>Auditmanager</string>
  <key>LSUIElement</key><false/>
</dict></plist>
PLIST

cat > "$TARGET/Contents/MacOS/Auditmanager" <<SH
#!/bin/bash
# Startet den lokalen Server im Hintergrund (falls nicht schon aktiv) und öffnet die Oberfläche.
LOG="\$HOME/Library/Logs/Auditmanager.log"
if ! curl -s -o /dev/null http://127.0.0.1:8765/api/config; then
  nohup "$APP_DIR/Auditmanager starten.command" --kein-browser >>"\$LOG" 2>&1 &
  for i in \$(seq 1 120); do
    sleep 0.5
    curl -s -o /dev/null http://127.0.0.1:8765/api/config && break
  done
fi
open "http://127.0.0.1:8765/"
SH
chmod +x "$TARGET/Contents/MacOS/Auditmanager"

# Symbol erzeugen
ICONSET="$(mktemp -d)/Auditmanager.iconset"
mkdir -p "$ICONSET"
for s in 16 32 64 128 256 512; do
  sips -z $s $s "$APP_DIR/app/static/icon-512.png" --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  d=$((s*2)); [ $d -le 512 ] && sips -z $d $d "$APP_DIR/app/static/icon-512.png" --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o "$TARGET/Contents/Resources/Auditmanager.icns" || true
touch "$TARGET"

echo "Fertig: $TARGET"
echo "Tipp: Im Finder unter ~/Programme das Symbol ins Dock ziehen."
open -R "$TARGET"
