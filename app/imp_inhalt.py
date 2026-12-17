"""Dokumentenimport – Inhalte hochgeladener Auditdokumente in die Auditdoku übernehmen (Ben, 17.12.2026).

Regel: Stammdaten kommen bei TNC ausschließlich aus Beauftragung, Kalkulation und Kundeninfo. Bei allen anderen
Dokumenten sind die erzeugten Dokumente im Auditordner maßgeblich – ihr Kopf (Stammdaten) kommt aus den Vorlagen.
Aus einem hochgeladenen Dokument werden nur die Inhaltsfelder (alles, was nicht aus Stammdaten, Standortliste,
Feststellungen oder Ableitungen entsteht) in das passende Dokument der Auditdoku übernommen:
- im Auditdokument leer → wird übernommen,
- im Auditdokument anders → Konflikt, Ben entscheidet („Upload“ oder „Auditdoku bleibt“).
Nichts wird still überschrieben; geschrieben wird über dokfelder.speichern (mit Sicherung und Abgleich).
"""
from __future__ import annotations

import difflib
import re
import tempfile
from pathlib import Path

from . import audits, db, wordsync

# Familien, die Stammdaten liefern dürfen (TNC)
STAMMQUELLEN = {"tnc_beauftragung", "tnc_kundeninfo", "tnc_kalkulation"}
FORMNR = re.compile(r"\bA(?:00|50|500)(?:-01)?F_?\d{3}\b", re.I)


def _formnr(text: str) -> set[str]:
    return {re.sub(r"[-_]", "", x).upper() for x in FORMNR.findall(text or "")}


def ziel_dokument(audit_id: str, fam_name: str, name: str, text: str) -> tuple[dict | None, str]:
    """Passendes erzeugtes Dokument im Auditordner (Zeile aus documents) und ggf. ein Hinweis."""
    rows = [dict(r) for r in db.conn().execute(
        "SELECT id, rel_path, standard FROM documents WHERE audit_id=?", (audit_id,)).fetchall()]
    rows = [r for r in rows if Path(r["rel_path"]).suffix.lower() in wordsync.EDITABLE_SUFFIXES]
    if not rows:
        return None, "Im Auditordner gibt es noch kein bearbeitbares Dokument (Audit noch nicht angelegt?)."
    nrs = _formnr(name) or _formnr(text[:4000]) or _formnr(fam_name)
    kand = [r for r in rows if _formnr(Path(r["rel_path"]).name) & nrs] if nrs else []
    if not kand:
        return None, "Kein passendes Dokument im Auditordner gefunden."
    if len(kand) > 1:   # z. B. Freigabeprotokoll je Standard: Standard im Text, sonst Dateiname
        std = [r for r in kand if r.get("standard") and re.search(re.escape(str(r["standard"])), text[:6000] + " " + name, re.I)]
        if len(std) == 1:
            kand = std
        else:
            kand.sort(key=lambda r: -difflib.SequenceMatcher(None, Path(r["rel_path"]).stem.lower(), Path(name).stem.lower()).ratio())
    return kand[0], ""


def _gleich(a, b) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    return re.sub(r"\s+", " ", str(a or "")).strip() == re.sub(r"\s+", " ", str(b or "")).strip()


def _leer(v) -> bool:
    return v in (None, "", False) or (isinstance(v, str) and not v.strip())


def inhalt_lesen(audit_id: str, fam_name: str, name: str, roh: bytes, fmt: str, text: str) -> dict | None:
    """Inhaltsfelder eines hochgeladenen Word-Dokuments gegen das passende Dokument der Auditdoku."""
    from . import dokfelder
    if fmt not in ("docx", "docm"):
        return None
    ziel, hinweis = ziel_dokument(audit_id, fam_name, name, text)
    if not ziel:
        return {"hinweis": hinweis, "felder": []}
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / ("upload" + (".docm" if fmt == "docm" else ".docx"))
        p.write_bytes(roh)
        try:
            fl = dokfelder.felder(p)
            wd = wordsync.WordDoc(p)
            vals = wordsync.read_values(wd, {f["name"]: {"typ": f["typ"]} for f in fl}, {})
        except Exception as e:   # z. B. kein Formular
            return {"doc_id": ziel["id"], "datei": ziel["rel_path"], "felder": [],
                    "hinweis": f"Felder konnten nicht gelesen werden ({e.__class__.__name__})."}
    try:
        an = dokfelder.ansicht(audit_id, ziel["id"])
    except audits.Fehler as e:
        return {"doc_id": ziel["id"], "datei": ziel["rel_path"], "felder": [], "hinweis": str(e)}
    out = []
    for f in an["felder"]:
        n = f["name"]
        if f.get("karte") or f.get("nur_lesen") or f.get("quelle") != "dokument" or n not in vals:
            continue
        neu = vals[n].get("wert")
        if _leer(neu) or dokfelder.ist_leer(f.get("typ", "text"), neu) or _gleich(neu, f.get("wert")):
            continue   # leer oder Platzhalter („--- Bitte auswählen ---“) im Upload, oder schon gleich
        ziel_leer = _leer(f.get("wert")) or bool(dokfelder.ist_leer(f.get("typ", "text"), f.get("wert")))
        out.append({"name": n, "label": f.get("label") or n, "abschnitt": f.get("abschnitt", ""), "typ": f.get("typ", "text"),
                    "wert": neu, "aktuell": "" if ziel_leer else f.get("wert"), "status": "neu" if ziel_leer else "konflikt"})
    # Tabellen und Freitext (Ben, 17.12.2026)
    try:
        zpfad = audits.audit_folder(audits.get_audit(audit_id)) / ziel["rel_path"]
        if zpfad.exists():
            with tempfile.TemporaryDirectory() as td:
                p = Path(td) / "upload.docx"
                p.write_bytes(roh)
                out += struktur_lesen(p, zpfad)
    except Exception as e:
        return {"doc_id": ziel["id"], "datei": ziel["rel_path"], "felder": out,
                "hinweis": f"Tabellen und Text konnten nicht verglichen werden ({e.__class__.__name__})."}
    return {"doc_id": ziel["id"], "datei": ziel["rel_path"], "felder": out,
            "hinweis": "" if out else "Keine zusätzlichen Inhalte – das Auditdokument enthält schon alles."}


def schluessel(sha: str, feld: str) -> str:
    return f"{sha[:20]}:{feld}"


def uebernehmen(audit_id: str, dateien: list[dict], wahl: dict) -> tuple[list[str], list[str]]:
    """Neue Inhalte und die als „Upload“ entschiedenen Konflikte in die Auditdokumente schreiben.
    Rückgabe: (geschriebene Angaben „Datei: Feld“, offene Konflikte)."""
    from . import dokfelder, dokimport
    je_dok: dict = {}
    struktur: list = []
    offen = []
    for d in dateien:
        ih = d.get("inhalt") or {}
        if not ih.get("doc_id"):
            continue
        keys = set()
        for f in ih.get("felder") or []:
            k = schluessel(d["sha"], f["name"])
            if f["status"] == "neu" or wahl.get(k) == "upload":
                if f.get("art"):
                    keys.add(f["name"])
                else:
                    je_dok.setdefault((ih["doc_id"], ih["datei"]), {})[f["name"]] = f["wert"]
            elif f["status"] == "konflikt" and wahl.get(k) != "auditdoku":
                offen.append(f"{ih['datei']}: {f['label']}")
        if keys and d.get("kopie"):
            struktur.append((ih["doc_id"], ih["datei"], dokimport._ordner(audit_id) / d["kopie"], keys))
    geschrieben = []
    for (doc_id, datei), werte in je_dok.items():
        dokfelder.speichern(audit_id, doc_id, werte)
        geschrieben += [f"{datei}: {n}" for n in werte]
    if struktur:
        a = audits.get_audit(audit_id)
        folder = audits.audit_folder(a)
        for doc_id, datei, up, keys in struktur:
            ziel = folder / datei
            if not ziel.exists() or not up.exists():
                continue
            if wordsync.lock_file(ziel):
                raise audits.Fehler(f"„{datei}“ ist in Word geöffnet. Bitte schließen und noch einmal übernehmen – "
                                    "Tabellen und Text werden nur bei geschlossenem Dokument eingetragen.", 409)
            with audits.audit_lock(audit_id):
                g, fehlt = struktur_schreiben(up, ziel, keys, lambda: wordsync.backup_file(
                    ziel, folder / audits.MANAGED_DIR / "sicherungen", datei))
            if g:
                with db.tx() as con:
                    db.log(con, audit_id, "Inhalt aus Upload übernommen", f"{datei}: {len(g)} Tabellen-/Textstelle(n)")
                audits.sync_document(audit_id, doc_id, force=True)
            geschrieben += [f"{datei}: {x}" for x in g]
            if fehlt:
                offen += [f"{datei}: {len(fehlt)} Stelle(n) haben sich seit der Vorschau geändert"]
    return geschrieben, offen


# ------------------------------------------------------------------ Tabellen und Freitext (Ben, 17.12.2026)
# „Die Dokumente, die ich in das Drag-and-drop-Feld packe“: auch Tabelleninhalte und freier Text gehen in die Auditdoku.
# Abgeglichen wird der Hauptteil (nicht Kopf-/Fußzeilen). Zellen und Absätze mit Formularfeldern laufen über die Felder
# oben; Tabellen, die die App selbst schreibt (Feststellungen, Auditplan, Teilnehmer, Sessions, Karteikarten), bleiben
# außen vor – deren Inhalt kommt aus den Daten der App.

from docx.oxml.ns import qn  # noqa: E402
import copy  # noqa: E402
import hashlib  # noqa: E402

_P, _TBL, _TR, _TC, _R = qn("w:p"), qn("w:tbl"), qn("w:tr"), qn("w:tc"), qn("w:r")
_FELDTAGS = {qn("w:fldChar"), qn("w:instrText"), qn("w:fldSimple"), qn("w:sdt")}
_BILD = {qn("w:drawing"), qn("w:pict"), qn("w:object")}
SESSIONZEILE = re.compile(r"^\d{1,2}\.\d{1,2}\.\d{4},? \d{1,2}:\d{2}\s*[-–]\s*\d{1,2}:\d{2}")
PLATZHALTER = re.compile(r"^(klicken|tippen) sie hier|^hier (den )?text|^text eingeben|^\[[^\]]*\]$|^[.…_\-–\s]{3,}$|^x{2,}$", re.I)


def _txt(el) -> str:
    return wordsync._runs_text(el)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _hat_feld(el) -> bool:
    return any(n.tag in _FELDTAGS for n in el.iter())


def _hat_bild(el) -> bool:
    return any(n.tag in _BILD for n in el.iter())


def _leer_text(s: str) -> bool:
    s = _norm(s)
    return not s or bool(PLATZHALTER.search(s))


def _verwaltet(wd) -> list:
    """Tabellen, deren Inhalt die App aus ihren Daten schreibt."""
    from . import bericht, planung, standorte
    ids = []   # Elemente selbst halten (lxml-Proxys), Vergleich über „is“
    try:
        ids += [t for t, _ in bericht.finde_tabellen(wd).values()]
        ids += list(planung.finde_plaene(wd))
        for fn in (planung.finde_teilnehmer, planung.finde_sessions):
            r = fn(wd)
            if r:
                ids += [x for x in r if x is not None and getattr(x, "tag", None) == _TBL]
        ids += list(standorte.karten(wd))
    except Exception as e:   # Erkennung darf den Import nicht stoppen
        print(f"Import Inhalt: verwaltete Tabellen: {e.__class__.__name__}")
    # Session-Tabellen (Notizen, Pläne je Tag): Zeilen „TT.MM.JJJJ hh:mm - hh:mm“ kommen aus der Auditplanung
    for t in wd.doc.element.body.iter(_TBL):
        if not any(t is x for x in ids) and any(SESSIONZEILE.match(_norm(_txt(tc))) for tr in t.findall(_TR) for tc in tr.findall(_TC)):
            ids.append(t)
    return ids


def _bloecke(wd) -> tuple[list, list]:
    """(Absätze mit Text, freie Tabellen) des Hauptteils, nur oberste Ebene."""
    body = wd.doc.element.body
    verw = _verwaltet(wd)
    absaetze, tabellen = [], []
    for el in body:
        if el.tag == _P:
            if not _hat_feld(el):
                absaetze.append(el)
        elif el.tag == _TBL:
            if any(t is x for t in el.iter(_TBL) for x in verw):
                continue
            tabellen.append(el)
    return absaetze, tabellen


def _zeilen(tbl) -> list[list]:
    return [tr.findall(_TC) for tr in tbl.findall(_TR)]


def _signatur(tbl) -> str:
    z = _zeilen(tbl)
    return " | ".join(_norm(_txt(tc)) for tc in z[0]) if z else ""


def _key(*teile) -> str:
    return "S" + hashlib.sha1("\x1f".join(str(t) for t in teile).encode()).hexdigest()[:12]


def _kurz(s: str, n: int = 40) -> str:
    s = _norm(s)
    return s if len(s) <= n else s[:n - 1] + "…"


def _vergleich(up, ziel) -> list[dict]:
    """Abweichungen in Tabellen und Freitext. Jeder Eintrag: name (Schlüssel), art, label, wert, aktuell, status, op."""
    ua, ut = _bloecke(up)
    za, zt = _bloecke(ziel)
    out = []
    # Tabellen: über die Kopfzeile zuordnen (Reihenfolge bleibt)
    us, zs = [_signatur(t) for t in ut], [_signatur(t) for t in zt]
    paare = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, zs, us, autojunk=False).get_opcodes():
        if tag == "equal" or (tag == "replace" and i2 - i1 == j2 - j1):
            paare += [(a, b, tag) for a, b in zip(range(i1, i2), range(j1, j2))]
    for ti, ui, tag in paare:
        zz, uz = _zeilen(zt[ti]), _zeilen(ut[ui])
        if tag != "equal" and difflib.SequenceMatcher(None, zs[ti], us[ui]).ratio() < 0.6:
            continue
        name_t = _kurz(zs[ti]) or f"Tabelle {ti + 1}"
        for r in range(min(len(zz), len(uz))):
            if len(zz[r]) != len(uz[r]):
                continue
            for c, (tz, tu) in enumerate(zip(zz[r], uz[r])):
                if _hat_feld(tz) or _hat_feld(tu) or tz.find(".//" + _TBL) is not None or tu.find(".//" + _TBL) is not None:
                    continue
                u, z = _txt(tu).strip(), _txt(tz).strip()
                if _leer_text(u) or _norm(u) == _norm(z):
                    continue
                out.append({"name": _key("zelle", zs[ti], r, c, _norm(u)), "art": "zelle", "typ": "textarea",
                            "label": f"Tabelle „{name_t}“, Zeile {r + 1}, Spalte {c + 1}", "abschnitt": "Tabelle",
                            "wert": u, "aktuell": "" if _leer_text(z) else z, "status": "neu" if _leer_text(z) else "konflikt",
                            "op": {"tab": zs[ti], "tab_nr": ti, "zeile": r, "spalte": c}})
        # zusätzliche Zeilen im Upload anhängen (nur bei Zeilen ohne Formularfelder)
        if len(uz) > len(zz) and zz and not _hat_feld(zt[ti].findall(_TR)[-1]):
            for r in range(len(zz), len(uz)):
                werte = [_txt(tc).strip() for tc in uz[r]]
                if len(werte) != len(zz[-1]) or all(_leer_text(w) for w in werte):
                    continue
                out.append({"name": _key("zeile", zs[ti], r, *map(_norm, werte)), "art": "zeile", "typ": "textarea",
                            "label": f"Tabelle „{name_t}“, neue Zeile {r + 1}", "abschnitt": "Tabelle",
                            "wert": " | ".join(werte), "aktuell": "", "status": "neu",
                            "op": {"tab": zs[ti], "tab_nr": ti, "zellen": werte}})
    # Freitext: Absätze mit Text abgleichen
    zt_ = [p for p in za if _norm(_txt(p))]
    ut_ = [p for p in ua if _norm(_txt(p)) or _hat_bild(p)]
    zn, un = [_norm(_txt(p)) for p in zt_], [_norm(_txt(p)) for p in ut_]
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, zn, un, autojunk=False).get_opcodes():
        if tag in ("equal", "delete"):
            continue
        neu = [un[j] for j in range(j1, j2) if un[j] and not _leer_text(un[j])]
        bilder = sum(1 for j in range(j1, j2) if _hat_bild(ut_[j]))
        if not neu:
            continue
        anker = zn[i1 - 1] if i1 > 0 else ""
        alt = zn[i1:i2] if tag == "replace" else []
        leer = all(_leer_text(x) for x in alt)
        out.append({"name": _key("text", anker, *alt, *neu), "art": "text", "typ": "textarea",
                    "label": (f"Text nach „{_kurz(anker)}“" if anker else "Text am Anfang"), "abschnitt": "Freitext"
                    + (f" ({bilder} Bild(er) nicht übertragen)" if bilder else ""),
                    "wert": "\n".join(neu), "aktuell": "\n".join(x for x in alt if not _leer_text(x)),
                    "status": "neu" if leer else "konflikt",
                    "op": {"anker": anker, "alt": alt, "neu_idx": [j for j in range(j1, j2) if un[j] and not _leer_text(un[j])]}})
    return out


def struktur_lesen(up_path: Path, ziel_path: Path) -> list[dict]:
    up, ziel = wordsync.WordDoc(up_path), wordsync.WordDoc(ziel_path)
    return _vergleich(up, ziel)


def _stile(wd) -> set:
    try:
        return {s.style_id for s in wd.doc.styles}
    except Exception:
        return set()


def _absatz_kopie(p_up, stile: set):
    """Neuer Absatz mit Text und einfacher Formatierung (fett/kursiv/unterstrichen), Formatvorlage nur, wenn es sie gibt."""
    p = wordsync.etree.Element(_P)
    ppr = p_up.find(qn("w:pPr"))
    if ppr is not None:
        st = ppr.find(qn("w:pStyle"))
        if st is not None and st.get(qn("w:val")) in stile:
            np_ = wordsync.etree.SubElement(p, qn("w:pPr"))
            np_.append(copy.deepcopy(st))
    for r in p_up.iter(_R):
        t = wordsync._runs_text(r)
        if not t:
            continue
        rpr = None
        alt = r.find(qn("w:rPr"))
        if alt is not None:
            rpr = wordsync.etree.Element(qn("w:rPr"))
            for tag in ("w:b", "w:i", "w:u"):
                x = alt.find(qn(tag))
                if x is not None:
                    rpr.append(copy.deepcopy(x))
        p.append(wordsync._new_run(t, rpr))
    return p


def _zelle_setzen(tc, text: str) -> None:
    ps = tc.findall(_P)
    p = ps[0] if ps else wordsync.etree.SubElement(tc, _P)
    for x in ps[1:]:
        tc.remove(x)
    runs = p.findall(_R)
    rpr = runs[0].find(qn("w:rPr")) if runs else None
    if rpr is None:
        ppr = p.find(qn("w:pPr"))
        rpr = ppr.find(qn("w:rPr")) if ppr is not None else None
    for r in list(p):
        if r.tag != qn("w:pPr"):
            p.remove(r)
    p.append(wordsync._new_run(text, copy.deepcopy(rpr) if rpr is not None else None))


def struktur_schreiben(up_path: Path, ziel_path: Path, schluessel_: set, backup) -> tuple[list[str], list[str]]:
    """Gewählte Tabellen-/Textinhalte ins Zieldokument schreiben. Rückgabe (geschrieben, nicht mehr passend)."""
    up, ziel = wordsync.WordDoc(up_path), wordsync.WordDoc(ziel_path)
    items = {x["name"]: x for x in _vergleich(up, ziel)}
    fehlt = [k for k in schluessel_ if k not in items]
    if not any(k in items for k in schluessel_):
        return [], fehlt
    mtime = ziel_path.stat().st_mtime
    ua, ut = _bloecke(up)
    za, zt = _bloecke(ziel)
    ut_ = [p for p in ua if _norm(_txt(p)) or _hat_bild(p)]
    zt_ = [p for p in za if _norm(_txt(p))]
    stile = _stile(ziel)
    body = ziel.doc.element.body
    geschrieben = []
    # Absätze zuerst über ihren Anker suchen (vor den Änderungen)
    plan = []
    for k in schluessel_:
        x = items.get(k)
        if not x:
            continue
        op = x["op"]
        if x["art"] == "zelle":
            tc = _zeilen(zt[op["tab_nr"]])[op["zeile"]][op["spalte"]]
            plan.append(("zelle", tc, x))
        elif x["art"] == "zeile":
            plan.append(("zeile", zt[op["tab_nr"]], x))
        else:
            zn = [_norm(_txt(p)) for p in zt_]
            alt_el = []
            if op["alt"]:
                for i in range(len(zn) - len(op["alt"]) + 1):
                    if zn[i:i + len(op["alt"])] == op["alt"] and (not op["anker"] or (i > 0 and zn[i - 1] == op["anker"])):
                        alt_el = zt_[i:i + len(op["alt"])]
                        break
            anker_el = None
            if not alt_el and op["anker"]:
                anker_el = next((p for p in zt_ if _norm(_txt(p)) == op["anker"]), None)
            plan.append(("text", (alt_el, anker_el), x))
    for art, ziel_el, x in plan:
        if art == "zelle":
            _zelle_setzen(ziel_el, x["wert"])
        elif art == "zeile":
            letzte = ziel_el.findall(_TR)[-1]
            neu = copy.deepcopy(letzte)
            for tc, w in zip(neu.findall(_TC), x["op"]["zellen"]):
                _zelle_setzen(tc, w)
            ziel_el.append(neu)
        else:
            alt_el, anker_el = ziel_el
            neue = [_absatz_kopie(ut_[j], stile) for j in x["op"]["neu_idx"] if j < len(ut_)]
            if alt_el:
                pos = alt_el[0]
                for p in neue:
                    pos.addprevious(p)
                for p in alt_el:
                    if p.getparent() is not None:
                        p.getparent().remove(p)
            elif anker_el is not None:
                pos = anker_el
                for p in neue:
                    pos.addnext(p)
                    pos = p
            elif not x["op"]["anker"]:
                erstes = next(iter(body), None)
                for p in reversed(neue):
                    if erstes is not None:
                        erstes.addprevious(p)
                        erstes = p
                    else:
                        body.append(p)
            else:
                fehlt.append(x["name"])
                continue
        geschrieben.append(x["label"])
    if geschrieben:
        backup()
        ziel.save(expected_mtime=mtime)
    return geschrieben, fehlt
