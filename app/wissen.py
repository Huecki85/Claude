"""Wissensablage (Ben, 16.12.2026): Normen, Gesetze, Whitepaper und andere wichtige Dokumente ablegen und als
Suchgrundlage für die KI-Funktionen nutzen.

Alles bleibt lokal:
- Die Dateien liegen im Ordner „Wissensablage“ im Datenordner (config „wissen_ordner“ kann ihn verlegen). Was Ben
  dort im Finder hineinlegt, wird beim nächsten Einlesen ebenfalls aufgenommen.
- Der Suchindex ist eine eigene SQLite-Datei (wissen.sqlite im Datenordner) mit Volltextsuche (FTS5). Er lässt sich
  jederzeit aus den Dateien neu aufbauen; Titel, Kategorie, Schlagworte und Notiz stehen ebenfalls dort.
- Normtexte sind urheberrechtlich geschützt: sie gehören nie ins Repository und werden nur an die KI gegeben, die
  Ben für den jeweiligen Einsatzfall gewählt hat (Voreinstellung lokal).

Schnittstelle für andere Programmteile (z. B. Normbezug von Feststellungen, ISO-27002-Abgleich):
- suchen(text, limit, kategorien, dokument, filter) → Fundstellen mit Dokument, Seite, Abschnitt, Text, Punktzahl
- kapitel(text, filter, limit) → passende Kapitel/Controls (Kennung + Titel) aus den abgelegten Normen
- ki_kontext(text, max_zeichen, filter) → fertiger Textblock mit Auszügen und Quellen für einen Prompt
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import config, fortschritt


from .audits import Fehler  # noqa: E402 – gleiche Fehlerklasse wie überall (verständliche Meldung, HTTP 400/404)


KATEGORIEN = ["Norm", "Gesetz / Verordnung", "Leitfaden / Standard", "Whitepaper", "Prüfgrundlage", "Sonstiges"]
ENDUNGEN = {".pdf", ".docx", ".xlsx", ".txt", ".md", ".csv", ".html", ".htm"}
ABSCHNITT = 1400        # Zeichen je Fundstelle (ungefähr)
INDEX_VERSION = 1       # erhöhen, wenn sich Textauszug/Abschnittsbildung ändert → alles wird neu eingelesen

_lock = threading.RLock()
_fts: bool | None = None


# ------------------------------------------------------------------ Ablage und Index

def ordner() -> Path:
    eigen = str(config.load().get("wissen_ordner") or "").strip()
    p = Path(eigen).expanduser() if eigen else config.data_dir() / "Wissensablage"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _index_datei() -> Path:
    return config.data_dir() / "wissen.sqlite"


def _conn() -> sqlite3.Connection:
    global _fts
    c = sqlite3.connect(str(_index_datei()), check_same_thread=False, timeout=30)
    c.row_factory = sqlite3.Row
    c.executescript("""
        CREATE TABLE IF NOT EXISTS dokumente (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            datei TEXT NOT NULL UNIQUE,          -- relativ zum Ablageordner
            titel TEXT NOT NULL DEFAULT '',
            kategorie TEXT NOT NULL DEFAULT '',
            schlagworte TEXT NOT NULL DEFAULT '',
            notiz TEXT NOT NULL DEFAULT '',
            quelle TEXT NOT NULL DEFAULT '',     -- Herkunft/URL, frei
            ausgabe TEXT NOT NULL DEFAULT '',    -- Ausgabestand, z. B. 2022-02
            ki INTEGER NOT NULL DEFAULT 1,       -- als Suchgrundlage für die KI verwenden
            groesse INTEGER NOT NULL DEFAULT 0,
            mtime REAL NOT NULL DEFAULT 0,
            sha256 TEXT NOT NULL DEFAULT '',
            seiten INTEGER NOT NULL DEFAULT 0,
            zeichen INTEGER NOT NULL DEFAULT 0,
            abschnitte INTEGER NOT NULL DEFAULT 0,
            index_version INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'neu',  -- neu | bereit | fehler | ohne_text
            fehler TEXT NOT NULL DEFAULT '',
            hinzugefuegt TEXT NOT NULL DEFAULT '',
            eingelesen TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS abschnitte (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dok_id INTEGER NOT NULL,
            nr INTEGER NOT NULL,
            seite INTEGER NOT NULL DEFAULT 0,
            kennung TEXT NOT NULL DEFAULT '',     -- z. B. „8.8“ oder „A.5.15“ oder „§ 8a“
            ueberschrift TEXT NOT NULL DEFAULT '',
            text TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS abschnitte_dok ON abschnitte(dok_id);
    """)
    if _fts is not False:
        try:
            c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS abschnitte_fts USING fts5("
                      "ueberschrift, text, titel, content='', tokenize='unicode61 remove_diacritics 2')")
            _fts = True
        except sqlite3.OperationalError:
            _fts = False   # Python ohne FTS5 → einfache Suche in Python (langsamer, gleiche Ergebnisse in der Form)
    return c


def _jetzt() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sha(roh: bytes) -> str:
    return hashlib.sha256(roh).hexdigest()


def _rel(p: Path) -> str:
    return p.relative_to(ordner()).as_posix()


def _sicherer_name(name: str) -> str:
    n = Path(str(name or "datei")).name
    n = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", n).strip(" .") or "datei"
    return n[:180]


def _titel_vorschlag(name: str) -> str:
    t = Path(name).stem
    t = re.sub(r"[_]+", " ", t).strip()
    return t


def _kategorie_vorschlag(name: str, text: str = "") -> str:
    s = (name + " " + text[:3000]).lower()
    if re.search(r"\b(iso|iec|din|en)\s?/?\s?(iec\s)?\d{3,5}", s) or "norm" in s[:200]:
        return "Norm"
    if re.search(r"\b(gesetz|verordnung|bsig|bsi-kritisv|kritis-dachg|nis2|nis-2|dsgvo|bdsg|enwg|tkg)\b", s):
        return "Gesetz / Verordnung"
    if re.search(r"\b(b3s|grundschutz|leitfaden|it-sicherheitskatalog|katalog|tisax|vda)\b", s):
        return "Leitfaden / Standard"
    if "whitepaper" in s or "white paper" in s:
        return "Whitepaper"
    return "Sonstiges"


# ------------------------------------------------------------------ Text auslesen

def _seiten_text(pfad: Path) -> list[str]:
    """Text je Seite (PDF) bzw. ein einziger Block (andere Formate)."""
    ext = pfad.suffix.lower()
    roh = pfad.read_bytes()
    if ext == ".pdf":
        import pdfplumber
        seiten = []
        with pdfplumber.open(io.BytesIO(roh)) as pdf:
            for i, p in enumerate(pdf.pages):
                fortschritt.detail(f"{pfad.name}: Seite {i + 1} von {len(pdf.pages)}")
                try:
                    seiten.append(p.extract_text() or "")
                except Exception:
                    seiten.append("")
        if sum(len(s.strip()) for s in seiten) < 200:   # Scan → lokale Texterkennung
            try:
                from . import ocr
                fortschritt.detail(f"{pfad.name}: Texterkennung …")
                erk = ocr.erkennen(roh)
                seiten = [ocr.text([s]) for s in erk]
            except Exception as e:
                print(f"Wissensablage: Texterkennung {pfad.name}: {e}", file=sys.stderr)
        return seiten
    if ext in (".html", ".htm"):
        t = roh.decode("utf-8", errors="replace")
        t = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", t)
        t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr)>", "\n", t)
        t = re.sub(r"<[^>]+>", " ", t)
        import html
        return [html.unescape(t)]
    from . import pruefgrundlagen
    return [pruefgrundlagen.text_aus_datei(pfad.name, roh)]


# Überschrift: „8.8 Handhabung von technischen Schwachstellen“, „A.5.15 Zugangssteuerung“, „§ 8a Sicherheit …“,
# „Artikel 21“, „5 Organisatorische Maßnahmen“ (Zeilenanfang, danach Großbuchstabe)
_UEBERSCHRIFT = re.compile(
    r"^\s*(?P<k>(?:[A-Z]\.)?\d{1,2}(?:\.\d{1,2}){0,3}|§\s?\d+[a-z]?|Art(?:ikel|\.)\s?\d+[a-z]?|Anhang\s+[A-Z])"
    r"\.?\s+(?P<t>[A-ZÄÖÜ][^\n]{2,110})$")


def _ist_ueberschrift(zeile: str) -> re.Match | None:
    m = _UEBERSCHRIFT.match(zeile)
    if not m:
        return None
    t = m.group("t").strip()
    # Inhaltsverzeichniszeilen („8.8 Handhabung ........ 115“) und Fließtext mit Satzende auslassen
    if re.search(r"\.{4,}|…{2,}|\s\d{1,3}$", t) or t.endswith((".", ";", ",")) and len(t) > 60:
        return None
    if len(t.split()) > 14:
        return None
    return m


def _abschnitte(seiten: list[str]) -> list[dict]:
    """Text in Fundstellen teilen: an Überschriften (Kapitel, Controls, Paragrafen), sonst nach Länge."""
    out: list[dict] = []
    akt = {"seite": 1, "kennung": "", "ueberschrift": "", "zeilen": []}

    def abschliessen():
        text = "\n".join(akt["zeilen"]).strip()
        if len(text) < 40 and not akt["ueberschrift"]:
            akt["zeilen"] = []
            return
        # lange Abschnitte in Stücke mit etwas Überlappung
        stuecke, i = [], 0
        while i < len(text):
            ende = min(len(text), i + ABSCHNITT)
            if ende < len(text):
                schnitt = text.rfind("\n", i + ABSCHNITT // 2, ende)
                if schnitt < 0:
                    schnitt = text.rfind(". ", i + ABSCHNITT // 2, ende)
                ende = schnitt + 1 if schnitt > 0 else ende
            stuecke.append(text[i:ende].strip())
            if ende >= len(text):
                break
            i = max(ende - 150, i + 1)
        for s in stuecke or [""]:
            if s or akt["ueberschrift"]:
                out.append({"seite": akt["seite"], "kennung": akt["kennung"], "ueberschrift": akt["ueberschrift"], "text": s})
        akt["zeilen"] = []

    for nr, seite in enumerate(seiten, 1):
        for zeile in (seite or "").splitlines():
            z = zeile.rstrip()
            if not z.strip():
                continue
            m = _ist_ueberschrift(z)
            if m:
                abschliessen()
                akt.update(seite=nr, kennung=re.sub(r"\s+", " ", m.group("k")).strip(), ueberschrift=z.strip())
                continue
            if not akt["zeilen"]:
                akt["seite"] = nr
            akt["zeilen"].append(z)
            if sum(len(x) + 1 for x in akt["zeilen"]) > ABSCHNITT * 3:
                abschliessen()
    abschliessen()
    return out


# ------------------------------------------------------------------ Einlesen

def _einlesen(c: sqlite3.Connection, dok: sqlite3.Row, pfad: Path) -> None:
    try:
        seiten = _seiten_text(pfad)
    except Exception as e:
        c.execute("UPDATE dokumente SET status='fehler', fehler=?, eingelesen=? WHERE id=?", (str(e)[:300], _jetzt(), dok["id"]))
        return
    teile = _abschnitte(seiten)
    zeichen = sum(len(s) for s in seiten)
    alte = [r["id"] for r in c.execute("SELECT id FROM abschnitte WHERE dok_id=?", (dok["id"],))]
    _fts_entfernen(c, alte)
    c.execute("DELETE FROM abschnitte WHERE dok_id=?", (dok["id"],))
    titel = dok["titel"] or _titel_vorschlag(pfad.name)
    for i, t in enumerate(teile):
        cur = c.execute("INSERT INTO abschnitte (dok_id, nr, seite, kennung, ueberschrift, text) VALUES (?,?,?,?,?,?)",
                        (dok["id"], i, t["seite"], t["kennung"], t["ueberschrift"], t["text"]))
        if _fts:
            c.execute("INSERT INTO abschnitte_fts (rowid, ueberschrift, text, titel) VALUES (?,?,?,?)",
                      (cur.lastrowid, t["ueberschrift"], t["text"], titel))
    roh = pfad.read_bytes()
    st = pfad.stat()
    status = "bereit" if zeichen >= 100 else "ohne_text"
    c.execute("""UPDATE dokumente SET seiten=?, zeichen=?, abschnitte=?, index_version=?, status=?, fehler=?, eingelesen=?,
                 groesse=?, mtime=?, sha256=?, kategorie=CASE WHEN kategorie='' THEN ? ELSE kategorie END,
                 titel=CASE WHEN titel='' THEN ? ELSE titel END WHERE id=?""",
              (len(seiten), zeichen, len(teile), INDEX_VERSION, status,
               "" if status == "bereit" else "Kein Text gefunden (Scan ohne Texterkennung?).", _jetzt(),
               st.st_size, st.st_mtime, _sha(roh), _kategorie_vorschlag(pfad.name, "\n".join(seiten[:3])), titel, dok["id"]))


def _fts_entfernen(c: sqlite3.Connection, ids: list[int]) -> None:
    """Bei content='' muss der alte Inhalt zum Löschen mitgegeben werden."""
    if not _fts or not ids:
        return
    for r in c.execute(f"SELECT a.id, a.ueberschrift, a.text, d.titel FROM abschnitte a JOIN dokumente d ON d.id=a.dok_id "
                       f"WHERE a.id IN ({','.join('?' * len(ids))})", ids).fetchall():
        c.execute("INSERT INTO abschnitte_fts (abschnitte_fts, rowid, ueberschrift, text, titel) VALUES ('delete',?,?,?,?)",
                  (r["id"], r["ueberschrift"], r["text"], r["titel"]))


def abgleichen(neu_einlesen: bool = False) -> dict:
    """Ablageordner mit dem Index abgleichen: neue/geänderte Dateien einlesen, verschwundene aus dem Index nehmen."""
    with _lock:
        c = _conn()
        try:
            basis = ordner()
            dateien = {}
            for p in sorted(basis.rglob("*")):
                if p.is_file() and p.suffix.lower() in ENDUNGEN and not any(t.startswith(".") for t in p.relative_to(basis).parts):
                    dateien[_rel(p)] = p
            bekannt = {r["datei"]: r for r in c.execute("SELECT * FROM dokumente")}
            neu = geaendert = weg = 0
            for rel in set(bekannt) - set(dateien):
                d = bekannt[rel]
                _fts_entfernen(c, [r["id"] for r in c.execute("SELECT id FROM abschnitte WHERE dok_id=?", (d["id"],))])
                c.execute("DELETE FROM abschnitte WHERE dok_id=?", (d["id"],))
                c.execute("DELETE FROM dokumente WHERE id=?", (d["id"],))
                weg += 1
            for rel, p in dateien.items():
                st = p.stat()
                d = bekannt.get(rel)
                if d is None:
                    c.execute("INSERT INTO dokumente (datei, hinzugefuegt) VALUES (?,?)", (rel, _jetzt()))
                    d = c.execute("SELECT * FROM dokumente WHERE datei=?", (rel,)).fetchone()
                    neu += 1
                elif not neu_einlesen and d["index_version"] == INDEX_VERSION and d["groesse"] == st.st_size \
                        and abs(d["mtime"] - st.st_mtime) < 1 and d["status"] != "neu":
                    continue
                else:
                    geaendert += 1
                fortschritt.detail(f"Einlesen: {p.name}")
                _einlesen(c, d, p)
                c.commit()
            c.commit()
            return {"neu": neu, "geaendert": geaendert, "entfernt": weg, "gesamt": len(dateien)}
        finally:
            c.close()


def _abgleich_im_hintergrund() -> None:
    threading.Thread(target=lambda: _still(abgleichen), daemon=True).start()


def _still(fn):
    try:
        fn()
    except Exception as e:
        print(f"Wissensablage: {e}", file=sys.stderr)


# ------------------------------------------------------------------ Verwaltung (Oberfläche)

def _dok_dict(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["ki"] = bool(d["ki"])
    d["name"] = Path(d["datei"]).name
    d["endung"] = Path(d["datei"]).suffix.lower().lstrip(".")
    return d


def liste() -> dict:
    c = _conn()
    try:
        doks = [_dok_dict(r) for r in c.execute("SELECT * FROM dokumente ORDER BY kategorie, titel COLLATE NOCASE")]
    finally:
        c.close()
    return {"dokumente": doks, "kategorien": KATEGORIEN, "ordner": str(ordner()), "volltext": bool(_fts),
            "endungen": sorted(ENDUNGEN), "ki_nutzung": ki_nutzung()}


def hochladen(dateien: list[dict], angaben: dict | None = None) -> dict:
    """Dateien in die Ablage legen (nie überschreiben: gleicher Name → „Name (2).pdf“; gleiche Datei → übersprungen)."""
    angaben = angaben or {}
    if not dateien:
        raise Fehler("Bitte eine oder mehrere Dateien ablegen.")
    basis = ordner()
    c = _conn()
    gelegt, doppelt = [], []
    try:
        vorhanden = {r["sha256"]: r["titel"] or r["datei"] for r in c.execute("SELECT sha256, titel, datei FROM dokumente") if r["sha256"]}
    finally:
        c.close()
    for f in dateien:
        name = _sicherer_name(f.get("name"))
        if Path(name).suffix.lower() not in ENDUNGEN:
            raise Fehler(f"„{name}“: nur PDF, Word (.docx), Excel (.xlsx), Text/Markdown/CSV oder HTML.")
        roh = base64.b64decode(f.get("daten") or "")
        if not roh:
            raise Fehler(f"„{name}“ ist leer.")
        if _sha(roh) in vorhanden:
            doppelt.append(f"{name} (schon vorhanden als „{vorhanden[_sha(roh)]}“)")
            continue
        ziel = basis / name
        n = 2
        while True:
            try:
                with open(ziel, "xb") as out:
                    out.write(roh)
                break
            except FileExistsError:
                ziel = basis / f"{Path(name).stem} ({n}){Path(name).suffix}"
                n += 1
        gelegt.append(_rel(ziel))
        vorhanden[_sha(roh)] = name
    with _lock:
        c = _conn()
        try:
            for rel in gelegt:
                c.execute("INSERT OR IGNORE INTO dokumente (datei, hinzugefuegt, kategorie, schlagworte, quelle) VALUES (?,?,?,?,?)",
                          (rel, _jetzt(), str(angaben.get("kategorie") or ""), str(angaben.get("schlagworte") or ""),
                           str(angaben.get("quelle") or "")))
            c.commit()
        finally:
            c.close()
    erg = abgleichen() if gelegt else {}
    return {"abgelegt": gelegt, "doppelt": doppelt, "abgleich": erg}


def _dok(c: sqlite3.Connection, did: int) -> sqlite3.Row:
    r = c.execute("SELECT * FROM dokumente WHERE id=?", (did,)).fetchone()
    if not r:
        raise Fehler("Dokument nicht gefunden (Liste neu laden).", 404)
    return r


def aendern(did: int, werte: dict) -> dict:
    felder = {"titel", "kategorie", "schlagworte", "notiz", "quelle", "ausgabe", "ki"}
    with _lock:
        c = _conn()
        try:
            d = _dok(c, did)
            neu = {k: v for k, v in (werte or {}).items() if k in felder}
            if "ki" in neu:
                neu["ki"] = 1 if neu["ki"] else 0
            for k in neu:
                if k != "ki":
                    neu[k] = str(neu[k] or "").strip()
            if neu:
                c.execute(f"UPDATE dokumente SET {', '.join(f'{k}=?' for k in neu)} WHERE id=?", (*neu.values(), did))
            if "titel" in neu and neu["titel"] != d["titel"] and _fts:
                # Titel steckt im Suchindex → Fundstellen dieses Dokuments neu eintragen
                rows = c.execute("SELECT id, ueberschrift, text FROM abschnitte WHERE dok_id=?", (did,)).fetchall()
                for r in rows:
                    c.execute("INSERT INTO abschnitte_fts (abschnitte_fts, rowid, ueberschrift, text, titel) VALUES ('delete',?,?,?,?)",
                              (r["id"], r["ueberschrift"], r["text"], d["titel"]))
                    c.execute("INSERT INTO abschnitte_fts (rowid, ueberschrift, text, titel) VALUES (?,?,?,?)",
                              (r["id"], r["ueberschrift"], r["text"], neu["titel"]))
            c.commit()
            return _dok_dict(_dok(c, did))
        finally:
            c.close()


def entfernen(did: int) -> dict:
    """Datei aus der Ablage nehmen: wiederherstellbar nach „.entfernt/<Zeitstempel>/“ verschoben, nie gelöscht."""
    with _lock:
        c = _conn()
        try:
            d = _dok(c, did)
            quelle = ordner() / d["datei"]
            if quelle.exists():
                ziel_dir = ordner() / ".entfernt" / datetime.now().strftime("%Y%m%d-%H%M%S")
                ziel_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(quelle), str(ziel_dir / quelle.name))
            _fts_entfernen(c, [r["id"] for r in c.execute("SELECT id FROM abschnitte WHERE dok_id=?", (did,))])
            c.execute("DELETE FROM abschnitte WHERE dok_id=?", (did,))
            c.execute("DELETE FROM dokumente WHERE id=?", (did,))
            c.commit()
        finally:
            c.close()
    return {"ok": True, "hinweis": "Die Datei liegt wiederherstellbar im Ablageordner unter „.entfernt“."}


def oeffnen(did: int, seite: int = 0, finder: bool = False) -> dict:
    c = _conn()
    try:
        d = _dok(c, did)
    finally:
        c.close()
    p = ordner() / d["datei"]
    if not p.exists():
        raise Fehler("Die Datei ist nicht mehr im Ablageordner.", 404)
    if sys.platform != "darwin":
        return {"ok": False, "pfad": str(p)}
    if finder:
        subprocess.run(["open", "-R", str(p)])
    elif seite and p.suffix.lower() == ".pdf":
        # Vorschau öffnet die Seite nicht gezielt; Seite wird in der Oberfläche genannt
        subprocess.run(["open", str(p)])
    else:
        subprocess.run(["open", str(p)])
    return {"ok": True, "pfad": str(p)}


def ordner_oeffnen() -> dict:
    p = ordner()
    if sys.platform == "darwin":
        subprocess.run(["open", str(p)])
    return {"ok": True, "pfad": str(p)}


def abschnitt(aid: int) -> dict:
    """Ganze Fundstelle samt Nachbarn (für die Anzeige „mehr lesen“)."""
    c = _conn()
    try:
        a = c.execute("SELECT * FROM abschnitte WHERE id=?", (aid,)).fetchone()
        if not a:
            raise Fehler("Fundstelle nicht gefunden.", 404)
        d = _dok(c, a["dok_id"])
        rows = c.execute("SELECT * FROM abschnitte WHERE dok_id=? AND nr BETWEEN ? AND ? ORDER BY nr",
                         (a["dok_id"], a["nr"] - 1, a["nr"] + 1)).fetchall()
    finally:
        c.close()
    return {"dokument": _dok_dict(d), "abschnitt": dict(a), "umgebung": [dict(r) for r in rows]}


# ------------------------------------------------------------------ Suche

_STOPP = set("""aber alle allem allen aller alles als also am an ander andere anderen auch auf aus bei beim bin bis bzw da
dabei damit dann das dass dem den denen der deren des dessen die dies diese diesem diesen dieser dieses doch dort durch ein
eine einem einen einer eines einige er es etwa für gegen hat hatte hatten hier ich ihr im in ins ist jede jedem jeden jeder
jedes kann keine können konnte man mehr mit muss müssen nach nicht noch nur ob oder ohne sich sie sind so sowie soll sollte
über um und uns unter vom von vor war waren was weil wenn werden wie wird wir wurde wurden zu zum zur zwischen sowie
the and for with that this from are was were has have not all any can its into of on or to by as be an at it is
gemäß bereits jedoch wurde lediglich zudem obwohl teils konkret ermittelt festgestellt dokument seite""".split())


def _woerter(text: str) -> list[str]:
    return re.findall(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß\-]{2,}", text or "")


def _stamm(w: str) -> str:
    w = w.lower().strip("-")
    for end in ("ungen", "heiten", "keiten", "ung", "heit", "keit", "lich", "ische", "isch", "en", "er", "es", "em", "e", "n", "s"):
        if len(w) - len(end) >= 4 and w.endswith(end):
            return w[: -len(end)]
    return w


def _suchbegriffe(text: str, max_begriffe: int = 30) -> list[str]:
    """Aussagekräftige Wortstämme aus einem (auch langen) Text; häufige zuerst, Reihenfolge stabil."""
    zaehl: dict[str, int] = {}
    for w in _woerter(text):
        if w.lower() in _STOPP or len(w) < 3:
            continue
        for teil in w.split("-"):
            if len(teil) < 3 or teil.lower() in _STOPP:
                continue
            s = _stamm(teil)
            zaehl[s] = zaehl.get(s, 0) + 1
    return [w for w, _ in sorted(zaehl.items(), key=lambda x: (-x[1], -len(x[0])))][:max_begriffe]


def _kennungen(text: str) -> list[str]:
    """Genannte Kapitel/Controls im Suchtext („A.8.8“, „8.8“, „§ 8a“)."""
    out = []
    for m in re.finditer(r"\b(?:A\.?\s?)?(\d{1,2}\.\d{1,2}(?:\.\d{1,2})?)\b|§\s?(\d+[a-z]?)", text or ""):
        k = m.group(1) or ("§ " + m.group(2))
        if k not in out:
            out.append(k)
    return out


def _fts_anfrage(begriffe: list[str]) -> str:
    teile = []
    for b in begriffe:
        b = re.sub(r"[^\wÄÖÜäöüß]", "", b)
        if len(b) >= 3:
            teile.append(f'"{b}"*')
    return " OR ".join(teile)


def _filter_sql(kategorien, dokument, filter_text, nur_ki) -> tuple[str, list]:
    w, p = [], []
    if kategorien:
        w.append(f"d.kategorie IN ({','.join('?' * len(kategorien))})")
        p += list(kategorien)
    if dokument:
        w.append("d.id=?")
        p.append(int(dokument))
    if filter_text:
        # „27002“ → nur Dokumente, deren Titel/Datei/Schlagworte das enthalten
        w.append("(d.titel LIKE ? OR d.datei LIKE ? OR d.schlagworte LIKE ?)")
        p += [f"%{filter_text}%"] * 3
    if nur_ki:
        w.append("d.ki=1")
    return (" AND " + " AND ".join(w)) if w else "", p


def _ausschnitt(text: str, begriffe: list[str], laenge: int = 320) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    if len(t) <= laenge:
        return t
    tl = t.lower()
    pos = [tl.find(b) for b in begriffe if tl.find(b) >= 0]
    start = max(0, min(pos) - 80) if pos else 0
    s = t[start:start + laenge]
    return ("… " if start else "") + s + (" …" if start + laenge < len(t) else "")


def suchen(text: str, limit: int = 10, kategorien: list[str] | None = None, dokument: int | None = None,
           filter: str = "", nur_ki: bool = False, je_dokument: int = 0) -> list[dict]:
    """Fundstellen zu einem Suchtext (Stichworte oder ganzer Feststellungstext).

    Rückgabe je Fundstelle: abschnitt_id, dok_id, titel, kategorie, datei, seite, kennung, ueberschrift, text (ganz),
    ausschnitt (kurz, um die Treffer herum), punkte (höher = besser).
    filter: Teil von Titel/Dateiname/Schlagworten, z. B. „27002“. nur_ki: nur Dokumente mit Haken „KI“.
    je_dokument > 0 begrenzt die Treffer je Dokument.
    """
    text = str(text or "").strip()
    if not text:
        return []
    begriffe = _suchbegriffe(text)
    kenn = _kennungen(text)
    if not begriffe and not kenn:
        return []
    wsql, wp = _filter_sql(kategorien, dokument, filter, nur_ki)
    c = _conn()
    try:
        roh: list[tuple[float, sqlite3.Row]] = []
        if _fts and begriffe:
            q = _fts_anfrage(begriffe)
            try:
                rows = c.execute(
                    "SELECT a.*, d.titel, d.kategorie, d.datei, bm25(abschnitte_fts, 4.0, 1.0, 0.5) AS rang "
                    "FROM abschnitte_fts f JOIN abschnitte a ON a.id=f.rowid JOIN dokumente d ON d.id=a.dok_id "
                    f"WHERE abschnitte_fts MATCH ?{wsql} ORDER BY rang LIMIT ?", (q, *wp, max(60, limit * 6))).fetchall()
                roh = [(-r["rang"], r) for r in rows]
            except sqlite3.OperationalError:
                roh = []
        elif begriffe:
            roh = _python_suche(c, begriffe, wsql, wp, max(60, limit * 6))
        # Kennungen (z. B. „8.8“) gezielt dazu: Überschrift trägt genau diese Kennung
        for k in kenn[:6]:
            for r in c.execute("SELECT a.*, d.titel, d.kategorie, d.datei FROM abschnitte a JOIN dokumente d ON d.id=a.dok_id "
                               f"WHERE (a.kennung=? OR a.kennung=?){wsql} LIMIT 6", (k, "A." + k, *wp)).fetchall():
                roh.append((5.0, r))
    finally:
        c.close()
    # Punkte zusammenführen, Abdeckung der Suchbegriffe belohnen
    beste: dict[int, dict] = {}
    for punkte, r in roh:
        t = (r["ueberschrift"] + " " + r["text"]).lower()
        abdeckung = sum(1 for b in begriffe if b in t) / max(1, len(begriffe))
        p = punkte * (0.6 + abdeckung)
        x = beste.get(r["id"])
        if x is None:
            beste[r["id"]] = {"abschnitt_id": r["id"], "dok_id": r["dok_id"], "titel": r["titel"], "kategorie": r["kategorie"],
                              "datei": r["datei"], "seite": r["seite"], "kennung": r["kennung"], "ueberschrift": r["ueberschrift"],
                              "text": r["text"], "ausschnitt": _ausschnitt(r["text"], begriffe), "punkte": round(p, 3)}
        else:
            x["punkte"] = round(x["punkte"] + p, 3)
    out = sorted(beste.values(), key=lambda x: -x["punkte"])
    if je_dokument:
        zaehl: dict[int, int] = {}
        gefiltert = []
        for x in out:
            zaehl[x["dok_id"]] = zaehl.get(x["dok_id"], 0) + 1
            if zaehl[x["dok_id"]] <= je_dokument:
                gefiltert.append(x)
        out = gefiltert
    return out[:limit]


def _python_suche(c, begriffe, wsql, wp, limit) -> list[tuple[float, sqlite3.Row]]:
    """Ersatz ohne FTS5: einfache BM25-ähnliche Wertung über alle Fundstellen."""
    rows = c.execute(f"SELECT a.*, d.titel, d.kategorie, d.datei FROM abschnitte a JOIN dokumente d ON d.id=a.dok_id WHERE 1=1{wsql}",
                     wp).fetchall()
    n = len(rows) or 1
    texte = [(r["ueberschrift"] + " " + r["text"]).lower() for r in rows]
    df = {b: sum(1 for t in texte if b in t) for b in begriffe}
    out = []
    for r, t in zip(rows, texte):
        s = 0.0
        for b in begriffe:
            tf = t.count(b)
            if tf:
                idf = math.log(1 + (n - df[b] + 0.5) / (df[b] + 0.5))
                s += idf * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * len(t) / 1500))
                if b in r["ueberschrift"].lower():
                    s += idf * 2
        if s > 0:
            out.append((s, r))
    out.sort(key=lambda x: -x[0])
    return out[:limit]


def kapitel(text: str, filter: str = "", limit: int = 8, kategorien: list[str] | None = None) -> list[dict]:
    """Passende Kapitel/Controls aus den abgelegten Dokumenten, je Überschrift zusammengefasst.

    Beispiel: kapitel(feststellung, filter="27002") → [{"kennung": "8.8", "titel": "Handhabung von technischen
    Schwachstellen", "dokument": "ISO/IEC 27002:2022", "dok_id": 3, "seite": 115, "punkte": 12.4}, …]
    Nur Fundstellen mit erkannter Überschrift zählen. Die Zuordnung zur ISO-27001-Kennung (8.8 → A.8.8) macht der
    Aufrufer; hier steht die Kennung so, wie sie im Dokument steht.
    """
    treffer = suchen(text, limit=60, kategorien=kategorien, filter=filter)
    gruppen: dict[tuple, dict] = {}
    for t in treffer:
        if not t["kennung"]:
            continue
        titel = re.sub(r"^\s*" + re.escape(t["kennung"]) + r"\.?\s*", "", t["ueberschrift"]).strip()
        key = (t["dok_id"], t["kennung"])
        g = gruppen.setdefault(key, {"kennung": t["kennung"], "titel": titel, "dokument": t["titel"], "dok_id": t["dok_id"],
                                     "seite": t["seite"], "punkte": 0.0, "abschnitt_id": t["abschnitt_id"]})
        g["punkte"] = round(g["punkte"] + t["punkte"], 3)
    return sorted(gruppen.values(), key=lambda g: -g["punkte"])[:limit]


def ki_kontext(text: str, max_zeichen: int = 5000, filter: str = "", limit: int = 6) -> str:
    """Textblock mit den besten Fundstellen (nur Dokumente mit Haken „KI“) für einen Prompt; leer ohne Treffer."""
    try:
        treffer = suchen(text, limit=limit * 2, filter=filter, nur_ki=True, je_dokument=3)
    except Exception as e:
        print(f"Wissensablage: {e}", file=sys.stderr)
        return ""
    teile, laenge = [], 0
    for t in treffer[:limit]:
        quelle = f"{t['titel']}" + (f", S. {t['seite']}" if t["seite"] else "") + (f", {t['ueberschrift']}" if t["ueberschrift"] else "")
        stueck = re.sub(r"[ \t]+", " ", t["text"]).strip()
        rest = max_zeichen - laenge
        if rest < 300:
            break
        stueck = stueck[: rest - len(quelle) - 20]
        teile.append(f"[{quelle}]\n{stueck}")
        laenge += len(stueck) + len(quelle) + 4
    return "\n\n".join(teile)


def ki_nutzung() -> dict:
    """Wo die Wissensablage den KI-Prompts Auszüge beilegt (Einstellung auf der Seite Wissensablage)."""
    v = config.load().get("wissen_ki") or {}
    return {"feststellung": v.get("feststellung", True), "audittrail": v.get("audittrail", True)}


def ki_nutzung_speichern(werte: dict) -> dict:
    neu = {k: bool(werte.get(k)) for k in ("feststellung", "audittrail") if k in (werte or {})}
    v = dict(config.load().get("wissen_ki") or {})
    v.update(neu)
    config.save({"wissen_ki": v})
    return ki_nutzung()


def kontext_fuer(einsatz: str, text: str, max_zeichen: int = 4000) -> str:
    """Prompt-Baustein für einen Einsatzfall, sofern dort eingeschaltet und Fundstellen vorhanden."""
    if not ki_nutzung().get(einsatz):
        return ""
    k = ki_kontext(text, max_zeichen=max_zeichen)
    if not k:
        return ""
    return ("AUSZÜGE AUS DER WISSENSABLAGE (Normen, Gesetze, Leitfäden; nur zur fachlichen Einordnung und für passende "
            "Kapitel/Controls – nicht wörtlich zitieren, nichts daraus erfinden, was der Text nicht belegt):\n" + k)
