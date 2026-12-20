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
                if "\n" in str(v):
                    _linksbuendig(tc)  # Auditblock mit Unterthemen


def _datum_text(d: str) -> str:
    x = wordsync.parse_date(str(d or ""))
    return f"{WOCHENTAGE[x.weekday()]}, {x.strftime('%d.%m.%Y')}" if x else ""


def _minuten(s) -> int | None:
    m = re.match(r"^\s*(\d{1,2})[:.](\d{2})", str(s or ""))
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def _hhmm(m: int) -> str:
    return f"{(m // 60) % 24:02d}:{m % 60:02d}"


def dauer(z: dict) -> int | None:
    """Dauer einer Zeile in Minuten. Ältere Zeilen (nur von/bis) werden umgerechnet."""
    d = z.get("dauer")
    if d not in (None, ""):
        try:
            return max(0, int(round(float(str(d).replace(",", ".")))))
        except ValueError:
            return None
    v, b = _minuten(z.get("von")), _minuten(z.get("bis"))
    return b - v if v is not None and b is not None and b >= v else None


def zeiten(tag: dict) -> list[tuple[str, str]]:
    """Beginn/Ende je Zeile wie in der Excel-Planung: Beginn = Ende der Vorzeile, Ende = Beginn + Dauer."""
    zeilen = tag.get("zeilen") or []
    cur = _minuten(tag.get("beginn"))
    if cur is None:
        cur = next((_minuten(z.get("von")) for z in zeilen if _minuten(z.get("von")) is not None), None)
    if cur is None:
        cur = 9 * 60
    out = []
    for i, z in enumerate(zeilen):
        if z.get("parallel") and i > 0 and out:
            out.append(out[-1])  # Parallelsession: gleiche Zeit wie die Session davor
            continue
        if "dauer" not in z and _minuten(z.get("von")) is not None:
            cur = _minuten(z.get("von"))  # ältere Zeile mit fester Uhrzeit
        d = dauer(z)
        if d is None:
            out.append((_hhmm(cur), ""))
            continue
        out.append((_hhmm(cur), _hhmm(cur + d)))
        cur += d
    return out


def _zeit(von: str, bis: str) -> str:
    return f"{von} - {bis}" if von and bis and von != bis else (von or bis)


# Ben (20.12.2026): „Die Prozessnummer ist wichtig, darf im Auditplan aber nicht auftauchen. Bitte die Prozessnummern
# grundsätzlich nicht anzeigen, die dürfen an der Stelle, wo es gepflegt wird, aber durchaus stehen.“
# „P13 Recht und Einhaltung“ → Thema „Recht und Einhaltung“, Nummer intern in z["prozess_nr"] (für Zuordnungen).
RX_PROZESSNR = re.compile(r"^(?P<vor>(?:Dokumentenprüfung|Vertiefung|Stichproben zu)\s*:\s*)?"
                          r"(?P<nr>[A-Z]{1,3}\s?\d{1,3}(?:\.\d{1,2})?)\s*[:.\-–]?\s+(?=[A-Za-zÄÖÜäöü])")


def ohne_prozessnummer(text: str) -> tuple[str, str]:
    """(Text ohne führende Prozessnummer, Nummer oder "")."""
    t = str(text or "")
    m = RX_PROZESSNR.match(t)
    if not m:
        return t, ""
    return (m.group("vor") or "") + t[m.end():], m.group("nr").replace(" ", "")


def prozessnummern_abtrennen(zeilen: list[dict]) -> bool:
    """Prozessnummern aus dem Thema der Planzeilen nehmen (bleiben in prozess_nr). True, wenn sich etwas geändert hat."""
    geaendert = False
    for z in zeilen or []:
        name, nr = ohne_prozessnummer(z.get("prozess"))
        if nr:
            z["prozess"] = name
            z.setdefault("prozess_nr", nr)
            geaendert = True
    return geaendert


def ohne_prozessnummern_text(text: str) -> str:
    """Prozessnummern auch in Hinweistexten weglassen („… P10 Vorfallmanagement …“)."""
    return re.sub(r"(?<![\w.])[A-Z]{1,3}\d{1,3}\s+(?=[A-ZÄÖÜ][a-zäöüß])", "", str(text or ""))


def thema_text(z: dict, einzeilig: bool = False) -> str:
    """Thema einer Planzeile für Dokumente, Export und Notizen (Ben, 20.12.2026: Themen zusammenfassen):
    Zusammenfassung (übergeordnetes Thema) vorn, darunter die zugeordneten Prozesse (eine Zeile je Prozess)."""
    ober = str(z.get("oberthema") or "").strip()
    pr = [x.strip() for x in str(z.get("prozess") or "").splitlines() if x.strip()]
    if not ober:
        return ", ".join(pr) if einzeilig else "\n".join(pr)
    if not pr:
        return ober
    return f"{ober}: {', '.join(pr)}" if einzeilig else ober + "".join(f"\n• {x}" for x in pr)


def tage(audit_id: str) -> list[dict]:
    ts = _items(audit_id, "audittag")
    for t in ts:   # Ben (20.12.2026): Prozessnummern nicht im Auditplan – ältere Pläne einmal bereinigen
        if prozessnummern_abtrennen(t.get("zeilen") or []):
            with db.tx() as con:
                con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind='audittag'",
                            (db.j({k: v for k, v in t.items() if k != "_id"}), db.now(), t["_id"], audit_id))
    return sorted(ts, key=lambda t: (str(t.get("datum") or "9999"), t["_id"]))


# ------------------------------------------------------------------ Stufe 1, Auditzeitraum, Themen

def stufe1_noetig(sd: dict) -> tuple[bool, str]:
    v = str(sd.get("ddAuditStufe1") or "").strip().lower()
    if v.startswith("vor-ort") or v.startswith("vor ort"):
        return True, "Stufe 1 laut Stammdatenblatt: Vor-Ort-Besuch"
    if v.startswith("nicht"):
        return False, "Stufe 1 laut Stammdatenblatt nicht erforderlich"
    if v.startswith("durch"):
        return False, "Stufe 1 laut Stammdatenblatt durch die Bewertung der Vorperiode ersetzt"
    if str(sd.get("Stufe1Von") or "").strip():
        return True, "Stufe 1 laut Stammdatenblatt (Zeitraum Stufe 1 eingetragen)"
    if any("zertifizierungsaudit" in str(sd.get(f"Auditart{i}") or "").lower() for i in range(1, 5)):
        return True, "Zertifizierungsaudit – im Stammdatenblatt ist bei „Stufe 1“ noch nichts ausgewählt"
    return False, "Kein Stufe-1-Audit (keine Erstzertifizierung)"


def zeitraum(sd: dict, stufe1: bool) -> tuple[str, str]:
    """(von, bis) als ISO-Datum; bei nur einem Datum gilt es für beide."""
    k = ("Stufe1Von", "Stufe1Bis") if stufe1 else ("Von", "Bis")
    v, b = (wordsync.parse_date(str(sd.get(x) or "")) for x in k)
    v, b = v or b, b or v
    return (v.isoformat() if v else "", b.isoformat() if b else "")


def _de(iso: str) -> str:
    x = wordsync.parse_date(iso)
    return x.strftime("%d.%m.%Y") if x else ""


def datum_hinweise(audit_id: str, sd: dict) -> list[dict]:
    """Audittage außerhalb des Auditzeitraums, ohne Datum oder doppelt (je Stufe)."""
    noetig, _ = stufe1_noetig(sd)
    out, gesehen = [], set()
    for t in tage(audit_id):
        s1 = bool(t.get("stufe1"))
        name = ("Stufe 1" if s1 else ("Stufe 2" if noetig else "Audit"))
        dat = str(t.get("datum") or "")
        if s1 and not noetig:
            out.append({"tag": t["_id"], "text": f"Auditplanung: Ein Audittag ist als Stufe 1 geplant ({_de(dat) or 'ohne Datum'}), "
                                                  "laut Stammdatenblatt ist aber kein Stufe-1-Audit vorgesehen."})
            continue
        if not dat:
            out.append({"tag": t["_id"], "text": f"Auditplanung ({name}): Ein Audittag hat noch kein Datum."})
            continue
        v, b = zeitraum(sd, s1)
        if v and b and not (v <= dat <= b):
            out.append({"tag": t["_id"], "text": f"Auditplanung ({name}): Der Audittag {_de(dat)} liegt außerhalb des Auditzeitraums "
                                                  f"{_de(v)} – {_de(b)} laut Stammdatenblatt."})
        if (s1, dat) in gesehen:
            out.append({"tag": t["_id"], "text": f"Auditplanung ({name}): Der {_de(dat)} ist doppelt geplant."})
        gesehen.add((s1, dat))
    return out


def standards(sd: dict) -> list[str]:
    out = []
    for i in range(1, 5):
        v = str(sd.get(f"Standard{i}") or "").strip()
        if not v or re.fullmatch(r"[-–—.\s]*", v):
            continue
        if v.lower().startswith("sonstig"):
            v = str(sd.get(f"Stand{i}") or "").split(":")[0].strip() or v
        if v not in out:
            out.append(v)
    return out


THEMEN_SPALTEN = ["ISO 27001", "ITSiKat", "ISO 27017", "ISO 27018", "ISO 27019", "§8a BSiG", "SzA", "ISO 9001", "B3S SAE",
                  "ITSiKat 1a", "ITSiKat 1b"]
SPALTEN_ANZEIGE = {"ITSiKat": "IT-SiKat", "SzA": "SzA", "ITSiKat 1a": "IT-SiKat 1a", "ITSiKat 1b": "IT-SiKat 1b"}
# Ben (15.12.2026): IT-Sicherheitskatalog auf Basis ISO/IEC 27001:2022 – Controls der ISO 27001 und der ISO 27019:2024,
# an der passenden Stelle einsortiert. Abgeleitet (nicht gespeichert), damit sie den beiden Spalten immer folgen.
SPALTEN_TITEL = {"ITSiKat 1a": "IT-Sicherheitskatalog gem. § 11 Absatz 1a EnWG (08/2015) auf Basis ISO/IEC 27001:2022",
                 "ITSiKat 1b": "IT-Sicherheitskatalog gem. § 11 Absatz 1b EnWG (12/2018) auf Basis ISO/IEC 27001:2022"}
ABGELEITET = {"ITSiKat 1a": ("ISO 27001", "ISO 27019"), "ITSiKat 1b": ("ISO 27001", "ISO 27019")}


def _control_schluessel(c: str):
    """4.1 < 10.2 < A.5.1 < A.5.10 < A.8.1 (Kapitel vor Anhang A, Zahlen numerisch)."""
    c = str(c).strip()
    anhang = c[:2].upper() == "A."
    teile = re.findall(r"\d+|[A-Za-z]+", c[2:] if anhang else c)
    return (1 if anhang else 0, [(0, int(x), "") if x.isdigit() else (1, 0, x.upper()) for x in teile])


# DQS (Ben, 15.12.2026): alles in „Regelwerke und Referenzen“, je gewähltem Regelwerk ein Absatz
DQS_NAMEN = {"ISO 27001": "ISO 27001:2022", "ISO 27019": "ISO 27019:2024", "ISO 27017": "ISO 27017:2015",
             "ISO 27018": "ISO 27018:2019", "ISO 9001": "ISO 9001:2015",
             "ITSiKat 1a": "IT-Sicherheitskatalog § 11 Abs. 1a EnWG (08/2015)",
             "ITSiKat 1b": "IT-Sicherheitskatalog § 11 Abs. 1b EnWG (12/2018)"}
_STD_TEIL = re.compile(r"^(ISO(?:/IEC)?\s*\d{4,5}(?:-\d+)?)(?::\d{4})?\s*(.*)$", re.I)


def _norm_lesen(text: str) -> dict:
    """„ISO 27001:2022 4.1; 4.2“ (DQS-Plan/-Excel) → {"ISO 27001": ["4.1", "4.2"]}; Standard ohne Kapitel → leere Liste."""
    out: dict = {}
    akt = None
    for teil in re.split(r"[;\n]", str(text or "")):
        teil = teil.strip()
        if not teil:
            continue
        m = _STD_TEIL.match(teil)
        if m:
            akt = "ISO " + re.sub(r"\D", "", m.group(1)[3:].split("-")[0])
            out.setdefault(akt, [])
            teil = m.group(2).strip()
        if akt and teil:
            for c in re.split(r"\s*,\s*", teil):
                c = re.sub(r"\b0+(\d)", r"\1", c.strip())
                if c and c not in out[akt]:
                    out[akt].append(c)
    return out


def dqs_regelwerke(z: dict, kat: dict, spalten: list[str]) -> str:
    """Inhalt der DQS-Spalte „Regelwerke und Referenzen“: eigene Fassung (norm_dqs) oder je gewähltem Standard eine Zeile
    „<Regelwerk> <Controls>“ – aus der Themenliste, sonst aus den Angaben des eingelesenen Plans (z.norm)."""
    if str(z.get("norm_dqs") or "").strip():
        return str(z["norm_dqs"]).strip()
    th = kat.get(str(z.get("prozess") or "").strip()) or {}
    linien = [x.strip() for x in str(z.get("prozess") or "").splitlines() if x.strip()]
    if not th and len(linien) > 1:   # mehrere Prozesse (Zusammenfassung): Normbezüge vereinigen
        norm: dict = {}
        for x in linien:
            for k, v in ((kat.get(x) or {}).get("norm") or {}).items():
                norm.setdefault(k, [])
                norm[k] += [c for c in v or [] if c not in norm[k]]
        th = {"norm": norm} if norm else {}
    if th.get("norm"):
        basis = {k: list(v) for k, v in th["norm"].items() if v}
    else:
        basis = _norm_lesen(z.get("norm") or "")
    genannt = set(basis)
    for sp, quellen in ABGELEITET.items():
        if any(q in genannt for q in quellen):
            genannt.add(sp)
    basis = norm_abgeleitet(basis)
    zeilen = [str(th.get("norm_allgemein") or "").strip()] if str(th.get("norm_allgemein") or "").strip() else []
    for sp in spalten:
        name = DQS_NAMEN.get(sp, SPALTEN_ANZEIGE.get(sp, sp))
        if basis.get(sp):
            zeilen.append(f"{name} {', '.join(basis[sp])}")
        elif sp in genannt:
            zeilen.append(name)
    return "\n".join(zeilen)


def norm_abgeleitet(norm: dict) -> dict:
    """Normverknüpfungen eines Themas inkl. der abgeleiteten Spalten (IT-SiKat 1a/1b = ISO 27001 + ISO 27019)."""
    out = dict(norm or {})
    for sp, quellen in ABGELEITET.items():
        if out.get(sp):
            continue
        werte = []
        for q in quellen:
            for c in out.get(q) or []:
                if str(c).strip() and c not in werte:
                    werte.append(c)
        if werte:
            out[sp] = sorted(werte, key=_control_schluessel)
    return out


def alle_spalten() -> list[str]:
    """Feste Normspalten + selbst aufgenommene Prüfgrundlagen (config pruefgrundlagen)."""
    out = list(THEMEN_SPALTEN)
    for p in config.load().get("pruefgrundlagen") or []:
        k = str((p or {}).get("kuerzel") or "").strip() if isinstance(p, dict) else ""
        if k and k not in out:
            out.append(k)
    return out


def themen_spalten(std: str, stelle: str = "") -> list[str]:
    n = re.sub(r"[\s/]", "", std.lower()).replace("isoiec", "iso").replace("dinen", "")
    if "sicherheitskatalog" in n or "sikat" in n:
        # Ben (15.12.2026): Katalog „auf Basis ISO/IEC 27001:2022“ bzw. DQS → Spalte mit ISO-27001- und ISO-27019-Controls
        teil = "1a" if re.search(r"(absatz|abs\.?|sikat)1a", n) else "1b" if re.search(r"(absatz|abs\.?|sikat)1b", n) else ""
        if teil and ("basis" in n or stelle == "DQS"):
            return [f"ITSiKat {teil}"]
    eigene = [k for k in alle_spalten()[len(THEMEN_SPALTEN):] if re.sub(r"[\s/]", "", k.lower()) in n]
    if eigene:  # selbst aufgenommene Prüfgrundlage (Kürzel im Standardnamen)
        return eigene
    if "sikat" in n:
        return ["ITSiKat", "ISO 27019"]
    if "bsig" in n or "8a" in n:
        return ["§8a BSiG"]
    if "angriffserkennung" in n or n.startswith("sza"):
        return ["SzA"]
    if "b3s" in n:
        return ["B3S SAE"]
    return [s for s in THEMEN_SPALTEN if s.startswith("ISO") and s.lower().replace(" ", "") in n]


def spalten_standard(sd: dict, stelle: str = "") -> list[str]:
    """Normspalten der Themenliste, die zu den auditierten Standards gehören."""
    out = []
    for std in standards(sd):
        for sp in themen_spalten(std, stelle):
            if sp not in out:
                out.append(sp)
    return out


def planungsinfo(audit_id: str) -> dict:
    l = _items(audit_id, "planungsinfo")
    return l[0] if l else {}


def spalten_auswahl(audit_id: str, sd: dict) -> list[str]:
    sp = planungsinfo(audit_id).get("spalten")
    if isinstance(sp, list):
        return [x for x in alle_spalten() if x in sp]
    from . import audits
    return spalten_standard(sd, audits.stelle_von(audit_id))


def norm_text(thema: dict | None, sd: dict, spalten: list[str] | None = None, eigene: dict | None = None) -> str:
    """Normforderungen einer Zeile: allgemeiner Bezug + je ausgewählter Spalte (eigene Einträge vor Themenliste)."""
    thema = thema or {}
    norm, teile, eigene = norm_abgeleitet(thema.get("norm") or {}), [], eigene or {}
    if str(thema.get("norm_allgemein") or "").strip():
        teile.append(str(thema["norm_allgemein"]).strip())
    for sp in (spalten if spalten is not None else spalten_standard(sd)):
        if sp in eigene:
            txt = str(eigene.get(sp) or "").strip()
        else:
            txt = ", ".join(str(c) for c in norm.get(sp) or [] if str(c).strip())
        if txt:
            teile.append(f"{SPALTEN_ANZEIGE.get(sp, sp)} {txt}")
    return "; ".join(teile)


def themen(c: dict | None = None) -> list[dict]:
    c = c or config.load()
    return [t for t in c.get("planung_themen") or [] if isinstance(t, dict) and t.get("thema")]


def kuerzel(name: str) -> str:
    teile = [t for t in re.split(r"[\s\-]+", re.sub(r"\(.*?\)", "", name or "")) if t and not re.match(r"^(dr|prof|dipl|ing|mba|msc)\.?$", t, re.I)]
    return "".join(t[0].upper() for t in teile if t[0].isalpha())


def dqs_soll(audit_id: str) -> dict | None:
    """DQS: Auditzeit laut Bestellung (Personentage × 8 h), Stufe 1 = Systemanalyse (Ben, 15.12.2026)."""
    from . import audits, dqs_bestellung
    if audits.stelle_von(audit_id) != "DQS":
        return None
    best = dqs_bestellung.liste(audit_id)
    if not best:
        return {"bestellung": False}
    pos = best[-1].get("positionen") or []
    pt = lambda ph: sum(p.get("menge") or 0 for p in pos if p.get("phase") == ph and (p.get("einheit") or "PT") == "PT")
    s1, au = pt("stufe1"), pt("audit")
    # Ben (19.12.2026): beauftragte Zeit je Auditor (Positionen der Bestellung)
    je = [{"name": e["name"], "kuerzel": kuerzel(e["name"]), "rolle": e.get("rolle", ""), "s1_pt": e.get("stufe1_pt", 0),
           "audit_pt": e.get("audit_pt", 0), "h": e.get("stunden", 0)} for e in best[-1].get("auditoren_stunden") or []]
    # Ben (20.12.2026, METZ: „warum 30 h Auditzeit zu viel?“): Maßgeblich ist die Aufstellung unten in der Bestellung
    # (je Auditor und Standort). Die Positionen oben enthalten dort nicht alle Personentage (Co-Auditor fehlte), die
    # Standortzeiten kommen aber aus der Aufstellung – sonst passen Soll und Standorte nicht zusammen.
    pos_s1, pos_au = s1, au
    if best[-1].get("zuordnungen") and je:
        s1_je = round(sum(float(e["s1_pt"] or 0) for e in je), 3)
        au_je = round(sum(float(e["audit_pt"] or 0) for e in je), 3)
        if au_je > 0:
            s1, au = s1_je, au_je
    return {"bestellung": True, "nr": best[-1].get("bestellnummer") or "", "s1_pt": s1, "audit_pt": au,
            "s1": s1 * 8, "audit": (s1 + au) * 8, "je_auditor": je,
            "positionen_pt": {"s1": pos_s1, "audit": pos_au}}


def _pruefgrundlagen_info() -> list[dict]:
    return [{"kuerzel": p["kuerzel"], "name": p.get("name") or p["kuerzel"], "anzahl": len(p.get("anforderungen") or []),
             "eigene": len([a for a in p.get("anforderungen") or [] if a.get("eigen")])}
            for p in config.load().get("pruefgrundlagen") or [] if isinstance(p, dict) and p.get("kuerzel")]


def einstellungen() -> dict:
    """Einstellungen → Auditplanung (gilt für alle Audits, TNC und DQS)."""
    spalten = [{"key": k, "name": SPALTEN_ANZEIGE.get(k, k), "eigen": k not in THEMEN_SPALTEN, "titel": SPALTEN_TITEL.get(k, ""),
                "abgeleitet": " + ".join(ABGELEITET[k]) if k in ABGELEITET else ""} for k in alle_spalten()]
    th = [{**t, "norm_text": "; ".join(f"{SPALTEN_ANZEIGE.get(k, k)}: {', '.join(v)}" for k, v in (t.get("norm") or {}).items()
                                       if v and k not in ABGELEITET)}
          for t in themen()]
    from . import notizvorlagen
    return {"themen": th, "spalten_alle": spalten, "pruefgrundlagen": _pruefgrundlagen_info(),
            "pflicht": list(config.load().get("planung_pflicht_ueberwachung") or []),
            "notiz_vorlagen": notizvorlagen.vorlagen(), "notiz_standard": notizvorlagen.STANDARD,
            "notiz_platzhalter": notizvorlagen.PLATZHALTER}


def _dqs_prozessnamen(audit_id: str) -> list[str]:
    """Prozesse aus „Managementsystem und seine Prozesse“ ohne Nummer – Auswahl beim Zusammenfassen (Ben, 20.12.2026)."""
    try:
        from . import dqs_prozesse
        pr = dqs_prozesse.aufbauen(audit_id).get("prozesse") or []
    except Exception:
        return []
    return [ohne_prozessnummer(str(p.get("prozess") or ""))[0] for p in pr if p.get("prozess")]


def info(audit_id: str, sd: dict) -> dict:
    noetig, grund = stufe1_noetig(sd)
    th = themen()
    dqs = dqs_soll(audit_id)
    extra = {}
    if dqs is not None:
        from . import dqs_zeitplan, planvorschlag
        g = dqs_zeitplan.gemerkt(audit_id) or {}
        extra = {"dqs_standorte": dqs_zeitplan.standorte(audit_id, sd), "dqs_auditoren": g.get("auditoren") or [],
                 "dqs_zeitplan": g.get("datei") or "",
                 "dqs_zyklus": planvorschlag.zyklus_info(audit_id, sd),
                 "dqs_prozesse": _dqs_prozessnamen(audit_id)}
    from . import standorte as _so
    return {
        **extra,
        "standort_adressen": _so.adressen(sd),   # Ben (20.12.2026): Spalte „Standort“ = Anschrift, umbrochen auf 20 Zeichen
        "dqs_soll": dqs,
        "stufe1": {"noetig": noetig, "grund": grund},
        "zeitraum": {"stufe1": zeitraum(sd, True), "audit": zeitraum(sd, False)},
        "themen": [{**t, "norm": norm_abgeleitet(t.get("norm") or {}), "norm_text": norm_text(t, sd)} for t in th],
        "spalten_alle": [{"key": k, "name": SPALTEN_ANZEIGE.get(k, k), "titel": SPALTEN_TITEL.get(k, ""),
                          "dqs_name": DQS_NAMEN.get(k, SPALTEN_ANZEIGE.get(k, k))} for k in alle_spalten()],
        "spalten_standard": spalten_standard(sd, "DQS" if dqs is not None else ""),
        "team": [{"name": n, "kuerzel": kuerzel(n)} for n in team(sd)],
        "standards": standards(sd),
        "hinweise": datum_hinweise(audit_id, sd),
        "pflicht": list(config.load().get("planung_pflicht_ueberwachung") or []),
        "ueberwachung": any("überwachung" in str(sd.get(f"Auditart{i}") or "").lower() for i in range(1, 5)),
        "pruefgrundlagen": _pruefgrundlagen_info(),
    }


def plan_zeilen(audit_id: str, rel_path: str, sd: dict | None = None) -> list[list[str]] | None:
    """Soll-Inhalt der Plan-Tabellen für dieses Dokument (None = keine Audittage geplant)."""
    c = config.load()
    zuo = c.get("auditplan_zuordnung", {})
    art = next((v for k, v in zuo.items() if k.lower() in rel_path.lower()), None)
    ts = [t for t in tage(audit_id) if art is None or bool(t.get("stufe1")) == (art == "stufe1")]
    if not ts:
        return None
    if sd is None:
        r = db.conn().execute("SELECT stammdaten FROM audits WHERE id=?", (audit_id,)).fetchone()
        sd = db.pj(r["stammdaten"], {}) if r else {}
    kat = {t["thema"]: t for t in themen(c)}
    spalten = spalten_auswahl(audit_id, sd)
    out = []
    for n, t in enumerate(ts, 1):
        dt = _datum_text(t.get("datum"))
        out.append([KOPF + f"{n}. Audittag" + (f": {dt}" if dt else "") + (" (Stufe 1)" if t.get("stufe1") and art is None else "")])
        einzeln = []
        for i, (z, (von, bis)) in enumerate(zip(t.get("zeilen") or [], zeiten(t)), 1):
            norm = str(z.get("norm") or "").strip() or norm_text(kat.get(str(z.get("prozess") or "").strip()), sd, spalten,
                                                                  z.get("norm_sp") if isinstance(z.get("norm_sp"), dict) else None)
            ort = str(z.get("ort") or "").strip()
            if z.get("remote") and "remote" not in ort.lower():
                ort = f"{ort} (remote)" if ort else "Remote"
            ober = str(z.get("oberthema") or "").strip()
            prozess = str(z.get("prozess") or "").strip()
            if ober and not z.get("block"):
                prozess = f"{ober}\n• {prozess}" if prozess else ober
            einzeln.append(([f"{i}.", _zeit(von, bis), ort, prozess, str(z.get("auditor") or "").strip(),
                             str(z.get("partner") or "").strip(), norm], z, von, bis))
        out.extend(_bloecke(einzeln))
    return out


def _vereinigt(werte, trenner=", ") -> str:
    teile = []
    for w in werte:
        for x in re.split(r"\s*[,;]\s*", w or ""):
            if x and x not in teile:
                teile.append(x)
    return trenner.join(teile)


def _controls_vereinigt(normtexte) -> list[str]:
    """„ISO 27001 A.7.1, A.7.2; ISO 27019 A.7.1“ mehrerer Zeilen je Standard zusammenführen, ohne Doppelte."""
    namen = sorted(set(SPALTEN_ANZEIGE.values()) | set(SPALTEN_ANZEIGE) | set(alle_spalten()), key=len, reverse=True)
    je, sonst = {}, []
    for txt in normtexte:
        for teil in [t.strip() for t in str(txt or "").split(";") if t.strip()]:
            name = next((n for n in namen if teil.startswith(n + " ") or teil.startswith(n + ":")), None)
            if not name:
                if teil not in sonst:
                    sonst.append(teil)
                continue
            liste = je.setdefault(SPALTEN_ANZEIGE.get(name, name), [])
            for c in re.split(r"\s*,\s*", teil[len(name):].lstrip(": ").strip()):
                if c and c not in liste:
                    liste.append(c)
    return [f"{n} {', '.join(l)}" for n, l in je.items() if l] + sonst


def _bloecke(einzeln: list) -> list[list[str]]:
    """Angehakte, zusammenhängende Zeilen mit demselben übergeordneten Thema werden im Auditplan zu einem Auditblock:
    Zeit vom ersten Beginn bis zum letzten Ende, Thema = übergeordnetes Thema mit den Themen als Unterpunkten."""
    out, i = [], 0
    while i < len(einzeln):
        zeile, z, von, bis = einzeln[i]
        ober = str(z.get("oberthema") or "").strip()
        j = i
        if z.get("block") and ober:
            while j + 1 < len(einzeln) and einzeln[j + 1][1].get("block") \
                    and str(einzeln[j + 1][1].get("oberthema") or "").strip() == ober:
                j += 1
        if not (z.get("block") and ober):
            out.append(zeile)
            i += 1
            continue
        teil = einzeln[i:j + 1]
        nr = teil[0][0][0] if len(teil) == 1 else f"{teil[0][0][0].rstrip('.')}.–{teil[-1][0][0]}"
        bis_max = max((x[3] for x in teil if x[3]), default="")
        unter = [x[0][3] for x in teil if x[0][3]]
        prozess = ober + "".join(f"\n• {u}" for u in unter)
        # Ben: Hauptthema + Unterthemen in einer Zelle; rechts in der Normspalte alle Controls der Unterpunkte
        controls = "; ".join(_controls_vereinigt(x[0][6] for x in teil))
        out.append([nr, _zeit(teil[0][2], bis_max), _vereinigt(x[0][2] for x in teil), prozess,
                    _vereinigt(x[0][4] for x in teil), _vereinigt(x[0][5] for x in teil), controls])
        i = j + 1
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


TEAM_FUNKTION = {k: "Auditor" for k in ["Auditleiter"] + [f"Auditor{i}" for i in range(1, 7)]
                 + [f"Experte{i}" for i in range(1, 7)]}  # Ben: alle Teammitglieder als „Auditor“


def team_teilnehmer(sd: dict) -> list[list[str]]:
    """Alle im Stammdatenblatt eingetragenen Teammitglieder als Teilnehmer (Name, Funktion)."""
    out, gesehen = [], set()
    for k, fkt in TEAM_FUNKTION.items():
        v = str(sd.get(k) or "").strip()
        if v and v != "---" and v not in gesehen:
            gesehen.add(v)
            out.append([v, fkt])
    return out


def teilnehmer_zeilen(audit_id: str) -> list[list[str]]:
    r = db.conn().execute("SELECT stammdaten FROM audits WHERE id=?", (audit_id,)).fetchone()
    team = team_teilnehmer(db.pj(r["stammdaten"], {}) if r else {})
    namen = {n for n, _ in team}
    return team + [[str(t.get("name") or "").strip(), str(t.get("funktion") or "").strip()]
                   for t in _items(audit_id, "teilnehmer")
                   if str(t.get("name") or "").strip() and str(t.get("name") or "").strip() not in namen]


# ------------------------------------------------------------------ Notizen: „Kurze Zusammenfassung der Audit-Sessions“

SESSION_SPALTEN = 3


def _ist_session_kopf(tr) -> bool:
    t = " ".join(_cell_text(tc).lower() for tc in tr.findall(W_TC))
    return "session" in t and "beschreibung" in t


def finde_sessions(wd):
    """(Datentabelle, Startzeile) der Session-Tabelle oder None. Kopf und Daten können in einer Tabelle stehen
    oder die Daten in der nächsten Tabelle (wie in der Notizen-Vorlage)."""
    for tbl in wd.doc.element.body.iter(W_TBL):
        trs = tbl.findall(W_TR)
        for i, tr in enumerate(trs):
            if not _ist_session_kopf(tr):
                continue
            if i + 1 < len(trs):
                return tbl, i + 1, None
            nxt, hops = tbl.getnext(), 0
            while nxt is not None and nxt.tag == W_P and not _cell_text(nxt).strip() and hops < 4:
                nxt, hops = nxt.getnext(), hops + 1
            if nxt is not None and nxt.tag == W_TBL and nxt.findall(W_TR):
                return nxt, 0, tbl
            return None
    return None


W_DRAWING, W_BR, W_R, W_T = qn("w:drawing"), qn("w:br"), qn("w:r"), qn("w:t")
BILD_MARKE = "Bild: "   # Platzhalterzeile im Text; im Dokument steht nur das Bild (Kennung im Bild-Alternativtext)


def _bildkennung(r) -> str:
    """Kennung „Bild: <Datei>“ eines von der App eingesetzten Screenshots (steht im Alternativtext des Bildes)."""
    for dp in r.iter(qn("wp:docPr")):
        d = dp.get("descr") or ""
        if d.startswith(BILD_MARKE):
            return d
    return ""


def _session_zelltext(tc) -> str:
    """Wie _cell_text; ein von der App eingesetzter Screenshot zählt als seine Zeile „Bild: <Datei>“ (so bleibt der
    Zellentext gleich dem geschriebenen Text). Ältere Fassung: Bild über der Bildunterschrift – der Umbruch direkt
    hinter dem Bild zählt nicht mit."""
    paras = []
    for p in tc.iter(W_P):
        s = ""
        for r in p.iter(W_R):
            bild = r.find(W_DRAWING) is not None
            kennung = _bildkennung(r) if bild else ""
            if kennung:
                s += kennung
            for el in r:
                if el.tag == W_T:
                    s += el.text or ""
                elif el.tag == W_BR and not bild:
                    s += "\n"
                elif el.tag == qn("w:tab"):
                    s += "\t"
        paras.append(s)
    return "\n".join(paras).strip()


def _bilder_einsetzen(tc, bilder: dict, part) -> None:
    """Zeilen „Bild: <Datei>“ werden durch das Bild ersetzt (eingebettet, max. 8 cm breit, ohne Bildunterschrift –
    Ben, 14.12.2026). Lässt sich das Bild nicht einbetten (z. B. HEIC), bleibt die Zeile als Text stehen."""
    from docx.oxml import OxmlElement
    from docx.shared import Cm
    p = next(tc.iter(W_P), None)
    runs = p.findall(W_R) if p is not None else []
    if len(runs) != 1:
        return
    r = runs[0]
    rpr = r.find(qn("w:rPr"))
    zeilen = []
    for el in r:
        if el.tag == W_T:
            zeilen.append(el.text or "")
    if not any(z in bilder for z in zeilen):
        return

    def lauf():
        x = OxmlElement("w:r")
        if rpr is not None:
            x.append(copy.deepcopy(rpr))
        return x
    neu = []
    for i, z in enumerate(zeilen):
        if i:
            x = lauf(); x.append(OxmlElement("w:br")); neu.append(x)
        if z in bilder:
            try:
                from . import bild96   # E-Mail-Format: 96 ppi in der eingefügten Breite (max. 8 cm)
                daten, cm = bild96.fuer_word(bilder[z])
                inline = part.new_pic_inline(daten, Cm(cm), None)
                for dp in inline.iter(qn("wp:docPr")):
                    dp.set("descr", z)
                x = lauf()
                d = OxmlElement("w:drawing"); d.append(inline); x.append(d)
                neu.append(x)
                continue
            except Exception:
                pass  # Format nicht einbettbar: Zeile als Text
        x = lauf()
        t = OxmlElement("w:t"); t.text = z; t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve"); x.append(t)
        neu.append(x)
    for x in neu:
        r.addprevious(x)
    p.remove(r)


def lies_sessions(tbl, start, kopf=None) -> list[list[str]]:
    rows = [[_session_zelltext(tc).strip() for tc in tr.findall(W_TC)[:SESSION_SPALTEN]] for tr in tbl.findall(W_TR)[start:]]
    while rows and not any(rows[-1]):
        rows.pop()
    return rows


def _breiten_angleichen(tbl, kopf) -> None:
    """Spaltenbreiten der Datentabelle wie die Kopftabelle (in der Vorlage ist die letzte Spalte sehr schmal)."""
    if kopf is None:
        return
    W_GRID, W_COL = qn("w:tblGrid"), qn("w:gridCol")
    kg, dg = kopf.find(W_GRID), tbl.find(W_GRID)
    if kg is None or dg is None:
        return
    kb, dcols = [c.get(qn("w:w")) for c in kg.findall(W_COL)], dg.findall(W_COL)
    if len(kb) != len(dcols) or not all(kb):
        return
    for c, w in zip(dcols, kb):
        c.set(qn("w:w"), w)
    for tr in tbl.findall(W_TR):
        for tc, w in zip(tr.findall(W_TC), kb):
            tcpr = tc.find(qn("w:tcPr"))
            tcw = tcpr.find(qn("w:tcW")) if tcpr is not None else None
            if tcw is not None:
                tcw.set(qn("w:w"), w)
                tcw.set(qn("w:type"), "dxa")


def schreibe_sessions(tbl, start, rows, kopf=None, bilder: dict | None = None, part=None) -> None:
    trs = tbl.findall(W_TR)[start:]
    if not trs:
        return
    _breiten_angleichen(tbl, kopf)
    while len(trs) < len(rows):
        neu = copy.deepcopy(trs[-1])
        trs[-1].addnext(neu)
        trs.append(neu)
    for i, tr in enumerate(trs):
        if i >= max(len(rows), 1):
            tr.getparent().remove(tr)
            continue
        vals = rows[i] if i < len(rows) else [""] * SESSION_SPALTEN
        for tc, v in zip(tr.findall(W_TC)[:SESSION_SPALTEN], vals):
            _set_cell(tc, v)
            if bilder and part is not None and BILD_MARKE in str(v or ""):
                _bilder_einsetzen(tc, bilder, part)
            if "\n" in str(v or ""):  # Blocksatz würde Zeilen mit manuellem Umbruch auseinanderziehen
                _linksbuendig(tc)


def _linksbuendig(tc) -> None:
    for p in tc.iter(W_P):
        ppr = p.find(qn("w:pPr"))
        if ppr is None:
            ppr = p.makeelement(qn("w:pPr"), {})
            p.insert(0, ppr)
        jc = ppr.find(qn("w:jc"))
        if jc is None:
            jc = ppr.makeelement(qn("w:jc"), {})
            nach = next((ppr.find(qn(t)) for t in ("w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl",
                                                    "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange") if ppr.find(qn(t)) is not None), None)
            if nach is not None:
                nach.addprevious(jc)
            else:
                ppr.append(jc)
        jc.set(qn("w:val"), "left")


def _auditoren_kz(sd: dict) -> list[tuple[str, str]]:
    out, kz = [], []
    for k in ["Auditleiter"] + [f"Auditor{i}" for i in range(1, 7)]:
        n = str(sd.get(k) or "").strip()
        if not n or n in [x[0] for x in out]:
            continue
        k_ = kuerzel(n) or n[:2].upper()
        basis, j = k_, 2
        while k_ in kz:
            k_, j = f"{basis}{j}", j + 1
        kz.append(k_)
        out.append((n, k_))
    return out


def _session_kuerzel(z: dict, team_kz: list[tuple[str, str]]) -> list[str]:
    toks = [t.strip() for t in re.split(r"[,;/+&]|\s+und\s+", str(z.get("auditor") or "")) if t.strip()]
    if any(re.fullmatch(r"(?i)team|alle", t) for t in toks):
        return [k for _, k in team_kz]
    out = []
    for t in toks:
        k = next((k for n, k in team_kz if t.lower() in (k.lower(), n.lower())), t)
        if k not in out:
            out.append(k)
    return out


def notiz_texte(audit_id: str) -> dict:
    """Session-uid -> Text aus „Meine Notizen“ (eigene Notiz, Auswertungen der Transkripte, eingesehene Dokumente)."""
    from . import eigennotizen
    out = {}
    for n in _items(audit_id, "eigennotiz"):
        teile = [str(n.get("notiz") or "").strip()]
        teile += [str(t.get("text") or "").strip() for t in (n.get("aus_transkripten") or []) if isinstance(t, dict) and not t.get("in_notiz")]
        doks = [x for x in (eigennotizen.nachweis_normieren(d) for d in str(n.get("dokumente") or "").splitlines()) if x]
        if doks:
            teile.append("Eingesehene Dokumente: " + "; ".join(doks))
        text = "\n\n".join(t for t in teile if t)
        if text and n.get("session"):
            out[n["session"]] = text
    # Ben (16./17.12.2026): aus dem Audittrail nur Bens Vermerke und die Screenshots in die Notizen, nicht die Prüfpunkte selbst
    try:
        from . import audittrail
        for sid, t in audittrail.notiz_texte(audit_id).items():
            out[sid] = (out[sid] + "\n\n" + t) if out.get(sid) else t
    except Exception:
        pass
    # Screenshots an der passenden Stelle im Notiztext ihrer Session, nur das Bild (Ben, 14.12.2026)
    for sid, bilder in screenshot_zeilen(audit_id).items():
        out[sid] = bilder_im_text(out.get(sid, ""), bilder)
    return out


_hash_cache: dict = {}


def _datei_hash(p) -> str:
    """Inhalt-Kennung einer Bilddatei (gecacht je Pfad und Änderungszeit)."""
    import hashlib
    try:
        st = p.stat()
    except OSError:
        return str(p)
    k = (str(p), st.st_mtime, st.st_size)
    if k not in _hash_cache:
        _hash_cache[k] = hashlib.md5(p.read_bytes()).hexdigest()
    return _hash_cache[k]


def _screenshots(audit_id: str) -> list[tuple]:
    """(Session, Platzhalterzeile, Pfad, Suchtext) aller Screenshots mit Session, nach Aufnahmezeit sortiert."""
    from . import eigennotizen
    out = []
    gesehen = set()
    for d in _items(audit_id, "eigendatei"):
        if d.get("art") != "screenshot" or not d.get("session") or d.get("session") == eigennotizen.ALLGEMEIN:
            continue
        p = eigennotizen.ordner(audit_id) / d["datei"]
        if not p.is_file():
            continue
        kennung = _datei_hash(p)
        from pathlib import Path as _P
        name = _P(d.get("auditkopie") or "").name or d.get("datei") or (d.get("thema") or d.get("name") or "")
        such = " ".join([str(d.get("thema") or "")] + [str(x) for x in d.get("stichworte") or []])
        zeit = eigennotizen.aufnahmezeit(d)
        for sid in eigennotizen.screenshot_sessions(d):   # auch mehreren Sessions zugeordnet (Ben, 14.12.2026)
            if sid != eigennotizen.ALLGEMEIN and (sid, kennung) not in gesehen:   # je Session nur einmal (15.12.)
                gesehen.add((sid, kennung))
                out.append((zeit.isoformat() if zeit else "", sid, BILD_MARKE + name, p, such))
    out.sort(key=lambda x: x[0])
    return [(s, z, p, w) for _, s, z, p, w in out]


_STOPP = set("aber alle als also auch auf aus bei bis das dass dem den der des die dies diese dieser durch eine einem einen "
             "einer eines für hat haben ist mit nach nicht oder sich sie sind und unter vom von vor wird wurde wurden zum zur "
             "über screenshot bild übersicht excel".split())


def _woerter(t: str) -> set:
    return {w[:6] for w in re.findall(r"[a-zäöüß0-9][a-zäöüß0-9\-]{3,}", str(t or "").lower()) if w not in _STOPP}


def bilder_im_text(text: str, bilder: list[tuple[str, str]]) -> str:
    """Screenshots in den Notiztext einer Session setzen – hinter die Zeile, die inhaltlich am besten passt (gleiche
    Begriffe wie Name/Stichworte des Bildes); ohne Treffer ans Ende. bilder = [(Platzhalterzeile, Suchtext)]."""
    zeilen = text.split("\n") if text else []
    hinter: dict = {}
    for zeile, such in bilder:
        ws = _woerter(such)
        best, wert = len(zeilen) - 1, 0
        for i, z in enumerate(zeilen):
            if not z.strip() or z.startswith(BILD_MARKE):
                continue
            v = len(ws & _woerter(z))
            if v > wert:
                best, wert = i, v
        hinter.setdefault(best, []).append(zeile)
    out = []
    if -1 in hinter:
        out += hinter[-1]
    for i, z in enumerate(zeilen):
        out.append(z)
        out += hinter.get(i, [])
    return "\n".join(out)


def screenshot_zeilen(audit_id: str) -> dict:
    out: dict = {}
    for sid, zeile, _, such in _screenshots(audit_id):
        out.setdefault(sid, []).append((zeile, such))
    return out


def screenshot_bilder(audit_id: str) -> dict:
    from . import coauditoren   # dazu die Bilder aus den Notizen der Co-Auditoren (Ben, 15.12.2026)
    return {**coauditoren.bilder(audit_id), **{zeile: p for _, zeile, p, _ in _screenshots(audit_id)}}


def session_zeilen(audit_id: str, rel_path: str, sd: dict | None = None, auditor: str | None = None,
                   ohne_notizen: bool = False) -> list[list[str]] | None:
    """Eine Zeile je Session des Auditplans (Zeilen mit Auditor): Session-ID, Beschreibung, Normforderungen.
    Im Exemplar eines Auditors stehen bei Sessions ohne ihn „Siehe Notizen <Kürzel>“."""
    ts = tage(audit_id)
    if not ts:
        return None
    if sd is None:
        r = db.conn().execute("SELECT stammdaten FROM audits WHERE id=?", (audit_id,)).fetchone()
        sd = db.pj(r["stammdaten"], {}) if r else {}
    if auditor is not None:
        eigener = auditor
    else:
        d = db.conn().execute("SELECT auditor FROM documents WHERE audit_id=? AND rel_path=?", (audit_id, rel_path)).fetchone()
        eigener = d["auditor"] if d is not None and "auditor" in d.keys() else None
    team_kz = _auditoren_kz(sd)
    mein = next((k for n, k in team_kz if n == eigener), None)
    # eigene Notizen (Reiter „Meine Notizen“) nur in das Exemplar dessen, der sie schreibt
    ich = str(config.load().get("ich") or "").strip()
    ich_kz = next((k for n, k in team_kz if n == ich), team_kz[0][1] if team_kz else None)
    eigene_notizen = notiz_texte(audit_id) if (mein and mein == ich_kz) or not eigener else {}
    if mein and mein != ich_kz:   # Exemplar eines Co-Auditors: seine Notizen im Wortlaut (Reiter „Co-Auditoren-Notizen“)
        from . import coauditoren
        eigene_notizen = coauditoren.texte(audit_id, eigener)
    if ohne_notizen:
        eigene_notizen = {}
    noetig, _ = stufe1_noetig(sd)
    c = config.load()
    kat = {t["thema"]: t for t in themen(c)}
    spalten = spalten_auswahl(audit_id, sd)
    from . import audits, notizvorlagen
    stelle = audits.stelle_von(audit_id)
    out = []
    for stufe1 in ([True, False] if noetig else [False]):
        st_tage = [t for t in ts if bool(t.get("stufe1")) == stufe1 or (not noetig and t.get("stufe1"))]
        for n, t in enumerate(st_tage, 1):
            x = wordsync.parse_date(str(t.get("datum") or ""))
            dat = x.strftime("%d.%m.%Y") if x else ""
            for i, (z, (von, bis)) in enumerate(zip(t.get("zeilen") or [], zeiten(t)), 1):
                kz = _session_kuerzel(z, team_kz)
                if not kz:
                    continue  # Pause u. Ä. ohne Auditor
                sid = (f"S1-{n}.{i}" if stufe1 and noetig else f"{n}.{i}")
                if mein and mein not in kz:
                    hinweis = "Siehe Notizen " + ", ".join(kz)
                    out.append([sid, hinweis, hinweis])
                    continue
                ort = ", ".join(x.strip() for x in str(z.get("ort") or "").splitlines() if x.strip())   # Anschrift einzeilig
                if z.get("remote"):
                    ort = f"{ort} (remote)" if ort else "remote"
                teile = [str(z.get("prozess") or "").strip()]
                kopf = " ".join(v for v in [dat, _zeit(von, bis)] if v)
                besch = (kopf + ": " if kopf else "") + " – ".join(v for v in teile + [ort] if v)
                besch += f" ({', '.join(kz)})"
                if str(z.get("partner") or "").strip():
                    besch += f"; Gesprächspartner: {str(z['partner']).strip()}"
                vorlage = notizvorlagen.art(str(z.get("prozess") or ""))
                if vorlage:   # Eröffnungs-/Abschlussgespräch: feste Textvorlage (ISO/IEC 17021-1), in jedem Exemplar
                    besch += "\n\n" + notizvorlagen.text(vorlage, sd, stelle)
                if eigene_notizen and z.get("uid") in eigene_notizen:
                    besch += "\n\n" + eigene_notizen[z["uid"]]
                if stelle == "DQS":
                    norm = dqs_regelwerke(z, kat, spalten)
                else:
                    norm = str(z.get("norm") or "").strip() or norm_text(kat.get(str(z.get("prozess") or "").strip()), sd, spalten,
                                                                          z.get("norm_sp") if isinstance(z.get("norm_sp"), dict) else None)
                out.append([sid, besch, norm])
    return out or None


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
    se = finde_sessions(wd)
    if se:
        kandidaten.append(("_tab:Audit-Sessions", lies_sessions(*se), session_zeilen(audit_id, rel_path),
                           lambda rows, se=se: schreibe_sessions(se[0], se[1], rows, se[2], screenshot_bilder(audit_id), wd.doc.part)))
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
