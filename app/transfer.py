"""Transferaudit (Wechsel der Zertifizierungsstelle) – eigene Kategorie auf der Startseite. Ben, 14.12.2026.

- Beauftragung ablegen → Stammdaten werden wie beim Audit ausgelesen (extract + apply_candidates).
- Transferunterlagen ablegen → Zuordnung zu den Pflichtdokumenten (Dashboard), von Hand änderbar.
- Eingabefelder für alle Angaben der Checkliste A00F500; „PDF erzeugen“ füllt eine Kopie der Vorlage und wandelt sie um.

A00F500 hat keine Formularfelder: die Zellen werden über die Beschriftung ihrer Tabelle/Zeile gefunden (Ausnahme wie
die Bericht-/Plan-Tabellen, siehe AGENTS.md). Die Vorlage selbst wird nie verändert; das ausgefüllte Dokument wird bei
jeder Ausgabe neu aus der Vorlage erzeugt, ein vorhandenes vorher gesichert, und von Hand in Word geänderte
Fassungen werden nur nach Rückfrage ersetzt.
"""
from __future__ import annotations

import base64
import copy
import re
import shutil
import tempfile
import uuid
from datetime import date, datetime
from pathlib import Path

from . import audits, config, db, extract, wordsync

Fehler = audits.Fehler
VORLAGE = "A00F500"
UNTERORDNER = "Transferunterlagen"

# Pflichtdokumente laut Dokumentenübersicht Transfervorgaben
PFLICHT = [
    ("a00f500", "Checkliste/Dokumentation zum Zertifikatstransfer (A00F500(e))"),
    ("zertifikat", "Zertifikate der letzten Zertifizierungsstelle (für den Transfer relevant)"),
    ("auditbericht", "Auditberichte der letzten Zertifizierungsperiode"),
    ("nc", "Berichte zu Nichtkonformitäten der letzten Zertifizierungsperiode"),
    ("beauftragung", "Beauftragung"),
    ("kalkulation", "Kalkulationstool A00F011 oder A00F030"),
    ("abrechnung", "Auditabrechnung (im Fall eines Besuchs beim Kunden)"),
]
KATEGORIEN = {**dict(PFLICHT), "sonstiges": "Sonstiges"}

_MUSTER = [  # (Kategorie, Muster in Dateiname/Text) – erste passende gewinnt
    ("a00f500", r"a00f500"),
    ("kalkulation", r"a00f011|a00f030|kalkulation"),
    ("abrechnung", r"abrechnung|reisekosten|spesen"),
    ("beauftragung", r"beauftragung|auftragsbest|\bauftrag\b|angebot"),
    ("nc", r"nichtkonformit|non.?conformit|abweichungsbericht|\bnc\b|\bncr\b|korrekturma"),
    ("auditbericht", r"auditbericht|audit.?report|bericht"),
    ("zertifikat", r"zertifikat|certificate|urkunde"),
]

J, T, A, D, H = "jn", "text", "textarea", "datum", "haken"
FELDER = [
    # (Schlüssel, Beschriftung, Typ, Abschnitt)
    ("firma", "Firmenname", T, "Unternehmensdaten"),
    ("auftragsnummer", "Auftragsnummer", T, "Unternehmensdaten"),
    ("za", "ZA-Nummer", T, "Unternehmensdaten"),
    ("auditbeauftragter", "Auditbeauftragter", T, "Unternehmensdaten"),
    ("pre_auditor", "Pre-Transfer-Auditor", T, "Transferdaten"),
    ("regelwerk", "Regelwerk", T, "Transferdaten"),
    ("datum_review", "Datum des Pre-Transfer-Reviews", D, "Transferdaten"),
    ("auditsprache", "Auditsprache", T, "Transferdaten"),
    ("unabhaengigkeit", "Bestätigung der Unabhängigkeit des Pre-Transfer-Auditors", T, "Transferdaten"),
    ("begruendung", "Begründung des Antrages auf Transfer des Zertifikates", A, "Informationen der Organisation"),
    ("standards", "Auf welche Zertifizierungsstandards bezieht sich der angestrebte Transfer?", T, "Informationen der Organisation"),
    ("akkr_ref", "Akkreditierter Bereich beider Stellen – Dokumente/Referenzen", T, "Informationen der Organisation"),
    ("akkr", "Zertifizierung fällt in den akkreditierten Bereich der ausstellenden und anerkennenden Stelle", J, "Informationen der Organisation"),
    ("mla_ref", "Akkreditierter Umfang im MLA-Bereich – Dokumente/Referenzen", T, "Informationen der Organisation"),
    ("mla", "Akkreditierter Umfang der ausstellenden Stelle fällt in den MLA-Bereich", J, "Informationen der Organisation"),
    ("geltungsbereich", "Derzeitiger Geltungsbereich", A, "Informationen der Organisation"),
    ("iaf", "IAF-/EA-Scope / Technischer Bereich", T, "Informationen der Organisation"),
    ("ausschluesse_text", "Ausschlüsse (welche?)", T, "Informationen der Organisation"),
    ("ausschluesse", "Gibt es Ausschlüsse?", J, "Informationen der Organisation"),
    ("zert_gueltig_ref", "Gültigkeit des Zertifikats – Dokumente/Referenzen", T, "Informationen der Organisation"),
    ("zert_gueltig", "Ist das derzeitige Zertifikat gültig?", J, "Informationen der Organisation"),
    ("ausgestellt_von", "Ausgestellt von (Name der Zertifizierungsstelle)", T, "Informationen der Organisation"),
    ("gueltig_bis", "Gültig bis", D, "Informationen der Organisation"),
    ("standorte", "Für welche Standorte wird der Transfer durchgeführt?", A, "Informationen der Organisation"),
    ("berichte", "Liegen die Auditberichte der letzten Zertifizierungsperiode vor?", J, "Auditberichte der letzten Periode"),
    ("rz", "(Re)-Zertifizierungsaudit", H, "Auditberichte der letzten Periode"),
    ("rz_bericht", "(Re)-Zertifizierungsaudit – Bericht", T, "Auditberichte der letzten Periode"),
    ("rz_datum", "(Re)-Zertifizierungsaudit – Datum", D, "Auditberichte der letzten Periode"),
    ("ue1", "Überwachungsaudit 1", H, "Auditberichte der letzten Periode"),
    ("ue1_bericht", "Überwachungsaudit 1 – Bericht", T, "Auditberichte der letzten Periode"),
    ("ue1_datum", "Überwachungsaudit 1 – Datum", D, "Auditberichte der letzten Periode"),
    ("ue2", "Überwachungsaudit 2", H, "Auditberichte der letzten Periode"),
    ("ue2_bericht", "Überwachungsaudit 2 – Bericht", T, "Auditberichte der letzten Periode"),
    ("ue2_datum", "Überwachungsaudit 2 – Datum", D, "Auditberichte der letzten Periode"),
    ("nk_ref", "Nichtkonformitäten – Dokumente/Referenzen", T, "Bewertung der Nachweise"),
    ("nk", "Wurden alle wesentlichen Nichtkonformitäten geschlossen?", J, "Bewertung der Nachweise"),
    ("frist_ref", "Überwachungsaudits – Dokumente/Referenzen", T, "Bewertung der Nachweise"),
    ("frist", "Wurden die letzten Überwachungsaudits fristgerecht durchgeführt?", J, "Bewertung der Nachweise"),
    ("qm_dok", "(Q)M-System – Dokument", T, "Bewertung der Nachweise"),
    ("qm_rev", "(Q)M-System – Rev.", T, "Bewertung der Nachweise"),
    ("qm", "Ist ein gültiges dokumentiertes (Q)M-System vorhanden?", J, "Bewertung der Nachweise"),
    ("beschwerden_ref", "Beschwerden – Dokumente/Referenzen", T, "Bewertung der Nachweise"),
    ("beschwerden", "Gibt es ein eingeführtes System zum Umgang mit Beschwerden?", J, "Bewertung der Nachweise"),
    ("programm_ref", "Auditprogramm – Dokumente/Referenzen", T, "Bewertung der Nachweise"),
    ("programm", "Liegt das bisherige Auditprogramm vor?", J, "Bewertung der Nachweise"),
    ("behoerden_ref", "Vereinbarungen mit Behörden – Dokumente/Referenzen", T, "Bewertung der Nachweise"),
    ("behoerden", "Liegen aktuelle Vereinbarungen mit Behörden bzgl. Rechtskonformität vor?", J, "Bewertung der Nachweise"),
    ("empfohlen", "Transfer empfohlen", J, "Ergebnis Pre-Transfer-Review"),
    ("erteilung", "Erteilung des Zertifikats", J, "Ergebnis Pre-Transfer-Review"),
    ("nicht_empfohlen_grund", "Falls der Transfer nicht empfohlen wird: Begründung", A, "Ergebnis Pre-Transfer-Review"),
    ("nvo_bekannt", "Nicht vor Ort: Organisation ist bekannt (bereits Zertifizierungen von TN CERT)", H, "Durchführung des Reviews"),
    ("nvo_kontakt", "Nicht vor Ort: Kontakt zur ausstellenden Stelle, die dem Transfer zugestimmt hat", H, "Durchführung des Reviews"),
    ("nvo_sonstiges", "Nicht vor Ort: Sonstiges", H, "Durchführung des Reviews"),
    ("nvo_sonstiges_text", "Sonstiges (Text)", T, "Durchführung des Reviews"),
    ("vo", "Vor Ort durchgeführt", H, "Durchführung des Reviews"),
    ("vo_begruendung", "Vor Ort – Begründung", T, "Durchführung des Reviews"),
    ("vo_abrechnung", "Auditabrechnung beim Vor-Ort-Besuch erforderlich", H, "Durchführung des Reviews"),
    ("ort_datum", "Ort / Datum (Pre-Transfer-Auditor)", T, "Unterschrift Pre-Transfer-Auditor"),
    ("name_auditor", "Name Pre-Transfer-Auditor", T, "Unterschrift Pre-Transfer-Auditor"),
    ("akzeptiert", "Transfer akzeptiert", J, "Zertifizierungsentscheidung"),
    ("erteilung2", "Erteilung des Zertifikats", J, "Zertifizierungsentscheidung"),
    ("nicht_akzeptiert_grund", "Falls der Transfer nicht akzeptiert wird: Begründung", A, "Zertifizierungsentscheidung"),
    ("ort_datum_freigabe", "Ort / Datum (Freigeber)", T, "Zertifizierungsentscheidung"),
    ("name_freigeber", "Name Freigeber", T, "Zertifizierungsentscheidung"),
]
TYP = {k: t for k, _, t, _ in FELDER}


# ------------------------------------------------------------------ Datenhaltung

def _transfer(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    if a.get("art") != "transfer":
        raise Fehler("Kein Transferaudit.", 404)
    return a


def _item(audit_id: str, kind: str):
    return db.conn().execute("SELECT * FROM items WHERE audit_id=? AND kind=? ORDER BY id", (audit_id, kind)).fetchall()


def _formular(audit_id: str) -> tuple[int | None, dict]:
    r = _item(audit_id, "transfer")
    return (r[0]["id"], db.pj(r[0]["data"], {})) if r else (None, {})


def _formular_speichern(audit_id: str, d: dict) -> None:
    iid, _ = _formular(audit_id)
    with db.tx() as con:
        if iid is None:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, "transfer", db.j(d), 0, db.now(), db.now()))
        else:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), iid, audit_id))
        con.execute("UPDATE audits SET updated_at=? WHERE id=?", (db.now(), audit_id))


def _dateien(audit_id: str) -> list[dict]:
    return [{**db.pj(r["data"], {}), "id": r["id"]} for r in _item(audit_id, "transferdatei")]


def anlegen() -> dict:
    vorlage_sicherstellen()   # leere A00F500 unter Auditvorlagen/TNC/Transferaudit, falls noch keine da ist
    a = audits.create_draft()
    with db.tx() as con:
        con.execute("UPDATE audits SET art='transfer', status='Entwurf' WHERE id=?", (a["id"],))
        db.log(con, a["id"], "Transferaudit angelegt")
    return audits.get_audit(a["id"])


def liste(archiv: bool = False) -> list[dict]:
    out = []
    for r in db.conn().execute("SELECT * FROM audits WHERE art='transfer' AND archived=? ORDER BY updated_at DESC",
                               (1 if archiv else 0,)).fetchall():
        a = db.audit_dict(r)
        sd = a["stammdaten"]
        _, f = _formular(a["id"])
        dash = dashboard(a["id"], f, _dateien(a["id"]))
        out.append({"id": a["id"], "organisation": sd.get("Organisation") or f.get("firma") or "",
                    "standards": _standards(sd), "updated_at": a["updated_at"], "folder": a.get("folder") or "",
                    "status": a.get("status") or "",
                    "vollstaendig": sum(1 for x in dash if x["ok"] or x["entfaellt"]), "pflicht": len(dash)})
    return out


def _standards(sd: dict) -> str:
    return ", ".join(s for s in (str(sd.get(f"Standard{i}") or "").strip() for i in range(1, 5)) if s and s != "---")


def vorbelegung(a: dict) -> dict:
    """Werte aus den Stammdaten (Beauftragung), solange das Feld im Formular nicht selbst gesetzt wurde."""
    sd = a["stammdaten"]
    from . import standorte
    try:
        orte = "\n".join(standorte.anzeige(s) for s in standorte.liste(sd)) if sd.get("Standorte") else ""
    except Exception:
        orte = ""
    ich = str(config.load().get("ich") or "").strip()
    return {
        "firma": sd.get("Organisation") or "", "auftragsnummer": sd.get("Auftragsnummer") or "",
        "za": sd.get("ZA1") or "", "auditbeauftragter": sd.get("Auditbeauftragter") or "",
        "pre_auditor": ich or sd.get("Auditleiter") or "", "regelwerk": _standards(sd), "standards": _standards(sd),
        "auditsprache": sd.get("Sprache") or "",
        "geltungsbereich": sd.get("Vorgabe_Geltungsbereich") or sd.get("Geltungsbereich1") or "",
        "iaf": sd.get("Vorgabe_EAC") or sd.get("EAC1") or "", "standorte": orte or sd.get("Standort") or "",
        "name_auditor": ich or sd.get("Auditleiter") or "",
    }


def werte(a: dict) -> dict:
    _, f = _formular(a["id"])
    vb = vorbelegung(a)
    gespeichert = f.get("werte") or {}
    return {k: (gespeichert[k] if k in gespeichert else vb.get(k, "")) for k, *_ in FELDER}


def dashboard(audit_id: str, f: dict | None = None, dateien: list | None = None) -> list[dict]:
    if f is None:
        _, f = _formular(audit_id)
    dateien = _dateien(audit_id) if dateien is None else dateien
    w = f.get("werte") or {}
    vor_ort = bool(w.get("vo") or w.get("vo_abrechnung"))
    out = []
    belege = db.conn().execute("SELECT COUNT(*) FROM items WHERE audit_id=? AND kind='beleg'", (audit_id,)).fetchone()[0]
    for k, label in PFLICHT:
        zu = [d for d in dateien if d.get("kategorie") == k]
        if k == "abrechnung" and belege:
            zu = zu + [{"name": f"{belege} Beleg(e) in der Auditabrechnung"}]
        out.append({"kategorie": k, "label": label, "dateien": [d.get("name") for d in zu], "ok": bool(zu),
                    "entfaellt": k == "abrechnung" and not vor_ort and not zu})
    return out


def ordner(audit_id: str, anlegen_: bool = True) -> Path | None:
    a = _transfer(audit_id)
    if a.get("folder"):
        p = Path(a["folder"])
        if p.is_dir() or not anlegen_:
            return p
        p.mkdir(parents=True, exist_ok=True)
        return p
    if not anlegen_:
        return None
    sd = a["stammdaten"]
    root = config.expand(audits.cfg()["audit_ablage"])
    org = audits.safe_name(sd.get("Organisation") or "Transferaudit ohne Organisation")
    base = root / org / f"{date.today().year}_Transferaudit"
    p, i = base, 2
    while p.exists() and not ((p / audits.MANAGED_DIR / "audit-id").is_file()
                              and (p / audits.MANAGED_DIR / "audit-id").read_text(encoding="utf-8").strip() == audit_id):
        p = base.parent / f"{base.name} ({i})"
        i += 1
    (p / audits.MANAGED_DIR).mkdir(parents=True, exist_ok=True)
    (p / audits.MANAGED_DIR / "audit-id").write_text(audit_id, encoding="utf-8")
    with db.tx() as con:
        con.execute("UPDATE audits SET folder=?, updated_at=? WHERE id=?", (str(p), db.now(), audit_id))
        db.log(con, audit_id, "Transferordner angelegt", str(p))
    return p


def uebersicht(audit_id: str) -> dict:
    a = _transfer(audit_id)
    _, f = _formular(audit_id)
    dateien = _dateien(audit_id)
    return {"audit": {"id": a["id"], "stammdaten": a["stammdaten"], "folder": a.get("folder"), "status": a["status"]},
            "felder": [{"key": k, "label": l, "typ": t, "abschnitt": s} for k, l, t, s in FELDER],
            "werte": werte(a), "vorbelegung": vorbelegung(a), "dateien": dateien,
            "dashboard": dashboard(audit_id, f, dateien), "kategorien": KATEGORIEN,
            "vorlage": str((vorlage_sicherstellen() and vorlage_pfad()) or vorlage_pfad() or ""), "ausgabe": f.get("ausgabe") or {},
            "begruendung_eingabe": f.get("begruendung_eingabe") or "",
            "konflikte": f.get("konflikte") or [], "herkunft": f.get("herkunft") or {}}


def werte_speichern(audit_id: str, neu: dict) -> dict:
    a = _transfer(audit_id)
    with audits.audit_lock(audit_id):
        iid, f = _formular(audit_id)
        w = dict(f.get("werte") or {})
        for k, v in (neu or {}).items():
            if k not in TYP:
                continue
            w[k] = bool(v) if TYP[k] == H else ("" if v is None else str(v).strip() if TYP[k] != A else str(v))
        if w.get("firma") and not a["stammdaten"].get("Organisation"):
            sd = {**a["stammdaten"], "Organisation": w["firma"]}
            with db.tx() as con:
                con.execute("UPDATE audits SET stammdaten=? WHERE id=?", (db.j(sd), audit_id))
        _formular_speichern(audit_id, {**f, "werte": w})
    return uebersicht(audit_id)


# ------------------------------------------------------------------ KI-Feld „Begründung des Antrages“ (Ben, 14.12.2026)

BEGRUENDUNG_STANDARD = (
    "Formuliere aus der Eingabe des Auditors die Begründung des Antrages auf Transfer des Zertifikates für die "
    "Checkliste zum Zertifikatstransfer: neutral, sachlich, fachgerecht und normkonform (ISO/IEC 17021-1, IAF MD 2), "
    "in der dritten Person, 1–4 Sätze. Nur Gründe, die in der Eingabe stehen; keine Wertung der bisherigen "
    "Zertifizierungsstelle, keine Namen von Personen. Nichts erfinden.")


def begruendung_formulieren(audit_id: str, text: str) -> dict:
    """Eingabe des Auditors → neutraler, fachgerechter Text (Einsatzfall transfer_begruendung). Die Eingabe bleibt
    gespeichert („Eingabe wiederherstellen“)."""
    from . import ki
    a = _transfer(audit_id)
    text = str(text or "").strip()
    if not text:
        raise Fehler("Bitte zuerst Text zur Begründung eingeben.")
    w = werte(a)
    kontext = {"Organisation": w.get("firma"), "Standards": w.get("standards") or w.get("regelwerk"),
               "Bisherige Zertifizierungsstelle": w.get("ausgestellt_von")}
    ktext = "\n".join(f"{k}: {v}" for k, v in kontext.items() if str(v or "").strip())
    anweisung = ki.prompt("transfer_begruendung") or BEGRUENDUNG_STANDARD
    prompt = (f"{anweisung}\n\n" + (f"KONTEXT:\n{ktext}\n\n" if ktext else "") + f"EINGABE DES AUDITORS:\n{text}\n\n"
              'Gib nur den fertigen Text zurück. JSON-Format: {"text": "..."}')
    try:
        r = ki.frage(ki.system(), prompt, "transfer_begruendung", ki.SCHEMA_TEXT)
    except ki.KiFehler as e:
        raise Fehler(str(e), 502)
    out = str((r or {}).get("text") or "").strip()
    if not out:
        raise Fehler("Die KI hat keinen Text geliefert.", 502)
    with audits.audit_lock(audit_id):
        _, f = _formular(audit_id)
        _formular_speichern(audit_id, {**f, "begruendung_eingabe": text})
    return {**werte_speichern(audit_id, {"begruendung": out}), "text": out, "eingabe": text}


# ------------------------------------------------------------------ Vorschau zum Bearbeiten im Dokument

MARKE = "\u27e6{}\u27e7"                       # ⟦schlüssel⟧ an der Stelle eines Textwerts
_MARKE_RE = re.compile("\u27e6([a-z0-9_]+)\u27e7")


def vorschau(audit_id: str) -> dict:
    """A00F500 wie bei „PDF erzeugen“ ausfüllen, aber an jeder Stelle eines Werts eine Marke setzen; die
    Oberfläche macht daraus Eingabefelder (Arbeiten direkt in der Dokumentvorschau wie beim normalen Audit)."""
    from . import vorschau as vs
    from html import escape
    a = _transfer(audit_id)
    vorlage = vorlage_pfad()
    if not vorlage:
        raise Fehler(f"Die Vorlage {VORLAGE} wurde im Vorlagenordner nicht gefunden – bitte im Transferaudit ablegen.", 409)
    w = werte(a)
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        ziel = td / "vorschau.docx"
        ausfuellen(_als_docx(vorlage, td), ziel, w, markieren=True)
        html = vs.html(ziel)
    vs._cache.clear()   # temporäre Datei – nichts aufheben

    def ersetzen(m):
        k = m.group(1)
        return f'<span class="ff tr-ff" data-trf="{escape(k)}"></span>' if k in TYP else m.group(0)
    return {"html": _MARKE_RE.sub(ersetzen, html), "werte": w}


# ------------------------------------------------------------------ Dateien

def kategorie_raten(name: str, text: str = "") -> str:
    s = f"{name} {text[:3000]}".lower()
    for k, m in _MUSTER:
        if re.search(m, Path(name).stem.lower()):
            return k
    for k, m in _MUSTER:
        if re.search(m, s):
            return k
    return "sonstiges"


def _pdf_text(roh: bytes) -> str:
    try:
        import io
        import pdfplumber
        with pdfplumber.open(io.BytesIO(roh)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages[:2])
    except Exception:
        return ""


def _ablegen(audit_id: str, name: str, roh: bytes, kategorie: str = "") -> dict:
    name = Path(str(name or "datei")).name
    if not name or name.startswith("."):
        raise Fehler("Ungültiger Dateiname.")
    ziel = ordner(audit_id) / UNTERORDNER
    ziel.mkdir(exist_ok=True)
    p, i = ziel / name, 2
    while p.exists():
        p = ziel / f"{Path(name).stem} ({i}){Path(name).suffix}"
        i += 1
    with open(p, "xb") as fh:
        fh.write(roh)
    kat = kategorie or kategorie_raten(name, _pdf_text(roh) if name.lower().endswith(".pdf") else "")
    d = {"name": p.name, "datei": p.relative_to(ordner(audit_id)).as_posix(), "kategorie": kat, "abgelegt": db.now()}
    with db.tx() as con:
        cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                          (audit_id, "transferdatei", db.j(d), 0, db.now(), db.now()))
        db.log(con, audit_id, "Transferunterlage abgelegt", f"{p.name} → {KATEGORIEN.get(kat, kat)}")
    return {**d, "id": cur.lastrowid}


def beauftragung(audit_id: str, datei: dict) -> dict:
    """Beauftragung auslesen (wie beim Audit), Stammdaten übernehmen und die Datei als Pflichtdokument ablegen."""
    _transfer(audit_id)
    roh = base64.b64decode(datei.get("daten") or "")
    name = Path(str(datei.get("name") or "Beauftragung")).name
    kand, notes = extract.extract(name, roh, config.field_defs())
    kand = audits.standards_zuordnen(audit_id, kand)
    res = audits.apply_candidates(audit_id, kand, notes)
    abgelegt = _ablegen(audit_id, name, roh, "beauftragung")
    return {"uebernommen": res.get("uebernommen", []), "hinweise": notes, "datei": abgelegt, **uebersicht(audit_id)}


def dateien_ablegen(audit_id: str, dateien: list[dict]) -> dict:
    """Unterlagen ablegen und gleich auslesen: belegte Angaben gehen in leere Felder der A00F500, abweichende Angaben
    werden als Konflikt zur Bestätigung angezeigt (Ben, 20.12.2026)."""
    _transfer(audit_id)
    neu, ergebnis = [], {"uebernommen": [], "konflikte": [], "hinweise": []}
    for f in dateien or []:
        roh = base64.b64decode(f.get("daten") or "")
        d = _ablegen(audit_id, f.get("name"), roh)
        neu.append(d)
        e = unterlage_auswerten(audit_id, d, roh)
        for k in ergebnis:
            ergebnis[k] += e[k]
    return {"neu": neu, "auslesen": ergebnis, **uebersicht(audit_id)}


# ------------------------------------------------------------------ Angaben aus den Unterlagen (Ben, 20.12.2026)

def _leer(k: str, v) -> bool:
    return (not v) if TYP.get(k) == H else not str(v or "").strip()


def _gleich(k: str, a, b) -> bool:
    if TYP.get(k) == H:
        return bool(a) == bool(b)
    if TYP.get(k) == D:
        from .transfer_auslesen import _datum
        return _datum(a) == _datum(b) != ""
    n = lambda x: re.sub(r"[\s,;.]+", " ", str(x or "")).strip().lower()
    return n(a) == n(b)


def unterlage_auswerten(audit_id: str, datei: dict, roh: bytes | None = None) -> dict:
    """Eine abgelegte Unterlage auslesen (transfer_auslesen) und die Angaben anwenden."""
    from . import transfer_auslesen
    if roh is None:
        roh = datei_pfad(audit_id, int(datei["id"])).read_bytes()
    try:
        r = transfer_auslesen.auslesen(datei.get("kategorie") or "", datei.get("name") or "", roh, KATEGORIEN)
    except Exception as e:   # Auslesen darf das Ablegen nie verhindern
        print(f"Transferunterlage auslesen: {e}")
        return {"uebernommen": [], "konflikte": [], "hinweise": [f"{datei.get('name')}: Auslesen fehlgeschlagen ({e})."]}
    for x in r["angaben"]:
        x["quelle"] = datei.get("name") or ""
        x["datei_id"] = datei.get("id")
    e = vorschlaege_anwenden(audit_id, r["angaben"])
    e["hinweise"] = r["hinweise"] + e["hinweise"]
    return e


def vorschlaege_anwenden(audit_id: str, angaben: list[dict]) -> dict:
    """Leeres Feld → übernehmen (Herkunft wird gemerkt). Feld mit anderem Wert (eigene Eingabe, Stammdaten oder andere
    Unterlage) → Konflikt, nichts wird überschrieben, bis Ben bestätigt. Referenzen (Dateinamen) werden angehängt."""
    a = _transfer(audit_id)
    labels = {k: l for k, l, *_ in FELDER}
    with audits.audit_lock(audit_id):
        iid, f = _formular(audit_id)
        w = dict(f.get("werte") or {})
        aktuell = {**werte(a), **w}
        herkunft = dict(f.get("herkunft") or {})
        konflikte = list(f.get("konflikte") or [])
        uebernommen, neue_konflikte = [], []
        for x in angaben:
            k, wert = x.get("feld"), x.get("wert")
            if k not in TYP or wert in (None, ""):
                continue
            if TYP[k] == H:
                wert = bool(wert)
            alt = aktuell.get(k)
            q = {"quelle": x.get("quelle", ""), "beleg": x.get("beleg", ""), "art": x.get("art", "")}
            if x.get("art") == "referenz" and k.endswith("_ref"):
                teile = [t.strip() for t in str(alt or "").split(";") if t.strip()]
                if str(wert) not in teile:
                    w[k] = aktuell[k] = "; ".join(teile + [str(wert)])
                    herkunft[k] = q
                    uebernommen.append({"feld": k, "label": labels[k], "wert": w[k], **q})
                continue
            if _gleich(k, alt, wert):
                herkunft.setdefault(k, q)
                continue
            if _leer(k, alt):
                w[k] = aktuell[k] = wert
                herkunft[k] = q
                uebernommen.append({"feld": k, "label": labels[k], "wert": wert, **q})
                continue
            if any(c["feld"] == k and _gleich(k, c["neu"], wert) for c in konflikte):
                continue
            c = {"id": uuid.uuid4().hex[:10], "feld": k, "label": labels[k], "alt": alt, "neu": wert, **q,
                 "alt_quelle": (herkunft.get(k) or {}).get("quelle") or ("Stammdaten/Beauftragung" if k not in w else "eigene Eingabe")}
            konflikte.append(c)
            neue_konflikte.append(c)
        # Haken der Auditberichte folgen ihrem Datum
        for typ in ("rz", "ue1", "ue2"):
            if w.get(f"{typ}_datum") and not w.get(typ) and herkunft.get(f"{typ}_datum"):
                w[typ] = True
                herkunft[typ] = herkunft[f"{typ}_datum"]
        _formular_speichern(audit_id, {**f, "werte": w, "herkunft": herkunft, "konflikte": konflikte})
        if uebernommen or neue_konflikte:
            with db.tx() as con:
                db.log(con, audit_id, "Transferunterlagen ausgelesen",
                       f"{len(uebernommen)} Angabe(n) übernommen, {len(neue_konflikte)} Konflikt(e)")
    return {"uebernommen": uebernommen, "konflikte": neue_konflikte, "hinweise": []}


def konflikt_entscheiden(audit_id: str, kid: str, aktion: str) -> dict:
    """aktion „uebernehmen“: Wert aus der Unterlage eintragen; „behalten“: bisherigen Wert lassen."""
    if aktion not in ("uebernehmen", "behalten"):
        raise Fehler("Unbekannte Aktion.")
    _transfer(audit_id)
    with audits.audit_lock(audit_id):
        _, f = _formular(audit_id)
        konflikte = list(f.get("konflikte") or [])
        c = next((x for x in konflikte if x.get("id") == kid), None)
        if not c:
            raise Fehler("Konflikt nicht gefunden.", 404)
        konflikte.remove(c)
        w, herkunft = dict(f.get("werte") or {}), dict(f.get("herkunft") or {})
        if aktion == "uebernehmen":
            w[c["feld"]] = c["neu"]
            herkunft[c["feld"]] = {"quelle": c.get("quelle", ""), "beleg": c.get("beleg", ""), "art": c.get("art", "")}
            # andere offene Konflikte zum selben Feld mit demselben Wert sind damit erledigt
            konflikte = [x for x in konflikte if not (x["feld"] == c["feld"] and _gleich(c["feld"], x["neu"], c["neu"]))]
        _formular_speichern(audit_id, {**f, "werte": w, "herkunft": herkunft, "konflikte": konflikte})
        with db.tx() as con:
            db.log(con, audit_id, "Konflikt Transferunterlagen", f"{c['label']}: " +
                   (f"übernommen aus {c.get('quelle')}" if aktion == "uebernehmen" else "bisheriger Wert behalten"))
    return uebersicht(audit_id)


def neu_auslesen(audit_id: str) -> dict:
    """Alle Transferunterlagen noch einmal auslesen (z. B. nach geänderter Zuordnung oder KI-Auswahl)."""
    _transfer(audit_id)
    ergebnis = {"uebernommen": [], "konflikte": [], "hinweise": []}
    for d in _dateien(audit_id):
        try:
            e = unterlage_auswerten(audit_id, d)
        except Fehler as x:
            e = {"uebernommen": [], "konflikte": [], "hinweise": [f"{d.get('name')}: {x}"]}
        for k in ergebnis:
            ergebnis[k] += e[k]
    return {"auslesen": ergebnis, **uebersicht(audit_id)}


def datei_aendern(audit_id: str, iid: int, kategorie: str) -> dict:
    if kategorie not in KATEGORIEN:
        raise Fehler("Unbekannte Kategorie.")
    r = db.conn().execute("SELECT data FROM items WHERE id=? AND audit_id=? AND kind='transferdatei'", (iid, audit_id)).fetchone()
    if not r:
        raise Fehler("Datei nicht gefunden.", 404)
    d = {**db.pj(r["data"], {}), "kategorie": kategorie}
    with db.tx() as con:
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), iid, audit_id))
    try:
        e = unterlage_auswerten(audit_id, {**d, "id": iid})
    except Fehler as x:
        e = {"uebernommen": [], "konflikte": [], "hinweise": [str(x)]}
    return {"auslesen": e, **uebersicht(audit_id)}


def datei_pfad(audit_id: str, iid: int) -> Path:
    r = db.conn().execute("SELECT data FROM items WHERE id=? AND audit_id=? AND kind='transferdatei'", (iid, audit_id)).fetchone()
    if not r:
        raise Fehler("Datei nicht gefunden.", 404)
    folder = ordner(audit_id, anlegen_=False)
    p = folder / db.pj(r["data"], {}).get("datei", "") if folder else None
    if not p or not p.is_file() or not audits.inside(folder, p):
        raise Fehler("Die Datei ist nicht mehr vorhanden.", 404)
    return p


def datei_entfernen(audit_id: str, iid: int) -> dict:
    """Aus der Liste nehmen; die Datei wird nicht gelöscht, sondern nach .auditmanager/entfernt verschoben."""
    r = db.conn().execute("SELECT data FROM items WHERE id=? AND audit_id=? AND kind='transferdatei'", (iid, audit_id)).fetchone()
    if not r:
        raise Fehler("Datei nicht gefunden.", 404)
    d = db.pj(r["data"], {})
    folder = ordner(audit_id, anlegen_=False)
    if folder and d.get("datei"):
        p = folder / d["datei"]
        if p.is_file() and audits.inside(folder, p):
            ziel = folder / audits.MANAGED_DIR / "entfernt" / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            ziel.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(ziel / p.name))
    with db.tx() as con:
        con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (iid, audit_id))
        db.log(con, audit_id, "Transferunterlage entfernt", d.get("name", ""))
    return uebersicht(audit_id)


# ------------------------------------------------------------------ Vorlage A00F500 füllen

TRANSFER_ORDNER = "Transferaudit"   # Unterordner des TNC-Vorlagenordners (Ben, 20.12.2026)
MITGELIEFERT = Path(__file__).resolve().parent / "vorlagen" / f"{VORLAGE}.docx"


def vorlagen_ordner() -> Path:
    """Ablage der Transfer-Vorlage unter den Auditvorlagen: <TNC-Vorlagen>/Transferaudit (Ben, 20.12.2026)."""
    return audits.template_root("TNC") / TRANSFER_ORDNER


def _kandidaten(ordner: Path, rekursiv: bool = False) -> list[Path]:
    if not ordner.is_dir():
        return []
    it = ordner.rglob(f"{VORLAGE}*") if rekursiv else ordner.glob(f"{VORLAGE}*")
    out = [p for p in it if p.is_file() and p.suffix.lower() in (".docx", ".dotx")
           and not any(t.startswith(("~$", ".")) for t in p.relative_to(ordner).parts)
           and "sicherungen" not in p.relative_to(ordner).parts[:-1]]
    # deutsche Fassung (A00F500 ohne „e“) bevorzugen
    out.sort(key=lambda p: (bool(re.match(rf"{VORLAGE}e", p.name, re.I)), len(p.name), p.name))
    return out


def vorlage_sicherstellen() -> Path | None:
    """Liegt unter den Auditvorlagen (TNC/Transferaudit) noch keine A00F500, wird eine neben dem Programm liegende leere
    Vorlage (app/vorlagen/A00F500.docx – nicht im Repository, echte Vorlagen gehören nicht hinein) dorthin gelegt – so zieht jedes neue Transferaudit sie automatisch an (Ben, 20.12.2026). Eine vorhandene
    Vorlage wird nie überschrieben. Ohne erreichbaren Vorlagenordner bleibt es bei der Suche in vorlage_pfad()."""
    try:
        ordner = vorlagen_ordner()
        if _kandidaten(ordner):
            return _kandidaten(ordner)[0]
        if not MITGELIEFERT.is_file() or not ordner.parent.is_dir():
            return None
        ordner.mkdir(exist_ok=True)
        ziel = ordner / MITGELIEFERT.name
        tmp = ziel.with_name(ziel.name + ".tmp")
        shutil.copyfile(MITGELIEFERT, tmp)
        tmp.replace(ziel)
        return ziel
    except OSError as e:
        print(f"Transfer-Vorlage ablegen: {e}")
        return None


def vorlage_pfad() -> Path | None:
    """Reihenfolge: Auditvorlagen/TNC/Transferaudit, übriger TNC-Vorlagenordner (alte Ablage), in der App abgelegte
    Vorlage (Datenordner/vorlagen-transfer), zuletzt die mitgelieferte leere Vorlage."""
    kandidaten: list[Path] = []
    try:
        kandidaten += _kandidaten(vorlagen_ordner())
        root = audits.template_root()
        if root.is_dir():
            kandidaten += [p for p in _kandidaten(root, rekursiv=True) if p not in kandidaten]
    except Exception:
        pass
    kandidaten += _kandidaten(config.data_dir() / "vorlagen-transfer")
    if MITGELIEFERT.is_file():
        kandidaten.append(MITGELIEFERT)
    return kandidaten[0] if kandidaten else None


def vorlage_ablegen(datei: dict) -> dict:
    """Neue A00F500 aus der App: geht in die Auditvorlagen (TNC/Transferaudit), sonst in den Datenordner.
    Eine vorhandene Fassung wird vorher gesichert."""
    name = Path(str(datei.get("name") or "")).name
    if not re.match(VORLAGE, name, re.I) or Path(name).suffix.lower() not in (".docx", ".dotx"):
        raise Fehler(f"Bitte die Word-Vorlage {VORLAGE} (.docx/.dotx) ablegen.")
    roh = base64.b64decode(datei.get("daten") or "")
    ziel = config.data_dir() / "vorlagen-transfer"
    try:
        if vorlagen_ordner().parent.is_dir():
            ziel = vorlagen_ordner()
    except Exception:
        pass
    ziel.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:   # erst prüfen, dann ablegen
        probe = Path(td) / f"{VORLAGE}{Path(name).suffix.lower()}"
        probe.write_bytes(roh)
        _pruefen(probe)
    p = ziel / f"{VORLAGE}{Path(name).suffix.lower()}"
    sicherungen = ziel / ".sicherungen"
    for alt in _kandidaten(ziel):   # andere Fassungen in derselben Ablage hätten sonst weiter Vorrang
        wordsync.backup_file(alt, sicherungen, alt.name)
        if alt != p:
            alt.unlink()
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(roh)
    tmp.replace(p)
    return {"vorlage": str(p)}


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"


def _txt(el) -> str:
    return "".join(x.text or "" for x in el.iter(W + "t"))


def _zellen(tr) -> list:
    return list(tr.iter(W + "tc"))


def _tabellen(body) -> list:
    return [t for t in body.iter(W + "tbl")]


def _tabelle(body, muster: str):
    for t in _tabellen(body):
        if re.search(muster, _txt(t), re.I):
            return t
    return None


def _zeile(tbl, muster: str):
    for tr in tbl.findall(W + "tr"):
        z = _zellen(tr)
        if z and re.search(muster, _txt(z[0]), re.I):
            return tr
    return None


def _haken(tr) -> list:
    return [s for s in tr.iter(W + "sdt") if s.find(f"{W}sdtPr/{W14}checkbox") is not None]


def _ankreuzen(sdt, an: bool) -> None:
    cb = sdt.find(f"{W}sdtPr/{W14}checkbox")
    c = cb.find(W14 + "checked")
    if c is None:
        c = cb.makeelement(W14 + "checked", {})
        cb.insert(0, c)
    c.set(W14 + "val", "1" if an else "0")
    st = cb.find(W14 + ("checkedState" if an else "uncheckedState"))
    zeichen = chr(int(st.get(W14 + "val"), 16)) if st is not None and st.get(W14 + "val") else ("☒" if an else "☐")
    inhalt = sdt.find(W + "sdtContent")
    ts = list(inhalt.iter(W + "t")) if inhalt is not None else []
    if ts:
        ts[0].text = zeichen
        for t in ts[1:]:
            t.text = ""


def _kennung(sdt, tag: str) -> None:
    """Nur für die Vorschau: Kontrollkästchen mit dem Schlüssel des Felds kennzeichnen."""
    pr = sdt.find(W + "sdtPr")
    t = pr.find(W + "tag")
    if t is None:
        t = pr.makeelement(W + "tag", {})
        pr.append(t)
    t.set(W + "val", tag)


def _jn(tr, wert: str, versatz: int = 0) -> None:
    h = _haken(tr)[versatz:versatz + 2]
    if len(h) == 2 and wert in ("ja", "nein"):
        _ankreuzen(h[0], wert == "ja")
        _ankreuzen(h[1], wert == "nein")


def _run(vorbild_p, text: str):
    """Neuer Lauf mit der Schrift des ersten Laufs im Absatz (bzw. der Absatzmarke)."""
    r = vorbild_p.makeelement(W + "r", {})
    rpr = None
    for x in vorbild_p.iter(W + "r"):
        rpr = x.find(W + "rPr")
        if rpr is not None:
            break
    if rpr is None:
        ppr = vorbild_p.find(W + "pPr")
        rpr = ppr.find(W + "rPr") if ppr is not None else None
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    for i, zeile in enumerate(str(text).split("\n")):
        if i:
            r.append(r.makeelement(W + "br", {}))
        t = r.makeelement(W + "t", {})
        t.text = zeile
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        r.append(t)
    return r


def _in_absatz(p, text: str) -> None:
    if not text:
        return
    p.append(_run(p, text))
    if "\n" in str(text):   # Blocksatz zöge Zeilen mit Umbruch auseinander
        ppr = p.find(W + "pPr")
        if ppr is None:
            ppr = p.makeelement(W + "pPr", {})
            p.insert(0, ppr)
        jc = ppr.find(W + "jc")
        if jc is None:
            jc = ppr.makeelement(W + "jc", {})
            vor = ppr.find(W + "rPr")
            (vor.addprevious(jc) if vor is not None else ppr.append(jc))
        jc.set(W + "val", "left")


def _unten(tc) -> None:
    """Zelle unten ausrichten (Name über der Unterschriftslinie)."""
    tcpr = tc.find(W + "tcPr")
    if tcpr is None:
        tcpr = tc.makeelement(W + "tcPr", {})
        tc.insert(0, tcpr)
    va = tcpr.find(W + "vAlign")
    if va is None:
        va = tcpr.makeelement(W + "vAlign", {})
        tcpr.append(va)
    va.set(W + "val", "bottom")


def _zelle_setzen(tc, text: str, wo: str = "erster_leerer") -> None:
    """Text in eine Zelle: in den ersten leeren Absatz (Hinweistexte bleiben stehen), sonst als neuer Absatz."""
    if not text:
        return
    ps = tc.findall(W + "p")
    if wo == "letzter":
        ps = list(reversed(ps))
    for p in ps:
        if not _txt(p).strip() and p.find(f".//{W}sdt") is None:
            _in_absatz(p, text)
            return
    neu = copy.deepcopy(ps[0] if wo != "letzter" else ps[0])
    for x in list(neu):
        if x.tag != W + "pPr":
            neu.remove(x)
    (tc.findall(W + "p") or [tc])[-1].addnext(neu)
    _in_absatz(neu, text)


def _absatz_ersetzen(p, text: str) -> None:
    rs = [x for x in p if x.tag == W + "r"]
    vor = copy.deepcopy(p)
    for r in rs:
        p.remove(r)
    p.append(_run(vor, text))


def _de(v: str) -> str:
    try:
        return datetime.strptime(str(v), "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        return str(v or "")


def ausfuellen(src: Path, ziel: Path, w: dict, markieren: bool = False) -> list[str]:
    """Kopie der Vorlage füllen; gibt Hinweise zu nicht gefundenen Stellen zurück.
    markieren: für die Vorschau statt der Textwerte Marken ⟦schlüssel⟧ setzen und die Kontrollkästchen mit
    „TR:schlüssel[=ja|nein]“ kennzeichnen."""
    from docx import Document
    doc = Document(str(src))
    body = doc.element.body
    fehlt = []

    def tab(m):
        t = _tabelle(body, m)
        if t is None:
            fehlt.append(m)
        return t

    def wert(k):
        if markieren and TYP.get(k) in (T, A, D):
            return MARKE.format(k)
        return echt(k)

    def echt(k):
        v = w.get(k)
        return _de(v) if TYP.get(k) == D else ("" if v is None or v is False else str(v))

    def jn(tr, k, versatz=0):
        _jn(tr, echt(k), versatz)
        if markieren:
            h = _haken(tr)[versatz:versatz + 2]
            if len(h) == 2:
                _kennung(h[0], f"TR:{k}=ja")
                _kennung(h[1], f"TR:{k}=nein")

    def haken(sdt, k):
        _ankreuzen(sdt, bool(w.get(k)))
        if markieren:
            _kennung(sdt, f"TR:{k}")

    t = tab(r"^\s*Firmenname")
    if t is not None:
        trs = t.findall(W + "tr")
        for tr, paare in zip(trs, [[(1, "firma")], [(1, "auftragsnummer"), (3, "za")], [(1, "auditbeauftragter")]]):
            z = _zellen(tr)
            for i, k in paare:
                if i < len(z):
                    _zelle_setzen(z[i], wert(k))
    t = tab(r"^\s*Pre-Transfer-Auditor")
    if t is not None:
        trs = t.findall(W + "tr")
        for tr, paare in zip(trs, [[(1, "pre_auditor"), (3, "regelwerk")], [(1, "datum_review"), (3, "auditsprache")],
                                   [(1, "unabhaengigkeit")]]):
            z = _zellen(tr)
            for i, k in paare:
                if i < len(z):
                    _zelle_setzen(z[i], wert(k))
    t = tab(r"Von der Organisation einzureichende")
    if t is not None:
        zeilen = [  # (Muster der Zeile, Textfeld Spalte 2, Ja/Nein-Feld)
            (r"^Begründung des Antrages", "begruendung", None),
            (r"^Auf welche Zertifizierungsstandards", "standards", None),
            (r"^Bestätigung, dass die Zertifizierung", "akkr_ref", "akkr"),
            (r"^Bestätigung, dass der akkreditierte", "mla_ref", "mla"),
            (r"^Derzeitiger Geltungsbereich", "geltungsbereich", None),
            (r"^IAF", "iaf", None),
            (r"^Gibt es Ausschlüsse", "ausschluesse_text", "ausschluesse"),
            (r"^Ist das derzeitige Zertifikat gültig", "zert_gueltig_ref", "zert_gueltig"),
            (r"^ausgestellt von", "ausgestellt_von", None),
            (r"^gültig bis", "gueltig_bis", None),
            (r"^Für welche Standorte", "standorte", None),
            (r"^Wurden alle wesentlichen", "nk_ref", "nk"),
            (r"^Wurden die letzten Überwachungsaudits", "frist_ref", "frist"),
            (r"^Ist ein gültiges dokumentiertes", None, "qm"),
            (r"^Gibt es ein eingeführtes System", "beschwerden_ref", "beschwerden"),
            (r"^Liegt das bisherige Auditprogramm", "programm_ref", "programm"),
            (r"^Liegen aktuelle Vereinbarungen", "behoerden_ref", "behoerden"),
        ]
        for m, tk, jk in zeilen:
            tr = _zeile(t, m)
            if tr is None:
                fehlt.append(m)
                continue
            z = _zellen(tr)
            if tk and len(z) > 1:
                _zelle_setzen(z[1], wert(tk))
            if jk:
                jn(tr, jk)
        tr = _zeile(t, r"^Ist ein gültiges dokumentiertes")
        if tr is not None and (wert("qm_dok") or wert("qm_rev")):
            for p in _zellen(tr)[1].findall(W + "p"):
                if re.match(r"\s*Dokument", _txt(p)):
                    _absatz_ersetzen(p, f"Dokument: {wert('qm_dok')}    Rev.: {wert('qm_rev')}")
        tr = _zeile(t, r"^Liegen die Auditberichte")
        if tr is None:
            fehlt.append("Auditberichte der letzten Periode")
        else:
            h = _haken(tr)
            for i, k in enumerate(("rz", "ue1", "ue2")):
                if i < len(h) - 2:
                    haken(h[i], k)
            jn(tr, "berichte", versatz=len(h) - 2)
            berichte = [p for p in _zellen(tr)[1].findall(W + "p") if re.match(r"\s*Bericht", _txt(p))]
            for p, k in zip(berichte, ("rz", "ue1", "ue2")):
                if wert(f"{k}_bericht") or wert(f"{k}_datum"):
                    _absatz_ersetzen(p, f"Bericht: {wert(k + '_bericht')}    Datum: {wert(k + '_datum')}")
    t = tab(r"Die Auswertung der vorgelegten Nachweise")
    if t is not None:
        for m, k in ((r"^Transfer empfohlen", "empfohlen"), (r"^Erteilung des Zertifikats", "erteilung")):
            tr = _zeile(t, m)
            if tr is not None:
                jn(tr, k)
    t = tab(r"^\s*Falls der Transfer nicht empfohlen")
    if t is not None:
        _zelle_setzen(_zellen(t.findall(W + "tr")[0])[1], wert("nicht_empfohlen_grund"))
    t = tab(r"Pre-Transfer-Review wurde nicht vor Ort")
    if t is not None:
        trs = t.findall(W + "tr")
        for tr, k, tk in zip(trs, ("nvo_bekannt", "nvo_kontakt", "nvo_sonstiges", "vo", "vo_abrechnung"),
                             (None, None, "nvo_sonstiges_text", "vo_begruendung", None)):
            h = _haken(tr)
            if h:
                haken(h[0], k)
            if tk and wert(tk):
                z = _zellen(tr)
                p = z[-1].findall(W + "p")[0]
                _in_absatz(p, " " + wert(tk))
    for muster, od, nk in ((r"Name\s*Pre-Transfer-Auditor", "ort_datum", "name_auditor"),
                           (r"Name\s*Freigeber", "ort_datum_freigabe", "name_freigeber")):
        t = tab(muster)
        if t is not None:
            z = _zellen(t.findall(W + "tr")[0])
            if len(z) >= 3:
                _zelle_setzen(z[0], wert(od), "letzter")
                _zelle_setzen(z[2], wert(nk), "letzter")
                if echt(nk):
                    _unten(z[2])
    t = tab(r"Transfer akzeptiert")
    if t is not None:
        for m, k in ((r"^Transfer akzeptiert", "akzeptiert"), (r"^Erteilung des Zertifikats", "erteilung2")):
            tr = _zeile(t, m)
            if tr is not None:
                jn(tr, k)
    t = tab(r"^\s*Falls der Transfer nicht akzeptiert")
    if t is not None:
        _zelle_setzen(_zellen(t.findall(W + "tr")[0])[1], wert("nicht_akzeptiert_grund"))
    doc.save(str(ziel))
    return fehlt


def _pruefen(p: Path) -> None:
    with tempfile.TemporaryDirectory() as td:
        src = _als_docx(p, Path(td))
        fehlt = ausfuellen(src, Path(td) / "probe.docx", {})
    if fehlt:
        raise Fehler(f"Die Vorlage {p.name} passt nicht zum bekannten Aufbau von {VORLAGE} (nicht gefunden: {', '.join(fehlt[:4])}).")


def _als_docx(p: Path, td: Path) -> Path:
    if p.suffix.lower() == ".dotx":
        t = td / "vorlage.docx"
        wordsync.dotx_to_docx(p, t)
        return t
    return p


def erzeugen(audit_id: str, modus: str = "") -> dict:
    """A00F500 ausfüllen und als PDF ausgeben. modus "ersetzen": eine in Word geänderte Fassung trotzdem ersetzen
    (vorher gesichert)."""
    from . import pdfexport
    a = _transfer(audit_id)
    vorlage = vorlage_pfad()
    if not vorlage:
        raise Fehler(f"Die Vorlage {VORLAGE} wurde im Vorlagenordner nicht gefunden – bitte im Transferaudit ablegen.", 409)
    w = werte(a)
    with audits.audit_lock(audit_id):
        folder = ordner(audit_id)
        _, f = _formular(audit_id)
        org = audits.safe_name(w.get("firma") or a["stammdaten"].get("Organisation") or "Organisation")
        docx = folder / f"{VORLAGE} - {org}.docx"
        pdf = docx.with_suffix(".pdf")
        vorher = (f.get("ausgabe") or {}).get("hash")
        if docx.exists():
            if wordsync.lock_file(docx):
                raise Fehler(f"{docx.name} ist in Word geöffnet – bitte schließen und erneut versuchen.", 409)
            if vorher and wordsync.file_hash(docx) != vorher and modus != "ersetzen":
                return {"geaendert": True, "name": docx.name}
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            neu = td / "a00f500.docx"
            fehlt = ausfuellen(_als_docx(vorlage, td), neu, w)
            sich = []
            for p in (docx, pdf):
                if p.exists():
                    sich.append(wordsync.backup_file(p, folder / audits.MANAGED_DIR / "sicherungen", p.name).name)
            shutil.copyfile(neu, docx)
        hinweis = ""
        try:
            tmp, weg = pdfexport._konvertieren(docx, f"{uuid.uuid4().hex}.pdf", "format PDF", "pdf")
            shutil.move(str(tmp), str(pdf))
        except Exception as e:
            weg, hinweis = "", f"PDF konnte nicht erzeugt werden: {e}. Das ausgefüllte Word-Dokument liegt im Transferordner."
        _, f = _formular(audit_id)
        f["ausgabe"] = {"docx": docx.name, "pdf": pdf.name if pdf.exists() and not hinweis else "",
                        "hash": wordsync.file_hash(docx), "zeit": db.now()}
        _formular_speichern(audit_id, f)
        # als Pflichtdokument A00F500 vermerken (einmal)
        if not any(d.get("kategorie") == "a00f500" and d.get("erzeugt") for d in _dateien(audit_id)):
            d = {"name": (pdf if f["ausgabe"]["pdf"] else docx).name,
                 "datei": (pdf if f["ausgabe"]["pdf"] else docx).relative_to(folder).as_posix(),
                 "kategorie": "a00f500", "erzeugt": True, "abgelegt": db.now()}
            with db.tx() as con:
                con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (audit_id, "transferdatei", db.j(d), 0, db.now(), db.now()))
        with db.tx() as con:
            db.log(con, audit_id, "A00F500 ausgefüllt" + (" und PDF erzeugt" if f["ausgabe"]["pdf"] else ""),
                   f"{docx.name}" + (f" ({weg})" if weg else "") + (f"; gesichert: {', '.join(sich)}" if sich else ""))
    return {"ok": not hinweis, "docx": docx.name, "pdf": f["ausgabe"]["pdf"], "hinweis": hinweis,
            "nicht_gefunden": fehlt, "ordner": str(folder), **uebersicht(audit_id)}
