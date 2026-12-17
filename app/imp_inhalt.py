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


def ziel_dokument(audit_id: str, fam_name: str, name: str, text: str, nrs: set | None = None) -> tuple[dict | None, str]:
    """Passendes erzeugtes Dokument im Auditordner (Zeile aus documents) und ggf. ein Hinweis."""
    rows = [dict(r) for r in db.conn().execute(
        "SELECT id, rel_path, standard FROM documents WHERE audit_id=?", (audit_id,)).fetchall()]
    rows = [r for r in rows if Path(r["rel_path"]).suffix.lower() in wordsync.EDITABLE_SUFFIXES]
    if not rows:
        return None, "Im Auditordner gibt es noch kein bearbeitbares Dokument (Audit noch nicht angelegt?)."
    nrs = nrs or _formnr(name) or _formnr(text[:4000]) or _formnr(fam_name)
    kand = [r for r in rows if _formnr(Path(r["rel_path"]).name) & nrs] if nrs else []
    if not kand:
        return None, "Kein passendes Dokument im Auditordner gefunden."
    if len(kand) > 1:   # z. B. Freigabeprotokoll je Standard: Zertifikatsnummer, Standard im Text, sonst Dateiname
        sd = audits.get_audit(audit_id)["stammdaten"]
        tp = []
        for r in kand:
            si = audits.standard_nummer(sd, r["standard"]) if r.get("standard") else None
            z = re.sub(r"\D", "", str(sd.get(f"ZNR{si}") or "")) if si else ""
            if len(z) >= 6 and z in re.sub(r"[ .]", "", text[:8000]):
                tp.append(r)
        std = [r for r in kand if r.get("standard") and re.search(re.escape(str(r["standard"])), text[:6000] + " " + name, re.I)]
        if len(tp) == 1:
            kand = tp
        elif len(std) == 1:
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


NA_MUSTER = re.compile(r"^\s*(n\.?\s?a\.?|n/a|nicht\s+anwendbar|entf[äa]llt)\s*$", re.I)


NA = object()   # Markierung „als n.A. übernehmen“


def ist_na(v) -> bool:
    """„n.A.“ (nicht anwendbar) als Feldinhalt, auch n.a., N/A, entfällt."""
    return isinstance(v, str) and bool(NA_MUSTER.match(v))


def _abgleich(an: dict, vals: dict, karten: bool = False) -> list[dict]:
    """Gelesene Werte gegen die Felder der Auditdoku: leer → neu, abweichend → Konflikt. Kopf/Stammdaten bleiben außen vor;
    Karteikarten der Zertifikatsbestellung (→ Standortliste) nur, wenn karten=True."""
    from . import dokfelder
    out = []
    for f in an["felder"]:
        n = f["name"]
        if n not in vals or f.get("nur_lesen"):
            continue
        if not ((f.get("quelle") == "dokument" and not f.get("karte")) or (karten and f.get("karte"))):
            continue
        neu = vals[n]
        if _leer(neu) or dokfelder.ist_leer(f.get("typ", "text"), neu) or _gleich(neu, f.get("wert")):
            continue   # leer oder Platzhalter („--- Bitte auswählen ---“) im Upload, oder schon gleich
        na = ist_na(neu)   # Ben (17.12.2026): mit n.A. gekennzeichnete Felder werden als n.A. übernommen
        if na:
            if f.get("na") or ist_na(f.get("wert")) or f.get("quelle") != "dokument" or f.get("typ") == "checkbox":
                continue
            neu = "n.A."
        ziel_leer = (_leer(f.get("wert")) or bool(dokfelder.ist_leer(f.get("typ", "text"), f.get("wert")))) and not f.get("na")
        out.append({"name": n, "label": f.get("label") or n, "abschnitt": f.get("abschnitt", ""), "typ": f.get("typ", "text"),
                    "wert": neu, "aktuell": "" if ziel_leer else (f.get("wert") or ("n.A." if f.get("na") else "")),
                    "status": "neu" if ziel_leer else "konflikt", **({"na": True} if na else {})})
    return out


def inhalt_lesen(audit_id: str, fam_name: str, name: str, roh: bytes, fmt: str, text: str) -> dict | None:
    """Inhaltsfelder eines hochgeladenen Word-Dokuments gegen das passende Dokument der Auditdoku."""
    from . import dokfelder
    if fmt == "pdf":
        return pdf_inhalt(audit_id, fam_name, name, roh)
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
    out = _abgleich(an, {k: v.get("wert") for k, v in vals.items()})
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
    st_eintraege: list = []
    offen = []
    konfl: list = []
    for d in dateien:
        for ih in ziele(d.get("inhalt") or {}):
            if not ih.get("doc_id"):
                continue
            keys = set()
            for f in ih.get("felder") or []:
                k = schluessel(d["sha"], f.get("kname", f["name"]))
                if f["status"] == "neu" or wahl.get(k) == "upload":
                    if f.get("art") == "standort":
                        st_eintraege.append(f)
                    elif f.get("art"):
                        keys.add(f["name"])
                    else:
                        je_dok.setdefault((ih["doc_id"], ih["datei"]), {})[f["name"]] = NA if f.get("na") else f["wert"]
                elif f["status"] == "konflikt" and wahl.get(k) != "auditdoku":
                    konfl.append({"doc_id": ih["doc_id"], "datei": ih["datei"], "feld": f, "quelle": d.get("name", ""),
                                  "kopie": d.get("kopie", "")})
            if keys and d.get("kopie"):
                struktur.append((ih["doc_id"], ih["datei"], dokimport._ordner(audit_id) / d["kopie"], keys))
    geschrieben = []
    for (doc_id, datei), werte in je_dok.items():
        na = {n: True for n, v in werte.items() if v is NA}
        dokfelder.speichern(audit_id, doc_id, {n: v for n, v in werte.items() if v is not NA}, na=na)
        geschrieben += [f"{datei}: {n}" for n in werte]
    geschrieben += standorte_schreiben(audit_id, st_eintraege)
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
    n = konflikte_anlegen(audit_id, konfl)
    if n:
        offen.append(f"{n} Zielkonflikt(e) sind im Dokument markiert – dort jeweils A (Auditdoku) oder B (Upload) wählen.")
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


# ------------------------------------------------------------------ PDF (Ben, 17.12.2026)
# „Ich habe das PDF eingelesen, es ist die Zertifikatsbestellung für die BNetzA – die Inhalte sind nicht übernommen.“
# PDFs aus Word haben meist keine Formularfelder mehr. Gelesen werden deshalb:
# - Tabellenzeilen „Bezeichnung | Wert“ und Textzeilen „Bezeichnung: Wert“, zugeordnet über die Feldbezeichnung,
# - angekreuzte Kästchen (ein X aus zwei Linien im Kästchen), zugeordnet über den Text rechts daneben,
# - bei der Zertifikatsbestellung (A00F261) die Sprachen/Geltungsbereiche des Hauptstandorts und die Karteikarten.
# Ein PDF kann mehrere Formulare enthalten (Fußzeile mit Formularnummer); jedes geht in sein Auditdokument.

DATUM_DE = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})$")
SEITENRAND = re.compile(r"(Rev\.\s*\d+|^Zertifikatsbestellung$|^Organisation\s|^Audits\s*\(ZA\)|^Anlage zur Auditdokumentation$)", re.I)


def _lab(s: str) -> str:
    s = re.sub(r"[\s\u00a0]+", " ", str(s or "")).strip().lower()
    return re.sub(r"[:*\s]+$", "", s)


def _feld_index(an: dict) -> dict:
    """Bezeichnung (ganz und Teil nach dem letzten „: “) → Feldnamen."""
    idx: dict = {}
    for f in an["felder"]:
        lab = f.get("label") or ""
        for k in {_lab(lab), _lab(lab.split(": ")[-1])}:
            if k:
                idx.setdefault(k, []).append(f)
    return idx


def _wert_fuer(f: dict, v: str):
    v = v.strip()
    m = DATUM_DE.match(v)
    if f.get("typ") == "datum" and m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    return v


def _paare(seiten) -> list[tuple[str, str]]:
    out = []
    for pg in seiten:
        for t in pg.extract_tables() or []:
            for row in t:
                zellen = [str(c).strip() for c in row if c not in (None, "")]
                zellen = [c for c in zellen if c]
                if len(zellen) == 2 and "\n" not in zellen[0]:
                    out.append((zellen[0], zellen[1]))
        for line in (pg.extract_text() or "").splitlines():
            m = re.match(r"^([^:]{2,160}):\s+(\S.*)$", line.strip())
            if m:
                out.append((m.group(1), m.group(2)))
    return out


def _kaestchen(seiten) -> list[tuple[str, bool, float, int]]:
    """(Text rechts neben dem Kästchen, angekreuzt, x-Position, Seite) je Kästchen."""
    out = []
    for si, pg in enumerate(seiten):
        boxen = [r for r in pg.rects if 5 < r["width"] < 15 and 5 < r["height"] < 15 and abs(r["width"] - r["height"]) < 3]
        woerter = pg.extract_words()
        for b in sorted(boxen, key=lambda r: (round(r["top"]), r["x0"])):
            kreuz = sum(1 for ln in pg.lines + pg.curves if ln["x0"] >= b["x0"] - 1 and ln["x1"] <= b["x1"] + 1
                        and ln["top"] >= b["top"] - 1 and ln["bottom"] <= b["bottom"] + 1)
            kreuz += sum(1 for c in pg.chars if c["text"] in "xX✓✔☒" and c["x0"] >= b["x0"] - 1 and c["x1"] <= b["x1"] + 1
                         and c["top"] >= b["top"] - 2 and c["bottom"] <= b["bottom"] + 2)
            rechts = [w for w in woerter if abs(w["top"] - b["top"]) < 4 and w["x0"] > b["x1"]]
            rechts.sort(key=lambda w: w["x0"])
            text, x = [], b["x1"]
            for w in rechts:
                if w["x0"] - x > 25 or any(o is not b and o["x0"] > b["x1"] and o["x0"] < w["x0"] and abs(o["top"] - b["top"]) < 4 for o in boxen):
                    break
                text.append(w["text"])
                x = w["x1"]
            out.append((" ".join(text), kreuz > 0, b["x0"], si))
    return out


def _karten(zeilen: list[str]) -> list[dict]:
    """Karteikarten der Zertifikatsbestellung aus den Textzeilen."""
    karten, k, sprache_i, scope = [], None, 0, None
    rausch = re.compile(r"^(Ja/|Nein|Pdf|A3 A4|Papier Papier|Anzahl)$")
    for z in zeilen:
        z = z.strip()
        if not z or SEITENRAND.search(z) or rausch.match(z):
            continue
        m = re.match(r"^Standort-Nr\.?:?\s*(\d+)\s*Zertifikat-Registr\.?-Nr\.?:?\*?\s*(.*)$", z)
        if m:
            k = {"nr": int(m.group(1)), "zertnr": m.group(2).strip()}
            karten.append(k)
            sprache_i, scope = 0, None
            continue
        if k is None:
            continue
        m = re.match(r"^(Firmierung|Straße|PLZ Ort|Land):?\s*(.*)$", z)
        if m and scope is None:
            v = re.sub(r"\s+(Anzahl|Papier Papier|A3 A4)$", "", m.group(2)).strip()
            attr = {"Firmierung": "name", "Straße": "strasse", "PLZ Ort": "plzort", "Land": "land"}[m.group(1)]
            k[attr] = re.sub(r"^(\d{4,5}),\s*", r"\1 ", v) if attr == "plzort" else v
            continue
        m = re.match(r"^Geltungsbereich für (die erste|eine weitere) Sprache:?\s*(.*)$", z)
        if m:
            sprache_i += 1
            rest = m.group(2).split()
            zahlen = []
            while rest and re.fullmatch(r"x|X|\d+", rest[-1]):
                zahlen.insert(0, rest.pop())
            k[f"sprache{sprache_i}"] = " ".join(rest)
            if zahlen and zahlen[0].lower() == "x":
                k[f"pdf{sprache_i}"] = "x"
                zahlen = zahlen[1:]
            for attr, v in zip(("a3", "a4"), zahlen):
                k[f"{attr}_{sprache_i}"] = v
            scope = f"scope{sprache_i}"
            continue
        if scope:
            k[scope] = (k.get(scope, "") + " " + z).strip()
    return karten


def _namen_schluessel(s: str) -> set:
    s = re.sub(r"\b(gmbh|ag|kg|co|se|mbh|ug|ohg|e\.?v|deutschland|germany)\b|&", " ", str(s or "").lower())
    return {w for w in re.findall(r"[a-zäöüß0-9]{3,}", s)}


STANDORT_ATTR = ("name", "strasse", "plzort", "land", "zertnr", "sprache1", "pdf1", "a3_1", "a4_1", "scope1", "sprache2",
                 "pdf2", "a3_2", "a4_2", "scope2", "sprache3", "pdf3", "a3_3", "a4_3", "scope3")


def _standort_suchen(pk: dict, li: list[dict], vergeben: set) -> int | None:
    """Standort der Liste zur Karteikarte im Upload: nach Firmierung (Rechtsform egal), bei knapper Übereinstimmung
    zusätzlich nach Ort. Der Sitz zählt nicht – die Karten sind die weiteren Standorte."""
    from . import standorte
    ns = _namen_schluessel(pk.get("name"))
    ort = standorte.plz_ort(pk.get("plzort", ""))[1].strip().lower()
    best, wert = None, 0.0
    for j, x in enumerate(li):
        if j in vergeben or x.get("zentrale") or not ns:
            continue
        a = _namen_schluessel(x.get("name"))
        if not a:
            continue
        jac = len(a & ns) / len(a | ns)
        gleicher_ort = bool(ort) and ort == str(x.get("ort") or "").strip().lower()
        if jac >= 0.6 or (jac >= 0.5 and gleicher_ort):
            sc = jac + (0.1 if gleicher_ort else 0)
            if sc > wert:
                best, wert = j, sc
    return best


def standort_eintraege(audit_id: str, pdf_karten: list[dict], std: str | None) -> tuple[list[dict], list[str]]:
    """Karteikarten aus dem Upload gegen die Standortliste (Karten der Zertifikatsbestellung kommen aus der Liste).
    Leeres wird gefüllt, Abweichungen sind Konflikte; neue Standorte gelten nur für den Standard des Dokuments."""
    from . import standorte
    sd = audits.get_audit(audit_id)["stammdaten"]
    si = audits.standard_nummer(sd, std) if std else None
    li = standorte.liste(sd)
    out, hinweise, vergeben, n_neu = [], [], set(), 0
    for pk in pdf_karten:
        if not pk.get("name"):
            continue
        j = _standort_suchen(pk, li, vergeben)
        if j is None:
            n_neu += 1
            ref, x = f"n{n_neu}", {}
        else:
            vergeben.add(j)
            ref, x = str(j), li[j]
            x["_imp_pk"] = pk
        titel = x.get("name") or pk["name"]
        for attr in STANDORT_ATTR:
            neu = str(pk.get(attr) or "").strip()
            if not neu:
                continue
            if attr == "plzort":
                alt = " ".join(t for t in (x.get("plz"), x.get("ort")) if t)
            else:
                alt = str(x.get(attr) or "").strip() or (standorte.KARTE_X_VORGABE.get(attr, "") if x else "")
            if _gleich(neu, alt) or (attr == "name" and re.sub(r"[\s.,]", "", neu).lower() == re.sub(r"[\s.,]", "", alt).lower()):
                continue   # „Co.KG“ und „Co. KG“ sind derselbe Name
            out.append({"name": f"st:{ref}:{attr}", "art": "standort", "typ": "textarea" if attr.startswith("scope") else "text",
                        "label": f"Standort „{titel}“ – {standorte.KARTE_LABEL.get(attr, attr)}" + ("" if x else " (neuer Standort)"),
                        "abschnitt": "Standortliste (Karteikarten)", "wert": neu, "aktuell": alt,
                        "status": "neu" if not alt else "konflikt", "si": si, "std": std or "", "standort": x.get("name", "")})
        if x and si and not standorte.relevant_fuer(x, si):
            out.append({"name": f"st:{ref}:_relevant", "art": "standort", "typ": "text",
                        "label": f"Standort „{titel}“ – gilt auch für {std}", "abschnitt": "Standortliste (Karteikarten)",
                        "wert": "ja", "aktuell": "", "status": "neu", "si": si, "std": std or ""})
    fehlen = [(j, x) for j, x in enumerate(li) if j not in vergeben and not x.get("zentrale")
              and standorte._hat_adresse(x) and (not si or standorte.relevant_fuer(x, si))]
    if pdf_karten and fehlen and not si:
        hinweise.append("In der Auditdoku, aber nicht im Upload: " + ", ".join(f"{x.get('name')} ({x.get('ort') or '–'})" for _, x in fehlen)
                        + " – bei Bedarf in der Standortliste den Haken für den Standard entfernen.")
    if si:
        # Ben (17.12.2026): Standorte mit Karteikarte in der Auditdoku, die im Upload fehlen → A behalten / B nicht für diesen Standard
        for j, x in fehlen:
            out.append({"name": f"st:{j}:_ohne", "art": "standort", "typ": "text",
                        "label": f"Standort „{x.get('name')}“ ({x.get('ort') or '–'}) – Karteikarte für {std}",
                        "abschnitt": "Standortliste (Karteikarten)", "wert": "keine Karteikarte (nicht in der Bestellung)",
                        "aktuell": "eigene Karteikarte behalten", "status": "konflikt", "si": si, "std": std or "", "standort": x.get("name", "")})
        # Ben (17.12.2026): Reihenfolge der Karteikarten wie im Upload? (A bisherige Reihenfolge / B wie im Upload)
        folge = []
        for pk in pdf_karten:
            if not pk.get("name"):
                continue
            j = next((j for j, x in enumerate(li) if j in vergeben and x.get("_imp_pk") is pk), None)
            folge.append((j, pk["name"], li[j].get("name") if j is not None else pk["name"]))
        jetzt = [f for f in sorted((f for f in folge if f[0] is not None), key=lambda f: f[0])] + [f for f in folge if f[0] is None]
        if len(folge) > 1 and [f[1] for f in jetzt] != [f[1] for f in folge]:
            karten = [x for x in li if not x.get("zentrale") and standorte._hat_adresse(x) and standorte.relevant_fuer(x, si)]
            doppelt = {n for n in (x.get("name") for x in karten) if [y.get("name") for y in karten].count(n) > 1}
            rest = [f"{x.get('name')} ({x.get('ort') or '–'})" if x.get("name") in doppelt else x.get("name") for x in karten]
            out.append({"name": "st:_ord:reihenfolge", "art": "standort", "typ": "reihenfolge",
                        "label": f"Reihenfolge der Karteikarten ({std})", "abschnitt": "Standortliste (Karteikarten)",
                        "wert": " → ".join(f[2] for f in folge), "aktuell": " → ".join(rest),
                        "folge": [[f[2], f[1]] for f in folge], "status": "konflikt", "si": si, "std": std or "", "standort": ""})
    for x in li:
        x.pop("_imp_pk", None)
    return out, hinweise


def standorte_schreiben(audit_id: str, eintraege: list[dict]) -> list[str]:
    """Gewählte Standort-Angaben in die Standortliste; danach Abgleich aller Dokumente."""
    from . import standorte
    if not eintraege:
        return []
    sd = audits.get_audit(audit_id)["stammdaten"]
    li = standorte.liste(sd)
    neue: dict = {}
    norm = lambda t: re.sub(r"[\s.,]", "", str(t or "")).lower()
    for e in eintraege:
        _, ref, attr = e["name"].split(":", 2)
        if attr == "reihenfolge":
            # Standorte des Uploads in dessen Reihenfolge auf ihre bisherigen Plätze der Liste setzen; die übrigen bleiben stehen
            plaetze, folge = [], []
            for namen in e.get("folge") or []:
                ns = {norm(n) for n in namen}
                j = next((j for j, x in enumerate(li) if j not in plaetze and not x.get("zentrale") and norm(x.get("name")) in ns), None)
                if j is not None:
                    plaetze.append(j)
                    folge.append(li[j])
            for j, x in zip(sorted(plaetze), folge):
                li[j] = x
            continue
        if ref.startswith("n"):
            if ref not in neue:
                x = {a: (False if a in standorte.BOOL else "") for a in standorte.ATTRS}
                if e.get("si"):
                    x.update(standards_hand=True, standards=[int(e["si"])])
                li.append(x)
                neue[ref] = x
            x = neue[ref]
        else:
            x = None
            n0 = norm(e.get("standort"))
            if n0 and int(ref) < len(li) and norm(li[int(ref)].get("name")) == n0:
                x = li[int(ref)]   # gleiche Stelle, gleicher Name (mehrere Standorte können gleich heißen)
            elif n0:   # Liste kann sich seit dem Import geändert haben: über den Namen suchen
                x = next((s_ for s_ in li if not s_.get("zentrale") and re.sub(r"[\s.,]", "", str(s_.get("name") or "")).lower() == n0), None)
            if x is None and int(ref) < len(li):
                x = li[int(ref)]
            if x is None:
                continue
        si = e.get("si")
        if attr == "_ohne":
            if si:
                x["standards"] = sorted({i for i in range(1, 5) if standorte.relevant_fuer(x, i)} - {int(si)})
                x["standards_hand"] = True
            continue
        if attr == "_relevant" or (si and not x.get("standards_hand") and not standorte.relevant_fuer(x, si)):
            if si and not standorte.relevant_fuer(x, si):
                x["standards"] = sorted({i for i in range(1, 5) if standorte.relevant_fuer(x, i)} | {int(si)})
                x["standards_hand"] = True
            if attr == "_relevant":
                continue
        if attr == "plzort":
            x["plz"], x["ort"] = standorte.plz_ort(e["wert"])
        else:
            x[attr] = e["wert"]
    audits.update_stammdaten(audit_id, {"Standorte": li})
    audits.sync_all(audit_id)
    return [e["label"] for e in eintraege]


def _pdf_werte(an: dict, seiten, zertbestellung: bool) -> tuple[dict, list[str]]:
    idx = _feld_index(an)
    vals, hinweise = {}, []
    namen = {f["name"]: f for f in an["felder"]}
    for lab, v in _paare(seiten):
        fs = [f for f in idx.get(_lab(lab), []) if f.get("quelle") == "dokument" and f.get("typ") != "checkbox"]
        if len(fs) == 2 and {"BestellerName", "BestellerVorName"} == {f["name"] for f in fs}:
            teile = v.rsplit(" ", 1)
            if len(teile) == 2:
                vals.setdefault("BestellerName", teile[0])
                vals.setdefault("BestellerVorName", teile[1])
            continue
        if len(fs) == 1 and fs[0]["name"] not in vals:
            vals[fs[0]["name"]] = _wert_fuer(fs[0], v)
    for text, an_, x, si in _kaestchen(seiten):
        if not text:
            continue
        t = _lab(text)
        fs = [f for f in an["felder"] if f.get("typ") == "checkbox" and f.get("quelle") == "dokument"
              and (_lab(f.get("label", "").split(": ")[-1]) == t or (len(t) > 15 and _lab(f.get("label", "")).startswith(t[:40])))]
        if len(fs) == 1:
            vals[fs[0]["name"]] = an_
    if zertbestellung:
        zeilen = [z for pg in seiten for z in (pg.extract_text() or "").splitlines()]
        # Hauptstandort: Sprachen und Geltungsbereiche (1 = Deutsch aus den Stammdaten, 2 = SpracheE/ScopeE, 3–5)
        sp, scope_k, i = {}, None, 0
        for z in zeilen:
            m = re.match(r"^(Erste|Weitere) Sprache:\s*(.*?)\s*-\s*Geltungsbereich:", z.strip())
            if m:
                i += 1
                sp[i] = {"sprache": m.group(2).strip(), "scope": ""}
                scope_k = i
                continue
            if scope_k and (SEITENRAND.search(z) or re.match(r"^\S*A00F\d", z)):
                scope_k = None
            elif scope_k:
                sp[scope_k]["scope"] = (sp[scope_k]["scope"] + " " + z.strip()).strip()
        for i, x in sp.items():
            if i == 1:
                continue
            s_name, g_name = ("SpracheE", "ScopeE") if i == 2 else (f"Sprache{i}", f"Scope{i}")
            if x["sprache"] and s_name in namen:
                vals[s_name] = x["sprache"]
            if x["scope"] and g_name in namen:
                vals[g_name] = x["scope"]
        # pdf-Kästchen der Sprachen (rechte Spalte der ersten Seite), der Reihe nach
        pdfk = [k for k in _kaestchen(seiten[:1]) if k[2] > 400]
        for j, (_t, an_, _x, _s) in enumerate(pdfk, 1):
            if f"chkPDF{j}" in namen and an_:
                vals[f"chkPDF{j}"] = True
        vals["_karten"] = _karten(zeilen)
    return vals, hinweise


def pdf_inhalt(audit_id: str, fam_name: str, name: str, roh: bytes) -> dict | None:
    import io
    import pdfplumber
    from . import dokfelder
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        seiten = list(pdf.pages)
        gruppen, aktuell = [], None
        for pg in seiten:
            t = pg.extract_text() or ""
            nrs = _formnr("\n".join(t.splitlines()[-3:])) or _formnr("\n".join(t.splitlines()[:3]))
            if nrs and (aktuell is None or nrs != aktuell["nrs"]):
                aktuell = {"nrs": nrs, "seiten": [], "text": ""}
                gruppen.append(aktuell)
            elif aktuell is None:
                aktuell = {"nrs": set(), "seiten": [], "text": ""}
                gruppen.append(aktuell)
            aktuell["seiten"].append(pg)
            aktuell["text"] += t + "\n"
        ergebnisse = []
        for g in gruppen:
            ziel, hinweis = ziel_dokument(audit_id, fam_name, name, g["text"], g["nrs"] or None)
            if not ziel:
                if g["nrs"]:
                    ergebnisse.append({"felder": [], "hinweis": f"{'/'.join(sorted(g['nrs']))}: {hinweis}"})
                continue
            if any(e.get("doc_id") == ziel["id"] for e in ergebnisse):
                continue
            try:
                an = dokfelder.ansicht(audit_id, ziel["id"])
            except audits.Fehler as e:
                ergebnisse.append({"doc_id": ziel["id"], "datei": ziel["rel_path"], "felder": [], "hinweis": str(e)})
                continue
            zb = "A00F261" in _formnr(ziel["rel_path"])
            vals, hw = _pdf_werte(an, g["seiten"], zb)
            karten = vals.pop("_karten", [])
            felder = _abgleich(an, vals)
            if karten:
                st, h2 = standort_eintraege(audit_id, karten, ziel.get("standard"))
                felder += st
                hw += h2
            ergebnisse.append({"doc_id": ziel["id"], "datei": ziel["rel_path"], "felder": felder,
                               "hinweis": " ".join(hw) or ("" if felder else "Keine zusätzlichen Inhalte – das Auditdokument enthält schon alles.")})
    if not ergebnisse:
        return None
    haupt = next((e for e in ergebnisse if e.get("doc_id")), ergebnisse[0])
    weitere = [e for e in ergebnisse if e is not haupt and e.get("doc_id")]
    for e in weitere:
        for f in e["felder"]:
            f["kname"] = f"{e['doc_id']}:{f['name']}"
    return {**haupt, "weitere": weitere}


def ziele(ih: dict) -> list[dict]:
    """Hauptziel und weitere Zieldokumente eines Uploads (PDF mit mehreren Formularen)."""
    return [ih] + list(ih.get("weitere") or []) if ih else []


# ------------------------------------------------------------------ Zielkonflikte im Dokument (Ben, 17.12.2026)
# „Die Zielkonflikte sollen mir im Dokument angezeigt werden und ich kann immer Variante A oder B wählen –
# nicht einfach so übernehmen.“ Eindeutiges wird beim Import übernommen; jeder Konflikt bleibt als Eintrag
# (item kind „importkonflikt“) offen und wird in der Dokumentansicht am Feld gezeigt:
# A = Auditdoku (bleibt), B = Upload. Erst Bens Wahl ändert etwas.

KONFLIKT = "importkonflikt"


def _konflikt_items(audit_id: str) -> list[dict]:
    from . import planung
    return planung._items(audit_id, KONFLIKT)


def konflikte_anlegen(audit_id: str, eintraege: list[dict]) -> int:
    """eintraege: {doc_id, datei, feld (Felddict aus dem Abgleich), quelle, kopie}. Ein offener Konflikt für dasselbe
    Feld im selben Dokument wird ersetzt (neuester Upload)."""
    offen = {(x.get("doc_id"), x["feld"]["name"]): x for x in _konflikt_items(audit_id) if x.get("status") == "offen"}
    n = 0
    with db.tx() as con:
        for e in eintraege:
            daten = {"doc_id": e["doc_id"], "datei": e["datei"], "feld": e["feld"], "quelle": e.get("quelle", ""),
                     "kopie": e.get("kopie", ""), "status": "offen", "erstellt": db.now()}
            alt = offen.get((e["doc_id"], e["feld"]["name"]))
            if alt:
                con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind=?",
                            (db.j(daten), db.now(), alt["_id"], audit_id, KONFLIKT))
            else:
                con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (audit_id, KONFLIKT, db.j(daten), 0, db.now(), db.now()))
            n += 1
        if n:
            db.log(con, audit_id, "Zielkonflikte aus dem Import", f"{n} Angabe(n) warten im Dokument auf Entscheidung")
    return n


def konflikte(audit_id: str, doc_id: int | None = None) -> list[dict]:
    out = []
    for x in _konflikt_items(audit_id):
        if x.get("status") != "offen" or (doc_id is not None and x.get("doc_id") != doc_id):
            continue
        f = x["feld"]
        out.append({"id": x["_id"], "doc_id": x.get("doc_id"), "datei": x.get("datei"), "feld": f["name"], "art": f.get("art") or "",
                    "label": f.get("label"), "abschnitt": f.get("abschnitt", ""), "typ": f.get("typ", "text"),
                    "a": f.get("aktuell"), "b": f.get("wert"), "quelle": x.get("quelle", ""), "standort": f.get("standort", "")})
    return out


def konflikte_zuordnen(audit_id: str, doc_id: int, felder: list[dict]) -> list[dict]:
    """Offene Konflikte dieses Dokuments an die Felder der Ansicht hängen (Standort-Angaben an die Karteikarte).
    Rückgabe: alle offenen Konflikte des Dokuments, je mit „feldname“ des angezeigten Felds (oder leer)."""
    ks = konflikte(audit_id, doc_id)
    if not ks:
        return []
    namen = {f["name"]: f for f in felder}
    karten = {}
    for f in felder:
        m = re.match(r"^Karte(\d+)_name$", f["name"])
        if m:
            karten.setdefault(re.sub(r"[\s.,]", "", str(f.get("wert") or "")).lower(), int(m.group(1)))
    from . import standorte
    sd = audits.get_audit(audit_id)["stammdaten"]
    li = standorte.liste(sd)
    norm = lambda t: re.sub(r"[\s.,]", "", str(t or "")).lower()
    for k in ks:
        ziel = ""
        if k["art"] == "standort":
            _, ref, attr = (k["feld"].split(":", 2) + ["", ""])[:3]
            if attr == "reihenfolge":
                k["feldname"] = ""
                continue
            attr = "name" if attr in ("_ohne", "_relevant") else attr
            si = next((x["feld"].get("si") for x in _konflikt_items(audit_id) if x["_id"] == k["id"]), None)
            if ref.isdigit() and si:
                j = int(ref)
                if not (j < len(li) and norm(li[j].get("name")) in (norm(k["standort"]), norm(k["b"]))):
                    j = next((i for i, x in enumerate(li) if not x.get("zentrale") and norm(x.get("name")) == norm(k["standort"])), None)
                pos = [i for i, x in enumerate(li) if not x.get("zentrale") and standorte._hat_adresse(x) and standorte.relevant_fuer(x, si)]
                if j in pos and f"Karte{pos.index(j) + 1}_{attr}" in namen:
                    ziel = f"Karte{pos.index(j) + 1}_{attr}"
            for kand in (() if ziel else (k["standort"], k["b"] if attr == "name" else "")):
                nr = karten.get(re.sub(r"[\s.,]", "", str(kand or "")).lower())
                if nr and f"Karte{nr}_{attr}" in namen:
                    ziel = f"Karte{nr}_{attr}"
                    break
        elif not k["art"] and k["feld"] in namen:
            ziel = k["feld"]
        k["feldname"] = ziel
        if ziel:
            namen[ziel]["importkonflikt"] = {"id": k["id"], "a": k["a"], "b": k["b"], "quelle": k["quelle"]}
    return ks


def konflikt_entscheiden(audit_id: str, iid: int, wahl: str) -> dict:
    """wahl „a“: Auditdoku bleibt; „b“: Wert aus dem Upload übernehmen."""
    from . import dokfelder, dokimport
    x = next((k for k in _konflikt_items(audit_id) if k["_id"] == iid), None)
    if not x or x.get("status") != "offen":
        raise audits.Fehler("Zielkonflikt nicht gefunden oder schon entschieden.", 404)
    if wahl not in ("a", "b"):
        raise audits.Fehler("Bitte A (Auditdoku) oder B (Upload) wählen.")
    f = x["feld"]
    if wahl == "b":
        art = f.get("art") or ""
        if art == "standort":
            standorte_schreiben(audit_id, [f])
        elif art in ("zelle", "zeile", "text"):
            a = audits.get_audit(audit_id)
            folder = audits.audit_folder(a)
            ziel, up = folder / x["datei"], dokimport._ordner(audit_id) / (x.get("kopie") or "")
            if not x.get("kopie") or not up.exists():
                raise audits.Fehler("Die hochgeladene Datei ist nicht mehr da – bitte erneut ablegen.")
            if wordsync.lock_file(ziel):
                raise audits.Fehler(f"„{x['datei']}“ ist in Word geöffnet. Bitte schließen und noch einmal wählen.", 409)
            with audits.audit_lock(audit_id):
                g, fehlt = struktur_schreiben(up, ziel, {f["name"]}, lambda: wordsync.backup_file(
                    ziel, folder / audits.MANAGED_DIR / "sicherungen", x["datei"]))
            if not g:
                raise audits.Fehler("Die Stelle hat sich im Dokument geändert – bitte den Upload erneut ablegen.")
            audits.sync_document(audit_id, x["doc_id"], force=True)
        elif f.get("na"):
            dokfelder.speichern(audit_id, x["doc_id"], {}, na={f["name"]: True})
        else:
            dokfelder.speichern(audit_id, x["doc_id"], {f["name"]: f["wert"]})
    x["status"] = "erledigt"
    x["entscheidung"] = {"wahl": wahl, "zeit": db.now()}
    daten = {k: v for k, v in x.items() if k != "_id"}
    with db.tx() as con:
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind=?",
                    (db.j(daten), db.now(), iid, audit_id, KONFLIKT))
        db.log(con, audit_id, "Zielkonflikt entschieden", f"{x['datei']}: {f.get('label')} → "
                                                          + ("Upload übernommen" if wahl == "b" else "Auditdoku bleibt"))
    audits.write_snapshot(audit_id)
    return {"offen": len(konflikte(audit_id, x["doc_id"]))}
