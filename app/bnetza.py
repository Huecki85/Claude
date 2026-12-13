"""Reiter „BNetzA-Dokumente“: Vorjahresdokumente (Assets 1b, Betriebsstätten 1b, ISO/IEC 27019:2024-Liste)
ablegen, prüfen und in das neue Dokument des Audits übertragen.

Grundsätze
- Alte Dokumente werden nur gelesen. Sie liegen als Kopie unter <Datenordner>/bnetza/<audit_id>/.
- Das neue Dokument wird vor dem Schreiben gesichert (wordsync.backup_file) und nur geschrieben,
  wenn es nicht in Word geöffnet ist. „Prüfen“ schreibt nichts.
- Abgleich ausschließlich über die Tabellenstruktur der Vorlage:
  * Tabellen werden über ihre Kopfzeilen zugeordnet.
  * Beschriftete Zeilen der neuen Vorlage (Abschnitte, Kapitel-Nr. …) sind Anker. Ihre leeren Zellen
    werden aus der passenden alten Zeile gefüllt; Platzhalter („… hier einfügen“) werden ersetzt.
  * Leere Zeilen der Vorlage sind Datenzeilen. Alte Zeilen zwischen zwei Ankern landen dort, fehlende
    Zeilen werden ergänzt.
  * Unterschiedliche Texte (z. B. geänderte Jahreszahlen in der Vorlage) bleiben wie in der neuen Vorlage
    und erscheinen im Prüfbericht.
- Aktualisiert wird: Bearbeitung (Datum = heute, Bearbeiter = Auditleiter). Bewertungsspalten („B*“)
  werden nur auf Wunsch übernommen. Formularfelder, die die App aus den Stammdaten füllt, bleiben unberührt.
"""
from __future__ import annotations

import copy
import difflib
import io
import re
import shutil
import subprocess
import sys
import uuid
from datetime import date, datetime
from pathlib import Path

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE as RT

from . import audits, config, db, wordsync

W = wordsync.W
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
ENDUNGEN = (".docx", ".docm", ".doc", ".dotx", ".rtf", ".odt")
KIND = "bnetza_alt"

STANDARD_DOKUMENTE = [
    {"key": "assets", "titel": "Assets 1b", "muster": ["assets"]},
    {"key": "betriebsstaetten", "titel": "Betriebsstätten 1b", "muster": ["betriebsst"]},
    {"key": "a27019", "titel": "ISO/IEC 27019:2024-Liste", "muster": ["27019"]},
]


class Fehler(audits.Fehler):
    pass


# ------------------------------------------------------------------ Ablage

def ordner(audit_id: str) -> Path:
    if not re.fullmatch(r"\w+", audit_id):
        raise Fehler("Ungültige Audit-ID.")
    p = config.data_dir() / "bnetza" / audit_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def dokument_typen() -> list[dict]:
    return config.load().get("bnetza_dokumente") or STANDARD_DOKUMENTE


def _typ(name: str) -> dict | None:
    n = name.lower()
    for t in dokument_typen():
        if any(m.lower() in n for m in t.get("muster", [])):
            return t
    return None


def _items(audit_id: str) -> list[dict]:
    rows = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind=? ORDER BY position, id",
                             (audit_id, KIND)).fetchall()
    out = []
    for r in rows:
        d = db.pj(r["data"], {}) or {}
        d["_id"] = r["id"]
        out.append(d)
    return out


def _speichern(audit_id: str, iid: int, data: dict) -> None:
    data = {k: v for k, v in data.items() if k != "_id"}
    with db.tx() as con:
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind=?",
                    (db.j(data), db.now(), iid, audit_id, KIND))


def _eintrag(audit_id: str, iid: int) -> dict:
    for d in _items(audit_id):
        if d["_id"] == iid:
            return d
    raise Fehler("Altes Dokument nicht gefunden.", 404)


def dokumente(audit_id: str) -> list[dict]:
    """BNetzA-Dokumente des Audits (aus dem Auditordner, ohne entfernte/gesicherte Dateien)."""
    out = []
    for d in audits.list_documents(audit_id):
        rel = d["rel_path"]
        if rel.startswith(".") or "/." in rel or Path(rel).name.startswith("~$"):
            continue
        if d.get("origin") in ("nachweis", "nk-formular"):
            continue
        t = _typ(Path(rel).name)
        if not t:
            continue
        out.append({"id": d["id"], "datei": rel, "name": Path(rel).stem, "typ": t["key"], "titel": t["titel"],
                    "bearbeitbar": d.get("bearbeitbar", False), "verwaltet": bool(d.get("managed"))})
    reihen = {t["key"]: i for i, t in enumerate(dokument_typen())}
    out.sort(key=lambda x: (reihen.get(x["typ"], 99), x["datei"]))
    return out


def uebersicht(audit_id: str) -> dict:
    audits.get_audit(audit_id)
    docs = dokumente(audit_id)
    alte = _items(audit_id)
    for d in docs:
        d["alte"] = [{k: v for k, v in a.items() if k not in ("bericht",)} | {"hat_bericht": bool(a.get("bericht"))}
                     for a in alte if a.get("dok") == d["id"]]
    return {"dokumente": docs, "konverter": konverter_name()}


def konverter_name() -> str | None:
    if _soffice():
        return "LibreOffice"
    if sys.platform == "darwin" and shutil.which("textutil"):
        return "textutil"
    return None


def _soffice() -> str | None:
    for c in ("soffice", "libreoffice", "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        p = shutil.which(c) or (c if Path(c).is_file() else None)
        if p:
            return p
    return None


def _zu_docx(src: Path, ziel_ordner: Path) -> tuple[Path, str]:
    """.doc/.rtf/.odt → .docx (nur Lesekopie). LibreOffice bevorzugt, sonst macOS-textutil."""
    out = ziel_ordner / (src.stem + ".docx")
    so = _soffice()
    if so:
        r = subprocess.run([so, "--headless", "--convert-to", "docx", "--outdir", str(ziel_ordner), str(src)],
                           capture_output=True, timeout=180)
        if r.returncode == 0 and out.exists():
            return out, "LibreOffice"
    if sys.platform == "darwin" and shutil.which("textutil"):
        r = subprocess.run(["textutil", "-convert", "docx", "-output", str(out), str(src)],
                           capture_output=True, timeout=180)
        if r.returncode == 0 and out.exists():
            return out, "textutil"
    raise Fehler("Das alte Dokument ist kein .docx und konnte nicht umgewandelt werden. "
                 "Bitte in Word öffnen, als .docx speichern und erneut ablegen.")


def ablegen(audit_id: str, doc_id: int, dateien: list[dict]) -> dict:
    import base64
    if not any(d["id"] == doc_id for d in dokumente(audit_id)):
        raise Fehler("BNetzA-Dokument nicht gefunden.", 404)
    neu, abgelehnt = [], []
    for f in dateien:
        name = Path(str(f.get("name") or "dokument")).name
        ext = Path(name).suffix.lower()
        if ext not in ENDUNGEN or name.startswith("~$"):
            abgelehnt.append({"name": name, "grund": "Nur Word-Dokumente (.docx, .doc …)"})
            continue
        sub = ordner(audit_id) / uuid.uuid4().hex
        sub.mkdir()
        orig = sub / name
        with open(orig, "xb") as fh:
            fh.write(base64.b64decode(f.get("daten") or ""))
        d = {"dok": doc_id, "name": name, "datei": f"{sub.name}/{name}", "abgelegt": db.now()}
        try:
            if ext in (".docx", ".docm", ".dotx"):
                d["lesen"] = d["datei"]
            else:
                conv_dir = sub / "umgewandelt"
                conv_dir.mkdir()
                p, mit = _zu_docx(orig, conv_dir)
                d["lesen"] = p.relative_to(ordner(audit_id)).as_posix()
                d["umgewandelt"] = mit
            Document(str(ordner(audit_id) / d["lesen"]))  # lesbar?
        except Fehler as e:
            d["fehler"] = str(e)
        except Exception as e:
            d["fehler"] = f"Dokument konnte nicht gelesen werden: {e}"
        with db.tx() as con:
            pos = con.execute("SELECT COALESCE(MAX(position),0)+1 FROM items WHERE audit_id=? AND kind=?",
                              (audit_id, KIND)).fetchone()[0]
            cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) "
                              "VALUES (?,?,?,?,?,?)", (audit_id, KIND, db.j(d), pos, db.now(), db.now()))
            db.log(con, audit_id, "BNetzA: altes Dokument abgelegt", name)
        neu.append(cur.lastrowid)
    return {"neu": neu, "abgelehnt": abgelehnt}


def entfernen(audit_id: str, iid: int) -> dict:
    """Altes Dokument aus der Ablage nehmen (Datei wird nach bnetza/<aid>/entfernt/ verschoben)."""
    d = _eintrag(audit_id, iid)
    base = ordner(audit_id)
    src = (base / d["datei"]).parent
    if src.is_dir() and src.parent == base:
        ziel = base / "entfernt" / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        ziel.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(ziel / src.name))
    with db.tx() as con:
        con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind=?", (iid, audit_id, KIND))
        db.log(con, audit_id, "BNetzA: altes Dokument entfernt", d.get("name", ""))
    return {"ok": True}


def bericht(audit_id: str, iid: int) -> dict:
    b = _eintrag(audit_id, iid).get("bericht")
    if not b:
        raise Fehler("Noch kein Prüfbericht vorhanden.", 404)
    return b


def datei_pfad(audit_id: str, iid: int) -> tuple[Path, str]:
    d = _eintrag(audit_id, iid)
    p = (ordner(audit_id) / d["datei"]).resolve()
    if not str(p).startswith(str(ordner(audit_id).resolve())) or not p.is_file():
        raise Fehler("Datei nicht gefunden.", 404)
    return p, d["name"]


# ------------------------------------------------------------------ XML-Hilfen

def _text(el) -> str:
    return "".join(t.text or "" for t in el.iter(W("w:t")))


def _anzeige(el) -> str:
    """Lesbarer Text: Absätze durch Leerzeichen getrennt."""
    ps = [_text(p) for p in el.iter(W("w:p"))]
    return " ".join(x for x in ps if x.strip()) if ps else _text(el)


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def _schluessel(s: str) -> str:
    """Zeilen-Schlüssel: ohne Leerraum, Jahreszahlen neutralisiert."""
    return re.sub(r"(19|20)\d\d", "#", _norm(s))


def _hat_bild(el) -> bool:
    for e in el.iter():
        if isinstance(e.tag, str) and (e.tag.endswith("}blip") or e.tag.endswith("}imagedata")):
            return True
    return False


def _hat_ff(el) -> bool:
    return el.find(".//" + W("w:ffData")) is not None


def _zeilen(tbl) -> list:
    return tbl.findall(W("w:tr"))


def _zellen(tr) -> list[tuple[int, int, object]]:
    """(Gitterspalte, Breite, tc) je Zelle."""
    g = 0
    trpr = tr.find(W("w:trPr"))
    if trpr is not None:
        gb = trpr.find(W("w:gridBefore"))
        if gb is not None:
            g = int(gb.get(W("w:val")) or 0)
    out = []
    for tc in tr.findall(W("w:tc")):
        span = 1
        tcpr = tc.find(W("w:tcPr"))
        if tcpr is not None:
            gs = tcpr.find(W("w:gridSpan"))
            if gs is not None:
                span = int(gs.get(W("w:val")) or 1)
        out.append((g, span, tc))
        g += span
    return out


def _zeile_leer(tr) -> bool:
    return not _norm(_text(tr)) and not _hat_bild(tr) and not _hat_ff(tr)


def _zeilen_schluessel(tr) -> str:
    zs = _zellen(tr)
    erst = _schluessel(_text(zs[0][2])) if zs else ""
    if erst:
        return erst
    k = _schluessel(_text(tr))
    return k or ("<bild>" if _hat_bild(tr) else ("<feld>" if _hat_ff(tr) else ""))


def _aehnlich(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _bereinigen(el) -> None:
    """Kopierter Inhalt: Textmarken, Kommentare, Änderungsverfolgung und doppelte IDs entfernen."""
    for tag in ("w:bookmarkStart", "w:bookmarkEnd", "w:commentRangeStart", "w:commentRangeEnd",
                "w:proofErr", "w:del", "w:moveFrom"):
        for e in list(el.iter(W(tag))):
            e.getparent().remove(e)
    for e in list(el.iter(W("w:commentReference"))):
        r = e.getparent()
        if r is not None and r.getparent() is not None:
            r.getparent().remove(r)
    for tag in ("w:ins", "w:moveTo"):
        for e in list(el.iter(W(tag))):
            p = e.getparent()
            i = list(p).index(e)
            for c in list(e):
                p.insert(i, c)
                i += 1
            p.remove(e)
    for e in el.iter():
        if not isinstance(e.tag, str):
            continue
        for a in (f"{{{W14_NS}}}paraId", f"{{{W14_NS}}}textId"):
            if a in e.attrib:
                del e.attrib[a]


def _beziehungen(el, alt_part, neu_part, stat: dict) -> None:
    """Bilder (und Links) des kopierten Inhalts im neuen Dokument anlegen."""
    for e in list(el.iter()):
        if not isinstance(e.tag, str):
            continue
        for attr in (f"{{{R_NS}}}embed", f"{{{R_NS}}}id", f"{{{R_NS}}}link"):
            rid = e.get(attr)
            if not rid:
                continue
            rel = alt_part.rels.get(rid)
            if rel is None:
                del e.attrib[attr]
                continue
            if rel.is_external:
                e.set(attr, neu_part.relate_to(rel.target_ref, rel.reltype, is_external=True))
            elif rel.reltype == RT.IMAGE:
                nrid, _ = neu_part.get_or_add_image(io.BytesIO(rel.target_part.blob))
                e.set(attr, nrid)
                stat["bilder"] += 1
            else:
                e.set(attr, neu_part.relate_to(rel.target_part, rel.reltype))


def _docpr_ids(body) -> None:
    n = 1
    for e in body.iter():
        if isinstance(e.tag, str) and e.tag.endswith("}docPr"):
            e.set("id", str(n))
            n += 1


def _zelle_kopieren(tc_neu, tc_alt, ctx) -> None:
    for c in list(tc_neu):
        if c.tag != W("w:tcPr"):
            tc_neu.remove(c)
    letzt = None
    for c in tc_alt:
        if c.tag == W("w:tcPr"):
            continue
        k = copy.deepcopy(c)
        _bereinigen(k)
        _beziehungen(k, ctx["alt_part"], ctx["neu_part"], ctx["stat"])
        tc_neu.append(k)
        letzt = k
    if letzt is None or letzt.tag != W("w:p"):
        tc_neu.append(etree_el("w:p"))


def etree_el(tag):
    from lxml import etree
    return etree.Element(W(tag))


def _zelle_leeren(tc) -> None:
    ps = tc.findall(W("w:p"))
    for c in list(tc):
        if c.tag not in (W("w:tcPr"),) and c is not (ps[0] if ps else None):
            tc.remove(c)
    if not ps:
        tc.append(etree_el("w:p"))
        return
    p = ps[0]
    for c in list(p):
        if c.tag != W("w:pPr"):
            p.remove(c)


def _zelle_setzen(tc, text: str) -> None:
    _zelle_leeren(tc)
    p = tc.find(W("w:p"))
    rpr = None
    ppr = p.find(W("w:pPr"))
    if ppr is not None and ppr.find(W("w:rPr")) is not None:
        rpr = copy.deepcopy(ppr.find(W("w:rPr")))
    p.append(wordsync._new_run(text, rpr))


def _ff_der_zelle(tc) -> list:
    return [f for f in wordsync.scan_complex_fields(tc) if f.kind]


def _ff_wert(f):
    v = f.get_raw()
    if isinstance(v, dict):
        return v.get("text") or ""
    return v


def _ff_setzen(f, wert) -> bool:
    k = f.kind
    if k == "text":
        f.set_text(str(wert or ""))
        return True
    if k == "dropdown":
        ents = f.entries()
        if wert in ents:
            f.set_index(ents.index(wert))
            return True
        return False
    if k == "checkbox":
        f.set_checked(bool(wert))
        return True
    return False


# ------------------------------------------------------------------ Übertragung

def _tabellen_signatur(tbl) -> str:
    trs = _zeilen(tbl)[:2]
    return _schluessel(" ".join(_text(tr) for tr in trs))[:400]


def _tabellen_zuordnen(neu_tbls, alt_tbls) -> dict[int, int]:
    paare = []
    sn = [_tabellen_signatur(t) for t in neu_tbls]
    sa = [_tabellen_signatur(t) for t in alt_tbls]
    for i, a in enumerate(sn):
        for j, b in enumerate(sa):
            s = _aehnlich(a, b) - 0.02 * abs(i - j)
            if s >= 0.5:
                paare.append((s, i, j))
    paare.sort(reverse=True)
    zu, benutzt = {}, set()
    for s, i, j in paare:
        if i in zu or j in benutzt:
            continue
        zu[i] = j
        benutzt.add(j)
    return zu


def _kurz(s: str, n: int = 70) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _bewertungsspalten(tbl) -> set[int]:
    """Gitterspalten mit Kopf „B“/„B*“ (Bewertung im jeweiligen Audit)."""
    cols = set()
    for tr in _zeilen(tbl):
        for g, span, tc in _zellen(tr):
            if re.fullmatch(r"b\*?", _norm(_text(tc))):
                cols.update(range(g, g + span))
    return cols


def _ist_platzhalter(t: str) -> bool:
    return "einfügen" in t.lower() or "insert" in t.lower()


def _zellen_paaren(tr_neu, tr_alt):
    zn, za = _zellen(tr_neu), _zellen(tr_alt)
    nach_g = {g: (span, tc) for g, span, tc in za}
    if [(g, s) for g, s, _ in zn] == [(g, s) for g, s, _ in za]:
        return [(g, tn, ta) for (g, _, tn), (_, _, ta) in zip(zn, za)]
    paare = []
    for i, (g, span, tn) in enumerate(zn):
        if g in nach_g:
            paare.append((g, tn, nach_g[g][1]))
        elif i < len(za):
            paare.append((g, tn, za[i][2]))
    return paare


def _zelle_uebernehmen(tn, ta, ctx, ort: str, modus: str) -> None:
    """modus 'anker': beschriftete Vorlagenzeile; 'daten': leere Vorlagenzeile."""
    st = ctx["stat"]
    fn = _ff_der_zelle(tn)
    if fn:
        fa = _ff_der_zelle(ta)
        alt_werte = [_ff_wert(f) for f in fa] if fa else ([_text(ta).strip()] if _text(ta).strip() else [])
        for i, f in enumerate(fn):
            if i >= len(alt_werte):
                break
            if f.name and (f.name in ctx["verwaltet"]):
                continue
            neu_w, alt_w = _ff_wert(f), alt_werte[i]
            if alt_w in ("", None, False) or neu_w == alt_w:
                continue
            if neu_w not in ("", None, False):
                ctx["abweichungen"].append({"ort": ort, "neu": _kurz(str(neu_w)), "alt": _kurz(str(alt_w))})
                continue
            if _ff_setzen(f, alt_w):
                st["felder"] += 1
                if f.name:
                    ctx["felder_erledigt"].add(f.name)
                ctx["aenderungen"].append({"ort": ort, "text": _kurz(str(alt_w))})
        return
    t_neu, t_alt = _text(tn).strip(), _text(ta).strip()
    b_neu, b_alt = _hat_bild(tn), _hat_bild(ta)
    if not t_alt and not b_alt:
        return
    if _norm(t_neu) == _norm(t_alt) and b_neu == b_alt:
        return
    if (not t_neu and not b_neu) or (modus == "anker" and (
            (_ist_platzhalter(t_neu) and not b_neu) or (t_neu and _norm(t_alt).startswith(_norm(t_neu))))):
        _zelle_kopieren(tn, ta, ctx)
        st["zellen"] += 1
        ctx["aenderungen"].append({"ort": ort, "text": _kurz(_anzeige(ta)) or "(Bild)"})
        return
    ctx["abweichungen"].append({"ort": ort, "neu": _kurz(t_neu) or "(Bild)", "alt": _kurz(t_alt) or "(Bild)"})


def _zeile_leeren_kopie(tr):
    k = copy.deepcopy(tr)
    for _, _, tc in _zellen(k):
        _zelle_leeren(tc)
    return k


def _tabelle_uebertragen(tn, ta, ctx, tnr: int, titel: str) -> dict:
    rows_n = _zeilen(tn)
    rows_a = [tr for tr in _zeilen(ta) if not _zeile_leer(tr)]
    bew = set() if ctx["bewertungen"] else _bewertungsspalten(tn)
    info = {"tabelle": tnr + 1, "titel": titel, "zugeordnet": True, "zeilen_ergaenzt": 0, "zeilen_gefuellt": 0,
            "nicht_platziert": [], "neue_abschnitte": []}

    # Abschnitte der neuen Tabelle: [Anker-Zeile|None, [leere Zeilen]]
    abschnitte = [[None, []]]
    for tr in rows_n:
        if _zeile_leer(tr):
            abschnitte[-1][1].append(tr)
        else:
            abschnitte.append([tr, []])

    p = 0          # Position in den alten Zeilen
    versatz = None  # Index-Versatz alt↔neu der letzten Zuordnung
    daten_je = {i: [] for i in range(len(abschnitte))}
    paare = {}
    for ai in range(1, len(abschnitte)):
        anker = abschnitte[ai][0]
        k = _zeilen_schluessel(anker)
        treffer = None
        best = 0.0
        for j in range(p, len(rows_a)):
            s = _aehnlich(k, _zeilen_schluessel(rows_a[j]))
            if s >= 0.8 and s > best:
                treffer, best = j, s
                if s == 1.0:
                    break
            if treffer is not None and j - treffer > 3:
                break
        if treffer is None and versatz is not None:
            j = rows_n.index(anker) + versatz
            if p <= j < len(rows_a) and len(_zellen(rows_a[j])) == len(_zellen(anker)) and (
                    _ist_platzhalter(_text(anker)) or _hat_bild(rows_a[j])):
                treffer = j
        if treffer is None:
            info["neue_abschnitte"].append(_kurz(_anzeige(anker), 50))
            continue
        daten_je[ai - 1].extend(rows_a[p:treffer])
        paare[ai] = rows_a[treffer]
        versatz = treffer - rows_n.index(anker)
        p = treffer + 1
    daten_je[len(abschnitte) - 1].extend(rows_a[p:])

    for ai, (anker, slots) in enumerate(abschnitte):
        abschnitt_titel = _kurz(_anzeige(anker), 40) if anker is not None else titel
        if ai in paare:
            for g, zn, za in _zellen_paaren(anker, paare[ai]):
                if g in bew:
                    continue
                _zelle_uebernehmen(zn, za, ctx, f"Tabelle {tnr + 1} · {abschnitt_titel}", "anker")
        daten = daten_je.get(ai, [])
        if not daten:
            continue
        if not slots:
            # Keine leeren Zeilen in der Vorlage: alte Zeile nur einfügen, wenn das Raster passt
            vorbild = anker
            for tr_a in daten:
                if vorbild is not None and [(g, s) for g, s, _ in _zellen(tr_a)] == \
                        [(g, s) for g, s, _ in _zellen(vorbild)] and len(_zellen(tr_a)) > 1:
                    neu = _zeile_leeren_kopie(vorbild)
                    vorbild.addnext(neu)
                    for g, zn, za in _zellen_paaren(neu, tr_a):
                        if g not in bew:
                            _zelle_uebernehmen(zn, za, ctx, f"Tabelle {tnr + 1} · {abschnitt_titel}", "daten")
                    vorbild = neu
                    info["zeilen_ergaenzt"] += 1
                else:
                    info["nicht_platziert"].append(_kurz(" | ".join(_anzeige(tc) for _, _, tc in _zellen(tr_a))))
            continue
        letzte = slots[-1]
        for n, tr_a in enumerate(daten):
            za = _zellen(tr_a)
            if len(za) == 1 and len(_zellen(slots[0])) > 1:
                info["nicht_platziert"].append(_kurz(_text(tr_a)) + " (Abschnitt fehlt in der neuen Vorlage)")
                continue
            if n < len(slots):
                ziel = slots[n]
            else:
                ziel = _zeile_leeren_kopie(slots[0])
                letzte.addnext(ziel)
                letzte = ziel
                info["zeilen_ergaenzt"] += 1
            for g, zn, zalt in _zellen_paaren(ziel, tr_a):
                if g in bew:
                    continue
                _zelle_uebernehmen(zn, zalt, ctx, f"Tabelle {tnr + 1} · {abschnitt_titel}", "daten")
            info["zeilen_gefuellt"] += 1
    return info


def _datum_aus(text: str) -> date | None:
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", text)
    if m:
        j = int(m.group(3))
        j = j + 2000 if j < 100 else j
        try:
            return date(j, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})[./](\d{4})\b", text)
    if m and 1 <= int(m.group(1)) <= 12:
        return date(int(m.group(2)), int(m.group(1)), 1)
    return None


def _bearbeitung(body, ctx) -> None:
    """Abschnitt „Bearbeitung“: Datum = heute, Bearbeiter/Name = Auditleiter."""
    heute = date.today().strftime("%d.%m.%Y")
    leiter = ctx["auditleiter"]
    for tbl in body.iter(W("w:tbl")):
        aktiv = False
        for tr in _zeilen(tbl):
            zs = _zellen(tr)
            t = _norm(_text(tr))
            if len(zs) == 1:
                aktiv = t.startswith("bearbeitung")
                continue
            if not aktiv or len(zs) < 2:
                continue
            label = _norm(_text(zs[0][2])).rstrip(":")
            wert = heute if label == "datum" else (leiter if label in ("bearbeiter", "name") else None)
            if not wert:
                continue
            tc = zs[1][2]
            ffs = _ff_der_zelle(tc)
            if ffs:
                f = ffs[0]
                if f.name and f.name in ctx["verwaltet"]:
                    continue
                if f.kind == "text" and _ff_wert(f) != wert:
                    f.set_text(wert)
                    ctx["aktualisiert"].append(f"Bearbeitung {label.capitalize()}: {wert}")
            elif _text(tc).strip() != wert:
                _zelle_setzen(tc, wert)
                ctx["aktualisiert"].append(f"Bearbeitung {label.capitalize()}: {wert}")


def _audit_spalte(sd: dict) -> str | None:
    """Spalte des aktuellen Audits in den Zyklus-Spalten ((Re-)Zert / ÜA 1 / ÜA 2)."""
    art = ""
    for i in range(1, 6):
        lab = f"{sd.get(f'Standard{i}', '')} {sd.get(f'Standardtext{i}', '')}".lower()
        if sd.get(f"Auditart{i}") and re.search(r"itsi|sicherheitskatalog|enwg|bnetza|27019", lab):
            art = sd[f"Auditart{i}"]
            break
    art = art or sd.get("Auditart1") or ""
    a = art.lower()
    if "1. überwachung" in a:
        return "ÜA 1"
    if "2. überwachung" in a:
        return "ÜA 2"
    if "zertifizierung" in a:
        return "(Re-)Zert"
    return None


def _verwaltete_felder(a: dict) -> set[str]:
    c = config.load()
    return set(audits.fields()) | set(c.get("abgeleitete_felder", {})) | set(audits.team_ableitung(a["stammdaten"]))


def _uebertragen(neu_doc, alt_doc, a: dict, bewertungen: bool) -> dict:
    sd = a["stammdaten"]
    ctx = {"alt_part": alt_doc.part, "neu_part": neu_doc.part, "bewertungen": bewertungen,
           "stat": {"zellen": 0, "felder": 0, "bilder": 0}, "aenderungen": [], "abweichungen": [],
           "aktualisiert": [], "hinweise": [], "felder_erledigt": set(),
           "verwaltet": _verwaltete_felder(a), "auditleiter": sd.get("Auditleiter") or ""}
    nt, at = neu_doc.tables, alt_doc.tables
    zu = _tabellen_zuordnen([t._tbl for t in nt], [t._tbl for t in at])
    tabellen = []
    for i, t in enumerate(nt):
        titel = _kurz(_anzeige(_zeilen(t._tbl)[0]) if _zeilen(t._tbl) else "", 60)
        if i not in zu:
            tabellen.append({"tabelle": i + 1, "titel": titel, "zugeordnet": False})
            continue
        tabellen.append(_tabelle_uebertragen(t._tbl, at[zu[i]]._tbl, ctx, i, titel))
    ungenutzt = [j for j in range(len(at)) if j not in zu.values()]
    for j in ungenutzt:
        if _norm(_text(at[j]._tbl)):
            ctx["hinweise"].append(f"Tabelle „{_kurz(_anzeige(_zeilen(at[j]._tbl)[0]), 50)}“ aus dem alten Dokument "
                                   f"hat keine Entsprechung in der neuen Vorlage und wurde nicht übernommen.")

    # Benannte Formularfelder außerhalb der Tabellen (gleicher Name)
    alt_ff = {}
    for f in wordsync.scan_complex_fields(alt_doc.element.body):
        if f.name and f.kind:
            alt_ff.setdefault(f.name, _ff_wert(f))
    for f in wordsync.scan_complex_fields(neu_doc.element.body):
        n = f.name
        if not n or not f.kind or n in ctx["verwaltet"] or n in ctx["felder_erledigt"] or n not in alt_ff:
            continue
        if _ff_wert(f) in ("", None, False) and alt_ff[n] not in ("", None, False):
            if _ff_setzen(f, alt_ff[n]):
                ctx["stat"]["felder"] += 1
                ctx["aenderungen"].append({"ort": f"Feld {n}", "text": _kurz(str(alt_ff[n]))})

    _bearbeitung(neu_doc.element.body, ctx)
    _docpr_ids(neu_doc.element.body)

    # Prüfungen
    hinweise = ctx["hinweise"]
    bezug = audits.wordsync.parse_date(sd.get("Von") or "") or date.today()
    for tbl in neu_doc.element.body.iter(W("w:tbl")):
        for tr in _zeilen(tbl):
            zs = _zellen(tr)
            if len(zs) >= 2 and _norm(_text(zs[0][2])).rstrip(":") == "stand":
                d = _datum_aus(_text(zs[1][2]))
                if d and (bezug - d).days > 365:
                    hinweise.append(f"„Stand“ ist vom {d.strftime('%d.%m.%Y')} und damit älter als 12 Monate – "
                                    f"bitte aktuellen Stand beim Kunden anfordern.")
                elif not _text(zs[1][2]).strip():
                    hinweise.append("„Stand“ ist leer – bitte Datum des aktuellen Stands eintragen.")
    jahres = [x for x in ctx["abweichungen"] if re.search(r"(19|20)\d\d", x["neu"] + x["alt"])]
    if jahres:
        hinweise.append(f"{len(jahres)} Kopf-/Jahresangaben unterscheiden sich zwischen altem und neuem Dokument; "
                        f"es gilt die neue Vorlage. Werte wurden positionsgleich übernommen – bitte Spalten prüfen.")
    spalte = _audit_spalte(sd)
    if spalte and any(re.search(r"üa?[12]", _norm(_text(_zeilen(t._tbl)[0]) + _text(_zeilen(t._tbl)[1]))) for t in nt
                      if len(_zeilen(t._tbl)) > 1):
        hinweise.append(f"Für dieses Audit ist die Spalte „{spalte}“ zu ergänzen (Auswahl/Anzahl im aktuellen Audit).")
    if not bewertungen and any(_bewertungsspalten(t._tbl) for t in nt):
        hinweise.append("Bewertungen (Spalte „B*“) aus dem Vorjahr wurden nicht übernommen – im aktuellen Audit neu "
                        "bewerten. (Option „Bewertungen übernehmen“ übernimmt sie als Ausgangsstand.)")
    for t in tabellen:
        if t.get("nicht_platziert"):
            hinweise.append(f"Tabelle {t['tabelle']}: {len(t['nicht_platziert'])} Zeile(n) konnten nicht zugeordnet "
                            f"werden (siehe Bericht).")
        if not t.get("zugeordnet") and t["titel"]:
            hinweise.append(f"Tabelle {t['tabelle']} „{t['titel']}“: keine passende Tabelle im alten Dokument.")
    st = ctx["stat"]
    return {"tabellen": tabellen, "hinweise": hinweise, "abweichungen": ctx["abweichungen"][:200],
            "aenderungen": ctx["aenderungen"][:400], "aktualisiert": ctx["aktualisiert"],
            "summe": {**st, "zeilen_ergaenzt": sum(t.get("zeilen_ergaenzt", 0) for t in tabellen),
                      "aenderungen": len(ctx["aenderungen"]), "abweichungen": len(ctx["abweichungen"])}}


def _pfade(audit_id: str, doc_id: int, iid: int):
    a = audits.get_audit(audit_id)
    doc = next((d for d in dokumente(audit_id) if d["id"] == doc_id), None)
    if not doc:
        raise Fehler("BNetzA-Dokument nicht gefunden.", 404)
    alt = _eintrag(audit_id, iid)
    if alt.get("dok") != doc_id:
        raise Fehler("Das alte Dokument gehört zu einem anderen BNetzA-Dokument.")
    if alt.get("fehler"):
        raise Fehler(alt["fehler"])
    if not doc["bearbeitbar"]:
        raise Fehler("Das neue Dokument ist kein .docx. Bitte in Word öffnen und als .docx speichern.")
    folder = audits.audit_folder(a)
    return a, doc, alt, folder / doc["datei"], ordner(audit_id) / alt["lesen"]


def pruefen(audit_id: str, doc_id: int, iid: int, bewertungen: bool = False) -> dict:
    """Vorschau: Übertragung im Speicher durchspielen, nichts schreiben."""
    a, doc, alt, neu_p, alt_p = _pfade(audit_id, doc_id, iid)
    bericht = _uebertragen(Document(str(neu_p)), Document(str(alt_p)), a, bewertungen)
    bericht.update(modus="pruefen", geprueft=db.now(), bewertungen=bewertungen)
    alt["bericht"] = bericht
    _speichern(audit_id, iid, alt)
    return bericht


def uebernehmen(audit_id: str, doc_id: int, iid: int, bewertungen: bool = False) -> dict:
    with audits.audit_lock(audit_id):
        a, doc, alt, neu_p, alt_p = _pfade(audit_id, doc_id, iid)
        if wordsync.lock_file(neu_p):
            raise Fehler("Das neue Dokument ist in Word geöffnet. Bitte schließen und erneut versuchen.", 409)
        folder = audits.audit_folder(a)
        mtime = neu_p.stat().st_mtime
        wd = wordsync.WordDoc(neu_p)
        bericht = _uebertragen(wd.doc, Document(str(alt_p)), a, bewertungen)
        b = wordsync.backup_file(neu_p, folder / audits.MANAGED_DIR / "sicherungen", doc["datei"])
        wd.save(expected_mtime=mtime)
        bericht.update(modus="uebernommen", uebernommen=db.now(), bewertungen=bewertungen,
                       sicherung=b.relative_to(folder).as_posix())
        alt["bericht"] = bericht
        alt["uebernommen"] = db.now()
        _speichern(audit_id, iid, alt)
        with db.tx() as con:
            db.log(con, audit_id, "BNetzA: Vorjahresdokument übertragen",
                   f"{alt['name']} → {doc['datei']} (Sicherung: {bericht['sicherung']})")
        if doc["verwaltet"]:
            try:
                bericht["sync"] = audits.sync_document(audit_id, doc_id, force=True).get("status")
            except Exception as e:  # Übertragung ist gespeichert; Sync-Fehler nur melden
                bericht["sync"] = f"Fehler: {e}"
        return bericht
