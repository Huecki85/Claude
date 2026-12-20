"""Erzeugte Dokumente als Reiter in der unteren Reihe „Dokumente“ (Ben, 20.12.2026).

Ben: „In jedem Reiter, wo es einen Button gibt für Dokument erzeugen, sollte das Dokument in der unteren Reiterreihe
angezeigt werden, wenn das Dokument erzeugt wurde.“ Die Word-Dokumente des Auditordners stehen dort schon (Füllstand),
ebenso die ISO-27001-Checkliste. Hier kommen die übrigen Dokumente dazu, die ein Knopf in einem Arbeitsblatt erzeugt:

- DQS-Teilnehmerliste CF151 (PDF, Arbeitsblatt Teilnehmer)
- DQS-Auditzeitplan für den Import (Excel, Arbeitsblatt Auditplanung)
- DQS-Prozesse für den Import (Excel, Arbeitsblatt Managementsystem und seine Prozesse)
- Auditabrechnung (Excel, Arbeitsblatt Auditabrechnung)
- Workflow-Dokumentation (PDFs, Arbeitsblatt Auditzusammenfassung)
- Dokumente zur Unterschrift (PDFs, Arbeitsblatt Unterschriften)

Ein Reiter erscheint erst, wenn die Datei im Auditordner liegt.
"""
from __future__ import annotations

import mimetypes
from pathlib import Path

from . import audits

# Schlüssel → (Titel im Reiter, Arbeitsblatt, das das Dokument erzeugt)
ARTEN = {
    "cf151": ("Teilnehmerliste CF151", "teilnehmer"),
    "dqszeitplan": ("DQS-Auditzeitplan (Import)", "planung"),
    "dqsprozesse": ("DQS-Prozesse (Import)", "msprozesse"),
    "abrechnung": ("Auditabrechnung", "abrechnung"),
    "workflow": ("Workflow-Dokumentation", "zusammenfassung"),
    "unterschriften": ("Dokumente zur Unterschrift", "unterschriften"),
}


def _pdfs(ordner: Path) -> list[Path]:
    if not ordner.is_dir():
        return []
    return sorted((p for p in ordner.iterdir() if p.is_file() and p.suffix.lower() == ".pdf" and not p.name.startswith((".", "~$"))),
                  key=lambda p: p.name.lower())


def _dateien(audit_id: str) -> dict[str, list[Path]]:
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder or not folder.exists():
        return {}
    dqs = (a.get("zertstelle") or "TNC") == "DQS"
    out: dict[str, list[Path]] = {}
    if dqs:
        from . import dqs_teilnehmer
        v = dqs_teilnehmer.vorlage("DQS")
        ziel = dqs_teilnehmer._ziel(audit_id, a, v) if v else None
        if ziel and ziel.exists():
            out["cf151"] = [ziel]
        for key, muster in (("dqszeitplan", "Auditzeitplan_DQS-Import_*.xlsx"), ("dqsprozesse", "Prozesse_DQS-Import_*.xlsx")):
            treffer = sorted((p for p in folder.glob(muster) if not p.name.startswith(("~$", "."))), key=lambda p: p.stat().st_mtime)
            if treffer:
                out[key] = [treffer[-1]]
    try:
        from . import abrechnung
        _, e = abrechnung._einstellungen(audit_id)
        aus = (e.get("ausgabe") or {}).get("datei")
        if aus and Path(aus).exists():
            out["abrechnung"] = [Path(aus)]
    except Exception:   # noqa: BLE001 – Abrechnung ohne Vorlage o. Ä.: kein Reiter
        pass
    try:
        from . import zusammenfassung
        w = _pdfs(folder / zusammenfassung.ordnername(a))
        if w:
            out["workflow"] = w
    except Exception:   # noqa: BLE001
        pass
    from . import unterschriften
    u = _pdfs(folder / unterschriften.ORDNER)
    if u:
        out["unterschriften"] = u
    return out


# Ben (20.12.2026): Bei DQS stehen diese Reiter immer unten, auch vor dem Erzeugen – mit dem Knopf zum Erzeugen.
DQS_IMMER = ("cf151", "dqszeitplan", "dqsprozesse", "abrechnung")


def liste(audit_id: str) -> list[dict]:
    vorhanden = _dateien(audit_id)
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    angelegt = a["phase"] == "angelegt" and folder is not None and folder.exists()
    schluessel = list(vorhanden)
    if angelegt and (a.get("zertstelle") or "TNC") == "DQS":
        schluessel = [k for k in DQS_IMMER] + [k for k in vorhanden if k not in DQS_IMMER]
    out = []
    for key in schluessel:
        dateien = vorhanden.get(key) or []
        titel, blatt = ARTEN[key]
        out.append({"key": key, "titel": titel, "blatt": blatt, "anzahl": len(dateien),
                    "dateien": [{"name": p.name, "art": p.suffix.lower().lstrip(".")} for p in dateien]})
    return out


def _datei(audit_id: str, key: str, name: str = "") -> Path:
    dateien = _dateien(audit_id).get(key) or []
    if not dateien:
        raise audits.Fehler("Das Dokument wurde noch nicht erzeugt.", 404)
    if name:
        p = next((d for d in dateien if d.name == name), None)
        if p is None:
            raise audits.Fehler("Datei nicht gefunden.", 404)
        return p
    return dateien[0]


def datei(audit_id: str, key: str, name: str = "") -> tuple[bytes, str]:
    p = _datei(audit_id, key, name)
    return p.read_bytes(), mimetypes.guess_type(p.name)[0] or "application/octet-stream"


def oeffnen(audit_id: str, key: str, name: str = "", finder: bool = False) -> dict:
    return {"ergebnis": audits.open_path(_datei(audit_id, key, name), reveal=finder)}


def excel_ansicht(audit_id: str, key: str, name: str = "", max_zeilen: int = 400, max_spalten: int = 40) -> dict:
    """Nur-Lese-Ansicht einer erzeugten Excel-Datei: je Blatt die benutzten Zellen als Tabelle."""
    import openpyxl
    p = _datei(audit_id, key, name)
    wb = openpyxl.load_workbook(p, read_only=True, data_only=True)
    blaetter = []
    try:
        for ws in wb.worksheets:
            zeilen = []
            for row in ws.iter_rows(max_row=max_zeilen, max_col=max_spalten, values_only=True):
                werte = ["" if v is None else (v.strftime("%d.%m.%Y %H:%M").replace(" 00:00", "") if hasattr(v, "strftime") else str(v))
                         for v in row]
                zeilen.append(werte)
            while zeilen and not any(x.strip() for x in zeilen[-1]):
                zeilen.pop()
            breite = max((max((i + 1 for i, x in enumerate(z) if x.strip()), default=0) for z in zeilen), default=0)
            blaetter.append({"name": ws.title, "zeilen": [z[:breite] for z in zeilen],
                             "gekuerzt": (ws.max_row or 0) > max_zeilen})
    finally:
        wb.close()
    return {"datei": p.name, "blaetter": blaetter}
