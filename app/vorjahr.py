"""Arbeitsblatt „Vorjahresfeststellungen“ (Wunsch Ben, 14.12.2026).

Ben legt den Auditbericht des vorangegangenen Audits und die NC-Dokumente (Nichtkonformitätsberichte A00F241)
als PDF ab. Die App liest daraus drei Listen: Verbesserungspotenziale (VP), Anmerkungen (inkl. Hinweise) und
Nichtkonformitäten. VP und Anmerkungen werden abgehakt, wenn sie besprochen sind. Je NC füllt Ben Abschnitt 3
(Verifizierung der Umsetzung) aus; die App schreibt die Angaben und seine Unterschrift in eine Kopie des
NC-PDFs („… – verifiziert.pdf“) im Ordner „Nichtkonformitäten aus vorangegangenem Audit“ des Auditordners.
Das Original bleibt unverändert. Alles lokal (pdfplumber zum Lesen, pypdf zum Schreiben).
"""
from __future__ import annotations

import base64
import io
import re
import shutil
import uuid
import zlib
from datetime import date, datetime
from pathlib import Path

from . import audits, config, db, eigennotizen, fortschritt, ki, ocr, planung, wordsync

ORDNER = "Nichtkonformitäten aus vorangegangenem Audit"
ARTEN_VERIF = ["Nachaudit vor Ort", "Bewertung eingereichter Nachweise/Unterlagen", "Im folgenden regulären Audit (nur für NC B)"]
TYPEN = {"VP": "Verbesserungspotenzial", "Anm": "Anmerkung", "NC": "Nichtkonformität"}


# ------------------------------------------------------------------ Hilfen

def _items(audit_id, kind):
    return planung._items(audit_id, kind)


def _datenordner(audit_id: str) -> Path:
    p = eigennotizen.ordner(audit_id) / "vorjahr"
    p.mkdir(exist_ok=True)
    return p


def _auditordner(audit_id: str) -> Path:
    a = audits.get_audit(audit_id)
    if not a.get("folder"):
        raise audits.Fehler("Bitte zuerst den Auditordner anlegen.", 409)
    return Path(a["folder"])


def _nc_ordner(audit_id: str) -> Path:
    p = _auditordner(audit_id) / ORDNER
    p.mkdir(exist_ok=True)
    return p


def _frei(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        q = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not q.exists():
            return q
        i += 1


def _ws(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip()


# ------------------------------------------------------------------ Unterschrift

def _unterschrift_pfad() -> Path:
    return config.data_dir() / "unterschrift.png"


def unterschrift_speichern(daten_b64: str) -> dict:
    """Bild (PNG/JPG) speichern: Weiß wird transparent, auf den Strich zugeschnitten."""
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(base64.b64decode(daten_b64 or ""))).convert("RGBA")
    except Exception:
        raise audits.Fehler("Das Bild konnte nicht gelesen werden (PNG oder JPG).")
    px = im.load()
    for y in range(im.height):
        for x in range(im.width):
            r, g, b, a = px[x, y]
            hell = (r + g + b) / 3
            if hell > 235:
                px[x, y] = (255, 255, 255, 0)
            elif hell > 160:
                px[x, y] = (r, g, b, int(a * (235 - hell) / 75))
    box = im.getbbox()
    if box:
        im = im.crop(box)
    if im.width > 900:
        im = im.resize((900, max(1, round(im.height * 900 / im.width))))
    p = _unterschrift_pfad()
    p.parent.mkdir(parents=True, exist_ok=True)
    im.save(p, "PNG")
    return unterschrift_status()


def unterschrift_status() -> dict:
    p = _unterschrift_pfad()
    if not p.is_file():
        return {"vorhanden": False}
    return {"vorhanden": True, "bild": "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()}


def unterschrift_loeschen() -> dict:
    p = _unterschrift_pfad()
    if p.is_file():
        p.unlink()
    return {"vorhanden": False}


# ------------------------------------------------------------------ PDFs lesen

def _pdf_text(roh: bytes) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages)


_NC_MARKE = r"Nichtkonformit\w*bericht\s*Nr|Abschnitt\s*1\s*:?\s*Festgestellte\s+Nichtkonformit|Management\s+einer\s+Nichtkonformit"
_BERICHT_MARKE = r"Verbesserungspotenzial\)?\s*Bereich|Positive\s+Aspekte|Anmerkungen\s+zum\s+n.chsten\s+Audit|Ergebnis\s+des\s+Audits|Auditbericht"


def ist_nc_dokument(text: str, name: str = "") -> bool:
    """NC-Formular (A00F241) oder Auditbericht? Entscheidend ist, was zuerst kommt: ein NC-Formular nennt den
    Auditbericht höchstens im Text, ein Auditbericht beginnt nie mit dem NC-Kopf."""
    t = text or ""
    nc = re.search(_NC_MARKE, t[:6000], re.I)
    be = re.search(_BERICHT_MARKE, t[:6000], re.I)
    if nc and (not be or nc.start() < be.start()):
        return True
    if nc and be and re.search(r"(^|[^a-z])nc\s*\d", Path(name).stem, re.I) and not re.search(r"Verbesserungspotenzial\)?\s*Bereich", t, re.I):
        return True
    return False


def _zwischen(text: str, start: str, ende: str) -> str:
    m = re.search(r"(?:" + start + r")(.*?)(?:" + ende + r")", text, re.S | re.I)
    return m.group(1).strip() if m else ""


def _wert(t: str) -> str:
    t = _ws(t)
    return "" if re.fullmatch(r"[\s:;.,/–-]*", t) else t


def nc_lesen(text: str) -> dict:
    """Abschnitt 1 eines NC-Berichts (A00F241) aus dem PDF-Text."""
    t = text or ""
    nr = re.search(r"Nichtkonformit\w*bericht\s*Nr\.?\s*:?\s*(\d+)\s*(?:von\s*(\d+))?", t, re.I)
    einst = re.search(r"Einstufung der Nichtkonformit\w*\s*:?\s*NC\s*([AB])\b", t, re.I) or re.search(r"\bNC\s*([AB])\s*\(", t)
    block = _zwischen(t, r"Sachverhalt\s*:?\s*Was wurde festgestellt\??", r"Normative Anforderungen")
    sach, bereich = block, ""
    m = re.search(r"Bereich\s*/\s*Ort\s*/\s*Prozess\s*:?", block, re.I)
    if m:
        vor, nach = block[:m.start()].strip(), block[m.end():].strip()
        erste, _, rest = nach.partition("\n")
        bereich = erste.strip()
        sach = "\n".join(x for x in (vor, rest.strip()) if x)
    anf = _zwischen(t, r"Normative Anforderungen\s*:?\s*Welche Anforderungen.*?werden\?", r"Standard\s*\(s\)|Objektive Nachweise")
    norm = _zwischen(t, r"Standard\s*\(s\)\s*und\s*Normenkapitel[^:]*:", r"Objektive Nachweise")
    nachweis = _zwischen(t, r"Objektive Nachweise\s*:?\s*Wie ist die Nichtkonformit\w* festgestellt worden\??", r"Ergänzungen|Hinweise für den Kunden")
    frist = re.search(r"Spätestens bis(?: zum)?\s*:?\s*(\d{1,2}\.\d{1,2}\.\d{2,4})", t)
    fest = re.search(r"Festgestellt von\s*:?\s*(.*?)\s*am\s*:?\s*(\d{1,2}\.\d{1,2}\.\d{2,4}|\d{4}-\d{2}-\d{2})?\s*$", t, re.M)
    return {"nr": nr.group(1) if nr else "", "von": (nr.group(2) or "") if nr else "",
            "einstufung": f"NC {einst.group(1).upper()}" if einst else "", "sachverhalt": _wert(sach)[:3000], "bereich": _wert(bereich)[:300],
            "anforderungen": _wert(anf)[:1500], "norm": _wert(norm)[:500], "nachweis": _wert(nachweis)[:1500],
            "frist": frist.group(1) if frist else "", "auditor": _wert(fest.group(1)) if fest else "",
            "datum": (fest.group(2) or "") if fest else ""}


_KOEPFE = [("VP", re.compile(r"\bVP\b|Verbesserungspotenzial", re.I)), ("PA", re.compile(r"\bPA\b|Positive Aspekte|Good Practice", re.I)),
           ("Anm", re.compile(r"\bAnm\b|Anmerkung|Hinweis", re.I)), ("IS", re.compile(r"Identifizierte Schwachstelle|\bIS\b")),
           ("NC", re.compile(r"Nichtkonformit|\bNC\b", re.I))]


def _kopf_typ(zellen: list[str]) -> str:
    """Kopfzeile einer Feststellungstabelle („Nr. | VP (Verbesserungspotenzial) | Bereich / Prozess | Norm: Forderung“)."""
    z = [_ws(x) for x in zellen if _ws(x)]
    if len(z) < 2 or not re.fullmatch(r"(?i)nr\.?|lfd\.?\s*nr\.?|nummer", z[0]):
        return ""
    for typ, rx in _KOEPFE:
        if rx.search(z[1]):
            return typ
    return ""


def bericht_lesen(roh: bytes) -> dict:
    """Feststellungstabellen des Auditberichts (PDF). Fortsetzungen über Seitenumbrüche werden erkannt."""
    import pdfplumber
    punkte, aktuell, spalten = [], "", 0
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        for p in pdf.pages:
            tabs = p.extract_tables() or []
            for k, tab in enumerate(tabs):
                if not tab:
                    continue
                kopf = _kopf_typ([c or "" for c in tab[0]])
                if kopf:
                    aktuell, spalten, zeilen = kopf, len(tab[0]), tab[1:]
                elif aktuell and k == 0 and len(tab[0]) == spalten:   # Fortsetzung oben auf der nächsten Seite
                    zeilen = tab
                else:
                    aktuell = ""
                    continue
                for z in zeilen:
                    z = [_ws(c) for c in z]
                    if _kopf_typ(z):   # nächste Tabelle direkt anschließend (pdfplumber fasst sie zusammen)
                        aktuell = _kopf_typ(z)
                        continue
                    text = z[1] if len(z) > 1 else ""
                    if not text or re.fullmatch(r"(?i)[-–]+|keine?|n\.?\s*a\.?|entfällt", text):
                        continue
                    punkte.append({"typ": aktuell, "nr": z[0], "text": text, "bereich": z[2] if len(z) > 2 else "",
                                   "norm": z[3] if len(z) > 3 else ""})
            if tabs and not _kopf_typ([c or "" for c in (tabs[-1] or [[]])[0]]) and aktuell and len(tabs[-1][0]) != spalten:
                aktuell = ""
    if not punkte:   # Bericht ohne Tabellenlinien: Textabschnitte zwischen den Kopfzeilen
        punkte = _bericht_text(_pdf_text(roh))
    return {"punkte": punkte}


def _bericht_text(text: str) -> list[dict]:
    out, aktuell = [], ""
    for z in (text or "").splitlines():
        zz = _ws(z)
        m = re.match(r"(?i)^nr\.?\s+(.*)$", zz)
        if m:
            aktuell = next((t for t, rx in _KOEPFE if rx.search(m.group(1))), "")
            continue
        if not aktuell:
            continue
        if re.match(r"(?i)^(anmerkungen zum nächsten audit|abschnitt|\d+\.\s+[A-ZÄÖÜ])", zz):
            aktuell = ""
            continue
        m = re.match(r"^(\d{1,2})[.)]?\s+(.{8,})$", zz)
        if m:
            out.append({"typ": aktuell, "nr": m.group(1), "text": m.group(2), "bereich": "", "norm": ""})
        elif out and out[-1]["typ"] == aktuell and zz and not re.match(r"(?i)^(seite|page)\b", zz):
            out[-1]["text"] += " " + zz
    return out


# ------------------------------------------------------------------ Ablage und Auswertung

def ablegen(audit_id: str, dateien: list[dict]) -> dict:
    neu, abgelehnt = [], []
    for f in dateien:
        name = Path(str(f.get("name") or "dokument.pdf")).name
        if Path(name).suffix.lower() != ".pdf":
            abgelehnt.append(name)
            continue
        roh = base64.b64decode(f.get("daten") or "")
        try:
            text = _pdf_text(roh)
        except Exception as e:
            raise audits.Fehler(f"„{name}“ ist kein lesbares PDF ({e}).")
        arm = _textarm(text, roh)
        if arm:   # Scan bzw. Schrift als Kurven: Texterkennung erst beim Auswerten (Hintergrund); Typ vorerst nach Dateiname
            art = "nc" if re.search(r"(^|[^a-z])nc\s*\d|nichtkonformit|nk\s*\d", Path(name).stem, re.I) else "bericht"
        else:
            art = "nc" if ist_nc_dokument(text, name) else "bericht"
        d = {"art": art, "name": name, "abgelegt": db.now(), "text": text[:200000]}
        if arm:
            d["ocr_noetig"] = True
        if art == "nc":
            ziel = _frei(_nc_ordner(audit_id) / name)
            with open(ziel, "xb") as fh:
                fh.write(roh)
            d["ablage"] = ziel.relative_to(_auditordner(audit_id)).as_posix()
        else:
            ziel = _datenordner(audit_id) / f"{uuid.uuid4().hex}.pdf"
            with open(ziel, "xb") as fh:
                fh.write(roh)
            d["datei"] = f"vorjahr/{ziel.name}"
        neu.append(eigennotizen._neu(audit_id, "vj_datei", d))
    return {"neu": neu, "abgelehnt": abgelehnt}


def _seiten(roh: bytes) -> int:
    from pypdf import PdfReader
    try:
        return len(PdfReader(io.BytesIO(roh)).pages)
    except Exception:
        return 1


def _textarm(text: str, roh: bytes) -> bool:
    return len(re.sub(r"\s", "", text or "")) < 80 * _seiten(roh)


def _roh(audit_id: str, d: dict) -> bytes:
    if d.get("ablage"):
        return (_auditordner(audit_id) / d["ablage"]).read_bytes()
    return (eigennotizen.ordner(audit_id) / d["datei"]).read_bytes()


def auswerten(audit_id: str, iid: int) -> dict:
    d = eigennotizen._eintrag(audit_id, iid, "vj_datei")
    fortschritt.melden(f"{d['name']} wird gelesen …")
    roh = _roh(audit_id, d)
    if d.get("ocr_noetig") or _textarm(d.get("text") or "", roh):
        fortschritt.melden(f"{d['name']}: kein lesbarer Text – Texterkennung läuft …")
        try:
            text = ocr.text(ocr.erkennen(roh))
        except ocr.OcrFehler as e:
            d["fehler"] = str(e)
            eigennotizen._speichern(audit_id, iid, {k: v for k, v in d.items() if not k.startswith("_")})
            raise audits.Fehler(str(e))
        d["text"], d["ocr"] = text[:200000], True
        d.pop("ocr_noetig", None)
        d.pop("fehler", None)
        eigennotizen._speichern(audit_id, iid, {k: v for k, v in d.items() if not k.startswith("_")})
        art = "nc" if ist_nc_dokument(text, d["name"]) else "bericht"
        if art != d.get("art") and not d.get("art_manuell"):
            art_aendern(audit_id, iid, art, manuell=False)
        d = eigennotizen._eintrag(audit_id, iid, "vj_datei")
        fortschritt.melden(f"{d['name']} wird ausgewertet …")
    alt = {(_ws(p.get("typ")), _ws(p.get("text"))): p for p in _items(audit_id, "vj_punkt")}
    with db.tx() as con:
        for p in _items(audit_id, "vj_punkt"):
            if str(p.get("quelle")) == str(iid):
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (p["_id"], audit_id))
    if d["art"] == "nc":
        nc = nc_lesen(d.get("text") or _pdf_text(roh))
        vorher = next((x for x in _items(audit_id, "vj_punkt") if x.get("typ") == "NC" and str(x.get("quelle")) == str(iid)), None)
        eintrag = {"typ": "NC", "quelle": iid, "quelle_name": d["name"], "nr": nc["nr"], "text": nc["sachverhalt"],
                   "bereich": nc["bereich"], "norm": nc["norm"], "nc": nc,
                   "abschnitt3": (alt.get(("NC", _ws(nc["sachverhalt"]))) or {}).get("abschnitt3") or {}}
        _ = vorher
        eigennotizen._neu(audit_id, "vj_punkt", eintrag)
        n = 1
    else:
        r = bericht_lesen(roh)
        punkte = [p for p in r["punkte"] if p["typ"] in ("VP", "Anm", "NC", "IS")]
        if not punkte and ki.status("vorjahr_auswerten")["bereit"]:
            fortschritt.melden("Keine Tabellen erkannt – die KI liest den Bericht …")
            punkte = _ki_punkte(d.get("text") or _pdf_text(roh))
        n = 0
        for p in punkte:
            typ = {"IS": "VP"}.get(p["typ"], p["typ"])   # identifizierte Schwachstelle wie VP behandeln
            frueher = alt.get((typ, _ws(p["text"]))) or {}
            eigennotizen._neu(audit_id, "vj_punkt", {"typ": typ, "quelle": iid, "quelle_name": d["name"], "nr": p.get("nr", ""),
                                                      "text": p["text"], "bereich": p.get("bereich", ""), "norm": p.get("norm", ""),
                                                      "besprochen": bool(frueher.get("besprochen")), "besprochen_am": frueher.get("besprochen_am", ""),
                                                      "notiz": frueher.get("notiz", ""), "nur_bericht": typ == "NC"})
            n += 1
    d = eigennotizen._eintrag(audit_id, iid, "vj_datei")
    d["ausgewertet"] = db.now()
    d["anzahl"] = n
    eigennotizen._speichern(audit_id, iid, {k: v for k, v in d.items() if not k.startswith("_")})
    return {"ok": True, "art": d["art"], "punkte": n}


SCHEMA_VJ = {"type": "object", "additionalProperties": False, "required": ["punkte"], "properties": {"punkte": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["typ", "nr", "text", "bereich", "norm"],
    "properties": {"typ": {"type": "string"}, "nr": {"type": "string"}, "text": {"type": "string"}, "bereich": {"type": "string"},
                   "norm": {"type": "string"}}}}}}


def _ki_punkte(text: str) -> list[dict]:
    p = ((ki.prompt("vorjahr_auswerten") or "Liste alle Feststellungen des Auditberichts auf.") + "\n"
         "Feld typ: „VP“ (Verbesserungspotenzial), „Anm“ (Anmerkung/Hinweis), „NC“ (Nichtkonformität), „PA“ (positiver Aspekt). "
         "Feld text: Wortlaut aus dem Bericht, nicht umformulieren.\n"
         'JSON-Format: {"punkte": [{"typ": "VP", "nr": "1", "text": "...", "bereich": "...", "norm": "..."}]}\n\n'
         f"AUDITBERICHT:\n{text[:60000]}")
    try:
        r = ki.frage(ki.system(), p, "vorjahr_auswerten", SCHEMA_VJ)
    except ki.KiFehler as e:
        raise audits.Fehler(f"KI: {e}")
    return [x for x in r.get("punkte") or [] if isinstance(x, dict) and str(x.get("text") or "").strip()]


def datei_loeschen(audit_id: str, iid: int) -> dict:
    d = eigennotizen._eintrag(audit_id, iid, "vj_datei")
    with db.tx() as con:
        for p in _items(audit_id, "vj_punkt"):
            if str(p.get("quelle")) == str(iid):
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (p["_id"], audit_id))
        con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (iid, audit_id))
        db.log(con, audit_id, "Vorjahresfeststellungen: Datei aus der Liste entfernt", d.get("name", ""))
    # Dateien bleiben liegen (NC-PDF im Auditordner, Bericht im Datenordner) – nichts still löschen
    return {"ok": True, "hinweis": f"Die Datei bleibt im Ordner „{ORDNER}“ erhalten." if d.get("ablage") else ""}


def art_aendern(audit_id: str, iid: int, art: str, manuell: bool = True) -> dict:
    """Typ einer Datei von Hand umstellen (NC-Dokument ⇄ Auditbericht). Nichts wird gelöscht: die Datei wird an den
    neuen Ort kopiert (NC → Auditordner/„Nichtkonformitäten …“), die bisherige Ablage bleibt liegen."""
    if art not in ("nc", "bericht"):
        raise audits.Fehler("Unbekannter Typ.")
    d = eigennotizen._eintrag(audit_id, iid, "vj_datei")
    if d.get("art") == art:
        return {"ok": True, "art": art}
    roh = _roh(audit_id, d)
    if art == "nc":
        ziel = _frei(_nc_ordner(audit_id) / d["name"])
        with open(ziel, "xb") as fh:
            fh.write(roh)
        d["ablage"] = ziel.relative_to(_auditordner(audit_id)).as_posix()
        d.pop("datei", None)
    else:
        ziel = _datenordner(audit_id) / f"{uuid.uuid4().hex}.pdf"
        with open(ziel, "xb") as fh:
            fh.write(roh)
        d["datei"] = f"vorjahr/{ziel.name}"
        d.pop("ablage", None)
    d["art"], d["art_manuell"] = art, manuell or bool(d.get("art_manuell"))
    for k in ("ausgewertet", "anzahl", "fehler"):
        d.pop(k, None)
    with db.tx() as con:
        for p in _items(audit_id, "vj_punkt"):
            if str(p.get("quelle")) == str(iid):
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (p["_id"], audit_id))
    eigennotizen._speichern(audit_id, iid, {k: v for k, v in d.items() if not k.startswith("_")})
    return {"ok": True, "art": art}


# ------------------------------------------------------------------ Übersicht, Haken, Abschnitt 3

def _standard3(audit_id: str, p: dict) -> dict:
    sd = audits.get_audit(audit_id)["stammdaten"]
    nc = p.get("nc") or {}
    heute = date.today().isoformat()
    von = str(sd.get("Von") or "")
    return {"art": ARTEN_VERIF[2] if nc.get("einstufung") == "NC B" else ARTEN_VERIF[1],
            "datum_verif": von if von and von <= heute else heute, "konsens": "ja", "ergebnis": "verifiziert",
            "kommentar": "", "schlussdatum": heute, "auditleiter": str(sd.get("Auditleiter") or ""), "unterschrift": True}


def uebersicht(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    punkte = _items(audit_id, "vj_punkt")
    for p in punkte:
        if p.get("typ") == "NC":
            p["abschnitt3"] = {**_standard3(audit_id, p), **(p.get("abschnitt3") or {})}
    dateien = [{k: v for k, v in d.items() if k != "text"} for d in _items(audit_id, "vj_datei")]
    return {"dateien": dateien, "punkte": punkte, "arten": ARTEN_VERIF, "ordner": ORDNER, "angelegt": bool(a.get("folder")),
            "unterschrift": unterschrift_status()["vorhanden"]}


def punkt_aendern(audit_id: str, iid: int, daten: dict) -> dict:
    p = eigennotizen._eintrag(audit_id, iid, "vj_punkt")
    if "besprochen" in daten:
        p["besprochen"] = bool(daten["besprochen"])
        p["besprochen_am"] = db.now() if p["besprochen"] else ""
    if "notiz" in daten:
        p["notiz"] = str(daten["notiz"] or "")
    if isinstance(daten.get("abschnitt3"), dict):
        erlaubt = {"art", "datum_verif", "konsens", "ergebnis", "kommentar", "schlussdatum", "auditleiter", "unterschrift"}
        p["abschnitt3"] = {**(p.get("abschnitt3") or {}), **{k: v for k, v in daten["abschnitt3"].items() if k in erlaubt}}
    eigennotizen._speichern(audit_id, iid, {k: v for k, v in p.items() if not k.startswith("_")})
    return {"ok": True}


def _de(iso: str) -> str:
    x = wordsync.parse_date(str(iso or ""))
    return x.strftime("%d.%m.%Y") if x else str(iso or "")


def nc_uebernehmen(audit_id: str, iid: int, daten: dict | None = None) -> dict:
    """Abschnitt 3 (und Unterschrift) in eine Kopie des NC-PDFs schreiben: „<Name> – verifiziert.pdf“."""
    if daten:
        punkt_aendern(audit_id, iid, {"abschnitt3": daten})
    p = eigennotizen._eintrag(audit_id, iid, "vj_punkt")
    if p.get("typ") != "NC":
        raise audits.Fehler("Nur Nichtkonformitäten haben einen Abschnitt 3.")
    did = int(p["quelle"])
    d = eigennotizen._eintrag(audit_id, did, "vj_datei")
    ordner = _auditordner(audit_id)
    rel = d.get("ablage") or d.get("ablage_ursprung")
    if not rel:
        raise audits.Fehler("Zu dieser NC gibt es kein NC-Dokument (nur im Auditbericht genannt). Bitte das NC-PDF ablegen.")
    quelle = ordner / rel
    if d.get("ablage") and not quelle.is_file():
        raise audits.Fehler(f"Das NC-Dokument „{d['ablage']}“ fehlt im Auditordner.")
    roh = _roh(audit_id, d)
    w = {**_standard3(audit_id, p), **(p.get("abschnitt3") or {})}
    bild = _unterschrift_pfad() if w.get("unterschrift") and _unterschrift_pfad().is_file() else None
    pdf, weg = abschnitt3_schreiben(roh, w, bild)
    ziel = quelle.with_name(f"{quelle.stem} – verifiziert.pdf")
    sicherung = None
    if ziel.exists():   # eigene frühere Ausgabe: vorher sichern
        sicherung = wordsync.backup_file(ziel, ordner / audits.MANAGED_DIR / "sicherungen", ziel.relative_to(ordner).as_posix())
        ziel.write_bytes(pdf)
    else:
        with open(ziel, "xb") as fh:
            fh.write(pdf)
    verschoben = bool(d.get("ablage"))
    if d.get("ablage"):   # Ben (14.12.): abgelegtes Original nicht doppelt neben der verifizierten Fassung liegen lassen
        kopie = _datenordner(audit_id) / f"{uuid.uuid4().hex}.pdf"   # Quelle für spätere Neuausgaben
        with open(kopie, "xb") as fh:
            fh.write(roh)
        weg_ordner = audits._entfernen_ziel(ordner)
        (weg_ordner / Path(rel).parent).mkdir(parents=True, exist_ok=True)
        shutil.move(str(quelle), str(_frei(weg_ordner / rel)))
        d["datei"], d["ablage_ursprung"] = f"vorjahr/{kopie.name}", rel
        d.pop("ablage", None)
        eigennotizen._speichern(audit_id, did, {k: v for k, v in d.items() if not k.startswith("_")})
    p = eigennotizen._eintrag(audit_id, iid, "vj_punkt")
    p["ausgabe"], p["ausgabe_zeit"], p["ausgabe_weg"] = ziel.relative_to(ordner).as_posix(), db.now(), weg
    eigennotizen._speichern(audit_id, iid, {k: v for k, v in p.items() if not k.startswith("_")})
    with db.tx() as con:
        db.log(con, audit_id, "Vorjahres-NC: Abschnitt 3 geschrieben", p["ausgabe"])
    return {"ok": True, "datei": p["ausgabe"], "weg": weg, "unterschrift": bool(bild), "sicherung": bool(sicherung),
            "original_entfernt": verschoben}


def oeffnen(audit_id: str, iid: int) -> dict:
    p = eigennotizen._eintrag(audit_id, iid, "vj_punkt")
    if not p.get("ausgabe"):
        raise audits.Fehler("Noch keine Ausgabe vorhanden.")
    return {"ergebnis": audits.open_path(_auditordner(audit_id) / p["ausgabe"])}


# ------------------------------------------------------------------ Abschnitt 3 ins PDF schreiben

def _pdf_str(t: str) -> bytes:
    b = str(t).encode("cp1252", errors="replace")
    return b"(" + b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


def _breite(t: str, fs: float) -> float:
    return len(t) * fs * 0.5


def _umbrechen(text: str, breite: float, fs: float) -> list[str]:
    out = []
    for absatz in str(text or "").splitlines() or [""]:
        zeile = ""
        for w in absatz.split(" "):
            probe = (zeile + " " + w).strip()
            if zeile and _breite(probe, fs) > breite:
                out.append(zeile)
                zeile = w
            else:
                zeile = probe
        out.append(zeile)
    return out


class _Ueberlagerung:
    """Inhalte für eine Seite: Text (Helvetica) und Unterschrift (Bild mit Transparenz)."""

    def __init__(self):
        self.ops: list[bytes] = []
        self.bild = None

    def text(self, x: float, y: float, t: str, fs: float = 9.5):
        if str(t).strip():
            self.ops.append(b"BT /AMHelv %.1f Tf 0 0 0 rg %.2f %.2f Td " % (fs, x, y) + _pdf_str(t) + b" Tj ET")

    def weiss(self, x0: float, y0: float, x1: float, y1: float):
        """Vorhandenen Text (z. B. vorbelegte Auswahl des Word-Formulars) unter einem neuen Wert abdecken."""
        if x1 > x0 and y1 > y0:
            self.ops.append(b"1 1 1 rg %.2f %.2f %.2f %.2f re f" % (x0, y0, x1 - x0, y1 - y0))

    def kreuz(self, x: float, y: float, fs: float = 10):
        self.ops.append(b"BT /AMHelvB %.1f Tf 0 0 0 rg %.2f %.2f Td (X) Tj ET" % (fs, x, y))

    def unterschrift(self, x: float, y: float, b: float, h: float):
        self.bild = (x, y, b, h)
        self.ops.append(b"q %.2f 0 0 %.2f %.2f %.2f cm /AMSig Do Q" % (b, h, x, y))


def _seite_anwenden(writer, page, ov: _Ueberlagerung, bild: Path | None) -> None:
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject, StreamObject)
    res = page.get("/Resources")
    res = res.get_object() if res is not None else DictionaryObject()
    if "/Resources" not in page:
        page[NameObject("/Resources")] = res
    fonts = res.get("/Font")
    fonts = fonts.get_object() if fonts is not None else DictionaryObject()
    res[NameObject("/Font")] = fonts
    for name, basis in (("/AMHelv", "/Helvetica"), ("/AMHelvB", "/Helvetica-Bold")):
        fonts[NameObject(name)] = writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject(basis), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")}))
    if ov.bild and bild:
        from PIL import Image
        with Image.open(bild) as roh_bild:
            im = roh_bild.convert("RGBA")
        rgb = im.convert("RGB").tobytes()
        alpha = im.getchannel("A").tobytes()
        maske = StreamObject()
        maske._data = zlib.compress(alpha)
        maske.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
                      NameObject("/Width"): NumberObject(im.width), NameObject("/Height"): NumberObject(im.height),
                      NameObject("/ColorSpace"): NameObject("/DeviceGray"), NameObject("/BitsPerComponent"): NumberObject(8),
                      NameObject("/Filter"): NameObject("/FlateDecode")})
        bildobj = StreamObject()
        bildobj._data = zlib.compress(rgb)
        bildobj.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
                        NameObject("/Width"): NumberObject(im.width), NameObject("/Height"): NumberObject(im.height),
                        NameObject("/ColorSpace"): NameObject("/DeviceRGB"), NameObject("/BitsPerComponent"): NumberObject(8),
                        NameObject("/Filter"): NameObject("/FlateDecode"), NameObject("/SMask"): writer._add_object(maske)})
        xo = res.get("/XObject")
        xo = xo.get_object() if xo is not None else DictionaryObject()
        res[NameObject("/XObject")] = xo
        xo[NameObject("/AMSig")] = writer._add_object(bildobj)
    inhalt = DecodedStreamObject()
    inhalt.set_data(b"q\n" + b"\n".join(ov.ops) + b"\nQ\n")
    alt = page.raw_get("/Contents") if "/Contents" in page else None
    teile = ArrayObject()
    # vorhandenen Inhalt in q/Q kapseln, damit eine offene Transformation die Überlagerung nicht verschiebt
    anfang = DecodedStreamObject()
    anfang.set_data(b"q\n")
    ende = DecodedStreamObject()
    ende.set_data(b"\nQ\n")
    teile.append(writer._add_object(anfang))
    if alt is not None:
        obj = alt.get_object()
        if isinstance(obj, ArrayObject):
            teile.extend(obj)
        else:
            teile.append(alt if hasattr(alt, "idnum") else writer._add_object(obj))
    teile.append(writer._add_object(ende))
    teile.append(writer._add_object(inhalt))
    page[NameObject("/Contents")] = teile


def _suchen(pdf, muster: str, ab: tuple[int, float] = (0, -1.0)):
    """Erste Fundstelle (Seite, dict mit x0/x1/top/bottom) ab Position ab=(Seite, top)."""
    rx = r"\s*".join(re.escape(w) for w in muster.split())
    for i, p in enumerate(pdf.pages):
        if i < ab[0]:
            continue
        for m in p.search(rx, regex=True, case=False):
            if i > ab[0] or m["top"] > ab[1]:
                return i, m
    return None


def _abdecken(o: "_Ueberlagerung", page, x0: float, top: float, x1: float, bottom: float) -> None:
    """Nur vorhandene Wörter im Bereich weiß abdecken (z. B. vorbelegte Auswahl) – Tabellenlinien bleiben sichtbar."""
    h = page.height
    for w in page.extract_words():
        if w["x0"] >= x0 - 1 and w["x1"] <= x1 + 1 and w["top"] >= top - 2 and w["bottom"] <= bottom + 2:
            o.weiss(w["x0"] - 0.5, h - w["bottom"] - 1.5, w["x1"] + 0.5, h - w["top"] + 0.5)


def _start(page, m: dict) -> float:
    """Schreibbeginn rechts neben einer Beschriftung – hinter einer Zelllinie, falls die direkt folgt."""
    x = m["x1"] + 5
    for ln in list(page.lines) + list(page.rects) + list(getattr(page, "edges", [])):
        x0 = ln.get("x0", 0)
        if m["x1"] - 1 <= x0 <= m["x1"] + 16 and ln.get("top", 0) <= m["bottom"] and ln.get("bottom", 0) >= m["top"] \
                and (ln.get("width", 99) < 2 or ln.get("orientation") == "v"):
            x = max(x, x0 + 4)
    return x


def _kaesten(page) -> list[dict]:
    """Ankreuzkästchen: Rechtecke, bei „plattgedrückten“ PDFs auch quadratische Kurven (Kästchen-Zeichen als Kontur)."""
    out = [r for r in page.rects if 5 <= r["width"] <= 16 and 5 <= r["height"] <= 16]
    for c in getattr(page, "curves", []) or []:
        b, h = c["x1"] - c["x0"], c["bottom"] - c["top"]
        if 7 <= b <= 16 and abs(b - h) < 0.6:
            out.append({**c, "width": b, "height": h})
    return out


def _kaestchen(o: "_Ueberlagerung", page, wort: dict, fs: float = 10) -> None:
    """Kreuz in das Kästchen links vor einem Wort (Rechteck im PDF; sonst geschätzte Lage)."""
    h = page.height
    kand = [r for r in _kaesten(page) if wort["x0"] - 26 <= r["x1"] <= wort["x0"] + 3
            and r["top"] < wort["bottom"] and r["bottom"] > wort["top"]]
    if kand:
        r = max(kand, key=lambda r: r["x1"])
        breite = 0.667 * fs
        o.kreuz(r["x0"] + (r["width"] - breite) / 2, h - r["bottom"] + (r["height"] - 0.72 * fs) / 2, fs)
    else:
        o.kreuz(wort["x0"] - 13, h - wort["bottom"] + 1.5, fs)


def _woerter_zeile(page, m, rechts_von: float) -> list[dict]:
    return [w for w in page.extract_words() if abs(w["top"] - m["top"]) < 4 and w["x0"] >= rechts_von]


def abschnitt3_schreiben(roh: bytes, w: dict, bild: Path | None) -> tuple[bytes, str]:
    """Abschnitt 3 ins NC-PDF schreiben. Weg „Formular“ (Formularfelder vorhanden), „Abschnitt 3“ (Text an den
    Beschriftungen des Formulars). Formular nicht erkannt → Fehler, es wird nichts geschrieben."""
    import pdfplumber
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(io.BytesIO(roh))
    writer = PdfWriter()
    writer.append(reader)
    art, dv, kom, sd_, al = (str(w.get("art") or ""), _de(w.get("datum_verif")), str(w.get("kommentar") or ""),
                             _de(w.get("schlussdatum")), str(w.get("auditleiter") or ""))
    felder = reader.get_fields() or {}
    if {"ArtVerifizierung", "KommentarS2"} <= set(felder):   # echtes PDF-Formular
        werte = {"ArtVerifizierung": art, "DatumVerifizierung": dv, "KommentarS2": kom, "SchlussDatum": sd_, "ZustAuditleiter3": al}
        for pg in writer.pages:
            writer.update_page_form_field_values(pg, {k: v for k, v in werte.items() if k in felder}, auto_regenerate=False)
        weg = "Formular"
        ziel_seite, unter = None, None
        with pdfplumber.open(io.BytesIO(roh)) as pdf:
            f = _suchen(pdf, "Abschnitt 3")
            g = _suchen(pdf, "Zuständiger Auditleiter", (f[0], f[1]["top"])) if f else None
            if g:
                ziel_seite, unter = g[0], (g[1], pdf.pages[g[0]].height)
        if bild and ziel_seite is not None:
            ov = _Ueberlagerung()
            m, hoehe = unter
            ov.unterschrift(m["x0"], hoehe - m["bottom"] - 40, 120, 34)
            _seite_anwenden(writer, writer.pages[ziel_seite], ov, bild)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue(), weg
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        if not _suchen(pdf, "Abschnitt 3") and any(len(re.sub(r"\s", "", p.extract_text() or "")) < 80 for p in pdf.pages):
            try:   # Text als Bild/Kurven: Lage der Beschriftungen per Texterkennung
                pdf = ocr.Dokument(pdf, ocr.erkennen(roh, positionen=True))
            except ocr.OcrFehler as e:
                raise audits.Fehler(f"Abschnitt 3 konnte nicht ins Formular geschrieben werden: {e}")
        a3 = _suchen(pdf, "Abschnitt 3")
        fund = {}
        if a3:
            ab = (a3[0], a3[1]["top"])
            for k, muster in (("art", "Art Verifizierung"), ("dv", "Datum Verifizierung"),
                              ("konsens", "Konsens über das Ergebnis der Verifizierung"),
                              ("verif", "abschließend verifiziert"), ("zurueck", "endgültig zurückgewiesen"),
                              ("kom", "Kommentare/Hinweise/Bemerkungen/Auflagen zum Ergebnis der Verifizierung")):
                fund[k] = _suchen(pdf, muster, ab)
            if fund.get("kom"):
                fund["datum"] = _suchen(pdf, "Datum:", (fund["kom"][0], fund["kom"][1]["top"]))
                fund["al"] = _suchen(pdf, "Zuständiger Auditleiter", (fund["kom"][0], fund["kom"][1]["top"]))
                if fund["al"] and not fund["datum"]:   # „Datum:“ nicht erkannt (Texterkennung): links in der Zeile des Auditleiters
                    j, am = fund["al"]
                    x0 = fund["kom"][1]["x0"]
                    if am["x0"] - x0 > 60:
                        fund["datum"] = (j, {"text": "Datum:", "x0": x0, "x1": x0 + _breite("Datum:", 9.5),
                                             "top": am["top"], "bottom": am["bottom"]})
        noetig = ("art", "konsens", "kom", "datum", "al")
        if a3 and all(fund.get(k) for k in noetig):
            ovs: dict = {}

            def ov(i):
                return ovs.setdefault(i, _Ueberlagerung())

            def y(i, m, unten=True):
                return pdf.pages[i].height - (m["bottom"] if unten else m["top"]) + 1.5

            i, m = fund["art"]
            grenze = fund["dv"][1]["x0"] - 8 if fund.get("dv") and fund["dv"][0] == i and abs(fund["dv"][1]["top"] - m["top"]) < 4 else pdf.pages[i].width - 40
            fs = 9.5
            while fs > 6 and _breite(art, fs) > grenze - _start(pdf.pages[i], m) - 2:
                fs -= 0.5
            _abdecken(ov(i), pdf.pages[i], m["x1"] + 1, m["top"], grenze + 4, m["bottom"])
            ov(i).text(_start(pdf.pages[i], m), y(i, m), art, fs)
            if fund.get("dv"):
                i, m = fund["dv"]
                _abdecken(ov(i), pdf.pages[i], m["x1"] + 1, m["top"], pdf.pages[i].width, m["bottom"])
                ov(i).text(_start(pdf.pages[i], m), y(i, m), dv)
            i, m = fund["konsens"]
            wahl = "ja" if w.get("konsens", "ja") == "ja" else "n.z."
            ziel = [x for x in _woerter_zeile(pdf.pages[i], m, m["x1"]) if x["text"].strip("☐□").lower() in (wahl, wahl + ".")]
            kaesten = sorted([r for r in _kaesten(pdf.pages[i]) if r["x0"] > m["x1"]
                              and r["top"] < m["bottom"] + 3 and r["bottom"] > m["top"] - 3], key=lambda r: r["x0"])
            if ziel:
                _kaestchen(ov(i), pdf.pages[i], ziel[0])
            elif len(kaesten) >= 2:   # Wörter nicht erkannt (Texterkennung): 1. Kästchen = ja, 2. = n.z.
                r = kaesten[0 if wahl == "ja" else 1]
                ov(i).kreuz(r["x0"] + (r["width"] - 6.67) / 2, pdf.pages[i].height - r["bottom"] + (r["height"] - 7.2) / 2, 10)
            else:
                ov(i).text(m["x1"] + 8, y(i, m), wahl)
            k = "verif" if w.get("ergebnis", "verifiziert") == "verifiziert" else "zurueck"
            if fund.get(k):
                i, m = fund[k]
                # Kästchen am Zeilenanfang: das am weitesten rechts liegende Kästchen der Zeile links vom Satz
                zeile_k = [r for r in _kaesten(pdf.pages[i]) if r["top"] < m["bottom"] + 3 and r["bottom"] > m["top"] - 3 and r["x1"] <= m["x0"]]
                woerter = [x for x in pdf.pages[i].extract_words() if abs(x["top"] - m["top"]) < 4
                           and not re.fullmatch(r"[\[\]_|LlIi1□☐()oO0口•·]+", x["text"])]
                if woerter:
                    zeile_k = [r for r in zeile_k if r["x1"] <= min(x["x0"] for x in woerter) + 3] or zeile_k
                if zeile_k:
                    r = max(zeile_k, key=lambda r: r["x1"])
                    ov(i).kreuz(r["x0"] + (r["width"] - 6.67) / 2, pdf.pages[i].height - r["bottom"] + (r["height"] - 7.2) / 2, 10)
                else:
                    _kaestchen(ov(i), pdf.pages[i], min(woerter or [m], key=lambda x: x["x0"]))
            i, m = fund["kom"]
            j, dm = fund["datum"]
            unten_grenze = dm["top"] - 4 if j == i else pdf.pages[i].height - 40
            platz = (dm["top"] - 9 if j == i else pdf.pages[i].height - 40) - m["bottom"]
            breite = pdf.pages[i].width - m["x0"] - 50
            fs = 9.5
            zeilen = _umbrechen(kom, breite, fs)
            while fs > 7 and len(zeilen) * fs * 1.2 > platz:
                fs -= 0.5
                zeilen = _umbrechen(kom, breite, fs)
            nachtrag = len(zeilen) * fs * 1.2 > platz and bool(kom.strip())
            if nachtrag:   # passt nicht in die Zelle: vollständig auf einer Nachtragsseite
                fs, zeilen = 8.5, ["Siehe Nachtrag zu Abschnitt 3 (letzte Seite dieses Dokuments)."]
            _abdecken(ov(i), pdf.pages[i], m["x0"], m["bottom"] + 1, pdf.pages[i].width, unten_grenze)
            for n, z in enumerate(zeilen):
                ov(i).text(m["x0"] + 2, pdf.pages[i].height - m["bottom"] - 3 - fs * 0.95 - n * fs * 1.2, z, fs)
            i, m = fund["datum"]
            rechts = fund["al"][1]["x0"] - 4 if fund["al"][0] == i and abs(fund["al"][1]["top"] - m["top"]) < 4 else pdf.pages[i].width - 30
            linien = [ln["x0"] for ln in pdf.pages[i].lines + pdf.pages[i].rects
                      if m["x1"] < ln["x0"] < rechts and ln.get("height", 0) > 4 and ln["top"] <= m["bottom"] and ln["bottom"] >= m["top"]]
            rechts = min([rechts] + [x - 4 for x in linien])
            _abdecken(ov(i), pdf.pages[i], m["x1"] + 1, m["top"], rechts, m["bottom"])
            fs = 9.5
            while fs > 6 and _breite(sd_, fs) > rechts - _start(pdf.pages[i], m):
                fs -= 0.5
            ov(i).text(_start(pdf.pages[i], m), y(i, m), sd_, fs)
            i, m = fund["al"]
            _abdecken(ov(i), pdf.pages[i], m["x1"] + 1, m["top"], pdf.pages[i].width, m["bottom"])
            if bild:   # Unterschrift in die Zelle „Zuständiger Auditleiter“ (statt des Namens), wie bei Abschnitt 2
                from PIL import Image
                with Image.open(bild) as im:
                    ratio = im.width / max(1, im.height)
                h = 24.0
                b = h * ratio
                platz = pdf.pages[i].width - _start(pdf.pages[i], m) - 40
                if b > platz:
                    b, h = platz, platz / ratio
                hoehe = pdf.pages[i].height
                ov(i).unterschrift(_start(pdf.pages[i], m) + 4, hoehe - m["bottom"] - 4, b, h)
            else:
                ov(i).text(_start(pdf.pages[i], m), y(i, m), al)
            for i, o in ovs.items():
                _seite_anwenden(writer, writer.pages[i], o, bild if o.bild else None)
            if nachtrag:
                b_, h_ = float(pdf.pages[-1].width), float(pdf.pages[-1].height)
                seite = writer.add_blank_page(width=b_, height=h_)
                o = _Ueberlagerung()
                yy = h_ - 70
                o.ops.append(b"BT /AMHelvB 12 Tf 0 0 0 rg 60 %.2f Td " % yy + _pdf_str("Nachtrag zu Abschnitt 3: Verifizierung der Umsetzung") + b" Tj ET")
                yy -= 22
                o.ops.append(b"BT /AMHelvB 10 Tf 0 0 0 rg 60 %.2f Td " % yy + _pdf_str("Kommentare/Hinweise/Bemerkungen/Auflagen zum Ergebnis der Verifizierung") + b" Tj ET")
                yy -= 18
                for z in _umbrechen(kom, b_ - 120, 10):
                    o.text(60, yy, z, 10)
                    yy -= 13
                yy -= 14
                o.ops.append(b"BT /AMHelvB 10 Tf 0 0 0 rg 60 %.2f Td " % yy + _pdf_str("Datum:") + b" Tj ET")
                o.text(100, yy, sd_, 10)
                o.ops.append(b"BT /AMHelvB 10 Tf 0 0 0 rg 280 %.2f Td " % yy + _pdf_str("Zuständiger Auditleiter:") + b" Tj ET")
                o.text(400, yy, al, 10)
                if bild:
                    o.unterschrift(280, yy - 50, 130, 36)
                _seite_anwenden(writer, seite, o, bild if bild else None)
            out = io.BytesIO()
            writer.write(out)
            return out.getvalue(), "Abschnitt 3" + (" + Nachtragsseite" if nachtrag else "")
        fehlt = [n for k, n in (("art", "„Art Verifizierung“"), ("konsens", "„Konsens …“"), ("kom", "„Kommentare …“"),
                                ("datum", "„Datum“"), ("al", "„Zuständiger Auditleiter“")) if not fund.get(k)]
    # Formular nicht erkannt: keine Ersatzseite (Ben, 14.12.: Format des Formulars muss erhalten bleiben)
    raise audits.Fehler("Abschnitt 3 wurde im PDF nicht gefunden" + (f" (es fehlt: {', '.join(fehlt)})" if a3 else "")
                        + ". Es wurde nichts geschrieben – das Formular bleibt unverändert.")
