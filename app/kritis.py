"""KRITIS-Audit (Prüfung nach § 8a BSIG) – dritte TNC-Auditart neben Audit und Transferaudit (Ben, 18.12.2026).

Stufe 1:
- Anlegen über „Neues Audit → TNC → KRITIS-Audit“ mit Prüfumfang KRITIS, SzA oder KRITIS + SzA
  (Spalte audits.art = 'kritis', audits.variante = Umfang).
- Vorlagen aus dem Unterordner „KRITIS“ des TNC-Vorlagenordners; normale TNC-Audits sehen diesen Ordner nicht.
- Beim Anlegen entstehen im Auditordner „Dokumente BSI“ und „Dokumente TNC“ (Namen wie in den Makros der
  A501-F-202). Jede Vorlage kommt nach den Regeln in config „kritis“ → „zuordnung“ in einen der beiden Ordner;
  die Vorauswahl richtet sich nach dem Prüfumfang.
- Dashboard „KRITIS-Freigabe“: die Pflichtdokumente aus dem Freigabeprotokoll der A501-F-202, je Ordner mit Lampe.
"""
from __future__ import annotations

import base64
import re
import unicodedata
from pathlib import Path

from . import audits, config, db

ART = "kritis"
UMFAENGE = {"kritis": "KRITIS", "sza": "SzA", "kritis_sza": "KRITIS + SzA"}
STANDARD_UMFANG = "kritis"

_STANDARD = {
    "vorlagen_unterordner": "KRITIS",
    "ordner": {"BSI": "Dokumente BSI", "TNC": "Dokumente TNC"},
    # Dateien im KRITIS-Vorlagenordner, die nicht zur Auswahl stehen (Ben, 18.12.2026)
    "ignorieren": ["S5_F050", "Reisekosten-Aufstellung", "Stundenaufteilung"],
    # erste passende Regel gilt; umfang = Prüfumfänge, für die die Vorlage vorausgewählt wird ([] = nur zur Info)
    "zuordnung": [
        {"muster": r"A501-F-202", "ordner": "TNC", "umfang": ["kritis", "sza"], "titel": "Gesamttabelle der Auditdokumentation inkl. Freigabeprotokoll"},
        {"muster": r"A501-F-203", "ordner": "TNC", "umfang": ["kritis"], "titel": "Eigenbewertung (geht vor dem Audit an den Betreiber)"},
        {"muster": r"Eigenbewertung.*SzA", "ordner": "TNC", "umfang": ["sza"], "titel": "Eigenbewertung KRITIS/SzA"},
        {"muster": r"(PD[\s._-]*B|Pr(ü|ue|u)_?fplan).*SzA", "ordner": "BSI", "umfang": ["sza"], "titel": "PD.B Prüfablauf SzA (Excel-Vorlage des BSI)"},
        {"muster": r"PD[\s._-]*B|Pr(ü|ue|u)_?fplan", "ordner": "BSI", "umfang": ["kritis"], "titel": "PD.B Dokumentation des Prüfablaufs (Excel-Vorlage des BSI)"},
        {"muster": r"M(ä|ae|a)ngelliste|PE[\s._-]*A", "ordner": "BSI", "umfang": ["kritis", "sza"], "titel": "PE.A Liste der Sicherheitsmängel (Excel-Vorlage des BSI)"},
        {"muster": r"Nachweisdokument[\s_-]*KI", "ordner": "BSI", "umfang": ["kritis"], "titel": "Nachweisdokument KI (unterschreibt der Betreiber)"},
        {"muster": r"Nachweisdokument.*EnWG", "ordner": "BSI", "umfang": ["sza"], "titel": "Nachweisdokument P* nach § 11 EnWG"},
        {"muster": r"Nachweisdokument[\s_-]*P", "ordner": "BSI", "umfang": ["kritis"], "titel": "Nachweisdokument P"},
        {"muster": r"Selbsterkl", "ordner": "BSI", "umfang": ["kritis", "sza"], "titel": "Selbsterklärung (PS.4 Stelle / PS.5 Person)"},
        {"muster": r"A00F208|Auditabrechnung", "ordner": "TNC", "umfang": ["kritis", "sza"], "titel": "Auditabrechnung (TNC-Vorlage)"},
        {"muster": r"A501-VA|A501-F-300|Verfahrensanweisung|Leistungsbeschreibung", "ordner": "TNC", "umfang": [], "titel": "Nur zur Info (Verfahrensanweisung/Leistungsbeschreibung)"},
    ],
    # Checkliste des Freigabeprotokolls (A501-F-202, Blatt „Freigabeprotokoll“)
    "freigabe": [
        {"gruppe": "BSI", "titel": "PD.A Beschreibung und grafische Darstellung des Geltungsbereichs (vom Kunden)", "muster": r"PD[\s._-]*A\b|Geltungsbereich", "umfang": ["kritis", "sza"]},
        {"gruppe": "BSI", "titel": "PD.B Dokumentation des Prüfablaufs (Excel)", "muster": r"(PD[\s._-]*B|Pr(ü|ue|u)_?fplan|Pr(ü|ue|u)fablauf)(?!.*SzA)", "umfang": ["kritis"]},
        {"gruppe": "BSI", "titel": "PD.B Prüfablauf SzA (Excel)", "muster": r"(PD[\s._-]*B|Pr(ü|ue|u)_?fplan|Pr(ü|ue|u)fablauf).*SzA", "umfang": ["sza"]},
        {"gruppe": "BSI", "titel": "Kombi ISO 27001 (PDF, signiert – nur bei Kombination mit ISO 27001)", "muster": r"Kombi.*27001", "umfang": ["kritis"], "optional": True},
        {"gruppe": "BSI", "titel": "Nachweisdokument KI/KI* (vom Betreiber unterschrieben)", "muster": r"Nachweisdokument[\s_-]*KI", "umfang": ["kritis"]},
        {"gruppe": "BSI", "titel": "Nachweisdokument P/P* (vom Freigeber gegengezeichnet)", "muster": r"Nachweisdokument[\s_-]*P", "umfang": ["kritis", "sza"]},
        {"gruppe": "BSI", "titel": "PD.C Beschreibung der Prüfgrundlage (PDF)", "muster": r"PD[\s._-]*C|Pr(ü|ue|u)fgrundlage", "umfang": ["kritis", "sza"]},
        {"gruppe": "BSI", "titel": "Prüfbericht (PDF)", "muster": r"Pr(ü|ue|u)fbericht", "umfang": ["kritis", "sza"]},
        {"gruppe": "BSI", "titel": "PE.A Liste der Sicherheitsmängel (Excel)", "muster": r"PE[\s._-]*A|M(ä|ae|a)ngel", "umfang": ["kritis", "sza"]},
        {"gruppe": "BSI", "titel": "PS.4 Selbsterklärung der prüfenden Stelle", "muster": r"Selbsterkl.*(Eignung|Stelle)", "umfang": ["kritis", "sza"]},
        {"gruppe": "BSI", "titel": "PS.5 Selbsterklärung der prüfenden Person (je Prüfer)", "muster": r"Selbsterkl.*(Person|Pr(ü|ue|u)fverfahrenskompetenz)", "umfang": ["kritis", "sza"]},
        {"gruppe": "TNC", "titel": "A501-F-202 Auditdokumentation mit Freigabeprotokoll", "muster": r"A501-F-202", "umfang": ["kritis", "sza"]},
        {"gruppe": "TNC", "titel": "Fragebogen und Kalkulation", "muster": r"Fragebogen|Kalkulation|A50-?F-?011|A501-F-0?11|A501-F-100", "umfang": ["kritis", "sza"]},
        {"gruppe": "TNC", "titel": "Aufzeichnungen zur Prüfung (Notizen, Checklisten)", "muster": r"Notiz|Checkliste|Aufzeichnung|A501-F-202", "umfang": ["kritis", "sza"]},
        {"gruppe": "TNC", "titel": "Teilnehmerliste", "muster": r"Teilnehmer", "umfang": ["kritis", "sza"]},
        {"gruppe": "TNC", "titel": "Beauftragung", "muster": r"Beauftragung|Auftragsbest", "umfang": ["kritis", "sza"]},
        {"gruppe": "TNC", "titel": "Auditabrechnung", "muster": r"^Auditabrechnung - ", "umfang": ["kritis", "sza"]},
        {"gruppe": "TNC", "titel": "Eigenbewertung des Betreibers (Rücklauf A501-F-203)", "muster": r"A501-F-203|Eigenbewertung", "umfang": ["kritis", "sza"], "optional": True},
    ],
}


def einstellungen() -> dict:
    c = config.load().get("kritis") or {}
    return {**_STANDARD, **{k: v for k, v in c.items() if v not in (None, "", [], {})}}


def ist_kritis(a) -> bool:
    if isinstance(a, str):
        a = audits.get_audit(a)
    return (a.get("art") or "audit") == ART


def umfang(a) -> str:
    v = (a.get("variante") or "").strip()
    return v if v in UMFAENGE else STANDARD_UMFANG


def umfang_teile(u: str) -> set:
    return {"kritis", "sza"} if u == "kritis_sza" else {u}


def _norm(name: str) -> str:
    """macOS liefert Dateinamen zerlegt (NFD: „ü“ = u + Trema) – vor dem Mustervergleich zusammensetzen."""
    return unicodedata.normalize("NFC", Path(name).name)


def _passt(muster: str, name: str) -> bool:
    try:
        return bool(re.search(muster, _norm(name), re.I))
    except re.error:
        return False


def ordnername(gruppe: str) -> str:
    return einstellungen()["ordner"].get(gruppe) or f"Dokumente {gruppe}"


def vorlagen_root() -> Path:
    return audits.template_root("TNC") / einstellungen()["vorlagen_unterordner"]


def ignoriert(name: str) -> bool:
    return any(_passt(re.escape(m), name) for m in einstellungen().get("ignorieren") or [])


def regel(name: str) -> dict:
    for r in einstellungen()["zuordnung"]:
        if _passt(r.get("muster") or "", name):
            return r
    return {"ordner": "TNC", "umfang": [], "titel": ""}


def zielordner(rel_path: str) -> str:
    """Unterordner im Auditordner („Dokumente BSI“/„Dokumente TNC“) für eine Vorlage."""
    return ordnername(regel(rel_path).get("ordner") or "TNC")


def vorlage_info(rel_path: str, u: str) -> dict:
    r = regel(rel_path)
    teile = umfang_teile(u)
    return {"kritis_gruppe": r.get("ordner") or "TNC", "kritis_ordner": ordnername(r.get("ordner") or "TNC"),
            "kritis_titel": r.get("titel") or "", "kritis_vorauswahl": bool(teile & set(r.get("umfang") or []))}


def vorauswahl(audit_id: str, neu_setzen: bool = False) -> int:
    """Vorlagen nach dem Prüfumfang vorauswählen – nur vor dem Anlegen. Ohne neu_setzen nur, solange noch nichts
    gewählt wurde (eigene Haken bleiben)."""
    a = audits.get_audit(audit_id)
    if not ist_kritis(a) or a["phase"] == "angelegt":
        return 0
    vorhanden = db.conn().execute("SELECT COUNT(*) FROM selections WHERE audit_id=?", (audit_id,)).fetchone()[0]
    if vorhanden and not neu_setzen:
        return 0
    _, tpls, _ = audits.scan_templates_audit(a)
    u = umfang(a)
    n = 0
    with db.tx() as con:
        for t in tpls:
            sel = vorlage_info(t["rel_path"], u)["kritis_vorauswahl"]
            con.execute("INSERT INTO selections(audit_id, rel_path, selected, status) VALUES (?,?,?, 'ausgewählt') "
                        "ON CONFLICT(audit_id, rel_path) DO UPDATE SET selected=excluded.selected, status='ausgewählt', message=NULL",
                        (audit_id, t["rel_path"], 1 if sel else 0))
            n += 1 if sel else 0
        db.log(con, audit_id, "KRITIS: Vorauswahl der Dokumente", f"{UMFAENGE[u]}: {n} Vorlagen")
    return n


def umfang_setzen(audit_id: str, wert: str) -> dict:
    if wert not in UMFAENGE:
        raise audits.Fehler("Unbekannter Prüfumfang.")
    a = audits.get_audit(audit_id)
    if not ist_kritis(a):
        raise audits.Fehler("Das ist kein KRITIS-Audit.")
    with db.tx() as con:
        con.execute("UPDATE audits SET variante=?, updated_at=? WHERE id=?", (wert, db.now(), audit_id))
        db.log(con, audit_id, "KRITIS: Prüfumfang geändert", UMFAENGE[wert])
    if a["phase"] != "angelegt":
        vorauswahl(audit_id, neu_setzen=True)
    return audits.get_audit(audit_id)


def ordner_anlegen(folder: Path) -> list[str]:
    out = []
    for g in ("BSI", "TNC"):
        p = folder / ordnername(g)
        if not p.exists():
            p.mkdir(parents=True)
            out.append(p.name)
    return out


# ------------------------------------------------------------------ Freigabe-Dashboard

def _dateien(folder: Path, gruppe: str) -> list[Path]:
    basis = folder / ordnername(gruppe)
    if not basis.is_dir():
        return []
    return sorted(p for p in basis.rglob("*") if p.is_file() and not any(
        x.startswith((".", "~$")) for x in p.relative_to(basis).parts))


def _nur_vorlage(audit_id: str, folder: Path, p: Path, root: Path) -> bool:
    """Liegt die Datei noch unverändert so da, wie sie aus der Vorlage kopiert wurde?"""
    rel = p.relative_to(folder).as_posix()
    r = db.conn().execute("SELECT vorlage FROM documents WHERE audit_id=? AND rel_path=? AND origin='vorlage'",
                          (audit_id, rel)).fetchone()
    if not r or not r["vorlage"]:
        return False
    src = root / r["vorlage"]
    try:
        return src.is_file() and src.stat().st_size == p.stat().st_size and src.read_bytes() == p.read_bytes()
    except OSError:
        return False


def freigabe(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    if not ist_kritis(a):
        raise audits.Fehler("Das ist kein KRITIS-Audit.")
    u = umfang(a)
    teile = umfang_teile(u)
    folder = audits.audit_folder(a)
    angelegt = a["phase"] == "angelegt" and folder and folder.is_dir()
    root = vorlagen_root()
    dateien = {g: (_dateien(folder, g) if angelegt else []) for g in ("BSI", "TNC")}
    gruppen = {"BSI": [], "TNC": []}
    for it in einstellungen()["freigabe"]:
        g = it.get("gruppe") if it.get("gruppe") in gruppen else "TNC"
        gilt = bool(teile & set(it.get("umfang") or ["kritis", "sza"]))
        treffer = [p for p in dateien[g] if _passt(it.get("muster") or "", p.name)]
        e = {"titel": it.get("titel"), "optional": bool(it.get("optional")), "gilt": gilt,
             "dateien": [p.relative_to(folder).as_posix() for p in treffer]}
        if not gilt:
            e["status"], e["text"] = "entfaellt", f"entfällt bei {UMFAENGE[u]}"
        elif not treffer:
            e["status"] = "optional" if e["optional"] else "fehlt"
            e["text"] = "optional – nicht vorhanden" if e["optional"] else "fehlt"
        elif all(_nur_vorlage(audit_id, folder, p, root) for p in treffer):
            e["status"], e["text"] = "vorlage", "nur leere Vorlage – noch zu bearbeiten"
        else:
            e["status"], e["text"] = "ok", "vorhanden"
        gruppen[g].append(e)
    pflicht = [e for l in gruppen.values() for e in l if e["gilt"] and not e["optional"]]
    return {"umfang": u, "umfang_text": UMFAENGE[u], "umfaenge": UMFAENGE, "angelegt": bool(angelegt),
            "ordner": {g: ordnername(g) for g in gruppen}, "gruppen": gruppen,
            "pflicht": len(pflicht), "vollstaendig": sum(1 for e in pflicht if e["status"] == "ok"),
            "vorlagen_ordner": str(root)}


def ablegen(audit_id: str, gruppe: str, datei: dict) -> dict:
    """Eigene Datei (z. B. PD.A vom Kunden, unterschriebenes Nachweisdokument KI, Beauftragung) in „Dokumente BSI“
    bzw. „Dokumente TNC“ ablegen. Vorhandenes wird nie überschrieben (dann „Name (2)“)."""
    if gruppe not in ("BSI", "TNC"):
        raise audits.Fehler("Unbekannter Ordner.")
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder or not folder.is_dir():
        raise audits.Fehler("Bitte zuerst das Audit anlegen – die Ordner entstehen dabei.", 409)
    name = _norm(str(datei.get("name") or "")).strip()
    if not name or name.startswith(".") or "/" in name or "\\" in name:
        raise audits.Fehler("Ungültiger Dateiname.")
    roh = base64.b64decode(datei.get("daten") or "")
    ziel_dir = folder / ordnername(gruppe)
    ziel_dir.mkdir(parents=True, exist_ok=True)
    with audits.audit_lock(audit_id):
        p, i = ziel_dir / name, 2
        while p.exists():
            p = ziel_dir / f"{Path(name).stem} ({i}){Path(name).suffix}"
            i += 1
        with open(p, "xb") as fh:
            fh.write(roh)
        with db.tx() as con:
            db.log(con, audit_id, "KRITIS: Datei abgelegt", p.relative_to(folder).as_posix())
    audits.scan_audit_folder(audit_id)
    return {"datei": p.relative_to(folder).as_posix(), **freigabe(audit_id)}


def ordner_oeffnen(audit_id: str, gruppe: str) -> str:
    if gruppe not in ("BSI", "TNC"):
        raise audits.Fehler("Unbekannter Ordner.")
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if not folder or not folder.is_dir():
        raise audits.Fehler("Der Auditordner ist noch nicht angelegt.", 409)
    p = folder / ordnername(gruppe)
    p.mkdir(exist_ok=True)
    return audits.open_path(p)
