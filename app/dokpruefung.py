"""Dokumentenprüfung im Auditplan Creator (Ben, 20.12.2026).

„Um Auditzeit von der Uhr zu nehmen, mache ich sogenannte Dokumentenprüfungen. D. h. der Kunde schickt mir Dokumente,
die ich prüfe. Ich brauche also auch noch einen Haken für Dokumentenprüfung. An den Tagen trage Sessions ein, in denen
laut Norm ‚dokumentierte Information‘ notwendig ist, sowie Themen Asset- und Risikomanagement und alles weitere, was für
eine Dokumentenprüfung sinnvoll erscheint. Wichtig ist nur, dass da nichts doppelt erscheint.“

Umsetzung:
- Ein Thema der Themenliste (bzw. ein DQS-Prozess) kommt in die Dokumentenprüfung, wenn sein ISO-27001-Normbezug eine
  Stelle enthält, an der die Norm dokumentierte Information fordert (DOK_KAPITEL), oder wenn sein Name dazu passt.
  Risiko- und Asset-Management stehen immer vorn; fehlen sie in der Liste, werden sie ergänzt.
- Was in die Dokumentenprüfung kommt, fällt aus den Vor-Ort-Tagen heraus – kein Thema erscheint doppelt.
- Ein Dokumentenprüfungstag hat keine Abstimmung, Eröffnung oder Abschlussgespräche (der Kunde ist nicht dabei), nur
  Prüfsessions je verfügbarem Auditor und ggf. eine Pause. Alle Sessions sind remote und zählen als Auditzeit; die Zeit
  wird vom Hauptstandort (dann von den weiteren Standorten) abgezogen.
- Ben (20.12.2026): „Es soll nichts frei bleiben, er soll die Zeitfenster planen, die ich angegeben habe.“ Die Tage vor
  Ort werden voll geplant, die Dokumentenprüfung bekommt genau den Rest der beauftragten Zeit, gleichmäßig über ihre Tage.
"""
from __future__ import annotations

import re
import uuid
from datetime import date

from . import planung

PRAEFIX = "Dokumentenprüfung: "
MIN_SESSION = 45
# ISO/IEC 27001:2022 – Stellen, an denen dokumentierte Information gefordert ist, und Anhang-A-Controls, deren Nachweis
# im Kern aus Dokumenten besteht (Leitlinien, Inventar, Verfahren, Pläne, Verträge)
DOK_KAPITEL = ("4.3", "5.2", "6.1.2", "6.1.3", "6.2", "7.2", "7.5", "8.1", "8.2", "8.3", "9.1", "9.2", "9.3", "10.2",
               "6.1", "A.5.1", "A.5.9", "A.5.10", "A.5.19", "A.5.20", "A.5.24", "A.5.29", "A.5.30", "A.5.31", "A.5.37")
RISIKO = {"prozess": "Risikomanagement", "kap": ["6.1.2", "6.1.3", "8.2", "8.3"]}
ASSET = {"prozess": "Verwaltung der Werte (Asset Management)", "kap": ["A.5.9", "A.5.10", "A.5.37"]}
NICHT = re.compile(r"(?i)interview|begehung|physisch|zone|anlage|betriebsst|leitstand|stichprobe|angriffserkennung")
WORT = re.compile(r"(?i)risiko|asset|werte|inventar|dokument|lenkung|leitlinie|richtlinie|politik|ziele|kompetenz|"
                  r"internes audit|managementbewertung|management-?review|korrektur|anwendbarkeit|\bsoa\b|kontext|"
                  r"anwendungsbereich|lieferant|notfall|kontinuit|recht|compliance")


# Kapitel je Stichwort – für DQS-Prozesse ohne Normbezug in der Themenliste (auch, um Dubletten mit Vor-Ort-Themen
# zu erkennen)
WORT_KAP = ((r"risiko", ["6.1.2", "6.1.3", "8.2", "8.3"]), (r"asset|werte|inventar", ["A.5.9", "A.5.10"]),
            (r"dokument|lenkung", ["7.5"]), (r"leitlinie|politik", ["5.2", "A.5.1"]), (r"richtlinie", ["A.5.1", "A.5.37"]),
            (r"\bziele", ["6.2"]), (r"kompetenz|schulung|sensibilis", ["7.2", "7.3"]), (r"internes audit", ["9.2"]),
            (r"managementbewertung|management-?review", ["9.3"]), (r"korrektur", ["10.2"]),
            (r"kontext|anwendungsbereich", ["4.3"]), (r"anwendbarkeit|\bsoa\b", ["6.1.3"]),
            (r"lieferant|dienstleister", ["A.5.19", "A.5.20", "A.5.21", "A.5.22"]),
            (r"notfall|kontinuit", ["A.5.29", "A.5.30"]),
            (r"recht|compliance", ["A.5.31"]), (r"überwachung|messung|kennzahl", ["9.1"]),
            (r"zugang|zugriff|berechtigung|identit", ["A.5.15", "A.5.16", "A.5.18", "A.8.2"]),
            (r"vorfall|incident", ["A.5.24", "A.5.25", "A.5.26", "A.5.27"]),
            (r"entwicklung|änderung|change", ["A.8.25", "A.8.32", "A.5.8"]),
            (r"it-betrieb|betrieb\b|rechenzentrum", ["A.8.13", "A.8.15", "A.8.9"]),
            (r"netz", ["A.8.20", "A.8.21", "A.8.22"]), (r"physisch|gebäude", ["A.7.1", "A.7.2"]),
            (r"personal|mitarbeit", ["A.6.1", "A.6.2", "A.6.5", "A.6.6"]), (r"krypto|verschlüssel", ["A.8.24"]),
            (r"cloud", ["A.5.23"]), (r"datenschutz", ["A.5.34"]), (r"führung|organisation|rolle", ["5.3", "A.5.2"]),
            (r"klassifi", ["A.5.12", "A.5.13"]))
# Ben: „alles weitere, was für eine Dokumentenprüfung sinnvoll erscheint“ – ergänzt, wenn kein Thema der Liste (auch
# keines der Vor-Ort-Tage) dieselben Normstellen abdeckt
ERGAENZUNG = (
    ("Anwendungsbereich und Erklärung zur Anwendbarkeit (SoA)", ["4.3", "6.1.3"]),
    ("Informationssicherheitsleitlinie und -ziele", ["5.2", "6.2"]),
    ("Kompetenznachweise und Schulungen", ["7.2"]),
    ("Lenkung dokumentierter Information", ["7.5"]),
    ("Überwachung, Messung und Kennzahlen", ["9.1"]),
    ("Internes Auditprogramm und Auditberichte", ["9.2"]),
    ("Managementbewertung", ["9.3"]),
    ("Nichtkonformitäten und Korrekturmaßnahmen", ["10.2"]),
    ("Richtlinien und dokumentierte Betriebsverfahren", ["A.5.1", "A.5.37"]),
    ("Lieferantenvereinbarungen", ["A.5.19", "A.5.20"]),
    ("Notfallvorsorge und IKT-Bereitschaft", ["A.5.29", "A.5.30"]),
    ("Rechtliche, gesetzliche und vertragliche Anforderungen", ["A.5.31"]),
    ("Rollen, Verantwortlichkeiten und Funktionstrennung", ["5.3", "A.5.2", "A.5.3"]),
    ("Klassifizierung und Kennzeichnung von Informationen", ["A.5.12", "A.5.13"]),
    ("Informationsübertragung und Vertraulichkeitsvereinbarungen", ["A.5.14", "A.6.6"]),
    ("Zugangssteuerungs- und Berechtigungskonzept", ["A.5.15", "A.5.18"]),
    ("Nutzung von Cloud-Diensten", ["A.5.23"]),
    ("Datenschutz und Schutz personenbezogener Daten", ["A.5.34"]),
    ("Informationen über Bedrohungen (Threat Intelligence)", ["A.5.7"]),
    ("Informationssicherheit im Projektmanagement", ["A.5.8"]),
    ("Kryptografiekonzept und Schlüsselverwaltung", ["A.8.24"]),
    ("Datensicherungs- und Protokollierungskonzept", ["A.8.13", "A.8.15"]),
    ("Prozess zur Behandlung von Sicherheitsvorfällen", ["A.5.24", "A.5.26"]),
    ("Schwachstellen- und Patchmanagement", ["A.8.8"]),
)
def _wort_kap(name: str) -> list[str]:
    out = []
    for rx, kap in WORT_KAP:
        if re.search(rx, name, re.I):
            out += [k for k in kap if k not in out]
    return out


def _passt(kap: str, d: str) -> bool:
    return kap == d or kap.startswith(d + ".") or d.startswith(kap + ".")


def _kapitel(name: str) -> list[str]:
    t = next((x for x in planung.themen() if x["thema"] == name), None)
    norm = (t or {}).get("norm") or {}
    return [str(k) for k in norm.get("ISO 27001") or []]


def auswahl(sessions: list, vor_ort_min: int = 0) -> tuple[list[dict], list]:
    """(Kandidaten für die Dokumentenprüfung in Reihenfolge, übrige Sessions). Kandidat: {prozess, kap, quelle}.
    vor_ort_min: so viele Themen der Liste sollen für die Tage vor Ort bleiben (Risiko und Asset gehen trotzdem in die
    Dokumentenprüfung); ergänzt werden nur Prüfthemen, deren Normstellen kein Thema der Liste abdeckt."""
    kand, rest, zurueck = [], [], []
    for s in sessions:
        name = s["prozess"] if isinstance(s, dict) else str(s)
        if NICHT.search(name):
            rest.append(s)
            continue
        kap = _kapitel(name)
        treffer = [k for k in kap if any(_passt(k, d) for d in DOK_KAPITEL)]
        if treffer or (not kap and WORT.search(name)):
            kand.append({"prozess": name, "kap": treffer or _wort_kap(name), "quelle": s})
        else:
            rest.append(s)

    def rang(k):
        n = k["prozess"].lower()
        if "risiko" in n or any(_passt(x, d) for x in k["kap"] for d in ("6.1", "8.2", "8.3")):
            return (0, 0)
        if re.search(r"asset|werte|inventar", n) or any(_passt(x, "A.5.9") for x in k["kap"]):
            return (1, 0)
        return (2, -len(k["kap"]))
    kand.sort(key=rang)
    # Vor Ort sollen genug Themen bleiben: die am wenigsten dokumentenlastigen gehen zurück (nicht Risiko/Asset)
    while len(rest) < vor_ort_min:
        weg = next((k for k in reversed(kand) if rang(k)[0] == 2), None)
        if weg is None:
            break
        kand.remove(weg)
        rest.insert(0, weg["quelle"])
        weg["zurueck"] = True
        zurueck.append(weg)
    # Risiko- und Asset-Management gehören immer dazu (Ben)
    if not kand or rang(kand[0])[0] != 0:
        kand.insert(0, {**RISIKO, "quelle": None})
    if not any(rang(k)[0] == 1 for k in kand):
        kand.insert(1, {**ASSET, "quelle": None})
    # weitere sinnvolle Prüfthemen, soweit kein Thema der Liste dieselben Normstellen abdeckt (nichts doppelt)
    abgedeckt = [x for k in kand + zurueck for x in k["kap"]]
    for x in rest:   # auch die Themen der Vor-Ort-Tage – nichts doppelt
        n = x["prozess"] if isinstance(x, dict) else str(x)
        abgedeckt += _kapitel(n) or _wort_kap(n)
    for name, kap in ERGAENZUNG:
        if not any(_passt(a, b) for a in kap for b in abgedeckt):
            kand.append({"prozess": name, "kap": list(kap), "quelle": None})
            abgedeckt += kap
    rest = [x for x in sessions if x in rest]   # ursprüngliche Reihenfolge
    return kand, rest


def _norm_text(k: dict) -> str:
    return ("Dokumentierte Information: ISO 27001 " + ", ".join(k["kap"])) if k["kap"] else "Dokumentierte Information"


def _min(s, vorgabe: int) -> int:
    m = re.match(r"\s*(\d{1,2})[:.](\d{2})", str(s or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else vorgabe


def bauen(tage: list[dict], kand: list[dict], sd: dict, adresse: str, dqs: bool, max_minuten: int | None = None) -> dict:
    """Dokumentenprüfungstage. tage: [{datum, beginn, ende, auditoren}]. Ergebnis {tage, minuten (Auditorenminuten),
    genutzt (Kandidaten, die eingeplant sind), hinweise}."""
    from .plancreator import _team
    team, lanes = _team(sd)
    hinweise = []
    plan = []   # je Tag: {datum, beginn, w (Nettominuten je Auditor), pause, lanes}
    for t in tage:
        verf = t.get("auditoren")
        verf = None if verf is None else {planung.kuerzel(x) if " " in str(x) else str(x).strip() for x in verf}
        day_lanes = [k for k in lanes if verf is None or k in verf] or lanes[:1]
        b, e = _min(t.get("beginn"), 9 * 60), _min(t.get("ende"), 17 * 60 + 30)
        if e <= b:
            e = b + 8 * 60 + 30
        pause = 30 if e - b > 6 * 60 else 0
        plan.append({"datum": t["datum"], "beginn": b, "w": e - b - pause, "voll": e - b - pause, "pause": pause,
                     "lanes": day_lanes})
    # genau die vorgegebene Zeit planen (Ben: nichts bleibt frei; was die Tage vor Ort nicht brauchen, kommt hierher)
    gesamt = sum(p["w"] * len(p["lanes"]) for p in plan)
    if max_minuten is not None and gesamt > max_minuten:
        f = max(max_minuten, 0) / gesamt
        for p in plan:
            w = int(p["w"] * f) // 15 * 15
            if p["pause"] and w + p["pause"] <= 6 * 60:
                p["pause"] = 0
            p["w"] = w
        rest = max_minuten - sum(p["w"] * len(p["lanes"]) for p in plan)
        for p in plan:   # Rundungsrest in 15-min-Schritten verteilen
            while rest >= 15 * len(p["lanes"]) and p["w"] + 15 <= p["voll"]:
                p["w"] += 15
                rest -= 15 * len(p["lanes"])
    plan = [p for p in plan if p["w"] >= MIN_SESSION]
    # Gruppen (gleichzeitige Sessions der Auditoren) je Tag so wählen, dass kein Thema doppelt vorkommt
    while plan and sum(len(p["lanes"]) for p in plan) > len(kand):
        p = max(plan, key=lambda x: len(x["lanes"]))
        if len(p["lanes"]) > 1:
            p["lanes"] = p["lanes"][:-1]
        else:
            hinweise.append(f"{date.fromisoformat(p['datum']):%d.%m.%Y}: Für diesen Dokumentenprüfungstag gibt es kein "
                            "weiteres Thema – nicht eingeplant.")
            plan.remove(p)
    for p in plan:
        p["g"] = 1
    while True:
        frei = len(kand) - sum(p["g"] * len(p["lanes"]) for p in plan)
        kand_tage = [p for p in plan if len(p["lanes"]) <= frei and p["w"] / (p["g"] + 1) >= MIN_SESSION]
        if not kand_tage:
            break
        p = max(kand_tage, key=lambda x: x["w"] / x["g"])
        p["g"] += 1
    offen = list(kand)
    genutzt, out, minuten = [], [], 0
    for p in plan:
        alle = ", ".join(p["lanes"])
        dauern = []
        n = p["g"]
        basis = (p["w"] // n) // 15 * 15
        dauern = [basis] * n
        dauern[-1] += p["w"] - basis * n
        zl, cur, pause_da = [], p["beginn"], not p["pause"]
        for d in dauern:
            if not pause_da and cur >= 11 * 60 and (cur >= 12 * 60 or cur + d > 12 * 60 + 45):
                zl.append(_zeile("Pause", p["pause"], alle if dqs else "", adresse, dqs, pause=True))
                cur += p["pause"]
                pause_da = True
            for j, k in enumerate(p["lanes"]):
                th = offen.pop(0)
                genutzt.append(th)
                z = _zeile(PRAEFIX + th["prozess"], d, k, adresse, dqs, norm=_norm_text(th))
                if j:
                    z["parallel"] = True
                zl.append(z)
            minuten += d * len(p["lanes"])
            cur += d
        if not pause_da:
            zl.append(_zeile("Pause", p["pause"], alle if dqs else "", adresse, dqs, pause=True))
        zl.append(_zeile("Ende des Audittages", 0, "", adresse, dqs))
        out.append({"datum": p["datum"], "beginn": f"{p['beginn'] // 60:02d}:{p['beginn'] % 60:02d}", "zeilen": zl,
                    "dokpruefung": True})
    return {"tage": out, "minuten": minuten, "genutzt": genutzt, "hinweise": hinweise}


def _zeile(prozess: str, dauer: int, auditor: str, adresse: str, dqs: bool, norm: str = "", pause: bool = False) -> dict:
    z = {"uid": uuid.uuid4().hex[:10], "prozess": prozess, "dauer": int(dauer), "auditor": auditor, "vorschlag": True,
         "aus_creator": True, "standort" if dqs else "ort": adresse}
    if not pause and prozess != "Ende des Audittages":
        z["remote"] = True
        z["dokpruefung"] = True
    if norm:
        z["norm_dqs" if dqs else "norm"] = norm
    if pause and dqs:
        z["anrechenbar"] = False
    return z
