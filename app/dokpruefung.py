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
MAX_SESSION = 180   # länger wird eine Dokumentenprüfung je Thema nicht – der Tag endet dann früher
RISIKO = {"prozess": "Risikomanagement", "kap": ["6.1.2", "6.1.3", "8.2", "8.3"]}
ASSET = {"prozess": "Verwaltung der Werte (Asset Management)", "kap": ["A.5.9", "A.5.10", "A.5.37"]}
NICHT = re.compile(r"(?i)interview|begehung|physisch|zone|anlage|betriebsst|leitstand|stichprobe|angriffserkennung")
WORT = re.compile(r"(?i)risiko|asset|werte|inventar|dokument|lenkung|leitlinie|richtlinie|politik|ziele|kompetenz|"
                  r"internes audit|managementbewertung|management-?review|korrektur|anwendbarkeit|\bsoa\b|kontext|"
                  r"anwendungsbereich|lieferant|notfall|kontinuit|recht|compliance")


def _passt(kap: str, d: str) -> bool:
    return kap == d or kap.startswith(d + ".") or d.startswith(kap + ".")


def _kapitel(name: str) -> list[str]:
    t = next((x for x in planung.themen() if x["thema"] == name), None)
    norm = (t or {}).get("norm") or {}
    return [str(k) for k in norm.get("ISO 27001") or []]


def auswahl(sessions: list) -> tuple[list[dict], list]:
    """(Kandidaten für die Dokumentenprüfung in Reihenfolge, übrige Sessions). Kandidat: {prozess, kap, quelle}."""
    kand, rest = [], []
    for s in sessions:
        name = s["prozess"] if isinstance(s, dict) else str(s)
        if NICHT.search(name):
            rest.append(s)
            continue
        kap = _kapitel(name)
        treffer = [k for k in kap if any(_passt(k, d) for d in DOK_KAPITEL)]
        if treffer or (not kap and WORT.search(name)):
            kand.append({"prozess": name, "kap": treffer, "quelle": s})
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
    # Risiko- und Asset-Management gehören immer dazu (Ben)
    if not kand or rang(kand[0])[0] != 0:
        kand.insert(0, {**RISIKO, "quelle": None})
    if not any(rang(k)[0] == 1 for k in kand):
        kand.insert(1, {**ASSET, "quelle": None})
    return kand, rest


def _norm_text(k: dict) -> str:
    return ("Dokumentierte Information: ISO 27001 " + ", ".join(k["kap"])) if k["kap"] else "Dokumentierte Information"


def _min(s, vorgabe: int) -> int:
    m = re.match(r"\s*(\d{1,2})[:.](\d{2})", str(s or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else vorgabe


def bauen(tage: list[dict], kand: list[dict], sd: dict, adresse: str, dqs: bool, max_minuten: int) -> dict:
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
        plan.append({"datum": t["datum"], "beginn": b, "w": e - b - pause, "pause": pause, "lanes": day_lanes})
    # nicht mehr Zeit als erlaubt (die Vor-Ort-Tage brauchen ihren Teil der beauftragten Zeit)
    gesamt = sum(p["w"] * len(p["lanes"]) for p in plan)
    if gesamt > max_minuten > 0:
        f = max_minuten / gesamt
        for p in plan:
            w = int(p["w"] * f) // 15 * 15
            if p["pause"] and w + p["pause"] <= 6 * 60:
                p["pause"] = 0
            p["w"] = w
        hinweise.append("Die Dokumentenprüfungstage sind kürzer als eingestellt, damit für die Tage vor Ort genug "
                        "beauftragte Auditzeit bleibt.")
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
    kurz = False
    for p in plan:
        if p["w"] > p["g"] * MAX_SESSION:
            p["w"] = p["g"] * MAX_SESSION
            if p["pause"] and p["w"] <= 6 * 60 - p["pause"]:
                p["pause"] = 0
            kurz = True
    if kurz:
        hinweise.append("Für die Dokumentenprüfung gibt es nicht genug Themen, um die Tage zu füllen (höchstens 3 h je "
                        "Thema) – diese Tage enden früher, die Zeit bleibt für die Tage vor Ort.")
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
