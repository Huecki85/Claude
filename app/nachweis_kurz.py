"""Objektive Nachweise straffen (Ben, 17.12.2026: „die Nachweise in den Feststellungen sind etwas umfangreich … generell“).

Nachweise entstehen aus mehreren Quellen (KI-Nachweis, Session, eingesehene Dokumente, Fundstellen aus dem Audittrail,
zusammengeführte Feststellungen) und wiederholten sich dadurch. Hier wird nur zusammengefasst, nichts umformuliert:
- doppelte bzw. in anderen enthaltene Angaben fallen weg,
- „Session n (Thema)“ entfällt, wenn die Session schon anderswo genannt ist,
- „auch in: …“ (weitere Fundstellen derselben Stelle) entfällt,
- alle „Eingesehen: …“-Angaben werden zu einer Zeile, höchstens MAX_DOKS Dokumente („… und n weitere“).
"""
from __future__ import annotations

import re

MAX_DOKS = 4
_EINGESEHEN = re.compile(r"(?i)^\s*(eingesehen|eingesehene dokumente|dokumente eingesehen)\s*:\s*")
_SESSION = re.compile(r"(?i)^session\s+([\w.\-]+)\s*(\([^)]*\))?$")


def _k(t: str) -> str:
    return re.sub(r"\W+", " ", str(t or "").lower()).strip()


def _in(a: str, b: str) -> bool:
    """a steckt (wortweise) in b."""
    return bool(a) and f" {a} " in f" {b} "


def _teile(zeile: str) -> list[str]:
    """Zeile an „;“ trennen – nicht innerhalb von Klammern."""
    out, tiefe, cur = [], 0, ""
    for ch in zeile:
        tiefe += ch == "("
        tiefe -= ch == ")" and tiefe > 0
        if ch == ";" and not tiefe:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return [x.strip().rstrip(".").strip() for x in out if x.strip().rstrip(".").strip()]


def straffen(text: str) -> str:
    if not str(text or "").strip():
        return ""
    angaben, doks, zeile_von = [], [], {}
    for nr, zeile in enumerate(str(text).splitlines()):
        zeile = re.sub(r"(?i)[;,]?\s*auch in:.*$", "", zeile).strip()
        if not zeile:
            continue
        m = _EINGESEHEN.match(zeile)
        if m:
            doks += _teile(zeile[m.end():])
            continue
        for t in _teile(zeile):
            m2 = _EINGESEHEN.match(t)
            if m2:
                doks.append(t[m2.end():])
            else:
                angaben.append(t)
                zeile_von[len(angaben) - 1] = nr
    # doppelte / enthaltene Angaben weg
    def eindeutig(liste):
        out = []
        for t in liste:
            k = _k(t)
            if not k or any(_in(k, _k(u)) for u in out):
                continue
            out = [u for u in out if not _in(_k(u), k)] + [t]
        return out
    angaben_alle = list(angaben)
    angaben, doks = eindeutig(angaben), eindeutig(doks)
    # Dokumente, die schon in einer Angabe stehen, nicht noch einmal
    doks = [d for d in doks if not any(_in(_k(d), _k(a)) for a in angaben)]
    # „Session n (Thema)“ nur, wenn die Session sonst nicht genannt ist
    rest = []
    for t in angaben:
        m = _SESSION.match(t)
        if m and any(re.search(rf"(?i)session\s+{re.escape(m.group(1))}\b", u) for u in angaben if u is not t):
            continue
        rest.append(t)
    # Zeilen wie im Original beibehalten (Angaben einer Zeile mit „; “)
    pos = {id(t): zeile_von.get(i, 0) for i, t in enumerate(angaben_alle)}
    gruppen: dict[int, list[str]] = {}
    for t in rest:
        gruppen.setdefault(pos.get(id(t), 0), []).append(t)
    zeilen = ["; ".join(g) for _, g in sorted(gruppen.items())]
    if doks:
        mehr = len(doks) - MAX_DOKS
        zeilen.append("Eingesehen: " + "; ".join(doks[:MAX_DOKS]) + (f" und {mehr} weitere" if mehr > 0 else ""))
    return "\n".join(zeilen)
