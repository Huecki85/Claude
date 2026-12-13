"""Werte aus Quelldokumenten (Kalkulation, Beauftragung, Kundeninformation,
Vorjahres-Stammdatenblatt …) auslesen.

Die Dateien werden nur gelesen – im Speicher bzw. in einer temporären Datei, die
sofort wieder gelöscht wird. Nichts wird in einen Auditordner kopiert.
Jeder gefundene Wert trägt Datei und Fundstelle mit.
"""
from __future__ import annotations

import io
import os
import re
import tempfile
from pathlib import Path

from . import quellen_tuevnord as tn
from . import wordsync


def _norm_label(s: str) -> str:
    s = (s or "").replace(" ", " ").replace("\xa0", " ")
    s = re.sub(r"\s+", " ", s).strip().rstrip(":").strip().lower()
    return s


def _label_index(fields: list[dict]) -> list[tuple[str, str]]:
    """(normalisierte Bezeichnung, Feldschlüssel), längste zuerst."""
    pairs = []
    for f in fields:
        for syn in [f.get("label", "")] + list(f.get("synonyme", [])):
            if syn:
                pairs.append((_norm_label(syn), f["key"]))
    pairs.sort(key=lambda p: -len(p[0]))
    return pairs


def _match_label(text: str, index) -> str | None:
    t = _norm_label(text)
    if not t or len(t) > 80:
        return None
    for lab, key in index:
        if t == lab:
            return key
    return None


def _match_inline(line: str, index) -> tuple[str, str] | None:
    """'Bezeichnung: Wert' in einer Zeile."""
    if ":" not in line:
        return None
    left, right = line.split(":", 1)
    key = _match_label(left, index)
    value = right.strip()
    if key and value:
        return key, value
    return None


def _clean(v: str) -> str:
    v = (v or "").replace(" ", " ").replace("\xa0", " ").strip()
    v = re.sub(r"[ \t]+", " ", v)
    return v.strip(" :;")


def extract(filename: str, data: bytes, fields: list[dict]) -> tuple[list[dict], list[str]]:
    """Rückgabe: (Kandidaten, Hinweise)."""
    ext = Path(filename).suffix.lower()
    index = _label_index(fields)
    fmap = {f["key"]: f for f in fields}
    out: list[dict] = []
    notes: list[str] = []

    def add(key, value, where):
        value = _clean(str(value))
        f = fmap.get(key, {})
        if not value or value in f.get("leerwerte", []):
            return
        if f.get("typ") == "datum":
            d = wordsync.parse_date(value)
            if d:
                value = d.isoformat()
        out.append({"feld": key, "wert": value, "datei": filename, "fundstelle": where})

    try:
        if ext in (".docx", ".docm", ".dotx"):
            _extract_docx(data, index, fmap, add)
        elif ext in (".xlsx", ".xlsm"):
            _extract_xlsx(data, index, add)
        elif ext == ".pdf":
            _extract_pdf(data, index, add)
        elif ext in (".txt", ".csv", ".md"):
            text = data.decode("utf-8", errors="replace")
            for i, line in enumerate(text.splitlines(), 1):
                m = _match_inline(line, index)
                if m:
                    add(m[0], m[1], f"Zeile {i}")
        else:
            notes.append(f"{filename}: Dateityp {ext or '(ohne Endung)'} kann nicht ausgelesen werden "
                         "(unterstützt: .docx, .xlsx, .pdf, .txt).")
    except Exception as e:  # defekte Datei o. ä.
        notes.append(f"{filename}: konnte nicht gelesen werden ({e.__class__.__name__}: {e}).")

    # Gezielte Erkennung (TÜV-NORD-Beauftragung, Kundeninformation) hat Vorrang vor der allgemeinen Suche
    try:
        spez, recs = _spezifisch(ext, data, filename)
    except Exception as e:
        spez, recs = [], []
        notes.append(f"{filename}: gezielte Auswertung fehlgeschlagen ({e.__class__.__name__}).")
    if spez or recs:
        felder_spez = {c["feld"] for c in spez}
        out = [c for c in out if c["feld"] not in felder_spez 
               and not (recs and re.match(r"(Standard|Stand|Auditart|ZA|ZNR|Gueltig)\d$", c["feld"]))]
        for c in spez:
            add(c["feld"], c["wert"], c["fundstelle"])
        for r in recs:
            out.append({"feld": "@standard", "wert": r, "datei": filename, "fundstelle": r.get("quelle", "")})
    # Doppelte identische Funde zusammenfassen
    seen = set()
    uniq = []
    for c in out:
        k = (c["feld"], str(c["wert"]))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(c)
    if not uniq and not notes:
        notes.append(f"{filename}: keine zuordenbaren Angaben gefunden.")
    return uniq, notes


def _extract_docx(data: bytes, index, fmap, add):
    fd, tmp = tempfile.mkstemp(suffix=".docx")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        wd = wordsync.WordDoc(Path(tmp))
        # 1) Formularfelder/Inhaltssteuerelemente mit bekanntem Namen (z. B. Vorjahres-Stammdatenblatt)
        vals = wordsync.read_values(wd, fmap, {})
        for key, info in vals.items():
            v = info["wert"]
            if isinstance(v, bool):
                continue  # Kontrollkästchen nicht übernehmen, nur Text/Auswahl
            add(key, v, f"{info['anker']} „{key}“")
        # 2) Tabellen: Bezeichnung | Wert
        from docx.oxml.ns import qn
        body = wd.doc.element.body
        for ti, tbl in enumerate(body.iter(qn("w:tbl")), 1):
            for ri, tr in enumerate(tbl.iter(qn("w:tr")), 1):
                cells = [wordsync._runs_text(tc) for tc in tr.findall(qn("w:tc"))]
                for ci in range(len(cells) - 1):
                    key = _match_label(cells[ci], index)
                    if key and key not in vals and cells[ci + 1].strip():
                        add(key, cells[ci + 1], f"Tabelle {ti}, Zeile {ri}")
        # 3) Absätze: Bezeichnung: Wert
        for pi, p in enumerate(body.iter(qn("w:p")), 1):
            m = _match_inline(wordsync._runs_text(p), index)
            if m and m[0] not in vals:
                add(m[0], m[1], f"Absatz {pi}")
    finally:
        os.unlink(tmp)


def _extract_xlsx(data: bytes, index, add):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                if not isinstance(cell, str):
                    continue
                key = _match_label(cell, index)
                if key:
                    val = None
                    # rechts daneben (erste nicht-leere Zelle) oder darunter
                    for nxt in row[c + 1:c + 4]:
                        if nxt not in (None, ""):
                            val = nxt
                            break
                    if val is None and r + 1 < len(rows) and c < len(rows[r + 1]):
                        val = rows[r + 1][c]
                    if val not in (None, ""):
                        if hasattr(val, "strftime"):
                            val = val.strftime("%Y-%m-%d")
                        add(key, str(val), f"Blatt „{ws.title}“, Zelle {_col(c)}{r + 1}")
                else:
                    m = _match_inline(cell, index)
                    if m:
                        add(m[0], m[1], f"Blatt „{ws.title}“, Zelle {_col(c)}{r + 1}")


def _col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        s = chr(65 + rem) + s
    return s


def _extract_pdf(data: bytes, index, add):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for pno, page in enumerate(pdf.pages, 1):
            for table in page.extract_tables() or []:
                for row in table:
                    cells = [c or "" for c in row]
                    for ci in range(len(cells) - 1):
                        key = _match_label(cells[ci], index)
                        if key and cells[ci + 1].strip():
                            add(key, cells[ci + 1], f"Seite {pno}, Tabelle")
            text = page.extract_text() or ""
            for li, line in enumerate(text.splitlines(), 1):
                m = _match_inline(line, index)
                if m:
                    add(m[0], m[1], f"Seite {pno}, Zeile {li}")


def _spezifisch(ext: str, data: bytes, filename: str):
    if ext == ".pdf":
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        if tn.ist_beauftragung(text):
            return tn.beauftragung(text, filename)
    elif ext in (".docx", ".docm"):
        from docx import Document
        doc = Document(io.BytesIO(data))
        zeilen = []
        for t in doc.tables:
            for r in t.rows:
                z = []
                for c in r.cells:
                    x = c.text.strip()
                    if not z or z[-1] != x:
                        z.append(x)
                zeilen.append(z)
        if tn.ist_kundeninfo(zeilen):
            return tn.kundeninfo(zeilen, filename)
    return [], []
