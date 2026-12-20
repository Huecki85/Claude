"""DQS-Teilnehmerliste CF151 „List of participants / Teilnehmerliste“ (Ben, 16.12.2026).

Die Vorlage liegt im DQS-Vorlagenordner als PDF ohne Formularfelder (aus Word gedruckt, die leeren Felder sind
nur Leerzeichen). Die App schreibt Unternehmensname, AZ, Datum sowie Name und Funktion der Teilnehmer (Auditteam
aus dem Stammdatenblatt + Arbeitsblatt „Teilnehmer“) als Text auf die Vorlage. Die Spalten Eröffnungs- und
Abschlussgespräch (Unterschrift) und der Bestätigungsteil bleiben leer.

Geschrieben wird immer auf die unveränderte Vorlage; eine vorhandene Fassung im Auditordner wird vorher gesichert.

Ben (20.12.2026): Im Reiter „Teilnehmer“ wird die Liste bei DQS als Dokument angezeigt und dort ausgefüllt
(Kopf, Zeilen mit Kästchen Eröffnung/Abschluss, Auditplan-Version, berechtigte Person, Bemerkung). Jede Änderung
schreibt die Liste im Auditordner neu – außer sie wurde außerhalb der App geändert (z. B. unterschrieben).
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
    # Kästchen Eröffnungs-/Abschlussgespräch je Zeile (kleine Quadrate in den beiden rechten Spalten)
    kopf_ab = next((w for w in woerter if re.search(r"Closing meeting|Abschlussgespräch", w["text"])), None)
    quadrate = [c for c in list(getattr(page, "curves", [])) + list(getattr(page, "rects", []))
                if 6 < c["x1"] - c["x0"] < 15 and 6 < c["bottom"] - c["top"] < 15 and unten < c["top"] < ende]
    out["kaestchen"] = []
    for b in out["zeilen"]:
        def such(spalte):
            if not spalte:
                return None
            k = [c for c in quadrate if b - 18 < c["bottom"] < b + 4 and spalte["x0"] - 8 < c["x0"] < spalte["x0"] + 60]
            return (k[0]["x0"], k[0]["top"], k[0]["x1"], k[0]["bottom"]) if k else None
        out["kaestchen"].append((such(kopf_auf), such(kopf_ab)))
    # Bestätigungsteil: Auditplan (Version/Datum), berechtigte Person, Bemerkung – Text in die Leerstellen
    out["fuss"] = {}
    for key, rx in (("plan", r"Version/Dat(e|um):"), ("person", r"Berechtigte Person"), ("bemerkung", r"Bemerkung")):
        for m in [w for w in woerter if re.search(rx, w["text"]) and not _leer(w)]:
            leer = sorted((w for w in woerter if _leer(w) and abs(w["bottom"] - m["bottom"]) < 3 and w["x0"] >= m["x1"] - 4),
                          key=lambda w: w["x0"])
            if not leer:   # ohne Leerzeichen-Feld: hinter die Beschriftung (nicht im Fließtext des Auditplans)
                if key != "plan":
                    out["fuss"].setdefault(key, []).append((m["x1"] + 12, m["bottom"], 100.0))
                continue
            x0, x1 = leer[0]["x0"], leer[0]["x1"]
            for w in leer[1:]:
                if w["x0"] - x1 > 8:
                    break
                x1 = w["x1"]
            if key != "plan":   # Person/Bemerkung: Platz bis zur nächsten Beschriftung bzw. zum Seitenrand
                weiter = [w["x0"] for w in woerter if not _leer(w) and abs(w["bottom"] - m["bottom"]) < 3 and w["x0"] > x1]
                x1 = min(weiter, default=page.width - 35) - 8
            out["fuss"].setdefault(key, []).append((x0, m["bottom"], x1 - x0))
    return out


def fuellen(roh: bytes, werte: dict, teilnehmer: list) -> tuple[bytes, int]:
    """teilnehmer: [Name, Funktion] oder [Name, Funktion, Eröffnung, Abschluss] je Zeile."""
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
    for i, (zeile, unten) in enumerate(zip(teilnehmer, L["zeilen"])):
        name, funktion = zeile[0], zeile[1]
        schreiben(L["x_name"], unten, name, breite_name)
        schreiben(L["x_pos"], unten, funktion, breite_pos)
        boxen = L.get("kaestchen", [])[i] if i < len(L.get("kaestchen", [])) else (None, None)
        for an, box in zip(zeile[2:4], boxen):
            if an and box:
                x0, top, x1, bottom = box
                ov.kreuz(x0 + (x1 - x0) / 2 - 3.6, h - bottom + 1.8, 10)
        n += 1
    for key, stellen in L.get("fuss", {}).items():
        t = str(werte.get(key) or "").strip()
        for x, unten, breite in stellen:
            breite = max(breite, 30.0)
            fs = max(4.5, min(FS, breite / max(1, len(t) * 0.5)))
            ov.text(x + 1, h - unten + 1.5, _kuerzen(t, breite, fs), fs)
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


KOPF = ("firma", "az", "datum", "plan", "person", "bemerkung")


def _kopf_auto(a: dict) -> dict:
    sd = a["stammdaten"]
    datum = _de(sd.get("Von"))
    if sd.get("Bis") and sd.get("Bis") != sd.get("Von"):
        datum += " – " + _de(sd.get("Bis"))
    return {"firma": sd.get("Organisation") or "", "az": sd.get("DQSAZ") or "", "datum": datum,
            "plan": "", "person": "", "bemerkung": ""}


def _werte(a: dict, stand: dict) -> dict:
    """Kopf und Bestätigungsteil: aus den Stammdaten, im Reiter Teilnehmer überschreibbar (leer = automatisch)."""
    eigen = stand.get("kopf") or {}
    auto = _kopf_auto(a)
    return {k: (str(eigen[k]) if str(eigen.get(k) or "").strip() else auto.get(k, "")) for k in KOPF}


def zeilen(audit_id: str, stand: dict | None = None) -> list[dict]:
    """Zeilen der Liste: Auditteam aus dem Stammdatenblatt, dann die Einträge des Arbeitsblatts Teilnehmer."""
    stand = _stand(audit_id) if stand is None else stand
    r = db.conn().execute("SELECT stammdaten FROM audits WHERE id=?", (audit_id,)).fetchone()
    team = planung.team_teilnehmer(db.pj(r["stammdaten"], {}) if r else {})
    namen = {n for n, _ in team}
    tk = stand.get("team") or {}
    out = [{"name": n, "funktion": f, "eroeffnung": bool((tk.get(n) or {}).get("eroeffnung")),
            "abschluss": bool((tk.get(n) or {}).get("abschluss")), "team": True} for n, f in team]
    for t in planung._items(audit_id, "teilnehmer"):
        n = str(t.get("name") or "").strip()
        if n and n not in namen:
            out.append({"name": n, "funktion": str(t.get("funktion") or "").strip(), "eroeffnung": bool(t.get("eroeffnung")),
                        "abschluss": bool(t.get("abschluss")), "id": t["_id"]})
    return out


def _ziel(audit_id: str, a: dict, v: Path) -> Path | None:
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder or not folder.exists():
        return None
    rel = v.relative_to(audits.template_root("DQS")).as_posix()
    doc = db.conn().execute("SELECT rel_path FROM documents WHERE audit_id=? AND (vorlage=? OR rel_path=? OR rel_path=?)",
                            (audit_id, rel, rel, v.name)).fetchone()
    return folder / (doc["rel_path"] if doc else v.name)


def _pdf_neu(audit_id: str, a: dict, v: Path) -> tuple[bytes, int, list]:
    stand = _stand(audit_id)
    tn = [[z["name"], z["funktion"], z["eroeffnung"], z["abschluss"]] for z in zeilen(audit_id, stand)]
    daten, plaetze = fuellen(v.read_bytes(), _werte(a, stand), tn)
    return daten, plaetze, tn


def _extern_geaendert(audit_id: str, ziel: Path, v: Path) -> bool:
    import hashlib
    jetzt = hashlib.sha256(ziel.read_bytes()).hexdigest()
    return jetzt not in {_stand(audit_id).get("hash"), hashlib.sha256(v.read_bytes()).hexdigest()}


def ansicht(audit_id: str) -> dict:
    """Alles für die Anzeige im Reiter Teilnehmer (DQS)."""
    a = audits.get_audit(audit_id)
    v = vorlage("DQS")
    stand = _stand(audit_id)
    out = {"vorlage": v.name if v else None, "kopf": {k: str((stand.get("kopf") or {}).get(k) or "") for k in KOPF},
           "kopf_auto": _kopf_auto(a), "zeilen": zeilen(audit_id, stand), "plaetze": 0, "datei": None,
           "geaendert": False, "ordner": False}
    if not v:
        return out
    try:
        import pdfplumber
        with pdfplumber.open(str(v)) as pdf:
            out["plaetze"] = len(lage(pdf.pages[0])["zeilen"])
    except Exception:   # noqa: BLE001 – Anzeige soll nicht an der Vorlage scheitern
        pass
    ziel = _ziel(audit_id, a, v)
    out["ordner"] = ziel is not None
    if ziel and ziel.exists():
        out["datei"] = ziel.name
        out["geaendert"] = _extern_geaendert(audit_id, ziel, v)
    return out


def kopf_setzen(audit_id: str, kopf: dict) -> dict:
    st = _stand(audit_id)
    st.pop("_id", None)
    st["kopf"] = {**(st.get("kopf") or {}), **{k: str(kopf[k] or "") for k in KOPF if k in kopf}}
    _merken(audit_id, st)
    return {"ok": True}


def team_haken(audit_id: str, name: str, feld: str, wert: bool) -> dict:
    if feld not in ("eroeffnung", "abschluss"):
        raise audits.Fehler("Unbekanntes Feld.")
    st = _stand(audit_id)
    st.pop("_id", None)
    team = st.get("team") or {}
    team.setdefault(name, {})[feld] = bool(wert)
    st["team"] = team
    _merken(audit_id, st)
    return {"ok": True}


def pdf(audit_id: str) -> bytes:
    """Ausgefüllte Liste zur Anzeige: die Fassung im Auditordner, sonst eine Vorschau aus der Vorlage."""
    a = audits.get_audit(audit_id)
    v = vorlage("DQS")
    if v is None:
        raise audits.Fehler("Im DQS-Vorlagenordner liegt keine Teilnehmerliste (PDF „CF151 … Teilnehmerliste“).", 404)
    ziel = _ziel(audit_id, a, v)
    if ziel and ziel.exists():
        return ziel.read_bytes()
    return _pdf_neu(audit_id, a, v)[0]


def oeffnen(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    v = vorlage("DQS")
    ziel = _ziel(audit_id, a, v) if v else None
    if not ziel or not ziel.exists():
        raise audits.Fehler("Die Teilnehmerliste liegt noch nicht im Auditordner.")
    return {"ergebnis": audits.open_path(ziel)}


def ausfuellen(audit_id: str, ersetzen: bool = False, nur_vorhanden: bool = False) -> dict:
    a = audits.get_audit(audit_id)
    if (a.get("zertstelle") or "TNC") != "DQS":
        raise audits.Fehler("Die Teilnehmerliste CF151 gibt es nur bei DQS-Audits.")
    v = vorlage("DQS")
    if v is None:
        raise audits.Fehler("Im DQS-Vorlagenordner liegt keine Teilnehmerliste (PDF „CF151 … Teilnehmerliste“).")
    ziel = _ziel(audit_id, a, v)
    if ziel is None:
        raise audits.Fehler("Bitte zuerst den Auditordner anlegen.")
    if nur_vorhanden and not ziel.exists():   # Nachziehen nach Änderungen im Arbeitsblatt: nur eine erzeugte Liste
        return {"fehlt": True, "hinweise": []}
    folder = audits.audit_folder(a)
    daten, plaetze, tn = _pdf_neu(audit_id, a, v)
    hinweise = []
    if len(tn) > plaetze:
        hinweise.append(f"Die Vorlage hat {plaetze} Zeilen – {len(tn) - plaetze} Teilnehmer passen nicht mehr hinein: "
                        + ", ".join(z[0] for z in tn[plaetze:]) + ".")
    if ziel.exists():
        if ziel.read_bytes() == daten:
            return {"datei": ziel.name, "teilnehmer": min(len(tn), plaetze), "hinweise": hinweise, "unveraendert": True}
        if _extern_geaendert(audit_id, ziel, v) and not ersetzen:   # z. B. in Acrobat unterschrieben oder selbst ausgefüllt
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
    st = _stand(audit_id)
    st.pop("_id", None)
    _merken(audit_id, {**st, "hash": hashlib.sha256(daten).hexdigest(), "datei": ziel.name})
    with db.tx() as con:
        db.log(con, audit_id, "Teilnehmerliste CF151 ausgefüllt", f"{ziel.name}, {min(len(tn), plaetze)} Teilnehmer")
    return {"datei": ziel.name, "pfad": str(ziel), "teilnehmer": min(len(tn), plaetze), "hinweise": hinweise}
