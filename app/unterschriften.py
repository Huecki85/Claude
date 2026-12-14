"""Reiter „Digitale Unterschriften“ (Ben, 14.12.2026).

- Je Audit der Unterordner „unterschriebene Dokumente“ im Auditordner. Darin liegt je Dokument eine eigene PDF mit dem
  Dateinamen des Originals (nur Endung .pdf). Die App legt den Ordner spätestens beim ersten Erzeugen an, löscht dort
  nichts und überschreibt nichts ungefragt (Neuerstellung nur nach ausdrücklicher Bestätigung, alte Datei wird vorher
  unter .auditmanager/sicherungen gesichert) – eine PDF kann bereits digital unterschrieben sein.
- Status je Dokument nach dem tatsächlichen Ordnerinhalt (auch außerhalb der App unterschriebene/ersetzte PDFs):
  grau = keine PDF, grün = PDF vorhanden, orange = Original nach der PDF geändert, rot = Fehler (Erstellung/Zugriff).
  „Signatur enthalten“ nur nach technischer Prüfung (Signaturfeld mit /ByteRange in der Datei) – die Gültigkeit der
  Signatur prüft die App nicht.
- Workflow-Doku (app/zusammenfassung.py): Liegt hier eine PDF zum Dokument, wird sie byte-identisch übernommen
  (keine Konvertierung, SHA-256 verglichen), sonst wie bisher erzeugt.
- Vorbereitung Adobe Acrobat Sign: Schnittstelle `SignaturDienst` unten (versenden, Status, Erinnerung, Download,
  Protokoll). Ohne Dienst funktioniert alles lokal; eine Anbindung meldet sich später über `dienst_registrieren`.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from . import audits, db, fortschritt, wordsync

ORDNER = "unterschriebene Dokumente"
KIND = "unterschriften"
WORD = {".docx", ".doc", ".docm"}
# außerhalb der App unterschriebene Fassungen heißen oft „Name - signed.pdf“ o. Ä.
_SIGNIERT = re.compile(r"^[\s_\-–(]*(signed|signiert|unterschrieben|unterzeichnet|sig)[\s)]*$", re.I)
_SIG_MERKMAL = re.compile(rb"/ByteRange\s*\[")
TOLERANZ = 2.0   # Sekunden (Dateisysteme runden Zeitstempel)


class Fehler(audits.Fehler):
    pass


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ------------------------------------------------------------------ gespeicherter Stand je Audit (Auswahl, Protokoll)

def _laden(audit_id: str) -> tuple[int | None, dict]:
    r = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind=? ORDER BY id LIMIT 1", (audit_id, KIND)).fetchone()
    return (r["id"], db.pj(r["data"], {})) if r else (None, {})


def _speichern(audit_id: str, daten: dict) -> None:
    iid, _ = _laden(audit_id)
    with db.tx() as con:
        if iid is None:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, KIND, db.j(daten), 0, db.now(), db.now()))
        else:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(daten), db.now(), iid, audit_id))


def auswahl_setzen(audit_id: str, auswahl: list) -> dict:
    audits.get_audit(audit_id)
    _, d = _laden(audit_id)
    d["auswahl"] = sorted({str(x) for x in auswahl or []})
    _speichern(audit_id, d)
    return {"auswahl": d["auswahl"]}


# ------------------------------------------------------------------ Dokumente und Zuordnung Original ↔ PDF

def _ordner(audit_id: str) -> tuple[dict, Path]:
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder:
        raise Fehler("Bitte zuerst den Auditordner anlegen.")
    return a, folder


def bezeichnung(rel: str) -> str:
    stem = Path(rel).stem
    return re.sub(r"^[A-Z]\d{2}[A-Z]\d{3}[a-z]?\s*-\s*", "", stem) or stem


def dokumente(audit_id: str) -> list[dict]:
    """Alle Dokumente der Workflow-Doku (gleiche Auswahl wie dort) und PDFs im Auditordner, je Dokument eine Zeile."""
    from . import zusammenfassung
    a, folder = _ordner(audit_id)
    plan = zusammenfassung.workflow_plan(audit_id)
    out = [{"id": q["id"], "datei": q["datei"], "pdf": q["pdf"], "workflow": True} for q in plan["dokumente"]]
    belegt = {Path(q["pdf"]).stem.lower() for q in out}
    nachweis = audits.cfg().get("nachweis_unterordner") or ""
    for d in audits.list_documents(audit_id):
        rel = d["rel_path"]
        teile = Path(rel).parts
        if Path(rel).suffix.lower() != ".pdf" or d.get("sync_status") == "fehlt" or d.get("origin") == "nachweis":
            continue
        if teile[0] in (ORDNER, plan["ordner"], nachweis, "Screenshots") or any(t.startswith(".") for t in teile):
            continue
        if Path(rel).stem.lower() in belegt or not (folder / rel).is_file():
            continue   # PDF neben einem Word-Dokument gleichen Namens: das Word-Dokument steht schon in der Liste
        belegt.add(Path(rel).stem.lower())
        out.append({"id": d["id"], "datei": rel, "pdf": Path(rel).name, "workflow": False})
    return out


def _kandidaten(ziel_ordner: Path, pdf_name: str) -> list[Path]:
    """PDF zum Dokument im Ordner „unterschriebene Dokumente“: gleicher Name, sonst „Name - signed.pdf“ u. Ä."""
    if not ziel_ordner.is_dir():
        return []
    stem = Path(pdf_name).stem.lower()
    exakt, andere = [], []
    for p in ziel_ordner.iterdir():
        if not p.is_file() or p.suffix.lower() != ".pdf" or p.name.startswith((".", "~$")):
            continue
        s = p.stem.lower()
        if s == stem:
            exakt.append(p)
        elif s.startswith(stem) and _SIGNIERT.match(p.stem[len(stem):]):
            andere.append(p)
    return exakt + sorted(andere, key=lambda x: x.stat().st_mtime, reverse=True)


def vorhandene_pdf(folder: Path, datei: str, pdf_name: str = "") -> Path | None:
    """Zugehörige PDF im Ordner „unterschriebene Dokumente“ (maßgeblich ist der tatsächliche Dateibestand)."""
    k = _kandidaten(folder / ORDNER, pdf_name or Path(datei).with_suffix(".pdf").name)
    return k[0] if k else None


def _signatur(p: Path) -> bool:
    """Technische Prüfung, ob die PDF ein Signaturfeld mit signierten Bytebereichen enthält (nur lesen)."""
    try:
        with open(p, "rb") as f:
            return bool(_SIG_MERKMAL.search(f.read()))
    except OSError:
        return False


def _zeit(ts: float | None) -> str:
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds") if ts else ""


def status(audit_id: str) -> dict:
    a, folder = _ordner(audit_id)
    _, gespeichert = _laden(audit_id)
    auswahl = set(gespeichert.get("auswahl") or [])
    protokoll = gespeichert.get("protokoll") or {}
    zeilen = []
    for d in dokumente(audit_id):
        src = folder / d["datei"]
        z = {**d, "bezeichnung": bezeichnung(d["datei"]), "name": Path(d["datei"]).name,
             "format": Path(d["datei"]).suffix.lstrip(".").upper(), "ausgewaehlt": d["datei"] in auswahl,
             "status": "grau", "status_text": "PDF noch nicht vorhanden", "pdf_datei": "", "pdf_geaendert": "",
             "geaendert": "", "signatur": False, "hinweis": ""}
        try:
            mt = src.stat().st_mtime
            z["geaendert"] = _zeit(mt)
            pdf = vorhandene_pdf(folder, d["datei"], d["pdf"])
            if pdf is not None:
                pm = pdf.stat().st_mtime
                with open(pdf, "rb"):
                    pass   # lesbar?
                z.update(pdf_datei=pdf.name, pdf_geaendert=_zeit(pm), signatur=_signatur(pdf))
                if mt > pm + TOLERANZ:
                    z.update(status="orange", status_text="Original nach der PDF-Erstellung geändert")
                else:
                    z.update(status="gruen", status_text="PDF vorhanden")
            fehler = (protokoll.get(d["datei"]) or {}).get("fehler")
            if fehler and pdf is None:
                z.update(status="rot", status_text="Fehler bei der PDF-Erstellung", hinweis=fehler)
        except OSError as e:
            z.update(status="rot", status_text="Fehler beim Dateizugriff", hinweis=str(e))
        zeilen.append(z)
    vorhanden = sum(1 for z in zeilen if z["pdf_datei"])
    return {"ordner": ORDNER, "ordner_vorhanden": (folder / ORDNER).is_dir(), "dokumente": zeilen,
            "uebersicht": {"gesamt": len(zeilen), "ausgewaehlt": sum(1 for z in zeilen if z["ausgewaehlt"]),
                           "vorhanden": vorhanden, "fehlend": len(zeilen) - vorhanden},
            "dienst": dienst_info()}


def _eintrag(audit_id: str, datei: str) -> dict:
    for d in dokumente(audit_id):
        if d["datei"] == datei:
            return d
    raise Fehler(f"Dokument nicht gefunden: {datei}", 404)


def oeffnen(audit_id: str, datei: str, pdf: bool = False) -> dict:
    _, folder = _ordner(audit_id)
    d = _eintrag(audit_id, datei)
    if pdf:
        p = vorhandene_pdf(folder, d["datei"], d["pdf"])
        if p is None:
            raise Fehler("Für dieses Dokument liegt noch keine PDF im Ordner „unterschriebene Dokumente“.")
        return {"ergebnis": audits.open_path(p)}
    return {"ergebnis": audits.open_document(audit_id, d["id"])}


def ordner_oeffnen(audit_id: str) -> dict:
    _, folder = _ordner(audit_id)
    z = folder / ORDNER
    z.mkdir(exist_ok=True)
    return {"ergebnis": audits.open_path(z)}


# ------------------------------------------------------------------ PDFs erzeugen

def pruefen(audit_id: str, auswahl: list) -> dict:
    """Vor dem Erzeugen: welche ausgewählten Dokumente haben schon eine PDF (→ Sicherheitsabfrage je Dokument)?"""
    _, folder = _ordner(audit_id)
    vorhanden = []
    for datei in auswahl or []:
        d = _eintrag(audit_id, str(datei))
        p = vorhandene_pdf(folder, d["datei"], d["pdf"])
        if p is not None:
            vorhanden.append({"datei": d["datei"], "pdf": p.name, "signatur": _signatur(p)})
    return {"vorhanden": vorhanden}


def erzeugen(audit_id: str, auswahl: list, ersetzen: list | None = None) -> dict:
    """Je ausgewähltem Dokument eine eigene PDF in „unterschriebene Dokumente“. Vorhandene PDFs bleiben, außer sie
    stehen ausdrücklich in `ersetzen` (dann alte Datei vorher gesichert). PDF-Originale werden unverändert kopiert."""
    from . import pdfexport
    a, folder = _ordner(audit_id)
    auswahl = [str(x) for x in auswahl or []]
    if not auswahl:
        raise Fehler("Keine Dokumente ausgewählt.")
    ersetzen = {str(x) for x in ersetzen or []}
    ziel_ordner = folder / ORDNER
    ziel_ordner.mkdir(exist_ok=True)
    _, gespeichert = _laden(audit_id)
    protokoll = gespeichert.setdefault("protokoll", {})
    erg = {"erzeugt": [], "kopiert": [], "beibehalten": [], "ersetzt": [], "fehler": []}
    for n, datei in enumerate(auswahl, 1):
        fortschritt.melden(f"{n} von {len(auswahl)}: {Path(datei).name}", n - 1, len(auswahl))
        try:
            d = _eintrag(audit_id, datei)
            src = folder / d["datei"]
            if not audits.inside(folder, src) or not src.is_file():
                raise Fehler("Originaldatei nicht gefunden.")
            vorhanden = vorhandene_pdf(folder, d["datei"], d["pdf"])
            if vorhanden is not None and datei not in ersetzen:
                erg["beibehalten"].append({"datei": datei, "pdf": vorhanden.name})
                continue
            ziel = ziel_ordner / Path(d["pdf"]).with_suffix(".pdf").name
            if vorhanden is not None:   # ausdrücklich bestätigt: alte Fassung(en) sichern, dann ersetzen
                for alt in {vorhanden, ziel} if ziel.exists() else {vorhanden}:
                    wordsync.backup_file(alt, folder / audits.MANAGED_DIR / "sicherungen", alt.relative_to(folder).as_posix())
            tmp = ziel_ordner / f".{uuid.uuid4().hex}.pdf.tmp"
            try:
                if src.suffix.lower() == ".pdf":
                    shutil.copy2(src, tmp)
                    weg = "Kopie"
                else:
                    t, weg = pdfexport._konvertieren(src, f"{uuid.uuid4().hex}.pdf", "format PDF", "pdf")
                    try:
                        shutil.move(str(t), str(tmp))
                    finally:
                        if t.exists():
                            t.unlink()
                if not tmp.is_file() or tmp.stat().st_size == 0:
                    raise Fehler("Die PDF wurde nicht erzeugt.")
                if vorhanden is None and ziel.exists():
                    raise Fehler(f"„{ziel.name}“ ist inzwischen vorhanden – nicht überschrieben.")
                os.replace(tmp, ziel)
                if vorhanden is not None and vorhanden != ziel and vorhanden.exists():
                    # die ersetzte Fassung hieß anders (z. B. „- signed“): nicht löschen, nur in die Sicherung verschieben
                    weg_ = folder / audits.MANAGED_DIR / "entfernt" / datetime.now().strftime("%Y-%m-%d_%H-%M-%S") / ORDNER
                    weg_.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(vorhanden), str(weg_ / vorhanden.name))
            finally:
                if tmp.exists():
                    tmp.unlink()
            protokoll[datei] = {"pdf": ziel.name, "erstellt": db.now(), "sha256": sha256(ziel), "mit": weg, "fehler": ""}
            (erg["ersetzt"] if vorhanden is not None else erg["kopiert"] if weg == "Kopie" else erg["erzeugt"]).append(
                {"datei": datei, "pdf": ziel.name, "mit": weg})
        except Exception as e:
            protokoll[datei] = {**(protokoll.get(datei) or {}), "fehler": str(e)}
            erg["fehler"].append({"datei": datei, "fehler": str(e)})
    fortschritt.melden("fertig", len(auswahl), len(auswahl))
    _speichern(audit_id, gespeichert)
    with db.tx() as con:
        db.log(con, audit_id, "PDFs für digitale Unterschriften",
               f"{len(erg['erzeugt']) + len(erg['kopiert'])} neu, {len(erg['ersetzt'])} ersetzt, "
               f"{len(erg['beibehalten'])} beibehalten, {len(erg['fehler'])} Fehler")
    try:
        audits.scan_audit_folder(audit_id)
    except Exception:
        pass
    return erg


# ------------------------------------------------------------------ Workflow-Doku: vorhandene PDF übernehmen

def uebernehmen(quelle: Path, ziel: Path) -> str:
    """Vorhandene (evtl. signierte) PDF byte-identisch an `ziel` kopieren: erst als Temp-Datei, SHA-256 vergleichen,
    dann umbenennen. Die Quelle wird nur gelesen. Rückgabe: SHA-256."""
    h = sha256(quelle)
    tmp = ziel.with_name(f".{uuid.uuid4().hex}.pdf.tmp")
    try:
        shutil.copy2(quelle, tmp)
        if sha256(tmp) != h:
            raise Fehler("Kopie weicht von der Quelle ab (Prüfsumme).")
        os.replace(tmp, ziel)
    finally:
        if tmp.exists():
            tmp.unlink()
    if sha256(ziel) != h:
        raise Fehler("Kopie weicht von der Quelle ab (Prüfsumme).")
    return h


# ------------------------------------------------------------------ Vorbereitung Adobe Acrobat Sign (noch ohne Anbindung)

class SignaturDienst:
    """Schnittstelle für einen späteren Signaturdienst (z. B. Adobe Acrobat Sign). Eine Anbindung implementiert diese
    Methoden und meldet sich mit `dienst_registrieren` an; der Reiter zeigt dann die zusätzlichen Aktionen."""
    name = ""

    def versenden(self, audit_id: str, pdf: Path, empfaenger: list[dict]) -> dict: raise NotImplementedError
    def status(self, audit_id: str, vorgang: str) -> dict: raise NotImplementedError
    def erinnern(self, audit_id: str, vorgang: str) -> dict: raise NotImplementedError
    def herunterladen(self, audit_id: str, vorgang: str, ziel: Path) -> Path: raise NotImplementedError
    def protokoll(self, audit_id: str, vorgang: str, ziel: Path) -> Path: raise NotImplementedError


_dienst: SignaturDienst | None = None


def dienst_registrieren(d: SignaturDienst | None) -> None:
    global _dienst
    _dienst = d


def dienst_info() -> dict:
    return {"verbunden": _dienst is not None, "name": _dienst.name if _dienst else ""}


def empfaenger(sd: dict) -> list[dict]:
    """Empfänger aus den Auditstammdaten (für den späteren Versand): Auditbeauftragter der Organisation, Auditteam."""
    out = []
    if str(sd.get("Auditbeauftragter") or "").strip():
        out.append({"rolle": "Auditbeauftragter", "name": sd["Auditbeauftragter"].strip(), "email": str(sd.get("EMailAuditbeauftragter") or "").strip()})
    for k in ["Auditleiter"] + [f"Auditor{i}" for i in range(1, 7)]:
        if str(sd.get(k) or "").strip():
            i = k[-1] if k[-1].isdigit() else ""
            out.append({"rolle": "Auditleiter" if k == "Auditleiter" else "Auditor", "name": sd[k].strip(),
                        "email": str(sd.get(f"EMailAuditor{i}") or "").strip() if i else ""})
    return out
