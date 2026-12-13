"""Unabhängigkeitsbestätigung (A00F202): unbenannte Datumsfelder über den Unterschriftslinien benennen.

In der Vorlage steht über jedem Namensfeld „Auditteam<n>“ ein Datumsfeld ohne Namen (nur das erste heißt „Datum“).
Damit die Daten in der App bearbeitet werden können, bekommen sie den Namen „DatumAuditteam<n>“
(Zuordnung je Tabelle: unbenannte Felder der Zeile darüber in derselben Reihenfolge wie die Namensfelder).
"""
from __future__ import annotations

import re

from . import wordsync

W = wordsync.W
MUSTER = re.compile(r"^Auditteam(\d+)$")


def _ffdata(el):
    for fc in el.iter(W("w:fldChar")):
        ffd = fc.find(W("w:ffData"))
        if ffd is not None:
            yield ffd


def _name(ffd) -> str:
    n = ffd.find(W("w:name"))
    return (n.get(W("w:val")) or "") if n is not None else ""


def datumsfelder_benennen(wd) -> str | None:
    namen = sorted((int(MUSTER.match(n).group(1)), n) for n in wd.formfields if MUSTER.match(n))
    if not namen:
        return None
    benannt = []
    tabellen = {}
    for nr, n in namen:
        cf = wd.formfields[n][0]
        tr = next((a for a in cf.begin_run.iterancestors() if a.tag == W("w:tr")), None)
        if tr is None:
            continue
        tabellen.setdefault(id(tr), (tr, []))[1].append(nr)
    for tr, nrs in tabellen.values():
        oben = tr.getprevious()
        while oben is not None and oben.tag != W("w:tr"):
            oben = oben.getprevious()
        if oben is None:
            continue
        unbenannt = [f for f in _ffdata(oben) if not _name(f) and f.find(W("w:checkBox")) is None]
        if len(unbenannt) != len(nrs):
            continue
        for ffd, nr in zip(unbenannt, sorted(nrs)):
            n = ffd.find(W("w:name"))
            if n is None:
                n = ffd.makeelement(W("w:name"), {})
                ffd.insert(0, n)
            n.set(W("w:val"), f"DatumAuditteam{nr}")
            benannt.append(nr)
    if not benannt:
        return None
    wd._scan()
    return f"Datumsfelder der Unabhängigkeitsbestätigung benannt ({len(benannt)})"
