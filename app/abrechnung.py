"""Auditabrechnung: eigene Belege ablegen, auslesen, Kategorien mit Netto-Summen. Ben, 14.12.2026.

Belege liegen im Auditordner unter „Auditabrechnung/Belege“ (ohne Auditordner im Datenordner). Ausgelesen wird
lokal (PDF-Text, sonst Texterkennung); findet sich kein Betrag, fragt die App die KI (Einsatzfall belege_auslesen,
Voreinstellung lokal), sofern sie eingeschaltet ist. Jeder Wert bleibt von Hand änderbar; „geprüft“ zeigt, dass Ben
den Beleg angesehen hat.
"""
from __future__ import annotations

import base64
import io
import re
import shutil
from datetime import datetime
from pathlib import Path

from . import audits, config, db, ki

Fehler = audits.Fehler
UNTERORDNER = "Auditabrechnung/Belege"
ENDUNGEN = (".pdf", ".png", ".jpg", ".jpeg", ".heic", ".webp", ".gif", ".tif", ".tiff")

KATEGORIEN = ["Hotel", "Taxi", "Bahn", "Flug", "Mietwagen", "Kraftstoff", "Parken", "ÖPNV", "Verpflegung", "Sonstiges"]
_MUSTER = [
    ("Hotel", r"hotel|übernachtung|uebernachtung|zimmer|logis|booking\.com|motel|pension|\binn\b|hostel|apartment"),
    ("Taxi", r"taxi|\buber\b|free ?now|\bbolt\b|funktaxi|mytaxi"),
    ("Flug", r"lufthansa|eurowings|condor|ryanair|easyjet|\bflug|boarding|airline|airways|\bklm\b|air france"),
    ("Bahn", r"deutsche bahn|db fernverkehr|bahn\.de|bahncard|\bice\b|\bic\b|fahrkarte|zugticket|flexpreis|sparpreis|\böbb\b|\bsbb\b"),
    ("Mietwagen", r"\bsixt\b|europcar|\bavis\b|hertz|mietwagen|enterprise rent|autovermietung|car rental"),
    ("Parken", r"parkhaus|parken|parkgebühr|parkschein|apcoa|contipark|q-park|parkticket"),
    ("Kraftstoff", r"tankstelle|\baral\b|\bshell\b|\besso\b|\bjet\b|totalenergies|\bdiesel\b|super e10|super e5|benzin|kraftstoff|ladestrom|\bkwh\b"),
    ("ÖPNV", r"\bhvv\b|\bbvg\b|\bmvv\b|\bvrr\b|\brmv\b|nahverkehr|s-bahn|u-bahn|stadtbahn|busfahrt|einzelfahrt|tageskarte"),
    ("Verpflegung", r"restaurant|bewirtung|gaststätte|gaststaette|café|cafe|bistro|speisen|getränke|imbiss|bäckerei|frühstück|mittagessen|abendessen"),
]

_ZAHL = r"(\d{1,3}(?:[.  ]\d{3})*,\d{2}|\d+,\d{2}|\d{1,3}(?:,\d{3})*\.\d{2}|\d+\.\d{2})"


def _betrag(s: str) -> float | None:
    s = s.replace(" ", "").replace(" ", "")
    if re.search(r",\d{2}$", s):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def _suche(text: str, worte: str) -> list[float]:
    out = []
    for z in text.splitlines():
        if re.search(worte, z, re.I):
            for m in re.finditer(_ZAHL, z):
                v = _betrag(m.group(1))
                if v is not None:
                    out.append(v)
    return out


def kategorie_raten(text: str, name: str = "") -> str:
    s = f"{name}\n{text}".lower()
    for k, m in _MUSTER:
        if re.search(m, s):
            return k
    return "Sonstiges"


def auslesen_text(text: str, name: str = "") -> dict:
    """Kategorie, Datum, Netto/MwSt/Brutto aus dem Belegtext. netto None = nicht sicher erkannt."""
    t = text or ""
    d = {"kategorie": kategorie_raten(t, name), "datum": "", "netto": None, "mwst": None, "brutto": None, "quelle": "lokal"}
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2,4})\b", t)
    if m:
        j = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
        try:
            d["datum"] = datetime(j, int(m.group(2)), int(m.group(1))).date().isoformat()
        except ValueError:
            pass
    netto = _suche(t, r"netto|net amount|subtotal|zwischensumme|nettobetrag|summe ohne")
    brutto = _suche(t, r"brutto|gesamtbetrag|gesamt|summe|total|zu zahlen|endbetrag|rechnungsbetrag|betrag|bezahlt|kartenzahlung|eur")
    mwst = _suche(t, r"mwst|mw\.?st|ust\b|umsatzsteuer|vat|tax")
    saetze = [float(x.replace(",", ".")) for x in re.findall(r"\b(19|7|16|5|0)(?:[,.]0+)?\s?%", t)]
    if brutto:
        d["brutto"] = max(brutto)
    if netto:
        kand = [n for n in netto if not d["brutto"] or n <= d["brutto"]]
        d["netto"] = max(kand) if kand else None
    mw = [x for x in mwst if d["brutto"] and x < d["brutto"] * 0.25 and x not in saetze]
    if d["netto"] is None and d["brutto"] and mw:
        d["mwst"] = round(max(mw), 2)
        d["netto"] = round(d["brutto"] - d["mwst"], 2)
    elif d["netto"] is None and d["brutto"] and len(set(saetze)) == 1:
        satz = saetze[0]
        d["netto"] = round(d["brutto"] / (1 + satz / 100), 2)
        d["mwst"] = round(d["brutto"] - d["netto"], 2)
    elif d["netto"] is not None and d["brutto"]:
        d["mwst"] = round(d["brutto"] - d["netto"], 2)
    return d


SCHEMA_BELEG = {"type": "object", "additionalProperties": False,
                "required": ["kategorie", "datum", "netto", "mwst", "brutto", "beschreibung"],
                "properties": {"kategorie": {"type": "string", "enum": KATEGORIEN}, "datum": {"type": "string"},
                               "netto": {"type": ["number", "null"]}, "mwst": {"type": ["number", "null"]},
                               "brutto": {"type": ["number", "null"]}, "beschreibung": {"type": "string"}}}


def _ki_auslesen(text: str, name: str) -> dict | None:
    if ki.wahl("belege_auslesen") == "aus" or not text.strip() or not ki.status("belege_auslesen").get("bereit"):
        return None
    p = ((ki.prompt("belege_auslesen") or "Lies aus dem Beleg Kategorie, Datum, Netto, MwSt und Brutto.")
         + f"\nKategorien: {', '.join(KATEGORIEN)}. Datum als JJJJ-MM-TT. Beträge in Euro als Zahl, unbekannt = null."
         + f"\n\nDateiname: {name}\nBelegtext:\n{text[:12000]}")
    try:
        r = ki.frage(ki.system(), p, "belege_auslesen", SCHEMA_BELEG)
    except Exception as e:
        print(f"Beleg per KI auslesen: {e}")
        return None
    if not isinstance(r, dict):
        return None
    out = {"quelle": "ki", "kategorie": r.get("kategorie") if r.get("kategorie") in KATEGORIEN else "Sonstiges",
           "beschreibung": str(r.get("beschreibung") or "")}
    for k in ("netto", "mwst", "brutto"):
        try:
            out[k] = None if r.get(k) is None else round(float(r[k]), 2)
        except (TypeError, ValueError):
            out[k] = None
    out["datum"] = str(r.get("datum") or "") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(r.get("datum") or "")) else ""
    if out["netto"] is None and out["brutto"] is not None and out["mwst"] is not None:
        out["netto"] = round(out["brutto"] - out["mwst"], 2)
    return out


def text_von(p: Path) -> str:
    roh = p.read_bytes()
    from . import ocr
    if p.suffix.lower() == ".pdf":
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(roh)) as pdf:
                t = "\n".join((s.extract_text() or "") for s in pdf.pages[:5])
            if len(re.sub(r"\s", "", t)) >= 40:
                return t
        except Exception:
            pass
        return ocr.text(ocr.erkennen(roh))
    from .screenshots import _als_pdf
    return ocr.text(ocr.erkennen(_als_pdf(roh)))


# ------------------------------------------------------------------ Ablage

def _ablage(audit_id: str) -> Path:
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if folder and folder.is_dir():
        return folder / UNTERORDNER
    if not re.fullmatch(r"\w+", audit_id):
        raise Fehler("Ungültige Audit-ID.")
    return config.data_dir() / "abrechnung" / audit_id


def _belege(audit_id: str) -> list[dict]:
    return [{**db.pj(r["data"], {}), "id": r["id"]} for r in db.conn().execute(
        "SELECT id, data FROM items WHERE audit_id=? AND kind='beleg' ORDER BY id", (audit_id,))]


def _pfad(audit_id: str, b: dict) -> Path:
    return Path(b["pfad"])


def uebersicht(audit_id: str) -> dict:
    audits.get_audit(audit_id)
    belege = _belege(audit_id)
    summen = {k: 0.0 for k in KATEGORIEN}
    anzahl = {k: 0 for k in KATEGORIEN}
    offen = 0
    for b in belege:
        k = b.get("kategorie") if b.get("kategorie") in summen else "Sonstiges"
        anzahl[k] += 1
        if isinstance(b.get("netto"), (int, float)):
            summen[k] += b["netto"]
        else:
            offen += 1
    dash = [{"kategorie": k, "anzahl": anzahl[k], "netto": round(summen[k], 2)} for k in KATEGORIEN if anzahl[k]]
    return {"belege": belege, "kategorien": KATEGORIEN, "dashboard": dash,
            "gesamt_netto": round(sum(summen.values()), 2), "ohne_betrag": offen,
            "ki": ki.wahl("belege_auslesen"), "ablage": str(_ablage(audit_id))}


def _auswerten(p: Path) -> dict:
    try:
        t = text_von(p)
    except Exception as e:
        return {"kategorie": kategorie_raten("", p.name), "fehler": f"Text nicht lesbar: {e}", "netto": None,
                "mwst": None, "brutto": None, "datum": "", "quelle": "lokal"}
    d = auslesen_text(t, p.name)
    if d["netto"] is None:
        k = _ki_auslesen(t, p.name)
        if k:
            d = {**d, **{x: v for x, v in k.items() if v not in (None, "")}}
            if k.get("kategorie") and k["kategorie"] != "Sonstiges":
                d["kategorie"] = k["kategorie"]
    return d


def ablegen(audit_id: str, dateien: list[dict]) -> dict:
    audits.get_audit(audit_id)
    ziel = _ablage(audit_id)
    ziel.mkdir(parents=True, exist_ok=True)
    neu, abgelehnt = [], []
    for f in dateien or []:
        name = Path(str(f.get("name") or "beleg")).name
        if Path(name).suffix.lower() not in ENDUNGEN or name.startswith("."):
            abgelehnt.append(name)
            continue
        p, i = ziel / name, 2
        while p.exists():
            p = ziel / f"{Path(name).stem} ({i}){Path(name).suffix}"
            i += 1
        with open(p, "xb") as fh:
            fh.write(base64.b64decode(f.get("daten") or ""))
        d = {"name": p.name, "pfad": str(p), "abgelegt": db.now(), "geprueft": False, **_auswerten(p)}
        with db.tx() as con:
            cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                              (audit_id, "beleg", db.j(d), 0, db.now(), db.now()))
            db.log(con, audit_id, "Beleg abgelegt", f"{p.name}: {d['kategorie']}, netto {d.get('netto')}")
        neu.append(cur.lastrowid)
    return {"neu": neu, "abgelehnt": abgelehnt, **uebersicht(audit_id)}


def _eintrag(audit_id: str, iid: int) -> dict:
    r = db.conn().execute("SELECT data FROM items WHERE id=? AND audit_id=? AND kind='beleg'", (iid, audit_id)).fetchone()
    if not r:
        raise Fehler("Beleg nicht gefunden.", 404)
    return db.pj(r["data"], {})


def _speichern(audit_id: str, iid: int, d: dict) -> None:
    with db.tx() as con:
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), iid, audit_id))


def aendern(audit_id: str, iid: int, werte: dict) -> dict:
    d = _eintrag(audit_id, iid)
    for k in ("netto", "mwst", "brutto"):
        if k in werte:
            v = werte[k]
            d[k] = None if v in (None, "") else (_betrag(str(v)) if isinstance(v, str) else round(float(v), 2))
    if "kategorie" in werte and werte["kategorie"] in KATEGORIEN:
        d["kategorie"] = werte["kategorie"]
    for k in ("datum", "beschreibung"):
        if k in werte:
            d[k] = str(werte[k] or "")
    if "geprueft" in werte:
        d["geprueft"] = bool(werte["geprueft"])
    if ("netto" in werte or "brutto" in werte) and d.get("netto") is not None and d.get("brutto") is not None and "mwst" not in werte:
        d["mwst"] = round(d["brutto"] - d["netto"], 2)
    d["quelle"] = "hand" if any(k in werte for k in ("netto", "mwst", "brutto", "kategorie")) else d.get("quelle")
    _speichern(audit_id, iid, d)
    return uebersicht(audit_id)


def neu_auslesen(audit_id: str, iid: int) -> dict:
    d = _eintrag(audit_id, iid)
    p = _pfad(audit_id, d)
    if not p.is_file():
        raise Fehler("Die Belegdatei ist nicht mehr vorhanden.", 404)
    d = {**d, **_auswerten(p)}
    _speichern(audit_id, iid, d)
    return uebersicht(audit_id)


def entfernen(audit_id: str, iid: int) -> dict:
    """Aus der Abrechnung nehmen; die Datei wird nach „entfernt“ verschoben, nicht gelöscht."""
    d = _eintrag(audit_id, iid)
    p = _pfad(audit_id, d)
    if p.is_file():
        a = audits.get_audit(audit_id)
        folder = audits.audit_folder(a)
        basis = folder / audits.MANAGED_DIR if folder and folder.is_dir() and audits.inside(folder, p) else _ablage(audit_id).parent
        ziel = basis / "entfernt" / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        ziel.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(ziel / p.name))
    with db.tx() as con:
        con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind='beleg'", (iid, audit_id))
        db.log(con, audit_id, "Beleg entfernt", d.get("name", ""))
    return uebersicht(audit_id)


def datei(audit_id: str, iid: int) -> Path:
    d = _eintrag(audit_id, iid)
    p = _pfad(audit_id, d)
    if not p.is_file():
        raise Fehler("Die Belegdatei ist nicht mehr vorhanden.", 404)
    return p
