"""Normbezug einer Feststellung fachlich bestimmen (Ben, 16.12.2026).

Ben: „mehr Gehirnschmalz, mit der ISO 27002 abgleichen; hier ist es definitiv ein technischer Punkt; immer überlegen,
welche weiteren Controls und/oder Kapitel dazugehören.“

- Mit KI (Einsatzfall „normbezug_bestimmen“, Seite Prompts): die KI bestimmt anhand von Zweck und Umsetzungshinweisen
  der ISO/IEC 27002:2022 den Hauptbezug und die weiteren betroffenen Controls/Kapitel, je mit kurzer Begründung.
  Gültig sind nur Nummern der ISO/IEC 27001:2022 (Kapitel 4–10, Anhang A 5.1–8.34, bei 27019/IT-SiKat auch ENR).
- Ohne KI: Stichwortkatalog (normkatalog) ohne Dateinamen/Versionen, technische Sachverhalte bevorzugen A.8,
  dazu fachlich verwandte Controls aus VERWANDT.
- Der Normtext der ISO 27002 liegt nicht im Programm (urheberrechtlich geschützt). Hat Ben sie in der Wissensablage
  abgelegt (app/wissen.py), gehen passende Controls als Kandidaten und Auszüge als Kontext mit; sonst eigenes Wissen der KI.
"""
from __future__ import annotations

import hashlib
import re

from . import audittrail, fs_norm, ki, normkatalog

NORM_V = 2
ZWECK = "normbezug_bestimmen"

KLAUSELN = {"4.1", "4.2", "4.3", "4.4", "5.1", "5.2", "5.3", "6.1", "6.1.1", "6.1.2", "6.1.3", "6.2", "6.3", "7.1", "7.2",
            "7.3", "7.4", "7.5", "7.5.1", "7.5.2", "7.5.3", "8.1", "8.2", "8.3", "9.1", "9.2", "9.2.1", "9.2.2", "9.3",
            "9.3.1", "9.3.2", "9.3.3", "10.1", "10.2"}

# Fachlich verwandte Controls/Kapitel (eigene Zuordnung nach ISO/IEC 27001/27002:2022, ohne Normtext).
VERWANDT = {
    "A.5.1": ["5.2", "A.5.36", "7.5"], "A.5.2": ["5.3", "A.5.3"], "A.5.3": ["A.8.2", "A.5.15"],
    "A.5.7": ["A.8.8", "A.5.24", "6.1.2"], "A.5.9": ["A.5.10", "A.5.12", "A.8.1", "A.5.11"],
    "A.5.10": ["A.5.9", "A.6.2", "A.8.1"], "A.5.12": ["A.5.13", "A.5.9", "A.8.12"], "A.5.14": ["A.8.24", "A.5.12"],
    "A.5.15": ["A.5.18", "A.8.2", "A.8.3", "A.5.16"], "A.5.16": ["A.5.18", "A.5.17", "A.8.5"],
    "A.5.17": ["A.8.5", "A.5.16"], "A.5.18": ["A.5.15", "A.8.2", "A.6.5"],
    "A.5.19": ["A.5.20", "A.5.22", "A.5.21"], "A.5.20": ["A.5.19", "A.5.22"], "A.5.21": ["A.5.19", "A.5.22"],
    "A.5.22": ["A.5.19", "A.5.20", "9.1"], "A.5.23": ["A.5.19", "A.5.22", "A.8.24"],
    "A.5.24": ["A.5.25", "A.5.26", "A.6.8", "A.5.27"], "A.5.25": ["A.5.24", "A.5.26"], "A.5.26": ["A.5.24", "A.5.27", "A.5.28"],
    "A.5.27": ["A.5.26", "10.2"], "A.5.29": ["A.5.30", "A.8.14"], "A.5.30": ["A.5.29", "A.8.13", "A.8.14"],
    "A.5.31": ["A.5.34", "A.5.32", "4.2"], "A.5.34": ["A.5.31", "A.8.11", "A.8.10"], "A.5.35": ["9.2", "A.5.36"],
    "A.5.36": ["9.1", "A.5.1", "A.5.35"], "A.5.37": ["7.5", "A.8.9"],
    "A.6.1": ["A.6.2"], "A.6.2": ["A.6.6", "A.5.10"], "A.6.3": ["7.2", "7.3"], "A.6.5": ["A.5.11", "A.5.18"],
    "A.6.7": ["A.8.1", "A.7.9", "A.6.2"], "A.6.8": ["A.5.24", "A.5.25"],
    "A.7.1": ["A.7.2", "A.7.4"], "A.7.2": ["A.7.1", "A.7.3", "A.7.4"], "A.7.10": ["A.8.10", "A.7.14", "A.8.12"],
    "A.7.13": ["A.7.8", "A.7.11"], "A.7.14": ["A.8.10", "A.7.10"],
    "A.8.1": ["A.8.8", "A.8.7", "A.8.9", "A.5.9", "A.6.7"],
    "A.8.2": ["A.5.15", "A.5.18", "A.8.18", "A.8.5"], "A.8.3": ["A.5.15", "A.5.12"], "A.8.5": ["A.5.17", "A.8.2"],
    "A.8.7": ["A.8.8", "A.8.1", "A.6.3", "A.8.23"],
    "A.8.8": ["A.8.1", "A.8.19", "A.8.32", "A.5.9", "A.8.9", "A.5.7", "9.1"],
    "A.8.9": ["A.8.8", "A.8.32", "A.8.19", "A.5.37"], "A.8.10": ["A.5.34", "A.7.14", "A.5.33"],
    "A.8.12": ["A.5.12", "A.8.16", "A.5.14"], "A.8.13": ["A.5.30", "A.8.14", "A.5.33"], "A.8.14": ["A.5.30", "A.8.13"],
    "A.8.15": ["A.8.16", "A.8.17", "A.5.28"], "A.8.16": ["A.8.15", "A.5.25", "9.1"], "A.8.19": ["A.8.8", "A.8.32", "A.8.9"],
    "A.8.20": ["A.8.21", "A.8.22"], "A.8.22": ["A.8.20"], "A.8.24": ["A.5.14", "A.5.31"],
    "A.8.25": ["A.8.26", "A.8.27", "A.8.28", "A.8.29"], "A.8.28": ["A.8.25", "A.8.29"], "A.8.29": ["A.8.25", "A.8.31"],
    "A.8.31": ["A.8.33", "A.8.32"], "A.8.32": ["A.8.9", "A.8.19", "6.3", "A.8.29"],
    "6.1.2": ["6.1.3", "8.2"], "6.1.3": ["6.1.2", "8.3"], "7.2": ["A.6.3", "7.3"], "7.5": ["7.5.3", "A.5.37"],
    "9.1": ["A.8.16", "9.3"], "9.2": ["9.2.2", "A.5.35"], "9.3": ["9.1", "10.1"], "10.2": ["A.5.27", "10.1"],
}

_TECHNIK = re.compile(r"(?i)patch|update|version|software|firmware|endger|ger[aä]te?\b|server|client|konfigur|system|"
                      r"firewall|netzwerk|backup|sicherung|log(?:ging|dat)|mdm|jamf|intune|macos|windows|linux|ios\b|android|"
                      r"scan|schwachstelle|cve|verschl[uü]ssel|zertifikat|account|konto|admin|cloud|datenbank|antivir|malware|"
                      r"edr|siem|vpn|wlan|router|switch")

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["haupt", "haupt_grund", "weitere"],
          "properties": {"haupt": {"type": "string"}, "haupt_grund": {"type": "string"},
                         "weitere": {"type": "array", "items": {
                             "type": "object", "additionalProperties": False, "required": ["punkt", "grund"],
                             "properties": {"punkt": {"type": "string"}, "grund": {"type": "string"}}}}}}

STANDARD_PROMPT = (
    "Bestimme den Normbezug dieser Feststellung nach ISO/IEC 27001:2022. Gleiche den Sachverhalt mit Zweck und "
    "Umsetzungshinweisen der Controls in ISO/IEC 27002:2022 ab. Hauptbezug ist der Control bzw. das Kapitel, dessen Zweck "
    "durch den Sachverhalt unmittelbar betroffen ist (bei technischen Sachverhalten wie Systemen, Software, Patches, "
    "Konfiguration ein technologischer Control aus A.8, nicht ein organisatorischer). Überlege dann, welche weiteren "
    "Controls und Kapitel fachlich dazugehören oder mitbetroffen sind (z. B. Inventar, Änderungen, Überwachung, "
    "Risikobehandlung, Wirksamkeitsprüfung) und nenne sie mit kurzer Begründung. Nur Nummern der ISO/IEC 27001:2022 "
    "(Kapitel 4–10, Anhang A 5.1–8.34), keine Nummern der Fassung 2013.")


def _sauber(text: str) -> str:
    return fs_norm._VERSION.sub(" ", fs_norm._DATEI.sub(" ", str(text or "")))


def _gueltig(std: str) -> dict:
    """Gültige Punkte mit Titel für den Standard."""
    out = {k: v[0] for k, v in normkatalog.HS.items() if k in KLAUSELN}
    for k in KLAUSELN:
        out.setdefault(k, normkatalog.HS.get(k, (k,))[0] if k in normkatalog.HS else "")
    out.update({k: v[0] for k, v in normkatalog.ANHANG_A.items()})
    kn = str(std or "").lower().replace("-", "").replace(" ", "")
    if "27019" in kn or "itsikat" in kn or "sicherheitskatalog" in kn:
        out.update({k: v[0] for k, v in normkatalog.ENR_27019.items()})
    return out


def _punkt(x: str, gueltig: dict) -> str:
    """„A.8.8“, „8.8“, „Control 8.8“, „Kapitel 6.1.3“ → gültiger Punkt oder ""."""
    t = str(x or "").strip()
    toks = audittrail.norm_tokens(t)
    if not toks and re.fullmatch(r"\d{1,2}\.\d{1,2}(\.\d)?", t):
        toks = {t}
    for c in sorted(toks, key=len, reverse=True):
        if c in gueltig:
            return c
        if not c.startswith("A.") and "A." + c in gueltig and c not in KLAUSELN:
            return "A." + c
    return ""


def lokal(text: str, std: str) -> dict:
    """Hauptbezug und weitere Punkte ohne KI."""
    gueltig = _gueltig(std)
    t = normkatalog._n(_sauber(text))
    technisch = len(set(m.group(0).lower() for m in _TECHNIK.finditer(t))) >= 2
    punkte = []
    for code, (titel, kws) in list(normkatalog.ANHANG_A.items()) + [(k, v) for k, v in normkatalog.HS.items() if k in KLAUSELN]:
        p, gef = normkatalog._treffer(t, kws)
        if p <= 0:
            continue
        if technisch and code.startswith("A.8."):
            p *= 1.6
        elif technisch and not code.startswith("A."):
            p *= 0.6   # Kapitel (z. B. 7.5 „veraltet“) nicht vor dem technischen Control
        punkte.append((p, code, gef))
    punkte.sort(key=lambda x: -x[0])
    if not punkte:
        return {"haupt": "", "weitere": [], "gruende": {}, "modus": "lokal"}
    haupt = punkte[0][1]
    gruende = {haupt: "Stichworte: " + ", ".join(punkte[0][2])}
    weitere = []
    for p, code, gef in punkte[1:4]:
        if p >= punkte[0][0] * 0.4:
            weitere.append(code)
            gruende[code] = "Stichworte: " + ", ".join(gef)
    for code in VERWANDT.get(haupt, [])[:5]:
        if code in gueltig and code != haupt and code not in weitere:
            weitere.append(code)
            gruende.setdefault(code, f"fachlich verwandt mit {haupt}")
    return {"haupt": haupt, "weitere": weitere[:7], "gruende": gruende, "modus": "lokal"}


def mit_ki(text: str, std: str, einstufung: str = "", bisher: str = "", audit_id: str = "") -> dict:
    gueltig = _gueltig(std)
    vor = lokal(text, std)
    kandidaten = []
    for c in [vor["haupt"]] + vor["weitere"] + [x for c in [vor["haupt"]] + vor["weitere"][:2] for x in VERWANDT.get(c, [])]:
        if c and c in gueltig and c not in kandidaten:
            kandidaten.append(c)
    # Wissensablage (Ben, 16.12.2026): passende Controls aus einer abgelegten ISO 27002 als Kandidaten, Auszüge als Kontext
    from . import wissen
    try:
        for k in wissen.kapitel(_sauber(text), filter="27002", limit=6):
            c = f"A.{k['kennung']}" if re.match(r"^[5-8]\.\d{1,2}$", k["kennung"]) else ""
            if c and c in gueltig and c not in kandidaten:
                kandidaten.append(c)
    except Exception:
        pass
    wtext = wissen.kontext_fuer("feststellung", _sauber(text), 4000)
    anweisung = ki.prompt(ZWECK) or STANDARD_PROMPT
    p = (f"{anweisung}\n\n" + (f"{wtext}\n\n" if wtext else "") + f"EINSTUFUNG: {einstufung or '–'}\nBISHERIGER NORMBEZUG (kann falsch sein, z. B. Nummer der Fassung 2013): {bisher or '–'}\n"
         f"MÖGLICHE PUNKTE (Vorauswahl der App, nicht abschließend):\n"
         + "\n".join(f"- {c} {gueltig.get(c, '')}" for c in kandidaten[:16])
         + f"\n\nSACHVERHALT:\n{_sauber(text)}\n\n"
         'Controls mit „A.“ schreiben (z. B. A.8.8), Kapitel ohne (z. B. 9.1). JSON: '
         '{"haupt": "A.8.8", "haupt_grund": "…", "weitere": [{"punkt": "A.8.1", "grund": "…"}]}')
    r = ki.frage(ki.system(), p, ZWECK, SCHEMA) or {}
    haupt = _punkt(r.get("haupt"), gueltig)
    if not haupt:
        raise ki.KiFehler("Die KI hat keinen gültigen Normpunkt genannt.")
    gruende = {haupt: str(r.get("haupt_grund") or "").strip()}
    weitere = []
    for w in r.get("weitere") or []:
        c = _punkt((w or {}).get("punkt"), gueltig)
        if c and c != haupt and c not in weitere:
            weitere.append(c)
            gruende[c] = str((w or {}).get("grund") or "").strip()
    return {"haupt": haupt, "weitere": weitere[:8], "gruende": gruende, "modus": "ki"}


def ki_bereit() -> bool:
    return bool(ki.status(ZWECK).get("bereit"))


def bestimmen(text: str, stds: list, einstufung: str = "", bisher: str = "", audit_id: str = "") -> dict:
    """Ergebnis für den ISMS-Standard des Audits (sonst leer)."""
    std = next((s for s in stds if "27001" in s or re.search(r"(?i)27019|it-?sikat", s)), "")
    if not std:
        return {}
    if ki_bereit():
        try:
            erg = mit_ki(text, std, einstufung, bisher, audit_id)
        except ki.KiFehler as e:
            erg = {**lokal(text, std), "fehler": str(e)}
    else:
        erg = lokal(text, std)
    erg["standard"] = std
    return erg


def _teile(s: str) -> list:
    return [x.strip() for x in re.split(r"[;\n]+", str(s or "")) if x.strip()]


def zusammensetzen(kriterium: str, weitere: str, erg: dict) -> tuple[str, str]:
    """Hauptbezug ersetzen (andere Standards im Feld bleiben), bisherigen Hauptbezug und Bens weitere Punkte behalten."""
    std = erg.get("standard") or ""
    if not erg.get("haupt"):
        return kriterium or "", weitere or ""
    alt = [x for x in _teile(kriterium) if fs_norm._std_teil(x, std)]
    andere_k = [x for x in _teile(kriterium) if not fs_norm._std_teil(x, std)]
    alte_punkte = [c for x in alt for c in fs_norm.tokens(x, std)]
    w_std = [c for x in _teile(weitere) if fs_norm._std_teil(x, std) for c in fs_norm.tokens(x, std)]
    w_andere = [x for x in _teile(weitere) if not fs_norm._std_teil(x, std)]
    liste = []
    for c in erg.get("weitere", []) + alte_punkte + w_std:
        if c != erg["haupt"] and c not in liste:
            liste.append(c)
    k = "; ".join([f"{std} {erg['haupt']}"] + andere_k)
    w = "; ".join(([f"{std} {', '.join(liste)}"] if liste else []) + w_andere)
    return k, w


def stempel(d: dict) -> str:
    quelle = str(d.get("rohtext") or d.get("sachverhalt") or "")
    return hashlib.sha1(re.sub(r"\s+", " ", quelle).strip().encode()).hexdigest()[:12]


def offen(d: dict, ki_da: bool) -> bool:
    """Muss der Normbezug (neu) bestimmt werden? Nie bei von Ben gesetztem Hauptbezug."""
    if d.get("kriterium_manuell") or not str(d.get("rohtext") or d.get("sachverhalt") or "").strip():
        return False
    st = d.get("normbezug_v") or {}
    if st.get("v") != NORM_V or st.get("quelle") != stempel(d):
        return True
    return st.get("modus") == "lokal" and ki_da


def anwenden(d: dict, stds: list, erg: dict) -> bool:
    if not erg or not erg.get("haupt"):
        return False
    k, w = zusammensetzen(d.get("kriterium"), d.get("kriterium_weitere"), erg)
    d.setdefault("ki_kriterium", d.get("kriterium") or "")   # KI-Text zum bisherigen Bezug → wird neu formuliert
    d["kriterium"], d["kriterium_weitere"] = k, w
    if not str(d.get("standard") or "").strip():
        d["standard"] = erg.get("standard") or ""
    d["norm_gruende"] = erg.get("gruende") or {}
    d["normbezug_v"] = {"v": NORM_V, "quelle": stempel(d), "modus": erg.get("modus")}
    return True
