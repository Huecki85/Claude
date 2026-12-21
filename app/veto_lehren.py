"""Lehren aus dem Veto-Prozess (Ben, 21.12.2026): „Ich möchte, dass du aus den Fehlern lernst für die Zukunft.“

Jeder Veto-Punkt, den Ben als „korrigiert“ abhakt, war ein echter Fehler. Daraus entsteht eine allgemeingültige Regel
(ohne Kundennamen, Orte, Personen, Daten), gespeichert für alle Audits in der Einstellung „veto_lehren“:
  {id, regel, bereich, kennung, ziel, aktiv, anzahl, quellen: [{audit, organisation, datum, punkt}], erstellt, von_hand}
Gleiche Lehren (ähnlicher Text im selben Bereich) werden nicht doppelt angelegt, sondern gezählt.

Wirkung in allen offenen und neuen Audits:
- Jede KI-Anfrage bekommt die aktiven Lehren mit (ki.system → ki.lehren_text): Formulierungen, Feststellungen,
  Validieren, Zusammenfassungen … vermeiden die Fehler von vornherein.
- Im passenden Dokumentreiter bzw. Arbeitsblatt steht oben „Hinweise aus früheren Veto-Prüfungen“ als Checkliste.
Ben sieht und bearbeitet die Lehren im Reiter „Veto-Prozess“ (Text, Bereich, aktiv/aus, löschen, eigene anlegen).
"""
from __future__ import annotations

import difflib
import os
import re
import threading
import uuid
from pathlib import Path

from . import audits, config, db, ki

SCHLUESSEL = "veto_lehren"
Z_LEHRE = "veto_lehre"
LEHRE_STANDARD = (
    "Ein Veto-Prüfer der Zertifizierungsstelle hat in einer Auditdokumentation den folgenden Fehler beanstandet, und der "
    "Auditor hat ihn korrigiert. Formuliere daraus eine kurze, allgemeingültige Regel für künftige Auditdokumentationen "
    "(ein Satz, als Anweisung, z. B. „Im Auditbericht den Geltungsbereich wortgleich zum Zertifikat angeben.“): ohne "
    "Namen von Organisationen, Personen, Orten, ohne Daten und Nummern des einzelnen Audits. bereich: das betroffene "
    "Dokument bzw. Arbeitsblatt allgemein benannt (z. B. Auditbericht, Auditplan, Teilnehmerliste, Feststellungen, "
    "Zertifikatsbestellung, NK-Formular, Stammdaten), leer, wenn allgemein.")
SCHEMA = ki._obj({"regel": ki._S, "bereich": ki._S})
_lock = threading.Lock()


def alle() -> list[dict]:
    return [dict(x) for x in (config.load().get(SCHLUESSEL) or []) if isinstance(x, dict) and x.get("regel")]


def _speichern(liste: list[dict]) -> None:
    config.save({SCHLUESSEL: liste})


def _norm(t) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^0-9a-zäöüß ]+", " ", str(t or "").lower())).strip()


_KENNUNG = re.compile(r"\b(A\d{2}F\s?\d{3}|A50\d?-?F-?\d{3}|CF\s?\d{2,3}|S\d_F\d{3}|ISMS_F\d{3})", re.I)


def _kennung(t: str) -> str:
    m = _KENNUNG.search(str(t or ""))
    return re.sub(r"\s", "", m.group(1)).upper() if m else ""


def _ohne_namen(text: str, a: dict) -> str:
    """Kundenspezifisches aus dem Text (Fallback ohne KI)."""
    sd = a.get("stammdaten") or {}
    t = str(text or "")
    for k, ersatz in (("Organisation", "die Organisation"), ("Ort", "der Ort"), ("Auditleiter", "der Auditleiter")):
        w = str(sd.get(k) or "").strip()
        if len(w) >= 3:
            t = re.sub(re.escape(w), ersatz, t, flags=re.I)
    t = re.sub(r"\b\d{1,2}\.\d{1,2}\.(\d{2,4})?", "<Datum>", t)
    return re.sub(r"\s+", " ", t).strip()


def formulieren(p: dict, a: dict) -> dict:
    """{regel, bereich, modus} aus einem korrigierten Veto-Punkt."""
    ort = Path(p.get("dokument_datei") or "").stem or p.get("dokument") or p.get("ziel_label") or ""
    ort = re.sub(r"^\s*" + _KENNUNG.pattern + r"\s*[-–]?\s*", "", ort, flags=re.I).strip() if ort else ""
    st = ki.status(Z_LEHRE)
    if st.get("bereit"):
        prompt = (f"Beanstandung: {p.get('beanstandung', '')}\n"
                  + (f"Korrektur: {p.get('korrektur')}\n" if p.get("korrektur") else "")
                  + (f"Betroffene Stelle: {p.get('stelle')}\n" if p.get("stelle") else "")
                  + (f"Betroffenes Dokument: {ort}\n" if ort else "")
                  + f"Organisation (nicht in die Regel übernehmen): {(a.get('stammdaten') or {}).get('Organisation', '')}\n\n"
                  + "Aufgabe: " + (ki.prompt(Z_LEHRE) or LEHRE_STANDARD))
        try:
            r = ki.frage(ki.system(mit_lehren=False), prompt, Z_LEHRE, SCHEMA) or {}
            regel = re.sub(r"\s+", " ", str(r.get("regel") or "")).strip()
            if regel:
                return {"regel": _ohne_namen(regel, a), "bereich": str(r.get("bereich") or ort).strip()[:80],
                        "modus": st.get("anbieter") or "ki"}
        except ki.KiFehler:
            pass
    text = p.get("beanstandung", "")
    if p.get("korrektur"):
        text += f" (Korrektur: {p['korrektur']})"
    return {"regel": "Vermeiden: " + _ohne_namen(text, a), "bereich": ort[:80], "modus": "ohne KI"}


def _aehnlich(x: str, y: str) -> float:
    return difflib.SequenceMatcher(None, _norm(x), _norm(y)).ratio()


def aus_punkt(audit_id: str, pid: int) -> dict | None:
    """Lehre aus einem als korrigiert abgehakten Veto-Punkt anlegen bzw. eine gleiche hochzählen."""
    from . import eigennotizen, veto
    p = veto._eintrag(audit_id, pid, veto.K_PUNKT)
    if p.get("status") != "korrigiert" or p.get("lehre_id"):
        return None
    a = audits.get_audit(audit_id)
    pa = veto._punkt_aus(p, veto._doknamen(audit_id))
    neu = formulieren(pa, a)
    quelle = {"audit": audit_id, "organisation": (a.get("stammdaten") or {}).get("Organisation", ""), "datum": db.now()[:10],
              "punkt": pid, "text": str(p.get("beanstandung") or "")[:300]}
    with _lock:
        liste = alle()
        treffer = None
        for x in liste:
            gleich_bereich = _norm(x.get("bereich")) == _norm(neu["bereich"]) or not x.get("bereich") or not neu["bereich"]
            if gleich_bereich and _aehnlich(x["regel"], neu["regel"]) >= 0.72:
                treffer = x
                break
        if treffer:
            treffer["anzahl"] = int(treffer.get("anzahl") or 1) + 1
            treffer.setdefault("quellen", []).append(quelle)
            lehre = treffer
        else:
            lehre = {"id": uuid.uuid4().hex[:10], "regel": neu["regel"], "bereich": neu["bereich"],
                     "kennung": _kennung(pa.get("dokument_datei") or pa.get("dokument")), "ziel": p.get("ziel") or "",
                     "aktiv": True, "anzahl": 1, "quellen": [quelle], "erstellt": db.now(), "modus": neu["modus"]}
            liste.append(lehre)
        _speichern(liste)
    p = veto._eintrag(audit_id, pid, veto.K_PUNKT)
    p["lehre_id"] = lehre["id"]
    eigennotizen._speichern(audit_id, pid, veto._ohne_id(p))
    return lehre


def punkt_wieder_offen(audit_id: str, pid: int, lehre_id: str) -> None:
    """Punkt doch nicht korrigiert: seine Quelle aus der Lehre nehmen; eine Lehre ohne Quelle (und nicht von Ben
    bearbeitet) verschwindet."""
    with _lock:
        liste = alle()
        for x in liste:
            if x.get("id") != lehre_id:
                continue
            x["quellen"] = [q for q in x.get("quellen") or [] if not (q.get("audit") == audit_id and q.get("punkt") == pid)]
            x["anzahl"] = max(len(x["quellen"]), 0)
            if not x["quellen"] and not x.get("von_hand"):
                liste.remove(x)
            break
        _speichern(liste)


def nach_status(audit_id: str, pid: int, status: str, vorher: dict) -> None:
    """Hook aus veto.punkt_aendern: korrigiert → Lehre (im Hintergrund, die KI kann dauern); zurück → Lehre zurücknehmen."""
    from . import eigennotizen, veto
    if status == "korrigiert" and not vorher.get("lehre_id"):
        if os.environ.get("AUDITMANAGER_KEIN_FS_HINTERGRUND"):
            aus_punkt(audit_id, pid)   # Tests: sofort
            return

        def lauf():
            try:
                aus_punkt(audit_id, pid)
            except Exception:
                pass
        threading.Thread(target=lauf, daemon=True).start()
    elif status != "korrigiert" and vorher.get("lehre_id"):
        punkt_wieder_offen(audit_id, pid, vorher["lehre_id"])
        p = veto._eintrag(audit_id, pid, veto.K_PUNKT)
        p.pop("lehre_id", None)
        eigennotizen._speichern(audit_id, pid, veto._ohne_id(p))


# ------------------------------------------------------------------ Bearbeiten (Reiter Veto-Prozess)

def neu(body: dict) -> dict:
    regel = re.sub(r"\s+", " ", str(body.get("regel") or "")).strip()
    if not regel:
        raise audits.Fehler("Bitte die Lehre (Regel) eintragen.")
    with _lock:
        liste = alle()
        x = {"id": uuid.uuid4().hex[:10], "regel": regel[:600], "bereich": str(body.get("bereich") or "").strip()[:80],
             "kennung": _kennung(body.get("bereich")), "ziel": str(body.get("ziel") or ""), "aktiv": True, "anzahl": 0,
             "quellen": [], "erstellt": db.now(), "von_hand": True, "modus": "von Hand"}
        liste.append(x)
        _speichern(liste)
    return x


def aendern(lid: str, body: dict) -> dict:
    with _lock:
        liste = alle()
        x = next((y for y in liste if y.get("id") == lid), None)
        if not x:
            raise audits.Fehler("Lehre nicht gefunden.", 404)
        if "regel" in body:
            r = re.sub(r"\s+", " ", str(body.get("regel") or "")).strip()
            if not r:
                raise audits.Fehler("Die Lehre darf nicht leer sein – zum Entfernen 🗑 nutzen.")
            x["regel"] = r[:600]
            x["von_hand"] = True
        if "bereich" in body:
            x["bereich"] = str(body.get("bereich") or "").strip()[:80]
            x["kennung"] = _kennung(x["bereich"]) or x.get("kennung", "")
            x["von_hand"] = True
        if "aktiv" in body:
            x["aktiv"] = bool(body.get("aktiv"))
        _speichern(liste)
    return x


def loeschen(lid: str) -> dict:
    with _lock:
        liste = [x for x in alle() if x.get("id") != lid]
        _speichern(liste)
    return {"ok": True}


# ------------------------------------------------------------------ Anwenden

def _woerter(t) -> set[str]:
    from . import veto
    return veto._wortliste(t)


def fuer_dokument(rel_path: str) -> list[dict]:
    """Aktive Lehren, die zu einem Dokument passen (Kennung wie A00F207 oder Wörter des Bereichs im Dateinamen)."""
    name = Path(str(rel_path or "")).stem
    kn = _kennung(name)
    wn = _woerter(re.sub(_KENNUNG, " ", name))
    out = []
    for x in alle():
        if not x.get("aktiv", True):
            continue
        if (x.get("kennung") and kn and x["kennung"] == kn) or (x.get("bereich") and _woerter(x["bereich"]) & wn):
            out.append(x)
    out.sort(key=lambda x: -int(x.get("anzahl") or 0))
    return out


def fuer_ziel(ziel: str) -> list[dict]:
    """Aktive Lehren zu einem Arbeitsblatt (Ziel des ursprünglichen Punkts oder Bereich = Name des Arbeitsblatts)."""
    from . import veto
    label = veto.ZIEL_LABEL.get(ziel, "")
    out = [x for x in alle() if x.get("aktiv", True)
           and (x.get("ziel") == ziel or (label and _norm(x.get("bereich")) == _norm(label)))]
    out.sort(key=lambda x: -int(x.get("anzahl") or 0))
    return out
