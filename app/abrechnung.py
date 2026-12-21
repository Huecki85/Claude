"""Auditabrechnung: eigene Belege ablegen, auslesen, Kategorien mit Netto-Summen. Ben, 14.12.2026.

Belege liegen im Auditordner unter „Auditabrechnung/Belege“ (ohne Auditordner im Datenordner). Ausgelesen wird
lokal (PDF-Text, sonst Texterkennung); findet sich kein Betrag, fragt die App die KI (Einsatzfall belege_auslesen,
Voreinstellung lokal), sofern sie eingeschaltet ist. Jeder Wert bleibt von Hand änderbar; „geprüft“ zeigt, dass Ben
den Beleg angesehen hat.
"""
from __future__ import annotations

import base64
import io
import math
import re
import shutil
from datetime import datetime
from pathlib import Path

from . import audits, config, db, ki

Fehler = audits.Fehler
UNTERORDNER = "Abrechnung"
OHNE_AUDITOR = "_nicht zugeordnet"
ENDUNGEN = (".pdf", ".png", ".jpg", ".jpeg", ".heic", ".webp", ".gif", ".tif", ".tiff")

KATEGORIEN = ["Hotel", "Taxi", "Bahn", "Flug", "Mietwagen", "Kraftstoff", "Parken", "ÖPNV", "Verpflegung", "Sonstiges"]
_MUSTER = [
    ("Hotel", r"hotel|übernachtung|uebernachtung|zimmer|logis|booking\.com|motel|pension|\binn\b|hostel|apartment"),
    ("Taxi", r"taxi|\buber\b|free ?now|\bbolt\b|funktaxi|mytaxi"),
    ("Flug", r"lufthansa|eurowings|condor|ryanair|easyjet|\bflug|boarding|airline|airways|\bklm\b|air france"),
    ("Bahn", r"deutsche bahn|db fernverkehr|bahn\.de|bahncard|\bice\b|\bic\b|fahrkarte|zugticket|flexpreis|sparpreis|\böbb\b|\bsbb\b"),
    ("Mietwagen", r"\bsixt\b|europcar|\bavis\b|hertz|mietwagen|enterprise rent|autovermietung|car rental"),
    ("Parken", r"parkhaus|parken|parkgebühr|parkschein|apcoa|contipark|q-park|parkticket"),
    ("Kraftstoff", r"tankstelle|\baral\b|\bshell\b|\besso\b|\bjet\b|totalenergies|\bdiesel\b|super e10|super e5|benzin|kraftstoff|ladestrom|\bkwh\b"),
    ("ÖPNV", r"\bhvv\b|\bbvg\b|\bmvv\b|\bvrr\b|\brmv\b|nahverkehr|s-bahn|u-bahn|stadtbahn|busfahrt|einzelfahrt|tageskarte"),
    ("Verpflegung", r"restaurant|bewirtung|gaststätte|gaststaette|café|cafe|bistro|speisen|getränke|imbiss|bäckerei|frühstück|mittagessen|abendessen"),
]

_ZAHL = r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+,\d{2}|\d+,\d{2}|\d{1,3}(?:,\d{3})+\.\d{2}|\d+\.\d{2})(?![\d,]|\.\d)"


def _betrag(s: str) -> float | None:
    s = s.replace(" ", "").replace(" ", "")
    if re.search(r",\d{2}$", s):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def _suche(text: str, worte: str) -> list[float]:
    """Beträge hinter einem Stichwort (in derselben Zeile); steht keiner direkt dahinter, alle Beträge der Zeile."""
    out = []
    for z in text.splitlines():
        if not re.search(worte, z, re.I):
            continue
        direkt = [m.group(1) for m in re.finditer(rf"(?:{worte})[^\d\n]{{0,40}}?{_ZAHL}", z, re.I)]
        for x in direkt or [m.group(1) for m in re.finditer(_ZAHL, z)]:
            v = _betrag(x)
            if v is not None:
                out.append(v)
    return out


def kategorie_raten(text: str, name: str = "") -> str:
    s = f"{name}\n{text}".lower()
    for k, m in _MUSTER:
        if re.search(m, s):
            return k
    return "Sonstiges"


def naechte(text: str) -> int:
    m = (re.search(r"(?<![\d.,])(\d{1,2})[ \t]*(?:x[ \t]*)?(?:nächte|naechte|nights?)\b", text or "", re.I)
         or re.search(r"(?<![\d.,])(\d{1,2})[ \t]*(?:x[ \t]*)?(?:übernachtung(?:en)?|uebernachtung(?:en)?|nacht)\b", text or "", re.I))
    n = int(m.group(1)) if m else 1
    return n if 1 <= n <= 30 else 1


def auslesen_text(text: str, name: str = "") -> dict:
    """Kategorie, Datum, Netto/MwSt/Brutto aus dem Belegtext. netto None = nicht sicher erkannt."""
    t = text or ""
    d = {"kategorie": kategorie_raten(t, name), "datum": "", "netto": None, "mwst": None, "brutto": None, "quelle": "lokal"}
    m = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(\d{2,4})\b", t)
    if m:
        j = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
        try:
            d["datum"] = datetime(j, int(m.group(2)), int(m.group(1))).date().isoformat()
        except ValueError:
            pass
    netto = _suche(t, r"netto|net amount|subtotal|zwischensumme|nettobetrag|summe ohne")
    brutto = _suche(t, r"brutto|gesamtbetrag|gesamt|summe|total|zu zahlen|endbetrag|rechnungsbetrag|betrag|bezahlt|kartenzahlung|eur")
    mwst = _suche(t, r"mwst|mw\.?st|ust\b|umsatzsteuer|vat|tax")
    saetze = [float(x.replace(",", ".")) for x in re.findall(r"\b(19|7|16|5|0)(?:[,.]0+)?\s?%", t)]
    if brutto:
        d["brutto"] = max(brutto)
    if netto:
        kand = [n for n in netto if not d["brutto"] or n <= d["brutto"]]
        d["netto"] = max(kand) if kand else None
    mw = [x for x in mwst if d["brutto"] and x < d["brutto"] * 0.25 and x not in saetze]
    if d["netto"] is None and d["brutto"] and mw:
        d["mwst"] = round(max(mw), 2)
        d["netto"] = round(d["brutto"] - d["mwst"], 2)
    elif d["netto"] is None and d["brutto"] and len(set(saetze)) == 1:
        satz = saetze[0]
        d["netto"] = round(d["brutto"] / (1 + satz / 100), 2)
        d["mwst"] = round(d["brutto"] - d["netto"], 2)
    elif d["netto"] is not None and d["brutto"]:
        d["mwst"] = round(d["brutto"] - d["netto"], 2)
    if d["kategorie"] == "Hotel":
        d["naechte"] = naechte(t)
    return d


# ------------------------------------------------------------------ Hotelrechnungen: Frühstück herausrechnen (Ben, 14.12.2026)

FRUEHSTUECK = r"fr(?:ü|ue|u)hst(?:ü|ue|u)ck|breakfast|petit[ -]?d(?:é|e)jeuner|desayuno|colazione|ontbijt"
PAUSCHALE = (r"business[- ]?(?:package|pauschale)|service[- ]?pauschale|inkl(?:\.|usive)?\s*fr(?:ü|ue)hst|"
             r"arrangement|bed\s*(?:&|and|&amp;)\s*breakfast|\bb\s?&\s?b\b|incl(?:\.|uding)?\s*breakfast")
_KEINE_POSITION = (r"^\s*(?:vat\d*|mwst|mw\.?st|ust\b|umsatzsteuer|netto|net\b|brutto|gross|total|summe|gesamt|"
                   r"zwischensumme|subtotal|balance|saldo|offen|betrag|zahlung|bezahlt|payment|eurocard|mastercard|visa|"
                   r"amex|american express|maestro|ec[- ]?karte|girocard|kreditkarte|bar\b|cash|anzahlung|deposit)")
PRUEFEN = "Manuelle Prüfung erforderlich"


def _netto(brutto: float, satz: float) -> float:
    return round(brutto / (1 + satz / 100), 2)


def _ist_fruehstueck(bez: str, ki: bool = False) -> bool:
    """Eigene Frühstücksposition. Pauschalen („inkl. Frühstück“, Business Package, B&B) sind keine – deren Anteil ist
    unbekannt und wird von Hand geprüft."""
    if re.search(PAUSCHALE, bez or "", re.I):
        return False
    return ki or bool(re.search(FRUEHSTUECK, bez or "", re.I))


def positionen_lokal(text: str) -> list[dict]:
    """Rechnungspositionen mit eigenem Steuersatz (z. B. „13.12.26 19% Restaurant Mysa Breakfast 1 8,70“).
    Summen-, Steuer- und Zahlungszeilen zählen nicht."""
    out = []
    for z in (text or "").splitlines():
        if re.search(_KEINE_POSITION, re.sub(r"^\s*\d{1,2}\.\d{1,2}\.\d{2,4}\s*", "", z), re.I):
            continue
        saetze = re.findall(r"(?<![\d,.])(\d{1,2}(?:[,.]\d{1,2})?)\s?%", z)
        betr = list(re.finditer(_ZAHL, z))
        if len(saetze) != 1 or not betr:
            continue
        m = betr[-1]
        b = _betrag(m.group(1))
        if b is None:
            continue
        if re.search(r"-\s*$", z[:m.start()]) or re.search(r"\bgutschrift|rabatt|discount|credit\b", z, re.I):
            b = -abs(b)
        bez = re.sub(r"\s+", " ", re.sub(_ZAHL + r"|\d{1,2}\.\d{1,2}\.\d{2,4}|\d{1,2}(?:[,.]\d{1,2})?\s?%", " ", z)).strip(" -")
        bez = re.sub(r"\s+\d{1,3}$", "", bez)   # Mengenspalte
        out.append({"bezeichnung": bez, "satz": float(saetze[0].replace(",", ".")), "brutto": b,
                    "fruehstueck": _ist_fruehstueck(z)})
    return out


def steuer_details(text: str) -> list[dict]:
    """Steueraufstellung (z. B. „VAT2 - 7% 122,83 8,60 131.43“ bzw. „7 % 122,83 8,60 131,43“): Satz, Netto, Steuer, Brutto."""
    out = []
    for z in (text or "").splitlines():
        m = re.search(r"(\d{1,2}(?:[,.]\d{1,2})?)\s?%\s*:?\s*" + _ZAHL + r"\s+" + _ZAHL + r"\s+" + _ZAHL, z)
        if not m:
            continue
        n, st, b = (_betrag(m.group(i)) for i in (2, 3, 4))
        if None not in (n, st, b) and abs(n + st - b) <= 0.02:
            out.append({"satz": float(m.group(1).replace(",", ".")), "netto": n, "mwst": st, "brutto": b})
    return out


def hotel_rechnen(positionen: list[dict], original: dict, details: list[dict] | None = None, status: str = "",
                  hinweis: str = "") -> dict:
    """Abrechenbare Beträge = Original − Frühstück (je Position mit ihrem Steuersatz). Originalbeträge bleiben erhalten."""
    details = details or []
    o_brutto = original.get("brutto")
    if details:
        o_netto = round(sum(x["netto"] for x in details), 2)
        o_brutto = round(sum(x["brutto"] for x in details), 2)
    elif positionen:
        o_netto = round(sum(_netto(p["brutto"], p["satz"]) for p in positionen), 2)
        o_brutto = round(sum(p["brutto"] for p in positionen), 2) if o_brutto is None else o_brutto
    else:
        o_netto = original.get("netto")
    fr = [p for p in positionen if p.get("fruehstueck")]
    pausch = [p for p in positionen if re.search(PAUSCHALE, p.get("bezeichnung") or "", re.I)]
    if pausch and not fr and not status:
        status = PRUEFEN
        hinweis = hinweis or f"Frühstück steckt vermutlich in „{pausch[0]['bezeichnung']}“ – Anteil bitte von Hand eintragen."
    ab_b = round(sum(p["brutto"] for p in fr), 2)
    ab_n = round(sum(_netto(p["brutto"], p["satz"]) for p in fr), 2)
    d = {"original_netto": o_netto, "original_brutto": o_brutto,
         "original_mwst": round(o_brutto - o_netto, 2) if None not in (o_netto, o_brutto) else None,
         "abzug": [{"bezeichnung": p["bezeichnung"], "satz": p["satz"], "brutto": p["brutto"],
                    "netto": _netto(p["brutto"], p["satz"])} for p in fr],
         "abzug_netto": ab_n, "abzug_brutto": ab_b, "positionen": positionen}
    if None in (o_netto, o_brutto):
        status, hinweis = PRUEFEN, hinweis or "Gesamtbeträge nicht sicher erkannt."
    else:
        d["netto"] = round(o_netto - ab_n, 2)
        d["brutto"] = round(o_brutto - ab_b, 2)
        d["mwst"] = round(d["brutto"] - d["netto"], 2)
    d["status"] = status or ("Frühstück herausgerechnet" if fr else "ohne Frühstück")
    d["pruefen"] = d["status"] == PRUEFEN
    d["hinweis"] = hinweis
    return d


def hotel_lokal(text: str, d: dict) -> dict | None:
    """Hotelrechnung ohne KI: nur wenn die Positionen zusammen genau den Rechnungsbetrag ergeben (Plausibilität)."""
    pos = positionen_lokal(text)
    if not pos:
        return None
    det = steuer_details(text)
    summe = round(sum(p["brutto"] for p in pos), 2)
    ziel = round(sum(x["brutto"] for x in det), 2) if det else d.get("brutto")
    if ziel is None or abs(summe - ziel) > 0.02:
        return None
    if det:   # Steuersätze der Positionen müssen zur Steueraufstellung passen
        for x in det:
            if abs(sum(p["brutto"] for p in pos if p["satz"] == x["satz"]) - x["brutto"]) > 0.02:
                return None
    pausch = [p for p in pos if re.search(PAUSCHALE, p["bezeichnung"], re.I) and not p["fruehstueck"]]
    if pausch and not any(p["fruehstueck"] for p in pos):
        return hotel_rechnen(pos, {"brutto": ziel}, det, PRUEFEN,
                             f"Frühstück steckt vermutlich in „{pausch[0]['bezeichnung']}“ – Anteil bitte von Hand eintragen.")
    return {**hotel_rechnen(pos, {"brutto": ziel}, det), "quelle": "lokal"}


SCHEMA_BELEG = {"type": "object", "additionalProperties": False,
                "required": ["kategorie", "datum", "netto", "mwst", "brutto", "beschreibung"],
                "properties": {"kategorie": {"type": "string", "enum": KATEGORIEN}, "datum": {"type": "string"},
                               "netto": {"type": ["number", "null"]}, "mwst": {"type": ["number", "null"]},
                               "brutto": {"type": ["number", "null"]}, "beschreibung": {"type": "string"}}}


_N = {"type": ["number", "null"]}
SCHEMA_BELEG2 = {"type": "object", "additionalProperties": False,
                 "required": ["kategorie", "datum", "aussteller", "rechnungsnummer", "leistungszeitraum", "waehrung",
                              "netto", "mwst", "brutto", "positionen", "abrechenbar_netto", "abrechenbar_mwst",
                              "abrechenbar_brutto", "status", "hinweis", "beschreibung"],
                 "properties": {"kategorie": {"type": "string", "enum": KATEGORIEN}, "datum": {"type": "string"},
                                "aussteller": {"type": "string"}, "rechnungsnummer": {"type": "string"},
                                "leistungszeitraum": {"type": "string"}, "waehrung": {"type": "string"},
                                "netto": _N, "mwst": _N, "brutto": _N,
                                "positionen": {"type": "array", "items": {
                                    "type": "object", "additionalProperties": False,
                                    "required": ["bezeichnung", "anzahl", "steuersatz", "brutto", "fruehstueck"],
                                    "properties": {"bezeichnung": {"type": "string"}, "anzahl": _N, "steuersatz": _N,
                                                   "brutto": _N, "fruehstueck": {"type": "boolean"}}}},
                                "abrechenbar_netto": _N, "abrechenbar_mwst": _N, "abrechenbar_brutto": _N,
                                "status": {"type": "string"}, "hinweis": {"type": "string"}, "beschreibung": {"type": "string"}}}
JSON_HINWEIS = ("\n\nTECHNISCHE AUSGABE: Liefere die Angaben aus dem Ausgabeformat als JSON: kategorie (eine aus der Liste), "
                "datum (Rechnungsdatum JJJJ-MM-TT), aussteller, rechnungsnummer, leistungszeitraum, waehrung, netto/mwst/brutto "
                "(Originalrechnung gesamt), positionen (jede Rechnungsposition mit bezeichnung, anzahl, steuersatz in %, brutto "
                "der Position gesamt, fruehstueck true/false; keine Zahlungen, Summen oder Steuerzeilen), abrechenbar_netto, "
                "abrechenbar_mwst, abrechenbar_brutto, status („ok“ oder „Manuelle Prüfung erforderlich“), hinweis (was "
                "geprüft werden muss) und beschreibung (Aussteller, Ort, Zeitraum).")


def _ki_auslesen(text: str, name: str) -> dict | None:
    if ki.wahl("belege_auslesen") == "aus" or not text.strip() or not ki.status("belege_auslesen").get("bereit"):
        return None
    p = ((ki.prompt("belege_auslesen") or "Lies aus dem Beleg Kategorie, Datum, Netto, MwSt und Brutto.")
         + f"\nKategorien: {', '.join(KATEGORIEN)}. Datum als JJJJ-MM-TT. Beträge in Euro als Zahl, unbekannt = null."
         + JSON_HINWEIS + f"\n\nDateiname: {name}\nBelegtext:\n{text[:12000]}")
    try:
        r = ki.frage(ki.system(), p, "belege_auslesen", SCHEMA_BELEG2)
    except Exception as e:
        print(f"Beleg per KI auslesen: {e}")
        return None
    if not isinstance(r, dict):
        return None
    out = {"quelle": "ki", "kategorie": r.get("kategorie") if r.get("kategorie") in KATEGORIEN else "Sonstiges",
           "beschreibung": str(r.get("beschreibung") or "")}
    for k in ("netto", "mwst", "brutto"):
        try:
            out[k] = None if r.get(k) is None else round(float(r[k]), 2)
        except (TypeError, ValueError):
            out[k] = None
    out["datum"] = str(r.get("datum") or "") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(r.get("datum") or "")) else ""
    if out["netto"] is None and out["brutto"] is not None and out["mwst"] is not None:
        out["netto"] = round(out["brutto"] - out["mwst"], 2)
    for k in ("aussteller", "rechnungsnummer", "leistungszeitraum"):
        if str(r.get(k) or "").strip():
            out[k] = str(r[k]).strip()
    out["_ki"] = r
    return out


def saetze_abgleichen(positionen: list[dict], details: list[dict]) -> list[dict]:
    """Steuersätze der Positionen an die MwSt-Aufstellung der Rechnung anpassen (Ben, 21.12.2026): Ergeben die Positionen
    je Satz nicht die Brutto-Zeilen der Aufstellung (z. B. KI setzt „Breakfast Food“ mit 19 % an, die Rechnung führt es
    unter 7 %), wird die Zuordnung gesucht, die zur Aufstellung passt und am wenigsten Sätze ändert."""
    if not positionen or not details or len(positionen) > 10:
        return positionen
    soll = {x["satz"]: x["brutto"] for x in details}

    def passt(saetze):
        return all(abs(sum(p["brutto"] for p, s in zip(positionen, saetze) if s == satz) - b) <= 0.02
                   for satz, b in soll.items()) and set(saetze) <= set(soll)

    if passt([p["satz"] for p in positionen]):
        return positionen
    import itertools
    best = None
    for kombi in itertools.product(list(soll), repeat=len(positionen)):
        if passt(kombi):
            n = sum(1 for p, s in zip(positionen, kombi) if p["satz"] != s)
            if best is None or n < best[0]:
                best = (n, kombi)
    if best is None:
        return positionen
    return [{**p, "satz": s} for p, s in zip(positionen, best[1])]


def _hotel_aus_ki(k: dict, details: list[dict] | None = None) -> dict:
    """Ergebnis der KI für eine Hotelrechnung: die App rechnet das Frühstück selbst aus den Positionen heraus und prüft,
    ob die Positionen den Rechnungsbetrag ergeben; sonst „Manuelle Prüfung erforderlich“."""
    r = k.get("_ki") or {}
    pos = []
    for x in r.get("positionen") or []:
        try:
            b, satz = round(float(x.get("brutto")), 2), float(x.get("steuersatz") or 0)
        except (TypeError, ValueError):
            continue
        pos.append({"bezeichnung": str(x.get("bezeichnung") or ""), "satz": satz, "brutto": b,
                    "fruehstueck": _ist_fruehstueck(str(x.get("bezeichnung") or ""), bool(x.get("fruehstueck")))})
    pos = saetze_abgleichen(pos, details or [])
    orig = {"netto": k.get("netto"), "brutto": k.get("brutto")}
    ki_status = str(r.get("status") or "")
    hinweis = str(r.get("hinweis") or "")
    if pos and orig["brutto"] is not None and abs(sum(p["brutto"] for p in pos) - orig["brutto"]) <= 0.02:
        status = PRUEFEN if PRUEFEN.lower() in ki_status.lower() else ""
        d = hotel_rechnen(pos, orig, status=status, hinweis=hinweis if status else "")
        if orig["netto"] is not None:   # Original-Netto der Rechnung vorrangig
            d["original_netto"] = orig["netto"]
            d["original_mwst"] = round(orig["brutto"] - orig["netto"], 2)
            if d.get("netto") is not None:
                d["netto"] = round(orig["netto"] - d["abzug_netto"], 2)
                d["mwst"] = round(d["brutto"] - d["netto"], 2)
        return d
    return {**hotel_rechnen([], orig, status=PRUEFEN,
                            hinweis=hinweis or "Die Positionen ergeben nicht den Rechnungsbetrag – Frühstücksanteil bitte prüfen."),
            "netto": None, "brutto": None, "mwst": None}


def text_von(p: Path) -> str:
    roh = p.read_bytes()
    from . import ocr
    if p.suffix.lower() == ".pdf":
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(roh)) as pdf:
                t = "\n".join((s.extract_text() or "") for s in pdf.pages[:5])
            if len(re.sub(r"\s", "", t)) >= 40:
                return t
        except Exception:
            pass
        return ocr.text(ocr.erkennen(roh))
    from .screenshots import _als_pdf
    return ocr.text(ocr.erkennen(_als_pdf(roh)))


# ------------------------------------------------------------------ Ablage

def _ablage(audit_id: str) -> Path:
    """Ordner „Abrechnung“ im Auditordner (ohne Auditordner im Datenordner); je Auditor ein Unterordner."""
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if folder and folder.is_dir():
        if (a.get("art") or "audit") == "kritis":   # KRITIS: Abrechnung gehört zu den TNC-Unterlagen (Ben, 18.12.2026)
            from . import kritis
            return folder / kritis.ordnername("TNC") / UNTERORDNER
        return folder / UNTERORDNER
    if not re.fullmatch(r"\w+", audit_id):
        raise Fehler("Ungültige Audit-ID.")
    return config.data_dir() / "abrechnung" / audit_id


def auditoren(sd: dict) -> list[str]:
    """Auditteam in der Reihenfolge der Spalten der Abrechnung (Auditteamleiter, 2.–5. Auditor)."""
    out = []
    for k in ["Auditleiter"] + [f"Auditor{i}" for i in range(1, 7)]:
        n = str(sd.get(k) or "").strip()
        if n and n not in out:
            out.append(n)
    return out[:5]


def ich(sd: dict) -> str:
    i = str(config.load().get("ich") or "").strip()
    team = auditoren(sd)
    return i if i in team else (team[0] if team else i)


def _ordner_fuer(audit_id: str, auditor: str) -> Path:
    return _ablage(audit_id) / (audits.safe_name(auditor) if auditor else OHNE_AUDITOR)


def _frei(ziel: Path, name: str) -> Path:
    p, i = ziel / name, 2
    while p.exists():
        p = ziel / f"{Path(name).stem} ({i}){Path(name).suffix}"
        i += 1
    return p


# ------------------------------------------------------------------ Zusätzliche Ablage der Belege (Ben, 19.12.2026)
# Eigene Belege kommen zusätzlich als Kopie in einen frei wählbaren Ordner (config belege_zusatzordner), darin
# <Organisation>/<Jahr_Auditname> wie in der Audit-Ablage. Es wird nur kopiert, nie verschoben oder überschrieben;
# liegt dieselbe Datei dort schon, entsteht keine zweite Kopie. Belege der Co-Auditoren werden nicht kopiert.

def zusatzordner() -> Path | None:
    s = str(config.load().get("belege_zusatzordner") or "").strip()
    return Path(s).expanduser() if s else None


def _zusatz_ziel(audit_id: str) -> Path | None:
    basis = zusatzordner()
    if not basis:
        return None
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if folder and folder.name:
        return basis / audits.safe_name(folder.parent.name) / audits.safe_name(folder.name)
    org = a["stammdaten"].get("Organisation") or a.get("name") or audit_id
    return basis / audits.safe_name(org)


def _gleich(a: Path, b: Path) -> bool:
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
        return a.read_bytes() == b.read_bytes()
    except OSError:
        return False


def _zusatz_kopieren(audit_id: str, p: Path, d: dict) -> None:
    """Beleg in die zusätzliche Ablage kopieren; Ergebnis (Pfad oder Fehler) steht danach im Eintrag."""
    ziel = _zusatz_ziel(audit_id)
    if not ziel or not p.is_file():
        return
    try:
        if not (zusatzordner() or ziel).is_dir():
            raise OSError("Ordner nicht erreichbar")
        ziel.mkdir(parents=True, exist_ok=True)
        q = next((x for x in [ziel / p.name] + sorted(ziel.glob(f"{p.stem} (*){p.suffix}")) if x.is_file() and _gleich(x, p)), None)
        if q is None:
            q = _frei(ziel, p.name)
            with open(p, "rb") as quelle, open(q, "xb") as kopie:   # nie überschreiben
                shutil.copyfileobj(quelle, kopie)
            shutil.copystat(str(p), str(q))
        d["zusatz_pfad"], d["zusatz_fehler"] = str(q), ""
    except OSError as e:
        d["zusatz_fehler"] = f"Nicht in die zusätzliche Ablage kopiert ({zusatzordner()}): {e}"


def _zusatz_faellig(b: dict) -> bool:
    return not b.get("co") and not b.get("zusatz_pfad")


def zusatz_nachholen(audit_id: str) -> dict:
    """Bisherige eigene Belege dieses Audits nachträglich in die zusätzliche Ablage kopieren."""
    if not zusatzordner():
        raise Fehler("Es ist noch keine zusätzliche Ablage für Belege eingestellt.")
    n = 0
    for b in _belege(audit_id):
        if not _zusatz_faellig(b):
            continue
        iid = b.pop("id")
        _zusatz_kopieren(audit_id, Path(b.get("pfad") or ""), b)
        _speichern(audit_id, iid, b)
        n += bool(b.get("zusatz_pfad"))
    with db.tx() as con:
        db.log(con, audit_id, "Belege zusätzlich abgelegt", f"{n} Beleg(e) nach {_zusatz_ziel(audit_id)} kopiert")
    return {"kopiert": n, **uebersicht(audit_id)}


def _verschieben(audit_id: str, p: Path, auditor: str) -> Path:
    """Datei in den Unterordner des Auditors verschieben (nur innerhalb der Ablage)."""
    ziel = _ordner_fuer(audit_id, auditor)
    if not p.is_file() or p.parent == ziel:
        return p
    ziel.mkdir(parents=True, exist_ok=True)
    neu = _frei(ziel, p.name)
    shutil.move(str(p), str(neu))
    return neu


def _liste(audit_id: str, kind: str) -> list[dict]:
    return [{**db.pj(r["data"], {}), "id": r["id"]} for r in db.conn().execute(
        "SELECT id, data FROM items WHERE audit_id=? AND kind=? ORDER BY id", (audit_id, kind))]


def reisen_sortiert(reisen: list[dict]) -> list[dict]:
    """Ben (18.12.2026): Reisen immer chronologisch – Datum, am selben Tag Hinweg vor Rückweg, dann Eingabereihenfolge.
    Reisen ohne Datum stehen am Ende."""
    rang = {"hin": 0, "rueck": 2}
    return sorted(reisen, key=lambda r: (str(r.get("datum") or "9999-99-99"), rang.get(r.get("richtung"), 1), r.get("id") or 0))


def _belege(audit_id: str) -> list[dict]:
    return _liste(audit_id, "beleg")


def _pfad(audit_id: str, b: dict) -> Path:
    return Path(b["pfad"])


# Zuordnung der Belegkategorien zu den Zeilen der Auditabrechnung (A00F208)
ZEILE = {"Hotel": "uebernachtung", "Bahn": "ticket", "Flug": "ticket", "Taxi": "sonstige", "Mietwagen": "sonstige",
         "Kraftstoff": "sonstige", "Parken": "sonstige", "ÖPNV": "sonstige", "Sonstiges": "sonstige", "Verpflegung": None}
ARTEN = {"strecke": "Reisestrecke (km)", "zeit": "Reisezeit (h)", "uebernachtung": "Übernachtung (netto)",
         "ticket": "Flug-/Bahnticket (netto)", "sonstige": "Sonstige Fahrt- und Nebenkosten (netto)"}


def _auditor_raten(text: str, team: list[str]) -> str:
    """Auditor aus Dateiname/Text: voller Name oder Nachname eindeutig."""
    t = (text or "").lower()
    treffer = [n for n in team if n.lower() in t]
    if len(treffer) == 1:
        return treffer[0]
    treffer = [n for n in team if n.split()[-1].lower() in t and len(n.split()[-1]) > 2]
    return treffer[0] if len(treffer) == 1 else ""


def _je_auditor(audit_id: str, sd: dict) -> dict:
    """Werte je Auditor: aus Reisen, Belegen und (vorrangig für Kosten) aus abgelegten Abrechnungen der Co-Auditoren."""
    team = auditoren(sd)
    leer = lambda: {"strecke": 0.0, "zeit": 0.0, "uebernachtung": 0.0, "naechte": 0, "ticket": 0.0, "sonstige": 0.0,
                    "belege": 0, "quelle": "app"}
    out = {n: leer() for n in team}
    for r in _liste(audit_id, "reise"):
        n = r.get("auditor")
        if n in out:
            f = 2 if r.get("hin_rueck", True) else 1
            out[n]["strecke"] += strecke(r) * f
            out[n]["zeit"] += zeit(r) * f
    co = {c.get("auditor"): c for c in _liste(audit_id, "coabrechnung") if c.get("auditor") in out}
    for b in _belege(audit_id):
        n = b.get("auditor")
        if n not in out:
            continue
        out[n]["belege"] += 1
        z = ZEILE.get(b.get("kategorie"))
        if n in co or not z or not isinstance(b.get("netto"), (int, float)):
            continue
        out[n][z] += b["netto"]
        if z == "uebernachtung":
            out[n]["naechte"] += int(b.get("naechte") or 1)
    for n, c in co.items():
        w = c.get("werte") or {}
        for k in ("uebernachtung", "ticket", "sonstige"):
            out[n][k] = float(w.get(k) or 0)
        out[n]["naechte"] = int(w.get("naechte") or 0)
        if not any(r.get("auditor") == n for r in _liste(audit_id, "reise")):
            out[n]["strecke"] = float(w.get("strecke") or 0)
            out[n]["zeit"] = float(w.get("zeit") or 0)
        out[n]["quelle"] = f"Abrechnung {c.get('name')}"
    ohne = ohne_kosten(audit_id)
    for n in out:
        if n in ohne:   # „keine Reisekosten angefallen“: nur die Bemerkung (Ben, 14.12.2026)
            out[n].update({"strecke": 0.0, "zeit": 0.0, "uebernachtung": 0.0, "naechte": 0, "ticket": 0.0, "sonstige": 0.0,
                           "quelle": "keine Reisekosten", "ohne_kosten": True})
        for k in ("strecke", "zeit", "uebernachtung", "ticket", "sonstige"):
            out[n][k] = round(out[n][k], 2)
        out[n]["netto"] = round(out[n]["uebernachtung"] + out[n]["ticket"] + out[n]["sonstige"], 2)
    return out


def ohne_kosten(audit_id: str) -> dict:
    """Auditor → Kommentar für Auditoren ohne Reisekosten (Kästchen im Auditorenteam)."""
    _, e = _einstellungen(audit_id)
    return {n: str(k or "") for n, k in (e.get("ohne_kosten") or {}).items()}


def ohne_kosten_setzen(audit_id: str, auditor: str, aktiv: bool, kommentar: str = "") -> dict:
    team = auditoren(audits.get_audit(audit_id)["stammdaten"])
    if auditor not in team:
        raise Fehler("Unbekannter Auditor.")
    _, e = _einstellungen(audit_id)
    ok = dict(e.get("ohne_kosten") or {})
    if aktiv:
        ok[auditor] = str(kommentar or "")
    else:
        ok.pop(auditor, None)
    e["ohne_kosten"] = ok
    _einstellungen_speichern(audit_id, e)
    return uebersicht(audit_id)


def ohne_kosten_bemerkung(audit_id: str, sd: dict) -> str:
    """„Kürzel: Kommentar“ je Auditor ohne Reisekosten – geht ins Bemerkungsfeld."""
    from . import planung
    kz = dict(planung._auditoren_kz(sd))
    ok = ohne_kosten(audit_id)
    return "\n".join(f"{kz.get(n, n)}: {k or 'keine Reisekosten angefallen'}" for n, k in ok.items() if n in auditoren(sd))


def auditzeit_bemerkung(audit_id: str, sd: dict) -> str:
    """Aufteilung der Auditzeit je Auditor, nur Gesamtergebnisse (Ben, 14.12.2026): Gesamtzeit laut Beauftragung
    (Audit inkl. Stufe 1 und V/N), verteilt im Verhältnis der geplanten Sessions je Auditor."""
    from . import planung

    def zahl(v):
        try:
            return float(str(v).replace(",", "."))
        except (TypeError, ValueError):
            return 0.0
    gesamt = sum(zahl(sd.get(f"Beauftragt_{k}{i}")) for k in ("Audit", "VN", "S1") for i in range(1, 5)
                 if str(sd.get(f"Standard{i}") or "").strip() not in ("", "---"))
    if not gesamt:
        gesamt = zahl(sd.get("Beauftragt_Auditzeit")) + zahl(sd.get("Beauftragt_VN"))
    team = planung._auditoren_kz(sd)
    minuten = {n: 0.0 for n, _ in team}
    for t in planung.tage(audit_id):
        for z in t.get("zeilen") or []:
            for k in planung._session_kuerzel(z, team):
                n = next((n for n, kz in team if kz == k), None)
                if n:
                    minuten[n] += zahl(z.get("dauer"))
    fmt = lambda x: f"{x:.1f}".replace(".", ",")
    summe = sum(minuten.values())
    if not gesamt and not summe:
        return ""
    if not gesamt:
        gesamt = summe / 60
    if summe:
        teile = [f"{n} {fmt(gesamt * m / summe)} h" for n, m in minuten.items() if m]
    else:
        teile = []
    return "Aufteilung der Auditzeit: " + ("; ".join(teile) + f" (gesamt {fmt(gesamt)} h)" if teile else f"gesamt {fmt(gesamt)} h")


def uebersicht(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    belege = _belege(audit_id)
    summen = {k: 0.0 for k in KATEGORIEN}
    anzahl = {k: 0 for k in KATEGORIEN}
    offen = 0
    for b in belege:
        k = b.get("kategorie") if b.get("kategorie") in summen else "Sonstiges"
        anzahl[k] += 1
        if isinstance(b.get("netto"), (int, float)):
            summen[k] += b["netto"]
        else:
            offen += 1
    dash = [{"kategorie": k, "anzahl": anzahl[k], "netto": round(summen[k], 2)} for k in KATEGORIEN if anzahl[k]]
    if hin_rueck_aufteilen(audit_id, sd):
        pass
    reisen = reisen_sortiert(_liste(audit_id, "reise"))
    for r in sorted(reisen, key=lambda x: -x["id"]):   # bisher eingetragene Strecken merken (neueste gilt)
        strecke_merken(r, nur_neu=True)
    je = _je_auditor(audit_id, sd)
    _, einst = _einstellungen(audit_id)
    return {"belege": belege, "kategorien": KATEGORIEN, "dashboard": dash,
            "gesamt_netto": round(sum(summen.values()), 2), "ohne_betrag": offen,
            "naechte": sum(int(b.get("naechte") or 1) for b in belege if b.get("kategorie") == "Hotel"),
            "reisen": reisen, "reise_km": round(sum(strecke(r) * (2 if r.get("hin_rueck", True) else 1) for r in reisen), 1),
            "reise_h": round(sum(zeit(r) * (2 if r.get("hin_rueck", True) else 1) for r in reisen), 2),
            "auditoren": auditoren(sd), "ich": ich(sd), "je_auditor": je,
            "gesamt": {k: round(sum(v[k] for v in je.values()), 2) for k in ("strecke", "zeit", "uebernachtung", "naechte", "ticket", "sonstige", "netto")},
            "coabrechnungen": _liste(audit_id, "coabrechnung"),
            "offen_zuordnen": [{"art": "beleg", "id": b["id"], "name": b["name"]} for b in belege if not b.get("auditor")]
                              + [{"art": "coabrechnung", "id": c["id"], "name": c["name"]} for c in _liste(audit_id, "coabrechnung") if not c.get("auditor")],
            "bemerkung": einst.get("bemerkung") if einst.get("bemerkung") is not None else auditzeit_bemerkung(audit_id, sd),
            "bemerkung_vorschlag": auditzeit_bemerkung(audit_id, sd),
            "ohne_kosten": ohne_kosten(audit_id), "ohne_kosten_bemerkung": ohne_kosten_bemerkung(audit_id, sd),
            "kuerzel": _kuerzel(sd), "auditordner": bool(_auditordner(audit_id)),
            "ki": ki.wahl("belege_auslesen"), "ki_reise": ki.wahl("reise_berechnen"), "routendienst": _routendienst(),
            "ablage": str(_ablage(audit_id)), "vorlage": str(vorlage_pfad(audit_id) or ""), "ausgabe": einst.get("ausgabe") or {},
            "vorlage_dauerhaft": bool(_app_kopie(audit_id)), "vorlage_zeit": einst.get("vorlage_zeit") or "",
            "eigene_zellen": len(einst.get("zellen") or {}), "stelle": form(audit_id)["stelle"],
            "formular": form(audit_id)["titel"],
            "zusatzordner": str(zusatzordner() or ""), "zusatz_ziel": str(_zusatz_ziel(audit_id) or ""),
            "zusatz_offen": sum(1 for b in belege if _zusatz_faellig(b)) if zusatzordner() else 0}


def _einstellungen(audit_id: str) -> tuple[int | None, dict]:
    r = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind='abrechnung' ORDER BY id LIMIT 1", (audit_id,)).fetchone()
    return (r["id"], db.pj(r["data"], {})) if r else (None, {})


def _einstellungen_speichern(audit_id: str, d: dict) -> None:
    iid, _ = _einstellungen(audit_id)
    with db.tx() as con:
        if iid is None:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, "abrechnung", db.j(d), 0, db.now(), db.now()))
        else:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), iid, audit_id))


def bemerkung_speichern(audit_id: str, text) -> dict:
    _, e = _einstellungen(audit_id)
    e["bemerkung"] = None if text is None else str(text)
    _einstellungen_speichern(audit_id, e)
    return uebersicht(audit_id)


def _auswerten(p: Path) -> dict:
    try:
        t = text_von(p)
    except Exception as e:
        return {"kategorie": kategorie_raten("", p.name), "fehler": f"Text nicht lesbar: {e}", "netto": None,
                "mwst": None, "brutto": None, "datum": "", "quelle": "lokal", "_text": ""}
    d = auslesen_text(t, p.name)
    if d["kategorie"] == "Hotel":
        h = hotel_lokal(t, d)
        if h and not h.get("pruefen"):
            d.update(h)
        else:
            k = _ki_auslesen(t, p.name)
            if k:
                d.update({x: v for x, v in k.items() if v not in (None, "") and x != "_ki"})
                d.update(_hotel_aus_ki(k, steuer_details(t)))
            elif h:
                d.update(h)
            else:   # weder Positionen noch KI: Gesamtbetrag stehen lassen, aber zur Prüfung kennzeichnen
                d.update(hotel_rechnen([], {"netto": d.get("netto"), "brutto": d.get("brutto")}, status=PRUEFEN,
                                       hinweis="Rechnungspositionen nicht erkannt – Frühstück bitte prüfen."))
                if d.get("netto") is None:
                    d["netto"] = d.get("original_netto")
        d["naechte"] = d.get("naechte") or naechte(t)
    elif d["netto"] is None:
        k = _ki_auslesen(t, p.name)
        if k:
            k.pop("_ki", None)
            d = {**d, **{x: v for x, v in k.items() if v not in (None, "")}}
            if k.get("kategorie") and k["kategorie"] != "Sonstiges":
                d["kategorie"] = k["kategorie"]
            if d["kategorie"] == "Hotel" and not d.get("naechte"):
                d["naechte"] = naechte(t)
    d["_text"] = t
    return d


def ablegen(audit_id: str, dateien: list[dict], auditor: str = "", co: bool = False) -> dict:
    """Belege ablegen. Eigene Belege gehören dem eingestellten Auditor („ich“); Belege der Co-Auditoren werden über
    Dateiname/Text zugeordnet – sonst bleiben sie offen und die Oberfläche fragt nach (Vorschau + Auswahl)."""
    a = audits.get_audit(audit_id)
    team = auditoren(a["stammdaten"])
    if auditor and auditor not in team:
        auditor = ""
    if not co and not auditor:
        auditor = ich(a["stammdaten"])
    neu, abgelehnt = [], []
    for f in dateien or []:
        name = Path(str(f.get("name") or "beleg")).name
        if Path(name).suffix.lower() not in ENDUNGEN or name.startswith("."):
            abgelehnt.append(name)
            continue
        ziel = _ordner_fuer(audit_id, auditor)
        ziel.mkdir(parents=True, exist_ok=True)
        p = _frei(ziel, name)
        with open(p, "xb") as fh:
            fh.write(base64.b64decode(f.get("daten") or ""))
        d = _auswerten(p)
        text = d.pop("_text", "")
        wer = auditor or _auditor_raten(f"{name}\n{text}", [n for n in team if n != ich(a["stammdaten"])] or team)
        if wer and wer != auditor:
            p = _verschieben(audit_id, p, wer)
        d = {"name": p.name, "pfad": str(p), "abgelegt": db.now(), "geprueft": False, "auditor": wer, "co": co, **d}
        if not co:
            _zusatz_kopieren(audit_id, p, d)
        with db.tx() as con:
            cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                              (audit_id, "beleg", db.j(d), 0, db.now(), db.now()))
            db.log(con, audit_id, "Beleg abgelegt", f"{p.name}: {d['kategorie']}, netto {d.get('netto')}, {wer or 'noch keinem Auditor zugeordnet'}")
        neu.append(cur.lastrowid)
    return {"neu": neu, "abgelehnt": abgelehnt, **uebersicht(audit_id)}


def _eintrag(audit_id: str, iid: int, kind: str = "beleg") -> dict:
    r = db.conn().execute("SELECT data FROM items WHERE id=? AND audit_id=? AND kind=?", (iid, audit_id, kind)).fetchone()
    if not r:
        raise Fehler("Eintrag nicht gefunden.", 404)
    return db.pj(r["data"], {})


def _speichern(audit_id: str, iid: int, d: dict) -> None:
    with db.tx() as con:
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), iid, audit_id))


def aendern(audit_id: str, iid: int, werte: dict) -> dict:
    d = _eintrag(audit_id, iid)
    for k in ("netto", "mwst", "brutto"):
        if k in werte:
            v = werte[k]
            d[k] = None if v in (None, "") else (_betrag(str(v)) if isinstance(v, str) else round(float(v), 2))
    if "kategorie" in werte and werte["kategorie"] in KATEGORIEN:
        d["kategorie"] = werte["kategorie"]
        if d["kategorie"] == "Hotel" and not d.get("naechte"):
            d["naechte"] = 1
    if "naechte" in werte:
        try:
            d["naechte"] = max(1, int(werte["naechte"]))
        except (TypeError, ValueError):
            pass
    for k in ("datum", "beschreibung"):
        if k in werte:
            d[k] = str(werte[k] or "")
    if "fruehstueck_brutto" in werte:   # Frühstücksanteil von Hand (z. B. bei „Manuelle Prüfung erforderlich“)
        v = werte["fruehstueck_brutto"]
        fb = 0.0 if v in (None, "") else (_betrag(str(v)) if isinstance(v, str) else round(float(v), 2))
        if fb is None:
            raise Fehler("Frühstücksanteil: bitte einen Betrag wie 29,00 eingeben.")
        try:
            satz = float(str(werte.get("fruehstueck_satz") or d.get("fruehstueck_satz") or 19).replace(",", "."))
        except ValueError:
            satz = 19.0
        if d.get("original_brutto") is None:
            d["original_brutto"] = d.get("brutto")
            d["original_netto"] = d.get("netto")
            d["original_mwst"] = d.get("mwst")
        if d.get("original_brutto") is None or d.get("original_netto") is None:
            raise Fehler("Bitte zuerst Netto und Brutto der Originalrechnung eintragen.")
        d["fruehstueck_satz"] = satz
        d["abzug"] = [{"bezeichnung": "Frühstück (von Hand)", "satz": satz, "brutto": fb, "netto": _netto(fb, satz)}] if fb else []
        d["abzug_brutto"], d["abzug_netto"] = fb, _netto(fb, satz)
        d["brutto"] = round(d["original_brutto"] - fb, 2)
        d["netto"] = round(d["original_netto"] - d["abzug_netto"], 2)
        d["mwst"] = round(d["brutto"] - d["netto"], 2)
        d["status"], d["pruefen"], d["hinweis"] = "Frühstück von Hand geprüft", False, ""
        fruehstueck_anwenden(d)
    if "fruehstueck_abziehen" in werte:   # Schalter Frühstück abziehen Ja/Nein (Ben, 21.12.2026)
        d["fruehstueck_abziehen"] = werte["fruehstueck_abziehen"] not in (False, "nein", "false", "0", 0)
        fruehstueck_anwenden(d)
    if "geprueft" in werte:
        d["geprueft"] = bool(werte["geprueft"])
    if "auditor" in werte:
        team = auditoren(audits.get_audit(audit_id)["stammdaten"])
        if werte["auditor"] in team:
            d["auditor"] = werte["auditor"]
            d["pfad"] = str(_verschieben(audit_id, Path(d["pfad"]), d["auditor"]))
            d["name"] = Path(d["pfad"]).name
    if ("netto" in werte or "brutto" in werte) and d.get("netto") is not None and d.get("brutto") is not None and "mwst" not in werte:
        d["mwst"] = round(d["brutto"] - d["netto"], 2)
    if any(k in werte for k in ("netto", "mwst", "brutto", "kategorie")):
        d["quelle"] = "hand"
    _speichern(audit_id, iid, d)
    return uebersicht(audit_id)


def fruehstueck_anwenden(d: dict) -> dict:
    """Hotelbeleg: Frühstück abziehen (Standard) oder die Originalrechnung voll abrechnen (Schalter „Nein“).
    Der erkannte Frühstücksanteil bleibt in beiden Fällen gespeichert."""
    if d.get("kategorie") != "Hotel":
        return d
    if d.get("original_brutto") is None and d.get("brutto") is not None:
        d["original_brutto"], d["original_netto"], d["original_mwst"] = d.get("brutto"), d.get("netto"), d.get("mwst")
    ob, on = d.get("original_brutto"), d.get("original_netto")
    if ob is None or on is None:
        return d
    if d.get("fruehstueck_abziehen", True):
        d["brutto"] = round(ob - (d.get("abzug_brutto") or 0), 2)
        d["netto"] = round(on - (d.get("abzug_netto") or 0), 2)
        if d.get("status") == "Frühstück nicht abgezogen":
            d["status"] = "Frühstück herausgerechnet" if d.get("abzug") else "ohne Frühstück"
    else:
        d["brutto"], d["netto"] = ob, on
        if not d.get("pruefen"):
            d["status"] = "Frühstück nicht abgezogen"
    d["mwst"] = round(d["brutto"] - d["netto"], 2)
    return d


def neu_auslesen(audit_id: str, iid: int) -> dict:
    d = _eintrag(audit_id, iid)
    p = Path(d["pfad"])
    if not p.is_file():
        raise Fehler("Die Belegdatei ist nicht mehr vorhanden.", 404)
    neu = _auswerten(p)
    neu.pop("_text", None)
    d = {**d, **neu}
    if d.get("fruehstueck_abziehen") is False:   # Wahl des Schalters bleibt beim neuen Auslesen erhalten
        fruehstueck_anwenden(d)
    _speichern(audit_id, iid, d)
    return uebersicht(audit_id)


def _wegraeumen(audit_id: str, p: Path) -> None:
    if not p.is_file():
        return
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    basis = folder / audits.MANAGED_DIR if folder and folder.is_dir() and audits.inside(folder, p) else _ablage(audit_id)
    ziel = basis / "entfernt" / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    ziel.mkdir(parents=True, exist_ok=True)
    db.verschieben(audit_id, p, ziel / p.name)


def entfernen(audit_id: str, iid: int, kind: str = "beleg") -> dict:
    """Aus der Abrechnung nehmen; die Datei wird nach „entfernt“ verschoben, nicht gelöscht."""
    d = _eintrag(audit_id, iid, kind)
    if d.get("pfad"):
        _wegraeumen(audit_id, Path(d["pfad"]))
    with db.tx() as con:
        con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind=?", (iid, audit_id, kind))
        db.log(con, audit_id, "Aus der Abrechnung entfernt", d.get("name") or f"{d.get('start')} → {d.get('ziel')}")
    return uebersicht(audit_id)


def datei(audit_id: str, iid: int, kind: str = "beleg") -> Path:
    d = _eintrag(audit_id, iid, kind)
    p = Path(d.get("pfad") or "")
    if not p.is_file():
        raise Fehler("Die Datei ist nicht mehr vorhanden.", 404)
    return p


# ------------------------------------------------------------------ Reisen (Ben, 14.12.2026)

SCHEMA_REISE = {"type": "object", "additionalProperties": False,
                "required": ["km", "fahrzeit_min", "verkehr", "aufschlag_prozent", "aufschlag_km_prozent", "begruendung"],
                "properties": {"km": {"type": "number"}, "fahrzeit_min": {"type": "number"}, "verkehr": {"type": "string"},
                               "aufschlag_prozent": {"type": "number"}, "aufschlag_km_prozent": {"type": "number"},
                               "begruendung": {"type": "string"}}}
SCHEMA_VERKEHR = {"type": "object", "additionalProperties": False,
                  "required": ["verkehr", "aufschlag_prozent", "aufschlag_km_prozent", "begruendung"],
                  "properties": {"verkehr": {"type": "string"}, "aufschlag_prozent": {"type": "number"},
                                 "aufschlag_km_prozent": {"type": "number"}, "begruendung": {"type": "string"}}}


def _q(x: float) -> float:
    return round(x * 4) / 4


def km_auf(x) -> float:
    """Ben (14.12.2026): Kilometer immer auf volle km aufrunden."""
    return float(math.ceil(float(x or 0) - 1e-6))


def h_auf(x) -> float:
    """Ben (14.12.2026): Reisezeit immer auf volle halbe Stunden aufrunden (30-Minuten-Schritte)."""
    return math.ceil(float(x or 0) * 2 - 1e-6) / 2


def zeit(r: dict) -> float:
    """Reisezeit einfach inkl. Aufschlag, auf halbe Stunden aufgerundet."""
    return h_auf(r.get("reisezeit_h"))


def reise_ergebnis(km, fahrzeit_min, aufschlag_km=0.0, aufschlag_zeit=0.0) -> dict:
    """Strecke und Reisezeit einfach, jeweils inkl. Aufschlag (Ben, 14.12.2026: in die Abrechnung immer inkl. Aufschlag)."""
    km, fz = float(km or 0), float(fahrzeit_min or 0)
    return {"strecke_km": km_auf(km * (1 + float(aufschlag_km or 0) / 100)),
            "reisezeit_h": h_auf(fz * (1 + float(aufschlag_zeit or 0) / 100) / 60)}


def strecke(r: dict) -> float:
    """Reisestrecke einfach inkl. Aufschlag (ältere Einträge ohne Aufschlag auf die Strecke: km)."""
    if r.get("strecke_km") is not None:
        return km_auf(r.get("strecke_km"))
    return km_auf(float(r.get("km") or 0) * (1 + float(r.get("aufschlag_km_prozent") or 0) / 100))


def _routendienst() -> str:
    from . import route
    return route.dienst()


# Ben (16.12.2026): Dieselbe Strecke (auch in Gegenrichtung) muss immer dasselbe Ergebnis haben. Jede übernommene Reise
# wird je Strecke gemerkt (Datenordner/routen.json); „Berechnen“ liefert danach die gemerkten Werte.
_ROUTEN_FELDER = ("km", "fahrzeit_min", "aufschlag_prozent", "aufschlag_km_prozent", "strecke_km", "reisezeit_h", "verkehr",
                  "begruendung", "quelle")


def _ort_key(x: str) -> str:
    t = str(x or "").lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("str.", "strasse"), ("straße", "strasse")):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "", t)


def strecken_key(a: str, b: str) -> str:
    return "|".join(sorted((_ort_key(a), _ort_key(b))))


def _routen_datei() -> Path:
    return config.data_dir() / "routen.json"


def _routen() -> dict:
    import json
    try:
        d = json.loads(_routen_datei().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def strecke_merken(r: dict, nur_neu: bool = False) -> None:
    import json
    if not r.get("start") or not r.get("ziel") or r.get("strecke_km") in (None, ""):
        return
    k = strecken_key(r["start"], r["ziel"])
    if not k.strip("|"):
        return
    d = _routen()
    if nur_neu and k in d:
        return
    d[k] = {**{f: r.get(f) for f in _ROUTEN_FELDER if r.get(f) not in (None, "")}, "am": db.now()}
    try:
        _routen_datei().write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def strecke_gemerkt(start: str, ziel: str) -> dict | None:
    return _routen().get(strecken_key(start, ziel))


def reise_berechnen(start: str, ziel: str, datum: str = "", uhrzeit: str = "", dienst: str = "", neu: bool = False) -> dict:
    """Strecke und Fahrzeit aus einem Routendienst (Apple Karten oder OpenStreetMap, einmalig von Ben gewählt), die KI
    (Einsatzfall reise_berechnen) nur für übliche Verkehrslage und Aufschläge. Mit „nur KI-Schätzung“ schätzt die KI
    alles. Nur Vorschlag – gespeichert wird erst, was Ben im Fenster übernimmt."""
    from . import route
    start, ziel = str(start or "").strip(), str(ziel or "").strip()
    if not start or not ziel:
        raise Fehler("Bitte Start und Ziel angeben.")
    g = None if neu else strecke_gemerkt(start, ziel)
    if g and g.get("strecke_km") is not None:
        return {"start": start, "ziel": ziel, "km": g.get("km", g["strecke_km"]), "fahrzeit_min": g.get("fahrzeit_min", 0),
                "aufschlag_prozent": g.get("aufschlag_prozent", 0), "aufschlag_km_prozent": g.get("aufschlag_km_prozent", 0),
                "strecke_km": g["strecke_km"], "reisezeit_h": g.get("reisezeit_h", 0),
                "verkehr": str(g.get("verkehr") or ""), "begruendung": str(g.get("begruendung") or ""),
                "quelle": f"Gemerkte Strecke (zuletzt übernommen am {str(g.get('am') or '')[:10]})", "dienst": "gemerkt",
                "gefunden": "", "ki_aufschlag": False, "gemerkt": True}
    dienst = dienst if dienst in route.DIENSTE else route.dienst()
    if not dienst:
        return {"waehlen": True, "dienste": route.DIENSTE, "apple": route.apple_moeglich()}
    kiwahl = ki.wahl("reise_berechnen")
    ki_bereit = kiwahl != "aus" and bool(ki.status("reise_berechnen").get("bereit"))
    basis = ki.prompt("reise_berechnen") or "Ermittle die Strecke mit dem Auto."
    zeit = (f"\nReisetag: {datum}" if datum else "") + (f"\nAbfahrt: {uhrzeit}" if uhrzeit else "")
    if dienst == "ki":
        if not ki_bereit:
            raise Fehler("Für „Reise berechnen“ ist keine KI bereit (Seite Prompts). Bitte Entfernung und Zeit von Hand eintragen.")
        p = (basis + f"\n\nStart: {start}\nZiel: {ziel}" + zeit
             + "\nAntworte mit: km (einfache Strecke, Auto, schnellste übliche Route), fahrzeit_min (ohne Verkehr), verkehr "
               "(übliche Verkehrslage, kurz), aufschlag_prozent (Zuschlag auf die Fahrzeit), aufschlag_km_prozent (Zuschlag auf "
               "die Strecke für übliche Umleitungen/Baustellen, meist 0–10), begruendung (Route in einem Satz).")
        r = ki.frage(ki.system(), p, "reise_berechnen", SCHEMA_REISE)
        try:
            km, fz = round(float(r.get("km")), 1), float(r.get("fahrzeit_min"))
        except (TypeError, ValueError, AttributeError):
            raise Fehler("Die KI hat keine verwertbare Strecke geliefert – bitte von Hand eintragen.")
        quelle, gefunden = f"Schätzung der KI ({kiwahl}) – ungenau", ""
    else:
        try:
            rt = route.berechnen(start, ziel, dienst)
        except route.RoutenFehler as e:
            raise Fehler(f"{route.DIENSTE[dienst]}: {e}")
        km, fz = rt["km"], float(rt["fahrzeit_min"])
        quelle = route.DIENSTE[dienst]
        gefunden = " → ".join(x for x in (rt.get("start_gefunden"), rt.get("ziel_gefunden")) if x)
        r = {}
        if ki_bereit:
            p = (basis + f"\n\nStart: {start}\nZiel: {ziel}" + zeit
                 + f"\nDie Route ist bereits berechnet ({quelle}): {km} km, reine Fahrzeit {round(fz)} min. Diese Werte NICHT "
                   "ändern. Antworte nur mit: verkehr (übliche Verkehrslage auf dieser Strecke zu dieser Zeit, kurz), "
                   "aufschlag_prozent (Zuschlag auf die Fahrzeit für die übliche Verkehrslage), aufschlag_km_prozent (Zuschlag "
                   "auf die Strecke für übliche Umleitungen/Baustellen, meist 0–10), begruendung (ein Satz).")
            try:
                r = ki.frage(ki.system(), p, "reise_berechnen", SCHEMA_VERKEHR) or {}
            except Exception:
                r = {}

    def pz(v):
        try:
            return max(0.0, min(100.0, float(v or 0)))
        except (TypeError, ValueError):
            return 0.0
    auf, auf_km = pz(r.get("aufschlag_prozent")), pz(r.get("aufschlag_km_prozent"))
    return {"start": start, "ziel": ziel, "km": km, "fahrzeit_min": round(fz), "aufschlag_prozent": round(auf),
            "aufschlag_km_prozent": round(auf_km), **reise_ergebnis(km, fz, auf_km, auf),
            "verkehr": str(r.get("verkehr") or ""), "begruendung": str(r.get("begruendung") or ""),
            "quelle": quelle, "dienst": dienst, "gefunden": gefunden,
            "ki_aufschlag": bool(r) if dienst != "ki" else True}


def routendienst_setzen(d: str) -> dict:
    from . import route
    if d not in route.DIENSTE:
        raise Fehler("Unbekannter Routendienst.")
    config.save({"routendienst": d})
    return {"routendienst": d}


def _rueckweg(r: dict, sd: dict) -> dict:
    """Rückweg zu einer Hinfahrt: Start und Ziel getauscht, gleiche Werte; Datum = letzter Audittag, wenn später."""
    bis = str(sd.get("Bis") or "")[:10]
    datum = r.get("datum") or ""
    return {**{k: v for k, v in r.items() if k != "id"}, "start": r["ziel"], "ziel": r["start"], "hin_rueck": False,
            "richtung": "rueck", "datum": bis if bis and str(datum) < bis else datum}


def hin_rueck_aufteilen(audit_id: str, sd: dict) -> int:
    """Bestehende Einträge „Hin- und Rückfahrt“ einmalig in Hin- und Rückweg aufteilen (Summen bleiben gleich)."""
    n = 0
    for r in _liste(audit_id, "reise"):
        if not r.get("hin_rueck", True) or not r.get("start") or not r.get("ziel"):
            continue
        iid = r.pop("id")
        r["hin_rueck"], r["richtung"] = False, "hin"
        rueck = _rueckweg(r, sd)
        with db.tx() as con:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind='reise'", (db.j(r), db.now(), iid, audit_id))
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, "reise", db.j(rueck), 0, db.now(), db.now()))
        n += 1
    return n


def reise_speichern(audit_id: str, d: dict, iid: int | None = None) -> dict:
    a = audits.get_audit(audit_id)
    team = auditoren(a["stammdaten"])

    def zahl(v):
        try:
            return round(float(str(v).replace(",", ".")), 2)
        except (TypeError, ValueError):
            return 0.0
    alt = _eintrag(audit_id, iid, "reise") if iid else {}
    r = {**alt}
    for k in ("datum", "start", "ziel", "verkehr", "begruendung", "quelle"):
        if k in d:
            r[k] = str(d[k] or "")
    for k in ("km", "reisezeit_h", "fahrzeit_min", "aufschlag_prozent", "aufschlag_km_prozent", "strecke_km"):
        if k in d:
            r[k] = zahl(d[k])
    if "strecke_km" not in d and ("km" in d or "aufschlag_km_prozent" in d):
        r["strecke_km"] = (r.get("km") or 0) * (1 + (r.get("aufschlag_km_prozent") or 0) / 100)
    if r.get("strecke_km") is not None:
        r["strecke_km"] = km_auf(r["strecke_km"])
    if r.get("reisezeit_h") is not None:
        r["reisezeit_h"] = h_auf(r["reisezeit_h"])
    if "hin_rueck" in d:
        r["hin_rueck"] = bool(d["hin_rueck"])
    r.setdefault("hin_rueck", True)
    if "auditor" in d:
        r["auditor"] = d["auditor"] if d["auditor"] in team else ich(a["stammdaten"])
    r.setdefault("auditor", ich(a["stammdaten"]))
    if not r.get("start") or not r.get("ziel"):
        raise Fehler("Bitte Start und Ziel angeben.")
    rueck = None
    if r.get("hin_rueck"):   # Ben (16.12.2026): Hin- und Rückweg als zwei getrennte Fahrten
        r["hin_rueck"] = False
        r["richtung"] = "hin"
        rueck = _rueckweg(r, a["stammdaten"])
    strecke_merken(r)
    with db.tx() as con:
        if rueck:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, "reise", db.j(rueck), 0, db.now(), db.now()))
        if iid:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind='reise'", (db.j(r), db.now(), iid, audit_id))
        else:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, "reise", db.j(r), 0, db.now(), db.now()))
        db.log(con, audit_id, "Reise gespeichert", f"{r['start']} → {r['ziel']}: {strecke(r)} km, {r.get('reisezeit_h')} h inkl. Aufschlag ({r['auditor']})")
    return uebersicht(audit_id)


# ------------------------------------------------------------------ Abrechnungen der Co-Auditoren

COLS = ["J", "K", "L", "M", "N"]
ZEILEN = {"strecke": range(7, 11), "zeit": range(11, 17), "uebernachtung": range(17, 21), "ticket": range(21, 25), "sonstige": range(25, 29)}
BLATT = "Auftragsinfo_RK Hinweis"
BLATT_KM = "Standorte Km_Zeit"

# Abrechnungsformular je Zertifizierungsstelle (Ben, 16.12.2026: bei DQS die „S5_F050 Reisekosten-Aufstellung
# externe Auditoren“ aus dem DQS-Vorlagenordner; ausgefüllt direkt im Auditordner abgelegt)
FORM = {
    "TNC": {"stelle": "TNC", "blatt": BLATT, "muster": r"(auditabrechnung|a00f208)", "name": "Auditabrechnung",
            "vorlage_name": "A00F208 - Auditabrechnung", "app_ordner": "vorlagen-abrechnung", "erste_spalte": 2,
            "titel": "Auditabrechnung (A00F208)"},
    "DQS": {"stelle": "DQS", "blatt": "RK-Aufstellung", "muster": r"(s5[ _-]?f050|reisekosten-?\s?aufstellung)",
            "name": "Reisekostenaufstellung", "vorlage_name": "S5_F050_Reisekosten-Aufstellung",
            "app_ordner": "vorlagen-abrechnung-dqs", "erste_spalte": 1,
            "titel": "Reisekostenaufstellung (S5_F050)"},
}


def form(audit_id: str | None) -> dict:
    if not audit_id:
        return FORM["TNC"]
    try:
        return FORM.get(audits.stelle_von(audit_id), FORM["TNC"])
    except Exception:
        return FORM["TNC"]


def _zahl(v) -> float:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    b = _betrag(str(v or "").strip()) if str(v or "").strip() else None
    return b or 0.0


def excel_lesen(roh: bytes) -> list[dict]:
    """Abrechnung im Format A00F208 lesen: je Auditor-Spalte (Namen aus C10–C14) Summen der Zeilen."""
    import openpyxl
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(io.BytesIO(roh), data_only=True)
    ws = wb[BLATT] if BLATT in wb.sheetnames else wb.worksheets[0]
    out = []
    for i, col in enumerate(COLS):
        name = str(ws[f"C{10 + i}"].value or ws[f"{col}6"].value or "").strip()
        w = {k: round(sum(_zahl(ws[f"{col}{z}"].value) for z in zeilen), 2) for k, zeilen in ZEILEN.items()}
        w["naechte"] = sum(1 for z in ZEILEN["uebernachtung"] if _zahl(ws[f"{col}{z}"].value))
        if name and any(w[k] for k in ZEILEN):
            out.append({"name_in_datei": name, "werte": w})
    return out


SCHEMA_ABR = {"type": "object", "additionalProperties": False, "required": ["auditoren"],
              "properties": {"auditoren": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False,
                  "required": ["name", "strecke", "zeit", "uebernachtung", "naechte", "ticket", "sonstige"],
                  "properties": {"name": {"type": "string"}, "strecke": {"type": "number"}, "zeit": {"type": "number"},
                                 "uebernachtung": {"type": "number"}, "naechte": {"type": "number"},
                                 "ticket": {"type": "number"}, "sonstige": {"type": "number"}}}}}}


def pdf_lesen(text: str) -> list[dict]:
    if ki.wahl("belege_auslesen") == "aus" or not ki.status("belege_auslesen").get("bereit"):
        return []
    p = ("Die folgende Auditabrechnung (Reisekosten eines Audits) stammt von einem Co-Auditor. Lies je Auditor ab: "
         "Reisestrecke in km (Summe), Reisezeit in Stunden (Summe), Übernachtungskosten netto in Euro und Anzahl der "
         "Übernachtungen, Flug-/Bahntickets netto, sonstige Fahrt- und Nebenkosten netto. Nur Werte, die in der Abrechnung "
         "stehen; fehlende als 0.\n\n" + text[:15000])
    try:
        r = ki.frage(ki.system(), p, "belege_auslesen", SCHEMA_ABR)
    except Exception as e:
        print(f"Abrechnung per KI lesen: {e}")
        return []
    out = []
    for x in (r or {}).get("auditoren") or []:
        w = {k: round(_zahl(x.get(k)), 2) for k in ("strecke", "zeit", "uebernachtung", "ticket", "sonstige")}
        w["naechte"] = int(_zahl(x.get("naechte")))
        out.append({"name_in_datei": str(x.get("name") or ""), "werte": w})
    return out


def co_abrechnung_ablegen(audit_id: str, dateien: list[dict]) -> dict:
    a = audits.get_audit(audit_id)
    team = auditoren(a["stammdaten"])
    mein = ich(a["stammdaten"])
    neu, hinweise = [], []
    for f in dateien or []:
        name = Path(str(f.get("name") or "abrechnung")).name
        ext = Path(name).suffix.lower()
        roh = base64.b64decode(f.get("daten") or "")
        if ext in (".xlsx", ".xlsm"):
            try:
                teile = excel_lesen(roh)
            except Exception as e:
                hinweise.append(f"{name}: nicht lesbar ({e})")
                teile = []
        elif ext == ".pdf":
            ziel = _ordner_fuer(audit_id, "")
            ziel.mkdir(parents=True, exist_ok=True)
            tmp = _frei(ziel, name)
            with open(tmp, "xb") as fh:
                fh.write(roh)
            try:
                teile = pdf_lesen(text_von(tmp))
            except Exception as e:
                hinweise.append(f"{name}: Text nicht lesbar ({e})")
                teile = []
            tmp.unlink()
            if not teile:
                hinweise.append(f"{name}: Werte bitte von Hand eintragen (keine KI eingestellt oder nichts erkannt).")
        elif ext in ENDUNGEN:   # versehentlich ein Beleg in diesem Feld
            r = ablegen(audit_id, [f], co=True)
            neu += r["neu"]
            continue
        else:
            hinweise.append(f"{name}: Format nicht unterstützt (Excel oder PDF).")
            continue
        teile = [t for t in teile if t["name_in_datei"] != mein] or teile or [{"name_in_datei": "", "werte": {}}]
        for t in teile:
            wer = t["name_in_datei"] if t["name_in_datei"] in team else _auditor_raten(f"{t['name_in_datei']} {name}", [n for n in team if n != mein] or team)
            ziel = _ordner_fuer(audit_id, wer)
            ziel.mkdir(parents=True, exist_ok=True)
            p = _frei(ziel, name)
            with open(p, "xb") as fh:
                fh.write(roh)
            d = {"name": p.name, "pfad": str(p), "auditor": wer, "name_in_datei": t["name_in_datei"], "werte": t.get("werte") or {},
                 "abgelegt": db.now(), "format": ext.lstrip(".")}
            with db.tx() as con:
                cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                                  (audit_id, "coabrechnung", db.j(d), 0, db.now(), db.now()))
                db.log(con, audit_id, "Abrechnung eines Co-Auditors abgelegt", f"{p.name} → {wer or 'noch nicht zugeordnet'}")
            neu.append(cur.lastrowid)
            break   # eine Datei = ein Co-Auditor
    return {"neu": neu, "hinweise": hinweise, **uebersicht(audit_id)}


def co_aendern(audit_id: str, iid: int, werte: dict) -> dict:
    d = _eintrag(audit_id, iid, "coabrechnung")
    team = auditoren(audits.get_audit(audit_id)["stammdaten"])
    if werte.get("auditor") in team:
        d["auditor"] = werte["auditor"]
        d["pfad"] = str(_verschieben(audit_id, Path(d["pfad"]), d["auditor"]))
        d["name"] = Path(d["pfad"]).name
    w = dict(d.get("werte") or {})
    for k in ("strecke", "zeit", "uebernachtung", "naechte", "ticket", "sonstige"):
        if k in werte:
            w[k] = _zahl(werte[k]) if k != "naechte" else int(_zahl(werte[k]))
    d["werte"] = w
    _speichern(audit_id, iid, d)
    return uebersicht(audit_id)


# ------------------------------------------------------------------ Excel A00F208 ausfüllen

def vorlage_pfad(audit_id: str | None = None) -> Path | None:
    """Abrechnungsvorlage: zuerst im Auditordner (Dokumentenordner des Audits), dann im Vorlagenordner, dann in der App."""
    F = form(audit_id)
    muster = re.compile(F["muster"], re.I)
    kand = []
    if audit_id:
        _, e = _einstellungen(audit_id)
        f0 = _auditordner(audit_id)
        if e.get("vorlage") and f0 and (f0 / e["vorlage"]).is_file():   # in der Auditabrechnung abgelegt (Ben, 14.12.2026)
            kand.append(f0 / e["vorlage"])
        kopie = _app_kopie(audit_id)
        if kopie:   # dauerhaft in der App hinterlegt (Ben, 14.12.2026: Vorlage war im Auditordner nicht mehr da)
            if e.get("vorlage") and f0 and not (f0 / e["vorlage"]).exists():
                try:   # im Auditordner wiederherstellen (nur wenn dort nichts liegt)
                    with open(f0 / e["vorlage"], "xb") as fh:
                        fh.write(kopie.read_bytes())
                    kand.append(f0 / e["vorlage"])
                except OSError:
                    kand.append(kopie)
            else:
                kand.append(kopie)
        folder = audits.audit_folder(audits.get_audit(audit_id))
        if folder and folder.is_dir():
            kand += [p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in (".xlsx", ".xlsm") and muster.search(p.name)
                     and not p.name.startswith(("~$", ".")) and audits.MANAGED_DIR not in p.parts and UNTERORDNER not in p.relative_to(folder).parts[:-1]
                     and audits.VORHERIGE_AUDITS not in p.relative_to(folder).parts[:1]]   # Unterlagen früherer Jahre nicht
    try:
        root = audits.template_root(F["stelle"])
        if root.is_dir():
            kand += sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".xlsx", ".xlsm") and muster.search(p.name)
                           and not p.name.startswith(("~$", ".")))
    except Exception:
        pass
    eigene = config.data_dir() / F["app_ordner"]
    if eigene.is_dir():
        kand += sorted(p for p in eigene.iterdir() if p.suffix.lower() in (".xlsx", ".xlsm"))
    if F["stelle"] == "DQS":   # ausgefüllte Reisekostenaufstellung im Auditordner ist keine Vorlage
        kand = [k for k in kand if not k.name.startswith(F["name"] + " - ")]
    return kand[0] if kand else None


def vorlage_ablegen(datei: dict) -> dict:
    name = Path(str(datei.get("name") or "")).name
    if Path(name).suffix.lower() not in (".xlsx", ".xlsm"):
        raise Fehler("Bitte die Excel-Vorlage der Auditabrechnung (.xlsx/.xlsm) ablegen.")
    roh = base64.b64decode(datei.get("daten") or "")
    try:
        _blatt_pfad(roh, BLATT)
    except Exception:
        raise Fehler(f"In der Datei fehlt das Blatt „{BLATT}“ – ist das die Auditabrechnung (A00F208)?")
    ziel = config.data_dir() / "vorlagen-abrechnung"
    ziel.mkdir(parents=True, exist_ok=True)
    for alt in ziel.glob("*.xls*"):
        from . import wordsync
        wordsync.backup_file(alt, ziel / "sicherungen", alt.name)
        alt.unlink()
    p = ziel / f"Auditabrechnung{Path(name).suffix.lower()}"
    p.write_bytes(roh)
    return {"vorlage": str(p)}


def _app_ordner(audit_id: str) -> Path:
    return config.data_dir() / "vorlagen-abrechnung" / "audits" / audit_id


def _app_kopie(audit_id: str) -> Path | None:
    d = _app_ordner(audit_id)
    if not d.is_dir():
        return None
    l = sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in (".xlsx", ".xlsm"))
    return l[0] if l else None


def _auditordner(audit_id: str) -> Path | None:
    try:
        f = audits.audit_folder(audits.get_audit(audit_id))
    except Exception:
        return None
    return f if f and f.is_dir() else None


def _kuerzel(sd: dict) -> dict:
    from . import planung
    return dict(planung._auditoren_kz(sd))


def vorlage_ablegen_audit(audit_id: str, datei: dict) -> dict:
    """Excel-Vorlage der Auditabrechnung für dieses Audit: wird im Auditordner abgelegt und dort verwendet.
    Eine vorhandene Datei gleichen Namens wird vorher gesichert (nichts still überschreiben)."""
    name = Path(str(datei.get("name") or "")).name
    F = form(audit_id)
    if Path(name).suffix.lower() not in (".xlsx", ".xlsm"):
        raise Fehler("Bitte die Excel-Vorlage der Auditabrechnung (.xlsx/.xlsm) ablegen.")
    roh = base64.b64decode(datei.get("daten") or "")
    try:
        _blatt_pfad(roh, F["blatt"])
    except Exception:
        raise Fehler(f"In der Datei fehlt das Blatt „{F['blatt']}“ – ist das die {F['titel']}?")
    folder = _auditordner(audit_id)
    if not folder:
        raise Fehler("Bitte zuerst den Auditordner anlegen – die Vorlage wird dort abgelegt.", 409)
    if not re.search(F["muster"], name, re.I):
        name = f"{F['vorlage_name']}{Path(name).suffix.lower()}"
    ziel = folder / name
    with audits.audit_lock(audit_id):
        if ziel.exists():
            if ziel.read_bytes() != roh:
                from . import wordsync
                if wordsync.lock_file(ziel):
                    raise Fehler(f"{ziel.name} ist geöffnet – bitte in Excel schließen und erneut versuchen.", 409)
                wordsync.backup_file(ziel, folder / audits.MANAGED_DIR / "sicherungen", ziel.name)
                ziel.write_bytes(roh)
        else:
            with open(ziel, "xb") as fh:
                fh.write(roh)
        # zusätzlich dauerhaft in der App (je Audit; und als allgemeine Vorlage, solange es keine gibt)
        app = _app_ordner(audit_id)
        app.mkdir(parents=True, exist_ok=True)
        for alt in app.glob("*.xls*"):
            alt.unlink()
        (app / ziel.name).write_bytes(roh)
        eigene = config.data_dir() / F["app_ordner"]
        eigene.mkdir(parents=True, exist_ok=True)
        if not any(eigene.glob("*.xls*")):
            (eigene / f"{F['name']}{ziel.suffix.lower()}").write_bytes(roh)
        _, e = _einstellungen(audit_id)
        e["vorlage"] = ziel.name
        e["vorlage_zeit"] = db.now()
        _einstellungen_speichern(audit_id, e)
        with db.tx() as con:
            db.log(con, audit_id, "Vorlage Auditabrechnung abgelegt", ziel.name)
    return uebersicht(audit_id)


NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _blatt_pfad(roh: bytes, titel: str) -> str:
    import zipfile
    from lxml import etree
    with zipfile.ZipFile(io.BytesIO(roh)) as z:
        wb = etree.fromstring(z.read("xl/workbook.xml"))
        rels = etree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    rid = next(s.get(NS_R + "id") for s in wb.iter(NS + "sheet") if s.get("name") == titel)
    ziel = next(r.get("Target") for r in rels if r.get("Id") == rid)
    return ziel.lstrip("/") if ziel.startswith("/") else "xl/" + ziel


def _spalte_nr(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n


def _zelle_setzen(ws, ref: str, wert) -> None:
    """Wert in eine Zelle schreiben (Formatierung bleibt). Zahlen als Zahl, Text als Inline-Text."""
    from lxml import etree
    data = ws.find(NS + "sheetData")
    zeile = int(re.search(r"\d+", ref).group(0))
    row = next((r for r in data.findall(NS + "row") if int(r.get("r")) == zeile), None)
    if row is None:
        row = etree.SubElement(data, NS + "row", r=str(zeile))
        rows = sorted(data.findall(NS + "row"), key=lambda r: int(r.get("r")))
        for r in rows:
            data.append(r)
    c = next((x for x in row.findall(NS + "c") if x.get("r") == ref), None)
    if c is None:
        c = etree.SubElement(row, NS + "c", r=ref)
        cells = sorted(row.findall(NS + "c"), key=lambda x: _spalte_nr(x.get("r")))
        for x in cells:
            row.append(x)
    for x in list(c):
        c.remove(x)
    if wert is None or wert == "":
        c.attrib.pop("t", None)
        return
    if isinstance(wert, (int, float)) and not isinstance(wert, bool):
        c.attrib.pop("t", None)
        v = etree.SubElement(c, NS + "v")
        v.text = repr(float(wert)) if isinstance(wert, float) else str(wert)
    else:
        c.set("t", "inlineStr")
        is_ = etree.SubElement(c, NS + "is")
        t = etree.SubElement(is_, NS + "t")
        t.text = str(wert)
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")


# ------------------------------------------------------------------ Text bleibt in der Zelle (Ben, 15.12.2026)
# Längere Texte (z. B. „6. Bemerkungen“) liefen in Excel über den Zellbereich hinaus. Für jeden Text der App, der nicht
# in seinen (verbundenen) Zellbereich passt: Zeilenumbruch in der Zelle einschalten, bei Bedarf die Schrift
# verkleinern (bis 7 pt) und erst dann die Zeilen des Bereichs erhöhen. Die übrige Formatierung bleibt.

def _bereich(ws, ref: str) -> tuple[int, int, int, int]:
    """(Spalte von, Spalte bis, Zeile von, Zeile bis) des verbundenen Bereichs, der die Zelle enthält."""
    sp, ze = _spalte_nr(ref), int(re.search(r"\d+", ref).group(0))
    mc = ws.find(NS + "mergeCells")
    for m in (mc.findall(NS + "mergeCell") if mc is not None else []):
        a, _, b = str(m.get("ref") or "").partition(":")
        if not b:
            continue
        s1, z1, s2, z2 = _spalte_nr(a), int(re.search(r"\d+", a).group(0)), _spalte_nr(b), int(re.search(r"\d+", b).group(0))
        if s1 <= sp <= s2 and z1 <= ze <= z2:
            return s1, s2, z1, z2
    return sp, sp, ze, ze


def _breite(ws, s1: int, s2: int) -> float:
    fmt = ws.find(NS + "sheetFormatPr")
    std = float(fmt.get("defaultColWidth") or (float(fmt.get("baseColWidth") or 8) + 0.71)) if fmt is not None else 8.71
    cols = ws.find(NS + "cols")
    out = 0.0
    for i in range(s1, s2 + 1):
        w = std
        for c in (cols.findall(NS + "col") if cols is not None else []):
            if int(c.get("min")) <= i <= int(c.get("max")):
                if c.get("hidden") in ("1", "true"):
                    w = 0.0
                elif c.get("width"):
                    w = float(c.get("width"))
        out += w
    return out


def _zeilen_hoehe(ws, z1: int, z2: int) -> dict:
    fmt = ws.find(NS + "sheetFormatPr")
    std = float(fmt.get("defaultRowHeight") or 15) if fmt is not None else 15.0
    rows = {int(r.get("r")): r for r in ws.find(NS + "sheetData").findall(NS + "row")}
    return {z: float(rows[z].get("ht")) if z in rows and rows[z].get("ht") else std for z in range(z1, z2 + 1)}


def _zeilen_noetig(text: str, zeichen: float) -> int:
    import math
    n = 0
    for absatz in str(text).split("\n"):
        if not absatz.strip():
            n += 1
            continue
        zeile, z = 0, 1
        for wort in absatz.split(" "):   # Umbruch an Wortgrenzen wie in Excel
            l = len(wort)
            if zeile and zeile + 1 + l > zeichen:
                z, zeile = z + 1, 0
            zeile = (zeile + 1 + l) if zeile else l
            while zeile > zeichen:
                z, zeile = z + 1, zeile - int(zeichen)
        n += z
    return max(1, n)


def text_einpassen(ws, styles, ref: str, text: str) -> dict | None:
    """Zeilenumbruch/Schriftgröße/Zeilenhöhe so setzen, dass der Text im Zellbereich bleibt. Rückgabe: was gesetzt
    wurde (oder None, wenn der Text ohnehin passt)."""
    import copy
    if not isinstance(text, str) or not text.strip():
        return None
    s1, s2, z1, z2 = _bereich(ws, ref)
    breite = _breite(ws, s1, s2)
    hoehen = _zeilen_hoehe(ws, z1, z2)
    hoehe = sum(hoehen.values())
    data = ws.find(NS + "sheetData")
    row = next((r for r in data.findall(NS + "row") if int(r.get("r")) == z1), None)
    c = next((x for x in row.findall(NS + "c") if x.get("r") == ref), None) if row is not None else None
    if c is None:
        return None
    xfs = styles.find(NS + "cellXfs")
    fonts = styles.find(NS + "fonts")
    alle_xf = xfs.findall(NS + "xf")
    alle_fonts = fonts.findall(NS + "font")
    xf = alle_xf[int(c.get("s") or 0)]
    font = alle_fonts[int(xf.get("fontId") or 0)]
    sz_el = font.find(NS + "sz")
    groesse = float(sz_el.get("val")) if sz_el is not None else 11.0
    fett = font.find(NS + "b") is not None

    def zeichen(sz):   # Zeichen je Zeile: Spaltenbreite ist in Zeichen der Standardschrift (11 pt) gemessen
        return max(1.0, breite * 11.0 / sz * (0.88 if fett else 1.0) - 1)
    passt_ohne = "\n" not in text and len(text) <= zeichen(groesse)
    if passt_ohne:
        return None
    wahl = None
    for sz in [groesse] + [x for x in (10.0, 9.0, 8.0, 7.0) if x < groesse]:
        if _zeilen_noetig(text, zeichen(sz)) * sz * 1.3 <= hoehe:
            wahl = sz
            break
    neue_hoehe = None
    if wahl is None:
        wahl = min(groesse, 7.0) if groesse > 7 else groesse
        neue_hoehe = _zeilen_noetig(text, zeichen(wahl)) * wahl * 1.3
    # Zellformat kopieren: Umbruch an, oben ausgerichtet, ggf. kleinere Schrift
    nxf = copy.deepcopy(xf)
    if wahl != groesse:
        nf = copy.deepcopy(font)
        if nf.find(NS + "sz") is None:
            from lxml import etree
            nf.insert(0, etree.Element(NS + "sz"))
        nf.find(NS + "sz").set("val", f"{wahl:g}")
        fonts.append(nf)
        fonts.set("count", str(len(alle_fonts) + 1))
        nxf.set("fontId", str(len(alle_fonts)))
        nxf.set("applyFont", "1")
    al = nxf.find(NS + "alignment")
    if al is None:
        from lxml import etree
        al = etree.SubElement(nxf, NS + "alignment")
    al.set("wrapText", "1")
    al.attrib.pop("shrinkToFit", None)
    if not al.get("vertical"):
        al.set("vertical", "top")
    nxf.set("applyAlignment", "1")
    xfs.append(nxf)
    xfs.set("count", str(len(alle_xf) + 1))
    c.set("s", str(len(alle_xf)))
    if neue_hoehe and neue_hoehe > hoehe:   # erst wenn auch 7 pt nicht reichen: Zeilen gleichmäßig erhöhen
        rows = {int(r.get("r")): r for r in data.findall(NS + "row")}
        plus = (neue_hoehe - hoehe) / len(hoehen)
        for z, h in hoehen.items():
            if z not in rows:   # Zeile ohne Eintrag: anlegen und einsortieren
                from lxml import etree
                rows[z] = etree.SubElement(data, NS + "row", r=str(z))
                for r in sorted(data.findall(NS + "row"), key=lambda r: int(r.get("r"))):
                    data.append(r)
            rows[z].set("ht", f"{h + plus:.2f}")
            rows[z].set("customHeight", "1")
    return {"schrift": wahl, "hoehe": neue_hoehe}


def _kopfwerte(roh: bytes) -> dict:
    """Vorhandene Werte im Kopf der Vorlage (B5:F15)."""
    import openpyxl
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(io.BytesIO(roh), data_only=True)
    ws = wb[BLATT]
    return {f"{c}{z}": str(ws[f"{c}{z}"].value or "").strip() for c in "CF" for z in range(5, 16)}


def _serial(iso: str):
    try:
        d = datetime.strptime(iso, "%Y-%m-%d")
    except (TypeError, ValueError):
        return None
    return (d - datetime(1899, 12, 30)).days


def _gruppen(eintraege: list[tuple[str, str, float]], zeilen: int) -> list[tuple[str, dict]]:
    """[(datum, auditor, wert)] → je Datum eine Zeile {auditor: summe}; mehr Daten als Zeilen → Rest in die letzte."""
    tage: dict = {}
    for dat, wer, w in eintraege:
        tage.setdefault(dat or "", {}).setdefault(wer, 0.0)
        tage[dat or ""][wer] += w
    liste = sorted(tage.items(), key=lambda x: x[0] or "9999")
    if len(liste) > zeilen:
        rest = {}
        for _, werte in liste[zeilen - 1:]:
            for wer, w in werte.items():
                rest[wer] = rest.get(wer, 0.0) + w
        liste = liste[:zeilen - 1] + [(liste[zeilen - 1][0], rest)]
    return liste


def spalten(sd: dict, vorhanden: list[str] | None = None) -> dict:
    """Auditor → Spalte (J–N). Stehen in der Vorlage schon Namen (C10–C14), gilt deren Reihenfolge."""
    team = auditoren(sd)
    vorhanden = list(vorhanden or [""] * 5) + [""] * 5
    col = {}
    for n in team:
        if n in vorhanden[:5]:
            col[n] = COLS[vorhanden.index(n)]
    frei = [COLS[i] for i in range(5) if not vorhanden[i] and COLS[i] not in col.values()]
    for n in team:
        if n not in col and frei:
            col[n] = frei.pop(0)
    return col


def excel_werte(audit_id: str, vorhanden: list[str] | None = None) -> dict:
    """Zellwerte für A00F208 aus Reisen, Belegen und den Abrechnungen der Co-Auditoren."""
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    team = auditoren(sd)
    col = spalten(sd, vorhanden)
    je = _je_auditor(audit_id, sd)
    ohne = ohne_kosten(audit_id)
    werte: dict = {}
    reisen = reisen_sortiert(_liste(audit_id, "reise"))
    f = lambda r: 2 if r.get("hin_rueck", True) else 1
    eintr = {"strecke": [], "zeit": [], "uebernachtung": [], "ticket": [], "sonstige": []}
    reisen = [r for r in reisen if r.get("auditor") not in ohne]
    for r in reisen:
        if r.get("auditor") in col:
            eintr["strecke"].append((r.get("datum") or "", r["auditor"], strecke(r) * f(r)))
            eintr["zeit"].append((r.get("datum") or "", r["auditor"], zeit(r) * f(r)))
    mit_co = {c.get("auditor") for c in _liste(audit_id, "coabrechnung") if c.get("auditor")}
    for b in _belege(audit_id):
        z = ZEILE.get(b.get("kategorie"))
        if z and b.get("auditor") in col and b.get("auditor") not in mit_co and b.get("auditor") not in ohne and isinstance(b.get("netto"), (int, float)):
            eintr[z].append((b.get("datum") or "", b["auditor"], b["netto"]))
    # Co-Auditoren mit eigener Abrechnung: Summen ohne Datum
    for n in mit_co:
        if n not in col or n in ohne:
            continue
        for k in ("uebernachtung", "ticket", "sonstige"):
            if je[n][k]:
                eintr[k].append(("", n, je[n][k]))
        if not any(r.get("auditor") == n for r in reisen):
            for k in ("strecke", "zeit"):
                if je[n][k]:
                    eintr[k].append(("", n, je[n][k]))
    for k, zeilen in ZEILEN.items():
        for (dat, w), z in zip(_gruppen(eintr[k], len(zeilen)), zeilen):
            werte[f"I{z}"] = _serial(dat) if dat else None
            for n, v in w.items():
                werte[f"{col[n]}{z}"] = round(v, 2)
    # Übernachtungen: je Nacht eine Zeile wäre zu viel – Anzahl steht in der Bemerkung
    naechte = {n: je[n]["naechte"] for n in team if je[n]["naechte"]}
    _, e = _einstellungen(audit_id)
    bem = e.get("bemerkung") if e.get("bemerkung") is not None else auditzeit_bemerkung(audit_id, sd)
    if naechte:
        bem = (bem + "\n" if bem else "") + "Übernachtungen: " + "; ".join(f"{n} {k}" for n, k in naechte.items())
    zusatz = ohne_kosten_bemerkung(audit_id, sd)
    if zusatz:
        bem = (bem + "\n" if bem else "") + zusatz
    werte["I29"] = bem
    kopf = {"C6": sd.get("Organisation"), "C7": sd.get("PLZ"), "F7": sd.get("Ort"), "C8": sd.get("ZE"),
            "F8": sd.get("Auftragsnummer"), "C9": " ".join(str(sd.get(f"ZA{i}") or "") for i in range(1, 5)).strip()}
    for n, c in col.items():
        kopf[f"C{10 + COLS.index(c)}"] = n
    for i in range(1, 5):
        st = str(sd.get(f"Standard{i}") or "").strip()
        if st and st != "---":
            kopf[f"F{9 + i}"] = st + (f":{sd.get(f'Stand{i}')}" if sd.get(f"Stand{i}") and ":" not in st else "")
    km = []
    for i, r in enumerate(reisen[:12]):
        if r.get("auditor") not in col:
            continue
        spalte_km = "FGHIJ"[COLS.index(col[r["auditor"]])]
        km.append((f"C{4 + i}", _serial(r.get("datum") or "")))
        km.append((f"D{4 + i}", r.get("start")))
        km.append((f"E{4 + i}", r.get("ziel")))
        km.append((f"{spalte_km}{4 + i}", round(strecke(r) * f(r), 1)))
        km.append((f"C{18 + i}", _serial(r.get("datum") or "")))
        km.append((f"D{18 + i}", r.get("start")))
        km.append((f"E{18 + i}", r.get("ziel")))
        km.append((f"{spalte_km}{18 + i}", round(zeit(r) * f(r), 2)))
    return {"werte": werte, "kopf": {k: v for k, v in kopf.items() if v}, "km": km}


def _excel_bytes(audit_id: str) -> tuple[bytes, Path, Path, dict]:
    """Ausgefüllte Abrechnung im Speicher: (Datei-Inhalt, Vorlage, Zielpfad, gesetzte Zellen des Hauptblatts)."""
    import zipfile
    from lxml import etree
    a = audits.get_audit(audit_id)
    vorlage = vorlage_pfad(audit_id)
    F = form(audit_id)
    if not vorlage:
        raise Fehler(f"Die Excel-Vorlage der {F['titel']} wurde weder im Auditordner noch im Vorlagenordner gefunden – bitte hier ablegen.", 409)
    roh = vorlage.read_bytes()
    if F["stelle"] == "DQS":
        return _excel_bytes_dqs(audit_id, a, vorlage, roh)
    blatt = _blatt_pfad(roh, BLATT)
    try:
        blatt_km = _blatt_pfad(roh, BLATT_KM)
    except StopIteration:
        blatt_km = None
    vorh = _kopfwerte(roh)
    w = excel_werte(audit_id, [vorh.get(f"C{10 + i}", "") for i in range(5)])
    _, e = _einstellungen(audit_id)
    eigene = {k: v for k, v in (e.get("zellen") or {}).items() if re.fullmatch(r"[A-Z]{1,3}\d{1,4}", k)}
    gesetzt = {}
    with zipfile.ZipFile(io.BytesIO(roh)) as zin:
        teile = {n: zin.read(n) for n in zin.namelist()}
        infos = zin.infolist()
    ws = etree.fromstring(teile[blatt])
    for ref, v in w["kopf"].items():
        if not vorh.get(ref):   # vorhandene Kopfdaten der Vorlage bleiben
            _zelle_setzen(ws, ref, v)
            gesetzt[ref] = "app"
    for ref, v in w["werte"].items():
        _zelle_setzen(ws, ref, v)
        gesetzt[ref] = "app"
    for ref, v in eigene.items():   # direkt im Dokument eingetragen (Ben, 14.12.2026) – hat Vorrang
        _zelle_setzen(ws, ref, _als_zahl(v))
        gesetzt[ref] = "eigen"
    styles = etree.fromstring(teile["xl/styles.xml"]) if "xl/styles.xml" in teile else None
    if styles is not None:   # Texte bleiben in ihrer Zelle (Ben, 15.12.2026)
        endwerte = {**{r: v for r, v in w["kopf"].items() if r in gesetzt}, **w["werte"],
                    **{r: _als_zahl(v) for r, v in eigene.items()}}
        for ref, v in endwerte.items():
            if isinstance(v, str):
                text_einpassen(ws, styles, ref, v)
        teile["xl/styles.xml"] = etree.tostring(styles, xml_declaration=True, encoding="UTF-8", standalone=True)
    teile[blatt] = etree.tostring(ws, xml_declaration=True, encoding="UTF-8", standalone=True)
    if blatt_km:
        ws2 = etree.fromstring(teile[blatt_km])
        for ref, v in w["km"]:
            _zelle_setzen(ws2, ref, v)
        teile[blatt_km] = etree.tostring(ws2, xml_declaration=True, encoding="UTF-8", standalone=True)
    wbx = etree.fromstring(teile["xl/workbook.xml"])
    calc = wbx.find(NS + "calcPr")
    if calc is None:
        calc = etree.SubElement(wbx, NS + "calcPr")
    calc.set("fullCalcOnLoad", "1")
    teile["xl/workbook.xml"] = etree.tostring(wbx, xml_declaration=True, encoding="UTF-8", standalone=True)
    teile.pop("xl/calcChain.xml", None)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in infos:
            if info.filename not in teile:
                continue
            daten = teile[info.filename]
            if info.filename == "[Content_Types].xml":
                daten = daten.replace(b'<Override PartName="/xl/calcChain.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.calcChain+xml"/>', b"")
            zout.writestr(info, daten)
    org = audits.safe_name(a["stammdaten"].get("Organisation") or "Audit")
    ziel = _ablage(audit_id) / f"Auditabrechnung - {org}{vorlage.suffix.lower()}"
    return out.getvalue(), vorlage, ziel, gesetzt


def _als_zahl(v):
    t = str(v if v is not None else "").strip()
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})*(,\d+)?|-?\d+(,\d+)?", t):
        return float(t.replace(".", "").replace(",", "."))
    if re.fullmatch(r"-?\d+\.\d+", t):
        return float(t)
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", t)
    if m:   # Datum → Excel-Datum
        try:
            return (datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))) - datetime(1899, 12, 30)).days
        except ValueError:
            return t
    return t


def excel_erzeugen(audit_id: str, still: bool = False) -> dict:
    """Auditabrechnung (A00F208) ausfüllen: Kopie der Vorlage im Ordner „Abrechnung“; vorhandene Fassung vorher sichern.
    Eingabezellen werden gesetzt, Formeln bleiben; Excel rechnet beim Öffnen neu.
    still=True (nach einer Eingabe im Dokument): nur sichern, wenn die Datei außerhalb der App geändert wurde."""
    from . import wordsync
    with audits.audit_lock(audit_id):
        daten, vorlage, ziel, _ = _excel_bytes(audit_id)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        _, e = _einstellungen(audit_id)
        sicherung = ""
        if ziel.exists():
            if wordsync.lock_file(ziel):
                raise Fehler(f"{ziel.name} ist geöffnet – bitte in Excel schließen und erneut versuchen.", 409)
            fremd = (e.get("ausgabe") or {}).get("mtime") != ziel.stat().st_mtime
            if not still or fremd:
                f0 = _auditordner(audit_id)
                sich = f0 / audits.MANAGED_DIR / "sicherungen" if f0 and ziel.parent == f0 else ziel.parent / ".sicherungen"
                sicherung = wordsync.backup_file(ziel, sich, ziel.name).name
        tmp = ziel.with_name(".tmp-" + ziel.name)
        tmp.write_bytes(daten)
        tmp.replace(ziel)
        e["ausgabe"] = {"datei": str(ziel), "name": ziel.name, "zeit": db.now(), "mtime": ziel.stat().st_mtime}
        _einstellungen_speichern(audit_id, e)
        with db.tx() as con:
            db.log(con, audit_id, f"{form(audit_id)['titel']} ausgefüllt", ziel.name + (f" (alte Fassung gesichert: {sicherung})" if sicherung else ""))
    hinw = excel_werte_dqs(audit_id)["hinweise"] if form(audit_id)["stelle"] == "DQS" else []
    return {"ok": True, "datei": str(ziel), "name": ziel.name, "hinweise": hinw, **uebersicht(audit_id)}


def zelle_aendern(audit_id: str, ref: str, wert, zuruecksetzen: bool = False) -> dict:
    """Eingabe direkt in der Dokumentansicht: als eigener Zellwert merken; eine schon erstellte Abrechnung wird gleich
    neu geschrieben (Ben, 14.12.2026)."""
    ref = str(ref or "").upper()
    if not re.fullmatch(r"[A-Z]{1,3}\d{1,4}", ref):
        raise Fehler("Ungültige Zelle.")
    if ref not in {z["ref"] for z in excel_ansicht(audit_id)["zellen"] if z.get("edit")}:
        raise Fehler("Diese Zelle ist kein Eingabefeld der Auditabrechnung.")
    _, e = _einstellungen(audit_id)
    z = dict(e.get("zellen") or {})
    if zuruecksetzen:
        z.pop(ref, None)
    else:
        z[ref] = str(wert if wert is not None else "")
    e["zellen"] = z
    _einstellungen_speichern(audit_id, e)
    if form(audit_id)["stelle"] == "DQS" and ref in DQS_VORGABEN and not zuruecksetzen:
        v = dict(config.load().get("dqs_reisekosten") or {})
        v[ref] = str(wert if wert is not None else "")
        config.save({"dqs_reisekosten": v})
    aus = (e.get("ausgabe") or {}).get("datei")
    hinweis = ""
    if aus and Path(aus).exists():
        try:
            excel_erzeugen(audit_id, still=True)
        except Fehler as ex:
            hinweis = str(ex)
    return {**uebersicht(audit_id), "ansicht": excel_ansicht(audit_id), "hinweis": hinweis}


def _anzeige(c, wert) -> str:
    if wert is None or wert == "":
        return ""
    if isinstance(wert, datetime):
        return wert.strftime("%d.%m.%Y")
    if isinstance(wert, bool):
        return "WAHR" if wert else "FALSCH"
    if isinstance(wert, (int, float)):
        fmt = str(getattr(c, "number_format", "") or "")
        if re.search(r"[dmy]{2}", fmt.lower()) and 20000 < float(wert) < 80000:
            try:
                from datetime import timedelta
                return (datetime(1899, 12, 30) + timedelta(days=int(wert))).strftime("%d.%m.%Y")
            except Exception:
                pass
        if "€" in fmt or "EUR" in fmt:
            return f"{float(wert):,.2f} €".replace(",", "X").replace(".", ",").replace("X", ".")
        if float(wert).is_integer():
            return str(int(wert))
        return f"{float(wert):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return str(wert)


def excel_ansicht(audit_id: str) -> dict:
    """Hauptblatt der Abrechnung, wie es ausgefüllt würde, als Raster für die Dokumentansicht.
    Eingabefelder: in der Vorlage nicht gesperrte Zellen und alle Zellen, die die App füllt; Formeln nur zur Ansicht."""
    import openpyxl
    import warnings
    from openpyxl.utils import get_column_letter
    daten, vorlage, ziel, gesetzt = _excel_bytes(audit_id)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(io.BytesIO(daten))
    F = form(audit_id)
    ws = wb[F["blatt"]]
    _, e = _einstellungen(audit_id)
    eigene = e.get("zellen") or {}
    verbunden, versteckt = {}, set()
    for r in ws.merged_cells.ranges:
        verbunden[r.start_cell.coordinate] = (r.max_row - r.min_row + 1, r.max_col - r.min_col + 1)
        for zeile in range(r.min_row, r.max_row + 1):
            for sp in range(r.min_col, r.max_col + 1):
                if (zeile, sp) != (r.min_row, r.min_col):
                    versteckt.add(f"{get_column_letter(sp)}{zeile}")
    max_r, max_c = min(ws.max_row, 60), min(ws.max_column, 17 if F["stelle"] == "TNC" else 8)
    sp0 = F["erste_spalte"]
    breiten = []
    for sp in range(sp0, max_c + 1):
        d = ws.column_dimensions.get(get_column_letter(sp))
        breiten.append(round((d.width if d and d.width else 9) * 7))
    zeilen, zellen = [], []
    for zr in range(1, max_r + 1):
        zeile = []
        for sp in range(sp0, max_c + 1):
            ref = f"{get_column_letter(sp)}{zr}"
            if ref in versteckt:
                continue
            c = ws[ref]
            formel = isinstance(c.value, str) and c.value.startswith("=")
            gesperrt = not (c.protection is not None and c.protection.locked is False)
            edit = not formel and (not gesperrt or ref in gesetzt)
            wert = c.value
            text = "" if formel else _anzeige(c, wert)   # Formeln rechnet Excel beim Öffnen
            fill = None
            try:
                if c.fill is not None and c.fill.fill_type == "solid":
                    rgb = str(c.fill.fgColor.rgb or "")
                    if re.fullmatch(r"[0-9A-Fa-f]{8}", rgb) and rgb[2:].upper() not in ("FFFFFF", "000000"):
                        fill = rgb[2:]
            except Exception:
                pass
            d = {"ref": ref, "text": text, "edit": edit, "formel": formel, "quelle": "eigen" if ref in eigene else gesetzt.get(ref, ""),
                 "fett": bool(c.font and c.font.b), "fill": fill}
            if ref in verbunden:
                d["rows"], d["cols"] = verbunden[ref]
            zeile.append(d)
            if edit:
                zellen.append({"ref": ref, "edit": True})
        zeilen.append({"nr": zr, "zellen": zeile})
    leer_bis = max([z["nr"] for z in zeilen if any(x["text"] or x["edit"] for x in z["zellen"])] or [1])
    return {"zeilen": [z for z in zeilen if z["nr"] <= leer_bis], "breiten": breiten, "zellen": zellen,
            "vorlage": vorlage.name, "ausgabe": str(ziel) if ziel.exists() else ""}


def datei_oeffnen(audit_id: str, was: str, finder: bool = False) -> dict:
    """Vorlage oder erstellte Auditabrechnung öffnen bzw. im Finder zeigen."""
    _, e = _einstellungen(audit_id)
    if was == "vorlage":
        p = vorlage_pfad(audit_id)
    else:
        aus = (e.get("ausgabe") or {}).get("datei")
        p = Path(aus) if aus else None
    if not p or not p.exists():
        raise Fehler("Die Datei wurde nicht gefunden." + (" Bitte zuerst die Auditabrechnung ausfüllen." if was != "vorlage" else ""), 404)
    return {"ergebnis": audits.open_path(p, reveal=finder)}


# ------------------------------------------------------------------ DQS: S5_F050 Reisekosten-Aufstellung (Ben, 16.12.2026)
# Ein Formular je Reisendem: ausgefüllt wird es für mich (config „ich“) aus meinen Reisen und Belegen.
# Persönliche Angaben (Auditoren-Nr., Wohnort, Kleinunternehmer, Bahncard), einmal in der Dokumentansicht eingetragen,
# gelten auch für die nächsten DQS-Audits (config dqs_reisekosten).

DQS_VORGABEN = {"C3": "Auditoren-Nr.", "C6": "Wohnort", "F9": "Kleinunternehmer", "E14": "Bahncard", "H2": "Gesellschaft"}
DQS_BELEGZEILEN = range(20, 43)
DQS_KATEGORIE = {"Hotel": "Hotel (accomodation / Zimmer)", "Parken": "Parken", "ÖPNV": "Bus, S-Bahn/ U-Bahn",
                 "Mietwagen": "Retal Car / Mietwagen", "Kraftstoff": "Other / Sonstige", "Sonstiges": "Other / Sonstige"}


def _satz(b: dict) -> float:
    """Steuersatz des Belegs (0, 7 oder 19 %) aus Netto und MwSt."""
    n, m = b.get("netto"), b.get("mwst")
    if isinstance(n, (int, float)) and isinstance(m, (int, float)) and n:
        q = m / n
        return min((0.0, 0.07, 0.19), key=lambda x: abs(x - q))
    return {"Hotel": 0.07, "ÖPNV": 0.07, "Bahn": 0.07}.get(b.get("kategorie"), 0.19)


def _dqs_kategorie(b: dict, satz: float) -> str | None:
    k = b.get("kategorie")
    if k == "Taxi":
        return "Taxi 7% (<50km)" if satz < 0.1 else "Taxi 19% (>50km)"
    if k == "Flug":
        return "Flight / Flug Germany" if satz else "Flight / Flug Other"
    return DQS_KATEGORIE.get(k)


def _de_datum(iso: str) -> str:
    try:
        return datetime.strptime(str(iso)[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        return ""


def excel_werte_dqs(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    wer = ich(sd)
    v = config.load().get("dqs_reisekosten") or {}
    ohne = ohne_kosten(audit_id)
    reisen = reisen_sortiert([r for r in _liste(audit_id, "reise") if r.get("auditor") == wer and wer not in ohne])
    f = lambda r: 2 if r.get("hin_rueck", True) else 1
    belege = sorted([b for b in _belege(audit_id) if b.get("auditor") == wer and wer not in ohne
                     and isinstance(b.get("netto"), (int, float))], key=lambda b: b.get("datum") or "9999")
    werte: dict = {}
    hinweise = []
    best = next(iter(dqs_bestellung_liste(audit_id)), {})
    werte["C2"] = sd.get("DQSAZ") or best.get("az_standort") or ""
    werte["C3"] = v.get("C3") or best.get("kreditorennummer") or ""   # Kreditorennummer der DQS-Bestellung
    werte["F2"] = best.get("bestellnummer") or ""
    werte["F3"] = sd.get("Auftragsnummer") or best.get("auftragsnummer") or ""
    werte["C5"] = wer
    werte["C6"] = v.get("C6", "")
    anschrift = ", ".join(x for x in [str(sd.get("Strasse") or "").strip(),
                                      " ".join(str(sd.get(k) or "").strip() for k in ("PLZ", "Ort")).strip()] if x)
    werte["F5"] = anschrift or sd.get("Standort") or ""
    werte["F6"] = sd.get("Organisation") or ""
    werte["C8"] = (reisen[0].get("start") if reisen else "") or v.get("C6", "")
    werte["F8"] = (reisen[0].get("ziel") if reisen else "") or str(sd.get("Ort") or "")
    tage = sorted({r.get("datum") for r in reisen if r.get("datum")} | {b.get("datum") for b in belege if b.get("datum")})
    von, bis = (tage[0], tage[-1]) if tage else (sd.get("Von") or "", sd.get("Bis") or sd.get("Von") or "")
    werte["C9"] = _de_datum(von) + (" - " + _de_datum(bis) if bis and bis != von else "")
    for ref in ("F9", "E14", "H2"):
        if v.get(ref):
            werte[ref] = v[ref]
    werte["C12"] = km_auf(sum(strecke(r) * f(r) for r in reisen))
    werte["C15"] = h_auf(sum(zeit(r) * f(r) for r in reisen))
    werte["C14"] = round(sum(b["netto"] for b in belege if b.get("kategorie") == "Bahn"), 2)
    zeilen = list(DQS_BELEGZEILEN)
    nr = 0
    rest = []
    for b in belege:
        satz = _satz(b)
        kat = _dqs_kategorie(b, satz)
        if not kat:   # Bahn steht oben (Netto-Ticketpreis), Verpflegung wird nicht abgerechnet
            continue
        if nr >= len(zeilen):
            rest.append(b.get("name") or "")
            continue
        z = zeilen[nr]
        nr += 1
        werte[f"A{z}"] = round(b["netto"] * (1 + satz), 2)
        werte[f"B{z}"] = satz
        werte[f"C{z}"] = kat
        werte[f"D{z}"] = nr
        werte[f"E{z}"] = 1
        werte[f"F{z}"] = " · ".join(x for x in (_de_datum(b.get("datum") or ""), b.get("name") or "") if x)
    for z in zeilen[nr:]:   # Beispielzeilen der Vorlage leeren
        for c in "ABCDF":
            werte[f"{c}{z}"] = ""
    if rest:
        hinweise.append(f"Die Vorlage hat {len(zeilen)} Belegzeilen – nicht übernommen: {', '.join(rest)}.")
    if not werte["C3"]:
        hinweise.append("Auditoren-Nr. fehlt – bitte einmal in der Dokumentansicht eintragen (gilt dann für alle DQS-Audits).")
    _, e = _einstellungen(audit_id)
    bem = e.get("bemerkung") if e.get("bemerkung") is not None else ""
    werte["A49"] = bem or ""
    return {"werte": werte, "hinweise": hinweise, "auditor": wer}


def dqs_bestellung_liste(audit_id: str) -> list[dict]:
    try:
        from . import dqs_bestellung
        return dqs_bestellung.liste(audit_id)
    except Exception:
        return []


def _excel_bytes_dqs(audit_id: str, a: dict, vorlage: Path, roh: bytes) -> tuple[bytes, Path, Path, dict]:
    import zipfile
    from lxml import etree
    F = FORM["DQS"]
    blatt = _blatt_pfad(roh, F["blatt"])
    w = excel_werte_dqs(audit_id)
    _, e = _einstellungen(audit_id)
    eigene = {k: v for k, v in (e.get("zellen") or {}).items() if re.fullmatch(r"[A-Z]{1,3}\d{1,4}", k)}
    gesetzt = {}
    with zipfile.ZipFile(io.BytesIO(roh)) as zin:
        teile = {n: zin.read(n) for n in zin.namelist()}
        infos = zin.infolist()
    ws = etree.fromstring(teile[blatt])
    for ref, v in w["werte"].items():
        _zelle_setzen(ws, ref, v)
        gesetzt[ref] = "app"
    for ref, v in eigene.items():
        _zelle_setzen(ws, ref, _als_zahl(v))
        gesetzt[ref] = "eigen"
    styles = etree.fromstring(teile["xl/styles.xml"]) if "xl/styles.xml" in teile else None
    if styles is not None:
        for ref, v in {**w["werte"], **{r: _als_zahl(v) for r, v in eigene.items()}}.items():
            if isinstance(v, str) and v:
                text_einpassen(ws, styles, ref, v)
        teile["xl/styles.xml"] = etree.tostring(styles, xml_declaration=True, encoding="UTF-8", standalone=True)
    teile[blatt] = etree.tostring(ws, xml_declaration=True, encoding="UTF-8", standalone=True)
    wbx = etree.fromstring(teile["xl/workbook.xml"])
    calc = wbx.find(NS + "calcPr")
    if calc is None:
        calc = etree.SubElement(wbx, NS + "calcPr")
    calc.set("fullCalcOnLoad", "1")
    teile["xl/workbook.xml"] = etree.tostring(wbx, xml_declaration=True, encoding="UTF-8", standalone=True)
    teile.pop("xl/calcChain.xml", None)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in infos:
            if info.filename not in teile:
                continue
            daten = teile[info.filename]
            if info.filename == "[Content_Types].xml":
                daten = re.sub(rb'<Override PartName="/xl/calcChain.xml"[^>]*/>', b"", daten)
            zout.writestr(info, daten)
    org = audits.safe_name(a["stammdaten"].get("Organisation") or "Audit")
    f0 = _auditordner(audit_id)   # Ben: ausgefüllt im Kunden-/Auditordner ablegen
    ziel = (f0 or _ablage(audit_id)) / f"{F['name']} - {org}{vorlage.suffix.lower()}"
    return out.getvalue(), vorlage, ziel, gesetzt
