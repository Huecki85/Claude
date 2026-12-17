"""Dokumentenimport (Ben, 17.12.2026): tatsächlichen Dateityp prüfen und Inhalte formatunabhängig lesen.

Jeder Leser liefert ein „Dok“ (dict) mit Text, Tabellen und Fundstellen. Ältere oder nicht direkt lesbare Formate
werden auf einer Arbeitskopie in einem temporären Ordner umgewandelt (macOS „textutil“/„sips“, sonst LibreOffice,
falls installiert). Nichts wird ausgeführt (keine Makros), nichts nachgeladen; die Datei selbst bleibt unverändert.

Unterstützungsstand je Format: UNTERSTUETZUNG (wird in der Oberfläche je Datei angezeigt).
"""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

# Format → (Stufe, Text für die Oberfläche)
UNTERSTUETZUNG = {
    "docx": ("voll", "Word: Text, Tabellen, Formularfelder, Kontrollkästchen, Inhaltssteuerelemente, Kopf-/Fußzeilen"),
    "docm": ("voll", "Word mit Makros: gelesen wie .docx, Makros werden nie ausgeführt"),
    "xlsx": ("voll", "Excel: alle Blätter, Formeln und gespeicherte Ergebnisse, Tabellen"),
    "xlsm": ("voll", "Excel mit Makros: gelesen wie .xlsx, Makros werden nie ausgeführt"),
    "pdf": ("voll", "PDF: Textebene je Seite; Seiten ohne Text über die lokale Texterkennung"),
    "csv": ("voll", "CSV: Zeilen und Spalten (Trennzeichen wird erkannt)"),
    "txt": ("voll", "Text: Zeilen"),
    "png": ("ocr", "Bild: lokale Texterkennung (macOS Vision, sonst Tesseract)"),
    "jpg": ("ocr", "Bild: lokale Texterkennung (macOS Vision, sonst Tesseract)"),
    "tiff": ("ocr", "Bild: lokale Texterkennung (macOS Vision, sonst Tesseract)"),
    "heic": ("konverter", "HEIC: Umwandlung mit macOS „sips“, dann Texterkennung"),
    "doc": ("konverter", "Word 97–2003: Umwandlung mit macOS „textutil“ oder LibreOffice (Formularfelder gehen dabei verloren)"),
    "rtf": ("konverter", "RTF: Umwandlung mit macOS „textutil“ oder LibreOffice"),
    "odt": ("konverter", "OpenDocument-Text: Umwandlung mit macOS „textutil“ oder LibreOffice"),
    "ods": ("eingeschraenkt", "OpenDocument-Tabelle: Zellwerte direkt gelesen (ohne Formeln); mit LibreOffice vollständig"),
    "xls": ("konverter", "Excel 97–2003: nur mit LibreOffice; sonst in Excel als .xlsx speichern"),
    "xlsb": ("konverter", "Excel binär: nur mit LibreOffice; sonst in Excel als .xlsx speichern"),
}


class LeseFehler(Exception):
    def __init__(self, ursache: str, naechster_schritt: str = ""):
        super().__init__(ursache)
        self.ursache = ursache
        self.naechster_schritt = naechster_schritt


# ------------------------------------------------------------------ Dateityp

def dateityp(name: str, roh: bytes) -> tuple[str, str]:
    """(tatsächliches Format, Hinweis). Format leer = unbekannt. Der Dateiname ist nur ein Hinweis."""
    ext = Path(name).suffix.lower().lstrip(".")
    ext = {"jpeg": "jpg", "tif": "tiff", "text": "txt"}.get(ext, ext)
    fmt = ""
    if roh[:4] == b"%PDF" or b"%PDF-" in roh[:1024]:
        fmt = "pdf"
    elif roh[:4] == b"PK\x03\x04":
        try:
            with zipfile.ZipFile(io.BytesIO(roh)) as z:
                namen = set(z.namelist())
                mime = z.read("mimetype").decode("ascii", "ignore").strip() if "mimetype" in namen else ""
        except zipfile.BadZipFile:
            return "", "Die Datei ist ein beschädigtes ZIP-Archiv."
        if "word/document.xml" in namen:
            fmt = "docm" if "word/vbaProject.bin" in namen else "docx"
        elif "xl/workbook.xml" in namen:
            fmt = "xlsm" if "xl/vbaProject.bin" in namen else "xlsx"
        elif "xl/workbook.bin" in namen:
            fmt = "xlsb"
        elif mime.endswith("opendocument.text"):
            fmt = "odt"
        elif mime.endswith("opendocument.spreadsheet"):
            fmt = "ods"
        else:
            return "", "ZIP-Archiv ohne bekanntes Dokument (bitte entpacken und die Dateien einzeln ablegen)."
    elif roh[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        kopf = roh[:200000]
        if "EncryptedPackage".encode("utf-16-le") in kopf:
            return "verschluesselt", ""
        if "WordDocument".encode("utf-16-le") in kopf:
            fmt = "doc"
        elif "Workbook".encode("utf-16-le") in kopf or "Book".encode("utf-16-le") in kopf:
            fmt = "xls"
        else:
            return "", "Altes Office-Format, Inhalt nicht erkannt."
    elif roh[:8] == b"\x89PNG\r\n\x1a\n":
        fmt = "png"
    elif roh[:3] == b"\xff\xd8\xff":
        fmt = "jpg"
    elif roh[:4] in (b"II*\x00", b"MM\x00*"):
        fmt = "tiff"
    elif roh[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc", b"ftypmsf1"):
        fmt = "heic"
    elif roh[:5] == b"{\\rtf":
        fmt = "rtf"
    else:
        probe = roh[:4096]
        if probe and b"\x00" not in probe:
            fmt = "csv" if ext == "csv" or _ist_csv(_dekodieren(roh)) else "txt"
    hinweis = ""
    if fmt and ext and ext != fmt and not ({ext, fmt} <= {"txt", "csv", "md"}):
        hinweis = f"Endung „.{ext}“, tatsächlich {fmt.upper()} – gelesen als {fmt.upper()}."
    return fmt, hinweis


def _dekodieren(roh: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return roh.decode(enc)
        except UnicodeDecodeError:
            continue
    return roh.decode("utf-8", errors="replace")


def _ist_csv(text: str) -> bool:
    zeilen = [z for z in text.splitlines()[:20] if z.strip()]
    if len(zeilen) < 2:
        return False
    for t in (";", "\t", ","):
        n = [z.count(t) for z in zeilen]
        if min(n) >= 1 and max(n) - min(n) <= 1:
            return True
    return False


# ------------------------------------------------------------------ Konverter (nur lokal, auf einer Arbeitskopie)

def _soffice() -> str | None:
    for p in ("/Applications/LibreOffice.app/Contents/MacOS/soffice", shutil.which("soffice") or "", shutil.which("libreoffice") or ""):
        if p and Path(p).exists():
            return p
    return None


def konverter_verfuegbar(fmt: str) -> bool:
    if fmt in ("doc", "rtf", "odt"):
        return bool(shutil.which("textutil") or Path("/usr/bin/textutil").exists() or _soffice())
    if fmt == "heic":
        return bool(Path("/usr/bin/sips").exists() or _heif_pillow())
    if fmt in ("xls", "xlsb"):
        return bool(_soffice())
    return True


def _heif_pillow() -> bool:
    try:
        import pillow_heif  # noqa: F401
        return True
    except ImportError:
        return False


def umwandeln(roh: bytes, von: str, nach: str) -> bytes:
    """Arbeitskopie in einem temporären Ordner umwandeln; das Original bleibt unberührt."""
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / f"quelle.{von}"
        src.write_bytes(roh)
        ziel = Path(td) / f"quelle.{nach}"
        if von == "heic":
            if Path("/usr/bin/sips").exists():
                r = subprocess.run(["/usr/bin/sips", "-s", "format", "png", str(src), "--out", str(ziel)],
                                   capture_output=True, timeout=120)
                if r.returncode == 0 and ziel.exists():
                    return ziel.read_bytes()
            if _heif_pillow():
                import pillow_heif
                from PIL import Image
                pillow_heif.register_heif_opener()
                with Image.open(src) as im:
                    b = io.BytesIO()
                    im.convert("RGB").save(b, "PNG")
                    return b.getvalue()
            raise LeseFehler("HEIC-Bilder können hier nicht umgewandelt werden.",
                             "Bild in der Vorschau-App als PNG oder JPG exportieren und erneut ablegen.")
        textutil = shutil.which("textutil") or ("/usr/bin/textutil" if Path("/usr/bin/textutil").exists() else None)
        if von in ("doc", "rtf", "odt") and nach == "docx" and textutil:
            r = subprocess.run([textutil, "-convert", "docx", "-output", str(ziel), str(src)], capture_output=True, timeout=180)
            if r.returncode == 0 and ziel.exists():
                return ziel.read_bytes()
        so = _soffice()
        if so:
            r = subprocess.run([so, "--headless", "--norestore", f"-env:UserInstallation=file://{td}/profil",
                                "--convert-to", nach, "--outdir", td, str(src)], capture_output=True, timeout=300)
            if r.returncode == 0 and ziel.exists():
                return ziel.read_bytes()
        weg = {"doc": "In Word öffnen und als .docx speichern", "rtf": "In Word oder TextEdit als .docx speichern",
               "odt": "In Word oder LibreOffice als .docx speichern", "xls": "In Excel öffnen und als .xlsx speichern",
               "xlsb": "In Excel öffnen und als .xlsx speichern", "ods": "In Excel oder LibreOffice als .xlsx speichern"}
        raise LeseFehler(f"Für {von.upper()} ist kein lokaler Konverter verfügbar"
                         f"{' (LibreOffice ist nicht installiert)' if von in ('xls', 'xlsb') else ''}.",
                         weg.get(von, "Datei in ein unterstütztes Format umwandeln") + " und erneut ablegen.")


# ------------------------------------------------------------------ Leser

def neues_dok(name: str, fmt: str) -> dict:
    return {"name": name, "format": fmt, "weg": "direkt", "text": "", "abschnitte": [], "tabellen": [],
            "seiten": [], "blaetter": [], "hinweise": [], "bytes_fuer": {}}


def _absatz(dok: dict, text: str, ort: str, genau: str = "exakt") -> None:
    text = re.sub(r"[ \t\xa0]+", " ", str(text or "")).strip()
    if text:
        dok["abschnitte"].append({"text": text, "ort": ort, "genauigkeit": genau})


def lesen(name: str, roh: bytes) -> dict:
    """Datei lesen. Wirft LeseFehler mit Ursache und nächstem Schritt."""
    fmt, hinweis = dateityp(name, roh)
    if fmt == "verschluesselt":
        raise LeseFehler("Die Datei ist mit einem Kennwort geschützt (verschlüsselt).",
                         "In Word/Excel öffnen, Kennwortschutz entfernen („Datei → Schützen“) und erneut ablegen.")
    if not fmt:
        raise LeseFehler(hinweis or "Dateityp nicht erkannt.", "Als PDF, Word- oder Excel-Datei speichern und erneut ablegen.")
    dok = neues_dok(name, fmt)
    if hinweis:
        dok["hinweise"].append(hinweis)
    if fmt in ("doc", "rtf", "odt"):
        roh = umwandeln(roh, fmt, "docx")
        dok["weg"] = f"umgewandelt aus {fmt.upper()}"
        fmt_lesen = "docx"
    elif fmt in ("xls", "xlsb"):
        roh = umwandeln(roh, fmt, "xlsx")
        dok["weg"] = f"umgewandelt aus {fmt.upper()}"
        fmt_lesen = "xlsx"
    elif fmt == "ods":
        if _soffice():
            roh = umwandeln(roh, fmt, "xlsx")
            dok["weg"] = "umgewandelt aus ODS"
            fmt_lesen = "xlsx"
        else:
            fmt_lesen = "ods"
    elif fmt == "heic":
        roh = umwandeln(roh, fmt, "png")
        dok["weg"] = "umgewandelt aus HEIC"
        fmt_lesen = "png"
    else:
        fmt_lesen = fmt
    dok["lese_format"] = fmt_lesen
    if fmt_lesen in ("docx", "docm"):
        _lies_docx(dok, roh)
    elif fmt_lesen in ("xlsx", "xlsm"):
        _lies_xlsx(dok, roh)
    elif fmt_lesen == "ods":
        _lies_ods(dok, roh)
    elif fmt_lesen == "pdf":
        _lies_pdf(dok, roh)
    elif fmt_lesen in ("png", "jpg", "tiff"):
        _lies_bild(dok, roh)
    elif fmt_lesen in ("txt", "csv"):
        _lies_text(dok, roh, fmt_lesen)
    dok["roh_lesbar"] = roh   # (umgewandelte) Bytes für die fachlichen Leser; wird nicht gespeichert
    dok["text"] = "\n".join(a["text"] for a in dok["abschnitte"])
    return dok


def _lies_docx(dok: dict, roh: bytes) -> None:
    from docx import Document
    from docx.oxml.ns import qn
    try:
        d = Document(io.BytesIO(roh))
    except Exception as e:
        raise LeseFehler(f"Word-Datei ist beschädigt ({e.__class__.__name__}).", "In Word öffnen, reparieren lassen und neu speichern.")
    # Kopf- und Fußzeilen (je Abschnitt, auch erste Seite)
    for si, s in enumerate(d.sections, 1):
        for art, teile in (("Kopfzeile", (s.header, s.first_page_header)), ("Fußzeile", (s.footer, s.first_page_footer))):
            for nr, hf in enumerate(teile):
                try:
                    if hf is None or hf.is_linked_to_previous:
                        continue
                    txt = " ".join(p.text for p in hf.paragraphs)
                    for t in hf.tables:
                        txt += " " + " | ".join(c.text for r in t.rows for c in r.cells)
                except Exception:
                    continue
                _absatz(dok, txt, f"Abschnitt {si}, {art}{' (erste Seite)' if nr else ''}")
    body = d.element.body
    pi = ti = 0
    for el in body.iterchildren():
        if el.tag == qn("w:p"):
            pi += 1
            _absatz(dok, "".join(t.text or "" for t in el.iter(qn("w:t"))), f"Absatz {pi}")
        elif el.tag == qn("w:tbl"):
            ti += 1
            zeilen = []
            for ri, tr in enumerate(el.iter(qn("w:tr")), 1):
                zellen = []
                for ci, tc in enumerate(tr.findall(qn("w:tc")), 1):
                    zt = "".join(t.text or "" for t in tc.iter(qn("w:t"))).strip()
                    box = _kaestchen(tc)
                    if box:
                        zt = (zt + " " + box).strip()
                    zellen.append(zt)
                zeilen.append(zellen)
                _absatz(dok, " | ".join(z for z in zellen if z), f"Tabelle {ti}, Zeile {ri}")
            dok["tabellen"].append({"ort": f"Tabelle {ti}", "zeilen": zeilen})
        elif el.tag == qn("w:sdt"):
            pi += 1
            tag = el.find(".//" + qn("w:tag"))
            _absatz(dok, "".join(t.text or "" for t in el.iter(qn("w:t"))),
                    f"Inhaltssteuerelement „{tag.get(qn('w:val')) if tag is not None else pi}“")
    # Formularfelder, Kontrollkästchen, Textmarken als eigene Fundstellen
    felder = {}
    for ff in body.iter(qn("w:ffData")):
        n = ff.find(qn("w:name"))
        if n is not None and n.get(qn("w:val")):
            felder[n.get(qn("w:val"))] = True
    dok["formularfelder"] = sorted(felder)
    bm = [b.get(qn("w:name")) for b in body.iter(qn("w:bookmarkStart")) if b.get(qn("w:name"), "").strip("_")]
    dok["textmarken"] = sorted(set(bm))[:500]


def _kaestchen(tc) -> str:
    """Angekreuzte Kästchen (Formular oder Steuerelement) als [X], leere als [ ]."""
    from docx.oxml.ns import qn
    out = []
    for cb in tc.iter(qn("w:checkBox")):
        v = cb.find(qn("w:checked"))
        d = cb.find(qn("w:default"))
        an = (v is not None and v.get(qn("w:val"), "1") not in ("0", "false")) or \
             (v is None and d is not None and d.get(qn("w:val")) in ("1", "true"))
        out.append("[X]" if an else "[ ]")
    w14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
    for cb in tc.iter(w14 + "checked"):
        out.append("[X]" if cb.get(w14 + "val") in ("1", "true") else "[ ]")
    return " ".join(out)


def _lies_xlsx(dok: dict, roh: bytes) -> None:
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(roh), data_only=True, read_only=True)
    except Exception as e:
        if "encrypt" in str(e).lower():
            raise LeseFehler("Die Arbeitsmappe ist verschlüsselt.", "In Excel den Kennwortschutz entfernen und erneut ablegen.")
        raise LeseFehler(f"Excel-Datei nicht lesbar ({e.__class__.__name__}).", "In Excel öffnen und als .xlsx neu speichern.")
    from .extract import _col
    for ws in wb.worksheets:
        zustand = getattr(ws, "sheet_state", "visible")
        dok["blaetter"].append({"name": ws.title, "zustand": zustand})
        for r, row in enumerate(ws.iter_rows(values_only=True), 1):
            if r > 2000:
                break
            werte = [(c, v) for c, v in enumerate(row or ()) if v not in (None, "")]
            if werte:
                _absatz(dok, " | ".join(_xl_text(v) for _, v in werte),
                        f"Blatt „{ws.title}“, Zeile {r} ({_col(werte[0][0])}{r}–{_col(werte[-1][0])}{r})")
    wb.close()


def _xl_text(v) -> str:
    if hasattr(v, "strftime"):
        return v.strftime("%d.%m.%Y %H:%M").replace(" 00:00", "")
    return str(v)


def _lies_ods(dok: dict, roh: bytes) -> None:
    """Minimaler ODS-Leser (Zellwerte, wiederholte Zellen/Zeilen), ohne Formeln."""
    from lxml import etree
    ns = {"table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0", "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
          "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0"}
    try:
        with zipfile.ZipFile(io.BytesIO(roh)) as z:
            x = etree.fromstring(z.read("content.xml"))
    except Exception as e:
        raise LeseFehler(f"ODS-Datei nicht lesbar ({e.__class__.__name__}).", "In Excel oder LibreOffice als .xlsx speichern.")
    T = "{%s}" % ns["table"]
    O = "{%s}" % ns["office"]
    blaetter = []
    for tab in x.iter(T + "table"):
        name = tab.get(T + "name")
        zeilen = []
        for tr in tab.iter(T + "table-row"):
            rep = min(int(tr.get(T + "number-rows-repeated", "1")), 1000)
            zellen = []
            for tc in tr:
                if tc.tag not in (T + "table-cell", T + "covered-table-cell"):
                    continue
                n = min(int(tc.get(T + "number-columns-repeated", "1")), 200)
                typ = tc.get(O + "value-type")
                if typ in ("float", "percentage", "currency"):
                    v = float(tc.get(O + "value"))
                elif typ == "date":
                    v = tc.get(O + "date-value")
                elif typ == "time":
                    v = tc.get(O + "time-value")
                else:
                    v = "\n".join("".join(p.itertext()) for p in tc.iter("{%s}p" % ns["text"])) or None
                zellen += [v] * n
            while zellen and zellen[-1] in (None, ""):
                zellen.pop()
            zeilen += [zellen] * rep if zellen else [[]] * min(rep, 1)
        blaetter.append({"name": name, "zeilen": zeilen})
        dok["blaetter"].append({"name": name, "zustand": "visible"})
        from .extract import _col
        for r, z in enumerate(zeilen, 1):
            w = [(c, v) for c, v in enumerate(z) if v not in (None, "")]
            if w:
                _absatz(dok, " | ".join(str(v) for _, v in w), f"Blatt „{name}“, Zeile {r} ({_col(w[0][0])}{r})")
    dok["ods_blaetter"] = blaetter


def _lies_pdf(dok: dict, roh: bytes) -> None:
    import pdfplumber
    try:
        pdf = pdfplumber.open(io.BytesIO(roh))
    except Exception as e:
        msg = str(e).lower()
        if "password" in msg or "encrypt" in msg:
            raise LeseFehler("Das PDF ist kennwortgeschützt.", "PDF ohne Kennwortschutz speichern (Vorschau → Exportieren) und erneut ablegen.")
        raise LeseFehler(f"PDF beschädigt oder nicht lesbar ({e.__class__.__name__}).", "PDF neu exportieren oder drucken und erneut ablegen.")
    ohne_text = []
    with pdf:
        for pno, page in enumerate(pdf.pages, 1):
            try:
                t = page.extract_text() or ""
            except Exception:
                t = ""
            dok["seiten"].append({"nr": pno, "text": t, "ocr": False})
            if len(re.sub(r"\s", "", t)) < 25:
                ohne_text.append(pno)
                continue
            for li, z in enumerate(t.splitlines(), 1):
                _absatz(dok, z, f"Seite {pno}, Zeile {li}")
            try:
                for ti, tab in enumerate(page.extract_tables() or [], 1):
                    dok["tabellen"].append({"ort": f"Seite {pno}, Tabelle {ti}",
                                            "zeilen": [[str(c or "").replace("\n", " ") for c in r] for r in tab]})
            except Exception:
                pass
    if ohne_text:
        _ocr_seiten(dok, roh, ohne_text)


def _ocr_seiten(dok: dict, roh: bytes, seiten: list[int]) -> None:
    """Gemischte PDFs: nur Seiten ohne Textebene erkennen (keine doppelten Inhalte), Seitennummern bleiben."""
    from . import ocr
    try:
        from pypdf import PdfReader, PdfWriter
        r = PdfReader(io.BytesIO(roh))
        w = PdfWriter()
        for p in seiten:
            w.add_page(r.pages[p - 1])
        b = io.BytesIO()
        w.write(b)
        teil = b.getvalue()
        erg = ocr.erkennen(teil)
    except Exception as e:
        dok["hinweise"].append(f"Seite(n) {', '.join(map(str, seiten))} ohne Textebene; Texterkennung nicht möglich ({str(e)[:160]}).")
        dok["ocr_fehler"] = True
        return
    for p, s in zip(seiten, erg):
        txt = ocr.text([s])
        dok["seiten"][p - 1].update(text=txt, ocr=True, woerter=s.get("woerter") or [], breite=s.get("breite"), hoehe=s.get("hoehe"))
        for li, z in enumerate(txt.splitlines(), 1):
            _absatz(dok, z, f"Seite {p}, Zeile {li} (Texterkennung)", "ocr")
    dok["weg"] = "Textebene + Texterkennung" if len(seiten) < len(dok["seiten"]) else "Texterkennung"


def _lies_bild(dok: dict, roh: bytes) -> None:
    from . import ocr, screenshots
    try:
        pdf = screenshots._als_pdf(roh)
    except Exception as e:
        raise LeseFehler(f"Bild nicht lesbar ({e.__class__.__name__}).", "Bild als PNG oder JPG neu speichern.")
    try:
        erg = ocr.erkennen(pdf)
    except Exception as e:
        raise LeseFehler(f"Texterkennung nicht möglich: {str(e)[:200]}", "Installationsskript erneut ausführen oder die Angaben abtippen.")
    for i, s in enumerate(erg, 1):
        txt = ocr.text([s])
        dok["seiten"].append({"nr": i, "text": txt, "ocr": True, "woerter": s.get("woerter") or []})
        for li, z in enumerate(txt.splitlines(), 1):
            _absatz(dok, z, f"Bild, Zeile {li} (Texterkennung)", "ocr")
    dok["weg"] = "Texterkennung"
    dok["pdf_aus_bild"] = pdf


def _lies_text(dok: dict, roh: bytes, fmt: str) -> None:
    text = _dekodieren(roh)
    if fmt == "csv":
        import csv
        trenner = max((";", "\t", ","), key=lambda t: text[:4000].count(t))
        zeilen = list(csv.reader(io.StringIO(text), delimiter=trenner))
        dok["tabellen"].append({"ort": "CSV", "zeilen": zeilen})
        for i, z in enumerate(zeilen, 1):
            _absatz(dok, " | ".join(x for x in z if x.strip()), f"Zeile {i}")
    else:
        for i, z in enumerate(text.splitlines(), 1):
            _absatz(dok, z, f"Zeile {i}")
