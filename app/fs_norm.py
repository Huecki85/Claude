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


def tokens(text: str, std: str) -> list[str]:
    """Kapitel/Controls aus einem Text, in der Reihenfolge der ersten Nennung (Dateinamen, Versionen, Zitate ausgenommen)."""
    t = _VERSION.sub(" ", _DATEI.sub(" ", str(text or "")))
    if _ist_27001(std):
        toks = audittrail.norm_tokens(t)
    else:
        toks = {".".join(str(int(x)) for x in m.groups() if x) for m in audittrail._KAPITEL.finditer(t)}
    return sorted(toks, key=lambda x: (_position(t, x), planung._control_schluessel(x)))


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
    gefunden = tokens(text, std) if std else []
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
    return hashlib.sha1(re.sub(r"\s+", " ", str(text or "")).strip().encode()).hexdigest()[:12]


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
