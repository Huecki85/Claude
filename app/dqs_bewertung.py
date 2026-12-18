"""DQS-Audit: Reiter „Bewertung des Managementsystems und seiner Prozesse“ (Ben, 18.12.2026).

Ein Textfeld mit Fließtext, je Thema ein Absatz. Die Themen sind Bens Vorlagetexte („Auditergebnisse – Bewertung und
Information über normunspezifische Anforderungen ISO 27001:2022“): Allgemeine Begründungen, Allgemeine Bemerkungen,
Klimawandel, Schichtwechsel und die Kapitel 4.1–10.2. Es sind dieselben Texte wie die Textbausteine der
TNC-Auditzusammenfassung (config zf_bausteine, unter Einstellungen bearbeitbar); Bedingungen (über 8 h, IT-SiKat,
Remote, Multisite, Schicht) ebenso.

- Ändern sich Notizen, Transkript-Auswertungen oder Feststellungen, wird der Text nach kurzer Ruhezeit im Hintergrund
  neu erzeugt (wie die Auditzusammenfassung, gleiche Materialauswahl je Thema, app/zf_material.py).
- Findet sich zu einem Thema nichts Spezifisches, bleibt der Standardtext stehen; sonst individualisiert die KI den
  Standardtext mit Angaben aus dem Audit, ohne den inhaltlichen Kern zu ändern.
- Nichts still überschreiben: Absätze, die Ben selbst geändert hat, bleiben; eine neue automatische Fassung dazu wird
  als Vorschlag je Thema angeboten.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading

from . import audits, db, fortschritt

ZWECK = "dqs_bewertung"
KIND = "dqs_bewertung"
MODUS = "v1"
RUHEZEIT = 90

_timer: dict = {}
_laeuft: set = set()
_lock = threading.Lock()


class Fehler(audits.Fehler):
    pass


def ist_dqs(audit_id: str) -> bool:
    try:
        return audits.stelle_von(audit_id) == "DQS"
    except Exception:
        return False


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


# ------------------------------------------------------------------ Zustand (items kind dqs_bewertung, eines je Audit)

def zustand(audit_id: str) -> dict:
    r = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind=? ORDER BY id LIMIT 1",
                          (audit_id, KIND)).fetchone()
    return {**db.pj(r["data"], {}), "_id": r["id"]} if r else {}


def _speichern(audit_id: str, z: dict) -> None:
    d = {k: v for k, v in z.items() if not k.startswith("_")}
    with db.tx() as con:
        if z.get("_id"):
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind=?",
                        (db.j(d), db.now(), z["_id"], audit_id, KIND))
        else:
            cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                              (audit_id, KIND, db.j(d), 0, db.now(), db.now()))
            z["_id"] = cur.lastrowid


# ------------------------------------------------------------------ Themen

def punkte(audit_id: str, z: dict | None = None) -> list[dict]:
    from . import zf_wachsen
    return zf_wachsen._baustein_punkte(audit_id, z if z is not None else zustand(audit_id))


def _aktiv(pkt: list[dict]) -> list[dict]:
    return [p for p in pkt if p["gilt"] and not p.get("na_id")]


def absaetze(text: str) -> list[str]:
    return [a.strip() for a in re.split(r"\n\s*\n", str(text or "").strip()) if a.strip()]


def material_hash(audit_id: str, z: dict | None = None) -> str:
    from . import ki, zf_wachsen, zusammenfassung as zf
    z = z if z is not None else zustand(audit_id)
    a = audits.get_audit(audit_id)
    roh = "|".join([MODUS, zf._kontext(audit_id, a, mit_transkripten=True), ki.prompt(ZWECK), ki.wahl(ZWECK),
                    json.dumps(zf_wachsen.bausteine(), sort_keys=True, ensure_ascii=False),
                    json.dumps(zf_wachsen.bedingungen(audit_id), sort_keys=True),
                    ",".join(z.get("na_ids") or []), ",".join(z.get("erzwingen_ids") or [])])
    return hashlib.sha1(roh.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------------ Erzeugen

def _schreiben(audit_id: str, pkt: list[dict]) -> dict:
    """{nr: Absatz} – Standardtext, von der KI mit dem Material des Audits individualisiert (wie die Bausteine der
    Auditzusammenfassung; ohne KI oder ohne passendes Material bleibt der Standardtext)."""
    from . import zf_wachsen
    a = audits.get_audit(audit_id)
    r = zf_wachsen._bausteine_schreiben(audit_id, a, {"zweck": ZWECK}, pkt)
    return {int(x["nr"]): str(x["text"]).strip() for x in r.get("abschnitte") or []}


def zusammenfuehren(z: dict, pkt: list[dict], neu: dict) -> dict:
    """Neue automatische Absätze in den Text bringen, ohne Bens eigene Änderungen zu überschreiben.
    Ein Absatz gilt als „selbst geändert“, wenn er nicht mehr der zuletzt automatisch geschriebenen Fassung entspricht.
    -> {text, auto (nr->text), vorschlaege (nr->text), eigen (nr->text)}"""
    alt_auto = {int(k): v for k, v in (z.get("auto") or {}).items()}
    reihenfolge = [int(n) for n in z.get("reihenfolge") or []]
    jetzt = absaetze(z.get("text") or "")
    eigen = {int(k): v for k, v in (z.get("eigen") or {}).items()}
    vorschl = {int(k): v for k, v in (z.get("vorschlaege") or {}).items()}
    if reihenfolge and len(jetzt) == len(reihenfolge):
        for nr, t in zip(reihenfolge, jetzt):
            if _norm(t) != _norm(alt_auto.get(nr, "")):
                eigen[nr] = t
            else:
                eigen.pop(nr, None)
        frei = None
    elif not jetzt or _norm(z.get("text")) == _norm("\n\n".join(alt_auto.get(n, "") for n in reihenfolge)):
        frei = None
    else:
        frei = z.get("text") or ""   # Aufbau selbst geändert (Absätze zusammengelegt/ergänzt): Text bleibt ganz stehen
    texte = []
    for p in pkt:
        nr = p["nr"]
        if nr in eigen:
            if _norm(neu.get(nr, "")) and _norm(neu.get(nr, "")) != _norm(eigen[nr]) \
                    and _norm(neu.get(nr, "")) != _norm(alt_auto.get(nr, "")):
                vorschl[nr] = neu[nr]
            texte.append(eigen[nr])
        else:
            vorschl.pop(nr, None)
            texte.append(neu.get(nr) or p["vorgabe"])
    aktiv = {p["nr"] for p in pkt}
    vorschl = {k: v for k, v in vorschl.items() if k in aktiv}
    if frei is not None:
        # Ben hat den Aufbau geändert: nichts ersetzen, alle geänderten Themen als Vorschlag
        for p in pkt:
            nr = p["nr"]
            if _norm(neu.get(nr, "")) and _norm(neu.get(nr, "")) != _norm(alt_auto.get(nr, "")):
                vorschl[nr] = neu[nr]
        return {"text": frei, "auto": {**alt_auto, **{p["nr"]: neu.get(p["nr"]) or p["vorgabe"] for p in pkt}},
                "vorschlaege": vorschl, "eigen": eigen, "reihenfolge": [], "frei": True}
    return {"text": "\n\n".join(texte), "auto": {p["nr"]: neu.get(p["nr"]) or p["vorgabe"] for p in pkt},
            "vorschlaege": vorschl, "eigen": {k: v for k, v in eigen.items() if k in aktiv},
            "reihenfolge": [p["nr"] for p in pkt], "frei": False}


def aktualisieren(audit_id: str, erzwingen: bool = False) -> dict:
    if not ist_dqs(audit_id):
        return {}
    z = zustand(audit_id)
    h = material_hash(audit_id, z)
    if not erzwingen and z.get("material") == h:
        return {"unveraendert": True}
    pkt = _aktiv(punkte(audit_id, z))
    try:
        neu = _schreiben(audit_id, pkt) if pkt else {}
    except Exception as e:
        z.update({"fehler": str(e), "zeit_fehler": db.now(), "fehler_material": h})
        _speichern(audit_id, z)
        raise
    if pkt:
        # Standardtext für Themen ohne Antwort, Text nach Änderungen zusammenführen
        neu = {p["nr"]: neu.get(p["nr"]) or p["vorgabe"] for p in pkt}
    erg = zusammenfuehren(z, pkt, neu)
    z.update({k: {str(n): t for n, t in v.items()} if isinstance(v, dict) else v for k, v in erg.items()})
    z.update({"material": h, "zeit": db.now(), "fehler": "", "modus": MODUS})
    _speichern(audit_id, z)
    return {"geschrieben": True}


def anstossen(audit_id: str, sofort: bool = False) -> None:
    """Nach Änderungen an Notizen/Feststellungen: nach der Ruhezeit im Hintergrund Bewertung und ISO-27001-Checkliste
    aktualisieren (nur DQS-Audits)."""
    if not ist_dqs(audit_id):
        return

    def lauf():
        with _lock:
            if audit_id in _laeuft:
                return
            _laeuft.add(audit_id)
        try:
            def arbeit():
                fehler = []
                try:
                    aktualisieren(audit_id)
                except Exception as e:
                    fehler.append(f"Bewertung des Managementsystems: {e}")
                try:
                    from . import dqs_checkliste
                    dqs_checkliste.aktualisieren(audit_id)
                except Exception as e:
                    fehler.append(f"ISO-27001-Checkliste: {e}")
                if fehler:
                    raise RuntimeError("; ".join(fehler))
            if _noetig(audit_id):
                fortschritt.als_job("Bewertung des Managementsystems und ISO-27001-Checkliste aktualisieren", audit_id,
                                    f"#/audit/{audit_id}/msbewertung", f"msb-{audit_id}", arbeit)
        except Exception as e:
            print(f"DQS-Bewertung/Checkliste nicht aktualisiert: {e}")
        finally:
            with _lock:
                _laeuft.discard(audit_id)
    with _lock:
        alt = _timer.pop(audit_id, None)
        if alt:
            alt.cancel()
        t = threading.Timer(0.1 if sofort else RUHEZEIT, lauf)
        t.daemon = True
        _timer[audit_id] = t
    t.start()


def _noetig(audit_id: str) -> bool:
    try:
        if zustand(audit_id).get("material") != material_hash(audit_id):
            return True
        from . import dqs_checkliste
        return dqs_checkliste.noetig(audit_id)
    except Exception:
        return False


def laeuft(audit_id: str) -> bool:
    with _lock:
        return audit_id in _laeuft


# ------------------------------------------------------------------ Anzeige und Bearbeitung

def ansicht(audit_id: str) -> dict:
    from . import ki, zf_wachsen
    if not ist_dqs(audit_id):
        raise Fehler("Nur bei DQS-Audits.", 409)
    z = zustand(audit_id)
    pkt = punkte(audit_id, z)
    h = material_hash(audit_id, z)
    aktuell = z.get("material") == h
    if (not aktuell and z.get("fehler_material") != h and not laeuft(audit_id)) or not z.get("modus"):
        anstossen(audit_id, sofort=True)
    auto = {int(k): v for k, v in (z.get("auto") or {}).items()}
    eigen = {int(k) for k in (z.get("eigen") or {})}
    vorschl = {int(k): v for k, v in (z.get("vorschlaege") or {}).items()}
    themen = []
    for p in pkt:
        nr = p["nr"]
        if not p["gilt"]:
            status = "entfaellt"
        elif p.get("na_id"):
            status = "na"
        elif nr in eigen:
            status = "eigen"
        elif nr not in auto:
            status = "offen"
        elif zf_wachsen.nur_vorgabe(auto[nr], p["vorgabe"]):
            status = "standard"
        else:
            status = "individuell"
        themen.append({"nr": nr, "id": p["id"], "gruppe": p["gruppe"], "titel": p["ueberschrift"] or "",
                       "kurz": p["punkt"], "vorgabe": p["vorgabe"], "status": status, "grund": p["grund"],
                       "erzwungen": p.get("erzwungen", False), "vorschlag": vorschl.get(nr, "")})
    s = ki.status(ZWECK)
    return {"text": z.get("text") or "", "themen": themen, "aktuell": aktuell, "laeuft": laeuft(audit_id),
            "zeit": z.get("zeit") or "", "fehler": z.get("fehler") or "", "frei": bool(z.get("frei")),
            "ki": {"wahl": ki.wahl(ZWECK), "bereit": bool(s.get("bereit")), "modell": s.get("modell") or ""}}


def text_speichern(audit_id: str, text: str) -> dict:
    if not ist_dqs(audit_id):
        raise Fehler("Nur bei DQS-Audits.", 409)
    z = zustand(audit_id)
    z["text"] = str(text or "")
    reihenfolge = [int(n) for n in z.get("reihenfolge") or []]
    jetzt = absaetze(z["text"])
    auto = {int(k): v for k, v in (z.get("auto") or {}).items()}
    if reihenfolge and len(jetzt) == len(reihenfolge):
        z["eigen"] = {str(nr): t for nr, t in zip(reihenfolge, jetzt) if _norm(t) != _norm(auto.get(nr, ""))}
        z["frei"] = False
    elif _norm(z["text"]):
        z["frei"] = True
    _speichern(audit_id, z)
    return {"ok": True, "zeit": db.now()}


def vorschlag(audit_id: str, nr: int, uebernehmen: bool) -> dict:
    z = zustand(audit_id)
    vorschl = {int(k): v for k, v in (z.get("vorschlaege") or {}).items()}
    if nr not in vorschl:
        raise Fehler("Kein Vorschlag zu diesem Thema.", 404)
    neu = vorschl.pop(nr)
    if uebernehmen:
        reihenfolge = [int(n) for n in z.get("reihenfolge") or []]
        jetzt = absaetze(z.get("text") or "")
        if reihenfolge and len(jetzt) == len(reihenfolge) and nr in reihenfolge:
            jetzt[reihenfolge.index(nr)] = neu
            z["text"] = "\n\n".join(jetzt)
        else:
            z["text"] = (str(z.get("text") or "").rstrip() + "\n\n" + neu).strip()
            z["frei"] = True
        eigen = dict(z.get("eigen") or {})
        eigen.pop(str(nr), None)
        z["eigen"] = eigen
        auto = dict(z.get("auto") or {})
        auto[str(nr)] = neu
        z["auto"] = auto
    z["vorschlaege"] = {str(k): v for k, v in vorschl.items()}
    _speichern(audit_id, z)
    return {"ok": True}


def thema_setzen(audit_id: str, bid: str, na: bool | None = None, erzwingen: bool | None = None) -> dict:
    z = zustand(audit_id)
    if erzwingen is not None:
        s = set(z.get("erzwingen_ids") or [])
        (s.add if erzwingen else s.discard)(bid)
        z["erzwingen_ids"] = sorted(s)
    if na is not None:
        s = set(z.get("na_ids") or [])
        (s.add if na else s.discard)(bid)
        z["na_ids"] = sorted(s)
    _speichern(audit_id, z)
    anstossen(audit_id, sofort=True)
    return {"ok": True}


def standardtexte(audit_id: str) -> dict:
    """Alles auf die (individualisierten) automatischen Absätze zurücksetzen – Bens Fassung bleibt als Vorschlag nicht
    erhalten, deshalb nur auf ausdrücklichen Knopfdruck (mit Rückfrage in der Oberfläche)."""
    z = zustand(audit_id)
    pkt = _aktiv(punkte(audit_id, z))
    auto = {int(k): v for k, v in (z.get("auto") or {}).items()}
    z["alt_text"] = z.get("text") or ""
    z["text"] = "\n\n".join(auto.get(p["nr"]) or p["vorgabe"] for p in pkt)
    z.update({"eigen": {}, "vorschlaege": {}, "reihenfolge": [p["nr"] for p in pkt], "frei": False,
              "auto": {str(p["nr"]): auto.get(p["nr"]) or p["vorgabe"] for p in pkt}})
    _speichern(audit_id, z)
    return {"ok": True}
