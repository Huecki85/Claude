"""DQS-Bestellung (Ben, 15.12.2026): Auftrag der DQS an den Auditor (PDF „Bestellung B…DQS-…“).

- Erkennung am Inhalt („Bestellung“, „Auftrag zur Begutachtung“, DQS).
- Alle Angaben werden vollständig ausgewertet und je Audit gespeichert (Eintrag kind „dqsbestellung“), weil sie später
  noch gebraucht werden (Positionen mit Terminen und Personentagen, Kreditorennummer, Basisdaten, Auditteam …).
- Was ins Stammdatenblatt passt, geht als Kandidat in den üblichen Abgleich (nichts wird still überschrieben).
- Die Datei wird im Auditordner abgelegt (nie überschrieben). Vor dem Anlegen des Ordners liegt sie im Datenordner
  und wird beim Anlegen in den Auditordner kopiert.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

from . import config, db, wordsync
from . import quellen_tuevnord as tn

DATUM = r"(\d{1,2}\.\d{1,2}\.\d{4})"
KIND = "dqsbestellung"
# 2 (Ben, 19.12.2026): Auditteam mit Tagen je Auditor und Standorte aus der Aufstellung unten. Ältere Einträge werden
# beim Öffnen des Stammdatenblatts einmal neu ausgewertet und übernommen (nur leere Felder, nichts überschrieben).
AUSWERTUNG_VERSION = 2

# DQS-Auftragsart → Auditart der App
_AUDITART = [
    (r"Erstzert", "Zertifizierungsaudit"),
    (r"Re-?[Zz]ert|Wiederhol", "Re-Zertifizierungsaudit"),
    (r"(\d)\.\s*Überwach", None),
    (r"Überwach", "1. Überwachungsaudit"),
    (r"Sonder|Nachaudit|besonderem", "Sonderaudit"),
    (r"Erweiterung", "Erweiterungsaudit"),
    (r"Transfer", "Transfer Audit"),
    (r"Voraudit", "Voraudit"),
]


def _sichtbar(o) -> bool:
    """Weißer (unsichtbarer) Text liegt in DQS-Bestellungen über dem sichtbaren (z. B. „100205486, lector.ai …“ über
    „AZ/Standort: 31638681, …“) und würde die Zeile beim Auslesen vermischen."""
    if o.get("object_type") != "char":
        return True
    c = o.get("non_stroking_color")
    if isinstance(c, (list, tuple)) and c and all(isinstance(x, (int, float)) for x in c):
        return not (len(c) in (1, 3) and min(c) >= 0.98)
    return True


def text_aus_pdf(data: bytes) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(p.filter(_sichtbar).extract_text() or "" for p in pdf.pages)


def ist_bestellung(text: str) -> bool:
    return bool(re.search(r"Bestellung\s+(?:Nr\.\s*)?B\d+DQS", text)) or (
        "Auftrag zur Begutachtung" in text and "DQS" in text)


def _zahl(s: str) -> float | None:
    s = (s or "").strip().replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _iso(d: str) -> str:
    x = wordsync.parse_date(d)
    return x.isoformat() if x else ""


def _auditart(text: str) -> str:
    for pat, art in _AUDITART:
        m = re.search(pat, text or "")
        if m:
            return art or f"{m.group(1)}. Überwachungsaudit"
    return ""


def _phase(beschreibung: str) -> str:
    b = beschreibung.lower()
    if "systemanalyse" in b or "stufe 1" in b or "stage 1" in b:
        return "stufe1"
    if b.startswith("bericht") or "bericht" in b.split()[0:1]:
        return "bericht"
    if "audit" in b:
        return "audit"
    return "sonstiges"


# Ben (19.12.2026): „in der Beauftragung siehst du doch, wer die Co-Auditoren sind und wie viele Stunden welcher
# Auditor beauftragt ist; auch die Standorte sind daraus auslesbar“.
_PERSON = re.compile(r"(Auditleiter(?:in)?|Co-?\s?Auditor(?:in)?|Auditor(?:in)?(?:\s+in\s+Ausbildung)?|Auditoren|"
                     r"Fachexpert(?:e|in)|Technische[rn]?\s+Expert(?:e|in)|Expert(?:e|in)|Beobachter(?:in)?)\s*:\s*(.+)")


def _rolle(bez: str) -> str:
    b = bez.lower()
    if b.startswith("auditleiter"):
        return "auditleiter"
    if "expert" in b:
        return "experte"
    if "beobachter" in b:
        return "beobachter"
    return "coauditor"


def _namen(s: str) -> list[str]:
    s = re.sub(r",?\s*\d{6,}\s*$", "", s.strip())   # angehängte Auditoren-Nr.
    return [x.strip() for x in re.split(r"\s*;\s*|\s*,\s*|\s+und\s+|\s*/\s*", s) if x.strip() and not re.match(r"^\d+$", x.strip())]


def _personen(block: list[str]) -> list[dict]:
    out = []
    for z in block:
        m = _PERSON.match(z)
        if not m:
            continue
        for n in _namen(m.group(2)):
            if not any(x["name"] == n for x in out):
                out.append({"name": n, "rolle": _rolle(m.group(1))})
    return out


def _anschrift(zeilen: list[str]) -> dict:
    """[„lector.ai GmbH“, „Konsul-Smidt-Straße 8p“, „28217 Bremen“(, „Deutschland“)] -> Felder der Standortliste."""
    z = [x for x in zeilen if x]
    i = next((k for k, x in enumerate(z) if re.match(r"^(?:[A-Z]{1,2}-)?\d{4,5}\s+\S", x)), None)
    if i is None:
        return {"name": " ".join(z[:1]), "strasse": " ".join(z[1:2])}
    m = re.match(r"^(?:[A-Z]{1,2}-)?(\d{4,5})\s+(.+)", z[i])
    out = {"plz": m.group(1), "ort": m.group(2).strip(), "strasse": z[i - 1] if i >= 1 else "",
           "name": " ".join(z[:i - 1]) if i >= 2 else ""}
    if i + 1 < len(z):
        out["land"] = z[i + 1]
    return out


def _positionen(text: str) -> list[dict]:
    """Positionen „1,00 Systemanalyse ISMS22 2,00 PT 1.800,00“ mit dem Block darunter (AZ, Termin, Auditleiter …)."""
    zeilen = text.splitlines()
    kopf = re.compile(r"^\s*(\d+,\d\d)\s+(.+?)\s+([A-Z][A-Z0-9]{2,})\s+(\d+,\d\d)\s+(PT|Std\.?|h|Tag(?:e)?)\s+([\d.]+,\d\d)\s*$")
    starts = [(i, kopf.match(z)) for i, z in enumerate(zeilen) if kopf.match(z)]
    out = []
    for n, (i, m) in enumerate(starts):
        ende = starts[n + 1][0] if n + 1 < len(starts) else len(zeilen)
        block = []
        for z in zeilen[i + 1:ende]:
            if re.match(r"\s*(Positionssumme|Auditleiter/Auditoren-Nr|Seite \d+ von|DQS GmbH August)", z):
                break
            block.append(z.strip())
        p = {"pos": m.group(1), "beschreibung": m.group(2).strip(), "regelwerk_code": m.group(3),
             "menge": _zahl(m.group(4)), "einheit": m.group(5), "betrag_eur": _zahl(m.group(6))}
        # Fortsetzung der Beschreibung (z. B. „Stichprobenverfahren“) bis zur Auftragsart
        rest = []
        for z in block:
            if re.match(r"(AZ/Standort|Regelwerk|Termin|Auditleiter|Lieferdatum|Berichtssprache)\s*:", z):
                break
            rest.append(z)
        art_i = next((k for k, z in enumerate(rest) if _auditart(z)), None)
        if art_i is not None:
            p["auftragsart"] = rest[art_i]
            p["auditart"] = _auditart(rest[art_i])
            if art_i:
                p["beschreibung"] += " " + " ".join(rest[:art_i])
        for z in block:
            mm = re.match(r"(AZ/Standort|Regelwerk|Termin|Auditleiter|Lieferdatum|Berichtssprache)\s*:\s*(.+)", z)
            if mm:
                p[{"AZ/Standort": "az_standort", "Regelwerk": "regelwerk", "Termin": "termin", "Auditleiter": "auditleiter",
                   "Lieferdatum": "lieferdatum", "Berichtssprache": "berichtssprache"}[mm.group(1)]] = mm.group(2).strip()
        # Ben (19.12.2026): Personen der Position (Auditleiter, Co-Auditor, Auditor, Fachexperte …)
        p["personen"] = _personen(block)
        # Anschrift im Block: Zeilen zwischen „AZ/Standort“ und „Regelwerk“
        try:
            a = next(k for k, z in enumerate(block) if z.startswith("AZ/Standort"))
            b = next(k for k, z in enumerate(block) if z.startswith("Regelwerk"))
            p["anschrift"] = [z for z in block[a + 1:b] if z]
        except StopIteration:
            pass
        t = re.findall(DATUM, p.get("termin", ""))
        if t:
            p["von"], p["bis"] = _iso(t[0]), _iso(t[-1])
        p["phase"] = _phase(p["beschreibung"])
        out.append(p)
    return out


def auswerten(text: str) -> dict:
    """Alle Angaben der Bestellung als Datensatz."""
    d: dict = {}

    def such(feld, muster, flags=0, gruppe=1):
        m = re.search(muster, text, flags)
        if m:
            d[feld] = m.group(gruppe).strip()
        return m

    such("bestellnummer", r"Bestellung\s+(?:Nr\.\s*)?(B\d+DQS-\d+)")
    such("auftragsnummer", r"Auftragsnummer:\s*(\S+)")
    such("kreditorennummer", r"Kreditorennummer:\s*(\d+)")
    such("az_standort", r"AZ Standort:\s*(\d+)")
    such("bestelldatum", r"\n[^\n]*?" + DATUM + r"\s*\n\s*Unternehmen:")
    if d.get("bestelldatum"):
        d["bestelldatum"] = _iso(d["bestelldatum"])
    m = re.search(r"Unsere Zeichen\s+(\S+?),\s*Tel\.?:\s*(\+?[\d ()/-]*\d)", text)
    if m:
        d["dqs_zeichen"], d["dqs_telefon"] = m.group(1), m.group(2).strip()
    such("dqs_email", r"\nE-Mail\s+(\S+@\S+)")
    m = re.search(r"Unternehmen:\s*(.+?),\s*(.+?)\s+(\d{4,5})\s+(.+)", text)
    if m:
        d["unternehmen"] = {"name": m.group(1).strip(), "strasse": m.group(2).strip(), "plz": m.group(3),
                            "ort": m.group(4).strip()}
    m = re.search(r"Regelwerk\(e\)\s+(.+)", text)
    if m:
        d["regelwerke"] = [x.strip() for x in re.split(r"\s*[,;]\s*", m.group(1)) if x.strip()]
    d["positionen"] = _positionen(text)
    m = re.search(r"Positionssumme\s+([\d.]+,\d\d)\s*EUR", text)
    if m:
        d["positionssumme_eur"] = _zahl(m.group(1))
    m = re.search(r"Auditleiter/Auditoren-Nr\.:\s*(.+?),\s*(\d+)", text)
    if m:
        d["auditleiter"], d["auditoren_nr"] = m.group(1).strip(), m.group(2)
    m = re.search(r"Telefon, E-Mail:\s*([+\d ()/-]+?),\s*(\S+@\S+)", text)
    if m:
        d["auditor_telefon"], d["auditor_email"] = m.group(1).strip(), m.group(2).strip()
    m = re.search(r"Stand Basisdaten:\s*(\d+)\s*Mitarbeiter[^,\n]*,\s*" + DATUM, text)
    if m:
        d["mitarbeiter"], d["stand_basisdaten"] = int(m.group(1)), _iso(m.group(2))
    eac = re.findall(r"EAC\s+(\d+(?:\.\d+)?(?:\s*,\s*\d+(?:\.\d+)?)*)", text)
    if eac:
        d["eac"] = eac[0].replace(" ", "")
    # „Termin/Anzahl Tage“-Zeilen (Basisdaten je Position)
    d["termine"] = [{"termin": t.strip(), "personentage": _zahl(pt)}
                    for t, pt in re.findall(r"Termin/Anzahl Tage:\s*(.+?),\s*([\d.,]+)\s*PT", text)]
    # Kenntnisse des Audit-Teams
    team = []
    m = re.search(r"Kenntnisse des Audit-Teams\s*\n.*?\n(.*?)(?:\nAnsprechpartner|\nAuditsprache|\Z)", text, re.S)
    if m:
        for z in m.group(1).splitlines():
            mm = re.match(r"\s*(.+?)\s+([A-Z][A-Z0-9]{2,})\s+(\S+)\s+([A-Za-z]+):\s*(.+)", z)
            if mm:
                team.append({"name": mm.group(1), "regelwerk_code": mm.group(2), "codegruppe": mm.group(3),
                             "akkreditierung": mm.group(4), "branchen": mm.group(5).strip()})
    d["auditteam"] = team
    m = re.search(r"Ansprechpartner beim Kunden:\s*(.+?)(?:,\s*Email:\s*(\S+?))?(?:,\s*Tel\.?:\s*([+\d ()/-]*))?\s*(?:\n([+\d ()/-]{6,}))?\s*\n", text)
    if m:
        d["ansprechpartner"] = {"name": m.group(1).strip(), "email": (m.group(2) or "").rstrip(","),
                                "telefon": " ".join(x.strip() for x in (m.group(3), m.group(4)) if x and x.strip())}
    such("auditsprache", r"Auditsprache:[ \t]*(\S+)")
    m = re.search(r"\n\s*(?:Herrn|Frau)\s+(.+?)(?:\s+No)?\s*\n", text)
    if m:
        d["empfaenger"] = m.group(1).strip()
    # Kontaktdaten je Person aus den Basisdaten („Auditleiter/Auditoren-Nr.: Name, Nr“ + „Telefon, E-Mail: …“)
    kontakte = {}
    for m in re.finditer(r"([A-Za-zÄÖÜäöü -]+?)/Auditoren-Nr\.:\s*(.+?),\s*(\d+)\s*\n\s*Telefon, E-Mail:\s*([+\d ()/-]*?),\s*(\S+@\S+)", text):
        kontakte.setdefault(m.group(2).strip(), {"auditoren_nr": m.group(3), "telefon": m.group(4).strip(),
                                                 "email": m.group(5).strip(), "rolle": _rolle(m.group(1).strip())})
    d["kontakte"] = kontakte
    d["version"] = AUSWERTUNG_VERSION
    d["zuordnungen"] = basis_bloecke(text, d["positionen"])
    d["auditoren_stunden"] = auditoren_stunden(d)
    d["standorte"] = standorte_aus_positionen(d)
    such("zertifizierungsstelle", r"Akkreditierung der folgenden \"DQS-Zertifizierungsstelle\"\s*\n?durchgeführt:\s*\n(.+)")
    return d


def _ist(a: str, b: str) -> bool:
    n = lambda x: re.sub(r"[^a-zäöüß]", "", re.sub(r"\b(herrn?|frau|dr|prof)\.?\s", "", (x or "").lower() + " "))
    return bool(n(a)) and n(a) == n(b)


_BLOCK = re.compile(
    r"(?P<rolle>[A-Za-zÄÖÜäöü -]+?)/Auditoren-Nr\.:\s*(?P<name>.+?),\s*(?P<nr>\d+)\s*\n"
    r"(?:\s*Telefon, E-Mail:\s*(?P<tel>[^\n]*?),\s*(?P<mail>\S+@\S+)\s*\n)?"
    r"\s*AZ/Standort:\s*(?P<az>\d+)\s*,\s*(?P<ort>[^\n]+)\n"
    r"(?:\s*Regelwerk:\s*(?P<rw>[^\n]+)\n)?"
    r"\s*Termin/Anzahl Tage:\s*(?P<termin>[^\n]+?),\s*(?P<pt>[\d.,]+)\s*PT"
    r"(?:\s*\n\s*Stand Basisdaten:\s*(?P<ma>\d+)\s*Mitarbeiter)?")


def _ueberlapp(a1: str, a2: str, b1: str, b2: str) -> int:
    from datetime import date
    if not (a1 and b1):
        return -1
    x = max(date.fromisoformat(a1), date.fromisoformat(b1))
    y = min(date.fromisoformat(a2 or a1), date.fromisoformat(b2 or b1))
    return (y - x).days + 1


def basis_bloecke(text: str, positionen: list[dict]) -> list[dict]:
    """Ben (19.12.2026): die Aufstellung unten in der Bestellung – je Block Person (Auditleiter/Co-Auditor …), Standort
    (AZ, Firmierung, Ort, EAC), Regelwerk und „Termin/Anzahl Tage“. Daraus kommen die beauftragten Tage je Auditor und
    die Auditzeit je Standort. Die Phase (Stufe 1, Audit, Bericht) kommt von der passenden Position (gleiche Menge und
    überlappender Termin, sonst gleiche Menge ohne Termin, sonst überlappender Termin)."""
    rein = "\n".join(z for z in text.splitlines()
                     if not re.match(r"\s*(Seite \d+ von \d+|Bestellung Nr\.\s*B\d+DQS|de|No)\s*$", z))
    out, benutzt = [], set()
    for m in _BLOCK.finditer(rein):
        teile = [x.strip() for x in m.group("ort").split(",") if x.strip()]
        eac = ""
        if teile and teile[-1].upper().startswith("EAC"):
            eac = teile.pop()[3:].strip()
        ort = teile.pop() if len(teile) > 1 else ""
        t = re.findall(DATUM, m.group("termin"))
        von, bis = (_iso(t[0]), _iso(t[-1])) if t else ("", "")
        b = {"rolle_text": m.group("rolle").strip(), "rolle": _rolle(m.group("rolle")), "name": m.group("name").strip(),
             "auditoren_nr": m.group("nr"), "telefon": (m.group("tel") or "").strip(), "email": m.group("mail") or "",
             "az": m.group("az"), "standort_name": ", ".join(teile), "ort": ort, "eac": eac,
             "regelwerk": (m.group("rw") or "").strip(), "termin": m.group("termin").strip(), "von": von, "bis": bis,
             "pt": _zahl(m.group("pt")) or 0.0, "mitarbeiter": m.group("ma") or ""}
        menge = lambda p: abs((p.get("menge") or 0) - b["pt"]) < 1e-6
        idx = None
        for k, p in enumerate(positionen):
            if k not in benutzt and menge(p) and _ueberlapp(von, bis, p.get("von", ""), p.get("bis", "")) > 0:
                idx = k
                break
        if idx is None:
            idx = next((k for k, p in enumerate(positionen) if k not in benutzt and menge(p) and not p.get("von")), None)
        if idx is not None:
            benutzt.add(idx)
        else:
            best = max(((_ueberlapp(von, bis, p.get("von", ""), p.get("bis", "")), str(p.get("az_standort") or "") == b["az"], -k)
                        for k, p in enumerate(positionen)), default=(0, False, None))
            idx = -best[2] if best[0] > 0 else None
        b["position"] = positionen[idx]["pos"] if idx is not None else ""
        b["phase"] = positionen[idx]["phase"] if idx is not None else "audit"
        out.append(b)
    return out


def auditoren_stunden(d: dict) -> list[dict]:
    """Beauftragte Zeit je Person. Eine Position gehört den dort genannten Co-Auditoren/Auditoren/Experten; nennt sie
    nur den Auditleiter (oder niemanden), gehört sie dem Auditleiter bzw. dem Empfänger der Bestellung.
    Stunden = (Stufe 1 + Audit) × 8 h; Bericht und Sonstiges werden getrennt gezeigt."""
    lead = d.get("auditleiter") or d.get("empfaenger") or ""
    out: list[dict] = []

    def person(name: str, rolle: str) -> dict:
        e = next((x for x in out if _ist(x["name"], name)), None)
        if e is None:
            e = {"name": name, "rolle": "auditleiter" if _ist(name, lead) else rolle,
                 "stufe1_pt": 0.0, "audit_pt": 0.0, "bericht_pt": 0.0, "sonst_pt": 0.0}
            out.append(e)
        elif rolle == "auditleiter":
            e["rolle"] = "auditleiter"
        return e

    if lead:
        person(lead, "auditleiter")
    bloecke = d.get("zuordnungen") or []
    for b in bloecke:   # Aufstellung unten in der Bestellung ist maßgeblich
        e = person(b["name"], b["rolle"])
        k = {"stufe1": "stufe1_pt", "audit": "audit_pt", "bericht": "bericht_pt"}.get(b["phase"], "sonst_pt")
        e[k] = round(e[k] + b["pt"], 3)
    for p in ([] if bloecke else d.get("positionen") or []):
        pers = p.get("personen") or []
        for x in pers:
            person(x["name"], x["rolle"])
        andere = [x for x in pers if x["rolle"] != "auditleiter"]
        wer = [x["name"] for x in andere] or [x["name"] for x in pers if x["rolle"] == "auditleiter"] or ([lead] if lead else [])
        if (p.get("einheit") or "PT") != "PT" or not wer:
            continue
        menge = (p.get("menge") or 0.0) / len(wer)
        k = {"stufe1": "stufe1_pt", "audit": "audit_pt", "bericht": "bericht_pt"}.get(p.get("phase"), "sonst_pt")
        for n in wer:
            e = person(n, "coauditor")
            e[k] = round(e[k] + menge, 3)
            if len(wer) > 1:
                e["geteilt"] = True
    for t in d.get("auditteam") or []:   # „Kenntnisse des Audit-Teams“: alle Mitglieder des Teams
        person(t["name"], "coauditor")
    for e in out:
        k = next((v for n, v in (d.get("kontakte") or {}).items() if _ist(n, e["name"])), {}) \
            or next((b for b in bloecke if _ist(b["name"], e["name"])), {})
        for f in ("auditoren_nr", "telefon", "email"):
            if k.get(f):
                e[f] = k[f]
        e["stunden"] = round((e["stufe1_pt"] + e["audit_pt"]) * 8, 2)
    return out


def standorte_aus_positionen(d: dict) -> list[dict]:
    """Standorte der Bestellung: je „AZ/Standort“ (sonst je Anschrift) mit Anschrift, Terminen und Personentagen."""
    out: list[dict] = []
    for p in d.get("positionen") or []:
        adr = _anschrift(p.get("anschrift") or [])
        az = str(p.get("az_standort") or "").strip()
        if not az and not (adr.get("strasse") or adr.get("ort")):
            continue
        s = next((x for x in out if (az and x["az"] == az) or (not az and not x["az"] and x["strasse"] == adr.get("strasse", "")
                                                                 and x["plz"] == adr.get("plz", ""))), None)
        if s is None:
            s = {"az": az, "name": "", "strasse": "", "plz": "", "ort": "", "land": "", "stufe1_pt": 0.0, "audit_pt": 0.0,
                 "von": "", "bis": "", "regelwerke": {}, "auditoren": []}
            out.append(s)
        for f in ("name", "strasse", "plz", "ort", "land"):
            if adr.get(f) and not s[f]:
                s[f] = adr[f]
        if (p.get("einheit") or "PT") == "PT" and p.get("phase") in ("stufe1", "audit"):
            s[p["phase"] + "_pt"] = round(s[p["phase"] + "_pt"] + (p.get("menge") or 0), 3)
            if p["phase"] == "audit":
                st = tn.norm_standard(p.get("regelwerk") or "")
                key = st[0] if st else (p.get("regelwerk") or p.get("regelwerk_code") or "")
                s["regelwerke"][key] = round(s["regelwerke"].get(key, 0) + (p.get("menge") or 0), 3)
                if p.get("von") and (not s["von"] or p["von"] < s["von"]):
                    s["von"] = p["von"]
                if p.get("bis") and (not s["bis"] or p["bis"] > s["bis"]):
                    s["bis"] = p["bis"]
        for x in p.get("personen") or []:
            if x["name"] not in s["auditoren"]:
                s["auditoren"].append(x["name"])
    bloecke = d.get("zuordnungen") or []
    if bloecke:   # Auditzeit je Standort aus der Aufstellung unten (alle Auditoren)
        for s in out:
            s["stufe1_pt"], s["audit_pt"], s["regelwerke"], s["von"], s["bis"], s["auditoren"] = 0.0, 0.0, {}, "", "", []
        for b in bloecke:
            s = next((x for x in out if x["az"] == b["az"]), None)
            if s is None:
                s = {"az": b["az"], "name": b["standort_name"], "strasse": "", "plz": "", "ort": b["ort"], "land": "",
                     "stufe1_pt": 0.0, "audit_pt": 0.0, "von": "", "bis": "", "regelwerke": {}, "auditoren": []}
                out.append(s)
            if not s["name"]:
                s["name"] = b["standort_name"]
            if not s["ort"]:
                s["ort"] = b["ort"]
            if b.get("eac"):
                s["eac"] = b["eac"]
            if b.get("mitarbeiter"):
                s["mitarbeiter"] = b["mitarbeiter"]
            if b["phase"] in ("stufe1", "audit"):
                s[b["phase"] + "_pt"] = round(s[b["phase"] + "_pt"] + b["pt"], 3)
            if b["phase"] == "audit":
                st = tn.norm_standard(b.get("regelwerk") or "")
                key = st[0] if st else (b.get("regelwerk") or "")
                s["regelwerke"][key] = round(s["regelwerke"].get(key, 0) + b["pt"], 3)
                if b["von"] and (not s["von"] or b["von"] < s["von"]):
                    s["von"] = b["von"]
                if b["bis"] and (not s["bis"] or b["bis"] > s["bis"]):
                    s["bis"] = b["bis"]
            if b["name"] not in s["auditoren"]:
                s["auditoren"].append(b["name"])
    u = d.get("unternehmen") or {}
    for s in out:
        if not s["name"] and u.get("name"):
            s["name"] = u["name"]
        s["sitz"] = (not s["strasse"] and _ist(s["name"], u.get("name", "")) and _ist(s["ort"], u.get("ort", ""))) or bool(u.get("strasse")) and re.sub(r"\W", "", s["strasse"].lower()) == re.sub(r"\W", "", u["strasse"].lower()) \
            and s["plz"] == u.get("plz", "")
    return out


def kandidaten(d: dict, datei: str) -> tuple[list[dict], list[dict]]:
    """Kandidaten fürs Stammdatenblatt und Standard-Datensätze (wie bei der TNC-Beauftragung)."""
    out, recs = [], []

    def add(feld, wert, wo):
        if wert not in (None, ""):
            out.append({"feld": feld, "wert": str(wert), "datei": datei, "fundstelle": wo})

    u = d.get("unternehmen") or {}
    add("Organisation", u.get("name"), "„Unternehmen“")
    add("Strasse", u.get("strasse"), "„Unternehmen“")
    add("PLZ", u.get("plz"), "„Unternehmen“")
    add("Ort", u.get("ort"), "„Unternehmen“")
    if u.get("strasse"):
        add("Standort", f"{u.get('strasse')}, {u.get('plz', '')} {u.get('ort', '')}".strip(), "„Unternehmen“")
    add("DQSAZ", d.get("az_standort"), "„AZ Standort“")
    add("Auftragsnummer", d.get("auftragsnummer"), "„Auftragsnummer“")
    ap = d.get("ansprechpartner") or {}
    add("Auditbeauftragter", ap.get("name"), "„Ansprechpartner beim Kunden“")
    add("EMail", ap.get("email"), "„Ansprechpartner beim Kunden“")
    add("Telefon", ap.get("telefon"), "„Ansprechpartner beim Kunden“")
    add("Auditleiter", d.get("auditleiter"), "„Auditleiter/Auditoren-Nr.“")
    add("EMailAuditleiter", d.get("auditor_email"), "„Telefon, E-Mail“ des Auditleiters")
    # Ben (19.12.2026): Co-Auditoren und Fachexperten aus der Bestellung ins Auditteam
    stunden = d.get("auditoren_stunden") if "auditoren_stunden" in d else auditoren_stunden(d)
    co = [e for e in stunden if e["rolle"] in ("coauditor",)]
    ex = [e for e in stunden if e["rolle"] == "experte"]
    for i, e in enumerate(co[:6], 1):
        wo = "Positionen (Co-Auditor/Auditor)" if e["stufe1_pt"] or e["audit_pt"] else "„Kenntnisse des Audit-Teams“"
        add(f"Auditor{i}", e["name"], wo)
        add(f"EMailAuditor{i}", e.get("email"), "„Telefon, E-Mail“")
    for i, e in enumerate(ex[:6], 1):
        add(f"Experte{i}", e["name"], "Positionen (Fachexperte)")
    add("Mitarbeiter", d.get("mitarbeiter"), "„Stand Basisdaten“")
    add("Vorgabe_EAC", d.get("eac"), "„EAC“")
    add("Sprache", d.get("auditsprache"), "„Auditsprache“")
    pos = d.get("positionen") or []
    audit = [p for p in pos if p.get("phase") == "audit" and p.get("von")]
    s1 = [p for p in pos if p.get("phase") == "stufe1" and p.get("von")]
    if audit:
        add("Von", min(p["von"] for p in audit), f"Position {audit[0]['pos']} „{audit[0]['beschreibung']}“, Termin")
        add("Bis", max(p["bis"] for p in audit), f"Position {audit[0]['pos']} „{audit[0]['beschreibung']}“, Termin")
    if s1:
        add("Stufe1Von", min(p["von"] for p in s1), f"Position {s1[0]['pos']} „{s1[0]['beschreibung']}“, Termin")
        add("Stufe1Bis", max(p["bis"] for p in s1), f"Position {s1[0]['pos']} „{s1[0]['beschreibung']}“, Termin")
    art = next((p.get("auditart") for p in audit + s1 + pos if p.get("auditart")), "")
    for rw in d.get("regelwerke") or []:
        s = tn.norm_standard(rw)
        if not s:
            continue
        r = {"std": s[0], "datei": datei, "quelle": "„Regelwerk(e)“"}
        if s[1]:
            r["ausgabe"] = s[1]
        if art:
            r["auditart"] = art
        recs.append(r)
    return out, recs


def als_kandidaten(datei: str, data: bytes) -> tuple[list[dict], dict] | None:
    """(Kandidaten inkl. „@standard“, Datensatz) oder None, wenn die Datei keine DQS-Bestellung ist."""
    if Path(datei).suffix.lower() != ".pdf":
        return None
    try:
        text = text_aus_pdf(data)
    except Exception:
        return None
    if not ist_bestellung(text):
        return None
    d = auswerten(text)
    out, recs = kandidaten(d, datei)
    for r in recs:
        out.append({"feld": "@standard", "wert": r, "datei": datei, "fundstelle": r.get("quelle", "")})
    return out, d


# ------------------------------------------------------------------ Speichern und Ablegen

def _warte_ordner(audit_id: str) -> Path:
    return config.data_dir() / "eigene" / audit_id / "dqs_bestellung"


def _frei(ziel: Path) -> Path:
    if not ziel.exists():
        return ziel
    i = 2
    while True:
        c = ziel.with_name(f"{ziel.stem} ({i}){ziel.suffix}")
        if not c.exists():
            return c
        i += 1


def _kopieren(data: bytes, ziel: Path) -> Path | None:
    """Ablegen ohne Überschreiben; liegt dieselbe Datei schon da, nichts tun."""
    if ziel.exists() and ziel.read_bytes() == data:
        return None
    ziel = _frei(ziel)
    ziel.parent.mkdir(parents=True, exist_ok=True)
    with open(ziel, "xb") as f:
        f.write(data)
    return ziel


def speichern(audit_id: str, datei: str, data: bytes, d: dict, kind: str = KIND, schluessel: str = "bestellnummer",
              titel: str = "DQS-Bestellung") -> dict:
    """Datensatz speichern (je Bestellnummer bzw. Schlüssel ein Eintrag) und Datei ablegen."""
    from . import audits
    a = audits.get_audit(audit_id)
    name = Path(datei).name or "Bestellung.pdf"
    folder = audits.audit_folder(a)
    if a["phase"] == "angelegt" and folder and folder.exists():
        ziel = _kopieren(data, folder / name)
        ablage = (ziel or folder / name).relative_to(folder).as_posix()
        wo = "auditordner"
    else:
        _kopieren(data, _warte_ordner(audit_id) / name)
        ablage, wo = name, "wartet"
    eintrag = {**d, "datei": name, "ablage": ablage, "abgelegt": wo, "eingelesen": db.now()}
    nr = d.get(schluessel) or name
    with db.tx() as con:
        rows = con.execute("SELECT id, data FROM items WHERE audit_id=? AND kind=?", (audit_id, kind)).fetchall()
        alt = next((r for r in rows if (db.pj(r["data"], {}).get(schluessel) or db.pj(r["data"], {}).get("datei")) == nr), None)
        if alt:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?",
                        (db.j(eintrag), db.now(), alt["id"], audit_id))
        else:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, kind, db.j(eintrag), len(rows) + 1, db.now(), db.now()))
        db.log(con, audit_id, f"{titel} eingelesen", f"{nr} ({'im Auditordner' if wo == 'auditordner' else 'wird beim Anlegen in den Auditordner gelegt'})")
    return eintrag


def liste(audit_id: str, kind: str = KIND) -> list[dict]:
    return [{**db.pj(r["data"], {}), "_id": r["id"]} for r in db.conn().execute(
        "SELECT id, data FROM items WHERE audit_id=? AND kind=? ORDER BY position, id", (audit_id, kind))]


def nach_anlegen(audit_id: str, folder: Path) -> list[str]:
    """Beim Anlegen des Auditordners: vorher eingelesene Bestellungen in den Auditordner legen."""
    q = _warte_ordner(audit_id)
    if not q.is_dir():
        return []
    out = []
    for p in sorted(q.iterdir()):
        if p.is_file():
            data = p.read_bytes()
            ziel = _kopieren(data, folder / p.name) or folder / p.name
            out.append(ziel.name)
            if ziel.exists() and ziel.read_bytes() == data:
                p.unlink()  # nur die Wartekopie im Datenordner; die Bestellung liegt jetzt im Auditordner
    with db.tx() as con:
        for r in con.execute("SELECT id, data FROM items WHERE audit_id=? AND kind IN (?, ?, ?, ?, ?, ?)",
                             (audit_id, KIND, "dqsjat", "dqsplan", "dqszeitplan", "dqsprozesse", "dqszyklusplan")).fetchall():
            d = db.pj(r["data"], {})
            if d.get("abgelegt") == "wartet":
                d["abgelegt"] = "auditordner"
                con.execute("UPDATE items SET data=? WHERE id=? AND audit_id=?", (db.j(d), r["id"], audit_id))
    return out


# ------------------------------------------------------------------ Standortliste und Auditteam (Ben, 19.12.2026)

def _standard_index(sd: dict, std: str, aktiv: list[int]) -> int | None:
    for i in aktiv:
        s = tn.norm_standard(str(sd.get(f"Standard{i}") or ""))
        if s and s[0] == std:
            return i
    return aktiv[0] if len(aktiv) == 1 else None


def _h(pt: float) -> str:
    return tn._zahl(pt * 8) if pt else ""


def standorte_uebernehmen(audit_id: str, d: dict, alt: dict | None = None) -> dict:
    """Standorte der Bestellung in die Standortliste der Stammdaten: bekannte Standorte (gleiches AZ, gleiche Firmierung
    oder Anschrift) werden nur ergänzt – vorhandene Angaben bleiben stehen –, die übrigen neu angelegt. Je Standort:
    Anschrift, AZ, Termin des Audits und die Stunden des Audits (PT × 8 h, ohne Stufe 1) beim passenden Standard."""
    from . import audits, standorte as so
    best = d.get("standorte") or standorte_aus_positionen(d)
    if not best:
        return {"neu": 0, "ergaenzt": 0}
    sd = dict(audits.get_audit(audit_id)["stammdaten"])
    liste = so.liste(sd)
    if not liste:
        liste = so.ordnen(so.bereinigen([{"zentrale": True}]), sd)
    aktiv = [i for i in range(1, 5) if str(sd.get(f"Standard{i}") or "").strip() not in ("", "---")]
    neu = ergaenzt = 0

    def dauer_von(bb):
        out = {}
        for std, pt in (bb.get("regelwerke") or {}).items():
            k = _standard_index(sd, std, aktiv)
            key = f"dauer{k}" if k else "dauer"
            out[key] = out.get(key, 0) + pt
        return {k: _h(v) for k, v in out.items()}
    # Werte, die eine frühere Auswertung derselben Bestellung eingetragen hat, dürfen ersetzt werden (nicht Bens eigene)
    frueher = {x.get("az"): {**dauer_von(x), "von": x.get("von", ""), "bis": x.get("bis", "")}
               for x in ((alt or {}).get("standorte") or []) if x.get("az")}
    for b in best:
        def passt(x):
            if b["az"] and str(x.get("az") or "") == b["az"]:
                return True
            if x.get("zentrale") and b.get("sitz"):
                return True
            if b["strasse"] and so._n(x.get("strasse")) == so._n(b["strasse"]) and so._n(x.get("plz") or x.get("ort")) == so._n(b["plz"] or b["ort"]):
                return True
            return bool(b["name"]) and not b["strasse"] and so._n(x.get("name")) == so._n(b["name"])
        i = next((k for k, x in enumerate(liste) if passt(x)), None)
        e = dict(liste[i]) if i is not None else {a: (False if a in so.BOOL else "") for a in so.ATTRS}
        vorher = dict(e)
        werte = {"az": b["az"], "von": b["von"], "bis": b["bis"], "personen": str(b.get("mitarbeiter") or "")}
        if e.get("zentrale") or b.get("sitz"):
            werte.pop("personen")   # beim Sitz steht in den Basisdaten die Mitarbeiterzahl des ganzen Unternehmens
        else:
            werte.update({f: b[f] for f in ("name", "strasse", "plz", "ort", "land")})
        werte.update(dauer_von(b))
        fr = frueher.get(b["az"]) or {}
        for f, v in werte.items():
            cur = str(e.get(f) or "").strip()
            if v and (not cur or (fr.get(f) and cur == fr[f])):
                e[f] = v
        if b.get("audit_pt") and i is None:
            e["auditiert"] = True
        if i is None:
            liste.append(e)
            neu += 1
        elif e != vorher:
            liste[i] = e
            ergaenzt += 1
    if neu or ergaenzt or not so.bereinigen(sd.get("Standorte")):
        audits.update_stammdaten(audit_id, {"Standorte": liste})
    return {"neu": neu, "ergaenzt": ergaenzt}


def datei_bytes(audit_id: str, e: dict) -> bytes | None:
    from . import audits
    folder = audits.audit_folder(audits.get_audit(audit_id))
    for p in ([folder / e["ablage"]] if folder and e.get("abgelegt") == "auditordner" and e.get("ablage") else []) + \
             [_warte_ordner(audit_id) / str(e.get("datei") or "")]:
        if p.is_file():
            return p.read_bytes()
    return None


def neu_auswerten(audit_id: str) -> dict:
    """Bereits eingelesene Bestellungen erneut auswerten (Auditteam mit Stunden, Standorte) und übernehmen:
    leere Felder des Auditteams werden gefüllt, abweichende Werte erscheinen als Konflikt (nichts still überschrieben)."""
    from . import audits
    alle, fehlt = [], []
    for e in liste(audit_id):
        data = datei_bytes(audit_id, e)
        if data is None:
            fehlt.append(e.get("datei") or e.get("bestellnummer") or "?")
            continue
        r = als_kandidaten(e.get("datei") or "Bestellung.pdf", data)
        if not r:
            continue
        c, d = r
        speichern(audit_id, e.get("datei") or "Bestellung.pdf", data, d)
        alle.append((c, d, e))
    if not alle:
        raise audits.Fehler("Keine eingelesene DQS-Bestellung gefunden" + (f" (Datei fehlt: {', '.join(fehlt)})" if fehlt else "") + ".")
    team = {"Auditleiter", "EMailAuditleiter"} | {f"{p}{i}" for p in ("Auditor", "EMailAuditor", "Experte") for i in range(1, 7)}
    kand = [x for c, _, _ in alle for x in c if x["feld"] in team]
    res = audits.apply_candidates(audit_id, kand, []) if kand else {"uebernommen": [], "konflikte": []}
    st = {"neu": 0, "ergaenzt": 0}
    for _, d, alt in alle:
        r = standorte_uebernehmen(audit_id, d, alt)
        st["neu"] += r["neu"]
        st["ergaenzt"] += r["ergaenzt"]
    return {"uebernommen": res.get("uebernommen", []), "konflikte": res.get("konflikte", []), "standorte": st,
            "fehlt": fehlt}
