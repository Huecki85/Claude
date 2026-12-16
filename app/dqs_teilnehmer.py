"""DQS-Teilnehmerliste CF151 „List of participants / Teilnehmerliste“ (Ben, 16.12.2026).

Die Vorlage liegt im DQS-Vorlagenordner als PDF ohne Formularfelder (aus Word gedruckt, die leeren Felder sind
nur Leerzeichen). Die App schreibt Unternehmensname, AZ, Datum sowie Name und Funktion der Teilnehmer (Auditteam
aus dem Stammdatenblatt + Arbeitsblatt „Teilnehmer“) als Text auf die Vorlage. Die Spalten Eröffnungs- und
Abschlussgespräch (Unterschrift) und der Bestätigungsteil bleiben leer.

Geschrieben wird immer auf die unveränderte Vorlage; eine vorhandene Fassung im Auditordner wird vorher gesichert.
"""
from __future__ import annotations

import io
import re
from datetime import date
from pathlib import Path

from . import audits, db, planung, wordsync
from .vorjahr import _seite_anwenden, _Ueberlagerung

MUSTER = re.compile(r"CF\s*151|list of participants", re.I)
FS = 9.0


def ist_cf151(name: str) -> bool:
    return bool(MUSTER.search(Path(str(name or "")).name)) and Path(str(name)).suffix.lower() == ".pdf"


def vorlage(stelle: str = "DQS") -> Path | None:
    root = audits.template_root(stelle)
    if not root.is_dir():
        return None
    for p in sorted(root.rglob("*.pdf"), key=lambda x: str(x).lower()):
        if ist_cf151(p.name) and not any(t.startswith(".") for t in p.relative_to(root).parts):
            return p
    return None


def _de(d: str) -> str:
    try:
        return date.fromisoformat(str(d)[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return str(d or "")


def _kuerzen(t: str, breite: float, fs: float = FS) -> str:
    t = str(t or "").strip()
    while t and len(t) * fs * 0.5 > breite:
        t = t[:-2].rstrip() + "…" if len(t) > 2 else ""
    return t


def _leer(w: dict) -> bool:
    return not w["text"].strip()


def lage(page) -> dict:
    """Schreibstellen aus dem Seitenaufbau: Kopf (Unternehmensname, AZ, Datum) und die Teilnehmerzeilen."""
    woerter = page.extract_words(keep_blank_chars=True)
    out = {"kopf": {}, "zeilen": [], "x_name": None, "x_pos": None, "x_pos_ende": None}
    for key, rx in (("firma", r"Unternehmensname|Company name"), ("az", r"\bAZ\b|Ref\. ?No"), ("datum", r"\bDatum\b|^Date\b")):
        m = next((w for w in woerter if re.search(rx, w["text"]) and not _leer(w)), None)
        if m:
            leer = [w for w in woerter if _leer(w) and abs(w["top"] - m["top"]) < 3 and w["x0"] > m["x1"]]
            x = min((w["x0"] for w in leer), default=m["x1"] + 12)
            out["kopf"][key] = (x, m["bottom"])
    kopf_name = next((w for w in woerter if re.match(r"Name, Tit", w["text"])), None)
    kopf_pos = next((w for w in woerter if w["text"].strip().startswith("Position") and kopf_name and w["x0"] > kopf_name["x1"]), None)
    kopf_auf = next((w for w in woerter if re.search(r"Opening meeting|Einführungsgespräch", w["text"])), None)
    ende = next((w["top"] for w in woerter if re.search(r"signature|Unterschrift|I hereby confirm", w["text"])
                 and kopf_name and w["top"] > kopf_name["bottom"] + 20), page.height)
    if not kopf_name:
        return out
    unten = max(w["bottom"] for w in woerter if abs(w["top"] - kopf_name["top"]) < 16 and w["x0"] <= kopf_name["x1"] + 400)
    out["x_name"] = kopf_name["x0"]
    out["x_pos"] = kopf_pos["x0"] if kopf_pos else kopf_name["x0"] + 150
    out["x_pos_ende"] = (kopf_auf["x0"] - 6) if kopf_auf else out["x_pos"] + 120
    zeilen = sorted({round(w["bottom"], 1) for w in woerter if _leer(w) and abs(w["x0"] - kopf_name["x0"]) < 4
                     and unten < w["top"] < ende})
    for b in zeilen:   # gleiche Zeile nur einmal
        if not out["zeilen"] or b - out["zeilen"][-1] > 5:
            out["zeilen"].append(b)
    if not out["zeilen"]:   # ohne Leerzeichen-Felder: Zeilen aus den Tabellenlinien
        ys = sorted({round(e["top"], 1) for e in page.edges if e.get("orientation") == "h"
                     and e["x0"] <= kopf_name["x0"] + 5 and e["x1"] >= kopf_name["x0"] + 20 and unten < e["top"] < ende + 2})
        out["zeilen"] = [round((a + b) / 2 + 4.5, 1) for a, b in zip(ys, ys[1:]) if b - a > 15]
    return out


def fuellen(roh: bytes, werte: dict, teilnehmer: list[list[str]]) -> tuple[bytes, int]:
    import pdfplumber
    from pypdf import PdfReader, PdfWriter
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        page = pdf.pages[0]
        L = lage(page)
        h = page.height
    if not L["zeilen"] or not L["kopf"]:
        raise audits.Fehler("Die Teilnehmerliste (CF151) wurde nicht erkannt – Aufbau der Vorlage unbekannt.")
    ov = _Ueberlagerung()
    for key, (x, unten) in L["kopf"].items():
        ov.text(x, h - unten + 1.5, _kuerzen(werte.get(key, ""), 300), FS + 0.5)
    breite_name = L["x_pos"] - L["x_name"] - 6
    breite_pos = L["x_pos_ende"] - L["x_pos"]
    n = 0
    def schreiben(x, unten, t, breite):
        t = str(t or "").strip()
        fs = max(7.0, min(FS, breite / max(1, len(t) * 0.5)))   # lange Angaben etwas kleiner, erst dann kürzen
        ov.text(x, h - unten + 1.5, _kuerzen(t, breite, fs), fs)
    for (name, funktion), unten in zip(teilnehmer, L["zeilen"]):
        schreiben(L["x_name"], unten, name, breite_name)
        schreiben(L["x_pos"], unten, funktion, breite_pos)
        n += 1
    writer = PdfWriter()
    writer.append(PdfReader(io.BytesIO(roh)))
    _seite_anwenden(writer, writer.pages[0], ov, None)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue(), len(L["zeilen"])


def _stand(audit_id: str) -> dict:
    r = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind='dqscf151'", (audit_id,)).fetchone()
    return {**db.pj(r["data"], {}), "_id": r["id"]} if r else {}


def _merken(audit_id: str, d: dict) -> None:
    alt = _stand(audit_id)
    with db.tx() as con:
        if alt:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), alt["_id"], audit_id))
        else:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, "dqscf151", db.j(d), 1, db.now(), db.now()))


def ausfuellen(audit_id: str, ersetzen: bool = False) -> dict:
    a = audits.get_audit(audit_id)
    if (a.get("zertstelle") or "TNC") != "DQS":
        raise audits.Fehler("Die Teilnehmerliste CF151 gibt es nur bei DQS-Audits.")
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder or not folder.exists():
        raise audits.Fehler("Bitte zuerst den Auditordner anlegen.")
    v = vorlage("DQS")
    if v is None:
        raise audits.Fehler("Im DQS-Vorlagenordner liegt keine Teilnehmerliste (PDF „CF151 … Teilnehmerliste“).")
    root = audits.template_root("DQS")
    rel = v.relative_to(root).as_posix()
    doc = db.conn().execute("SELECT rel_path FROM documents WHERE audit_id=? AND (vorlage=? OR rel_path=? OR rel_path=?)",
                            (audit_id, rel, rel, v.name)).fetchone()
    ziel = folder / (doc["rel_path"] if doc else v.name)
    sd = a["stammdaten"]
    datum = _de(sd.get("Von"))
    if sd.get("Bis") and sd.get("Bis") != sd.get("Von"):
        datum += " – " + _de(sd.get("Bis"))
    tn = planung.teilnehmer_zeilen(audit_id)
    daten, plaetze = fuellen(v.read_bytes(), {"firma": sd.get("Organisation") or "", "az": sd.get("DQSAZ") or "",
                                              "datum": datum}, tn)
    hinweise = []
    if len(tn) > plaetze:
        hinweise.append(f"Die Vorlage hat {plaetze} Zeilen – {len(tn) - plaetze} Teilnehmer passen nicht mehr hinein: "
                        + ", ".join(n for n, _ in tn[plaetze:]) + ".")
    if ziel.exists():
        if ziel.read_bytes() == daten:
            return {"datei": ziel.name, "teilnehmer": min(len(tn), plaetze), "hinweise": hinweise, "unveraendert": True}
        import hashlib
        jetzt = hashlib.sha256(ziel.read_bytes()).hexdigest()
        bekannt = {_stand(audit_id).get("hash"), hashlib.sha256(v.read_bytes()).hexdigest()}
        if jetzt not in bekannt and not ersetzen:   # z. B. in Acrobat unterschrieben oder selbst ausgefüllt
            return {"datei": ziel.name, "geaendert": True, "teilnehmer": 0, "hinweise": [
                "Die Teilnehmerliste im Auditordner wurde außerhalb der App geändert (z. B. unterschrieben)."]}
        wordsync.backup_file(ziel, folder / audits.MANAGED_DIR / "sicherungen", ziel.relative_to(folder).as_posix())
        tmp = ziel.with_name(ziel.name + ".tmp")
        tmp.write_bytes(daten)
        tmp.replace(ziel)
    else:
        ziel.parent.mkdir(parents=True, exist_ok=True)
        with open(ziel, "xb") as f:
            f.write(daten)
    import hashlib
    _merken(audit_id, {"hash": hashlib.sha256(daten).hexdigest(), "datei": ziel.name})
    with db.tx() as con:
        db.log(con, audit_id, "Teilnehmerliste CF151 ausgefüllt", f"{ziel.name}, {min(len(tn), plaetze)} Teilnehmer")
    return {"datei": ziel.name, "pfad": str(ziel), "teilnehmer": min(len(tn), plaetze), "hinweise": hinweise}
