"""Zweisprachige Dokumente (Ben, 15.12.2026).

Haken „Dokumente zweisprachig (Deutsch/Englisch)“ in den Stammdaten (Feld Zweisprachig): In den Dokumenten aus
config zweisprachig_dokumente (Auditbericht, NK-Dokumente, Zertifikatsbestellung) stehen eingefügte Texte
(Feststellungen, Zusammenfassung, Unternehmensprofil …) als zwei Absätze: zuerst Deutsch, dann eine Leerzeile, dann
die englische Übersetzung.

- Übersetzungen liegen in einem Zwischenspeicher (Datenordner/uebersetzungen.json, deutscher Text → englischer Text).
- Fehlt eine Übersetzung, steht zunächst nur der deutsche Text im Dokument; der Text wird vorgemerkt und im
  Hintergrund übersetzt (KI-Einsatzfall „uebersetzen“). Danach werden die Dokumente neu synchronisiert.
- In der App wird immer nur der deutsche Teil bearbeitet; `deutsch()` erkennt den englischen Teil anhand des
  Zwischenspeichers und schneidet ihn ab.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

from . import config

_lock = threading.RLock()
_offen: dict[str, set] = {}       # audit_id -> deutsche Texte ohne Übersetzung
_laeuft: set = set()
_zuletzt: dict[str, tuple] = {}   # audit_id -> (Haken, Stand des Zwischenspeichers) beim letzten Nachziehen
_fehler: dict[str, tuple] = {}   # audit_id -> (Zeitpunkt, Zustand) des letzten Fehlschlags
_cache: dict | None = None
_cache_mtime = None
BATCH_ZEICHEN = 6000


def _datei() -> Path:
    return config.data_dir() / "uebersetzungen.json"


def _laden() -> dict:
    global _cache, _cache_mtime
    with _lock:
        p = _datei()
        m = p.stat().st_mtime if p.exists() else None
        if _cache is None or m != _cache_mtime:
            try:
                _cache = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
            except Exception:
                _cache = {}
            _cache_mtime = m
        return _cache


def _speichern(neu: dict) -> None:
    with _lock:
        c = dict(_laden())
        c.update(neu)
        p = _datei()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
        _laden()


def _schluessel(de: str) -> str:
    return "\n".join(z.rstrip() for z in str(de or "").replace("\r\n", "\n").strip().split("\n"))


def englisch(de: str) -> str | None:
    return _laden().get(_schluessel(de))


def stand() -> str:
    """Für den Synchronisierungs-Stempel: ändert sich, sobald neue Übersetzungen da sind."""
    return str(len(_laden()))


def aktiv(sd: dict | None) -> bool:
    v = (sd or {}).get("Zweisprachig")
    return v is True or str(v).strip().lower() in ("true", "1", "ja", "x")


def dokument_passt(rel_path: str | None) -> bool:
    if rel_path is None:
        return True
    name = Path(str(rel_path)).name.lower()
    muster = config.load().get("zweisprachig_dokumente") or []
    return any(str(m).lower() in name for m in muster if str(m).strip())


def vormerken(audit_id: str, de: str) -> None:
    k = _schluessel(de)
    if k and englisch(k) is None:
        with _lock:
            _offen.setdefault(audit_id, set()).add(k)


def text(audit_id: str, sd: dict | None, de: str, rel_path: str | None = None) -> str:
    """Text für ein Dokument: „Deutsch\\n\\nEnglisch“, wenn der Haken gesetzt ist und die Übersetzung vorliegt."""
    de = str(de or "")
    if not de.strip() or not aktiv(sd) or not dokument_passt(rel_path):
        return de
    en = englisch(de)
    if en is None:
        vormerken(audit_id, de)
        return de
    return de.rstrip() + "\n\n" + en


def nur_englisch(audit_id: str, sd: dict | None, de: str) -> str:
    """Nur die Übersetzung (z. B. Geltungsbereich Englisch in der Zertifikatsbestellung); leer, solange sie fehlt."""
    de = str(de or "")
    if not de.strip() or not aktiv(sd):
        return ""
    en = englisch(de)
    if en is None:
        vormerken(audit_id, de)
        return ""
    return en


def deutsch(t: str) -> str:
    """Deutschen Teil eines zweisprachigen Dokumenttexts zurückgeben (sonst den Text unverändert)."""
    t = str(t or "")
    if "\n\n" not in t:
        return t
    c = _laden()
    if not c:
        return t
    i = t.find("\n\n")
    while i >= 0:
        vor, nach = t[:i], t[i:].strip("\n")
        en = c.get(_schluessel(vor))
        if en is not None and _schluessel(en) == _schluessel(nach):
            return vor.rstrip()
        i = t.find("\n\n", i + 1)
    return t


# ------------------------------------------------------------------ Hintergrund

def offen(audit_id: str) -> list[str]:
    with _lock:
        return sorted(k for k in _offen.get(audit_id, set()) if englisch(k) is None)


def uebersetzen_jetzt(audit_id: str) -> int:
    """Vorgemerkte Texte übersetzen (blockierend). Rückgabe: Anzahl neuer Übersetzungen."""
    from . import ki
    texte = offen(audit_id)
    if not texte:
        return 0
    st = ki.status("uebersetzen")
    if not st["bereit"]:
        raise RuntimeError("Übersetzung nicht möglich – " + str(st.get("text") or "KI nicht bereit") +
                           " (Prompts-Seite → „Zweisprachige Dokumente“: KI wählen).")
    neu, n = {}, 0
    pakete, akt, groesse = [], [], 0
    for t in texte:
        if akt and groesse + len(t) > BATCH_ZEICHEN:
            pakete.append(akt)
            akt, groesse = [], 0
        akt.append(t)
        groesse += len(t)
    if akt:
        pakete.append(akt)
    from . import fortschritt
    for j, paket in enumerate(pakete):
        fortschritt.melden(f"Übersetze Texte ({j + 1} von {len(pakete)})", j, len(pakete))
        r = ki.uebersetzen(paket)
        for i, en in r.items():
            neu[paket[i]] = en
            n += 1
        if neu:
            _speichern(neu)
            neu = {}
    with _lock:
        rest = {k for k in _offen.get(audit_id, set()) if englisch(k) is None}
        _offen[audit_id] = rest
    return n


def anstossen(audit_id: str, sd: dict | None = None) -> None:
    """Nach einer Synchronisierung: fehlende Übersetzungen im Hintergrund holen, dann Dokumente nachziehen."""
    if sd is None:
        from . import audits
        sd = audits.get_audit(audit_id)["stammdaten"]
    zustand = (aktiv(sd), stand())
    noetig = (aktiv(sd) and offen(audit_id)) or _zuletzt.get(audit_id) != zustand
    if not noetig:
        return
    f = _fehler.get(audit_id)
    if f and f[1] == zustand and time.time() - f[0] < 600:
        return   # zuletzt fehlgeschlagen (z. B. KI nicht erreichbar): nicht bei jedem Abgleich erneut versuchen
    with _lock:
        if audit_id in _laeuft:
            return
        _laeuft.add(audit_id)

    def lauf():
        try:
            from . import audits, fortschritt

            def arbeit():
                n = 0
                if aktiv(sd):
                    zf_nachziehen(audit_id)          # merkt die Freitextstellen zum Übersetzen vor
                    fortschritt.melden("Texte werden übersetzt", 0, 1)
                    n = uebersetzen_jetzt(audit_id)
                geaendert = zf_nachziehen(audit_id)
                if n:
                    audits.sync_all(audit_id)
                _zuletzt[audit_id] = (aktiv(audits.get_audit(audit_id)["stammdaten"]), stand())
                if n or geaendert:
                    print(f"Zweisprachig: {n} Text(e) übersetzt, Freitextstellen angepasst in {len(geaendert)} Dokument(en).")
            if aktiv(sd):
                fortschritt.als_job("Zweisprachige Texte übersetzen", audit_id, f"#/audit/{audit_id}", f"uebersetzen-{audit_id}", arbeit)
            else:
                arbeit()
        except Exception as e:
            _fehler[audit_id] = (time.time(), zustand)
            print(f"Zweisprachige Texte nicht aktualisiert: {e}")
        finally:
            with _lock:
                _laeuft.discard(audit_id)

    t = threading.Thread(target=lauf, daemon=True)
    t.start()


def _gleich(x: str, y: str) -> bool:
    return " ".join(str(x).split()) == " ".join(str(y).split())


def zf_nachziehen(audit_id: str) -> list[str]:
    """Freitextstellen (Zusammenfassung, Unternehmensprofil) an den Haken anpassen: Englisch ergänzen bzw. entfernen.
    Nur Stellen, deren deutscher Text der App bekannt ist; in Word geöffnete Dateien bleiben unberührt."""
    from . import audits, wordsync
    from . import zusammenfassung as zf
    geaendert = []
    try:
        a, folder, docs = zf._dokumente(audit_id)
    except Exception:
        return geaendert
    sd = a["stammdaten"]
    for d in docs:
        if not dokument_passt(d["rel_path"]):
            continue
        p = folder / d["rel_path"]
        try:
            with audits.audit_lock(audit_id):
                if wordsync.lock_file(p):
                    continue
                mtime = p.stat().st_mtime
                wd = wordsync.WordDoc(p)
                todo = []
                ew = zf.entwuerfe(audit_id)
                for b in zf.bereiche(wd.doc):
                    if b["komplex"] or b["leer"]:
                        continue
                    e = ew.get(zf._entwurf_schluessel(d["id"], b["nr"])) or {}
                    if b["text"] == b["roh"] and _gleich(str(e.get("text") or ""), b["text"]) is False:
                        continue   # weder erkannt zweisprachig noch der von der App geschriebene Text: Bens Fassung bleibt
                    ziel = text(audit_id, sd, b["text"], d["rel_path"])
                    if ziel.strip() != b["roh"].strip():
                        todo.append((b["nr"], ziel))
                if not todo:
                    continue
                for nr, ziel in todo:
                    zf.schreiben_in(wd.doc, nr, ziel.strip())
                wordsync.backup_file(p, folder / audits.MANAGED_DIR / "sicherungen", d["rel_path"])
                wd.save(expected_mtime=mtime)
                geaendert.append(d["rel_path"])
        except Exception as e:
            print(f"Zweisprachig: {d['rel_path']} nicht angepasst: {e}")
    return geaendert
