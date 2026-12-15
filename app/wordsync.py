"""Lesen und Schreiben der von der App verwalteten Felder in Word-Dokumenten (.docx).

Stabile Zuordnung ohne freie Textersetzung. Unterstützte Anker:

1. **Formularfelder (Legacy-Formularfelder)** – wie in den vorhandenen Vorlagen
   (Rev 15): FORMTEXT, FORMDROPDOWN, FORMCHECKBOX. Zuordnung über den Namen der
   Textmarke, z. B. ``Organisation``, ``ZA1``, ``Standard1``. Gleichnamige Felder in
   allen Dokumenten erhalten denselben Wert.
2. **Dokumentvariablen** (``DOCVARIABLE``) – die Vorlagen-Kopfzeile zeigt
   ``Organisation``, ``ZAListe`` und ``Auditjahr``. Die App setzt die Variablen und
   aktualisiert die angezeigten Feldergebnisse, damit Word sie sofort zeigt.
3. **Inhaltssteuerelemente** mit Tag = Feldschlüssel (oder ``AM:<Feldschlüssel>``) – für
   neue, selbst erstellte Vorlagen.
4. **Platzhalter** ``{{Feldschlüssel}}`` in neuen Vorlagen werden beim Übernehmen einmalig
   in Inhaltssteuerelemente umgewandelt.

Alle übrigen Inhalte und Formatierungen bleiben unverändert.
"""
from __future__ import annotations

import copy
import hashlib
import os
import random
import re
import shutil
import tempfile
import zipfile
from datetime import date, datetime
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from lxml import etree

XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
EMPTY_FORMTEXT = " " * 5          # So stellt Word ein leeres Textformularfeld dar
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z0-9_ÄÖÜäöüß]+)\s*\}\}")
DOCVAR_RE = re.compile(r"^\s*DOCVARIABLE\s+(\S+)", re.I)
HEADER_LABELS = {  # Beschriftung in der Kopfzeilentabelle -> Dokumentvariable
    "organisation": "Organisation",
    "audits(za)": "ZAListe",
    "audits (za)": "ZAListe",
    "audit(za)": "ZAListe",
    "stand": "Stand",
}
EDITABLE_SUFFIXES = {".docx"}
CONVERT_SUFFIXES = {".dotx"}


def W(tag: str) -> str:
    return qn(tag)


# ============================================================ Formatierung

_WORD_DATE_TOKENS = [("yyyy", "%Y"), ("yy", "%y"), ("MMMM", "%B"), ("MM", "%m"), ("dd", "%d")]


def word_date_format_to_strftime(fmt: str) -> str:
    out = fmt
    for a, b in _WORD_DATE_TOKENS:
        out = out.replace(a, b)
    out = re.sub(r"(?<!%)\bM\b", "%m", out)
    out = re.sub(r"(?<!%)\bd\b", "%d", out)
    return out


def parse_date(s: str) -> date | None:
    s = (s or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%d/%m/%Y", "%d. %m. %Y", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    months = {"januar": 1, "jan": 1, "februar": 2, "feb": 2, "märz": 3, "maerz": 3, "mär": 3, "april": 4,
              "apr": 4, "mai": 5, "juni": 6, "jun": 6, "juli": 7, "jul": 7, "august": 8, "aug": 8,
              "september": 9, "sep": 9, "sept": 9, "oktober": 10, "okt": 10, "november": 11, "nov": 11,
              "dezember": 12, "dez": 12}
    m = re.match(r"(\d{1,2})\.?\s*([A-Za-zäÄ]+)\.?\s+(\d{4})", s)
    if m and m.group(2).lower() in months:
        try:
            return date(int(m.group(3)), months[m.group(2).lower()], int(m.group(1)))
        except ValueError:
            return None
    return None


def parse_number(s) -> float | None:
    if s is None:
        return None
    t = str(s).strip().replace(" ", "").replace(" ", "")
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def format_number(v: float, fmt: str | None) -> str:
    decimals = 0
    if fmt and ("," in fmt or "." in fmt):
        sep = "," if "," in fmt else "."
        decimals = len(fmt.split(sep)[-1])
    s = f"{v:.{decimals}f}"
    return s.replace(".", ",")


def norm_text(s) -> str:
    if s is None:
        return ""
    s = str(s).replace(" ", " ").replace("\r", "")
    return s.strip()


def canonical(field: dict, value):
    """Einheitliche Darstellung eines App-Werts zum Vergleichen."""
    t = field.get("typ", "text")
    if t == "checkbox":
        return bool(value) and str(value).lower() not in ("0", "false", "nein", "")
    if value is None:
        return ""
    if t == "datum":
        d = parse_date(str(value))
        return d.isoformat() if d else norm_text(value)
    if t == "zahl":
        n = parse_number(value)
        if n is None:
            return norm_text(value)
        return ("%f" % n).rstrip("0").rstrip(".")
    return norm_text(value)


# ============================================================ Datei-Hilfen

def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def lock_file(path: Path) -> Path | None:
    """Word legt neben geöffneten Dateien eine Sperrdatei '~$…' an."""
    name = path.name
    for c in ("~$" + name, "~$" + name[2:], "~$" + name[1:]):
        p = path.parent / c
        if p.exists():
            return p
    return None


def backup_file(path: Path, backup_root: Path, rel: str) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    target = backup_root / stamp / rel
    i = 2
    while target.exists():
        target = backup_root / f"{stamp}_{i}" / rel
        i += 1
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, target)
    return target


def dotx_to_docx(src: Path, dst: Path) -> None:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "x", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(
                    b"wordprocessingml.template.main+xml",
                    b"wordprocessingml.document.main+xml")
            zout.writestr(item, data)


# ============================================================ XML-Hilfen

def _parts(doc):
    """Hauptteil, alle eigenen Kopf- und Fußzeilen."""
    yield "body", doc.element.body
    seen = set()
    for s in doc.sections:
        for name in ("header", "first_page_header", "even_page_header",
                     "footer", "first_page_footer", "even_page_footer"):
            hf = getattr(s, name)
            try:
                if hf.is_linked_to_previous:
                    continue
                el = hf._element
            except Exception:
                continue
            if id(el) in seen:
                continue
            seen.add(id(el))
            yield name, el


def _runs_text(el) -> str:
    out = []
    for node in el.iter():
        if node.tag == W("w:t"):
            out.append(node.text or "")
        elif node.tag in (W("w:br"), W("w:cr")):
            out.append("\n")
        elif node.tag == W("w:tab"):
            out.append("\t")
    return "".join(out)


def _runs_text_list(runs) -> str:
    return "".join(_runs_text(r) for r in runs)


def _text_children(text: str) -> list:
    out = []
    for i, line in enumerate(text.split("\n")):
        if i:
            out.append(etree.Element(W("w:br")))
        t = etree.Element(W("w:t"))
        t.text = line
        t.set(XML_SPACE, "preserve")
        out.append(t)
    return out


def _set_run_text(run, text: str) -> None:
    for child in list(run):
        if child.tag != W("w:rPr"):
            run.remove(child)
    for c in _text_children(text):
        run.append(c)


def _new_run(text: str, rpr=None):
    r = etree.Element(W("w:r"))
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    for c in _text_children(text):
        r.append(c)
    return r


# ============================================================ Felder (komplexe Felder)

class ComplexField:
    """Ein Word-Feld: begin – instrText – separate – Ergebnis – end."""

    def __init__(self, begin_run):
        self.begin_run = begin_run
        fc = begin_run.find(W("w:fldChar"))
        self.ffdata = fc.find(W("w:ffData")) if fc is not None else None
        self.instr = ""
        self.sep_run = None
        self.end_run = None
        self.result: list = []

    # ---- Formularfeld-Eigenschaften
    @property
    def name(self) -> str | None:
        if self.ffdata is None:
            return None
        n = self.ffdata.find(W("w:name"))
        return n.get(W("w:val")) if n is not None else None

    @property
    def kind(self) -> str | None:
        if self.ffdata is None:
            return None
        if self.ffdata.find(W("w:textInput")) is not None:
            return "text"
        if self.ffdata.find(W("w:ddList")) is not None:
            return "dropdown"
        if self.ffdata.find(W("w:checkBox")) is not None:
            return "checkbox"
        return None

    def text_type(self) -> tuple[str | None, str | None, int | None]:
        ti = self.ffdata.find(W("w:textInput"))
        t = ti.find(W("w:type"))
        f = ti.find(W("w:format"))
        m = ti.find(W("w:maxLength"))
        return (t.get(W("w:val")) if t is not None else None,
                f.get(W("w:val")) if f is not None else None,
                int(m.get(W("w:val"))) if m is not None else None)

    def entries(self) -> list[str]:
        dd = self.ffdata.find(W("w:ddList"))
        return [e.get(W("w:val")) for e in dd.findall(W("w:listEntry"))]

    # ---- Lesen
    def result_text(self) -> str:
        paras = []
        current_p = None
        buf = []
        for r in self.result:
            p = r.getparent()
            while p is not None and p.tag != W("w:p"):
                p = p.getparent()
            if current_p is not None and p is not current_p:
                paras.append("".join(buf))
                buf = []
            current_p = p
            buf.append(_runs_text(r))
        paras.append("".join(buf))
        return "\n".join(paras)

    def get_raw(self):
        k = self.kind
        if k == "text":
            t = self.result_text()
            return "" if t.replace(" ", "").strip() == "" else t.replace(" ", " ").strip()
        if k == "dropdown":
            dd = self.ffdata.find(W("w:ddList"))
            res = dd.find(W("w:result"))
            df = dd.find(W("w:default"))
            idx = int(res.get(W("w:val"))) if res is not None else (int(df.get(W("w:val"))) if df is not None else 0)
            ents = self.entries()
            return {"index": idx, "text": ents[idx] if 0 <= idx < len(ents) else ""}
        if k == "checkbox":
            cb = self.ffdata.find(W("w:checkBox"))
            ch = cb.find(W("w:checked"))
            if ch is not None:
                v = ch.get(W("w:val"))
                return v not in ("0", "false")
            df = cb.find(W("w:default"))
            return df is not None and df.get(W("w:val")) in ("1", "true")
        return None

    # ---- Schreiben
    def set_text(self, text: str) -> None:
        shown = text if text else EMPTY_FORMTEXT
        _, _, maxlen = self.text_type()
        if maxlen and len(shown) > maxlen:
            shown = shown[:maxlen]
        if self.sep_run is None:  # Feld ohne Ergebnisteil: Trenner ergänzen
            sep = etree.Element(W("w:r"))
            etree.SubElement(sep, W("w:fldChar")).set(W("w:fldCharType"), "separate")
            self.end_run.addprevious(sep)
            self.sep_run = sep
        if self.result:
            first = self.result[0]
            _set_run_text(first, shown)
            for r in self.result[1:]:
                parent = r.getparent()
                if parent is not None:
                    parent.remove(r)
            self.result = [first]
        else:
            rpr = self.begin_run.find(W("w:rPr"))
            r = _new_run(shown, rpr)
            self.end_run.addprevious(r)
            self.result = [r]

    def set_index(self, idx: int) -> None:
        dd = self.ffdata.find(W("w:ddList"))
        res = dd.find(W("w:result"))
        if res is None:
            res = etree.Element(W("w:result"))
            dd.insert(0, res)
        res.set(W("w:val"), str(idx))

    def add_entry(self, text: str) -> int:
        dd = self.ffdata.find(W("w:ddList"))
        e = etree.SubElement(dd, W("w:listEntry"))
        e.set(W("w:val"), text)
        return len(dd.findall(W("w:listEntry"))) - 1

    def set_checked(self, value: bool) -> None:
        cb = self.ffdata.find(W("w:checkBox"))
        ch = cb.find(W("w:checked"))
        if ch is None:
            ch = etree.SubElement(cb, W("w:checked"))
        ch.set(W("w:val"), "1" if value else "0")

    def set_display(self, text: str) -> None:
        """Für DOCVARIABLE-Felder: angezeigtes Ergebnis aktualisieren."""
        if self.result:
            _set_run_text(self.result[0], text)
            for r in self.result[1:]:
                if r.getparent() is not None:
                    r.getparent().remove(r)
            self.result = self.result[:1]
        elif self.end_run is not None:
            if self.sep_run is None:
                sep = etree.Element(W("w:r"))
                etree.SubElement(sep, W("w:fldChar")).set(W("w:fldCharType"), "separate")
                self.end_run.addprevious(sep)
                self.sep_run = sep
            rpr = self.begin_run.find(W("w:rPr"))
            r = _new_run(text, rpr)
            self.end_run.addprevious(r)
            self.result = [r]


def scan_complex_fields(root) -> list[ComplexField]:
    fields: list[ComplexField] = []
    stack: list[ComplexField] = []
    for run in root.iter(W("w:r")):
        fc = run.find(W("w:fldChar"))
        if fc is not None:
            t = fc.get(W("w:fldCharType"))
            if t == "begin":
                stack.append(ComplexField(run))
            elif t == "separate" and stack:
                stack[-1].sep_run = run
            elif t == "end" and stack:
                f = stack.pop()
                f.end_run = run
                fields.append(f)
            continue
        it = run.find(W("w:instrText"))
        if it is not None:
            if stack and stack[-1].sep_run is None:
                stack[-1].instr += it.text or ""
            continue
        if stack and stack[-1].sep_run is not None:
            stack[-1].result.append(run)
    return fields


class SimpleField:
    def __init__(self, el):
        self.el = el
        self.instr = el.get(W("w:instr")) or ""

    def set_display(self, text: str) -> None:
        runs = self.el.findall(W("w:r"))
        rpr = runs[0].find(W("w:rPr")) if runs else None
        for r in runs:
            self.el.remove(r)
        self.el.append(_new_run(text, rpr))


# ============================================================ Inhaltssteuerelemente

def _sdt_tag(sdt) -> str | None:
    pr = sdt.find(W("w:sdtPr"))
    if pr is None:
        return None
    t = pr.find(W("w:tag"))
    return t.get(W("w:val")) if t is not None else None


def _sdt_key(sdt) -> str | None:
    tag = _sdt_tag(sdt)
    if not tag:
        return None
    return tag[3:] if tag.startswith("AM:") else tag


def _sdt_text(sdt) -> str:
    pr = sdt.find(W("w:sdtPr"))
    if pr is not None and pr.find(W("w:showingPlcHdr")) is not None:
        return ""
    content = sdt.find(W("w:sdtContent"))
    if content is None:
        return ""
    paras = content.findall(W("w:p"))
    if paras:
        return "\n".join(_runs_text(p) for p in paras).strip()
    return _runs_text(content).strip()


def _sdt_checkbox(sdt):
    pr = sdt.find(W("w:sdtPr"))
    if pr is None:
        return None
    for el in pr:
        if el.tag.endswith("}checkbox"):
            for c in el:
                if c.tag.endswith("}checked"):
                    return c.get(c.tag.split("}")[0] + "}val") in ("1", "true")
            return False
    return None


def _set_sdt_checkbox(sdt, wert: bool) -> None:
    """Kontrollkästchen-Steuerelement (w14:checkbox) setzen: Zustand und angezeigtes Zeichen (☒/☐)."""
    pr = sdt.find(W("w:sdtPr"))
    cb = next((el for el in pr if el.tag.endswith("}checkbox")), None) if pr is not None else None
    if cb is None:
        return
    ns14 = cb.tag.split("}")[0] + "}"
    checked = cb.find(ns14 + "checked")
    if checked is None:
        checked = etree.SubElement(cb, ns14 + "checked")
    checked.set(ns14 + "val", "1" if wert else "0")
    state = cb.find(ns14 + ("checkedState" if wert else "uncheckedState"))
    zeichen = chr(int(state.get(ns14 + "val"), 16)) if state is not None and state.get(ns14 + "val") else ("☒" if wert else "☐")
    content = sdt.find(W("w:sdtContent"))
    if content is None:
        return
    ts = list(content.iter(W("w:t")))
    if ts:
        ts[0].text = zeichen
        for t in ts[1:]:
            t.text = ""
    else:
        r = content.find(".//" + W("w:r"))
        if r is None:
            content.append(_new_run(zeichen))
        else:
            _set_run_text(r, zeichen)


def _set_sdt_text(sdt, text: str, label: str) -> None:
    pr = sdt.find(W("w:sdtPr"))
    content = sdt.find(W("w:sdtContent"))
    if content is None:
        content = etree.SubElement(sdt, W("w:sdtContent"))
    rpr = None
    first_r = content.find(".//" + W("w:r"))
    if first_r is not None:
        rpr = first_r.find(W("w:rPr"))
    plc = pr.find(W("w:showingPlcHdr")) if pr is not None else None
    shown = text
    if not text:
        shown = f"[{label}]"
        if pr is not None and plc is None:
            etree.SubElement(pr, W("w:showingPlcHdr"))
    elif plc is not None:
        pr.remove(plc)
    paras = content.findall(W("w:p"))
    if paras:
        p = paras[0]
        for extra in paras[1:]:
            content.remove(extra)
        for child in list(p):
            if child.tag != W("w:pPr"):
                p.remove(child)
        p.append(_new_run(shown, rpr))
    else:
        for child in list(content):
            content.remove(child)
        content.append(_new_run(shown, rpr))


def _new_sdt(key: str, label: str, text: str, rpr=None):
    sdt = etree.Element(W("w:sdt"))
    pr = etree.SubElement(sdt, W("w:sdtPr"))
    if rpr is not None:
        pr.append(copy.deepcopy(rpr))
    etree.SubElement(pr, W("w:alias")).set(W("w:val"), label)
    etree.SubElement(pr, W("w:tag")).set(W("w:val"), key)
    etree.SubElement(pr, W("w:id")).set(W("w:val"), str(random.randint(10_000_000, 2_000_000_000)))
    etree.SubElement(pr, W("w:text")).set(W("w:multiLine"), "1")
    content = etree.SubElement(sdt, W("w:sdtContent"))
    content.append(_new_run(text or "", rpr))
    if not text:
        _set_sdt_text(sdt, "", label)
    return sdt


# ============================================================ Dokumentmodell

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def ist_altes_word(path: Path) -> bool:
    """Datei im alten Word-Format (.doc, OLE), auch wenn sie .docx heißt."""
    try:
        with open(path, "rb") as f:
            return f.read(8) == OLE_MAGIC
    except OSError:
        return False


class AltesFormat(Exception):
    """Datei heißt .docx, ist aber im alten Word-Format (.doc)."""


def _oeffnen(path: Path):
    if ist_altes_word(path):
        raise AltesFormat(f"„{Path(path).name}“ ist im alten Word-Format (.doc) gespeichert, obwohl die Datei auf .docx endet. "
                          f"Bitte mit „In .docx umwandeln“ umwandeln (das Original wird vorher gesichert).")
    return Document(str(path))


class WordDoc:
    """Geöffnetes Word-Dokument mit allen erkannten Ankern."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.doc = _oeffnen(self.path)
        self._scan()

    def _scan(self):
        self.formfields: dict[str, list[ComplexField]] = {}
        self.docvar_fields: dict[str, list] = {}
        self.sdts: dict[str, list] = {}
        self.header_has_docvars = False
        for part, root in _parts(self.doc):
            for f in scan_complex_fields(root):
                if f.name and f.kind:
                    self.formfields.setdefault(f.name, []).append(f)
                m = DOCVAR_RE.match(f.instr)
                if m:
                    self.docvar_fields.setdefault(m.group(1), []).append(f)
                    if "header" in part and m.group(1).lower() == "organisation":
                        self.header_has_docvars = True
            for fs in root.iter(W("w:fldSimple")):
                sf = SimpleField(fs)
                m = DOCVAR_RE.match(sf.instr)
                if m:
                    self.docvar_fields.setdefault(m.group(1), []).append(sf)
                    if "header" in part and m.group(1).lower() == "organisation":
                        self.header_has_docvars = True
            for sdt in root.iter(W("w:sdt")):
                k = _sdt_key(sdt)
                if k:
                    self.sdts.setdefault(k, []).append(sdt)

    # ---- Dokumentvariablen
    def _docvars_el(self, create=False):
        settings = self.doc.settings.element
        dv = settings.find(W("w:docVars"))
        if dv is None and create:
            dv = etree.SubElement(settings, W("w:docVars"))
        return dv

    def get_docvars(self) -> dict[str, str]:
        dv = self._docvars_el()
        if dv is None:
            return {}
        return {e.get(W("w:name")): e.get(W("w:val")) for e in dv.findall(W("w:docVar"))}

    def set_docvar(self, name: str, value: str) -> bool:
        dv = self._docvars_el(create=True)
        el = None
        for e in dv.findall(W("w:docVar")):
            if e.get(W("w:name")) == name:
                el = e
        if el is None:
            el = etree.SubElement(dv, W("w:docVar"))
            el.set(W("w:name"), name)
        changed = el.get(W("w:val")) != value
        el.set(W("w:val"), value)
        for f in self.docvar_fields.get(name, []):
            f.set_display(value)
        return changed

    # ---- Kopfzeile
    def kopfzeile_luecken(self) -> list:
        """Leere Wertzellen neben bekannten Beschriftungen (Organisation, Audits (ZA), Stand) in allen Kopfzeilen."""
        out = []
        for part, root in _parts(self.doc):
            if "header" not in part:
                continue
            for tr in root.iter(W("w:tr")):
                cells = tr.findall(W("w:tc"))
                if len(cells) < 2:
                    continue
                label = re.sub(r"\s+", " ", _runs_text(cells[0])).strip().lower().rstrip(":").strip()
                var = HEADER_LABELS.get(label) or HEADER_LABELS.get(label.replace(" ", ""))
                if var and not _runs_text(cells[1]).strip() and not any(
                        DOCVAR_RE.match(f.get(W("w:instr")) or "") for f in cells[1].iter(W("w:fldSimple"))):
                    out.append((cells, var))
        return out

    def ensure_standard_header(self, title: str) -> str | None:
        """Ergänzt die Standard-Audit-Kopfzeile (Organisation / Audits (ZA) / Stand).
        Rückgabe: Beschreibung der Änderung oder None, wenn bereits vorhanden."""
        luecken = self.kopfzeile_luecken()
        if self.header_has_docvars and not luecken:
            return None
        # 1) Vorhandene Kopfzeilentabelle mit leeren Wertzellen ergänzen
        filled = []
        for cells, var in luecken:
            if True:  # noqa: SIM108 (Einrückung wie zuvor)
                p = cells[1].find(W("w:p"))
                if p is None:
                    p = etree.SubElement(cells[1], W("w:p"))
                rpr = None
                lab_r = cells[0].find(".//" + W("w:r"))
                if lab_r is not None and lab_r.find(W("w:rPr")) is not None:
                    rpr = copy.deepcopy(lab_r.find(W("w:rPr")))
                    for b in rpr.findall(W("w:b")):
                        rpr.remove(b)
                p.append(_docvar_field(var, "Leer", rpr))
                filled.append(var)
        if filled:
            self._scan()
            return "Kopfzeile ergänzt (vorhandene Tabelle): " + ", ".join(filled)
        if self.header_has_docvars:
            return None
        sec = self.doc.sections[0]
        hdr = sec.header
        hdr.is_linked_to_previous = False
        el = hdr._element
        # 2) Keine passende Struktur: Standard-Kopfzeile einfügen
        el.insert(0, _standard_header_table(title))
        self._scan()
        return "Standard-Audit-Kopfzeile eingefügt"

    # ---- Platzhalter
    def convert_placeholders(self, labels: dict[str, str]) -> int:
        count = 0
        for _, root in _parts(self.doc):
            for p in list(root.iter(W("w:p"))):
                runs = [r for r in p if r.tag == W("w:r")]
                if not runs:
                    continue
                texts = [_runs_text(r) for r in runs]
                matches = [m for m in PLACEHOLDER_RE.finditer("".join(texts)) if m.group(1) in labels]
                for m in reversed(matches):
                    count += _replace_span(p, runs, texts, m.start(), m.end(), m.group(1), labels[m.group(1)])
                    runs = [r for r in p if r.tag == W("w:r")]
                    texts = [_runs_text(r) for r in runs]
        if count:
            self._scan()
        return count

    # ---- Querverweise auf Formularfelder (REF Textmarke) im angezeigten Ergebnis nachziehen
    def refresh_refs(self) -> int:
        n = 0
        for _, root in _parts(self.doc):
            for f in scan_complex_fields(root):
                m = re.match(r"^\s*REF\s+(\S+)", f.instr, re.I)
                if not m or not f.result:
                    continue
                target = self.formfields.get(m.group(1))
                if not target or target[0].kind == "checkbox":
                    continue
                raw = target[0].get_raw()
                text = raw["text"] if isinstance(raw, dict) else (raw or "")
                if _runs_text_list(f.result) != text:
                    f.set_display(text)
                    n += 1
            for el in root.iter(W("w:fldSimple")):
                m = re.match(r"^\s*REF\s+(\S+)", el.get(W("w:instr")) or "", re.I)
                target = self.formfields.get(m.group(1)) if m else None
                if not target or target[0].kind == "checkbox":
                    continue
                raw = target[0].get_raw()
                text = raw["text"] if isinstance(raw, dict) else (raw or "")
                if _runs_text(el) != text:
                    SimpleField(el).set_display(text)
                    n += 1
        return n

    # ---- Speichern (atomar)
    def save(self, expected_mtime: float | None = None) -> None:
        fd, tmp = tempfile.mkstemp(suffix=".docx", dir=str(self.path.parent), prefix=".am-tmp-")
        os.close(fd)
        try:
            self.doc.save(tmp)
            if expected_mtime is not None and self.path.exists() and self.path.stat().st_mtime != expected_mtime:
                raise RuntimeError("Die Datei wurde während der Aktualisierung verändert – nichts überschrieben.")
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def _docvar_field(name: str, display: str, rpr=None):
    """Erzeugt ein einfaches DOCVARIABLE-Feld (w:fldSimple)."""
    fs = etree.Element(W("w:fldSimple"))
    fs.set(W("w:instr"), f" DOCVARIABLE {name} \\* MERGEFORMAT ")
    fs.append(_new_run(display, rpr))
    return fs


def _standard_header_table(title: str):
    def rpr(bold=False):
        r = etree.Element(W("w:rPr"))
        if bold:
            etree.SubElement(r, W("w:b"))
        etree.SubElement(r, W("w:sz")).set(W("w:val"), "18")
        return r

    tbl = etree.Element(W("w:tbl"))
    tpr = etree.SubElement(tbl, W("w:tblPr"))
    etree.SubElement(tpr, W("w:tblW")).attrib.update({W("w:w"): "5000", W("w:type"): "pct"})
    borders = etree.SubElement(tpr, W("w:tblBorders"))
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        etree.SubElement(borders, W(f"w:{side}")).attrib.update(
            {W("w:val"): "single", W("w:sz"): "4", W("w:space"): "0", W("w:color"): "808080"})
    grid = etree.SubElement(tbl, W("w:tblGrid"))
    for w in ("2400", "7200"):
        etree.SubElement(grid, W("w:gridCol")).set(W("w:w"), w)

    def tc(tr, width, content, span=None):
        c = etree.SubElement(tr, W("w:tc"))
        pr = etree.SubElement(c, W("w:tcPr"))
        etree.SubElement(pr, W("w:tcW")).attrib.update({W("w:w"): width, W("w:type"): "dxa"})
        if span:
            etree.SubElement(pr, W("w:gridSpan")).set(W("w:val"), str(span))
        p = etree.SubElement(c, W("w:p"))
        ppr = etree.SubElement(p, W("w:pPr"))
        etree.SubElement(ppr, W("w:spacing")).attrib.update({W("w:before"): "20", W("w:after"): "20"})
        p.append(content)

    tr = etree.SubElement(tbl, W("w:tr"))
    tc(tr, "9600", _new_run(title, rpr(True)), span=2)
    tr = etree.SubElement(tbl, W("w:tr"))
    tc(tr, "2400", _new_run("Organisation", rpr(True)))
    tc(tr, "7200", _docvar_field("Organisation", "Leer", rpr()))
    tr = etree.SubElement(tbl, W("w:tr"))
    tc(tr, "2400", _new_run("Audits (ZA)", rpr(True)))
    tc(tr, "7200", _docvar_field("ZAListe", "Leer", rpr()))
    # Word verlangt nach einer Tabelle einen Absatz – der Kopfzeilenteil hat ihn bereits.
    return tbl


def _replace_span(p, runs, texts, start, end, key, label) -> int:
    pos = 0
    first = last = None
    for idx, t in enumerate(texts):
        a, b = pos, pos + len(t)
        if first is None and start < b:
            first = (idx, start - a)
        if end <= b:
            last = (idx, end - a)
            break
        pos = b
    if first is None or last is None:
        return 0
    fi, foff = first
    li, loff = last
    r_first, r_last = runs[fi], runs[li]
    rpr = r_first.find(W("w:rPr"))
    prefix = texts[fi][:foff]
    suffix = texts[li][loff:]
    sdt = _new_sdt(key, label, "", rpr)
    for r in runs[fi + 1:li]:
        p.remove(r)
    if li != fi:
        if suffix:
            _set_run_text(r_last, suffix)
        else:
            p.remove(r_last)
    elif suffix:
        tail = copy.deepcopy(r_first)
        _set_run_text(tail, suffix)
        r_first.addnext(tail)
    if prefix:
        _set_run_text(r_first, prefix)
        r_first.addnext(sdt)
    else:
        r_first.addprevious(sdt)
        p.remove(r_first)
    return 1


# ============================================================ Feldwerte lesen/schreiben

def _full_options(field: dict, ents: list[str]) -> list[str] | None:
    """Ordnet Listeneinträge einer (ggf. anderssprachigen) Vorlage den App-Optionen über die Position zu."""
    opts = list(field.get("optionen") or [])
    leer = list(field.get("leerwerte") or [])
    if opts and len(ents) == len(opts):
        return opts
    if opts and len(ents) == len(leer) + len(opts):
        return leer + opts
    return None


def _ff_read(field: dict, ff: ComplexField):
    """Formularfeldwert in App-Darstellung."""
    raw = ff.get_raw()
    t = field.get("typ", "text")
    if ff.kind == "checkbox":
        return bool(raw)
    if ff.kind == "dropdown":
        txt = raw["text"]
        opts = field.get("optionen") or []
        full = _full_options(field, ff.entries())
        if txt in opts or not opts:
            val = txt
        elif full and 0 <= raw["index"] < len(full):
            val = full[raw["index"]]  # Sprachvariante (z. B. englische Vorlage)
        else:
            val = txt
        if field.get("leerwerte") and val in field["leerwerte"]:
            return ""
        return val
    # Text
    text = raw or ""
    if t == "datum":
        d = parse_date(text)
        return d.isoformat() if d else text
    if field.get("leerwerte") and text in field["leerwerte"]:
        return ""
    return text


def _ff_write(field: dict, ff: ComplexField, value) -> str | None:
    """Schreibt einen App-Wert in ein Formularfeld. Gibt einen Hinweis zurück, falls nötig."""
    if ff.kind == "checkbox":
        ff.set_checked(bool(value))
        return None
    if ff.kind == "dropdown":
        ents = ff.entries()
        v = "" if value is None else str(value)
        full = _full_options(field, ents)
        if v in ents:
            ff.set_index(ents.index(v))
            return None
        if full and v in full:
            ff.set_index(full.index(v))
            return None
        if not v:
            ff.set_index(0)
            return None
        if len(ents) < 25:
            ff.set_index(ff.add_entry(v))
            return f"Auswahl '{v}' in Liste von {ff.name} ergänzt"
        return f"Wert '{v}' passt nicht in die Auswahlliste {ff.name}"
    # Text
    ttype, fmt, _ = ff.text_type()
    s = "" if value is None else str(value)
    if s and (ttype == "date" or field.get("typ") == "datum"):
        d = parse_date(s)
        if d:
            s = d.strftime(word_date_format_to_strftime(fmt)) if fmt else d.strftime("%d.%m.%Y")
    elif s and ttype == "number":
        n = parse_number(s)
        if n is not None:
            s = format_number(n, fmt)
    ff.set_text(s)
    return None


def read_values(wd: WordDoc, fields: dict[str, dict], derived: dict[str, str]) -> dict:
    """Liest alle bekannten Felder. Ergebnis: key -> {'wert', 'anker', 'abweichend'}."""
    out = {}
    names = set(fields) | set(derived)
    for key in names:
        fdef = fields.get(key) or fields.get(derived.get(key, ""), {}) or {}
        vals = []
        anchors = []
        if fdef.get("typ") == "optionsgruppe":
            cbs = fdef.get("checkboxen", {})
            selected = []
            present = False
            for opt, cbname in cbs.items():
                for ff in wd.formfields.get(cbname, []):
                    present = True
                    if ff.get_raw():
                        selected.append(opt)
            if present:
                out[key] = {"wert": selected[0] if len(selected) == 1 else ("" if not selected else " / ".join(selected)),
                            "anker": "Formular-Kontrollkästchen", "abweichend": len(selected) > 1}
            continue
        for ff in wd.formfields.get(key, []):
            vals.append(_ff_read(fdef, ff))
            anchors.append("Formularfeld")
        for sdt in wd.sdts.get(key, []):
            cb = _sdt_checkbox(sdt)
            vals.append(cb if cb is not None else _sdt_text(sdt))
            anchors.append("Inhaltssteuerelement")
        if vals:
            cvals = [canonical(fdef, v) for v in vals]
            out[key] = {"wert": vals[0], "anker": anchors[0], "abweichend": len(set(map(str, cvals))) > 1,
                        "anzahl": len(vals)}
    return out


def write_values(wd: WordDoc, fields: dict[str, dict], values: dict) -> tuple[int, list[str]]:
    """Schreibt Werte (key -> App-Wert) in alle passenden Anker. Rückgabe: (Anzahl, Hinweise)."""
    n = 0
    notes = []
    for key, value in values.items():
        fdef = fields.get(key, {})
        if fdef.get("typ") == "optionsgruppe":
            for opt, cbname in fdef.get("checkboxen", {}).items():
                for ff in wd.formfields.get(cbname, []):
                    ff.set_checked(value == opt)
                    n += 1
            continue
        for ff in wd.formfields.get(key, []):
            note = _ff_write(fdef, ff, value)
            if note:
                notes.append(note)
            n += 1
        for sdt in wd.sdts.get(key, []):
            if _sdt_checkbox(sdt) is not None:
                _set_sdt_checkbox(sdt, canonical({"typ": "checkbox"}, value) is True)
                n += 1
                continue
            text = value
            if fdef.get("typ") == "datum" and value:
                d = parse_date(str(value))
                text = d.strftime("%d.%m.%Y") if d else value
            _set_sdt_text(sdt, "" if text is None else str(text), fdef.get("label", key))
            n += 1
    return n, notes


def anchors_in(wd: WordDoc, fields: dict[str, dict], derived: dict[str, str]) -> set[str]:
    present = set()
    for key, fdef in fields.items():
        if fdef.get("typ") == "optionsgruppe":
            if any(wd.formfields.get(cb) for cb in fdef.get("checkboxen", {}).values()):
                present.add(key)
        elif key in wd.formfields or key in wd.sdts:
            present.add(key)
    for key in derived:
        if key in wd.formfields or key in wd.sdts:
            present.add(key)
    return present
