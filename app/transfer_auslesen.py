"""Transferunterlagen auslesen → Angaben der Checkliste A00F500 (Ben, 20.12.2026).

„Wenn ich die Unterlagen hochlade, dann sollen die Daten im A00F500 automatisch ausgefüllt werden. Konflikte sollen
angezeigt und bestätigt werden. Halte dich an die Fakten, erfinde nichts hinzu.“

- Text jeder Unterlage (PDF, Word, Excel, Text; PDF ohne Text und Bilder per Texterkennung).
- KI (Einsatzfall transfer_auslesen) liefert je Angabe Wert + wörtlichen Beleg aus dem Dokument. Jede Angabe wird
  gegen den Dokumenttext geprüft: steht der Beleg nicht im Text oder der Wert nicht im Beleg, wird sie verworfen.
- Ohne KI (oder zusätzlich) sichere lokale Muster: „gültig bis“, Normbezeichnungen, Geltungsbereich, Audittyp.
- Referenzen („Dokumente – Referenzen“) sind die Dateinamen der Unterlagen selbst.
Was übernommen wird und was als Konflikt zur Bestätigung angezeigt wird, entscheidet transfer.vorschlaege_anwenden.
"""
from __future__ import annotations

import io
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path

MAX_TEXT = 30000

# Angaben, die aus Unterlagen kommen dürfen (Schlüssel aus transfer.FELDER) und was die KI dafür suchen soll
FELDER_KI = {
    "firma": "Name der zertifizierten Organisation (wie im Zertifikat/Bericht)",
    "standards": "Zertifizierungsstandard(s) mit Ausgabe, z. B. „ISO/IEC 27001:2022“",
    "geltungsbereich": "Geltungsbereich (Scope) des Zertifikats, wörtlich",
    "iaf": "IAF-/EA-Scope bzw. EAC-Code(s), nur die Nummern",
    "ausschluesse": "„ja“, wenn Ausschlüsse ausdrücklich genannt sind; „nein“, nur wenn ausdrücklich steht, dass es keine gibt",
    "ausschluesse_text": "Die ausdrücklich genannten Ausschlüsse bzw. nicht anwendbaren Anforderungen",
    "ausgestellt_von": "Name der Zertifizierungsstelle, die das Zertifikat ausgestellt hat",
    "gueltig_bis": "Ablaufdatum des Zertifikats (gültig bis / valid until / expiry date)",
    "standorte": "Zertifizierte Standorte (Anschriften), je Standort eine Zeile",
    "rz_bericht": "Bezeichnung/Nummer des Berichts zum (Re-)Zertifizierungsaudit",
    "rz_datum": "Datum des (Re-)Zertifizierungsaudits (letzter Audittag, sonst Berichtsdatum)",
    "ue1_bericht": "Bezeichnung/Nummer des Berichts zum 1. Überwachungsaudit",
    "ue1_datum": "Datum des 1. Überwachungsaudits (letzter Audittag, sonst Berichtsdatum)",
    "ue2_bericht": "Bezeichnung/Nummer des Berichts zum 2. Überwachungsaudit",
    "ue2_datum": "Datum des 2. Überwachungsaudits (letzter Audittag, sonst Berichtsdatum)",
    "nk": "„ja“ nur, wenn ausdrücklich steht, dass alle (wesentlichen) Nichtkonformitäten geschlossen/wirksam behoben sind; "
          "„nein“ nur, wenn ausdrücklich offene Nichtkonformitäten genannt sind",
    "qm_dok": "Bezeichnung der Managementsystem-Dokumentation (z. B. Handbuch), wenn genannt",
    "qm_rev": "Revisionsstand/Version dieser Dokumentation, wenn genannt",
}
JN = {"ausschluesse", "nk"}
DATUM = {"gueltig_bis", "rz_datum", "ue1_datum", "ue2_datum"}
# Referenzfeld je Kategorie: der Dateiname der Unterlage ist der Beleg
REFERENZ = {"zertifikat": "zert_gueltig_ref", "nc": "nk_ref", "auditbericht": "frist_ref"}

PROMPT_STANDARD = (
    "Lies die Transferunterlage (z. B. Zertifikat, Auditbericht, Bericht zu Nichtkonformitäten) und entnimm daraus nur "
    "Angaben für die Checkliste zum Zertifikatstransfer, die wörtlich im Dokument stehen. Nichts schließen, nichts "
    "schätzen, nichts ergänzen, keine Angaben aus anderen Quellen. Steht eine Angabe nicht eindeutig im Dokument, lass "
    "sie weg. Zu jeder Angabe gehört ein kurzes wörtliches Zitat aus dem Dokument (beleg), das den Wert enthält.")

_MONATE = {"januar": 1, "jan": 1, "january": 1, "februar": 2, "feb": 2, "february": 2, "märz": 3, "maerz": 3, "mär": 3,
           "mar": 3, "march": 3, "april": 4, "apr": 4, "mai": 5, "may": 5, "juni": 6, "jun": 6, "june": 6, "juli": 7,
           "jul": 7, "july": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "oktober": 10, "okt": 10,
           "oct": 10, "october": 10, "november": 11, "nov": 11, "dezember": 12, "dez": 12, "dec": 12, "december": 12}
_DATUM_RE = re.compile(
    r"\b(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{4}|\d{2})\b"
    r"|\b(\d{4})-(\d{1,2})-(\d{1,2})\b"
    r"|\b(\d{1,2})\.?\s+([A-Za-zäÄ]{3,9})\.?\s+(\d{4})\b"
    r"|\b([A-Za-zäÄ]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})\b")


# ------------------------------------------------------------------ Text der Unterlage

def text_von(name: str, roh: bytes) -> str:
    ext = Path(name).suffix.lower()
    t = ""
    try:
        if ext == ".pdf":
            import pdfplumber
            with pdfplumber.open(io.BytesIO(roh)) as pdf:
                t = "\n".join((s.extract_text() or "") for s in pdf.pages[:40])
            if len(re.sub(r"\s", "", t)) < 40:
                t = _ocr(roh)
        elif ext in (".docx", ".docm", ".dotx"):
            from docx import Document
            d = Document(io.BytesIO(roh))
            teile = [p.text for p in d.paragraphs]
            for tab in d.tables:
                for r in tab.rows:
                    zellen = []
                    for c in r.cells:
                        if c.text not in zellen:
                            zellen.append(c.text)
                    teile.append(" | ".join(zellen))
            t = "\n".join(teile)
        elif ext in (".xlsx", ".xlsm"):
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(roh), read_only=True, data_only=True)
            teile = []
            for ws in wb.worksheets[:5]:
                for row in ws.iter_rows(values_only=True, max_row=400):
                    z = [str(v) for v in row if v not in (None, "")]
                    if z:
                        teile.append(" | ".join(z))
            t = "\n".join(teile)
        elif ext in (".txt", ".md", ".csv"):
            t = roh.decode("utf-8", errors="replace")
        elif ext in (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".heic"):
            from .screenshots import _als_pdf
            t = _ocr(_als_pdf(roh))
    except Exception as e:
        print(f"Transferunterlage {name} lesen: {e}")
    return t[:MAX_TEXT]


def _ocr(roh: bytes) -> str:
    try:
        from . import ocr
        return ocr.text(ocr.erkennen(roh))
    except Exception as e:
        print(f"Texterkennung: {e}")
        return ""


# ------------------------------------------------------------------ Prüfen gegen den Dokumenttext

def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", str(s or "")).lower()
    s = s.replace("„", '"').replace("“", '"').replace("”", '"').replace("‚", "'").replace("‘", "'").replace("’", "'")
    s = re.sub(r"[‐-―−]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


def daten_in(text: str) -> list[str]:
    """Alle Datumsangaben im Text als JJJJ-MM-TT."""
    out = []
    for m in _DATUM_RE.finditer(str(text or "")):
        g = m.groups()
        try:
            if g[0]:
                j = int(g[2]) + (2000 if len(g[2]) == 2 else 0)
                d = date(j, int(g[1]), int(g[0]))
            elif g[3]:
                d = date(int(g[3]), int(g[4]), int(g[5]))
            elif g[6]:
                mo = _MONATE.get(g[7].lower().rstrip("."))
                if not mo:
                    continue
                d = date(int(g[8]), mo, int(g[6]))
            else:
                mo = _MONATE.get(g[9].lower().rstrip("."))
                if not mo:
                    continue
                d = date(int(g[11]), mo, int(g[10]))
        except ValueError:
            continue
        if 1990 <= d.year <= 2100:
            out.append(d.isoformat())
    return out


def _datum(v: str) -> str:
    v = str(v or "").strip()
    try:
        return datetime.strptime(v, "%Y-%m-%d").date().isoformat()
    except ValueError:
        d = daten_in(v)
        return d[0] if d else ""


def belegt(feld: str, wert, beleg: str, text: str) -> bool:
    """Steht der Beleg (sinngleich bis auf Leerraum/Anführungszeichen) im Dokument, und steckt der Wert im Beleg?"""
    nt, nb = _norm(text), _norm(beleg)
    if len(nb) < 4 or nb not in nt:
        return False
    if feld in DATUM:
        return _datum(wert) in daten_in(beleg)
    if feld in JN:
        return wert in ("ja", "nein")
    nw = _norm(wert)
    if not nw:
        return False
    if nw in nb or nw in nt:
        return True
    # mehrzeilige Angaben (Standorte, Geltungsbereich): jedes Wort muss im Dokument stehen
    woerter = [w for w in re.findall(r"[\wäöüß./:-]+", nw) if len(w) > 2]
    return bool(woerter) and all(w in nt for w in woerter)


# ------------------------------------------------------------------ lokale Muster (ohne KI, sicher)

_STANDARD_RE = re.compile(r"\b(?:DIN\s+)?(?:EN\s+)?ISO(?:/IEC)?\s*\d{4,5}(?:-\d+)?(?::\s?\d{4})?\b", re.I)


def lokal(kategorie: str, name: str, text: str) -> list[dict]:
    out = []

    def add(feld, wert, beleg):
        if wert and belegt(feld, wert, beleg, text):
            out.append({"feld": feld, "wert": wert, "beleg": beleg.strip(), "art": "lokal"})

    if kategorie == "zertifikat":
        m = re.search(r"(?:gültig\s+bis|gueltig\s+bis|valid\s+until|expiry\s+date|ablaufdatum)[^\n\d]{0,25}"
                      r"([^\n]{6,25})", text, re.I)
        if m:
            d = daten_in(m.group(1))
            if d:
                add("gueltig_bis", d[0], m.group(0))
        normen = []
        for s in _STANDARD_RE.findall(text):
            s = re.sub(r"\s+", " ", s.strip())
            if s.upper() not in [n.upper() for n in normen]:
                normen.append(s)
        if normen:
            out.append({"feld": "standards", "wert": ", ".join(normen), "beleg": "; ".join(normen), "art": "lokal"})
        m = re.search(r"(?:Geltungsbereich|Scope(?: of certification)?)\s*:?\s*\n?(.{10,600}?)(?:\n\s*\n|\n(?=[A-ZÄÖÜ][\wäöü ]{2,30}:)|$)",
                      text, re.I | re.S)
        if m:
            add("geltungsbereich", re.sub(r"\s*\n\s*", " ", m.group(1)).strip(), m.group(1))
    if kategorie == "auditbericht":
        typ = audittyp(f"{name}\n{text[:3000]}")
        if typ:
            d = re.search(r"(?:Auditdatum|Audit\s*date|Datum des Audits|Audittag\w*|Zeitraum|Berichtsdatum|Datum)[^\n\d]{0,30}"
                          r"([^\n]{6,60})", text[:6000], re.I)
            if d:
                tage = daten_in(d.group(1))
                if tage:
                    add(f"{typ}_datum", max(tage), d.group(0))
    return out


def audittyp(s: str) -> str:
    s = s.lower()
    if re.search(r"überwachungsaudit\s*(?:2|ii)\b|2\.\s*überwachung|\büa\s*2\b|surveillance\s+audit\s*(?:2|ii)\b|2nd\s+surveillance|\bsa2\b", s):
        return "ue2"
    if re.search(r"überwachungsaudit\s*(?:1|i)\b|1\.\s*überwachung|\büa\s*1\b|surveillance\s+audit\s*(?:1|i)\b|1st\s+surveillance|\bsa1\b", s):
        return "ue1"
    if re.search(r"re-?zertifizierung|wiederholungsaudit|erstzertifizierung|zertifizierungsaudit|recertification|re-certification"
                 r"|initial\s+certification|certification\s+audit|stufe\s*2|stage\s*2", s):
        return "rz"
    return ""


# ------------------------------------------------------------------ KI

def _schema() -> dict:
    from . import ki
    return ki._obj({"angaben": {"type": "array", "items": ki._obj({"feld": {"type": "string", "enum": list(FELDER_KI)},
                                                                    "wert": ki._S, "beleg": ki._S})}})


def mit_ki(kategorie: str, name: str, text: str, kategorien: dict) -> tuple[list[dict], str]:
    """(Angaben, Hinweis). Angaben ohne Beleg im Dokument werden verworfen."""
    from . import ki
    if ki.wahl("transfer_auslesen") == "aus":
        return [], ""
    felder = "\n".join(f"- {k}: {v}" for k, v in FELDER_KI.items())
    anweisung = ki.prompt("transfer_auslesen") or PROMPT_STANDARD
    prompt = (f"{anweisung}\n\nDOKUMENTART: {kategorien.get(kategorie, kategorie)}\nDATEINAME: {name}\n\n"
              f"MÖGLICHE ANGABEN (feld: Bedeutung):\n{felder}\n\n"
              "Daten immer als JJJJ-MM-TT, Ja/Nein-Felder als „ja“ oder „nein“. Mehrere Standorte im Feld standorte je "
              "Zeile. Nur Angaben, die du belegen kannst; lieber weglassen als raten.\n\n"
              f"DOKUMENT:\n{text}\n\n"
              'JSON-Format: {"angaben": [{"feld": "gueltig_bis", "wert": "2027-05-31", "beleg": "gültig bis 31.05.2027"}]}')
    try:
        r = ki.frage(ki.system(), prompt, "transfer_auslesen", _schema())
    except Exception as e:
        return [], f"KI-Auswertung von {name} nicht möglich ({e}) – nur sichere Muster übernommen."
    out, verworfen = [], 0
    for x in (r or {}).get("angaben") or []:
        feld, wert, beleg = str(x.get("feld") or ""), str(x.get("wert") or "").strip(), str(x.get("beleg") or "")
        if feld not in FELDER_KI or not wert:
            continue
        if feld in DATUM:
            wert = _datum(wert)
        if feld in JN:
            wert = wert.lower()
        if belegt(feld, wert, beleg, text):
            out.append({"feld": feld, "wert": wert, "beleg": beleg.strip(), "art": "ki"})
        else:
            verworfen += 1
    hinweis = f"{verworfen} Angabe(n) aus {name} verworfen, weil sie nicht wörtlich im Dokument stehen." if verworfen else ""
    return out, hinweis


def auslesen(kategorie: str, name: str, roh: bytes, kategorien: dict) -> dict:
    """Angaben einer Unterlage: {"angaben": [{feld, wert, beleg, art}], "hinweise": [...]} (je Feld höchstens eine)."""
    hinweise = []
    ref = REFERENZ.get(kategorie)
    angaben = [{"feld": ref, "wert": Path(name).stem, "beleg": name, "art": "referenz"}] if ref else []
    if kategorie in ("beauftragung", "kalkulation", "abrechnung", "a00f500"):
        return {"angaben": angaben, "hinweise": hinweise}
    text = text_von(name, roh)
    if len(re.sub(r"\s", "", text)) < 40:
        hinweise.append(f"{name}: kein lesbarer Text – bitte Angaben von Hand eintragen.")
        return {"angaben": angaben, "hinweise": hinweise}
    ki_angaben, h = mit_ki(kategorie, name, text, kategorien)
    if h:
        hinweise.append(h)
    gesehen = set()
    for x in ki_angaben + lokal(kategorie, name, text):   # KI zuerst, lokale Muster ergänzen fehlende Felder
        if x["feld"] in gesehen:
            continue
        gesehen.add(x["feld"])
        angaben.append(x)
    # Bericht ohne eigene Nummer: der Dateiname bezeichnet den Bericht
    if kategorie == "auditbericht":
        for typ in ("rz", "ue1", "ue2"):
            if f"{typ}_datum" in gesehen and f"{typ}_bericht" not in gesehen:
                angaben.append({"feld": f"{typ}_bericht", "wert": Path(name).stem, "beleg": name, "art": "referenz"})
    return {"angaben": angaben, "hinweise": hinweise}
