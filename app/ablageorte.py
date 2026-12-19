"""Einstellungen → Reiter „Ablageorte“ (Ben, 19.12.2026): alle Ordnerpfade der App an einer Stelle,
per Finder-Dialog wählbar und änderbar.

Geändert wird nur die Einstellung; bestehende Dateien werden nie verschoben. Ein neuer Ordner wird nur angelegt,
wenn sein übergeordneter Ordner existiert (Tippfehler sollen nicht still ganze Pfade erzeugen).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from . import audits, config

Fehler = audits.Fehler

# key, Bezeichnung, Erklärung, Bedeutung eines leeren Werts (None = darf nicht leer sein → Voreinstellung)
ORTE = [
    ("audit_ablage", "Audit-Ablage", "Hier legt die App die Auditordner an (darin: Organisation / Jahr_Auditname). "
     "Bestehende Audits behalten ihren Ordner.", None),
    ("vorlagen_ordner", "Vorlagenordner", "Vorlagen bzw. Dokumente für neue Audits (TNC und DQS je in einem Unterordner).", None),
    ("belege_zusatzordner", "Zusätzliche Ablage für Belege", "Eigene Belege der Auditabrechnung kommen zusätzlich als Kopie hierher "
     "(darin: Organisation / Jahr_Auditname), z. B. ein iCloud-Ordner.", "keine zusätzliche Ablage"),
    ("screenshot_ordner", "Screenshot-Ordner", "Aus diesem Ordner übernimmt die App neue Bildschirmfotos ins aktive Audit.",
     "Ordner aus den macOS-Einstellungen für Bildschirmfotos"),
]
_KEYS = {o[0] for o in ORTE}


def _kurz(p: Path) -> str:
    """Pfad unter dem Benutzerordner als ~/… speichern (lesbarer, gleich auf jedem Mac)."""
    try:
        return "~/" + str(p.relative_to(Path.home())) if p != Path.home() else "~"
    except ValueError:
        return str(p)


def _aufloesen(wert: str) -> Path | None:
    return Path(wert).expanduser() if str(wert or "").strip() else None


def liste() -> dict:
    c, std = config.load(), config.load_defaults()
    out = []
    for key, name, info, leer in ORTE:
        wert = str(c.get(key) or "").strip()
        p = _aufloesen(wert)
        if key == "screenshot_ordner" and not p:
            from . import screenshots
            p = screenshots.screenshot_ordner()
        out.append({"key": key, "name": name, "info": info, "leer": leer or "", "wert": wert,
                    "pfad": str(p or ""), "vorhanden": bool(p and p.is_dir()),
                    "icloud": "Mobile Documents" in str(p or ""), "standard": str(std.get(key) or "")})
    d = config.data_dir()
    out.append({"key": "datenordner", "name": "Datenordner der App", "fest": True, "wert": _kurz(d), "pfad": str(d), "vorhanden": d.is_dir(),
                "info": "Datenbank, Einstellungen und Sicherungen. Lässt sich hier nicht ändern."})
    return {"orte": out, "mac": sys.platform == "darwin"}


def setzen(key: str, wert: str) -> dict:
    if key not in _KEYS:
        raise Fehler("Unbekannter Ablageort.")
    leer = next(o[3] for o in ORTE if o[0] == key)
    s = str(wert or "").strip()
    if not s:   # leer: Zusatzablage aus bzw. zurück zur Voreinstellung (die App legt sie bei Bedarf an wie bisher)
        config.save({key: "" if leer else str(config.load_defaults().get(key) or "")})
        return liste()
    if s:
        p = Path(s).expanduser()
        if not p.is_absolute():
            raise Fehler("Bitte den vollständigen Pfad angeben, z. B. ~/Documents/Belege – oder „Ordner wählen …“ benutzen.")
        if not p.is_dir():
            if p.exists():
                raise Fehler(f"„{p}“ ist kein Ordner.")
            if not p.parent.is_dir():
                raise Fehler(f"Der Ordner „{p.parent}“ existiert nicht.")
            p.mkdir()
        s = _kurz(p)
    config.save({key: s})
    return liste()


def waehlen(key: str) -> dict:
    """Finder-Dialog „Ordner wählen“ (macOS). Abbrechen ändert nichts."""
    if key not in _KEYS:
        raise Fehler("Unbekannter Ablageort.")
    if sys.platform != "darwin":
        raise Fehler("Der Finder-Dialog geht nur auf dem Mac – bitte den Pfad eintragen.")
    name = next(o[1] for o in ORTE if o[0] == key)
    start = _aufloesen(config.load().get(key) or "")
    while start and not start.is_dir() and start != start.parent:
        start = start.parent
    ort = f' default location (POSIX file "{_as(str(start))}")' if start and start.is_dir() else ""
    skript = f'activate\nset f to choose folder with prompt "{_as(name)} wählen"{ort}\nPOSIX path of f'
    try:
        r = subprocess.run(["osascript", "-e", skript], capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise Fehler("Der Dialog wurde nicht beantwortet.")
    if r.returncode != 0:
        if "-128" in r.stderr:   # abgebrochen
            return {**liste(), "abgebrochen": True}
        raise Fehler("Finder-Dialog ging nicht: " + (r.stderr.strip() or "unbekannter Fehler"))
    return setzen(key, r.stdout.strip().rstrip("/") or "/")


def _as(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def im_finder(key: str) -> dict:
    eintrag = next((o for o in liste()["orte"] if o["key"] == key), None)
    if not eintrag or not eintrag["pfad"]:
        raise Fehler("Für diesen Ablageort ist kein Ordner eingestellt.")
    p = Path(eintrag["pfad"])
    if not p.is_dir():
        raise Fehler(f"Der Ordner „{p}“ ist nicht erreichbar.")
    return {"ergebnis": audits.open_path(p)}
