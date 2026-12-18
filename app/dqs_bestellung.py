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


def text_aus_pdf(data: bytes) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages)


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
    eac = re.findall(r"EAC\s+(\d+(?:\s*,\s*\d+)*)", text)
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
                                "telefon": (m.group(3) or m.group(4) or "").strip()}
    such("auditsprache", r"Auditsprache:\s*(\S+)")
    such("zertifizierungsstelle", r"Akkreditierung der folgenden \"DQS-Zertifizierungsstelle\"\s*\n?durchgeführt:\s*\n(.+)")
    return d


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
