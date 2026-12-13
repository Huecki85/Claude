"""Gezieltes Auslesen von TÜV-NORD-Beauftragungen (PDF) und Kundeninformationen (docx).

Die Erkennung erfolgt am Inhalt, nicht am Dateinamen. Werte, die zu einem Standard gehören
(Zertifikatsnummer, Auditnummer, gültig bis, Auditart …), werden zunächst als „Standard-Datensatz“
gesammelt und erst in `zuordnen` auf Standard 1–4 des Audits verteilt – bereits gewählte Standards
behalten ihre Position, neue werden angehängt.
"""
from __future__ import annotations

import re

from . import wordsync

DATUM = r"(\d{1,2}\.\d{1,2}\.\d{4})"

# „DIN EN ISO 9001:2015“, „ISO/IEC 27017:2015“, „ISO 27001“, „IS0 27001“ (Tippfehler mit Null)
_STD = re.compile(r"(?:DIN\s+EN\s+)?IS[O0](?:\s*/\s*IEC)?\s*(\d{4,5}(?:-\d)?)(?:\s*:\s*(\d{4}))?", re.I)

_AUDITART = [
    (r"\b1\.\s*(?:ÜA|Überwachung)", "1. Überwachungsaudit"),
    (r"\b2\.\s*(?:ÜA|Überwachung)", "2. Überwachungsaudit"),
    (r"\b3\.\s*(?:ÜA|Überwachung)", "3. Überwachungsaudit"),
    (r"\b4\.\s*(?:ÜA|Überwachung)", "4. Überwachungsaudit"),
    (r"\b5\.\s*(?:ÜA|Überwachung)", "5. Überwachungsaudit"),
    (r"\b(?:RZ|Re-?Zert|Rezert)", "Re-Zertifizierungsaudit"),
    (r"\bTransfer", "Transfer Audit"),
    (r"\bVoraudit", "Voraudit"),
    (r"\b(?:ZA|Erstzert|Zertifizierungsaudit)\b", "Zertifizierungsaudit"),
]


def norm_standard(text: str) -> tuple[str, str] | None:
    """('ISO 27017', '2015') aus beliebiger Schreibweise."""
    m = _STD.search(text or "")
    if not m:
        return None
    return f"ISO {m.group(1)}", m.group(2) or ""


def _iso(d: str) -> str:
    x = wordsync.parse_date(d)
    return x.isoformat() if x else ""


def _rec(recs: list, std: str) -> dict:
    for r in recs:
        if r["std"] == std:
            return r
    r = {"std": std}
    recs.append(r)
    return r


# ------------------------------------------------------------------ Beauftragung (PDF-Text)

def ist_beauftragung(text: str) -> bool:
    return "Beauftragung" in text and re.search(r"Auftrags-?\s*Nr", text) is not None


def beauftragung(text: str, datei: str) -> tuple[list[dict], list[dict]]:
    """Rückgabe: (einfache Kandidaten, Standard-Datensätze)."""
    out, recs = [], []

    def add(feld, wert, wo):
        if wert:
            out.append({"feld": feld, "wert": wert, "datei": datei, "fundstelle": wo})

    m = re.search(r"Auftrags-?\s*Nr\.?\s*(80031\d+|\d{8,})", text)
    if m:
        add("Auftragsnummer", m.group(1), "Kopf „Auftrags-Nr.“")
    m = re.search(r"Audit\s+spätestens\s+am:?\s*" + DATUM, text)
    if m:
        add("Vorgabe_RelevDat", _iso(m.group(1)), "„Audit spätestens am“")
    # Kunde
    m = re.search(r"Anschrift\s+Kunde:\s*(.+?)\n(.*?)\n(.*?)\n(.*?)\n(.*?)\n", text)
    if m:
        name, strasse, plzort = (x.strip() for x in m.groups()[:3])
        add("Organisation", name, "Anschrift Kunde")
        add("Strasse", strasse, "Anschrift Kunde")
        mo = re.match(r"(\d{4,5})\s+(.+)", plzort)
        if mo:
            add("PLZ", mo.group(1), "Anschrift Kunde")
            add("Ort", mo.group(2), "Anschrift Kunde")
        for zeile in m.groups()[3:]:
            z = zeile.strip()
            if re.match(r"(Herr|Frau)\b", z):
                add("Auditbeauftragter", z, "Anschrift Kunde")
    m = re.search(r"Anschrift\s+Kunde:.*?\n\s*Tel:?\s*([\d /+()-]{5,})", text, re.S)
    if m:
        add("Telefon", m.group(1).strip(), "Anschrift Kunde")
    m = re.search(r"Mitarbeiter:\s*(\d+)", text)
    if m:
        add("Mitarbeiter", m.group(1), "Anschrift Kunde „Mitarbeiter“")
    # Auditteam
    m = re.search(r"Auditteamleiter(?:/Prüfer)?:\s*(.+)", text)
    if m:
        add("Auditleiter", m.group(1).strip(), "„Auditteamleiter“")
    for nr, name in re.findall(r"Auditor-(\d):\s*(.+)", text):
        i = int(nr) - 1  # Auditor-2 -> Auditteam 1
        if 1 <= i <= 6:
            add(f"Auditor{i}", name.strip(), f"„Auditor-{nr}“")
    # Zertifikate: „44100242452   35430496   ISO 9001 …“ und darunter „- Gültig bis: 29.01.2029“
    for m in re.finditer(r"(44\d{9})\s+(35\d{6})\s+(.+?)\n\s*-?\s*Gültig\s+bis:?\s*" + DATUM, text):
        s = norm_standard(m.group(3))
        if not s:
            continue
        r = _rec(recs, s[0])
        r.update(tp=m.group(1), audit=m.group(2), gueltig=_iso(m.group(4)),
                 quelle=f"Zertifikat {m.group(1)}", datei=datei)
        if s[1]:
            r["ausgabe"] = s[1]
    # Auditart je Position: „700   1. ÜA ISO 27001:2022+ISO 27017+ISO 27018“
    for zeile in text.splitlines():
        art = next((a for pat, a in _AUDITART if re.search(pat, zeile)), None)
        if not art:
            continue
        for sm in _STD.finditer(zeile):
            r = _rec(recs, f"ISO {sm.group(1)}")
            r.setdefault("auditart", art)
            r.setdefault("datei", datei)
            r.setdefault("quelle", "Position „" + zeile.strip()[:60] + "“")
            if sm.group(2):
                r.setdefault("ausgabe", sm.group(2))
    # Zeiten je Position: „710  Audit vor Ort in 2026   46,500 H“, „720  Vor- und Nachbereitung   20,500 H“
    z = beauftragte_zeiten(text)
    if z["audit"]:
        add("Beauftragt_Auditzeit", _zahl(z["audit"]), "Positionen „Audit …“ (Summe, h)")
    if z["stufe1"]:
        add("Beauftragt_AuditzeitS1", _zahl(z["stufe1"]), "Positionen „Stufe 1“ (Summe, h)")
    if z["vn"]:
        add("Beauftragt_VN", _zahl(z["vn"]), "Positionen „Vor- und Nachbereitung“ (Summe, h)")
    # je Position (Kopfzeile mit Standards, darunter die Stunden) -> je Standard; zusammengefasste Standards:
    # Stunden beim ersten Standard, alle erhalten den Gruppentext
    for pos in positionen(text):
        stds = pos["standards"]
        for n, std in enumerate(stds):
            r = _rec(recs, std)
            r.setdefault("datei", datei)
            if len(stds) > 1:
                r["gruppe"] = " + ".join(stds)
            if n == 0:
                for k in ("audit", "stufe1", "vn"):
                    if pos[k]:
                        r["h_" + k] = _zahl(pos[k])
    return out, recs


def _zahl(x: float) -> str:
    return (f"{x:.2f}".rstrip("0").rstrip(".")).replace(".", ",")


def _stunden(zeile: str):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:H|Std\.?|h)\s*$", zeile.strip())
    if not m or re.search(r"Reise|km\b|Pauschale", zeile, re.I):
        return None
    return float(m.group(1).replace(".", "").replace(",", ".")) if "," in m.group(1) else float(m.group(1))


def positionen(text: str) -> list[dict]:
    """Positionen der Beauftragung: [{standards, audit, stufe1, vn}] – Kopfzeile mit Standard(s), darunter Stunden."""
    out, cur = [], None
    for zeile in text.splitlines():
        stds = []
        for sm in _STD.finditer(zeile):
            st = f"ISO {sm.group(1)}"
            if st not in stds:
                stds.append(st)
        h = _stunden(zeile)
        if stds and h is None:
            cur = {"standards": stds, "audit": 0.0, "stufe1": 0.0, "vn": 0.0}
            out.append(cur)
            continue
        if cur is None or h is None:
            continue
        if re.search(r"Vor-?\s*und\s*Nachbereitung|V\s*/\s*N", zeile, re.I):
            cur["vn"] += h
        elif re.search(r"Audit|Prüfung|Stufe", zeile, re.I):
            cur["audit"] += h
            if re.search(r"Stufe\s*-?\s*1|\bS1\b", zeile, re.I):
                cur["stufe1"] += h
    return [p for p in out if p["audit"] or p["vn"]]


def beauftragte_zeiten(text: str) -> dict:
    """Summen der Stunden-Positionen: Audit (inkl. Stufe 1), davon Stufe 1, Vor- und Nachbereitung, Stundenaufteilung."""
    out = {"audit": 0.0, "stufe1": 0.0, "vn": 0.0, "aufteilung": []}
    for zeile in text.splitlines():
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:H|Std\.?|h)\s*$", zeile.strip())
        if not m or re.search(r"Reise|km\b|Pauschale", zeile, re.I):
            continue
        h = float(m.group(1).replace(".", "").replace(",", ".")) if "," in m.group(1) else float(m.group(1))
        if re.search(r"Vor-?\s*und\s*Nachbereitung|V\s*/\s*N", zeile, re.I):
            out["vn"] += h
        elif re.search(r"Audit|Prüfung|Stufe", zeile, re.I) and not re.search(r"^\s*\S+:\s", zeile.strip()):
            out["audit"] += h
            if re.search(r"Stufe\s*-?\s*1|\bS1\b", zeile, re.I):
                out["stufe1"] += h
    m = re.search(r"Stundenaufteilung\s*\n((?:\s*[^\n:]{2,40}:\s*\d+(?:,\d+)?\s*h\s*\n?)+)", text)
    if m:
        for n, h in re.findall(r"([^\n:]{2,40}):\s*(\d+(?:,\d+)?)\s*h", m.group(1)):
            out["aufteilung"].append((n.strip(), float(h.replace(",", "."))))
    return out


# ------------------------------------------------------------------ Kundeninformation (docx-Tabellen)

def ist_kundeninfo(zeilen: list[list[str]]) -> bool:
    return any(z and z[0].startswith("Branchenschlüssel (EA)") for z in zeilen)


def kundeninfo(zeilen: list[list[str]], datei: str) -> tuple[list[dict], list[dict]]:
    out, recs = [], []

    def add(feld, wert, wo):
        if wert:
            out.append({"feld": feld, "wert": wert, "datei": datei, "fundstelle": wo})

    erster_ea = True
    aktuell = None  # Standard-Datensatz des laufenden Blocks „Audit- und Zertifikatsinformationen“
    for z in zeilen:
        if not z:
            continue
        k, v = z[0].strip(), (z[1].strip() if len(z) > 1 else "")
        if k == "Name der Organisation":
            add("Organisation", v, k)
        elif k == "Straße":
            add("Strasse", v, k)
        elif k == "PLZ / Ort / Land":
            m = re.match(r"(\d{4,5})\s+([^/]+)(?:/(.+))?", v)
            if m:
                add("PLZ", m.group(1), k)
                add("Ort", m.group(2).strip(), k)
                if m.group(3):
                    add("Land", m.group(3).strip(), k)
        elif k == "Ansprechpartner":
            add("Auditbeauftragter", v, k)
        elif k.startswith("Telefonnr"):
            add("Telefon", v, k)
        elif k == "E-Mail":
            add("EMail", v, k)
        elif k == "Gesamtanzahl Mitarbeiter":
            add("Mitarbeiter", v, k)
        elif k.startswith("Auditteamleiter (Auditor 1)"):
            add("Auditleiter", v, k)
        elif m := re.match(r"Co-Auditor \(Auditor (\d)\)", k):
            add(f"Auditor{int(m.group(1)) - 1}", v, k)
        elif k == "Aktuelle Auftragsnummer":
            add("Auftragsnummer", v, k)
        elif k == "Branchenschlüssel (EA)" and erster_ea:
            codes = re.findall(r"\b\d{1,2}\.\d{1,2}\b", v)
            if codes:
                add("Vorgabe_EAC", ", ".join(dict.fromkeys(codes)), k)
                erster_ea = False
        elif k == "Audit":
            aktuell = {"audit": (re.match(r"(\d+)", v) or [None, ""])[1]}
        elif k.startswith("Zertifikate / TP") and aktuell is not None:
            m = re.match(r"(\d{11})", v)
            aktuell["tp"] = m.group(1) if m else ""
        elif k == "Zertifizierungs-Dienstleistung" and aktuell is not None:
            s = norm_standard(v)
            if s:
                r = _rec(recs, s[0])
                for kk in ("tp",):
                    if aktuell.get(kk):
                        r[kk] = aktuell[kk]
                if s[1]:
                    r["ausgabe"] = s[1]
                r.update(datei=datei, quelle=f"Zertifikat {aktuell.get('tp', '')}".strip())
                aktuell["rec"] = r
        elif k == "Gültig bis" and aktuell is not None and aktuell.get("rec") is not None:
            d = _iso(v)
            if d:
                aktuell["rec"]["gueltig"] = d
    return out, recs


# ------------------------------------------------------------------ Zuordnung auf Standard 1–4

def zuordnen(recs: list[dict], sd: dict, optionen: list[str], modus: str = "ze") -> list[dict]:
    """Standard-Datensätze in Kandidaten für Standard{i}, Stand{i}, Auditart{i}, ZA{i}, ZNR{i}, Gueltig{i}
    und ZE umwandeln. modus „ze“: ZE = 354…-Nummern, ZA/TP = 44…; „za“: ZA = 354…, TP = 44…."""
    def basis(name):
        s = norm_standard(name or "")
        return s[0] if s else (name or "").strip()

    belegt = {}
    for i in range(1, 5):
        s = sd.get(f"Standard{i}")
        if s and s != "---":
            belegt[i] = basis(sd.get(f"Stand{i}") if s == "Sonstiges" else s)
    # gleiche Standards aus mehreren Dateien zusammenführen (erste Datei zuerst)
    merged: dict[str, dict] = {}
    for r in recs:
        merged.setdefault(r["std"], {}).update({k: v for k, v in r.items() if v and k not in merged.get(r["std"], {})})
    out = []
    ze = []
    for std, r in merged.items():
        i = next((i for i, b in belegt.items() if b == std), None)
        if i is None:
            frei = [i for i in range(1, 5) if i not in belegt]
            if not frei:
                continue
            i = frei[0]
            belegt[i] = std
        datei, wo = r.get("datei", ""), r.get("quelle", std)

        def add(feld, wert):
            if wert:
                out.append({"feld": feld, "wert": wert, "datei": datei, "fundstelle": f"{wo} ({std})"})
        if std in optionen:
            add(f"Standard{i}", std)
            add(f"Stand{i}", r.get("ausgabe", ""))
        else:
            add(f"Standard{i}", "Sonstiges")
            add(f"Stand{i}", std + (":" + r["ausgabe"] if r.get("ausgabe") else ""))
        add(f"Auditart{i}", r.get("auditart", ""))
        add(f"Beauftragt_Audit{i}", r.get("h_audit", ""))
        add(f"Beauftragt_S1{i}", r.get("h_stufe1", ""))
        add(f"Beauftragt_VN{i}", r.get("h_vn", ""))
        add(f"Beauftragt_Gruppe{i}", r.get("gruppe", ""))
        add(f"Gueltig{i}", r.get("gueltig", ""))
        add(f"ZNR{i}", r.get("tp", ""))
        if modus == "za":
            add(f"ZA{i}", r.get("audit", ""))
        else:
            add(f"ZA{i}", r.get("tp", ""))
            if r.get("audit"):
                ze.append((i, r["audit"], datei, wo))
    if ze:
        ze.sort()
        out.append({"feld": "ZE", "wert": ", ".join(x[1] for x in ze), "datei": ze[0][2],
                    "fundstelle": "Zertifikatszeilen (354…-Nummern je Standard)"})
    return out
