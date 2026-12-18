"""DQS-Audit: Reiter „Bewertung des Managementsystems und seiner Prozesse“ (Ben, 18.12.2026).

Ben (18.12.2026 mittags): ein eigenes Feld je Normenpunkt/Thema mit Kopierknopf (vorher ein Fließtext). Die Themen sind Bens Vorlagetexte („Auditergebnisse – Bewertung und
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
MODUS = "v2"   # v2: ein Feld je Normenpunkt (Ben, 18.12.2026 mittags)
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


def felder_def(pkt: list[dict]) -> list[dict]:
    """Ben (18.12.2026, mittags): ein Feld je Normenpunkt/Thema. Bausteine ohne eigene Überschrift gehören zum Feld davor
    (z. B. die vier Absätze „Allgemeine Bemerkungen“, die vier Absätze „Klimawandel“)."""
    out = []
    for p in pkt:
        if p["ueberschrift"] or not out:
            out.append({"key": p["id"], "titel": p["ueberschrift"] or p["punkt"], "gruppe": p["gruppe"], "bausteine": []})
        out[-1]["bausteine"].append(p)
    return out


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


def _umstellen(z: dict, alle: list[dict]) -> None:
    """Stand v1 (ein Fließtext) → ein Feld je Normenpunkt; selbst geänderte Absätze kommen in ihr Feld."""
    if z.get("modus") == MODUS:
        return
    eigen = {int(k): v for k, v in (z.get("eigen") or {}).items()}
    felder = {}
    for f in felder_def(alle):
        t = [eigen[p["nr"]] for p in f["bausteine"] if p["nr"] in eigen]
        if t:
            felder[f["key"]] = "\n\n".join(t)
    for k in ("text", "eigen", "reihenfolge", "frei"):
        z.pop(k, None)
    z.update({"felder": felder, "auto": {}, "vorschlaege": {}, "modus": MODUS, "material": ""})


def zusammenfuehren(z: dict, alle: list[dict], neu: dict) -> None:
    """Je Feld: unverändertes (oder leeres) Feld bekommt die neue Fassung; selbst geändertes Feld bleibt, die neue
    Fassung wird als Vorschlag angeboten (nichts still überschreiben)."""
    felder, auto, vorschl = dict(z.get("felder") or {}), dict(z.get("auto") or {}), dict(z.get("vorschlaege") or {})
    for f in felder_def(alle):
        k = f["key"]
        n = "\n\n".join(neu[p["nr"]] for p in f["bausteine"] if p["nr"] in neu)
        cur, alt = felder.get(k), auto.get(k, "")
        if cur is None or not _norm(cur) or _norm(cur) == _norm(alt):
            felder[k] = n
            vorschl.pop(k, None)
        elif _norm(n) != _norm(alt) and _norm(n) != _norm(cur):
            vorschl[k] = n
        auto[k] = n
    z.update({"felder": felder, "auto": auto, "vorschlaege": vorschl})


def aktualisieren(audit_id: str, erzwingen: bool = False) -> dict:
    if not ist_dqs(audit_id):
        return {}
    z = zustand(audit_id)
    alle = punkte(audit_id, z)
    _umstellen(z, alle)
    h = material_hash(audit_id, z)
    if not erzwingen and z.get("material") == h:
        return {"unveraendert": True}
    pkt = _aktiv(alle)
    try:
        neu = _schreiben(audit_id, pkt) if pkt else {}
    except Exception as e:
        z.update({"fehler": str(e), "zeit_fehler": db.now(), "fehler_material": h})
        _speichern(audit_id, z)
        raise
    neu = {p["nr"]: neu.get(p["nr"]) or p["vorgabe"] for p in pkt}   # Standardtext für Themen ohne Antwort
    zusammenfuehren(z, alle, neu)
    z.update({"material": h, "zeit": db.now(), "fehler": ""})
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
                try:   # Ben (18.12.2026): Reiter „Auditierte Themen“ aktualisiert sich ebenfalls mit den Notizen
                    from . import dqs_themen
                    dqs_themen.aktualisieren(audit_id)
                except Exception as e:
                    fehler.append(f"Auditierte Themen: {e}")
                if fehler:
                    raise RuntimeError("; ".join(fehler))
            if _noetig(audit_id):
                fortschritt.als_job("Bewertung des Managementsystems, Auditierte Themen und ISO-27001-Checkliste aktualisieren", audit_id,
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
        z = zustand(audit_id)
        if z.get("modus") != MODUS or z.get("material") != material_hash(audit_id, z):
            return True
        from . import dqs_checkliste, dqs_themen
        return dqs_checkliste.noetig(audit_id) or dqs_themen.noetig(audit_id)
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
    alle = punkte(audit_id, z)
    h = material_hash(audit_id, z)
    aktuell = z.get("material") == h and z.get("modus") == MODUS
    if not aktuell and (z.get("fehler_material") != h or z.get("modus") != MODUS) and not laeuft(audit_id):
        anstossen(audit_id, sofort=True)
    felder, auto, vorschl = z.get("felder") or {}, z.get("auto") or {}, z.get("vorschlaege") or {}
    out = []
    for f in felder_def(alle):
        k, bs = f["key"], f["bausteine"]
        gilt = [p for p in bs if p["gilt"]]
        text = felder.get(k, "") if z.get("modus") == MODUS else ""
        if not gilt:
            status = "entfaellt"
        elif all(p.get("na_id") for p in gilt):
            status = "na"
        elif k not in auto:
            status = "offen"
        elif _norm(text) != _norm(auto.get(k)):
            status = "eigen"
        elif zf_wachsen.nur_vorgabe(auto[k], " ".join(p["vorgabe"] for p in gilt if not p.get("na_id"))):
            status = "standard"
        else:
            status = "individuell"
        out.append({"key": k, "titel": f["titel"], "gruppe": f["gruppe"], "text": text, "status": status,
                    "grund": next((p["grund"] for p in bs if p["grund"]), ""), "vorschlag": vorschl.get(k, ""),
                    "erzwungen": any(p.get("erzwungen") for p in bs),
                    "vorgabe": "\n\n".join(p["vorgabe"] for p in bs)})
    s = ki.status(ZWECK)
    return {"felder": out, "aktuell": aktuell, "laeuft": laeuft(audit_id), "zeit": z.get("zeit") or "",
            "fehler": z.get("fehler") or "",
            "ki": {"wahl": ki.wahl(ZWECK), "bereit": bool(s.get("bereit")), "modell": s.get("modell") or ""}}


def _feld(audit_id: str, z: dict, key: str) -> dict:
    f = next((f for f in felder_def(punkte(audit_id, z)) if f["key"] == key), None)
    if not f:
        raise Fehler("Thema nicht gefunden.", 404)
    return f


def feld_speichern(audit_id: str, key: str, text: str) -> dict:
    if not ist_dqs(audit_id):
        raise Fehler("Nur bei DQS-Audits.", 409)
    z = zustand(audit_id)
    _umstellen(z, punkte(audit_id, z))
    _feld(audit_id, z, key)
    felder = dict(z.get("felder") or {})
    felder[key] = str(text or "")
    z["felder"] = felder
    _speichern(audit_id, z)
    return {"ok": True, "zeit": db.now()}


def vorschlag(audit_id: str, key: str, uebernehmen: bool) -> dict:
    z = zustand(audit_id)
    vorschl = dict(z.get("vorschlaege") or {})
    if key not in vorschl:
        raise Fehler("Kein Vorschlag zu diesem Thema.", 404)
    neu = vorschl.pop(key)
    if uebernehmen:
        felder = dict(z.get("felder") or {})
        felder[key] = neu
        z["felder"] = felder
    z["vorschlaege"] = vorschl
    _speichern(audit_id, z)
    return {"ok": True}


def thema_setzen(audit_id: str, key: str, na: bool | None = None, erzwingen: bool | None = None) -> dict:
    """n.A. bzw. „einbeziehen“ gilt für alle Bausteine des Felds."""
    z = zustand(audit_id)
    ids = [p["id"] for p in _feld(audit_id, z, key)["bausteine"]]
    if erzwingen is not None:
        s = set(z.get("erzwingen_ids") or [])
        for i in ids:
            (s.add if erzwingen else s.discard)(i)
        z["erzwingen_ids"] = sorted(s)
    if na is not None:
        s = set(z.get("na_ids") or [])
        for i in ids:
            (s.add if na else s.discard)(i)
        z["na_ids"] = sorted(s)
    _speichern(audit_id, z)
    anstossen(audit_id, sofort=True)
    return {"ok": True}


def standardtexte(audit_id: str) -> dict:
    """Alle Felder auf die automatische Fassung zurücksetzen (nur per Knopf, mit Rückfrage in der Oberfläche);
    die bisherigen Texte bleiben in alt_felder gespeichert."""
    z = zustand(audit_id)
    z["alt_felder"] = z.get("felder") or {}
    z["felder"] = dict(z.get("auto") or {})
    z["vorschlaege"] = {}
    _speichern(audit_id, z)
    return {"ok": True}
