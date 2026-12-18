"""DQS-Audit: ISO-27001-Checkliste „ISMS_F003_Checkliste AM_ISO 27001“ (Excel) – Reiter bei den Dokumenten (Ben, 18.12.2026).

- Die Vorlage liegt im DQS-Vorlagenordner und wird für jedes DQS-Audit mit angelegt (Auswahl gesetzt, nach dem Anlegen
  aus der Vorlage kopiert, falls sie fehlt).
- Blatt „Annex A“: je Control (Zeilen mit Sortierung P01-01 …) die Spalten D „Referenz Dokumente“, E „Audit Nachweise“,
  F–I Bewertung je Auditart (Stufe 1, Stufe 2/Re, Ü1, Ü2; Auswahlliste checked/str/OFI/nc2/NC1/open/n.a.) und
  J „Verbesserungen/Maßnahmen, n.a.“; Kopf: AZ, Unternehmen, Auditor, Monat, Jahr, Sprache.
- Gefüllt wird aus dem Audit und bei jeder Änderung der Notizen/Feststellungen aktualisiert (zusammen mit der Bewertung
  des Managementsystems, app/dqs_bewertung.anstossen):
  * Sessions der Auditplanung, deren Normbezug das Control nennt und zu denen es Notizen gibt → Nachweise (E),
    eingesehene Dokumente (D), Bewertung „checked“ (Stufe-1-Sessions in Spalte F).
  * Feststellungen mit dem Control in Hauptbezug/weiteren Controls → Bewertung NC A = NC1, NC B = nc2, VP/IS = OFI,
    positive Feststellung = str (die schwerste zählt) und Text in J. (Zuordnung IS → OFI ist meine Lesart.)
  * Nachweise: mit KI (Einsatzfall dqs_checkliste) als kurze Aussage je Control, sonst die passenden Sätze der Notizen.
- Ben kann jedes Feld im Reiter selbst setzen; eigene Werte gehen vor und werden nie automatisch überschrieben.
- Grün/Rot-Status: Pflichtfelder laut Prüfplan (Blatt „Prüfplan“, P = Pflicht für die Auditart) und Kopf; offene Felder
  werden aufgelistet (Sprung zum Feld im Reiter).
- Schreiben in die Excel-Datei: XML direkt (openpyxl würde die Auswahllisten der Vorlage verlieren), vorher Sicherung;
  wurde die Datei außerhalb der App geändert, wird nichts geschrieben, bis Ben entscheidet (Excel-Werte übernehmen oder
  App-Stand schreiben). Ist die Datei in Excel geöffnet, wird gewartet.
"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from . import audits, db, wordsync

KIND = "iso_checkliste"
ZWECK = "dqs_checkliste"
MUSTER = re.compile(r"(?i)ISMS[_\s-]*F\s*0*03|checkliste.*27001")
SUFFIXE = (".xlsx", ".xlsm")
WERTE = ["checked", "str", "OFI", "nc2", "NC1", "open", "n.a."]
SCHWERE = {"NC1": 5, "nc2": 4, "OFI": 3, "str": 2, "checked": 1}
SPALTEN = {"F": "Stufe 1", "G": "Stufe 2 / Re", "H": "Ü1", "I": "Ü2"}
PLAN_SPALTE = {"F": "F", "G": "H", "H": "J", "I": "L"}   # Prüfplan: P/O-Spalte je Auditart
KOPF = [("C1", "AZ / Ref", True), ("C2", "Unternehmen", True), ("F1", "Auditor", True), ("C4", "Monat", True),
        ("C5", "Jahr", True), ("D7", "Sprache", True), ("C3", "Scope (ausgeblendet)", False)]
FELDER = {"D": "Referenz Dokumente", "E": "Audit Nachweise", "J": "Verbesserungen/Maßnahmen, n.a."}
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"


class Fehler(audits.Fehler):
    pass


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


# ------------------------------------------------------------------ Vorlage und Datei im Auditordner

def vorlage(root) -> str | None:
    if not root or not root.is_dir():
        return None
    for p in sorted(root.rglob("*"), key=lambda x: str(x).lower()):
        rel = p.relative_to(root)
        if p.is_file() and p.suffix.lower() in SUFFIXE and MUSTER.search(p.name) \
                and not any(t.startswith((".", "~$")) for t in rel.parts):
            return rel.as_posix()
    return None


def datei(audit_id: str) -> Path | None:
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if not folder or not folder.exists():
        return None
    rel = vorlage(audits.template_root("DQS"))
    if rel:
        for d in audits._docs_der_vorlage(audit_id, rel):
            p = folder / d["rel_path"]
            if p.exists():
                return p
    for p in sorted(folder.glob("*")):
        if p.is_file() and p.suffix.lower() in SUFFIXE and MUSTER.search(p.name) and not p.name.startswith("~$"):
            return p
    return None


def abgleich(audit_id: str) -> dict:
    """Ben (18.12.2026): Die Checkliste muss für jedes DQS-Audit mit erstellt werden."""
    a = audits.get_audit(audit_id)
    if audits.stelle_von(a) != "DQS":
        return {}
    rel = vorlage(audits.template_root("DQS"))
    if not rel:
        return {}
    if a["phase"] != "angelegt":
        row = db.conn().execute("SELECT selected FROM selections WHERE audit_id=? AND rel_path=?", (audit_id, rel)).fetchone()
        if not (row and row["selected"]):
            audits.set_selection(audit_id, rel, True)
        return {}
    if datei(audit_id):
        return {}
    folder = audits.audit_folder(a)
    if not folder or not folder.exists():
        return {}
    res = audits.copy_templates(audit_id, [rel])
    audits.write_snapshot(audit_id)
    neu = [k["ziel"] for k in res.get("kopiert") or [] if k.get("ziel")]
    return {"neu": neu, "hinweis": "ISO-27001-Checkliste angelegt."} if neu else {}


# ------------------------------------------------------------------ XLSX lesen/schreiben (ohne openpyxl)

def _blatt_pfade(z: zipfile.ZipFile) -> dict:
    wb = z.read("xl/workbook.xml").decode("utf-8")
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    ziel = {m.group(1): m.group(2) for m in re.finditer(r'<Relationship [^>]*?Id="([^"]+)"[^>]*?Target="([^"]+)"', rels)}
    ziel.update({m.group(2): m.group(1) for m in re.finditer(r'<Relationship [^>]*?Target="([^"]+)"[^>]*?Id="([^"]+)"', rels)})
    out = {}
    for m in re.finditer(r'<sheet [^>]*?name="([^"]+)"[^>]*?r:id="([^"]+)"', wb):
        t = ziel.get(m.group(2), "")
        t = t.lstrip("/")
        out[_unxml(m.group(1)).strip()] = t if t.startswith("xl/") else "xl/" + t
    return out


def _unxml(s: str) -> str:
    import html
    return html.unescape(s).replace("\r", "")


def _shared(z: zipfile.ZipFile) -> list[str]:
    try:
        x = z.read("xl/sharedStrings.xml").decode("utf-8")
    except KeyError:
        return []
    out = []
    for si in re.findall(r"<si>(.*?)</si>", x, re.S):
        out.append(_unxml("".join(re.findall(r"<t(?:\s[^>]*)?>(.*?)</t>", si, re.S))))
    return out


_ZELLE = re.compile(r'<c r="([A-Z]+)(\d+)"([^>]*?)(?:/>|>(.*?)</c>)', re.S)


def _zellwert(attr: str, inhalt: str, sst: list[str]):
    inhalt = inhalt or ""
    t = re.search(r'\st="([^"]+)"', attr)
    t = t.group(1) if t else ""
    if t == "inlineStr":
        return _unxml("".join(re.findall(r"<t(?:\s[^>]*)?>(.*?)</t>", inhalt, re.S)))
    v = re.search(r"<v(?:\s[^>]*)?>(.*?)</v>", inhalt, re.S)
    if not v:
        return ""
    v = _unxml(v.group(1))
    if t == "s":
        try:
            return sst[int(v)]
        except (ValueError, IndexError):
            return ""
    if t in ("str", "e", "b"):
        return v
    try:
        f = float(v)
        return int(f) if f.is_integer() else f
    except ValueError:
        return v


def zellen_lesen(pfad: Path, blatt: str) -> dict:
    """{„E9“: Wert} eines Blatts (Formeln: zwischengespeicherter Wert)."""
    with zipfile.ZipFile(pfad) as z:
        sst = _shared(z)
        pf = _blatt_pfade(z)
        name = next((k for k in pf if k.lower() == blatt.lower()), None) \
            or next((k for k in pf if k.lower().startswith(blatt.lower())), None)
        if not name:
            return {}
        x = z.read(pf[name]).decode("utf-8")
    return {m.group(1) + m.group(2): _zellwert(m.group(3), m.group(4), sst) for m in _ZELLE.finditer(x)}


def _spalte_nr(c: str) -> int:
    n = 0
    for ch in c:
        n = n * 26 + ord(ch) - 64
    return n


def _zelle_xml(ref: str, stil: str, wert) -> str:
    s = f' s="{stil}"' if stil else ""
    if wert is None or wert == "":
        return f'<c r="{ref}"{s}/>'
    if isinstance(wert, (int, float)) and not isinstance(wert, bool):
        return f'<c r="{ref}"{s}><v>{wert}</v></c>'
    t = escape(str(wert)).replace("\r", "")
    return f'<c r="{ref}"{s} t="inlineStr"><is><t xml:space="preserve">{t}</t></is></c>'


def zellen_setzen(xml: str, werte: dict, formeln_weg: set) -> str:
    """Zellen eines Blatt-XML setzen; fehlende Zellen werden eingefügt. formeln_weg: Zellen, deren Formel entfällt
    (auch wenn kein Wert gesetzt wird)."""
    je_zeile: dict = {}
    for ref in set(werte) | set(formeln_weg):
        m = re.fullmatch(r"([A-Z]+)(\d+)", ref)
        je_zeile.setdefault(int(m.group(2)), []).append(ref)

    def zeile(mz):
        r = int(mz.group(1))
        refs = je_zeile.get(r)
        if not refs:
            return mz.group(0)
        kopf, inhalt = mz.group(2), mz.group(3) or ""
        zellen = [[m.group(1) + m.group(2), m.group(0), m.group(3)] for m in _ZELLE.finditer(inhalt)]
        vorhanden = {z[0] for z in zellen}
        for ref in refs:
            stil_m = None
            for z in zellen:
                if z[0] == ref:
                    stil_m = re.search(r'\ss="(\d+)"', z[2])
                    if ref in werte:
                        z[1] = _zelle_xml(ref, stil_m.group(1) if stil_m else "", werte[ref])
                    elif re.search(r"<f[ >/]", z[1]):
                        z[1] = _zelle_xml(ref, stil_m.group(1) if stil_m else "", "")
            if ref not in vorhanden and ref in werte:
                zellen.append([ref, _zelle_xml(ref, "", werte[ref]), ""])
        zellen.sort(key=lambda z: _spalte_nr(re.match(r"[A-Z]+", z[0]).group(0)))
        return f'<row r="{r}"{kopf}>' + "".join(z[1] for z in zellen) + "</row>"

    neu = re.sub(r'<row r="(\d+)"([^>]*?)(?:/>|>(.*?)</row>)', zeile, xml, flags=re.S)
    fehlend = sorted(r for r in je_zeile if not re.search(rf'<row r="{r}"[ >/]', neu))
    for r in fehlend:   # ganz neue Zeilen (kommt in der Vorlage nicht vor) – an der richtigen Stelle einfügen
        refs = sorted((x for x in je_zeile[r] if x in werte), key=lambda x: _spalte_nr(re.match(r"[A-Z]+", x).group(0)))
        if not refs:
            continue
        row = f'<row r="{r}">' + "".join(_zelle_xml(x, "", werte[x]) for x in refs) + "</row>"
        nach = [int(m.group(1)) for m in re.finditer(r'<row r="(\d+)"', neu) if int(m.group(1)) > r]
        if nach:
            i = neu.index(f'<row r="{nach[0]}"')
            neu = neu[:i] + row + neu[i:]
        else:
            neu = neu.replace("</sheetData>", row + "</sheetData>").replace("<sheetData/>", f"<sheetData>{row}</sheetData>")
    return neu


def schreiben(pfad: Path, werte: dict, formeln_weg: set) -> None:
    """Werte ins Blatt „Annex A“ schreiben (Datei wird ersetzt; Sicherung macht der Aufrufer)."""
    tmp = pfad.with_name(pfad.name + ".neu")
    with zipfile.ZipFile(pfad) as zin:
        pf = _blatt_pfade(zin)
        blatt = next((v for k, v in pf.items() if k.lower() == "annex a"), None) or list(pf.values())[0]
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                daten = zin.read(item.filename)
                if item.filename == "xl/calcChain.xml":
                    continue   # Excel baut die Berechnungskette neu auf (entfernte Formeln sonst „reparieren“)
                if item.filename == blatt:
                    x = zellen_setzen(daten.decode("utf-8"), werte, formeln_weg)
                    # zwischengespeicherte Formelergebnisse (z. B. Anzahl der Abweichungen) verwerfen → werden neu berechnet
                    x = re.sub(r'(<f(?:\s[^>]*)?(?:/>|>[^<]*</f>))<v(?:\s[^>]*)?>[^<]*</v>', r"\1", x)
                    daten = x.encode("utf-8")
                elif item.filename == "xl/workbook.xml":
                    x = daten.decode("utf-8")
                    if "fullCalcOnLoad" not in x:
                        x = re.sub(r"<calcPr([^>]*?)(/?)>", r'<calcPr\1 fullCalcOnLoad="1"\2>', x, count=1)
                    daten = x.encode("utf-8")
                elif item.filename == "[Content_Types].xml":
                    daten = re.sub(r'<Override[^>]*?PartName="/xl/calcChain.xml"[^>]*?/>', "", daten.decode("utf-8")).encode("utf-8")
                elif item.filename == "xl/_rels/workbook.xml.rels":
                    daten = re.sub(r'<Relationship[^>]*?Target="[^"]*calcChain.xml"[^>]*?/>', "", daten.decode("utf-8")).encode("utf-8")
                zout.writestr(item, daten)
    tmp.replace(pfad)


# ------------------------------------------------------------------ Aufbau der Checkliste (aus der Datei)

_aufbau_cache: dict = {}


def aufbau(pfad: Path) -> dict:
    """Zeilen der Controls: {zeile, sort, control (A.5.01), nr (5.1), titel, prozess, plan {F: P/O …}}."""
    k = (str(pfad), pfad.stat().st_mtime)
    if k in _aufbau_cache:
        return _aufbau_cache[k]
    a = zellen_lesen(pfad, "Annex A")
    try:
        p = zellen_lesen(pfad, "Prüfplan")
    except Exception:
        p = {}
    zeilen = []
    for r in range(1, 400):
        sort = str(a.get(f"K{r}") or "").strip()
        if not re.fullmatch(r"P\d{2}-\d{2}", sort):
            continue
        ref = str(a.get(f"N{r}") or a.get(f"B{r}") or "")
        kopf = ref.split("\n", 1)
        control = kopf[0].strip()
        if not re.fullmatch(r"A\.\d+\.\d+", control):
            nr = str(a.get(f"M{r}") or "").strip()
            m = re.fullmatch(r"(\d+)\.(\d+)", nr)
            control = f"A.{m.group(1)}.{int(m.group(2)):02d}" if m else nr
        zeilen.append({"zeile": r, "sort": sort, "control": control, "titel": (kopf[1] if len(kopf) > 1 else "").strip(),
                       "massnahme": str(a.get(f"O{r}") or "").strip(),
                       "prozess": str(a.get(f"S{r}") or a.get(f"A{r}") or "").strip(),
                       "plan": {s: str(p.get(f"{ps}{r}") or "").strip().upper() for s, ps in PLAN_SPALTE.items()}})
    out = {"zeilen": zeilen, "werte": a}
    _aufbau_cache.clear()
    _aufbau_cache[k] = out
    return out


# ------------------------------------------------------------------ Zustand

def zustand(audit_id: str) -> dict:
    r = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind=? ORDER BY id LIMIT 1",
                          (audit_id, KIND)).fetchone()
    return {**db.pj(r["data"], {}), "_id": r["id"]} if r else {}


def _speichern(audit_id: str, z: dict) -> None:
    d = {k: v for k, v in z.items() if not k.startswith("_")}
    with db.tx() as con:
        if z.get("_id"):
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind=?",
                        (db.j(d), db.now(), z["_id"], audit_id, KIND))
        else:
            cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                              (audit_id, KIND, db.j(d), 0, db.now(), db.now()))
            z["_id"] = cur.lastrowid


def _sha(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()


# ------------------------------------------------------------------ Material aus dem Audit

def hauptspalte(sd: dict, z: dict | None = None) -> str:
    """Bewertungsspalte für dieses Audit: G = Stufe 2 / Rezertifizierung, H = Ü1, I = Ü2 (F nur für Stufe-1-Sessions)."""
    if z and z.get("spalte") in SPALTEN:
        return z["spalte"]
    art = " ".join(str(sd.get(f"Auditart{i}") or "") for i in range(1, 5)).lower()
    if re.search(r"überwachung|surveillance|\bü\s*[12]\b|\büa\s*[12]\b", art):
        if re.search(r"(?:überwachung\w*|surveillance|ü|üa)\s*(?:audit\s*)?2\b|\b2\.\s*überwachung", art):
            return "I"
        return "H"
    return "G"


def _referenzen(text: str) -> list[str]:
    from . import dqs_feststellungen
    try:
        return dqs_feststellungen._referenzen(text)[0]
    except Exception:
        return []


def _prozess_nr(text: str) -> str:
    m = re.search(r"\bP\s*0?(\d{1,2})\b", str(text or ""))
    return f"P{int(m.group(1)):02d}" if m else ""


def _saetze(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", str(text or "")) if len(s.strip()) > 15]


def _stamm(w: str) -> str:
    return w if len(w) <= 6 else w[:max(6, len(w) - 2)]


def _staemme(t: str) -> set:
    stop = {"informationen", "information", "organisation", "maßnahme", "müssen", "werden", "sowie", "andere", "anderen",
            "zugehörigen", "zugehörige", "sicherheit", "informationssicherheit", "angemessen", "entsprechend"}
    return {_stamm(w) for w in re.findall(r"[a-zäöüß]{5,}", str(t or "").lower()) if w not in stop}


def material(audit_id: str, zeilen: list[dict]) -> dict:
    """Je Control: Sessions mit Notizen, eingesehene Dokumente, Feststellungen."""
    from . import bericht, eigennotizen, planung
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    controls = {z["control"]: z for z in zeilen}
    je_prozess: dict = {}
    for z in zeilen:
        je_prozess.setdefault(_prozess_nr(z["prozess"]), []).append(z["control"])
    plan = {}
    for t in planung.tage(audit_id):
        for zl in t.get("zeilen") or []:
            if zl.get("uid"):
                plan[zl["uid"]] = zl
    notizen = {n.get("session"): n for n in bericht._items(audit_id, "eigennotiz")}
    try:
        sessions = eigennotizen.sessions(audit_id, sd)
    except Exception:
        sessions = []
    out = {c: {"sessions": [], "dokumente": [], "feststellungen": []} for c in controls}
    for s in sessions:
        if s["id"] == eigennotizen.ALLGEMEIN:
            continue
        n = notizen.get(s["id"]) or {}
        txt = [str(n.get("notiz") or "").strip()] + [str(t.get("text") or "").strip() for t in n.get("aus_transkripten") or []
                                                     if isinstance(t, dict) and not t.get("in_notiz")]
        txt = "\n".join(t for t in txt if t)
        doks = [x.strip() for x in str(n.get("dokumente") or "").splitlines() if x.strip()]
        if not txt and not doks:
            continue   # nur Sessions, zu denen schon etwas aufgeschrieben ist
        zl = plan.get(s["id"]) or {}
        norm = str(zl.get("norm") or "")
        cs = [c for c in _referenzen(norm) if c in controls]
        if not cs:   # ohne Controls im Normbezug: Prozess „P05 …“ im Thema → alle Controls des Prozesses
            cs = je_prozess.get(_prozess_nr(s.get("thema") or "") or "\x00", [])
        for c in cs:
            out[c]["sessions"].append({"id": s["id"], "nr": s.get("nr") or "", "thema": s.get("thema") or "",
                                       "datum": s.get("datum") or "", "partner": s.get("partner") or "",
                                       "stufe1": bool(s.get("stufe1")), "text": txt})
            for d in doks:
                if d not in out[c]["dokumente"]:
                    out[c]["dokumente"].append(d)
    zuord, _ = fs_zuordnung(audit_id, controls)
    for c, fs in zuord.items():
        out[c]["feststellungen"] = fs
    return out


def fs_zuordnung(audit_id: str, controls) -> tuple[dict, list]:
    """Ben (18.12.2026): Die Checkliste muss 1:1 zur validierten Feststellungsliste passen (führend ist die Liste).
    Jede Feststellung kommt in genau EIN Control: ihren Hauptbezug; ist der schon durch eine andere Feststellung belegt,
    das nächste freie Control aus Hauptbezug/weiteren Kapiteln. Weitere betroffene Controls bekommen KEINE Bewertung.
    -> ({control: [feststellung]}, [nicht zuordenbare Feststellungen])"""
    from . import bericht
    controls = set(controls)
    fs = []
    for f in bericht._items(audit_id, "feststellung"):
        b = _bewertung(str(f.get("einstufung") or ""))
        fs.append({"einstufung": str(f.get("einstufung") or ""), "nr": f.get("nr") or "", "wert": b,
                   "text": str(f.get("sachverhalt") or f.get("rohtext") or "").strip(),
                   "nachweis": str(f.get("nachweis") or "").strip(),
                   "kriterium": str(f.get("kriterium") or "").strip(),
                   "kand": [c for c in dict.fromkeys(_referenzen(f.get("kriterium")) + _referenzen(f.get("kriterium_weitere")))
                            if c in controls]})
    zuord: dict = {}
    ohne = []
    for f in sorted(fs, key=lambda x: -SCHWERE.get(x["wert"], 0)):   # schwerste zuerst auf den Hauptbezug
        if f["wert"] == "checked":       # Anmerkung o. Ä.: keine eigene Bewertung, nur Nachweis
            if f["kand"]:
                zuord.setdefault(f["kand"][0], []).append(f)
            continue
        if not f["kand"]:
            ohne.append(f)
            continue
        frei = [c for c in f["kand"] if not any(x["wert"] != "checked" for x in zuord.get(c, []))]
        c = (frei or f["kand"])[0]
        f["geteilt"] = not frei
        zuord.setdefault(c, []).append(f)
    return zuord, ohne


def fs_abgleich(audit_id: str, ab: dict, werte: dict, haupt: str) -> dict:
    """Zählt je Bewertung (NC1, nc2, OFI, str) Feststellungen und Zellen der Hauptspalte – muss gleich sein."""
    zuord, ohne = fs_zuordnung(audit_id, [zl["control"] for zl in ab["zeilen"]])
    soll: dict = {}
    for fs in list(zuord.values()) + [ohne]:
        for f in fs:
            if f["wert"] != "checked":
                soll[f["wert"]] = soll.get(f["wert"], 0) + 1
    ist: dict = {}
    for zl in ab["zeilen"]:
        w = werte.get(f"{haupt}{zl['zeile']}")
        if w in ("NC1", "nc2", "OFI", "str"):
            ist[w] = ist.get(w, 0) + 1
    je = [{"wert": w, "label": BEW_LABEL[w], "feststellungen": soll.get(w, 0), "checkliste": ist.get(w, 0)}
          for w in ("NC1", "nc2", "OFI", "str")]
    geteilt = [f"{_kurz(f['einstufung'])} {f['nr']}".strip() for fs in zuord.values() for f in fs if f.get("geteilt")]
    return {"ok": all(x["feststellungen"] == x["checkliste"] for x in je), "je": je,
            "ohne": [{"nr": f["nr"], "einstufung": _kurz(f["einstufung"]), "kriterium": f["kriterium"]} for f in ohne],
            "geteilt": geteilt}


BEW_LABEL = {"NC1": "NC1 (NC A)", "nc2": "nc2 (NC B)", "OFI": "OFI (VP/IS)", "str": "str (positiv)"}


def fs_zellen(audit_id: str, ab: dict, haupt: str) -> dict:
    """{Zelle der Hauptspalte: Bewertung aus der Feststellungsliste} – geht jeder anderen Eingabe vor."""
    zuord, _ = fs_zuordnung(audit_id, [zl["control"] for zl in ab["zeilen"]])
    out = {}
    for zl in ab["zeilen"]:
        w = ""
        for f in zuord.get(zl["control"], []):
            if SCHWERE.get(f["wert"], 0) > SCHWERE.get(w, 0) and f["wert"] != "checked":
                w = f["wert"]
        if w:
            out[f"{haupt}{zl['zeile']}"] = w
    return out


def _bewertung(einstufung: str) -> str:
    e = einstufung.lower()
    if e.startswith("nc a") or "major" in e:
        return "NC1"
    if e.startswith("nc b") or "minor" in e or e.startswith("nc"):
        return "nc2"
    if e.startswith("verbesserung") or e.startswith("vp") or e.startswith("identifizierte"):
        return "OFI"
    if e.startswith("positiv"):
        return "str"
    return "checked"


def _kurz(e: str) -> str:
    e = e.strip()
    m = re.match(r"(NC [AB])|.*\((VP|IS)\)", e)
    if m:
        return m.group(1) or m.group(2)
    return {"positive feststellung": "Positiv"}.get(e.lower(), e)


def _de(iso: str) -> str:
    x = wordsync.parse_date(str(iso or ""))
    return x.strftime("%d.%m.%Y") if x else ""


def nachweis_lokal(z: dict, m: dict) -> str:
    """Ohne KI: je Session Datum, Thema, Gesprächspartner und die zum Control passenden Sätze der Notizen."""
    st = _staemme(z["titel"] + " " + z["massnahme"])
    teile = []
    for s in m["sessions"]:
        saetze = _saetze(s["text"])
        bewertet = sorted(((len(_staemme(x) & st), i, x) for i, x in enumerate(saetze)), key=lambda t: (-t[0], t[1]))
        if len(_norm(s["text"])) <= 500:   # kurze Notiz: ganz übernehmen
            wahl = [(0, i, x) for i, x in enumerate(saetze)]
        else:
            wahl = sorted([b for b in bewertet if b[0] > 0][:3], key=lambda t: t[1]) or [b for b in sorted(bewertet, key=lambda t: t[1])[:2]]
        kopf = " · ".join(x for x in [_de(s["datum"]), s["thema"], f"Gesprächspartner: {s['partner']}" if s["partner"] else ""] if x)
        teile.append(f"{kopf}: " + " ".join(x[2] for x in wahl) if wahl else kopf)
    return "\n".join(teile)


def _material_text(z: dict, m: dict) -> str:
    out = []
    for s in m["sessions"]:
        out.append(f"Session {s['nr']} „{s['thema']}“ am {_de(s['datum'])}" + (f" (Gesprächspartner: {s['partner']})" if s["partner"] else "")
                   + ":\n" + s["text"][:3000])
    if m["dokumente"]:
        out.append("Eingesehene Dokumente: " + "; ".join(m["dokumente"]))
    for f in m["feststellungen"]:
        out.append(f"Feststellung [{f['einstufung']}]: {f['text']}" + (f" – Nachweis: {f['nachweis']}" if f["nachweis"] else ""))
    return "\n".join(out)


def _ki_hash(z: dict, m: dict) -> str:
    from . import ki
    return hashlib.sha1((_material_text(z, m) + ki.prompt(ZWECK)).encode("utf-8")).hexdigest()[:16]


SCHEMA = {"type": "object", "additionalProperties": False, "required": ["eintraege"],
          "properties": {"eintraege": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["control", "text"],
              "properties": {"control": {"type": "string"}, "text": {"type": "string"}}}}}}
BLOCK = 6


def _ki_nachweise(zeilen: list[dict], mat: dict, cache: dict) -> dict:
    """Kurze Nachweis-Aussage je Control per KI (nur für Controls, deren Material sich geändert hat)."""
    from . import fortschritt, ki
    if ki.wahl(ZWECK) == "aus" or not ki.status(ZWECK).get("bereit"):
        return {}
    offen = []
    for z in zeilen:
        m = mat.get(z["control"])
        if not m or not m["sessions"]:
            continue
        h = _ki_hash(z, m)
        if (cache.get(z["control"]) or {}).get("h") != h:
            offen.append((z, h))
    fehler = 0
    for i in range(0, len(offen), BLOCK):
        teil = offen[i:i + BLOCK]
        fortschritt.melden(f"Checkliste: Nachweise {i + 1}–{i + len(teil)} von {len(offen)} …", i, max(1, len(offen)))
        liste = "\n\n".join(f"CONTROL {z['control']} {z['titel']}\nANFORDERUNG: {z['massnahme'][:600]}\nMATERIAL:\n{_material_text(z, mat[z['control']])}"
                            for z, _ in teil)
        prompt = (f"{ki.prompt(ZWECK) or 'Schreibe je Control die objektiven Auditnachweise.'}\n\n{liste}\n\n"
                  "Je Control genau ein Eintrag mit derselben Control-Nummer. Nur Aussagen, die das Material trägt; nichts "
                  "erfinden; keine Personennamen (nur Funktionen). "
                  'JSON-Format: {"eintraege": [{"control": "A.5.01", "text": "..."}]}')
        try:
            r = ki.frage(ki.system(), prompt, ZWECK, SCHEMA)
        except Exception as e:
            print(f"Checkliste: KI-Nachweise nicht erzeugt: {e}")
            fehler += 1
            if fehler >= 2:
                break
            continue
        hs = {z["control"]: h for z, h in teil}
        for x in r.get("eintraege") or []:
            if not isinstance(x, dict):
                continue
            c = str(x.get("control") or "").strip()
            c = next((k for k in hs if k == c or k.replace(".0", ".") == c.replace(".0", ".")), None)
            t = ki.ohne_transkript(str(x.get("text") or "").strip())
            if c and t:
                cache[c] = {"h": hs[c], "text": t}
    return cache


def auto_werte(audit_id: str, ab: dict, z: dict, mit_ki: bool = False) -> dict:
    """Automatisch berechnete Zellwerte {ref: wert}."""
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    haupt = hauptspalte(sd, z)
    werte: dict = {}
    # Kopf
    team = [str(sd.get(k) or "").strip() for k in ("Auditleiter", "Auditor1", "Auditor2", "Auditor3")]
    team = [t for t in dict.fromkeys(team) if t and t != "---"]
    tag = wordsync.parse_date(str(sd.get("Von") or sd.get("Stufe1Von") or ""))
    sprache = str(sd.get("Sprache") or "").strip().lower()
    werte.update({"C1": str(sd.get("DQSAZ") or "").strip(), "C2": str(sd.get("Organisation") or "").strip(),
                  "F1": ", ".join(team), "C4": tag.month if tag else "", "C5": tag.year if tag else "",
                  "D7": "English" if sprache.startswith(("en", "eng")) else "Deutsch",
                  "C3": str(sd.get("Geltungsbereich1") or "").strip()})
    zeilen = ab["zeilen"]
    mat = material(audit_id, zeilen)
    cache = dict(z.get("ki") or {})
    if mit_ki:
        cache = _ki_nachweise(zeilen, mat, cache)
        z["ki"] = cache
    for zl in zeilen:
        r, m = zl["zeile"], mat.get(zl["control"]) or {"sessions": [], "dokumente": [], "feststellungen": []}
        werte[f"D{r}"] = "\n".join(m["dokumente"])
        e = ""
        if m["sessions"]:
            k = cache.get(zl["control"]) or {}
            e = (k.get("text") if k.get("h") == _ki_hash(zl, m) else "") or nachweis_lokal(zl, m)
        fs_nachweise = [f["nachweis"] for f in m["feststellungen"] if f["nachweis"]]
        if fs_nachweise and not e:
            e = "\n".join(dict.fromkeys(fs_nachweise))
        werte[f"E{r}"] = e
        s1 = [s for s in m["sessions"] if s["stufe1"]]
        s2 = [s for s in m["sessions"] if not s["stufe1"]]
        if s1:
            werte[f"F{r}"] = "checked"
        wert = "checked" if s2 or m["feststellungen"] else ""
        for f in m["feststellungen"]:
            if f["wert"] != "checked" and SCHWERE.get(f["wert"], 0) > SCHWERE.get(wert, 0):
                wert = f["wert"]
        if wert:
            werte[f"{haupt}{r}"] = wert
        werte[f"J{r}"] = "\n".join(f"{_kurz(f['einstufung'])}{(' ' + str(f['nr'])) if f['nr'] else ''}: {f['text']}"
                                   for f in m["feststellungen"]
                                   if _bewertung(f["einstufung"]) in ("NC1", "nc2", "OFI") and f["text"])
    return werte


# ------------------------------------------------------------------ Gesamtstand, Status, Schreiben

def _ziel_refs(ab: dict) -> list[str]:
    refs = [k for k, _, _ in KOPF]
    for zl in ab["zeilen"]:
        r = zl["zeile"]
        refs += [f"D{r}", f"E{r}", f"F{r}", f"G{r}", f"H{r}", f"I{r}", f"J{r}"]
    return refs


FS_WERTE = ("NC1", "nc2", "OFI", "str")


def werte_gesamt(auto: dict, z: dict, fs: dict | None = None, haupt: str = "") -> dict:
    """Eigene Werte vor automatischen. Ausnahme (Ben, 18.12.2026, „führend ist meine validierte Liste“): In der
    Hauptspalte kommen NC1/nc2/OFI/str nur aus den Feststellungen (fs = fs_zellen); andere Eingaben werden dort überstimmt."""
    eigen = z.get("eigen") or {}
    werte = {**auto, **{k: v for k, v in eigen.items()}}
    if fs is not None and haupt:
        for ref in [k for k in werte if re.fullmatch(haupt + r"\d+", k)]:
            if ref in fs:
                werte[ref] = fs[ref]
            elif werte.get(ref) in FS_WERTE:
                a = auto.get(ref)
                werte[ref] = "checked" if a in FS_WERTE or _leer(a) else a
        for ref, w in fs.items():
            werte[ref] = w
    return werte


def _gesamt(audit_id: str, ab: dict, auto: dict, z: dict, haupt: str | None = None) -> dict:
    if haupt is None:
        haupt = hauptspalte(audits.get_audit(audit_id)["stammdaten"], z)
    return werte_gesamt(auto, z, fs_zellen(audit_id, ab, haupt), haupt)


def _leer(v) -> bool:
    return v is None or str(v).strip() in ("", " ")


def status(ab: dict, werte: dict, haupt: str, stufe1: bool) -> dict:
    """Offene Pflichtfelder: Kopf, je Control Nachweise, Referenzdokumente, Bewertung der Auditart (Pflicht laut Prüfplan)
    und Verbesserungen/Maßnahmen bei NC/OFI/n.a."""
    offen, optional, gesamt = [], [], 0
    for ref, label, pflicht in KOPF:
        if not pflicht:
            continue
        gesamt += 1
        if _leer(werte.get(ref)):
            offen.append({"ref": ref, "label": label, "zeile": 0, "control": "Kopf"})
    spalten = [haupt] + (["F"] if stufe1 and haupt != "F" else [])
    for zl in ab["zeilen"]:
        r = zl["zeile"]
        pflicht_zeile = any(zl["plan"].get(s, "P") != "O" for s in spalten)
        bew = werte.get(f"{haupt}{r}")
        felder = [(f"{s}{r}", f"Bewertung {SPALTEN[s]}") for s in spalten]
        if bew != "n.a.":
            felder = [(f"D{r}", FELDER["D"]), (f"E{r}", FELDER["E"])] + felder
        if bew in ("NC1", "nc2", "OFI", "n.a."):
            felder.append((f"J{r}", FELDER["J"]))
        for ref, label in felder:
            eintrag = {"ref": ref, "label": label, "zeile": r, "control": zl["control"], "titel": zl["titel"]}
            if pflicht_zeile:
                gesamt += 1
                if _leer(werte.get(ref)):
                    offen.append(eintrag)
            elif _leer(werte.get(ref)):
                optional.append(eintrag)
    return {"offen": offen, "optional": optional, "gesamt": gesamt, "gefuellt": gesamt - len(offen)}


def _material_hash(audit_id: str, z: dict) -> str:
    from . import bericht, ki, planung
    a = audits.get_audit(audit_id)
    notizen = [{k: n.get(k) for k in ("session", "notiz", "dokumente", "aus_transkripten")} for n in bericht._items(audit_id, "eigennotiz")]
    fs = [{k: f.get(k) for k in ("einstufung", "kriterium", "kriterium_weitere", "sachverhalt", "rohtext", "nachweis", "nr")}
          for f in bericht._items(audit_id, "feststellung")]
    roh = "|".join(["v1", json.dumps([notizen, fs, a["stammdaten"]], sort_keys=True, ensure_ascii=False, default=str),
                    json.dumps([t.get("zeilen") for t in planung.tage(audit_id)], sort_keys=True, ensure_ascii=False, default=str),
                    json.dumps(z.get("eigen") or {}, sort_keys=True, ensure_ascii=False), str(z.get("spalte") or ""),
                    ki.wahl(ZWECK), ki.prompt(ZWECK)])
    return hashlib.sha1(roh.encode("utf-8")).hexdigest()[:16]


def noetig(audit_id: str) -> bool:
    try:
        p = datei(audit_id)
        if not p:
            return bool(vorlage(audits.template_root("DQS")))
        z = zustand(audit_id)
        return z.get("material") != _material_hash(audit_id, z)
    except Exception:
        return False


def _in_excel_geaendert(p: Path, z: dict, refs: list[str]) -> dict:
    """Werte, die außerhalb der App in der Datei geändert wurden: {ref: wert in Excel}."""
    if not z.get("sha") or _sha(p) == z["sha"]:
        return {}
    ist = zellen_lesen(p, "Annex A")
    geschrieben = z.get("geschrieben") or {}
    out = {}
    for ref in refs:
        a, b = ist.get(ref, ""), geschrieben.get(ref, "")
        if _norm(a) != _norm(b) and not (_leer(a) and _leer(b)):
            out[ref] = a
    return out


def excel_einlesen(audit_id: str, p: Path | None = None, z: dict | None = None) -> dict:
    """Rücksync (Ben, 18.12.2026): In Excel geänderte Felder in die App übernehmen.
    Hat die App ein Feld seit dem letzten Schreiben nicht geändert, gilt der Excel-Wert (als eigener Wert, wird also nie
    automatisch überschrieben). Hat sich das Feld in App und Excel geändert, bleibt es zur Entscheidung im Reiter.
    -> {uebernommen: [refs], konflikte: {ref: excelwert}}"""
    p = p or datei(audit_id)
    z = z if z is not None else zustand(audit_id)
    if not p or not z.get("sha"):
        return {"uebernommen": [], "konflikte": {}}
    sha = _sha(p)
    if sha == z["sha"] or sha == z.get("sha_gelesen"):
        return {"uebernommen": [], "konflikte": z.get("abweichungen") or {}}
    ab = aufbau(p)
    refs = _ziel_refs(ab)
    abw = _in_excel_geaendert(p, z, refs)
    geschrieben = dict(z.get("geschrieben") or {})
    soll = _gesamt(audit_id, ab, z.get("auto") or {}, z)
    eigen = dict(z.get("eigen") or {})
    uebernommen, konflikte = [], {}
    for ref, wert in abw.items():
        app_unveraendert = _norm(soll.get(ref, "")) == _norm(geschrieben.get(ref, "")) or \
            (_leer(soll.get(ref)) and _leer(geschrieben.get(ref)))
        if app_unveraendert or _norm(soll.get(ref, "")) == _norm(wert):
            eigen[ref] = "" if _leer(wert) else wert
            geschrieben[ref] = "" if _leer(wert) else wert
            uebernommen.append(ref)
        else:
            konflikte[ref] = wert
    z["eigen"] = eigen
    z["geschrieben"] = geschrieben
    if konflikte:
        z["abweichungen"] = konflikte
        z["sha_gelesen"] = sha
    else:
        z["abweichungen"] = {}
        z["sha"] = sha            # Datei ist jetzt wieder der bekannte Stand
        z.pop("sha_gelesen", None)
    if uebernommen:
        z["aus_excel"] = {"zeit": db.now(), "felder": uebernommen}
    _speichern(audit_id, z)
    return {"uebernommen": uebernommen, "konflikte": konflikte}


def ausgeben(audit_id: str, mit_ki: bool = False) -> dict:
    """Werte berechnen und – wenn sich etwas geändert hat – in die Excel-Datei schreiben."""
    p = datei(audit_id)
    if not p:
        return {"datei": None}
    z = zustand(audit_id)
    ab = aufbau(p)
    refs = _ziel_refs(ab)
    auto = auto_werte(audit_id, ab, z, mit_ki=mit_ki)
    erg = {"datei": p.name, "geschrieben": False}
    try:
        ein = excel_einlesen(audit_id, p, z)
    except Exception as e:   # Datei gerade von Excel gesperrt/halb gespeichert → später erneut
        print(f"ISO-27001-Checkliste: Excel-Stand nicht gelesen: {e}")
        erg["gesperrt"] = True
        return erg
    z = zustand(audit_id)
    werte = {r: ("" if v is None else v) for r, v in _gesamt(audit_id, ab, auto, z).items() if r in refs}
    werte = {r: werte.get(r, "") for r in refs}
    if ein["uebernommen"]:
        erg["aus_excel"] = len(ein["uebernommen"])
    if ein["konflikte"]:
        erg["abweichungen"] = len(ein["konflikte"])
        z["auto"] = auto
        _speichern(audit_id, z)
        return erg
    if wordsync.lock_file(p):
        erg["gesperrt"] = True
        z["auto"] = auto
        _speichern(audit_id, z)
        return erg
    geschrieben = z.get("geschrieben") or {}
    formeln = {f"{s}{zl['zeile']}" for zl in ab["zeilen"] for s in "FGHI"}
    if werte != geschrieben or not z.get("sha"):
        a = audits.get_audit(audit_id)
        folder = audits.audit_folder(a)
        wordsync.backup_file(p, folder / audits.MANAGED_DIR / "sicherungen", p.name)
        schreiben(p, werte, formeln)
        z["geschrieben"] = werte
        z["sha"] = _sha(p)
        z["zeit"] = db.now()
        erg["geschrieben"] = True
    z["auto"] = auto
    _speichern(audit_id, z)
    return erg


def aktualisieren(audit_id: str) -> dict:
    if audits.stelle_von(audit_id) != "DQS":
        return {}
    abgleich(audit_id)
    z = zustand(audit_id)
    h = _material_hash(audit_id, z)
    if z.get("material") == h and datei(audit_id) and z.get("sha"):
        return {"unveraendert": True}
    erg = ausgeben(audit_id, mit_ki=True)
    z = zustand(audit_id)
    if not erg.get("abweichungen") and not erg.get("gesperrt"):
        z["material"] = _material_hash(audit_id, z)
        _speichern(audit_id, z)
    return erg


# ------------------------------------------------------------------ Reiter

def ansicht(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    if audits.stelle_von(a) != "DQS":
        raise Fehler("Nur bei DQS-Audits.", 409)
    p = datei(audit_id)
    if not p:
        rel = vorlage(audits.template_root("DQS"))
        return {"datei": None, "vorlage": rel or "",
                "hinweis": ("Die Checkliste wird beim Anlegen des Audits aus der Vorlage kopiert." if rel else
                            "Im DQS-Vorlagenordner wurde keine ISO-27001-Checkliste (ISMS_F003 …xlsx) gefunden.")}
    try:
        excel_einlesen(audit_id, p)
    except Exception as e:   # z. B. Datei gerade von Excel gesperrt/halb geschrieben
        print(f"ISO-27001-Checkliste: Excel-Stand nicht gelesen: {e}")
    z = zustand(audit_id)
    ab = aufbau(p)
    sd = a["stammdaten"]
    haupt = hauptspalte(sd, z)
    stufe1 = _mit_stufe1(audit_id, sd)
    auto = z.get("auto") or auto_werte(audit_id, ab, z)
    eigen = z.get("eigen") or {}
    werte = _gesamt(audit_id, ab, auto, z, haupt)
    st = status(ab, werte, haupt, stufe1)
    abgl = fs_abgleich(audit_id, ab, werte, haupt)
    ueberstimmt = [r for r, v in eigen.items() if re.fullmatch(haupt + r"\d+", r) and v != werte.get(r)]
    from . import dqs_bewertung
    if (z.get("material") != _material_hash(audit_id, z)) and not dqs_bewertung.laeuft(audit_id):
        dqs_bewertung.anstossen(audit_id, sofort=True)
    zeilen = []
    for zl in ab["zeilen"]:
        r = zl["zeile"]
        zeilen.append({**zl, "felder": {s: {"ref": f"{s}{r}", "wert": werte.get(f"{s}{r}", ""), "auto": auto.get(f"{s}{r}", ""),
                                            "eigen": f"{s}{r}" in eigen} for s in "DEFGHIJ"}})
    from . import ki
    return {"datei": p.name, "kopf": [{"ref": k, "label": l, "pflicht": pf, "wert": werte.get(k, ""), "auto": auto.get(k, ""),
                                       "eigen": k in eigen} for k, l, pf in KOPF],
            "spalte": haupt, "spalte_manuell": z.get("spalte") or "", "spalten": SPALTEN, "stufe1": stufe1,
            "werte_liste": WERTE, "zeilen": zeilen, **st, "abweichungen": z.get("abweichungen") or {},
            "gesperrt": bool(wordsync.lock_file(p)), "zeit": z.get("zeit") or "", "aus_excel": z.get("aus_excel") or {},
            "fs_abgleich": abgl, "ueberstimmt": ueberstimmt,
            "laeuft": dqs_bewertung.laeuft(audit_id),
            "ki": {"wahl": ki.wahl(ZWECK), "bereit": bool(ki.status(ZWECK).get("bereit"))}}


def _mit_stufe1(audit_id: str, sd: dict) -> bool:
    """Spalte „Stufe 1“ nur, wenn es eine Stufe 1 gibt (Zeitraum eingetragen oder Stufe-1-Tage in der Planung)."""
    from . import planung
    return bool(str(sd.get("Stufe1Von") or "").strip()) or any(t.get("stufe1") for t in planung.tage(audit_id))


def fuellstand(audit_id: str) -> dict | None:
    """Für die Dokumentreiterleiste: gefüllt/gesamt."""
    try:
        p = datei(audit_id)
        if not p:
            return None
        try:
            excel_einlesen(audit_id, p)
        except Exception as e:
            print(f"ISO-27001-Checkliste: Excel-Stand nicht gelesen: {e}")
        z = zustand(audit_id)
        a = audits.get_audit(audit_id)
        ab = aufbau(p)
        auto = z.get("auto")
        if auto is None:
            return {"datei": p.name, "gefuellt": 0, "gesamt": 1}
        haupt = hauptspalte(a["stammdaten"], z)
        werte = _gesamt(audit_id, ab, auto, z, haupt)
        st = status(ab, werte, haupt, _mit_stufe1(audit_id, a["stammdaten"]))
        return {"datei": p.name, "gefuellt": st["gefuellt"], "gesamt": st["gesamt"],
                "fs_ok": fs_abgleich(audit_id, ab, werte, haupt)["ok"]}
    except Exception as e:
        print(f"ISO-27001-Checkliste: {e}")
        return None


def feld_setzen(audit_id: str, ref: str, wert) -> dict:
    """Eigener Wert (geht vor dem automatischen); wert None = wieder automatisch."""
    if not re.fullmatch(r"[A-Z]{1,2}\d{1,3}", str(ref or "")):
        raise Fehler("Ungültiges Feld.")
    p = datei(audit_id)
    if not p:
        raise Fehler("Die Checkliste liegt noch nicht im Auditordner.", 409)
    ab = aufbau(p)
    if ref not in _ziel_refs(ab):
        raise Fehler("Dieses Feld der Checkliste ist nicht bearbeitbar.")
    if re.fullmatch(r"[FGHI]\d+", ref) and wert not in (None, "") and wert not in WERTE:
        raise Fehler("Bewertung: nur " + ", ".join(WERTE) + ".")
    z = zustand(audit_id)
    eigen = dict(z.get("eigen") or {})
    if wert is None:
        eigen.pop(ref, None)
    else:
        if ref in ("C4", "C5") and re.fullmatch(r"\d+", str(wert).strip()):
            wert = int(str(wert).strip())
        eigen[ref] = wert
    z["eigen"] = eigen
    _speichern(audit_id, z)
    erg = ausgeben(audit_id)
    return {"ok": True, **erg}


def spalte_setzen(audit_id: str, spalte: str) -> dict:
    z = zustand(audit_id)
    z["spalte"] = spalte if spalte in SPALTEN else ""
    _speichern(audit_id, z)
    return {"ok": True, **ausgeben(audit_id)}


def excel_entscheiden(audit_id: str, uebernehmen: bool) -> dict:
    """In Excel geänderte Werte als eigene Werte übernehmen – oder den App-Stand schreiben (Excel-Fassung gesichert)."""
    z = zustand(audit_id)
    abw = z.get("abweichungen") or {}
    p = datei(audit_id)
    if not p:
        raise Fehler("Die Checkliste liegt nicht im Auditordner.", 409)
    if uebernehmen:
        eigen = dict(z.get("eigen") or {})
        eigen.update(abw)
        z["eigen"] = eigen
    z["abweichungen"] = {}
    z["sha"] = _sha(p)                       # aktuellen Excel-Stand als Grundlage nehmen
    z.pop("sha_gelesen", None)
    z["geschrieben"] = {**(z.get("geschrieben") or {}), **abw}
    _speichern(audit_id, z)
    return {"ok": True, **ausgeben(audit_id)}
