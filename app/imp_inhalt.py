"""Dokumentenimport – Inhalte hochgeladener Auditdokumente in die Auditdoku übernehmen (Ben, 17.12.2026).

Regel: Stammdaten kommen bei TNC ausschließlich aus Beauftragung, Kalkulation und Kundeninfo. Bei allen anderen
Dokumenten sind die erzeugten Dokumente im Auditordner maßgeblich – ihr Kopf (Stammdaten) kommt aus den Vorlagen.
Aus einem hochgeladenen Dokument werden nur die Inhaltsfelder (alles, was nicht aus Stammdaten, Standortliste,
Feststellungen oder Ableitungen entsteht) in das passende Dokument der Auditdoku übernommen:
- im Auditdokument leer → wird übernommen,
- im Auditdokument anders → Konflikt, Ben entscheidet („Upload“ oder „Auditdoku bleibt“).
Nichts wird still überschrieben; geschrieben wird über dokfelder.speichern (mit Sicherung und Abgleich).
"""
from __future__ import annotations

import difflib
import re
import tempfile
from pathlib import Path

from . import audits, db, wordsync

# Familien, die Stammdaten liefern dürfen (TNC)
STAMMQUELLEN = {"tnc_beauftragung", "tnc_kundeninfo", "tnc_kalkulation"}
FORMNR = re.compile(r"\bA(?:00|50|500)(?:-01)?F_?\d{3}\b", re.I)


def _formnr(text: str) -> set[str]:
    return {re.sub(r"[-_]", "", x).upper() for x in FORMNR.findall(text or "")}


def ziel_dokument(audit_id: str, fam_name: str, name: str, text: str) -> tuple[dict | None, str]:
    """Passendes erzeugtes Dokument im Auditordner (Zeile aus documents) und ggf. ein Hinweis."""
    rows = [dict(r) for r in db.conn().execute(
        "SELECT id, rel_path, standard FROM documents WHERE audit_id=?", (audit_id,)).fetchall()]
    rows = [r for r in rows if Path(r["rel_path"]).suffix.lower() in wordsync.EDITABLE_SUFFIXES]
    if not rows:
        return None, "Im Auditordner gibt es noch kein bearbeitbares Dokument (Audit noch nicht angelegt?)."
    nrs = _formnr(name) or _formnr(text[:4000]) or _formnr(fam_name)
    kand = [r for r in rows if _formnr(Path(r["rel_path"]).name) & nrs] if nrs else []
    if not kand:
        return None, "Kein passendes Dokument im Auditordner gefunden."
    if len(kand) > 1:   # z. B. Freigabeprotokoll je Standard: Standard im Text, sonst Dateiname
        std = [r for r in kand if r.get("standard") and re.search(re.escape(str(r["standard"])), text[:6000] + " " + name, re.I)]
        if len(std) == 1:
            kand = std
        else:
            kand.sort(key=lambda r: -difflib.SequenceMatcher(None, Path(r["rel_path"]).stem.lower(), Path(name).stem.lower()).ratio())
    return kand[0], ""


def _gleich(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    return re.sub(r"\s+", " ", str(a or "")).strip() == re.sub(r"\s+", " ", str(b or "")).strip()


def _leer(v) -> bool:
    return v in (None, "", False) or (isinstance(v, str) and not v.strip())


def inhalt_lesen(audit_id: str, fam_name: str, name: str, roh: bytes, fmt: str, text: str) -> dict | None:
    """Inhaltsfelder eines hochgeladenen Word-Dokuments gegen das passende Dokument der Auditdoku."""
    from . import dokfelder
    if fmt not in ("docx", "docm"):
        return None
    ziel, hinweis = ziel_dokument(audit_id, fam_name, name, text)
    if not ziel:
        return {"hinweis": hinweis, "felder": []}
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / ("upload" + (".docm" if fmt == "docm" else ".docx"))
        p.write_bytes(roh)
        try:
            fl = dokfelder.felder(p)
            wd = wordsync.WordDoc(p)
            vals = wordsync.read_values(wd, {f["name"]: {"typ": f["typ"]} for f in fl}, {})
        except Exception as e:   # z. B. kein Formular
            return {"doc_id": ziel["id"], "datei": ziel["rel_path"], "felder": [],
                    "hinweis": f"Felder konnten nicht gelesen werden ({e.__class__.__name__})."}
    try:
        an = dokfelder.ansicht(audit_id, ziel["id"])
    except audits.Fehler as e:
        return {"doc_id": ziel["id"], "datei": ziel["rel_path"], "felder": [], "hinweis": str(e)}
    out = []
    for f in an["felder"]:
        n = f["name"]
        if f.get("karte") or f.get("nur_lesen") or f.get("quelle") != "dokument" or n not in vals:
            continue
        neu = vals[n].get("wert")
        if _leer(neu) or dokfelder.ist_leer(f.get("typ", "text"), neu) or _gleich(neu, f.get("wert")):
            continue   # leer oder Platzhalter („--- Bitte auswählen ---“) im Upload, oder schon gleich
        ziel_leer = _leer(f.get("wert")) or bool(dokfelder.ist_leer(f.get("typ", "text"), f.get("wert")))
        out.append({"name": n, "label": f.get("label") or n, "abschnitt": f.get("abschnitt", ""), "typ": f.get("typ", "text"),
                    "wert": neu, "aktuell": "" if ziel_leer else f.get("wert"), "status": "neu" if ziel_leer else "konflikt"})
    return {"doc_id": ziel["id"], "datei": ziel["rel_path"], "felder": out,
            "hinweis": "" if out else "Keine zusätzlichen Inhalte – das Auditdokument enthält schon alles."}


def schluessel(sha: str, feld: str) -> str:
    return f"{sha[:20]}:{feld}"


def uebernehmen(audit_id: str, dateien: list[dict], wahl: dict) -> tuple[list[str], list[str]]:
    """Neue Inhalte und die als „Upload“ entschiedenen Konflikte in die Auditdokumente schreiben.
    Rückgabe: (geschriebene Angaben „Datei: Feld“, offene Konflikte)."""
    from . import dokfelder
    je_dok: dict = {}
    offen = []
    for d in dateien:
        ih = d.get("inhalt") or {}
        if not ih.get("doc_id"):
            continue
        for f in ih.get("felder") or []:
            k = schluessel(d["sha"], f["name"])
            if f["status"] == "neu" or wahl.get(k) == "upload":
                je_dok.setdefault((ih["doc_id"], ih["datei"]), {})[f["name"]] = f["wert"]
            elif f["status"] == "konflikt" and wahl.get(k) != "auditdoku":
                offen.append(f"{ih['datei']}: {f['label']}")
    geschrieben = []
    for (doc_id, datei), werte in je_dok.items():
        dokfelder.speichern(audit_id, doc_id, werte)
        geschrieben += [f"{datei}: {n}" for n in werte]
    return geschrieben, offen
