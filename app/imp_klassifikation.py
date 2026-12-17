"""Dokumentenimport: Dokumentfamilie, Profil (TNC/DQS/neutral), Version, Aussteller, Stand und Auditbezug erkennen.

Erkannt wird am Inhalt (Formularnummer, Titel, Aussteller, Feldbezeichnungen, Tabellenaufbau, Blattnamen, typische
Abschnitte). Der Dateiname ist nur ein ergänzender Hinweis (geringes Gewicht). Formularnummern stammen aus den
vorhandenen Vorlagen (TNC Rev 15: A00F200 …; DQS: CF33, CF151, S5_F050) – es werden keine erfunden.
"""
from __future__ import annotations

import re

# (Kennung, Name, Profil, Kategorie, Muster im Inhalt, Muster im Dateinamen)
FAMILIEN = [
    ("tnc_stammdatenblatt", "Auditstammdatenblatt (A00F200)", "TNC", "stammdaten", r"A00F200|Auditstammdatenblatt|Audit-Stammdatenblatt", r"A00F200|stammdaten"),
    ("tnc_auditplan_s1", "Auditplan Stufe 1 (A00F201)", "TNC", "planung", r"A00F201|Auditplan[- ]Stufe 1|Auditplan-1", r"A00F201|auditplan.?1"),
    ("tnc_unabhaengigkeit", "Unabhängigkeitsbestätigung (A00F202)", "TNC", "sonstiges", r"A00F202|Unabhängigkeitsbestätigung", r"A00F202"),
    ("tnc_teilnehmer", "Teilnehmerliste (A00F203)", "TNC", "teilnehmer", r"A00F203|Teilnehmerliste", r"A00F203|teilnehmer"),
    ("tnc_auditplan_s2", "Auditplan Stufe 2 (A00F206)", "TNC", "planung", r"A00F206|Auditplan[- ]Stufe 2|Auditplan-2", r"A00F206|auditplan.?2"),
    ("tnc_bericht", "Auditbericht (A00F207)", "TNC", "bericht", r"A00F207|Auditbericht", r"A00F207|bericht"),
    ("tnc_notizen", "Auditnotizen (A00F211/A00F212)", "TNC", "notizen", r"A00F21[12]|Auditnotizen|Audit notes", r"A00F21[12]|notiz"),
    ("tnc_pruefung_systemdok", "Prüfung Systemdokumente (A00F221)", "TNC", "sonstiges", r"A00F221|Prüfung Systemdokumente", r"A00F221"),
    ("tnc_nk", "Nichtkonformität / Maßnahmen (A00F241)", "TNC", "feststellungen", r"A00F241|Nichtkonformit|Korrekturmaßnahme", r"A00F241|NK"),
    ("tnc_freigabe", "Freigabeprotokoll (A00F251)", "TNC", "sonstiges", r"A00F251|Freigabeprotokoll", r"A00F251"),
    ("tnc_zertifikatsbestellung", "Zertifikatsbestellung (A00F261)", "TNC", "zertifikate", r"A00F261|Zertifikatsbestellung", r"A00F261"),
    ("tnc_anlage", "Anlage zur Auditdokumentation (A00F271)", "TNC", "sonstiges", r"A00F271|Anlage zur Auditdokumentation", r"A00F271"),
    ("tnc_transfer", "Transfer-Checkliste (A00F500)", "TNC", "sonstiges", r"A00F500", r"A00F500"),
    ("dqs_remote", "Bewertung Remote-Audit (CF33)", "DQS", "sonstiges", r"\bCF\s?33\b|Risk assessment for remote audits", r"CF.?33"),
    ("dqs_teilnehmer", "Teilnehmerliste (CF151)", "DQS", "teilnehmer", r"\bCF\s?151\b", r"CF.?151"),
    ("dqs_reisekosten", "Reisekosten-Aufstellung (S5_F050)", "DQS", "abrechnung", r"S5_F050", r"S5_F050"),
    ("bnetza", "BNetzA-/IT-SiKat-Unterlage", "neutral", "bnetza", r"BNetzA|Bundesnetzagentur|IT-Sicherheitskatalog|§\s?11 Abs", r"bnetza|sikat"),
    ("kalkulation", "Kalkulation / Angebot / Zeitaufteilung", "neutral", "kalkulation", r"Kalkulation|Angebot\b|Auditzeitberechnung|Zeitaufteilung|Auditprogramm", r"kalkulation|angebot|auditprogramm"),
    ("zertifikat", "Zertifikat", "neutral", "zertifikate", r"\bZertifikat\b.*\bgültig|Certificate\b.*\bvalid", r"zertifikat|certificate"),
    ("feststellungen", "Feststellungen / Abweichungen", "neutral", "feststellungen", r"Abweichung|Feststellung|Nonconformit|Verbesserungspotenzial", r"feststellung|abweichung|NC"),
    ("standortliste", "Standortliste", "neutral", "stammdaten", r"Standortliste|Liste der Standorte|Standorte im Geltungsbereich", r"standort"),
]
SPEZIAL = {
    "tnc_beauftragung": ("Beauftragung (TÜV NORD)", "TNC", "beauftragung"),
    "tnc_kundeninfo": ("Kundeninformation (TÜV NORD)", "TNC", "beauftragung"),
    "dqs_bestellung": ("Bestellung / Auftrag zur Begutachtung (DQS)", "DQS", "beauftragung"),
    "tnc_kalkulation": ("Kalkulation ACE-Tool (TÜV NORD, A50F_011)", "TNC", "kalkulation"),
    "dqs_jat": ("JAT – Justification of audit time (DQS)", "DQS", "kalkulation"),
    "dqs_plan": ("Auditplan (DQS)", "DQS", "planung"),
    "dqs_zeitplan": ("Auditzeitplan DQS Audit-Manager (Excel)", "DQS", "planung"),
    "excel_plan_klassisch": ("Excel-Auditplan (klassische Vorlage)", "neutral", "planung"),
    "excel_plan_optimiert": ("Excel-Auditplan (optimiert, Control-Mapping)", "neutral", "planung"),
    "word_auditplan": ("Auditplan (Word/PDF, Tabellen „Nr./Uhrzeit“)", "neutral", "planung"),
    "unbekannt": ("Nicht erkannt", "neutral", "unbekannt"),
}


def name_von(fam: str) -> tuple[str, str, str]:
    if fam in SPEZIAL:
        return SPEZIAL[fam]
    for k, n, p, kat, _, _ in FAMILIEN:
        if k == fam:
            return n, p, kat
    return SPEZIAL["unbekannt"]


def alle_familien() -> list[dict]:
    out = [{"id": k, "name": n, "profil": p, "kategorie": kat} for k, n, p, kat, _, _ in FAMILIEN]
    out += [{"id": k, "name": n, "profil": p, "kategorie": kat} for k, (n, p, kat) in SPEZIAL.items()]
    return out


def klassifizieren(dok: dict, dateiname: str) -> dict:
    """Familie nach Inhalt; Dateiname zählt nur, wenn der Inhalt nichts Eindeutiges liefert."""
    text = dok.get("text") or ""
    kopf = text[:6000]
    treffer = []
    for k, n, p, kat, muster, dmuster in FAMILIEN:
        m = list(re.finditer(muster, kopf, re.I))
        if m:
            # Formularnummer (A00F…/CF…) wiegt mehr als ein Titelwort; früher Treffer mehr als später
            gewicht = 3 if re.search(r"A00F|CF|S5_F", m[0].group(0)) else 2
            treffer.append((gewicht + (1 if m[0].start() < 800 else 0), k, "Inhalt: „" + m[0].group(0)[:40] + "“"))
        elif dmuster and re.search(dmuster, dateiname, re.I):
            treffer.append((0.5, k, "nur Dateiname"))
    treffer.sort(key=lambda t: -t[0])
    if treffer and treffer[0][0] >= 2:
        return {"familie": treffer[0][1], "begruendung": treffer[0][2], "sicher": True,
                "alternativen": [t[1] for t in treffer[1:4]]}
    if treffer:
        return {"familie": treffer[0][1], "begruendung": treffer[0][2], "sicher": False, "alternativen": [t[1] for t in treffer[1:4]]}
    return {"familie": "unbekannt", "begruendung": "kein typisches Merkmal gefunden", "sicher": False, "alternativen": []}


def version(text: str) -> str:
    m = re.search(r"\bRev(?:ision)?\.?\s*(\d{1,3})\b", text[:8000], re.I) or re.search(r"\bVersion\s*(\d+(?:\.\d+)*)", text[:8000], re.I)
    return (("Rev " if m.group(0).lower().startswith("rev") else "Version ") + m.group(1)) if m else ""


def aussteller(text: str, profil: str) -> str:
    t = text[:20000]
    if re.search(r"TÜV\s?NORD|TUEV\s?NORD|TÜV NORD CERT", t, re.I):
        return "TÜV NORD CERT"
    if re.search(r"\bDQS\b", t):
        return "DQS"
    return {"TNC": "TÜV NORD CERT", "DQS": "DQS"}.get(profil, "")


def stand(text: str) -> str:
    """Dokumentstand: Datum hinter „Stand“, „Datum“, „erstellt“ o. ä. (ISO)."""
    from . import wordsync
    m = re.search(r"(?i)(Stand|Datum|erstellt(?: am)?|Date)\s*[:.]?\s*(\d{1,2}\.\d{1,2}\.\d{2,4}|\d{4}-\d{2}-\d{2})", text[:20000])
    if m:
        d = wordsync.parse_date(m.group(2))
        return d.isoformat() if d else ""
    return ""


# ------------------------------------------------------------------ Auditbezug

_RECHTSFORM = re.compile(r"\b(gmbh\s*&\s*co\.?\s*kg|gmbh|ag|kg|ohg|se|ug|mbh|e\.?\s?v\.?|kgaa|ltd\.?|inc\.?|llc|b\.?v\.?|s\.?a\.?|co\.?)\b", re.I)


def org_schluessel(name: str) -> str:
    s = _RECHTSFORM.sub(" ", str(name or "").lower())
    s = re.sub(r"[^a-z0-9äöüß]+", " ", s)
    return " ".join(w for w in s.split() if len(w) > 1)


def org_gleich(a: str, b: str) -> bool | None:
    """True/False; None, wenn eine Seite fehlt."""
    ka, kb = org_schluessel(a), org_schluessel(b)
    if not ka or not kb:
        return None
    if ka == kb or ka in kb or kb in ka:
        return True
    wa, wb = set(ka.split()), set(kb.split())
    return len(wa & wb) / max(1, min(len(wa), len(wb))) >= 0.6


def org_im_text(org: str, text: str) -> bool:
    k = org_schluessel(org)
    if not k:
        return False
    return k in org_schluessel(text[:30000])


def jahre(text: str) -> list[int]:
    return sorted({int(j) for j in re.findall(r"\b(20[1-4]\d)\b", text[:30000])})
