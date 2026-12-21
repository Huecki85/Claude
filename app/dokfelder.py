"""Alle ausfüllbaren Felder eines Word-Dokuments – für den Dokument-Reiter in der App.

Für jedes Formularfeld (Text, Auswahl, Kontrollkästchen) und jedes Inhaltssteuerelement mit Tag
wird ermittelt: Beschriftung (Text davor bzw. Tabellenzelle links/oben), Abschnitt, Typ, Optionen,
aktueller Wert im Dokument und Herkunft des Werts in der App.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import config, wordsync
from . import dqs, zusatzaufwand

W = wordsync.W
_cache: dict = {}


def _plain(el, stop=None) -> str:
    """Text eines Elements ohne Feldbefehle und Feldergebnisse (bis zum Element 'stop')."""
    out = []
    depth = 0
    in_result: list[bool] = []
    for e in el.iter():
        if stop is not None and e is stop:
            break
        tag = e.tag
        if tag == W("w:fldChar"):
            t = e.get(W("w:fldCharType"))
            if t == "begin":
                depth += 1
                in_result.append(False)
            elif t == "separate" and in_result:
                in_result[-1] = True
            elif t == "end" and in_result:
                in_result.pop()
                depth -= 1
            continue
        if depth:
            continue
        if tag == W("w:t") and e.text:
            out.append(e.text)
        elif tag in (W("w:tab"), W("w:br")):
            out.append(" ")
        elif tag == W("w:sdt") and stop is not None:
            pass
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _ancestor(el, tag):
    for a in el.iterancestors():
        if a.tag == W(tag):
            return a
    return None


def _clean(s: str) -> str:
    s = s.strip().strip(":").strip()
    s = re.sub(r"\s*[:–-]\s*$", "", s)
    return s[:120]


def _after(p, end_el) -> str:
    """Text direkt hinter einem Feld bis zum nächsten Feld (Beschriftung von Kontrollkästchen)."""
    out = []
    started = False
    for e in p.iter():
        if e is end_el:
            started = True
            continue
        if not started:
            continue
        if e.tag == W("w:fldChar") and e.get(W("w:fldCharType")) == "begin":
            break
        if e.tag == W("w:t") and e.text:
            out.append(e.text)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def _sinnvoll(s: str) -> bool:
    return bool(re.search(r"[A-Za-zÄÖÜäöüß]{2,}", s or ""))


def _label_for(anchor, name: str, status: str | None, end=None, checkbox=False) -> str:
    p = _ancestor(anchor, "w:p")
    if p is not None:
        if checkbox and end is not None:
            after = _clean(_after(p, end))
            if re.search(r"[A-Za-zÄÖÜäöüß]", after):
                return after
        before = _plain(p, stop=anchor)
        # nur das letzte Stück vor dem Feld (bei mehreren Feldern in einem Absatz)
        before = _clean(re.split(r"\s{2,}|\t", before)[-1] if before else "")
        if _sinnvoll(before):
            return before
    tc = _ancestor(anchor, "w:tc")
    if tc is not None:
        prev = tc.getprevious()
        while prev is not None:
            if prev.tag == W("w:tc"):
                t = _clean(_plain(prev))
                if _sinnvoll(t):
                    return t
            prev = prev.getprevious()
        # Spaltenkopf (erste Zeile der Tabelle)
        tr = tc.getparent()
        tbl = _ancestor(tc, "w:tbl")
        if tbl is not None and tr is not None:
            col = [c for c in tr if c.tag == W("w:tc")].index(tc)
            for r in tbl.findall(W("w:tr")):
                if r is tr:
                    break
                cells = [c for c in r if c.tag == W("w:tc")]
                if len(cells) > col:
                    t = _clean(_plain(cells[col]))
                    if _sinnvoll(t):
                        return t
    if status:
        return _clean(status)
    return name


def _zeilenkopf(anchor) -> str:
    """Text der ersten Zelle der Tabellenzeile (Frage zu Ja/Nein-Kästchen)."""
    tc = _ancestor(anchor, "w:tc")
    if tc is None:
        return ""
    first = next((c for c in tc.getparent() if c.tag == W("w:tc")), None)
    if first is None or first is tc:
        return ""
    t = _clean(_plain(first))
    return t if _sinnvoll(t) else ""


def _section_for(anchor, body) -> str:
    """Abschnitt: Titelzeile der Tabelle (eine durchgehende Zelle) oder letzte Überschrift davor."""
    tbl = _ancestor(anchor, "w:tbl")
    while tbl is not None:
        rows = tbl.findall(W("w:tr"))
        if rows:
            cells = [c for c in rows[0] if c.tag == W("w:tc")]
            t = _plain(rows[0])
            if len(cells) <= 2 and t and len(t) < 90:
                return t
        outer = _ancestor(tbl, "w:tbl")
        if outer is None:
            break
        tbl = outer
    # vorangehende Überschrift im Hauptteil
    top = anchor
    while top.getparent() is not None and top.getparent() is not body:
        top = top.getparent()
    prev = top.getprevious()
    hops = 0
    while prev is not None and hops < 60:
        if prev.tag == W("w:p"):
            st = prev.find(W("w:pPr") + "/" + W("w:pStyle"))
            if st is not None and re.match(r"(berschrift|heading|Titel)", st.get(W("w:val")) or "", re.I):
                t = _plain(prev)
                if t:
                    return t[:90]
        elif prev.tag == W("w:tbl"):
            rows = prev.findall(W("w:tr"))
            if rows and len([c for c in rows[0] if c.tag == W("w:tc")]) <= 2:
                t = _plain(rows[0])
                if t and len(t) < 90:
                    return t
        prev = prev.getprevious()
        hops += 1
    return "Allgemein"


def felder(path: Path) -> list[dict]:
    """Liste aller ausfüllbaren Felder (gecacht je Datei und Änderungszeit)."""
    st = path.stat()
    muster = [str(m) for m in (config.load().get("fremde_abschnitte") or []) if str(m).strip()]
    key = (str(path), st.st_mtime, st.st_size, tuple(muster))
    if key in _cache:
        return _cache[key]
    wd = wordsync.WordDoc(path)
    body = wd.doc.element.body
    alle = list(body.iter())   # Verweise halten: id() bleibt nur so eindeutig
    order = {id(e): i for i, e in enumerate(alle)}
    # Abschnitte für andere (z. B. Veto-Prüfer): ab der ersten passenden Zeile keine Felder mehr
    grenze = None
    if muster:
        for p in body.iter(W("w:p")):
            t = "".join(x.text or "" for x in p.iter(W("w:t"))).strip()
            if t and any(re.search(m, t) for m in muster):
                grenze = order.get(id(p))
                break
    out: dict[str, dict] = {}
    for name, ffs in wd.formfields.items():
        ff = ffs[0]
        status = None
        if ff.ffdata is not None:
            for t in ("w:statusText", "w:helpText"):
                e = ff.ffdata.find(W(t))
                if e is not None and e.get(W("w:val")):
                    status = e.get(W("w:val"))
                    break
        pos = order.get(id(ff.begin_run))
        if pos is None:
            continue  # Kopf-/Fußzeile
        if grenze is not None and pos > grenze:
            continue  # Feld des Veto-Prüfers o. Ä.
        kind = ff.kind
        d = {"name": name, "pos": pos, "anzahl": len(ffs)}
        if kind == "checkbox":
            d["typ"] = "checkbox"
        elif kind == "dropdown":
            d["typ"] = "auswahl"
            d["optionen"] = ff.entries()
        else:
            ttype, fmt, maxlen = ff.text_type()
            d["typ"] = "datum" if ttype == "date" else "zahl" if ttype == "number" else "text"
            if fmt:
                d["format"] = fmt
            if maxlen:
                d["maxlaenge"] = maxlen
        d["label"] = _label_for(ff.begin_run, name, status, ff.end_run, kind == "checkbox")
        if kind == "checkbox" and len(d["label"]) <= 25:
            ctx = _zeilenkopf(ff.begin_run) or _label_for(ff.begin_run, name, None)
            if ctx and ctx != d["label"] and ctx != name:
                d["label"] = f"{ctx}: {d['label']}"
        d["abschnitt"] = _section_for(ff.begin_run, body)
        za = zusatzaufwand.beschriftung(name) or dqs.beschriftung(name)
        if za:
            d["label"], d["abschnitt"] = za
            status = None
        if status and status != d["label"]:
            d["hilfe"] = status
        out[name] = d
    for name, sdts in wd.sdts.items():
        if name in out:
            continue
        pos = order.get(id(sdts[0]))
        if pos is None or (grenze is not None and pos > grenze):
            continue
        cb = wordsync._sdt_checkbox(sdts[0])
        d = {"name": name, "pos": pos, "anzahl": len(sdts), "typ": "checkbox" if cb is not None else "text",
             "label": _label_for(sdts[0], name, None), "abschnitt": _section_for(sdts[0], body)}
        bs = dqs.beschriftung(name)
        if bs:
            d["label"], d["abschnitt"] = bs
        out[name] = d
    res = sorted(out.values(), key=lambda x: x["pos"])
    res = dqs.sortieren(res)
    if len(_cache) > 200:
        _cache.clear()
    _cache[key] = res
    return res


# ------------------------------------------------------------------ Sicht für die App

from . import standorte as standorte_mod  # noqa: E402


def _standort_attr(name: str):
    from . import config
    m = standorte_mod.SUFFIX.match(name)
    base = m.group(1) if m else name
    return standorte_mod.zeilen_cfg(config.load())["felder"].get(base)

STD_MUSTER = [
    re.compile(r"^(?:Standard|Stand|Auditart|Migration|ZA|ZNR|Gueltig|RelevDat|Ausschluss|VerAuditor|EMailVerAuditor|"
               r"nStandorte|nMitarbeiter|EAC|Geltungsbereich|cbx_Anlage|refStandard|refRevision|Audit|NCBezug|nNCA|"
               r"nNCBPrev|nNCB|finRsltok|finRsltopn|fiRsltNok|finRcmd[A-Za-z]+|SumVNTage|SumTage)([1-4])$"),
    re.compile(r"^DauerStd([1-4])Stufe1$"),
    re.compile(r"^(?:clause|result)_\d+_([1-4])$"),
]


def std_index(name: str) -> int | None:
    for m in STD_MUSTER:
        hit = m.match(name)
        if hit:
            return int(hit.group(1))
    return None


def ist_leer(typ: str, v) -> bool | None:
    if typ == "checkbox":
        return None  # Kontrollkästchen zählen nicht zum Füllstand
    s = "" if v is None else str(v).replace("\u2002", " ").strip()
    if not s:
        return True
    if typ == "auswahl" and (re.fullmatch(r"[-–—.\s]*", s) or re.search(r"bitte|ausw[äa]hlen|select", s, re.I)):
        return True
    return False


def _klassen(audit_id: str, path: Path, rel_path: str, werte: dict):
    from . import audits, bericht
    a = audits.get_audit(audit_id)
    fmap = audits.fields()
    c = audits.cfg()
    derived = {**c.get("abgeleitete_felder", {}), **audits.team_ableitung(a["stammdaten"])}
    og = {}
    for k, f in fmap.items():
        if f.get("typ") == "optionsgruppe":
            for opt, cb in f.get("checkboxen", {}).items():
                og[cb] = (k, opt)
    _, extra = bericht.extra_felder(audit_id, a["stammdaten"], rel_path)
    from . import db
    r = db.conn().execute("SELECT standard FROM documents WHERE audit_id=? AND rel_path=?", (audit_id, rel_path)).fetchone()
    si = audits.standard_nummer(a["stammdaten"], r["standard"]) if r and r["standard"] else None
    if si:  # Dokument je Standard (z. B. Freigabeprotokoll): Felder ohne Nummer gehören zu diesem Standard
        for b in audits.je_standard_basen(set(fmap) | set(extra)):
            if b in fmap or b in werte:
                continue
            if f"{b}{si}" in extra:
                extra[b] = extra[f"{b}{si}"]
            else:
                derived[b] = f"{b}{si}"
    return a, fmap, derived, og, extra


def quelle(name, werte, fmap, og, extra, derived) -> str:
    if name in werte:
        return "dokument"
    if name in fmap and fmap[name].get("typ") != "optionsgruppe":
        return "stammdaten"
    if name in og:
        return "stammdaten"
    if name in extra:
        return extra[name].get("herkunft", "feststellungen")
    if name in derived:
        return "abgeleitet"
    return "dokument"


def ansicht(audit_id: str, doc_id: int) -> dict:
    """Alle Felder eines Dokuments mit aktuellem Wert, Herkunft und Füllstand."""
    from . import audits, db
    r = db.conn().execute("SELECT * FROM documents WHERE id=? AND audit_id=?", (doc_id, audit_id)).fetchone()
    if not r:
        raise audits.Fehler("Dokument nicht gefunden.", 404)
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    path = folder / r["rel_path"]
    if not path.exists() or path.suffix.lower() not in wordsync.EDITABLE_SUFFIXES:
        raise audits.Fehler("Dieses Dokument kann nicht angezeigt werden (fehlt oder kein .docx).", 400)
    werte = db.pj(r["werte"], {})
    a, fmap, derived, og, extra = _klassen(audit_id, path, r["rel_path"], werte)
    fl = felder(path)
    wd = wordsync.WordDoc(path)
    defs = {}
    for f in fl:
        n = f["name"]
        base = fmap.get(n) or fmap.get(derived.get(n, ""))
        if base and base.get("typ") != "optionsgruppe" and f["typ"] != "checkbox":
            defs[n] = base
        else:
            defs[n] = {"typ": f["typ"]}
    vals = wordsync.read_values(wd, defs, {})
    sd = a["stammdaten"]
    stds = {i: sd.get(f"Standard{i}") for i in range(1, 5)
            if sd.get(f"Standard{i}") and sd.get(f"Standard{i}") != "---"}
    pend = {p["field"]: p for p in audits.list_pending(audit_id) if p["document_id"] == doc_id}
    doc_na = set(db.pj(r["na"], [])) if "na" in r.keys() else set()
    sd_na = set(a.get("na") or [])
    c = config.load()
    pflicht = set(c.get("pflichtfelder") or [])
    auto_alle = any(re.search(m, r["rel_path"], re.I) for m in (c.get("auto_na_dokumente") or []))
    out = []
    gef = ges = 0
    for f in fl:
        n = f["name"]
        q = quelle(n, werte, fmap, og, extra, derived)
        idx = std_index(n)
        relevant = idx is None or idx == 1 or idx in stds
        d = {k: f[k] for k in ("name", "label", "abschnitt", "typ") if k in f}
        if f.get("optionen"):
            d["optionen"] = f["optionen"]
        if q == "stammdaten" and n in fmap:
            d["label"] = fmap[n].get("label", d["label"])
            d["stammfeld"] = n
            if f["typ"] != "checkbox" and fmap[n].get("typ") in ("auswahl", "datum", "zahl", "text", "textarea"):
                d["typ"] = fmap[n]["typ"]
                if fmap[n].get("optionen") and fmap[n]["typ"] == "auswahl":
                    d["optionen"] = fmap[n]["optionen"]
        elif q == "stammdaten" and n in og:
            d["stammfeld"] = og[n][0]
        elif q == "abgeleitet":
            if derived[n] in fmap:
                d["stammfeld"] = derived[n]
            if re.fullmatch(r"Auditteam\d+", n):  # Name unter der Unterschriftslinie
                d["label"] = ("Name: " + fmap[derived[n]].get("label", n)) if derived[n] in fmap \
                    else f"Name: Unterschrift {n[9:]} (nicht besetzt)"
        if n == "Datum" and any(x["name"] == "Auditteam1" for x in fl):
            d["label"] = "Datum Unterschrift – " + fmap.get("Auditleiter", {}).get("label", "Auditteamleiter")
        m_dat = re.fullmatch(r"DatumAuditteam(\d+)", n)
        if m_dat:
            src = derived.get(f"Auditteam{m_dat.group(1)}")
            d["label"] = "Datum Unterschrift – " + (fmap[src].get("label", src) if src in fmap
                                                    else f"Unterschrift {m_dat.group(1)} (nicht besetzt)")
            d["typ"] = "datum"
        if idx and stds.get(idx) and stds[idx] not in d["label"]:
            d["label"] = f"{d['label']} – {stds[idx]}"
        v = vals.get(n, {}).get("wert", "")
        d["wert"] = v
        d["quelle"] = q
        d["relevant"] = relevant
        d["nur_lesen"] = q == "feststellungen" or bool(fmap.get(n, {}).get("nur_lesen")) \
            or (q == "standorte" and _standort_attr(n) in (None, "anzeige"))
        if q == "standorte":
            d["hilfe"] = "Aus der Standortliste im Stammdatenblatt" + (
                "" if d["nur_lesen"] else " – eine Änderung hier ändert dort den Standort")
        if n in pend:
            d["pruefung"] = True
        leer = ist_leer(d["typ"], v)
        na = n in doc_na or (d.get("stammfeld") in sd_na and q in ("stammdaten", "abgeleitet"))
        if not na and leer and q == "feststellungen" and re.match(r"(clause|result)_\d+_\d$", n):
            na = True  # Ergebnistabelle: Zeilen, die der Standard nicht braucht, gelten als n.A. (Ben)
            d["auto_na"] = True
        m_team = re.fullmatch(r"(?:Datum)?Auditteam(\d+)", n)
        if not na and leer and m_team and derived.get(f"Auditteam{m_team.group(1)}") == audits.TEAM_FREI:
            na = True  # Unabhängigkeitsbestätigung: nicht besetzte Unterschriftsplätze gelten als n.A. (Ben, 14.12.)
            d["auto_na"] = True
        if not na and leer and auto_alle and not (d.get("stammfeld") in pflicht and q in ("stammdaten", "abgeleitet")):
            na = True  # Auditplan: alles, was das Stammdatenblatt nicht gefüllt hat, gilt als n.A. (Ben, 14.12.);
            d["auto_na"] = True  # Pflichtfelder bleiben offen, Eingaben haben Vorrang (Feld ist dann nicht leer)
        if na and leer is not None:
            d["na"] = True
            leer = False  # n.A.: leer, gilt aber als bearbeitet
            if str(d.get("wert") or "").strip() == audits.NA_TEXT:
                d["wert"] = ""   # in Word steht „n.A.“ (Ben, 17.12.2026), in der App die Kennzeichnung
        d["leer"] = leer
        if f.get("hilfe"):
            d["hilfe"] = f["hilfe"]
        if relevant and leer is not None:
            ges += 1
            gef += 0 if leer else 1
        out.append(d)
    n_weitere = len(standorte_mod.weitere(sd))
    for n, tc in standorte_mod.karten_zellen(wd):   # Karteikarten der Zertifikatsbestellung (zählen nicht zum Füllstand)
        k, attr = standorte_mod.KARTE_FELD.match(n).groups()
        k = int(k)
        frei = k <= n_weitere or (k == n_weitere + 1 and attr in standorte_mod.KARTE_ADR)
        out.append({"name": n, "label": f"Standort-Karte {k} – {standorte_mod.KARTE_LABEL.get(attr, attr)}",
                    "abschnitt": "Standorte (Karteikarten)", "typ": "text", "wert": standorte_mod._txt(tc), "quelle": "standorte",
                    "relevant": True, "leer": None, "nur_lesen": not frei, "karte": True,
                    "hilfe": "Wird in die Standortliste im Stammdatenblatt übernommen" if frei
                    else "Bitte zuerst Firmierung und Anschrift auf der Karte davor eintragen"})
    from . import imp_inhalt   # Zielkonflikte aus dem Dokumentenimport am Feld zeigen (Ben, 17.12.2026)
    ik = imp_inhalt.konflikte_zuordnen(audit_id, doc_id, out)
    from . import veto   # Punkte aus dem Veto-Prozess am Feld bzw. Absatz zeigen (Ben, 20.12.2026)
    vp = veto.fuer_dokument(audit_id, doc_id, out)
    from . import veto_lehren   # Hinweise aus früheren Veto-Prüfungen (Ben, 21.12.2026)
    vl = veto_lehren.fuer_dokument(r["rel_path"])
    return {"id": doc_id, "datei": r["rel_path"], "felder": out, "gefuellt": gef, "gesamt": ges,
            "status": r["sync_status"], "meldung": r["sync_message"], "importkonflikte": ik, "veto": vp, "veto_lehren": vl}


_fs_cache: dict = {}


def fuellstaende(audit_id: str, mit_nk_vorlage: bool = False) -> list[dict]:
    """Füllstand je Dokument für die Reiterleiste (gecacht nach Dateistand und Standards)."""
    from . import audits, db
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder:
        return []
    sd = a["stammdaten"]
    stdkey = tuple(sd.get(f"Standard{i}") for i in range(1, 5))
    out = []
    import hashlib
    import json
    from . import bericht
    # Füllstand hängt nicht nur von der Datei ab: auch Stammdaten, n.A.-Markierungen, dokumentbezogene Werte,
    # Feststellungen/Planung und Programmstand fließen ein
    basis = hashlib.md5(json.dumps([sd, a.get("na"), bericht.items_hash(audit_id), audits.SYNC_VERSION, stdkey],
                                   ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()
    for r in db.conn().execute("SELECT id, rel_path, managed, werte, na, origin FROM documents WHERE audit_id=? ORDER BY rel_path",
                               (audit_id,)).fetchall():
        if not mit_nk_vorlage and r["origin"] != "nk-formular" and audits.ist_nk_vorlage(r["rel_path"]):
            continue  # leeres NK-Formular nicht als Reiter – nur die NC-Exemplare (Ben)
        p = folder / r["rel_path"]
        if not r["managed"] or p.suffix.lower() not in wordsync.EDITABLE_SUFFIXES or not p.exists():
            continue
        st = p.stat()
        key = (audit_id, r["id"], st.st_mtime_ns, st.st_size, basis, r["werte"], r["na"])
        if key not in _fs_cache:
            try:
                v = ansicht(audit_id, r["id"])
                _fs_cache[key] = (v["gefuellt"], v["gesamt"])
            except Exception:
                _fs_cache[key] = (0, 0)
        g, t = _fs_cache[key]
        out.append({"id": r["id"], "datei": r["rel_path"], "gefuellt": g, "gesamt": t})
    return out


def speichern(audit_id: str, doc_id: int, neu: dict, na: dict | None = None) -> dict:
    """Werte aus dem Dokument-Reiter übernehmen: Stammdaten-Felder gelten für alle Dokumente,
    alle anderen nur für dieses Dokument. Danach wird synchronisiert (mit Sicherung)."""
    from . import audits, db
    r = db.conn().execute("SELECT * FROM documents WHERE id=? AND audit_id=?", (doc_id, audit_id)).fetchone()
    if not r:
        raise audits.Fehler("Dokument nicht gefunden.", 404)
    a = audits.get_audit(audit_id)
    path = audits.audit_folder(a) / r["rel_path"]
    werte = db.pj(r["werte"], {})
    a, fmap, derived, og, extra = _klassen(audit_id, path, r["rel_path"], werte)
    sd_neu = {}
    sd_na = {}
    doc_na = set(db.pj(r["na"], [])) if "na" in r.keys() else set()
    neu = dict(neu)
    for n, an in (na or {}).items():
        q = quelle(n, {k: x for k, x in werte.items() if k != n}, fmap, og, extra, derived)
        if q in ("feststellungen", "standorte"):
            raise audits.Fehler("Dieses Feld wird automatisch gefüllt und kann nicht auf n.A. gesetzt werden.")
        if n in og and n not in fmap:
            raise audits.Fehler("Kontrollkästchen können nicht auf n.A. gesetzt werden.")
        if q == "stammdaten":
            sd_na[n] = bool(an)  # Stammdatenfeld: n.A. gilt für alle Dokumente
            continue
        if an:
            doc_na.add(n)
            neu[n] = ""
        else:
            doc_na.discard(n)
            if q == "abgeleitet" and werte.get(n) in ("", None):
                werte.pop(n, None)  # wieder den vorausgefüllten Wert verwenden
    for n, v in list(neu.items()):
        if v not in ("", None, False) and n in doc_na:
            doc_na.discard(n)  # Wert eingetragen -> nicht mehr n.A.
    for n, v in neu.items():
        mk = standorte_mod.KARTE_FELD.match(n)
        if mk:   # Karteikarte der Zertifikatsbestellung → Standortliste (Ben, 14.12.2026)
            basis = {**a["stammdaten"], **({"Standorte": sd_neu["Standorte"]} if "Standorte" in sd_neu else {})}
            _std = r["standard"] if "standard" in r.keys() else None
            _si = audits.standard_nummer(a["stammdaten"], _std) if _std else None
            try:
                sd_neu["Standorte"] = standorte_mod.karte_setzen(basis, int(mk.group(1)), mk.group(2), v, _si)
            except ValueError as e:
                raise audits.Fehler(str(e))
            continue
        q = quelle(n, werte, fmap, og, extra, derived)
        if q == "feststellungen":
            raise audits.Fehler("Dieses Feld wird aus den Feststellungen berechnet – bitte dort ändern.")
        if q == "standorte":
            attr = _standort_attr(n)
            m = standorte_mod.SUFFIX.match(n)
            k = int(m.group(2)) if m else 1
            liste = standorte_mod.liste(a["stammdaten"])
            if attr in (None, "anzeige") or k > len(liste):
                raise audits.Fehler("Name und Anschrift eines Standorts bitte im Stammdatenblatt unter „Standorte“ ändern.")
            liste[k - 1][attr] = v if not isinstance(v, bool) else ("x" if v else "")
            sd_neu["Standorte"] = liste
            continue
        if q == "stammdaten" and n in og:
            key, opt = og[n]
            if v:
                sd_neu[key] = opt
            elif a["stammdaten"].get(key) == opt:
                sd_neu[key] = ""
        elif q == "stammdaten":
            if fmap[n].get("nur_lesen"):
                raise audits.Fehler(f"{fmap[n].get('label', n)} wird automatisch gesetzt.")
            sd_neu[n] = v
        else:
            werte[n] = v
    with db.tx() as con:
        con.execute("UPDATE documents SET werte=?, na=?, file_mtime=NULL WHERE id=? AND audit_id=?",
                    (db.j(werte), db.j(sorted(doc_na)), doc_id, audit_id))
        if set(neu) - set(sd_neu):
            db.log(con, audit_id, "Dokumentfeld geändert", f"{r['rel_path']}: " + ", ".join(sorted(set(neu) - set(sd_neu) - set(og))))
    res = {}
    if sd_neu or sd_na:
        upd = audits.update_stammdaten(audit_id, sd_neu, na=sd_na)
        sync = audits.sync_all(audit_id)
        if upd.get("geaendert"):
            res["auswirkung"] = audits.betroffene_dokumente(audit_id, upd["geaendert"], sync)
    else:
        res["sync"] = audits.sync_document(audit_id, doc_id)
    audits.write_snapshot(audit_id)
    res["ansicht"] = ansicht(audit_id, doc_id)
    return res
