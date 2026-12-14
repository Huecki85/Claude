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
import hashlib
import io
import json
import os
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
ENDUNGEN = (".docx", ".docm", ".doc", ".dotx", ".rtf", ".odt", ".pdf")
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


def _formularnummer(s: str) -> str:
    m = re.search(r"A50[-_ ]?(\d\dF\d{3})", s or "", re.I)
    return m.group(1).upper() if m else ""


def _vermuteter_typ(audit_id: str, d: dict) -> str:
    """Um welches BNetzA-Dokument handelt es sich beim alten Dokument? (Dateiname, sonst Inhalt des Dokumentkopfs)"""
    t = _typ(d.get("name") or "")
    if t:
        return t["key"]
    if d.get("lesen"):
        try:
            doc = Document(str(ordner(audit_id) / d["lesen"]))
            kopf = " ".join(_text(t._tbl) for t in doc.tables[:2])[:3000]
            kopf += " " + " ".join(p.text for p in doc.paragraphs[:15])
            t = _typ(kopf)
            if t:
                return t["key"]
        except Exception:
            pass
    return ""


def _falsch_abgelegt(audit_id: str, d: dict, doc: dict) -> str:
    """Hinweistext, wenn das alte Dokument vermutlich zu einem anderen BNetzA-Dokument gehört, sonst ""."""
    fa, fn = _formularnummer(d.get("name") or ""), _formularnummer(doc.get("datei") or "")
    vt = d.get("typ_vermutet")
    titel = {t["key"]: t["titel"] for t in dokument_typen()}
    if fa and fn and fa != fn:
        ziel = vt if vt and vt != doc["typ"] else ""
        return (f"Das alte Dokument trägt die Formularnummer A50-{fa}, das neue A50-{fn}"
                + (f" – es gehört vermutlich zu „{titel.get(ziel, ziel)}“." if ziel else "."))
    if vt and vt != doc["typ"]:
        return f"Das alte Dokument ist vermutlich „{titel.get(vt, vt)}“, nicht „{doc['titel']}“."
    return ""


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
                    "bearbeitbar": d.get("bearbeitbar", False), "verwaltet": bool(d.get("managed")),
                    "altes_format": bool(d.get("altes_format"))})
    for x in out:
        x["zuruecksetzbar"] = bool(_erste_sicherung(audit_id, x["datei"]))
    reihen = {t["key"]: i for i, t in enumerate(dokument_typen())}
    out.sort(key=lambda x: (reihen.get(x["typ"], 99), x["datei"]))
    return out


def uebersicht(audit_id: str) -> dict:
    audits.get_audit(audit_id)
    docs = dokumente(audit_id)
    alte = _items(audit_id)
    for a in alte:
        if "typ_vermutet" not in a and not a.get("fehler"):
            a["typ_vermutet"] = _vermuteter_typ(audit_id, a)
            _speichern(audit_id, a["_id"], a)
    for d in docs:
        d["alte"] = []
        for a in alte:
            if a.get("dok") != d["id"]:
                continue
            x = {k: v for k, v in a.items() if k not in ("bericht", "ki_cache")} | {"hat_bericht": bool(a.get("bericht"))}
            x["falsch"] = _falsch_abgelegt(audit_id, a, d)
            ziel = next((o for o in docs if o["typ"] == a.get("typ_vermutet") and o["id"] != d["id"]), None)
            if x["falsch"] and ziel:
                x["ziel"] = {"id": ziel["id"], "titel": ziel["titel"]}
            d["alte"].append(x)
    return {"dokumente": docs, "konverter": konverter_name()}


def verschieben(audit_id: str, iid: int, doc_id: int) -> dict:
    """Altes Dokument einem anderen BNetzA-Dokument zuordnen (z. B. wenn es im falschen Feld abgelegt wurde)."""
    d = _eintrag(audit_id, iid)
    ziel = next((x for x in dokumente(audit_id) if x["id"] == doc_id), None)
    if not ziel:
        raise Fehler("BNetzA-Dokument nicht gefunden.", 404)
    d["dok"] = doc_id
    d.pop("bericht", None)
    _speichern(audit_id, iid, d)
    with db.tx() as con:
        db.log(con, audit_id, "BNetzA: altes Dokument verschoben", f"{d.get('name', '')} → {ziel['titel']}")
    return {"ok": True}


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


def _automatisch_umwandeln(audit_id: str, doc: dict) -> None:
    """Neues Dokument im alten Word-Format (.doc mit Endung .docx) automatisch in ein echtes .docx umwandeln
    (Wunsch Ben, 14.12.2026; das Original wird vorher unter .auditmanager/sicherungen gesichert)."""
    from . import pdfexport
    try:
        r = pdfexport.in_docx_umwandeln(audit_id, doc["id"])
    except audits.Fehler as e:
        raise Fehler(f"Das neue Dokument ist im alten Word-Format (.doc) und konnte nicht automatisch in .docx "
                     f"umgewandelt werden: {e}", 409, {"umwandeln": True})
    doc["altes_format"] = False
    doc["umwandlung_hinweis"] = r.get("hinweis") or ""


def ablegen(audit_id: str, doc_id: int, dateien: list[dict]) -> dict:
    import base64
    ziel_doc = next((d for d in dokumente(audit_id) if d["id"] == doc_id), None)
    if not ziel_doc:
        raise Fehler("BNetzA-Dokument nicht gefunden.", 404)
    umgewandelt = ""
    if ziel_doc.get("altes_format"):
        try:
            _automatisch_umwandeln(audit_id, ziel_doc)
            umgewandelt = (f"„{ziel_doc['datei']}“ war im alten Word-Format und wurde in .docx umgewandelt (Original gesichert). "
                           + ziel_doc.get("umwandlung_hinweis", "")).strip()
        except Fehler as e:
            umgewandelt = str(e)
    neu, abgelehnt = [], []
    for f in dateien:
        name = Path(str(f.get("name") or "dokument")).name
        ext = Path(name).suffix.lower()
        if ext not in ENDUNGEN or name.startswith("~$"):
            abgelehnt.append({"name": name, "grund": "Nur Word- oder PDF-Dokumente"})
            continue
        sub = ordner(audit_id) / uuid.uuid4().hex
        sub.mkdir()
        orig = sub / name
        with open(orig, "xb") as fh:
            fh.write(base64.b64decode(f.get("daten") or ""))
        d = {"dok": doc_id, "name": name, "datei": f"{sub.name}/{name}", "abgelegt": db.now()}
        _lesefassung(audit_id, d)
        d["typ_vermutet"] = _vermuteter_typ(audit_id, d)
        with db.tx() as con:
            pos = con.execute("SELECT COALESCE(MAX(position),0)+1 FROM items WHERE audit_id=? AND kind=?",
                              (audit_id, KIND)).fetchone()[0]
            cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) "
                              "VALUES (?,?,?,?,?,?)", (audit_id, KIND, db.j(d), pos, db.now(), db.now()))
            db.log(con, audit_id, "BNetzA: altes Dokument abgelegt", name)
        neu.append(cur.lastrowid)
    return {"neu": neu, "abgelehnt": abgelehnt, "umgewandelt": umgewandelt}


def _lesefassung(audit_id: str, d: dict) -> dict:
    """Lesbare .docx-Fassung des alten Dokuments erzeugen (PDF/.doc → docx). Fehler landen in d["fehler"]."""
    base = ordner(audit_id)
    orig = base / d["datei"]
    ext = orig.suffix.lower()
    for k in ("fehler", "lesen", "umgewandelt", "pdf_info"):
        d.pop(k, None)
    try:
        if ext in (".docx", ".docm", ".dotx") and not wordsync.ist_altes_word(orig):
            d["lesen"] = d["datei"]
        else:
            conv_dir = orig.parent / "umgewandelt"
            if conv_dir.exists():  # früherer Versuch: beiseitelegen statt löschen
                conv_dir.rename(orig.parent / f"umgewandelt-{datetime.now().strftime('%Y%m%d%H%M%S%f')}")
            conv_dir.mkdir()
            if ext == ".pdf":
                p, info = _pdf_zu_docx(orig, conv_dir)
                d["umgewandelt"], d["pdf_info"] = "PDF-Auswertung", info
            else:
                p, d["umgewandelt"] = _zu_docx(orig, conv_dir)
            d["lesen"] = p.relative_to(base).as_posix()
        Document(str(base / d["lesen"]))  # lesbar?
    except Fehler as e:
        d["fehler"] = str(e)
    except (ImportError, OSError) as e:
        if "incompatible architecture" in str(e) or "mach-o" in str(e):
            d["fehler"] = ("Die Python-Bibliotheken passen nicht zur Prozessorarchitektur dieses Macs (Apple Silicon / "
                           "Intel). Bitte scripts/mac_app_installieren.sh im Terminal erneut ausführen und die App neu "
                           "starten – danach „Prüfen“ erneut klicken.")
        else:
            d["fehler"] = f"Dokument konnte nicht gelesen werden: {e}"
    except Exception as e:
        d["fehler"] = f"Dokument konnte nicht gelesen werden: {e}"
    return d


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


# ------------------------------------------------------------------ PDF → Lese-Dokument

def _zeilen_text(t: str | None) -> str:
    """PDF-Zeilenumbrüche (Layout) zu Fließtext; Aufzählungen bleiben eigene Absätze."""
    if not t:
        return ""
    out = ""
    for z in t.split("\n"):
        z = z.strip()
        if not z:
            continue
        if not out:
            out = z
        elif re.match(r"^[•\-–▪]\s", z):
            out += "\n" + z
        elif out.endswith("-") and z[:1].islower() and not out.endswith(" -"):
            out = out[:-1] + z
        elif out.endswith("-") and not out.endswith(" -"):
            out += z
        else:
            out += " " + z
    return out


def _pdf_tabellen(pdf) -> list[dict]:
    """Tabellen aller Seiten; Kopfzeilen-Tabellen (Seitenkopf) weg, seitenübergreifende Tabellen zusammengefügt."""
    roh = []
    for pno, page in enumerate(pdf.pages):
        h = float(page.height)
        tabs = page.find_tables()
        for t in tabs:
            x0, top, x1, bottom = t.bbox
            if bottom < 0.13 * h:  # Seitenkopf
                continue
            if any(u is not t and u.bbox[0] <= x0 + 2 and u.bbox[1] <= top + 2 and u.bbox[2] >= x1 - 2
                   and u.bbox[3] >= bottom - 2 and (u.bbox[2] - u.bbox[0]) * (u.bbox[3] - u.bbox[1]) > (x1 - x0) * (bottom - top)
                   for u in tabs):
                continue  # in einer Zelle einer anderen Tabelle (Text steckt schon in der äußeren Tabelle)
            rows = []
            for r in t.rows:
                rows.append([tuple(c) if c else None for c in r.cells])
            texte = t.extract()
            roh.append({"seite": pno, "page": page, "top": top, "bottom": bottom, "h": h, "x0": x0, "x1": x1,
                        "zellen": rows, "texte": texte, "ncol": max((len(r) for r in rows), default=0)})
    # auf mehreren Seiten gleich → Kopf-/Fußbereich
    sig = {}
    for t in roh:
        k = repr(t["texte"])
        sig.setdefault(k, set()).add(t["seite"])
    roh = [t for t in roh if len(sig[repr(t["texte"])]) < 2]
    # Seitenumbruch: letzte Tabelle unten auf der Seite + erste Tabelle oben auf der nächsten Seite, gleiche Breite
    letzte, erste = {}, {}
    for nr, t in enumerate(roh):
        t["nr"] = nr
        erste.setdefault(t["seite"], t)
        letzte[t["seite"]] = t
    out = []
    for t in roh:
        v = out[-1] if out else None
        if v:
            vt = v["teile"][-1]
            if (letzte.get(vt["seite"])["nr"] == vt["nr"] and erste.get(t["seite"]) is t
                    and t["seite"] == vt["seite"] + 1 and t["top"] < 0.3 * t["h"]
                    and (t["ncol"] == vt["ncol"] or len([x for x in (t["texte"][0] if t["texte"] else []) if x]) > 1)
                    and abs(t["x0"] - vt["x0"]) < 6 and abs(t["x1"] - vt["x1"]) < 6):
                kopf = v["teile"][0]["texte"]
                a0 = _norm(" ".join(x or "" for x in (kopf[0] if kopf else [])))
                b0 = _norm(" ".join(x or "" for x in (t["texte"][0] if t["texte"] else [])))
                r0 = [x for x in (t["texte"][0] if t["texte"] else []) if x]
                if (a0 != b0 and _aehnlich(a0, b0) >= 0.6) or (
                        len(r0) == 1 and re.match(r"^\d+(\.\d+)*\.?\s+\S", r0[0] or "")):
                    out.append({"ncol": t["ncol"], "teile": [t]})  # ähnliche, aber andere Kopfzeile: neue Tabelle
                    continue
                n = 0
                while n < len(t["texte"]) and n < len(kopf) and t["texte"][n] == kopf[n]:
                    n += 1  # in Word wiederholte Kopfzeilen
                v["teile"].append({**t, "zellen": t["zellen"][n:], "texte": t["texte"][n:]})
                continue
        out.append({"ncol": t["ncol"], "teile": [t]})
    return out


def _spalten_normalisieren(zeilen):
    """Tabellen mit Kopfzeile: Zellen den Spalten der Kopfzeile zuordnen (PDF-Linien erzeugen oft
    Schein-Spalten). Ergebnis: eine Kopfzeile mit den Spaltenbezeichnungen, Datenzeilen in diesen Spalten."""
    alle = [c for _, zr in zeilen for c, _ in zr]
    if not alle:
        return zeilen
    tx0, tx1 = min(c[0] for c in alle), max(c[2] for c in alle)
    breite = tx1 - tx0

    def voll(zr):
        return len(zr) == 1 and (zr[0][0][2] - zr[0][0][0]) >= 0.85 * breite
    if voll(zeilen[0][1]):
        return zeilen
    k = next((i for i, (_, zr) in enumerate(zeilen) if voll(zr)), 1)
    k = max(1, min(k, 4))

    def fortsetzung(zr):
        """Zeile setzt die Kopfzeile fort (im PDF umbrochener Kopftext wie „Zert.“ / „2024“ unter „(Re-)“):
        erste Spalte leer, nur wenige kurze Texte."""
        if not zr or voll(zr):
            return False
        texte = [t for _, t in zr if (t or "").strip()]
        n_kopf = max(len(zeilen[0][1]), len(zr))
        links_belegt = any((t or "").strip() and c[0] <= tx0 + 0.15 * breite for c, t in zr)
        return 0 < len(texte) <= max(1, n_kopf // 3) and all(len(t.strip()) <= 15 for t in texte) and not links_belegt
    while k < min(len(zeilen) - 1, 6) and fortsetzung(zeilen[k][1]):
        k += 1
    bereiche = []
    for _, zr in zeilen[:k]:
        for c, t in zr:
            if (c[2] - c[0]) < 8 or not (t or "").strip():
                continue
            for b in bereiche:
                ov = min(b[1], c[2]) - max(b[0], c[0])
                if ov > 0.5 * min(b[1] - b[0], c[2] - c[0]):
                    b[0], b[1] = min(b[0], c[0]), max(b[1], c[2])
                    b[2].append(t)
                    break
            else:
                bereiche.append([c[0], c[2], [t]])
    daten_n = sorted(len(zr) for _, zr in zeilen[k:] if not voll(zr))
    if len(bereiche) < 2 or (daten_n and daten_n[len(daten_n) // 2] > len(bereiche)):
        return zeilen  # Kopfzeile beschreibt nicht alle Spalten (z. B. Kapitel-Listen) → Raster beibehalten
    bereiche.sort(key=lambda b: b[0])
    for i in range(len(bereiche) - 1):  # lückenlos
        mitte = (bereiche[i][1] + bereiche[i + 1][0]) / 2
        bereiche[i][1], bereiche[i + 1][0] = mitte, mitte
    bereiche[0][0], bereiche[-1][1] = tx0, tx1

    def bereich(c):
        cx = (c[0] + c[2]) / 2
        for i, b in enumerate(bereiche):
            if b[0] - 1 <= cx <= b[1] + 1:
                return i
        return min(range(len(bereiche)), key=lambda i: abs((bereiche[i][0] + bereiche[i][1]) / 2 - cx))
    teil0 = zeilen[0][0]
    top, bot = zeilen[0][1][0][0][1], zeilen[k - 1][1][0][0][3]
    out = [(teil0, [((b[0], top, b[1], bot), "\n".join(x for x in b[2] if x)) for b in bereiche])]
    for teil, zr in zeilen[k:]:
        if voll(zr):
            out.append((teil, zr))
            continue
        neu = {}
        for c, t in zr:
            i = bereich(c)
            if i in neu:
                (pc, pt) = neu[i]
                neu[i] = ((pc[0], min(pc[1], c[1]), pc[2], max(pc[3], c[3])), " ".join(x for x in (pt, t) if x))
            else:
                neu[i] = ((bereiche[i][0], c[1], bereiche[i][1], c[3]), t)
        out.append((teil, [neu[i] for i in sorted(neu)]))
    return out


def _scheinspalten_entfernen(zeilen):
    """Zellgrenzen, die nur in einer einzigen Zeile vorkommen (z. B. Schattierungs-Kanten im PDF), zusammenfassen."""
    if len(zeilen) < 3:
        return zeilen
    from collections import Counter
    haeufig = Counter(round(c[0]) for _, zr in zeilen for c, _ in zr)

    def selten(x):
        return sum(v for k, v in haeufig.items() if abs(k - x) <= 3) <= 1
    out = []
    for teil, zr in zeilen:
        neu = []
        for c, t in zr:
            if neu and selten(c[0]):
                (pc, pt) = neu[-1]
                pt, t = pt or "", t or ""
                fuge = "" if (pt[-1:].isalnum() and t[:1].islower()) else (" " if pt and t else "")
                neu[-1] = ((pc[0], pc[1], c[2], max(pc[3], c[3])), pt + fuge + t)
            else:
                neu.append((c, t))
        out.append((teil, neu))
    return out


def _pdf_bild(page, bbox) -> bytes | None:
    x0, top, x1, bottom = bbox
    for im in page.images:
        if im["x0"] >= x0 - 2 and im["x1"] <= x1 + 2 and im["top"] >= top - 2 and im["bottom"] <= bottom + 2:
            if (im["x1"] - im["x0"]) < 15 or (im["bottom"] - im["top"]) < 15:
                continue
            try:
                b = (max(im["x0"], 0), max(im["top"], 0), min(im["x1"], page.width), min(im["bottom"], page.height))
                pil = page.crop(b).to_image(resolution=200).original
                bio = io.BytesIO()
                pil.save(bio, "PNG")
                return bio.getvalue(), (b[2] - b[0])
            except Exception:
                return None
    return None


def _pdf_zu_docx(src: Path, ziel_ordner: Path) -> tuple[Path, dict]:
    """PDF (z. B. Vorjahresausdruck) → Lese-docx aus den erkannten Tabellen. Nur zum Übertragen gedacht."""
    import pdfplumber
    from docx.shared import Pt
    out = ziel_ordner / (src.stem + ".docx")
    doc = Document()
    n_tab = n_bild = 0
    with pdfplumber.open(str(src)) as pdf:
        if not any((p.extract_text() or "").strip() for p in pdf.pages[:5]):
            raise Fehler("Das PDF enthält keinen auslesbaren Text (vermutlich ein Scan). Bitte das Word-Dokument "
                         "ablegen oder das PDF vorher mit Texterkennung (OCR) speichern.")
        for tab in _pdf_tabellen(pdf):
            zeilen = [(teil, [(c, tr[ci] if ci < len(tr) else "") for ci, c in enumerate(zr) if c])
                      for teil in tab["teile"] for zr, tr in zip(teil["zellen"], teil["texte"])]
            if not zeilen:
                continue
            zeilen = _spalten_normalisieren(_scheinspalten_entfernen(zeilen))
            xs = sorted({round(c[0]) for _, zr in zeilen for c, _ in zr})
            grenzen = []
            for x in xs:
                if not grenzen or x - grenzen[-1] > 3:
                    grenzen.append(x)
            ncol = max(len(grenzen), 1)
            rechts = max(c[2] for _, zr in zeilen for c, _ in zr)
            dt = doc.add_table(rows=0, cols=ncol)
            dt.style = doc.styles["Table Grid"]
            for i, gc in enumerate(dt._tbl.tblGrid.findall(W("w:gridCol"))):
                x1 = grenzen[i + 1] if i + 1 < ncol else rechts
                gc.set(W("w:w"), str(max(int((x1 - grenzen[i]) * 20), 100)))
            for teil, zr in zeilen:
                row = dt.add_row()
                belegt = set()
                for c, roh_text in zr:
                    g0 = min(range(ncol), key=lambda i: abs(grenzen[i] - c[0]))
                    g1 = g0
                    while g1 + 1 < ncol and grenzen[g1 + 1] < c[2] - 3:
                        g1 += 1
                    if any(g in belegt for g in range(g0, g1 + 1)):
                        continue
                    belegt.update(range(g0, g1 + 1))
                    zelle = row.cells[g0] if g0 == g1 else row.cells[g0].merge(row.cells[g1])
                    text = _zeilen_text(roh_text)
                    absaetze = text.split("\n") if text else [""]
                    zelle.paragraphs[0].text = absaetze[0]
                    for a in absaetze[1:]:
                        zelle.add_paragraph(a)
                    bild = _pdf_bild(teil["page"], c)
                    if bild:
                        daten, breite = bild
                        zelle.paragraphs[-1].add_run().add_picture(io.BytesIO(daten), width=Pt(breite))
                        n_bild += 1
            n_tab += 1
            doc.add_paragraph("")
    if not n_tab:
        raise Fehler("Im PDF wurden keine Tabellen erkannt. Bitte das Word-Dokument ablegen.")
    with open(out, "xb") as fh:
        doc.save(fh)
    return out, {"tabellen": n_tab, "bilder": n_bild}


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


def _titel_schluessel(tbl) -> str:
    trs = _zeilen(tbl)
    if not trs:
        return ""
    t = _norm(_text(trs[0]))
    t = re.sub(r"^\s*\d+(\.\d+)*\.?\s*", "", t)  # Nummerierung
    return _schluessel(t)[:200]


def _tabellen_zuordnen(neu_tbls, alt_tbls) -> dict[int, int]:
    paare = []
    sn = [_tabellen_signatur(t) for t in neu_tbls]
    sa = [_tabellen_signatur(t) for t in alt_tbls]
    tn = [_titel_schluessel(t) for t in neu_tbls]
    ta = [_titel_schluessel(t) for t in alt_tbls]
    for i, a in enumerate(sn):
        for j, b in enumerate(sa):
            s = _aehnlich(a, b)
            # Titelzeile allein vergleichen (Nummerierung „1.3.“/„1.3“, Zusätze wie „/ georeferenzierte Darstellung“
            # oder Platzhaltertexte der Vorlage sollen die Zuordnung nicht verhindern)
            x, y = tn[i], ta[j]
            if len(x) >= 8 and len(y) >= 8:
                st = _ueberschrift_aehnlich(x, y)
                kurz, lang = sorted((x, y), key=len)
                if len(kurz) >= 12 and lang.startswith(kurz):
                    st = max(st, 0.85)
                s = max(s, st)
            s -= 0.15 * abs(i / max(len(sn), 1) - j / max(len(sa), 1))
            if s >= 0.5:
                paare.append((s, i, j))
    paare.sort(key=lambda x: (-round(x[0], 1), x[2], x[1]))  # bei Gleichstand: erste (oberste) alte Tabelle
    zu, benutzt = {}, set()
    for s, i, j in paare:
        if i in zu or j in benutzt:
            continue
        zu[i] = j
        benutzt.add(j)
    return zu


def _ist_ueberschrift(tr) -> bool:
    zs = [tc for _, _, tc in _zellen(tr) if _norm(_text(tc))]
    return len(zs) == 1 and bool(re.match(r"^\d+(\.\d+)*\s+\S", _anzeige(zs[0])))


_LEER_TBL = None  # Platzhalter für bereits verwendete Tabellen (siehe _fortsetzungen)


def _fortsetzungen(zu: dict[int, int], alt_tbls) -> dict[int, list[int]]:
    """Nicht zugeordnete alte Tabellen direkt hinter einer zugeordneten = Fortsetzung über einen Seitenumbruch
    (typisch bei PDF). Beginnt die Tabelle mit einer nummerierten Überschrift, ist es eine eigene Tabelle."""
    benutzt = set(zu.values())
    out = {}
    for j in sorted(benutzt):
        k = j + 1
        while k < len(alt_tbls) and k not in benutzt and alt_tbls[k] is not None:
            rows = [tr for tr in _zeilen(alt_tbls[k]) if not _zeile_leer(tr)]
            if rows and _ist_ueberschrift(rows[0]):
                break
            out.setdefault(j, []).append(k)
            k += 1
    return out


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


def _spalten_pos(tr) -> list[float] | None:
    """Kumulierte relative Spaltenpositionen (0…1) aus tblGrid."""
    tbl = tr.getparent()
    grid = tbl.find(W("w:tblGrid")) if tbl is not None else None
    if grid is None:
        return None
    ws = [int(g.get(W("w:w")) or 0) for g in grid.findall(W("w:gridCol"))]
    if not ws or not sum(ws):
        return None
    pos, x = [0.0], 0
    for w in ws:
        x += w
        pos.append(x / sum(ws))
    return pos


def _zellen_paaren(tr_neu, tr_alt):
    zn, za = _zellen(tr_neu), _zellen(tr_alt)
    if len(zn) == len(za):
        return [(g, tn, ta) for (g, _, tn), (_, _, ta) in zip(zn, za)]
    pn, pa = _spalten_pos(tr_neu), _spalten_pos(tr_alt)
    paare = []
    if pn and pa and len(pn) > max(g + s for g, s, _ in zn) and len(pa) > max(g + s for g, s, _ in za):
        # unterschiedliche Zellaufteilung: über die horizontale Lage zuordnen
        for g, span, tn in zn:
            x0, x1 = pn[g], pn[g + span]
            best, bv = None, 0.0
            for ga, sa, ta in za:
                y0, y1 = pa[ga], pa[ga + sa]
                ov = max(0.0, min(x1, y1) - max(x0, y0)) / max(min(x1 - x0, y1 - y0), 1e-6)
                if ov > bv:
                    best, bv = ta, ov
            if best is not None and bv >= 0.6:
                paare.append((g, tn, best))
        return paare
    nach_g = {g: tc for g, _, tc in za}
    for i, (g, span, tn) in enumerate(zn):
        if g in nach_g:
            paare.append((g, tn, nach_g[g]))
        elif i < len(za):
            paare.append((g, tn, za[i][2]))
    return paare


def _woerter(t: str) -> list[str]:
    return re.findall(r"\w{4,}", (t or "").replace("\u00ad", "").replace("-", "").lower())


def _ist_vorlagentext(t: str, ctx) -> bool:
    """Besteht der Text (fast) nur aus Wörtern der Vorlagentabelle? Dann ist es kein ausgefüllter Inhalt."""
    k = _ohne_trenner(t)
    if len(k) >= 14 and k in ctx.get("vorlage_kette", ""):
        return True
    w = _woerter(t)
    if len(w) < 3:
        return False
    kette = ctx.get("vorlage_kette", "")
    return sum(x in kette for x in w) / len(w) >= 0.85


def _ohne_trenner(s: str) -> str:
    return re.sub(r"[\s\-‐\u00ad]+", "", s or "").lower()


def _rest_nach_label(alt: str, label: str) -> str:
    """Text nach dem Vorlagen-Label (Leerraum wird beim Vergleich ignoriert)."""
    ziel = _norm(label)
    n = 0
    for i, ch in enumerate(alt):
        if not ch.isspace():
            if n == len(ziel):
                return alt[i:].strip()
            n += 1
    return ""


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
    if b_neu == b_alt and t_neu and re.sub(r"^[\d.\s]+", "", _norm(t_neu)) and \
            re.sub(r"^[\d.\s]+", "", _norm(t_neu)) == re.sub(r"^[\d.\s]+", "", _norm(t_alt)):
        return  # nur andere Nummerierung („1.2. Bearbeitung“ ↔ „Bearbeitung“)
    if ctx.get("pdf") and not b_alt and (_ist_vorlagentext(t_alt, ctx) or
                                         (len(_ohne_trenner(t_alt)) >= 4 and _ohne_trenner(t_alt) in _ohne_trenner(t_neu)) or
                                         (_aehnlich(_ohne_trenner(t_neu), _ohne_trenner(t_alt)) >= 0.9
                                          and re.findall(r"\d+", t_neu) == re.findall(r"\d+", t_alt))):
        return  # Text der Vorlage (im PDF nur anders umbrochen/angeordnet) – kein Inhalt
    if ctx.get("pdf") and modus == "anker" and t_neu and not b_neu and \
            _aehnlich(_ohne_trenner(t_alt)[:len(_ohne_trenner(t_neu))], _ohne_trenner(t_neu)) >= 0.9 \
            and all(d in t_alt for d in re.findall(r"\d+", t_neu)) and not _ist_platzhalter(t_neu):
        rest = _rest_nach_label(t_alt, t_neu)
        if rest:
            p = copy.deepcopy(tn.findall(W("w:p"))[-1])
            for c in list(p):
                if c.tag != W("w:pPr"):
                    p.remove(c)
            p.append(wordsync._new_run(rest))
            tn.append(p)
            st["zellen"] += 1
            ctx["aenderungen"].append({"ort": ort, "text": _kurz(rest)})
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


def _zeilen_aehnlich(a: str, b: str) -> float:
    """Ähnlichkeit zweier Zeilenschlüssel; andere Nummerierung („1.3.“/„1.3“) und Zusätze am Ende einer Überschrift
    („… / georeferenzierte Darstellung“) zählen wenig."""
    s = _aehnlich(a, b)
    if s >= 0.8:
        return s
    x, y = (re.sub(r"^\s*[\d#]+(\.[\d#]+)*\.?\s*", "", v) for v in (a, b))
    if x != a or y != b:
        s = max(s, _aehnlich(x, y))
    kurz, lang = sorted((x, y), key=len)
    if len(kurz) >= 12 and lang.startswith(kurz):
        s = max(s, 0.85)
    return s


def _tabelle_uebertragen(tn, alt_tbls, ctx, tnr: int, titel: str) -> dict:
    rows_n = _zeilen(tn)
    rows_a = [tr for tr in _zeilen(alt_tbls[0]) if not _zeile_leer(tr)]
    kopf = [_zeilen_schluessel(tr) for tr in rows_a[:4]]
    for ta in alt_tbls[1:]:
        rs = [tr for tr in _zeilen(ta) if not _zeile_leer(tr)]
        n = 0
        while n < len(rs) and n < len(kopf) and _zeilen_schluessel(rs[n]) == kopf[n]:
            n += 1  # wiederholte Kopfzeilen nach Seitenumbruch
        rs = rs[n:]
        if rs and rows_a and not _norm(_text(_zellen(rs[0])[0][2])) and len(_zellen(rs[0])) == len(_zellen(rows_a[-1])):
            # über den Seitenumbruch geteilte Zeile: Zellinhalte an die vorige Zeile anhängen
            for (_, _, vor), (_, _, nach) in zip(_zellen(rows_a[-1]), _zellen(rs[0])):
                for c in nach:
                    if c.tag == W("w:p") and (_norm(_text(c)) or _hat_bild(c)):
                        vor.append(copy.deepcopy(c))
            rs = rs[1:]
        rows_a.extend(rs)
    bew = set() if ctx["bewertungen"] else _bewertungsspalten(tn)
    ctx["vorlage_woerter"] = set(_woerter(" ".join(_text(p) for p in tn.iter(W("w:p")))))
    ctx["vorlage_kette"] = _ohne_trenner(_text(tn).replace("\u00ad", ""))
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
            s = _zeilen_aehnlich(k, _zeilen_schluessel(rows_a[j]))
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
        if ctx.get("pdf"):  # Zeilen nur aus Vorlagentext (z. B. aufgelöste innere Tabellen im PDF) ignorieren
            daten = [tr for tr in daten if _hat_bild(tr) or not (_ist_vorlagentext(_anzeige(tr), ctx) or all(
                _ist_vorlagentext(_anzeige(tc), ctx) or not _norm(_text(tc)) for _, _, tc in _zellen(tr)))]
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
                    ctx.setdefault("rest_zeilen", []).append((abschnitt_titel, tr_a))
            continue
        letzte = slots[-1]
        for n, tr_a in enumerate(daten):
            za = _zellen(tr_a)
            if len(za) == 1 and len(_zellen(slots[0])) > 1:
                info["nicht_platziert"].append(_kurz(_text(tr_a)) + " (Abschnitt fehlt in der neuen Vorlage)")
                ctx.setdefault("rest_zeilen", []).append(("", tr_a))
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


def _ist_abschnitt_zeile(tr) -> bool:
    zs = _zellen(tr)
    return len(zs) == 1 and bool(_norm(_text(tr)))


def _label_schluessel(s: str) -> str:
    return re.sub(r"(19|20)\d\d", "", _ohne_trenner(s)).strip(".:")


def _ueberschrift_aehnlich(a: str, b: str) -> float:
    """Ähnlichkeit zweier Abschnittsüberschriften; Klammerzusätze („(Gelände, Gebäude …)“) zählen weniger."""
    s = _aehnlich(a, b)
    ka, kb = re.sub(r"\(.*?\)?$|\(.*?\)", "", a), re.sub(r"\(.*?\)?$|\(.*?\)", "", b)
    if len(ka) >= 5 and len(kb) >= 5:
        s = max(s, _aehnlich(ka, kb) * 0.95)
    return s


def _spalten_labels(tbl) -> list[tuple[int, int, str]]:
    """(Gitterbeginn, Breite, Spaltenkopf) der ersten Zeile."""
    rows = _zeilen(tbl)
    return [(g, sp, _anzeige(tc)) for g, sp, tc in _zellen(rows[0])] if rows else []


def _spaltenzuordnung(neu_tbl, slot_tr, alt_tbl, alt_tr) -> list[int | None]:
    """Je Zelle der neuen Datenzeile: Index der passenden Zelle in der alten Zeile (über die Spaltenköpfe)."""
    zn, za = _zellen(slot_tr), _zellen(alt_tr)
    if len(zn) == len(za):
        return list(range(len(zn)))

    def label(kopf, g):
        for kg, ks, t in kopf:
            if kg <= g < kg + ks:
                return _label_schluessel(t)
        return ""
    kn, ka = _spalten_labels(neu_tbl), _spalten_labels(alt_tbl)
    ln = [label(kn, g) for g, _, _ in zn]
    la = [label(ka, g) for g, _, _ in za]
    paare = sorted(((max(_aehnlich(a, b), 0.9 if a and b and (a.startswith(b) or b.startswith(a)) else 0), i, j)
                    for i, a in enumerate(ln) for j, b in enumerate(la) if i and j), reverse=True)
    out: list[int | None] = [None] * len(zn)
    out[0] = 0
    benutzt = {0}
    for sc, i, j in paare:
        if sc < 0.5 or out[i] is not None or j in benutzt:
            continue
        out[i] = j
        benutzt.add(j)
    return out


def _abschnitte_uebertragen(neu_tbls, alt_tbls, ctx) -> tuple[dict[int, dict], set[int]]:
    # Abschnitte der neuen Vorlage
    abschnitte = []
    for i, t in enumerate(neu_tbls):
        rows = _zeilen(t)
        for k, tr in enumerate(rows):
            if k == 0 or not _ist_abschnitt_zeile(tr):
                continue
            slots = []
            for tr2 in rows[k + 1:]:
                if not _zeile_leer(tr2):
                    break
                slots.append(tr2)
            if slots:
                abschnitte.append({"tbl": i, "titel": _anzeige(tr), "key": _label_schluessel(_anzeige(tr)),
                                   "slots": slots, "kontext": set(_woerter(_anzeige(rows[0])))})
    if not abschnitte:
        return {}, set()
    keys = [x["key"] for x in abschnitte]

    def ist_ueberschrift(tr):
        zs = _zellen(tr)
        if not zs or any(_norm(_text(tc)) for _, _, tc in zs[1:]):
            return None
        k = _label_schluessel(_anzeige(zs[0][2]))
        best = max(((_ueberschrift_aehnlich(k, x), x) for x in keys), default=(0, None))
        return k if best[0] >= 0.8 else None
    # Blöcke im alten Dokument: Überschrift + folgende Zeilen
    bloecke = []
    for j, t in enumerate(alt_tbls):
        rows = [tr for tr in _zeilen(t) if not _zeile_leer(tr)]
        if not rows:
            continue
        kontext = set(_woerter(_anzeige(rows[0])))
        akt = None
        for tr in rows[1:]:
            k = ist_ueberschrift(tr)
            if k is not None:
                akt = {"tbl": j, "titel": _anzeige(tr), "key": k, "zeilen": [], "kontext": kontext}
                bloecke.append(akt)
            elif akt is not None:
                akt["zeilen"].append(tr)
    if not bloecke:
        return {}, set()
    # Zuordnung: Überschrift ähnlich + Kontext (z. B. „kritisch“/„hoch“) der Tabellenkopfzeile
    paare = []
    for bi, b in enumerate(bloecke):
        for ai, x in enumerate(abschnitte):
            h = _ueberschrift_aehnlich(b["key"], x["key"])
            if h < 0.8:
                continue
            u = b["kontext"] | x["kontext"]
            jac = len(b["kontext"] & x["kontext"]) / len(u) if u else 0
            paare.append((h + 0.5 * jac, bi, ai))
    paare.sort(key=lambda p: (-p[0], p[1], p[2]))
    zu_b, zu_a = {}, set()
    for sc, bi, ai in paare:
        if bi in zu_b or ai in zu_a:
            continue
        zu_b[bi] = ai
        zu_a.add(ai)
    info = {x["tbl"]: {"zugeordnet": True, "zeilen_gefuellt": 0, "zeilen_ergaenzt": 0, "nicht_platziert": [],
                       "neue_abschnitte": []} for x in abschnitte}
    benutzt, kopf_geprueft = set(), set()
    for bi, b in enumerate(bloecke):
        daten = [tr for tr in b["zeilen"] if not _zeile_leer(tr)]
        if ctx.get("pdf"):
            ctx["vorlage_kette"] = _ohne_trenner(_text(neu_tbls[abschnitte[zu_b[bi]]["tbl"]] if bi in zu_b
                                                       else neu_tbls[0]).replace("\u00ad", ""))
            daten = [tr for tr in daten if _hat_bild(tr) or not _ist_vorlagentext(_anzeige(tr), ctx)]
        if bi not in zu_b:
            if daten:
                ziel = info[abschnitte[0]["tbl"]]
                ziel["nicht_platziert"].append(f"Abschnitt „{_kurz(b['titel'], 40)}“ ({len(daten)} Zeilen) – "
                                               f"kein passender Abschnitt in der neuen Vorlage")
                ctx.setdefault("rest_zeilen", []).extend((b["titel"], tr) for tr in daten)
            continue
        benutzt.add(b["tbl"])
        x = abschnitte[zu_b[bi]]
        tbl = neu_tbls[x["tbl"]]
        if (x["tbl"], b["tbl"]) not in kopf_geprueft:
            kopf_geprueft.add((x["tbl"], b["tbl"]))
            _kopf_abweichungen(tbl, alt_tbls[b["tbl"]], ctx, f"Tabelle {x['tbl'] + 1} · Kopfzeile")
        ctx["vorlage_woerter"] = set(_woerter(" ".join(_text(p) for p in tbl.iter(W("w:p")))))
        ctx["vorlage_kette"] = _ohne_trenner(_text(tbl).replace("\u00ad", ""))
        ort = f"Tabelle {x['tbl'] + 1} · {_kurz(x['titel'], 40)}"
        slots, letzte = x["slots"], x["slots"][-1]
        for n, tr_a in enumerate(daten):
            if n < len(slots):
                ziel = slots[n]
            else:
                ziel = _zeile_leeren_kopie(slots[0])
                letzte.addnext(ziel)
                letzte = ziel
                info[x["tbl"]]["zeilen_ergaenzt"] += 1
            karte = _spaltenzuordnung(tbl, ziel, alt_tbls[b["tbl"]], tr_a)
            za = _zellen(tr_a)
            for (g, _, tn), m in zip(_zellen(ziel), karte):
                if m is not None and m < len(za):
                    _zelle_uebernehmen(tn, za[m][2], ctx, ort, "daten")
            info[x["tbl"]]["zeilen_gefuellt"] += 1
    for ai, x in enumerate(abschnitte):
        if ai not in zu_a:
            info[x["tbl"]]["neue_abschnitte"].append(_kurz(x["titel"], 50))
    return info, benutzt


def _kopf_abweichungen(neu_tbl, alt_tbl, ctx, ort) -> None:
    """Nur melden: Jahreszahlen in den Spaltenköpfen weichen ab (es gilt die neue Vorlage)."""
    rn, ra = _zeilen(neu_tbl), [tr for tr in _zeilen(alt_tbl) if not _zeile_leer(tr)]
    if not rn or not ra:
        return
    zn, za = _zellen(rn[0]), _zellen(ra[0])
    karte = _spaltenzuordnung(neu_tbl, rn[0], alt_tbl, ra[0])
    for (_, _, tn), m in zip(zn, karte):
        if m is None or m >= len(za):
            continue
        a, b = _anzeige(tn), _anzeige(za[m][2])
        ja, jb = re.findall(r"(?:19|20)\d\d", a), re.findall(r"(?:19|20)\d\d", b)
        if ja and jb and ja != jb:
            ctx["abweichungen"].append({"ort": ort, "neu": _kurz(a), "alt": _kurz(b)})


def _beschriftungen_uebertragen(neu_tbls, alt_tbls, ctx) -> tuple[set[int], set[int]]:
    """Zeilen „Beschriftung | (leer)“ der neuen Vorlage aus gleich beschrifteten Zeilen des alten Dokuments füllen."""
    alt = []
    for j, t in enumerate(alt_tbls):
        for tr in _zeilen(t):
            zs = _zellen(tr)
            if len(zs) >= 2 and _norm(_text(zs[1][2])):
                k = _label_schluessel(_anzeige(zs[0][2]))
                if len(k) >= 4:
                    alt.append((k, zs, j))
    gefuellt_n, genutzt_a = set(), set()
    for i, t in enumerate(neu_tbls):
        for tr in _zeilen(t):
            zs = _zellen(tr)
            if len(zs) < 2 or any(_norm(_text(tc)) or _hat_ff(tc) or _hat_bild(tc) for _, _, tc in zs[1:]):
                continue
            k = _label_schluessel(_anzeige(zs[0][2]))
            if len(k) < 4 or k in ("datum", "bearbeiter", "name"):
                continue
            best, bs, bj = None, 0.0, None
            for ka, za, j in alt:
                sc = _aehnlich(k, ka)
                kurz, lang = sorted((k, ka), key=len)
                if sc < 0.85 and len(kurz) >= 6 and len(kurz) >= 0.5 * len(lang) and lang.endswith(kurz):
                    sc = 0.85
                if sc > bs:
                    best, bs, bj = za, sc, j
            if best is not None and bs >= 0.85:
                for (_, _, tn), (_, _, ta) in zip(zs[1:], best[1:]):
                    _zelle_uebernehmen(tn, ta, ctx, f"„{_kurz(_anzeige(zs[0][2]), 40)}“", "daten")
                gefuellt_n.add(i)
                genutzt_a.add(bj)
    return gefuellt_n, genutzt_a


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


def _uebertragen(neu_doc, alt_doc, a: dict, bewertungen: bool, pdf: bool = False, typ: str = "",
                 ki_cache: dict | None = None, ki_nutzen: bool = True) -> dict:
    sd = a["stammdaten"]
    ctx = {"alt_part": alt_doc.part, "neu_part": neu_doc.part, "bewertungen": bewertungen,
           "stat": {"zellen": 0, "felder": 0, "bilder": 0}, "aenderungen": [], "abweichungen": [],
           "aktualisiert": [], "hinweise": [], "felder_erledigt": set(), "rest_zeilen": [], "ki_cache": ki_cache or {},
           "verwaltet": _verwaltete_felder(a), "auditleiter": sd.get("Auditleiter") or "", "pdf": pdf}
    vorher = {tc: _text(tc) for tc in neu_doc.element.body.iter(W("w:tc"))}
    # Fragebogen nach älterer 27019/27002-Fassung: Maßnahmenliste nicht über Nummern zuordnen (die Nummern haben
    # sich geändert), sondern per KI auf die neue Fassung abbilden
    alte_fassung = _alte_27019_tabellen(alt_doc) if typ == "a27019" else []
    for tbl in alte_fassung:
        tbl.getparent().remove(tbl)  # nur im Speicher (das alte Dokument wird nie gespeichert)
    if alte_fassung:
        ctx["hinweise"].append("Der alte Fragebogen beruht auf einer älteren Fassung der ISO/IEC 27019/27002 (andere "
                               "Maßnahmennummern). Die Maßnahmenliste wird per KI auf ISO/IEC 27019:2024 abgebildet.")
    nt, at = neu_doc.tables, alt_doc.tables
    # 1. Abschnittstabellen (Überschriftszeilen mit leeren Zeilen darunter) abschnittsweise füllen –
    #    unabhängig davon, wie die Abschnitte im alten Dokument auf Tabellen verteilt sind
    abschnitt_info, alt_benutzt = _abschnitte_uebertragen([t._tbl for t in nt], [t._tbl for t in at], ctx)
    rest_n = [i for i in range(len(nt)) if i not in abschnitt_info]
    rest_a = [j for j in range(len(at)) if j not in alt_benutzt]
    zu_r = _tabellen_zuordnen([nt[i]._tbl for i in rest_n], [at[j]._tbl for j in rest_a])
    zu = {rest_n[i]: rest_a[j] for i, j in zu_r.items()}
    fort = {}
    tabellen = []
    for i, t in enumerate(nt):
        titel = _kurz(_anzeige(_zeilen(t._tbl)[0]) if _zeilen(t._tbl) else "", 60)
        if i in abschnitt_info:
            tabellen.append({"tabelle": i + 1, "titel": titel, **abschnitt_info[i]})
            continue
        if i not in zu:
            tabellen.append({"tabelle": i + 1, "titel": titel, "zugeordnet": False})
            continue
        alt_tbls = [at[zu[i]]._tbl] + [at[j]._tbl for j in fort.get(zu[i], [])]
        tabellen.append(_tabelle_uebertragen(t._tbl, alt_tbls, ctx, i, titel))
    # 2. Beschriftete Werte (z. B. „Gruppe Kritisch“ ↔ „Kritisch“) im ganzen alten Dokument suchen
    fn, fa = _beschriftungen_uebertragen([nt[i]._tbl for i in rest_n], [t._tbl for t in at], ctx)
    for i in fn:
        t = tabellen[rest_n[i]]
        if not t.get("zugeordnet"):
            t.update(zugeordnet=True, zeilen_gefuellt=0, zeilen_ergaenzt=0, nicht_platziert=[], ueber_beschriftung=True)
    ungenutzt = [j for j in range(len(at)) if j not in zu.values() and j not in alt_benutzt and j not in fa
                 and not any(j in v for v in fort.values())]
    if pdf:  # Reste, die nur aus Vorlagentext bestehen, nicht melden
        ctx["vorlage_kette"] = _ohne_trenner(_text(neu_doc.element.body).replace("\u00ad", ""))
        ungenutzt = [j for j in ungenutzt if any(
            _norm(_text(tr)) and not _ist_vorlagentext(_anzeige(tr), ctx) for tr in _zeilen(at[j]._tbl))]
    ungenutzt = [j for j in ungenutzt if _norm(_text(at[j]._tbl))]
    # 3. KI: was nicht fest zugeordnet werden konnte (Einsatzfall je Prompt wählbar)
    if ki_nutzen and (ungenutzt or alte_fassung or any(_norm(_text(tr)) for _, tr in ctx["rest_zeilen"])):
        _ki_zuordnen(nt, alte_fassung + [at[j]._tbl for j in ungenutzt], ctx["rest_zeilen"], ctx, vorher,
                     "bnetza_27019" if alte_fassung else "bnetza_zuordnung")
    elif alte_fassung:
        ctx["hinweise"].append("Ohne KI kann die Maßnahmenliste der älteren Fassung nicht übertragen werden.")
    ki_lief = bool(ctx.get("ki_info"))
    for t in tabellen:
        tbl = nt[t["tabelle"] - 1]._tbl
        if any(vorher.get(tc) != _text(tc) for tc in tbl.iter(W("w:tc"))) and ki_lief and \
                any(x["ort"].startswith(f"KI · Tabelle {t['tabelle']},") for x in ctx["aenderungen"]):
            t["ki"] = True
            if not t.get("zugeordnet"):
                t.update(zugeordnet=True, zeilen_gefuellt=0, zeilen_ergaenzt=0, nicht_platziert=[])
            t["nicht_platziert"] = []  # Reste wurden der KI übergeben
    for j in ungenutzt:
        if not ki_lief:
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
    return {"tabellen": tabellen, "hinweise": hinweise, "ki": ctx.get("ki_info"), "_ki_cache": ctx.get("ki_cache_neu"), "abweichungen": ctx["abweichungen"][:200],
            "aenderungen": ctx["aenderungen"][:400], "aktualisiert": ctx["aktualisiert"],
            "summe": {**st, "zeilen_ergaenzt": sum(t.get("zeilen_ergaenzt", 0) for t in tabellen) + st.get("ki_zeilen", 0),
                      "aenderungen": len(ctx["aenderungen"]), "abweichungen": len(ctx["abweichungen"])}}


def _pfade(audit_id: str, doc_id: int, iid: int, trotzdem: bool = False):
    a = audits.get_audit(audit_id)
    doc = next((d for d in dokumente(audit_id) if d["id"] == doc_id), None)
    if not doc:
        raise Fehler("BNetzA-Dokument nicht gefunden.", 404)
    alt = _eintrag(audit_id, iid)
    if alt.get("dok") != doc_id:
        raise Fehler("Das alte Dokument gehört zu einem anderen BNetzA-Dokument.")
    if alt.get("fehler"):  # erneut versuchen (z. B. nach Neuinstallation der Bibliotheken)
        _lesefassung(audit_id, alt)
        _speichern(audit_id, iid, alt)
        if alt.get("fehler"):
            raise Fehler(alt["fehler"])
    if doc.get("altes_format"):
        _automatisch_umwandeln(audit_id, doc)
    if not doc["bearbeitbar"]:
        raise Fehler("Das neue Dokument ist kein .docx. Bitte in Word öffnen und als .docx speichern.")
    if "typ_vermutet" not in alt:
        alt["typ_vermutet"] = _vermuteter_typ(audit_id, alt)
        _speichern(audit_id, iid, alt)
    falsch = _falsch_abgelegt(audit_id, alt, doc)
    if falsch and not trotzdem:
        raise Fehler(falsch + " Bitte das alte Dokument beim richtigen BNetzA-Dokument ablegen "
                     "(Knopf „Verschieben“) oder „Trotzdem übertragen“ wählen.", 409)
    folder = audits.audit_folder(a)
    return a, doc, alt, folder / doc["datei"], ordner(audit_id) / alt["lesen"]


def _ki_cache_merken(alt: dict, bericht: dict) -> None:
    c = bericht.pop("_ki_cache", None)
    if c:
        alt["ki_cache"] = c


def pruefen(audit_id: str, doc_id: int, iid: int, bewertungen: bool = False, trotzdem: bool = False) -> dict:
    """Vorschau: Übertragung im Speicher durchspielen, nichts schreiben (KI-Antwort wird für „Übertragen“ gemerkt)."""
    a, doc, alt, neu_p, alt_p = _pfade(audit_id, doc_id, iid, trotzdem)
    bericht = _uebertragen(wordsync._oeffnen(neu_p), Document(str(alt_p)), a, bewertungen, bool(alt.get("pdf_info")),
                           doc["typ"], alt.get("ki_cache"))
    _ki_cache_merken(alt, bericht)
    bericht.update(modus="pruefen", geprueft=db.now(), bewertungen=bewertungen)
    alt["bericht"] = bericht
    _speichern(audit_id, iid, alt)
    return bericht


def uebernehmen(audit_id: str, doc_id: int, iid: int, bewertungen: bool = False, trotzdem: bool = False) -> dict:
    with audits.audit_lock(audit_id):
        a, doc, alt, neu_p, alt_p = _pfade(audit_id, doc_id, iid, trotzdem)
        if wordsync.lock_file(neu_p):
            raise Fehler("Das neue Dokument ist in Word geöffnet. Bitte schließen und erneut versuchen.", 409)
        folder = audits.audit_folder(a)
        mtime = neu_p.stat().st_mtime
        wd = wordsync.WordDoc(neu_p)
        bericht = _uebertragen(wd.doc, Document(str(alt_p)), a, bewertungen, bool(alt.get("pdf_info")),
                               doc["typ"], alt.get("ki_cache"))
        _ki_cache_merken(alt, bericht)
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


# ------------------------------------------------------------------ KI-Zuordnung (Reste, ältere 27019-Fassung)

_S = {"type": "string"}
_I = {"type": "integer"}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


SCHEMA_KI = _obj({
    "zellen": {"type": "array", "items": _obj({"tabelle": _I, "zeile": _I, "spalte": _I, "text": _S, "quelle": _S})},
    "zeilen": {"type": "array", "items": _obj({"tabelle": _I, "nach_zeile": _I, "quelle": _S,
                                               "werte": {"type": "array", "items": _obj({"spalte": _I, "text": _S})}})}})

_NR3 = re.compile(r"(?<![\d.])(?:A\.)?(?:[5-9]|1[0-8])\.\d{1,2}\.\d{1,2}(?![\d.])")


def _alte_27019_tabellen(alt_doc) -> list:
    """Tabellen eines Fragebogens nach älterer 27002/27019-Fassung (dreistufige Nummern wie A.9.2.1, 12.1.2)."""
    out = []
    for t in alt_doc.tables:
        nrs = {m.group(0) for tr in _zeilen(t._tbl)[:400] for m in _NR3.finditer(_text(_zellen(tr)[0][2]) if _zellen(tr) else "")}
        if len(nrs) >= 5:
            out.append(t._tbl)
    return out


def _zeilen_liste(tbl, n: int = 70) -> list:
    out = []
    for r, tr in enumerate(_zeilen(tbl)):
        out.append([r, [_kurz(_anzeige(tc), n) for _, _, tc in _zellen(tr)]])
    return out


def _ki_anfrage(nt, rest_tbls, rest_zeilen, zweck: str) -> str:
    from . import ki
    neu = []
    for i, t in enumerate(nt):
        rows = _zeilen_liste(t._tbl, 45 if len(_zeilen(t._tbl)) > 60 else 70)
        if rows:
            neu.append({"tabelle": i, "zeilen": rows})
    alt = []
    k = 0
    for titel, tr in rest_zeilen:
        werte = [_anzeige(tc) for _, _, tc in _zellen(tr)]
        if any(w.strip() for w in werte):
            k += 1
            alt.append({"quelle": f"R{k}", "abschnitt": titel, "werte": werte})
    for j, tbl in enumerate(rest_tbls):
        for r, tr in enumerate(_zeilen(tbl)):
            werte = [_anzeige(tc) for _, _, tc in _zellen(tr)]
            if any(w.strip() for w in werte):
                alt.append({"quelle": f"T{j + 1}.{r}", "werte": werte})
    aufgabe = ki.prompt(zweck) or "Übertrage die Inhalte aus dem alten Dokument in die passenden Stellen der neuen Vorlage."
    return (f"{aufgabe}\n\n"
            "NEUE VORLAGE (bereits teilweise ausgefüllt): je Tabelle die Zeilen als [Zeilennummer, [Zellentexte]]. "
            "Spaltenindex = Position in der Zellenliste dieser Zeile. Leere Zellen sind \"\".\n"
            f"{json.dumps(neu, ensure_ascii=False)}\n\n"
            "NOCH NICHT ÜBERTRAGENE INHALTE AUS DEM ALTEN DOKUMENT (je Eintrag die Zellentexte einer Zeile):\n"
            f"{json.dumps(alt, ensure_ascii=False)}\n\n"
            "Regeln:\n"
            "- „zellen“: einen Wert in eine bestehende Zelle der neuen Vorlage schreiben (tabelle, zeile, spalte). Nur in leere "
            "Zellen oder in Zellen, die nur eine Beschriftung wie „Remark/Anm“ oder „Covered by/Abgedeckt durch“ tragen (der "
            "Wert wird dann darunter ergänzt). Nie Text der Vorlage ersetzen, nie in Überschriften- oder Kopfzeilen schreiben.\n"
            "- „zeilen“: eine neue Datenzeile in einen Abschnitt einfügen; nach_zeile = Zeilennummer der Abschnittsüberschrift oder "
            "der letzten Zeile des Abschnitts; werte = Spaltenindex + Text in der Spaltenreihenfolge der Datenzeilen dieser Tabelle.\n"
            "- quelle = Kennung des alten Eintrags (z. B. R3 oder T1.12).\n"
            "- Nur Werte aus dem alten Dokument, unverändert; Beschriftungen und Vorlagentext nicht abschreiben; nichts doppelt "
            "eintragen, was in der neuen Vorlage schon steht; Unpassendes weglassen.\n"
            'JSON-Format: {"zellen": [{"tabelle": 0, "zeile": 0, "spalte": 0, "text": "...", "quelle": "..."}], '
            '"zeilen": [{"tabelle": 0, "nach_zeile": 0, "quelle": "...", "werte": [{"spalte": 0, "text": "..."}]}]}')


def _ki_anwenden(nt, antwort: dict, ctx, vorher: dict) -> int:
    st = ctx["stat"]
    n = 0
    gesperrt = set()

    def frei(tc) -> bool:
        if tc in gesperrt or _ff_der_zelle(tc) or _hat_bild(tc):
            return False
        return vorher.get(tc, None) == _text(tc)

    wiederholt = {}

    def beschriftung(tbl, g, t) -> bool:
        """Text kommt in dieser Spalte in mehreren Zeilen gleich vor (z. B. „Remark/Anm“) → Beschriftung, Wert darunter."""
        key = (id(tbl), g)
        if key not in wiederholt:
            zaehl = {}
            for tr in _zeilen(tbl):
                for gg, _, c in _zellen(tr):
                    if gg == g:
                        x = _norm(vorher.get(c, _text(c)))
                        if x:
                            zaehl[x] = zaehl.get(x, 0) + 1
            wiederholt[key] = {x for x, n in zaehl.items() if n >= 3}
        return _norm(t) in wiederholt[key]

    def schreiben(tc, text: str, ort: str, quelle: str, bew: bool = False, tbl=None, g: int = -1) -> bool:
        text = str(text or "").strip()
        if not text or not frei(tc) or (bew and not ctx.get("bewertungen")):
            return False
        t = _text(tc).strip()
        if t and (_norm(text) in _norm(t) or _ist_platzhalter(t) is False and not beschriftung(tbl, g, t)):
            return False
        if not t or _ist_platzhalter(t):
            _zelle_setzen(tc, text)
        else:  # Beschriftung in der Zelle (z. B. „Remark/Anm“): Wert darunter ergänzen
            p = copy.deepcopy(tc.findall(W("w:p"))[-1])
            for c in list(p):
                if c.tag != W("w:pPr"):
                    p.remove(c)
            p.append(wordsync._new_run(text))
            tc.append(p)
        gesperrt.add(tc)
        st["zellen"] += 1
        st["ki"] = st.get("ki", 0) + 1
        ctx["aenderungen"].append({"ort": f"KI · {ort}", "text": _kurz(text) + (f" (aus {quelle})" if quelle else "")})
        return True

    for z in (antwort or {}).get("zellen") or []:
        try:
            tbl = nt[int(z["tabelle"])]._tbl
            rows = _zeilen(tbl)
            r = int(z["zeile"])
            if r <= 0 or r >= len(rows):
                continue
            zs = _zellen(rows[r])
            g, _, tc = zs[int(z["spalte"])]
        except (KeyError, IndexError, ValueError, TypeError):
            continue
        if schreiben(tc, z.get("text"), f"Tabelle {int(z['tabelle']) + 1}, Zeile {r + 1}", str(z.get("quelle") or ""),
                     g in _bewertungsspalten(tbl), tbl, g):
            n += 1
    for z in (antwort or {}).get("zeilen") or []:
        try:
            tbl = nt[int(z["tabelle"])]._tbl
            rows = _zeilen(tbl)
            nach = max(0, min(int(z["nach_zeile"]), len(rows) - 1))
        except (KeyError, IndexError, ValueError, TypeError):
            continue
        werte = [w for w in z.get("werte") or [] if isinstance(w, dict) and str(w.get("text") or "").strip()]
        if not werte:
            continue
        # erste leere Datenzeile im Abschnitt, sonst eine Zeile nach dem Abschnittsende ergänzen
        while nach > 0 and len(_zellen(rows[nach])) > 1:  # zurück zur Abschnittsüberschrift
            nach -= 1
        ziel, letzte, vorbild = None, rows[nach], None
        for tr in rows[nach + 1:]:
            if len(_zellen(tr)) > 1 and _zeile_leer(tr) and all(frei(tc) for _, _, tc in _zellen(tr)):
                ziel = tr
                break
            if _ist_abschnitt_zeile(tr) and not _zeile_leer(tr):
                break
            letzte = tr
            if len(_zellen(tr)) > 1:
                vorbild = tr
        if ziel is None:
            vorbild = vorbild if vorbild is not None else (rows[nach] if len(_zellen(rows[nach])) > 1 else None)
            if vorbild is None:
                vorbild = next((tr for tr in rows[1:] if len(_zellen(tr)) > 1), None)
            if vorbild is None:
                continue
            ziel = _zeile_leeren_kopie(vorbild)
            letzte.addnext(ziel)
            for _, _, tc in _zellen(ziel):
                vorher[tc] = _text(tc)
            st["ki_zeilen"] = st.get("ki_zeilen", 0) + 1
        zs = _zellen(ziel)
        geschrieben = False
        for w in werte:
            try:
                g, _, tc = zs[int(w["spalte"])]
            except (IndexError, ValueError, TypeError, KeyError):
                continue
            geschrieben |= schreiben(tc, w["text"], f"Tabelle {int(z['tabelle']) + 1}, neue Zeile",
                                     str(z.get("quelle") or ""), g in _bewertungsspalten(tbl), tbl, g)
        if geschrieben:
            n += 1
        for _, _, tc in zs:
            gesperrt.add(tc)
    return n


def _ki_zuordnen(nt, rest_tbls, rest_zeilen, ctx, vorher: dict, zweck: str) -> None:
    """Was die feste Zuordnung nicht unterbringen konnte, per KI zuordnen (KI je Einsatzfall auf der Seite „Prompts“)."""
    from . import ki
    if not rest_tbls and not any(_norm(_text(tr)) for _, tr in rest_zeilen):
        return
    st = ki.status(zweck)
    name = "„BNetzA: ISO/IEC 27019-Liste (ältere Fassung)“" if zweck == "bnetza_27019" else "„BNetzA: Zuordnung alt → neu“"
    if not st.get("bereit"):
        ctx["hinweise"].append(f"Nicht zugeordnete Inhalte wurden nicht per KI übertragen: {st.get('text')} "
                               f"(KI für {name} auf der Seite „Prompts“ wählen.)")
        return
    anfrage = _ki_anfrage(nt, rest_tbls, rest_zeilen, zweck)
    schluessel = hashlib.sha256((st.get("anbieter", "") + str(st.get("modell", "")) + anfrage).encode()).hexdigest()
    cache = ctx.get("ki_cache") or {}
    if cache.get("schluessel") == schluessel:
        antwort = cache.get("antwort") or {}
    else:
        try:
            antwort = ki.frage(ki.system(), anfrage, zweck, SCHEMA_KI)
        except ki.KiFehler as e:
            ctx["hinweise"].append(f"KI-Zuordnung nicht möglich: {e}")
            return
        ctx["ki_cache_neu"] = {"schluessel": schluessel, "antwort": antwort}
    n = _ki_anwenden(nt, antwort, ctx, vorher)
    wer = "Claude" if st.get("anbieter") == "claude" else f"lokale KI ({st.get('modell', 'Ollama')})"
    ctx["ki_info"] = {"anbieter": wer, "eintraege": n}
    if n:
        ctx["hinweise"].append(f"{n} Eintrag/Einträge wurden per {wer} zugeordnet (im Bericht mit „KI“ markiert) – "
                               f"bitte besonders prüfen.")
    else:
        ctx["hinweise"].append(f"Die {wer} hat für die restlichen Inhalte keine passende Stelle gefunden.")


# ------------------------------------------------------------------ zurücksetzen

def _erste_sicherung(audit_id: str, datei: str) -> str:
    """Sicherung vor der ersten Übertragung in dieses Dokument (aus dem Änderungsprotokoll)."""
    rows = db.conn().execute("SELECT detail FROM changelog WHERE audit_id=? AND action=? ORDER BY ts, rowid",
                             (audit_id, "BNetzA: Vorjahresdokument übertragen")).fetchall()
    for r in rows:
        m = re.search(r"→ (.+) \(Sicherung: (.+)\)$", r["detail"] or "")
        if m and m.group(1) == datei:
            return m.group(2)
    return ""


def zuruecksetzen(audit_id: str, doc_id: int) -> dict:
    """Neues Dokument auf den Stand vor der ersten Übertragung zurücksetzen (aktueller Stand wird vorher gesichert)."""
    with audits.audit_lock(audit_id):
        a = audits.get_audit(audit_id)
        folder = audits.audit_folder(a)
        doc = next((d for d in dokumente(audit_id) if d["id"] == doc_id), None)
        if not doc or not folder:
            raise Fehler("BNetzA-Dokument nicht gefunden.", 404)
        rel = _erste_sicherung(audit_id, doc["datei"])
        quelle = folder / rel if rel else None
        if not quelle or not audits.inside(folder, quelle) or not quelle.is_file():
            raise Fehler("Keine Sicherung vor der ersten Übertragung gefunden.", 404)
        ziel = folder / doc["datei"]
        if wordsync.lock_file(ziel):
            raise Fehler("Das Dokument ist in Word geöffnet. Bitte schließen und erneut versuchen.", 409)
        b = wordsync.backup_file(ziel, folder / audits.MANAGED_DIR / "sicherungen", doc["datei"])
        shutil.copy2(str(quelle), str(ziel))
        os.utime(str(ziel), None)
        with db.tx() as con:
            db.log(con, audit_id, "BNetzA: auf Stand vor der Übertragung zurückgesetzt",
                   f"{doc['datei']} ← {rel} (bisheriger Stand gesichert: {b.relative_to(folder).as_posix()})")
        for x in _items(audit_id):
            if x.get("dok") == doc_id and x.get("bericht"):
                x.pop("bericht", None)
                _speichern(audit_id, x["_id"], x)
        sync = ""
        if doc["verwaltet"]:
            try:
                sync = audits.sync_document(audit_id, doc_id, force=True).get("status", "")
            except Exception as e:
                sync = f"Fehler: {e}"
        return {"ok": True, "aus": rel, "sicherung": b.relative_to(folder).as_posix(), "sync": sync}
