"""Normbezüge aus dem KI-Sachverhalt übernehmen (Ben, 16.12.2026).

Nennt der (KI-optimierte) Sachverhalt Kapitel oder Controls, kommen sie automatisch an die Feststellung:
- Hauptbezug = Feld „kriterium“ (Normbezug, geht wie bisher in Bericht/NC-Formular bzw. DQS „Referenz“).
  Ist es leer, wird der erste im Text genannte Punkt der Hauptbezug. Ein vorhandener Hauptbezug bleibt.
- Weitere betroffene Kapitel/Controls = Feld „kriterium_weitere“ (alle übrigen genannten Punkte, Bens eigene bleiben).
norm_aus merkt sich den Text, aus dem zuletzt übernommen wurde: nur bei geändertem Sachverhalt wird neu ergänzt,
von Ben entfernte Punkte kommen also nicht ungefragt wieder.
"""
from __future__ import annotations

import hashlib
import re

from . import audittrail, planung

_DATEI = re.compile(r"„[^“”\"]*[“”\"]|\"[^\"]*\"|\S+\.(?:pdf|docx?|xlsx?|pptx?|md|txt|png|jpe?g)\b", re.I)
_VERSION = re.compile(r"(?i)\b(?:version|v\.?|macos|ios|windows|release|build)\s*\d+(?:\.\d+)+")


def standards(sd: dict) -> list[str]:
    """Auditierte Standards wie im Dialog (Standard1–4, bei „Sonstiges“ die Angabe in StandN)."""
    out = []
    for i in range(1, 5):
        v = str(sd.get(f"Standard{i}") or "").strip()
        if not v or v == "---":
            continue
        if v.lower() == "sonstiges" and str(sd.get(f"Stand{i}") or "").strip():
            v = str(sd.get(f"Stand{i}")).strip()
        out.append(v)
    return out


def _ist_27001(std: str) -> bool:
    return "27001" in str(std or "")


def _position(text: str, tok: str) -> int:
    teile = tok.replace("A.", "").split(".")
    muster = r"\.\s?0?".join(re.escape(t) for t in teile)
    m = re.search(r"(?<!\d)(?<!\d\.)0?" + muster + r"(?![\d])", text)
    return m.start() if m else len(text)


# Ben (16.12.2026): „Session 4.2“ landete als Kapitel 4.2 (interessierte Parteien) unter „weitere“. Aus freiem Text zählt
# eine Nummer nur mit Normbezug davor (Kapitel, Control, Anhang A, ISO 27001 …) oder als Fortsetzung einer solchen Liste.
_KONTEXT = re.compile(r"(?i)(kapitel|kap\.?|abschnitt|ziffer|klausel|clause|controls?|ma(?:ß|ss)nahmen?|anhang\s*a?|annex\s*a?|"
                      r"normpunkt|normkapitel|normabschnitt|iso(?:/iec)?\s*\d{4,5}(?::\s*\d{4})?|din\s+en\s+iso\s*\d+|"
                      r"gem(?:ä|ae)(?:ß|ss)|nach|siehe|vgl\.?)\W{0,6}$")
_LISTE = re.compile(r"(?i)^[\s,;/–-]*(?:und|sowie|bzw\.?|oder|bis)?[\s,;/–-]*(?:a\s?\.?\s?)?$")


def _maske(t: str, rx) -> str:
    return rx.sub(lambda m: " " * len(m.group(0)), t)


def tokens(text: str, std: str, streng: bool = False) -> list[str]:
    """Kapitel/Controls aus einem Text, in der Reihenfolge der ersten Nennung (Dateinamen, Versionen, Zitate ausgenommen).
    streng=True (freier Text): nur Nummern mit Normbezug davor bzw. in einer Aufzählung danach."""
    t = _maske(_maske(str(text or ""), _DATEI), _VERSION)
    ist = _ist_27001(std)
    treffer = []   # (start, ende, token)
    if ist:
        for m in audittrail._CONTROL.finditer(t):
            treffer.append((m.start(), m.end(), f"A.{int(m.group(1))}.{int(m.group(2))}"))
    rest = _maske(t, audittrail._CONTROL) if ist else t
    for m in audittrail._KAPITEL.finditer(rest):
        teile = [str(int(x)) for x in m.groups() if x]
        k2 = ".".join(teile[:2])
        vor = rest[max(0, m.start() - 40):m.start()]
        if ist and teile[0] in ("5", "6", "7", "8") and len(teile) == 2 and (
                audittrail._CONTROL_WORT.search(vor) or k2 not in audittrail._KLAUSELN):
            tok = "A." + k2
        else:
            tok = ".".join(teile)
        treffer.append((m.start(), m.end(), tok))
    treffer.sort()
    out, letztes_ende = [], None
    for a, e, tok in treffer:
        if streng:
            vor = t[max(0, a - 40):a]
            explizit = tok.startswith("A.") and re.match(r"(?i)a\s?\.?", t[a:a + 2] or "") is not None
            kette = letztes_ende is not None and a - letztes_ende <= 14 and _LISTE.match(t[letztes_ende:a])
            if not (explizit or _KONTEXT.search(vor) or kette):
                continue
            letztes_ende = e
        if tok not in out:
            out.append(tok)
    return out


def _ziel_standard(stds: list[str]) -> str:
    """Welchem Standard gehören die genannten Punkte? ISO 27001, sonst der einzige Standard des Audits."""
    for s in stds:
        if _ist_27001(s):
            return s
    return stds[0] if len(stds) == 1 else ""


def _teile(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"[;\n]+", str(text or "")) if x.strip()]


def _std_teil(teil: str, std: str) -> bool:
    kurz = lambda s: re.sub(r"\s+", "", re.sub(r"(?i)iso/iec", "iso", s)).lower()
    return kurz(std) in kurz(teil)[:len(kurz(std)) + 12] or (_ist_27001(std) and "27001" in teil)


def zusammenfuehren(kriterium: str, weitere: str, text: str, stds: list[str]) -> tuple[str, str]:
    """(Hauptbezug, weitere) nach Übernahme der im Text genannten Punkte."""
    std = _ziel_standard(stds)
    gefunden = tokens(text, std, streng=True) if std else []
    kriterium, weitere = str(kriterium or "").strip(), str(weitere or "").strip()
    if not gefunden:
        return kriterium, weitere
    if not kriterium:
        kriterium = f"{std} {gefunden[0]}"
    haupt = audittrail.norm_tokens(kriterium) if _ist_27001(std) else set(tokens(kriterium, std))
    andere = [x for x in _teile(weitere) if not _std_teil(x, std)]
    eigene = []
    for x in _teile(weitere):
        if _std_teil(x, std):
            eigene += tokens(x, std)
    liste = []
    for x in eigene + gefunden:
        if x not in haupt and x not in liste:
            liste.append(x)
    teile = ([f"{std} {', '.join(liste)}"] if liste else []) + andere
    return kriterium, "; ".join(teile)


def stempel(text: str) -> str:
    return "v2" + hashlib.sha1(re.sub(r"\s+", " ", str(text or "")).strip().encode()).hexdigest()[:12]


def anwenden(d: dict, stds: list[str]) -> bool:
    """Am Eintrag übernehmen, wenn sich der Sachverhalt seit der letzten Übernahme geändert hat. True = geändert."""
    sv = str(d.get("sachverhalt") or "").strip()
    if not sv or d.get("norm_aus") == stempel(sv):
        return False
    k, w = zusammenfuehren(d.get("kriterium"), d.get("kriterium_weitere"), sv, stds)
    if k != str(d.get("kriterium") or "").strip() and not str(d.get("standard") or "").strip():
        d["standard"] = _ziel_standard(stds)
    d["kriterium"], d["kriterium_weitere"], d["norm_aus"] = k, w, stempel(sv)
    return True
