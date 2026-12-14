"""Screenshots im Auditordner (Ben, 14.12.2026).

1. Jeder Screenshot, der in „Meine Notizen“ abgelegt wird (Ziehen, Klicken, ⌘V), bekommt eine Kopie im
   Auditordner unter „Screenshots/“ (Ordner wird bei Bedarf angelegt). Dateiname: „JJJJ_MM_TT_<Name>.<ext>“,
   Name = Thema des Screenshots, sonst Thema der Session, sonst „Screenshot HH.MM“. Ändert sich das Thema,
   wird die Kopie umbenannt; beim Löschen wandert sie nach .auditmanager/entfernt/ (nichts wird still gelöscht).
2. Screenshots, die mit macOS (⌘⇧3/4/5) als Datei gespeichert werden, übernimmt die App automatisch in das
   gerade geöffnete Audit (Browser meldet das offene Audit alle 30 s). Das Original bleibt unverändert liegen.
   Abschaltbar über config screenshots_uebernehmen; Ordner über screenshot_ordner (leer = macOS-Einstellung).
"""
from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import audits, config, db

UNTERORDNER = "Screenshots"
BILD = (".png", ".jpg", ".jpeg", ".heic", ".gif", ".webp", ".tiff")
MUSTER = re.compile(r"^(bildschirmfoto|screenshot|bildschirmaufnahme|screen shot|capture d.écran|schermafbeelding)", re.I)
AKTIV_SEKUNDEN = 180

_lock = threading.Lock()
_aktiv: dict = {}          # {"audit": aid, "session": sid, "zeit": ts}
_gesehen: dict = {}        # Pfad -> (mtime, size) bzw. "fertig"
_start = time.time()
_neu_gemeldet: dict = {}   # aid -> Anzahl übernommener Screenshots seit letzter Meldung


# ------------------------------------------------------------------ Kopie im Auditordner

def _name(d: dict, sessions: dict) -> str:
    n = (d.get("thema") or "").strip()
    if not n:
        n = (sessions.get(d.get("session") or "") or "").strip()
    if not n:
        z = str(d.get("abgelegt") or "")[11:16].replace(":", ".")
        n = f"Screenshot {z}".strip()
    return audits.safe_name(n, 80)


def dateiname(d: dict, sessions: dict) -> str:
    try:
        tag = datetime.fromisoformat(str(d.get("abgelegt"))[:19])
    except ValueError:
        tag = datetime.now()
    return f"{tag:%Y_%m_%d}_{_name(d, sessions)}{Path(d.get('datei') or d.get('name') or '.png').suffix.lower()}"


def _frei(ordner: Path, name: str, ausser: Path | None = None) -> Path:
    p = ordner / name
    i = 2
    while p.exists() and (ausser is None or p != ausser):
        p = ordner / f"{Path(name).stem} ({i}){Path(name).suffix}"
        i += 1
    return p


def abgleichen(audit_id: str) -> dict:
    """Kopien im Auditordner anlegen bzw. nach Themenänderung umbenennen. Gibt Anzahl neu/umbenannt zurück."""
    from . import eigennotizen
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if not folder or not folder.is_dir():
        return {"neu": 0, "umbenannt": 0, "ordner": None}
    ziel = folder / UNTERORDNER
    try:
        ss = {s["id"]: s.get("thema") or "" for s in eigennotizen.sessions(audit_id, a["stammdaten"])}
    except Exception:
        ss = {}
    neu = umb = 0
    for d in eigennotizen._items(audit_id, "eigendatei"):
        if d.get("art") != "screenshot":
            continue
        quelle = eigennotizen.ordner(audit_id) / d["datei"]
        soll = dateiname(d, ss)
        if not d.get("auditkopie"):
            if not quelle.is_file():
                continue
            ziel.mkdir(exist_ok=True)
            p = _frei(ziel, soll)
            with open(p, "xb") as fh:
                fh.write(quelle.read_bytes())
            d["auditkopie"] = p.relative_to(folder).as_posix()
            neu += 1
        else:
            ist = folder / d["auditkopie"]
            if not ist.is_file() or ist.name == soll or not audits.inside(folder, ist):
                continue  # vom Benutzer verschoben/gelöscht oder schon richtig benannt: nicht anfassen
            if re.fullmatch(re.escape(Path(soll).stem) + r" \(\d+\)", ist.stem):
                continue
            p = _frei(ist.parent, soll, ausser=ist)
            ist.rename(p)
            d["auditkopie"] = p.relative_to(folder).as_posix()
            umb += 1
        eigennotizen._speichern(audit_id, d["_id"], eigennotizen._ohne_id(d))
    return {"neu": neu, "umbenannt": umb, "ordner": str(ziel)}


def kopie_entfernen(audit_id: str, d: dict) -> str | None:
    """Kopie im Auditordner nach .auditmanager/entfernt/<Zeitpunkt>/ verschieben (wiederherstellbar)."""
    if not d.get("auditkopie"):
        return None
    folder = audits.audit_folder(audits.get_audit(audit_id))
    if not folder:
        return None
    p = folder / d["auditkopie"]
    if not p.is_file() or not audits.inside(folder, p):
        return None
    ziel = audits._entfernen_ziel(folder)
    ziel.mkdir(parents=True, exist_ok=True)
    nach = _frei(ziel, p.name)
    shutil.move(str(p), str(nach))
    return nach.relative_to(folder).as_posix()


# ------------------------------------------------------------------ macOS-Screenshots übernehmen

def aktiv_melden(audit_id: str, session: str = "") -> dict:
    audits.get_audit(audit_id)
    with _lock:
        _aktiv.update({"audit": audit_id, "session": session or "", "zeit": time.time()})
        n = _neu_gemeldet.pop(audit_id, 0)
    c = config.load()
    return {"uebernommen": n, "aktiv": bool(c.get("screenshots_uebernehmen", True)), "ordner": str(screenshot_ordner() or "")}


def screenshot_ordner() -> Path | None:
    c = config.load()
    eigen = str(c.get("screenshot_ordner") or "").strip()
    if eigen:
        p = Path(os.path.expanduser(eigen))
        return p if p.is_dir() else None
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["defaults", "read", "com.apple.screencapture", "location"],
                               capture_output=True, text=True, timeout=5)
            p = Path(os.path.expanduser(r.stdout.strip())) if r.returncode == 0 and r.stdout.strip() else None
            if p and p.is_dir():
                return p
        except Exception:
            pass
        p = Path.home() / "Desktop"
        return p if p.is_dir() else None
    return None


def _laufende_session(audit_id: str) -> str:
    """Session, die laut Auditplan gerade läuft (heute, Uhrzeit innerhalb von–bis)."""
    from . import eigennotizen, wordsync
    try:
        a = audits.get_audit(audit_id)
        jetzt = datetime.now()
        for s in eigennotizen.sessions(audit_id, a["stammdaten"])[1:]:
            t = wordsync.parse_date(str(s.get("datum") or ""))
            m = re.match(r"(\d{1,2})[:.](\d{2})\s*[–-]\s*(\d{1,2})[:.](\d{2})", s.get("zeit") or "")
            if not t or not m or (t.date() if hasattr(t, "hour") else t) != jetzt.date():
                continue
            von = jetzt.replace(hour=int(m[1]), minute=int(m[2]), second=0)
            bis = jetzt.replace(hour=int(m[3]), minute=int(m[4]), second=59)
            if von <= jetzt <= bis:
                return s["id"]
    except Exception:
        pass
    return ""


def pruefen(ordner: Path | None = None, jetzt: float | None = None) -> list[int]:
    """Einmal nach neuen Screenshot-Dateien sehen und sie dem aktiven Audit hinzufügen."""
    from . import eigennotizen
    jetzt = jetzt or time.time()
    with _lock:
        akt = dict(_aktiv)
    if not akt.get("audit") or jetzt - akt.get("zeit", 0) > AKTIV_SEKUNDEN:
        return []
    if not config.load().get("screenshots_uebernehmen", True):
        return []
    ordner = ordner or screenshot_ordner()
    if not ordner:
        return []
    ids = []
    for p in sorted(ordner.iterdir()):
        try:
            if not p.is_file() or p.suffix.lower() not in BILD or not MUSTER.match(p.name) or p.name.startswith("."):
                continue
            st = p.stat()
        except OSError:
            continue
        key = str(p)
        if st.st_mtime < _start or _gesehen.get(key) == "fertig":
            continue
        stand = (st.st_mtime, st.st_size)
        if _gesehen.get(key) != stand or st.st_size == 0:
            _gesehen[key] = stand   # erst übernehmen, wenn die Datei zwischen zwei Durchläufen unverändert ist
            continue
        _gesehen[key] = "fertig"
        session = akt.get("session") or _laufende_session(akt["audit"])
        try:
            r = eigennotizen.dateien_ablegen(akt["audit"], "screenshot",
                                             [{"name": p.name, "daten": base64.b64encode(p.read_bytes()).decode(),
                                               "aufnahme": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds")}],
                                             session=session if session != eigennotizen.ALLGEMEIN else "", automatisch=True)
            ids += r["neu"]
            with db.tx() as con:
                db.log(con, akt["audit"], "Screenshot übernommen", p.name)
        except Exception as e:  # nie den Beobachter abbrechen
            print(f"Screenshot {p.name} nicht übernommen: {e}")
    if ids:
        with _lock:
            _neu_gemeldet[akt["audit"]] = _neu_gemeldet.get(akt["audit"], 0) + len(ids)
    return ids


def beobachter_starten(intervall: float = 2.0) -> None:
    def lauf():
        while True:
            try:
                pruefen()
            except Exception as e:
                print(f"Screenshot-Beobachter: {e}")
            time.sleep(intervall)
    threading.Thread(target=lauf, daemon=True, name="screenshots").start()


# ------------------------------------------------------------------ Screenshot direkt aus der App (wie ⌘⇧4)

_aufnahme = threading.Lock()


def _bild_aufnehmen(programm: str) -> bytes | None:
    """Bereichsauswahl wie ⌘⇧4 in einen Temp-Ordner; None bei Abbruch (Esc)."""
    import tempfile
    if not Path(programm).exists():
        raise audits.Fehler("Screenshots aufnehmen geht nur auf dem Mac (Programm screencapture fehlt).")
    if not _aufnahme.acquire(blocking=False):
        raise audits.Fehler("Es läuft bereits eine Aufnahme.", 409)
    try:
        with tempfile.TemporaryDirectory(prefix="auditmanager-sc-") as tmp:
            ziel = Path(tmp) / "aufnahme.png"
            try:
                subprocess.run([programm, "-i", "-x", "-t", "png", str(ziel)], timeout=300, capture_output=True)
            except subprocess.TimeoutExpired:
                raise audits.Fehler("Keine Auswahl innerhalb von 5 Minuten – Aufnahme abgebrochen.")
            if not ziel.is_file() or ziel.stat().st_size == 0:
                return None
            return ziel.read_bytes()
    finally:
        _aufnahme.release()


ABGEBROCHEN = ("Keine Aufnahme (abgebrochen). Falls nichts passiert ist: in den Systemeinstellungen → Datenschutz & "
               "Sicherheit → Bildschirmaufnahme dem Auditmanager erlauben.")


def aufnehmen(audit_id: str, session: str = "", programm: str = "/usr/sbin/screencapture") -> dict:
    """Bereichsauswahl wie ⌘⇧4 (macOS screencapture -i). Das Bild landet direkt im Audit („Meine Notizen“ und
    Auditordner/Screenshots), nicht auf dem Schreibtisch. Esc bricht ab. Ben, 14.12.2026."""
    from . import eigennotizen
    audits.get_audit(audit_id)
    jetzt = datetime.now()
    roh = _bild_aufnehmen(programm)
    if roh is None:
        return {"abgebrochen": True, "hinweis": ABGEBROCHEN}
    name = f"Screenshot {jetzt:%Y-%m-%d-%H-%M-%S}.png"
    ss = eigennotizen.sessions(audit_id, audits.get_audit(audit_id)["stammdaten"])
    gewaehlt = session if session and session != eigennotizen.ALLGEMEIN else ""
    if not gewaehlt:
        gewaehlt = eigennotizen._session_zur_zeit(jetzt, ss)
    r = eigennotizen.dateien_ablegen(audit_id, "screenshot", [{
        "name": name, "daten": base64.b64encode(roh).decode(), "aufnahme": jetzt.isoformat(timespec="seconds")}],
        session=gewaehlt, automatisch=not (session and session != eigennotizen.ALLGEMEIN))
    with db.tx() as con:
        db.log(con, audit_id, "Screenshot aufgenommen", name)
    return {"abgebrochen": False, "neu": r["neu"]}


# ------------------------------------------------------------------ Standorte aus der Kalkulation (Stammdatenblatt)

def _als_pdf(roh: bytes) -> bytes:
    from PIL import Image
    import io
    with Image.open(io.BytesIO(roh)) as im:
        im = im.convert("RGB")
        if max(im.size) < 2000:   # kleine Screenshots vergrößern – die Texterkennung liest dann sicherer
            f = 2000 / max(im.size)
            im = im.resize((int(im.width * f), int(im.height * f)))
        b = io.BytesIO()
        im.save(b, "PDF", resolution=144)
        return b.getvalue()


def _zahl(v) -> float | None:
    t = re.sub(r"[^\d,.\-]", "", str(v or ""))
    if not t:
        return None
    if "," in t or re.fullmatch(r"-?\d{1,3}(\.\d{3})+", t):   # deutsches Format: 1.200 = tausendzweihundert
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def _fmt(x: float) -> str:
    return (f"{x:.2f}".rstrip("0").rstrip(".") if x % 1 else str(int(x))).replace(".", ",")


def standorte_lesen(audit_id: str, daten: str = "", aufnehmen_: bool = False, programm: str = "/usr/sbin/screencapture") -> dict:
    """Screenshot der Kalkulation (aufgenommen oder abgelegt/eingefügt) → Vorschlag je Standort eine Zeile.
    Ben, 14.12.2026. Erst lokale Texterkennung; der Text (und, wenn keiner erkannt wurde, das Bild) geht an die KI
    des Einsatzfalls „standorte_auslesen“ (Prompts-Seite, Voreinstellung lokal). Die Liste wird erst nach Bens
    „Übernehmen“ gespeichert."""
    from . import fortschritt, ki, ocr
    from .standorte import ATTRS
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    if aufnehmen_:
        fortschritt.melden("Bereich auswählen (wie ⌘⇧4) …")
        roh = _bild_aufnehmen(programm)
        if roh is None:
            return {"abgebrochen": True, "hinweis": ABGEBROCHEN}
    else:
        try:
            roh = base64.b64decode((daten or "").split(",")[-1], validate=False)
        except Exception:
            roh = b""
        if not roh:
            raise audits.Fehler("Kein Bild übergeben.")
    if ki.wahl("standorte_auslesen") == "aus":
        raise audits.Fehler("Für „Standorte aus Screenshot lesen“ ist keine KI gewählt (Seite „Prompts“).")
    text = ""
    fortschritt.melden("Texterkennung …")
    try:
        text = ocr.text(ocr.erkennen(_als_pdf(roh), positionen=True)).strip()
    except Exception as e:
        print(f"Standorte: Texterkennung nicht möglich: {e}", file=sys.stderr)
    bild = None
    if len(text) < 20:
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as t:
            t.write(roh)
        try:
            bild = ki.bild_vorbereiten(t.name)
        finally:
            os.unlink(t.name)
    standards = [str(sd.get(f"Standard{i}") or "").strip() for i in range(1, 5)]
    aktiv = [(i, s_) for i, s_ in enumerate(standards, 1) if s_ and s_ != "---"]
    fortschritt.melden("KI liest die Standorte …")
    try:
        r = ki.standorte_auslesen(text, bild, [s_ for _, s_ in aktiv])
    except ki.KiFehler as e:
        raise audits.Fehler(str(e))
    tage = str(r.get("einheit") or "").strip().lower().startswith("tag")
    def std(v):
        x = _zahl(v)
        return "" if x is None else _fmt(x * 8 if tage else x)
    def norm(t):
        return re.sub(r"[^a-z0-9]", "", str(t).lower())
    out = []
    for e in r.get("standorte") or []:
        if not isinstance(e, dict):
            continue
        d = {k: "" for k in ATTRS if k != "zentrale"}
        for k in ("name", "strasse", "plz", "ort", "land"):
            d[k] = re.sub(r"\s+", " ", str(e.get(k) or "")).strip()
        if not (d["name"] or d["strasse"] or d["ort"]):
            continue
        p = _zahl(e.get("personen"))
        d["personen"] = "" if p is None else _fmt(p)
        d["dauer"] = std(e.get("dauer"))
        for z in e.get("zeiten") or []:
            n = norm(z.get("standard") if isinstance(z, dict) else "")
            for i, s_ in aktiv:
                if n and (n in norm(s_) or norm(s_) in n):
                    d[f"dauer{i}"] = std(z.get("wert"))
                    break
        d["zentrale"] = bool(e.get("zentrale"))
        d["land"] = d["land"] or str(sd.get("Land") or "")
        out.append(d)
    if not out:
        raise audits.Fehler("Im Screenshot wurden keine Standorte erkannt." + ("" if text else " (Kein Text erkannt.)"))
    with db.tx() as con:
        db.log(con, audit_id, "Standorte aus Screenshot gelesen", f"{len(out)} Standort(e)")
    return {"abgebrochen": False, "standorte": out, "einheit": "Tage → Stunden (× 8)" if tage else "Stunden"}
