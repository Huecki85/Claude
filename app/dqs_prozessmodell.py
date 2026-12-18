"""DQS-Prozessmodell für ISO/IEC 27001:2022 (Ben, 18.12.2026).

Quelle: DQS-Whitepaper „Prozessorientierung in ISO/IEC 27001:2022“ – 4 Managementprozesse (K01–K04) für die Kapitel
4–10 und 14 Betriebsprozesse (P01–P14) für die 93 Controls des Anhangs A. Ben: Die Kennungen im Reiter „Managementsystem
und seine Prozesse“ müssen zu dieser Nummerierung passen („E01 muss K01 heißen“). Schreibweise zweistellig wie in den
DQS-Tabellen (K01, P01).
"""
from __future__ import annotations

import re

MODELL = [
    ("K01", "Kontext und ISMS", ["4.1", "4.2", "4.3", "4.4", "6.3", "7.5", "8.1"]),
    ("K02", "Führungs- und Steuerungsprozess", ["5.1", "5.2", "5.3", "6.2", "7.1", "7.2", "7.3", "7.4", "9.3"]),
    ("K03", "Risikomanagement", ["6.1", "8.2", "8.3"]),
    ("K04", "Leistungsbewertung und Verbesserung", ["9.1", "9.2", "10.1", "10.2"]),
    ("P01", "Steuerung der Informationssicherheit (Governance)",
     ["A.5.1", "A.5.2", "A.5.3", "A.5.4", "A.5.5", "A.5.6", "A.5.8", "A.5.24"]),
    ("P02", "Verwaltung der Werte (Asset Management)", ["A.5.9", "A.5.10", "A.5.11", "A.5.14", "A.5.37", "A.6.7", "A.8.1"]),
    ("P03", "Informationsschutz", ["A.5.12", "A.5.13", "A.5.34", "A.8.10", "A.8.11", "A.8.12", "A.8.33"]),
    ("P04", "Personalsicherheit", ["A.6.1", "A.6.2", "A.6.3", "A.6.4", "A.6.5", "A.6.6"]),
    ("P05", "Physische Sicherheit", [f"A.7.{i}" for i in range(1, 15)]),
    ("P06", "System- und Netzwerksicherheit", ["A.8.7", "A.8.18", "A.8.20", "A.8.21", "A.8.22", "A.8.23", "A.8.30", "A.8.34"]),
    ("P07", "Anwendungs- und Systemsicherheit", ["A.8.25", "A.8.26", "A.8.27", "A.8.28", "A.8.29", "A.8.31", "A.8.32"]),
    ("P08", "Sichere Konfiguration", ["A.8.9", "A.8.19", "A.8.24"]),
    ("P09", "Identitäts- und Zugangsverwaltung", ["A.5.15", "A.5.16", "A.5.17", "A.5.18", "A.8.2", "A.8.3", "A.8.4", "A.8.5"]),
    ("P10", "Bedrohungs- und Schwachstellenmanagement", ["A.5.7", "A.8.8"]),
    ("P11", "Aufrechterhaltung der Informationssicherheit", ["A.5.29", "A.5.30", "A.8.6", "A.8.13", "A.8.14"]),
    ("P12", "Sicherheit der Lieferantenbeziehungen", ["A.5.19", "A.5.20", "A.5.21", "A.5.22", "A.5.23"]),
    ("P13", "Recht und Einhaltung (Compliance)", ["A.5.31", "A.5.32", "A.5.33", "A.5.35", "A.5.36"]),
    ("P14", "Umgang mit Informationssicherheitsereignissen",
     ["A.5.25", "A.5.26", "A.5.27", "A.5.28", "A.6.8", "A.8.15", "A.8.16", "A.8.17"]),
]
NR = {nr: (name, controls) for nr, name, controls in MODELL}
_ZU = {c: nr for nr, _, cs in MODELL for c in cs}


def nr_norm(nr: str) -> str:
    """„K1“, „K.01“, „k 1“ → „K01“; andere Kennungen unverändert (ohne Leerzeichen)."""
    s = re.sub(r"\s+", "", str(nr or ""))
    m = re.fullmatch(r"([KP])\.?0*(\d{1,2})", s, re.I)
    return f"{m.group(1).upper()}{int(m.group(2)):02d}" if m else s


def prozess_fuer(control: str) -> str | None:
    """Modell-Prozess (Nr.) eines ISO-27001-Kapitels oder Anhang-A-Controls; Unterkapitel (7.5.3) zählen zum Kapitel."""
    c = str(control or "").strip()
    if c in _ZU:
        return _ZU[c]
    m = re.fullmatch(r"(\d+\.\d+)\.\d+", c)
    return _ZU.get(m.group(1)) if m else None


def bester(controls) -> str | None:
    """Modell-Prozess mit den meisten Treffern für eine Liste von Controls."""
    from collections import Counter
    z = Counter(n for n in (prozess_fuer(c) for c in controls or []) if n)
    return z.most_common(1)[0][0] if z else None


# Ben (18.12.2026): Die Bezeichnungen müssen genau den Prozessnamen im DQS Audit-Manager entsprechen (Auswahlliste
# „Thema/Prozess“, Screenshots), sonst klappt der Import. Sie sind identisch mit den Namen oben.
NAMEN = [name for _, name, _ in MODELL]
_SYNONYME = [(r"personal", "P04"), (r"ereignis|vorfall|vorfäll|incident", "P14"),
             (r"kontinuit|continuity|notfall|aufrechterhaltung|verfügbar", "P11"),
             (r"leistungsbewertung|verbesserung|internes audit", "K04"), (r"risiko", "K03"), (r"lieferant", "P12"),
             (r"schwachstell|bedrohung|patch", "P10"), (r"zugang|identit|berechtigung", "P09"),
             (r"physisch", "P05"), (r"asset|verwaltung der werte", "P02"), (r"recht und einhaltung|compliance", "P13"),
             (r"führungs|fuehrungs|steuerungsprozess|oberste[nr]? leitung", "K02"), (r"kontext", "K01"), (r"governance", "P01")]


def _schl(s: str) -> str:
    return re.sub(r"[^a-z0-9äöüß]+", " ", str(s or "").lower()).strip()


def dqs_name(name: str, nr: str = "") -> str | None:
    """DQS-Prozessname für eine Bezeichnung: über die Kennung (K01–P14), den Namen (auch ohne Zusatz wie „(Compliance)“
    oder mit anderer Schreibweise) oder eindeutige Stichworte. None, wenn nichts passt."""
    from difflib import SequenceMatcher
    n = nr_norm(nr)
    if n in NR:
        return NR[n][0]
    k = _schl(name)
    if not k:
        return None
    for d in NAMEN:
        if _schl(d) == k:
            return d
    for d in NAMEN:   # „Recht und Einhaltung“ → „Recht und Einhaltung (Compliance)“
        g = _schl(re.sub(r"\s*\([^()]*\)\s*$", "", d))
        if g == k or (len(k) >= 10 and (k in _schl(d) or g in k)):
            return d
    beste = max(NAMEN, key=lambda d: SequenceMatcher(None, _schl(d), k).ratio())
    if SequenceMatcher(None, _schl(beste), k).ratio() >= 0.8:
        return beste
    treffer = {nr for muster, nr in _SYNONYME if re.search(muster, str(name), re.I)}
    return NR[treffer.pop()][0] if len(treffer) == 1 else None


def mit_bisher(dqs: str, bisher: str) -> str:
    """„DQS-Prozess – bisheriger Text“ (Ben), wenn sich die bisherige Bezeichnung unterscheidet."""
    b = str(bisher or "").strip()
    return f"{dqs} – {b}" if b and _schl(b) != _schl(dqs) else dqs
