"""Logo der Organisation für die TNC-Zertifikatsbestellung (Ben, 15.12.2026).

Die Organisation kann der Zertifikatsbestellung (A00F261) ein Logo beifügen. Im Dokumentreiter gibt es dafür ein
Ablagefeld; die Datei wird unverändert im Auditordner abgelegt („Logo_<Organisation>.<Endung>“, nie überschrieben –
bei gleichem Namen „(2)“ usw.). Das Dokument selbst wird nicht verändert.
"""
from __future__ import annotations

import base64
import re
from pathlib import Path

from . import audits, db

ENDUNGEN = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".pdf", ".eps", ".ai", ".tif", ".tiff", ".bmp", ".webp")
PRAEFIX = "Logo_"


def _ordner(audit_id: str) -> Path:
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder or not folder.exists():
        raise audits.Fehler("Der Auditordner ist noch nicht angelegt.")
    return folder


def liste(audit_id: str) -> list[dict]:
    try:
        folder = _ordner(audit_id)
    except audits.Fehler:
        return []
    return [{"name": p.name, "groesse": p.stat().st_size} for p in sorted(folder.iterdir())
            if p.is_file() and p.name.startswith(PRAEFIX) and p.suffix.lower() in ENDUNGEN]


def ablegen(audit_id: str, dateien: list[dict]) -> dict:
    from .dqs_bestellung import _frei
    folder = _ordner(audit_id)
    sd = audits.get_audit(audit_id)["stammdaten"]
    org = re.sub(r'[\\/:*?"<>|]+', "_", str(sd.get("Organisation") or "Organisation")).strip() or "Organisation"
    neu, abgelehnt = [], []
    for f in dateien:
        name = Path(str(f.get("name") or "logo")).name
        ext = Path(name).suffix.lower()
        if ext not in ENDUNGEN:
            abgelehnt.append(name)
            continue
        ziel = _frei(folder / f"{PRAEFIX}{org}{ext}")
        with open(ziel, "xb") as fh:   # nie überschreiben
            fh.write(base64.b64decode(f.get("daten") or ""))
        neu.append(ziel.name)
        with db.tx() as con:
            db.log(con, audit_id, "Logo für die Zertifikatsbestellung abgelegt", f"{ziel.name} (Original: {name})")
    return {"neu": neu, "abgelehnt": abgelehnt}


def pfad(audit_id: str, name: str) -> Path:
    folder = _ordner(audit_id)
    p = folder / Path(name).name
    if not p.name.startswith(PRAEFIX) or not p.is_file():
        raise audits.Fehler("Logo nicht gefunden.", 404)
    return p
