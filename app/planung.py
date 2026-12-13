"""Arbeitsblätter „Auditplanung“ und „Teilnehmer“ und ihre Übertragung in die Word-Dokumente.

- Auditplanung: Audittage (Datum, Stufe 1 ja/nein) mit Zeilen (Uhrzeit, Standort/OE, Prozesse,
  Auditor, Gesprächspartner, Normforderungen) -> Plan-Tabellen in A00F201/A00F206 („Audittag (Datum)“).
  Je Audittag eine Tabelle; weitere Tage werden als Kopie der ersten Plan-Tabelle angehängt.
- Teilnehmer: Name und Funktion -> Teilnehmerliste A00F203 (Unterschriftsspalten bleiben leer).

Wie bei den Tabellen im Bericht gilt: Erster Kontakt merkt sich die Vorlage; geschrieben wird nur, wenn die
Tabelle in Word seit dem letzten Schreiben unverändert ist – sonst wird zur Prüfung angeboten.
"""
from __future__ import annotations

import copy
import re
from datetime import date

from docx.oxml.ns import qn

from . import bericht, config, db, wordsync

W_P, W_TBL, W_TR, W_TC = bericht.W_P, bericht.W_TBL, bericht.W_TR, bericht.W_TC
_cell_text = bericht._cell_text
_set_cell = bericht._set_cell
KOPF = "## "
WOCHENTAGE = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
PLAN_SPALTEN = ["zeit", "ort", "prozess", "auditor", "partner", "norm"]


def _items(audit_id: str, kind: str) -> list[dict]:
    out = []
    for r in db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind=? ORDER BY position, id",
                               (audit_id, kind)).fetchall():
        d = db.pj(r["data"], {})
        d["_id"] = r["id"]
        out.append(d)
    return out


# ------------------------------------------------------------------ Auditplan

def _plan_aufbau(tbl):
    """(Index der Spaltenkopfzeile, Index der Fußnotenzeile) oder None, wenn keine Plan-Tabelle."""
    trs = tbl.findall(W_TR)
    for i, tr in enumerate(trs[:4]):
        tcs = tr.findall(W_TC)
        if len(tcs) >= 6 and _cell_text(tcs[0]).strip().rstrip(".").lower() == "nr" \
                and _cell_text(tcs[1]).lower().startswith("uhrzeit"):
            if i == 0 or "audittag" not in _cell_text(trs[0]).lower():
                return None
            fuss = len(trs)
            for j in range(i + 1, len(trs)):
                if re.match(r"\s*1\)", _cell_text(trs[j].findall(W_TC)[0])):
                    fuss = j
                    break
            return i, fuss
    return None


def _nummeriert(tc) -> bool:
    p = tc.find(W_P)
    return p is not None and p.find(qn("w:pPr") + "/" + qn("w:numPr")) is not None


def _ohne_nummerierung(tc) -> None:
    """Automatische Nummerierung/Aufzählung abschalten (auch wenn sie aus der Formatvorlage kommt)."""
    for p in tc.findall(W_P):
        ppr = p.find(qn("w:pPr"))
        if ppr is None:
            ppr = p.makeelement(qn("w:pPr"), {})
            p.insert(0, ppr)
        num = ppr.find(qn("w:numPr"))
        if num is not None:
            ppr.remove(num)
        num = ppr.makeelement(qn("w:numPr"), {})
        num.append(num.makeelement(qn("w:ilvl"), {qn("w:val"): "0"}))
        num.append(num.makeelement(qn("w:numId"), {qn("w:val"): "0"}))
        # Schema-Reihenfolge: pStyle, keepNext, keepLines, pageBreakBefore, framePr, widowControl, numPr …
        pos = 0
        for i, ch in enumerate(ppr):
            if ch.tag in (qn("w:pStyle"), qn("w:keepNext"), qn("w:keepLines"), qn("w:pageBreakBefore"),
                          qn("w:framePr"), qn("w:widowControl")):
                pos = i + 1
        ppr.insert(pos, num)


def finde_plaene(wd) -> list:
    return [t for t in wd.doc.element.body.iter(W_TBL) if _plan_aufbau(t)]


def lies_plan(wd) -> list[list[str]]:
    out = []
    for n, tbl in enumerate(finde_plaene(wd), 1):
        h, fuss = _plan_aufbau(tbl)
        trs = tbl.findall(W_TR)
        kopf_tc = trs[0].findall(W_TC)[0]
        out.append([KOPF + (f"{n}. " if _nummeriert(kopf_tc) else "") + _cell_text(kopf_tc).strip()])
        rows = [[_cell_text(tc).strip() for tc in tr.findall(W_TC)[:7]] for tr in trs[h + 1:fuss]]
        while rows and not any(rows[-1][1:]):
            rows.pop()
        out.extend(rows)
    return out


def _gruppen(rows: list[list[str]]) -> list[tuple[str, list]]:
    g = []
    for r in rows:
        if len(r) == 1 and str(r[0]).startswith(KOPF):
            g.append((r[0][len(KOPF):], []))
        elif g:
            g[-1][1].append(r)
    return g


def schreibe_plan(wd, rows: list[list[str]]) -> None:
    tage = _gruppen(rows)
    tabellen = finde_plaene(wd)
    if not tabellen or not tage:
        return
    muster = copy.deepcopy(tabellen[0])
    # Anzahl der Plan-Tabellen an die Audittage anpassen
    while len(tabellen) < len(tage):
        neu = copy.deepcopy(muster)
        abstand = tabellen[-1].makeelement(W_P, {})
        tabellen[-1].addnext(abstand)
        abstand.addnext(neu)
        tabellen.append(neu)
    for t in tabellen[len(tage):]:
        prev = t.getprevious()
        if prev is not None and prev.tag == W_P and not _cell_text(prev):
            prev.getparent().remove(prev)
        t.getparent().remove(t)
    for tbl, (kopf, zeilen) in zip(tabellen, tage):
        h, fuss = _plan_aufbau(tbl)
        trs = tbl.findall(W_TR)
        kopf_tc = trs[0].findall(W_TC)[0]
        # automatisch nummerierte Kopfzeile (Word zählt selbst „1.“, „2.“): Nummer nicht doppelt schreiben
        _set_cell(kopf_tc, re.sub(r"^\d+\.\s*", "", kopf) if _nummeriert(kopf_tc) else kopf)
        daten = trs[h + 1:fuss]
        if not daten:
            continue
        while len(daten) < max(1, len(zeilen)):
            neu = copy.deepcopy(daten[-1])
            daten[-1].addnext(neu)
            daten.append(neu)
        for tr in daten[max(1, len(zeilen)):]:
            tbl.remove(tr)
        daten = daten[:max(1, len(zeilen))]
        for tr, werte in zip(daten, zeilen or [[""] * 7]):
            tcs = tr.findall(W_TC)[:7]
            if tcs:
                _ohne_nummerierung(tcs[0])  # Nr. als fester Text, damit jede Tabelle bei 1. beginnt
            for tc, v in zip(tcs, list(werte) + [""] * 7):
                _set_cell(tc, v)


def _datum_text(d: str) -> str:
    x = wordsync.parse_date(str(d or ""))
    return f"{WOCHENTAGE[x.weekday()]}, {x.strftime('%d.%m.%Y')}" if x else ""


def _zeit(z: dict) -> str:
    von, bis = str(z.get("von") or "").strip(), str(z.get("bis") or "").strip()
    return f"{von} - {bis}" if von and bis else (von or bis)


def tage(audit_id: str) -> list[dict]:
    ts = _items(audit_id, "audittag")
    return sorted(ts, key=lambda t: (str(t.get("datum") or "9999"), t["_id"]))


def plan_zeilen(audit_id: str, rel_path: str) -> list[list[str]] | None:
    """Soll-Inhalt der Plan-Tabellen für dieses Dokument (None = keine Audittage geplant)."""
    zuo = config.load().get("auditplan_zuordnung", {})
    art = next((v for k, v in zuo.items() if k.lower() in rel_path.lower()), None)
    ts = [t for t in tage(audit_id) if art is None or bool(t.get("stufe1")) == (art == "stufe1")]
    if not ts:
        return None
    out = []
    for n, t in enumerate(ts, 1):
        dt = _datum_text(t.get("datum"))
        out.append([KOPF + f"{n}. Audittag" + (f": {dt}" if dt else "") + (" (Stufe 1)" if t.get("stufe1") and art is None else "")])
        for i, z in enumerate(t.get("zeilen") or [], 1):
            out.append([f"{i}.", _zeit(z)] + [str(z.get(k) or "").strip() for k in PLAN_SPALTEN[1:]])
    return out


# ------------------------------------------------------------------ Teilnehmerliste

def finde_teilnehmer(wd):
    """(Datentabelle, Startzeile) der Teilnehmerliste oder None."""
    for tbl in wd.doc.element.body.iter(W_TBL):
        trs = tbl.findall(W_TR)
        if not trs or _cell_text(trs[0]).strip().lower() != "teilnehmerliste":
            continue
        nxt = tbl.getnext()
        hops = 0
        while nxt is not None and nxt.tag == W_P and not _cell_text(nxt) and hops < 3:
            nxt = nxt.getnext()
            hops += 1
        if nxt is not None and nxt.tag == W_TBL:
            return nxt, 0
        # Kopf und Daten in einer Tabelle: Daten nach der Zeile „Name“
        for i, tr in enumerate(trs):
            if _cell_text(tr.findall(W_TC)[0]).strip().lower() == "name":
                return tbl, i + 1
    return None


def lies_teilnehmer(tbl, start) -> list[list[str]]:
    rows = [[_cell_text(tc).strip() for tc in tr.findall(W_TC)[:2]] for tr in tbl.findall(W_TR)[start:]]
    while rows and not any(rows[-1]):
        rows.pop()
    return rows


def schreibe_teilnehmer(tbl, start, rows) -> None:
    trs = tbl.findall(W_TR)[start:]
    if not trs:
        return
    while len(trs) < len(rows):
        neu = copy.deepcopy(trs[-1])
        trs[-1].addnext(neu)
        trs.append(neu)
    for i, tr in enumerate(trs):
        vals = rows[i] if i < len(rows) else ["", ""]
        for tc, v in zip(tr.findall(W_TC)[:2], vals):
            _set_cell(tc, v)


def teilnehmer_zeilen(audit_id: str) -> list[list[str]]:
    return [[str(t.get("name") or "").strip(), str(t.get("funktion") or "").strip()]
            for t in _items(audit_id, "teilnehmer") if str(t.get("name") or "").strip()]


# ------------------------------------------------------------------ Abgleich (wie Tabellen im Bericht)

def planen(audit_id: str, rel_path: str, wd, lw: dict, new_pending: list, pend_fields: set) -> tuple[dict, list]:
    """Gibt (zu schreiben: feld -> (schreibfunktion, zeilen), erledigte Prüfungen) zurück."""
    kandidaten = []
    if finde_plaene(wd):
        kandidaten.append(("_tab:Auditplan", lies_plan(wd), plan_zeilen(audit_id, rel_path),
                           lambda rows: schreibe_plan(wd, rows)))
    tn = finde_teilnehmer(wd)
    if tn:
        soll = teilnehmer_zeilen(audit_id)
        kandidaten.append(("_tab:Teilnehmerliste", lies_teilnehmer(*tn), soll or None,
                           lambda rows, tn=tn: schreibe_teilnehmer(tn[0], tn[1], rows)))
    write, resolved = {}, []
    for field, cur, soll, fn in kandidaten:
        vkey = "_tabvorlage:" + field[5:]
        if field not in lw:
            lw[vkey] = cur
            lw[field] = cur
        target = soll if soll is not None else lw.get(vkey, cur)
        lwv = lw.get(field)
        if cur == target:
            lw[field] = target
            resolved.append(field)
            continue
        if field in pend_fields:
            continue
        if cur == lwv:
            write[field] = (fn, target)
        else:
            kind = "word_aenderung" if target == lwv else "konflikt"
            new_pending.append((field, kind, cur, target, lwv))
            pend_fields.add(field)
    return write, resolved


def team(sd: dict) -> list[str]:
    keys = ["Auditleiter"] + [f"Auditor{i}" for i in range(1, 7)] + [f"Experte{i}" for i in range(1, 7)]
    out = []
    for k in keys:
        v = str(sd.get(k) or "").strip()
        if v and v not in out:
            out.append(v)
    return out
