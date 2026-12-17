"""Doppelte Feststellungen erkennen (Ben, 17.12.2026: „viel zu viel doppelte Punkte“).

Bisher galt nur die Zeichenähnlichkeit des ganzen Texts (≥ 0,72). Umformulierte Dubletten („Die Leitlinie ist nicht
freigegeben“ / „Eine Freigabe der Leitlinie fehlt“) blieben so unerkannt. Jetzt zählen zusätzlich die Wortstämme
(ohne Füllwörter) und der gemeinsame Normpunkt:

- gleich: Zeichenähnlichkeit ≥ 0,72 bei passenden Wortstämmen, oder ein Text steckt im anderen
- Wortstämme: Überdeckung ≥ 0,66 (bezogen auf den kürzeren Text) und Jaccard ≥ 0,4
- gleicher Normpunkt (Kapitel/Control) und Überdeckung ≥ 0,45

„streng“ (für das automatische Zusammenführen ohne Rückfrage) verlangt deutlich mehr Übereinstimmung.
"""
from __future__ import annotations

import difflib
import re

STOPP = set("""
der die das den dem des ein eine einer eines einem einen und oder aber auch als am an auf aus bei bis da dass durch
für fuer gegen hat haben hatte im in ins ist sind war waren wird werden wurde wurden kann können koennen könnte muss
müssen muessen sollte soll sollen zu zum zur von vom vor nach mit ohne über ueber unter um so wie wo was wer es sie
er wir ihr man sich nicht kein keine keiner keinen noch nur schon sehr mehr weitere weiteren derzeit aktuell bereits
dabei dazu hierzu hierfür hierfuer somit damit sowie bzw ggf z b u a etc dies diese dieser dieses diesem jedoch
gemäß gemaess laut lt organisation unternehmen
""".split())


def _norm(t: str) -> str:
    t = str(t or "").lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return re.sub(r"\W+", " ", t).strip()


def _stamm(w: str) -> str:
    for s in ("ungen", "ung", "heit", "keit", "ern", "en", "er", "es", "e", "n", "s"):
        if len(w) > 5 and w.endswith(s):
            w = w[: -len(s)]
            break
    return w[:8]


def staemme(text: str) -> set[str]:
    return {_stamm(w) for w in _norm(text).split() if len(w) > 2 and w not in STOPP and not w.isdigit()}


def normpunkte(*texte: str) -> set[str]:
    from . import audittrail
    out: set = set()
    for t in texte:
        out |= audittrail.norm_tokens(str(t or ""))
    return out


def werte(a: str, b: str) -> dict:
    na, nb = _norm(a), _norm(b)
    sa, sb = staemme(a), staemme(b)
    gem = len(sa & sb)
    m = min(len(sa), len(sb))
    return {"seq": difflib.SequenceMatcher(None, na, nb).ratio() if na and nb else 0.0,
            "enthalten": bool(na and nb and (na in nb or nb in na)),
            "ueberdeckung": gem / m if m else 0.0, "jaccard": gem / len(sa | sb) if sa | sb else 0.0, "min": m}


def doppelt(a: str, b: str, norm_a: set | None = None, norm_b: set | None = None, streng: bool = False) -> bool:
    if not str(a or "").strip() or not str(b or "").strip():
        return False
    w = werte(a, b)
    gleiche_norm = bool(norm_a and norm_b and norm_a & norm_b)
    if streng:
        # streng: ein abweichendes Wort (Kundensystem/Ticketsystem) reicht, um es NICHT automatisch zusammenzuführen
        return (w["seq"] >= 0.9 and w["ueberdeckung"] >= 0.8) or (w["enthalten"] and w["min"] >= 3) \
            or (w["min"] >= 4 and w["ueberdeckung"] >= 0.85 and w["jaccard"] >= 0.7) \
            or (gleiche_norm and w["min"] >= 3 and w["ueberdeckung"] >= 0.8 and w["jaccard"] >= 0.6)
    return (w["seq"] >= 0.72 and w["ueberdeckung"] >= 0.6) or w["seq"] >= 0.9 or w["enthalten"] \
        or (w["min"] >= 3 and w["ueberdeckung"] >= 0.66 and w["jaccard"] >= 0.4) \
        or (w["min"] >= 5 and w["ueberdeckung"] >= 0.6 and w["jaccard"] >= 0.35) \
        or (gleiche_norm and w["min"] >= 3 and w["ueberdeckung"] >= 0.45)


def texte_von(x: dict) -> list[str]:
    """Vergleichstexte eines Eintrags: Sachverhalt und Mein Text (übernommener Ausgangstext)."""
    return [t for t in (str(x.get("sachverhalt") or "").strip(), str(x.get("rohtext") or "").strip()) if t]


def eintraege_doppelt(x: dict, y: dict, streng: bool = False) -> bool:
    nx = normpunkte(x.get("kriterium") or x.get("normbezug"))
    ny = normpunkte(y.get("kriterium") or y.get("normbezug"))
    return any(doppelt(a, b, nx, ny, streng) for a in texte_von(x) for b in texte_von(y))


def absaetze(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", str(text or "")) if p.strip()]
