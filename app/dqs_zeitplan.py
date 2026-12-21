"""DQS-Auditzeitplan als Excel (Ben, 15.12.2026).

Der DQS Audit-Manager exportiert je Audit eine Datei mit dem Blatt „Auditzeitplan“ (Spalten Datum, Von, Bis, Standort,
Thema/Prozess, Regelwerke und Referenzen, Bereich/Abteilung, Teilnehmer, Auditoren, Anrechenbar, Remote) und dem
ausgeblendeten Blatt „locations“ (Standorte des Kunden, z. B. „31639000-Hamburg“). Dieselbe Datei nimmt er ausgefüllt
wieder an. Die Tabelle gilt für Stufe 1 und Stufe 2 zugleich; die Stufe ergibt sich aus dem Datum.

- Ablegen einer solchen Datei in der Auditplanung: Standorte und Auditorenliste werden gemerkt (item kind „dqszeitplan“),
  sind Zeilen ausgefüllt, werden sie als Audittage eingelesen.
- Export: die gemerkte DQS-Datei wird ausgefüllt (Zellen per XML, damit Blattschutz, Auswahllisten und Kommentare der
  DQS erhalten bleiben); ohne gemerkte Datei wird eine Datei im selben Aufbau erzeugt.
  „Regelwerke und Referenzen“ wird mit ausgefüllt (Ben, 15.12.2026), obwohl der DQS Audit-Manager sie als schreibgeschützt kennzeichnet.
  Je Zeile ist nur ein Auditor möglich (Vorgabe der DQS).
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from . import planung, wordsync

KIND = "dqszeitplan"
BLATT = "Auditzeitplan"
KOPF = ["Datum", "Von", "Bis", "Standort", "Thema/Prozess", "Regelwerke und Referenzen", "Bereich/Abteilung",
        "Teilnehmer", "Auditoren", "Anrechenbar", "Remote"]
SCHLUESSEL = ["datum", "von", "bis", "standort", "thema", "regelwerke", "abteilung", "teilnehmer", "auditor",
              "anrechenbar", "remote"]
KOMMENTARE = {
    "E1": "Bitte trennen Sie jeden Prozess oder jedes Thema mit einem Semikolon. Die Prozesse müssen so eingegeben werden, "
          "wie sie im Audit-Manager erscheinen.",
    "F1": "Standard und Referenzen sind schreibgeschützt. Sie werden automatisch auf der Grundlage des Prozesses festgelegt.",
    "I1": "Es ist nur möglich, einem Agendapunkt in Excel einen Auditor zuzuordnen. Um mehr als einen zuzuordnen, "
          "verwenden Sie bitte den Auditmanager.",
}
NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
RNS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_EPOCHE = date(1899, 12, 30)


# ------------------------------------------------------------------ Lesen (ohne openpyxl: die DQS-Datei hat
# Datenüberprüfungen, die openpyxl ablehnt)

def _spalte(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def _blaetter(z: zipfile.ZipFile) -> dict[str, str]:
    from lxml import etree
    wb = etree.fromstring(z.read("xl/workbook.xml"))
    rels = etree.fromstring(z.read("xl/_rels/workbook.xml.rels"))
    ziel = {r.get("Id"): r.get("Target") for r in rels}
    out = {}
    for s in wb.iter(f"{{{NS}}}sheet"):
        t = ziel.get(s.get(f"{{{RNS}}}id"), "")
        t = t.lstrip("/")
        out[s.get("name")] = t if t.startswith("xl/") else "xl/" + t
    return out


def _zeilen(z: zipfile.ZipFile, pfad: str) -> list[list]:
    from lxml import etree
    try:
        sst = etree.fromstring(z.read("xl/sharedStrings.xml"))
        strings = ["".join(si.itertext()) for si in sst.iter(f"{{{NS}}}si")]
    except KeyError:
        strings = []
    out = []
    for row in etree.fromstring(z.read(pfad)).iter(f"{{{NS}}}row"):
        werte: list = []
        for c in row.iter(f"{{{NS}}}c"):
            i = _spalte(c.get("r"))
            t, v = c.get("t"), c.find(f"{{{NS}}}v")
            if t == "inlineStr":
                w = "".join(c.find(f"{{{NS}}}is").itertext()) if c.find(f"{{{NS}}}is") is not None else ""
            elif v is None:
                w = ""
            elif t == "s":
                w = strings[int(v.text)]
            elif t in ("str", "b", "e"):
                w = v.text or ""
            else:
                try:
                    w = float(v.text)
                except (TypeError, ValueError):
                    w = v.text or ""
            werte += [""] * (i + 1 - len(werte))
            werte[i] = w
        out.append(werte)
    return out


def ist_zeitplan(name: str, roh: bytes) -> bool:
    if Path(name).suffix.lower() not in (".xlsx", ".xlsm"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(roh)) as z:
            b = _blaetter(z)
            if BLATT not in b:
                return False
            kopf = [str(x).strip().lower() for x in (_zeilen(z, b[BLATT])[:1] or [[]])[0]]
    except Exception:
        return False
    return kopf[:3] == ["datum", "von", "bis"] and "thema/prozess" in kopf


def _datum(w) -> str:
    if isinstance(w, float):
        return (_EPOCHE + timedelta(days=int(w))).isoformat()
    d = wordsync.parse_date(str(w or "").strip())
    return d.isoformat() if d else ""


def _uhr(w) -> str:
    if isinstance(w, float):
        m = round((w % 1) * 24 * 60)
        return f"{m // 60:02d}:{m % 60:02d}"
    m = re.match(r"^\s*(\d{1,2})[:.](\d{2})", str(w or ""))
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else ""


def _ja(w) -> bool:
    return str(w or "").strip().lower() in ("ja", "yes", "x", "1", "true", "wahr")


def lesen(roh: bytes) -> dict:
    """{standorte, auditoren, zeilen: [{datum, von, bis, standort, thema, regelwerke, abteilung, teilnehmer, auditor,
    anrechenbar, remote}]}"""
    with zipfile.ZipFile(io.BytesIO(roh)) as z:
        b = _blaetter(z)
        rows = _zeilen(z, b[BLATT])
        orte = []
        if "locations" in b:
            orte = [str(r[0]).strip() for r in _zeilen(z, b["locations"])[1:] if r and str(r[0]).strip()]
        auditoren = []
        try:
            from lxml import etree
            for dv in etree.fromstring(z.read(b[BLATT])).iter(f"{{{NS}}}dataValidation"):
                f = dv.find(f"{{{NS}}}formula1")
                if str(dv.get("sqref") or "").startswith("I") and f is not None and (f.text or "").startswith('"'):
                    auditoren += [x.strip() for x in f.text.strip('"').split(",") if x.strip()]
        except Exception:
            pass
    kopf = [str(x).strip().lower() for x in (rows[:1] or [[]])[0]]
    idx = {k: (kopf.index(n.lower()) if n.lower() in kopf else None) for k, n in zip(SCHLUESSEL, KOPF)}
    zeilen = []
    for r in rows[1:]:
        g = lambda k: r[idx[k]] if idx[k] is not None and idx[k] < len(r) else ""
        if not any(str(g(k)).strip() for k in ("datum", "von", "thema")):
            continue
        zeilen.append({"datum": _datum(g("datum")), "von": _uhr(g("von")), "bis": _uhr(g("bis")),
                       "standort": str(g("standort")).strip(), "thema": str(g("thema")).strip(),
                       "regelwerke": str(g("regelwerke")).strip(), "abteilung": str(g("abteilung")).strip(),
                       "teilnehmer": str(g("teilnehmer")).strip(), "auditor": str(g("auditor")).strip(),
                       "anrechenbar": _ja(g("anrechenbar")) if str(g("anrechenbar")).strip() else True,
                       "remote": _ja(g("remote"))})
    return {"standorte": orte, "auditoren": auditoren, "zeilen": zeilen}


def als_tage(daten: dict, sd: dict) -> list[dict]:
    """Zeilen nach Datum zu Audittagen; Stufe 1, wenn das Datum im Zeitraum Stufe 1 laut Stammdaten liegt."""
    from . import dqs_plan
    team_kz = planung._auditoren_kz(sd)
    s1v, s1b = planung.zeitraum(sd, True)
    tage: dict[str, list] = {}
    for w in daten["zeilen"]:
        z = {"von": w["von"], "bis": w["bis"], "standort": w["standort"], "prozess": w["thema"],
             "norm": w["regelwerke"], "ort": w["abteilung"], "partner": w["teilnehmer"],
             "auditor": dqs_plan._auditor(w["auditor"], team_kz) if w["auditor"] else ""}
        if not w["anrechenbar"]:
            z["anrechenbar"] = False
        if w["remote"]:
            z["remote"] = True
        tage.setdefault(w["datum"], []).append(z)
    out = []
    for d, zeilen in sorted(tage.items()):
        vorher = None
        for z in zeilen:
            if vorher and z["von"] and z["von"] == vorher["von"] and z["bis"] == vorher["bis"]:
                z["parallel"] = True
            vorher = z
        stufe1 = bool(d and s1v and s1v <= d <= (s1b or s1v))
        out.append({"datum": d, "stufe1": stufe1, "zeilen": zeilen})
    return out


# ------------------------------------------------------------------ Export

def standort_vorgabe(sd: dict) -> str:
    az, ort = str(sd.get("DQSAZ") or "").strip(), str(sd.get("Ort") or "").strip()
    return f"{az}-{ort}" if az and ort else ""


def gemerkt(audit_id: str) -> dict | None:
    """Zuletzt abgelegte DQS-Exportdatei (Standorte, Auditoren, Ablageort)."""
    from . import dqs_bestellung
    l = dqs_bestellung.liste(audit_id, KIND)
    return l[-1] if l else None


def standorte(audit_id: str, sd: dict) -> list[str]:
    g = gemerkt(audit_id) or {}
    out = list(g.get("standorte") or [])
    v = standort_vorgabe(sd)
    if v and v not in out:
        out.append(v)
    # Ben (19.12.2026): weitere Standorte der Standortliste (aus der DQS-Bestellung) als „AZ-Ort“
    from . import standorte as so
    for s in so.liste(sd):
        az, ort = str(s.get("az") or "").strip(), str(s.get("ort") or "").strip()
        x = f"{az}-{ort}" if az and ort else ""
        if x and x not in out and not any(y.startswith(az + "-") for y in out):
            out.append(x)
    for t in planung.tage(audit_id):
        for z in t.get("zeilen") or []:
            s = str(z.get("standort") or "").strip()
            if s and "\n" not in s and so.standort_zu(sd, s) is None and s not in out:   # Anschriften sind keine AZ-Orte
                out.append(s)
    return out


def _vorlage_bytes(audit_id: str) -> bytes | None:
    from . import audits, config, dqs_bestellung
    g = gemerkt(audit_id)
    if not g:
        return None
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    for p in ([folder / g["ablage"]] if folder and g.get("abgelegt") == "auditordner" else []) + \
             [dqs_bestellung._warte_ordner(audit_id) / g.get("datei", ""), config.data_dir() / "eigene" / audit_id / KIND / g.get("datei", "")]:
        if p and p.is_file():
            return p.read_bytes()
    return None


def az_ort(sd: dict, wert, orte: list[str], vorgabe: str) -> str:
    """Ben (20.12.2026): In der Auditplanung steht unter „Standort“ die Anschrift (umbrochen). Der DQS Audit-Manager
    erwartet dort „AZ-Ort“ aus seiner Auswahlliste – beim Export wird die Anschrift darauf zurückgeführt."""
    from . import standorte as so
    w = str(wert or "").strip()
    if not w:
        return vorgabe
    if w in orte:
        return w
    s = so.standort_zu(sd, w)
    if s is not None:
        if s.get("zentrale") and vorgabe:
            return vorgabe
        az, ort = str(s.get("az") or "").strip(), str(s.get("ort") or "").strip()
        if az and ort:
            return next((x for x in orte if x.startswith(az + "-")), f"{az}-{ort}")
        treffer = next((x for x in orte if ort and x.lower().endswith("-" + ort.lower())), "")
        if treffer:
            return treffer
    return vorgabe if "\n" in w or s is not None else w


def export_zeilen(audit_id: str, sd: dict, auditoren: list[str]) -> tuple[list[list], list[str]]:
    """Zeilen für die Exportdatei und Hinweise (z. B. mehrere Auditoren in einer Zeile)."""
    team_kz = planung._auditoren_kz(sd)
    name_von = {}
    for n, k in team_kz:
        name_von[k.lower()] = next((x for x in auditoren if planung.kuerzel(x) == k or x.lower() == n.lower()), n)
        name_von[n.lower()] = name_von[k.lower()]
    orte_dqs = standorte(audit_id, sd)
    vorgabe = (orte_dqs or [""])[0]
    kat = {t["thema"]: t for t in planung.themen()}
    spalten = planung.spalten_auswahl(audit_id, sd)
    rows = []
    for t in planung.tage(audit_id):
        if not t.get("datum"):
            continue
        zeiten = planung.zeiten(t)
        for z, (von, bis) in zip(t.get("zeilen") or [], zeiten):
            toks = [x.strip() for x in re.split(r"[,;/+&]|\s+und\s+", str(z.get("auditor") or "")) if x.strip()]
            if any(x.lower() == "team" for x in toks):
                toks = [k for _, k in team_kz]
            # Ben (21.12.2026): mehrere Auditoren in der Auditorenspalte durch „; “ getrennt (so in Bens DQS-Beispielplan; Ben schrieb „Komma“)
            aud = "; ".join(dict.fromkeys(name_von.get(x.lower(), x) for x in toks))
            # Ben (21.12.2026): mehrere Themen in einer Zeile durch „;“ getrennt; bei einer Zusammenfassung zuerst das
            # Hauptthema, dann die Unterthemen – keine eigenen Zeilen je Unterthema
            teile = [str(z.get("oberthema") or "").strip()] + \
                [x.strip() for x in str(z.get("prozess") or "").splitlines() if x.strip()]
            thema = "; ".join(x for x in teile if x)
            norm = planung.dqs_regelwerke({**z, "oberthema": ""}, kat, spalten)   # Normbezüge aller Unterthemen
            rows.append([t["datum"], von, bis, az_ort(sd, z.get("standort"), orte_dqs, vorgabe),
                         thema, norm, str(z.get("ort") or "").strip(),
                         str(z.get("partner") or "").strip(), aud,
                         "Nein" if z.get("anrechenbar") is False else "Ja", "Ja" if z.get("remote") else "Nein"])
    hinweise = []
    if not rows:
        hinweise.append("Es sind noch keine Audittage mit Datum geplant.")
    return rows, hinweise


def _serial(iso: str) -> int:
    return (date.fromisoformat(iso) - _EPOCHE).days


def _xml_ausfuellen(roh: bytes, rows: list[list]) -> bytes:
    """Gemerkte DQS-Datei ausfüllen: nur die Zellen der Datenzeilen im Blatt „Auditzeitplan“ werden ersetzt."""
    zin = zipfile.ZipFile(io.BytesIO(roh))
    pfad = _blaetter(zin)[BLATT]
    s = zin.read(pfad).decode("utf-8")
    stil = {}
    m = re.search(r'<row r="2"[^>]*>(.*?)</row>', s, re.S)
    for c in re.finditer(r'<c r="([A-Z]+)2" s="(\d+)"', m.group(1) if m else ""):
        stil[c.group(1)] = c.group(2)
    spalten = "ABCDEFGHIJK"

    def zeile(n: int, werte: list) -> str:
        zellen = []
        for i, w in enumerate(werte):
            col = spalten[i]
            st = f' s="{stil[col]}"' if col in stil else ""
            if w in ("", None):
                if col in stil:
                    zellen.append(f'<c r="{col}{n}"{st}/>')
                continue
            if i == 0:
                zellen.append(f'<c r="{col}{n}"{st}><v>{_serial(w)}</v></c>')
            else:
                zellen.append(f'<c r="{col}{n}"{st} t="inlineStr"><is><t xml:space="preserve">{escape(str(w))}</t></is></c>')
        return f'<row r="{n}" spans="1:11">{"".join(zellen)}</row>'

    leer = [""] * 11
    alte = {int(x.group(1)): x.group(0) for x in re.finditer(r'<row r="(\d+)"[^>]*?(?:/>|>.*?</row>)', s, re.S)}
    letzte = max([1, *alte.keys()])
    neu = [alte.get(1, "")]
    for n in range(2, max(letzte, len(rows) + 1) + 1):
        if n - 2 < len(rows):
            neu.append(zeile(n, rows[n - 2]))
        elif n in alte:
            neu.append(zeile(n, leer))
    # Ben (21.12.2026): mehrere Auditoren (Komma) bzw. Themen („;“) je Zeile – Prüfregeln der Vorlage für die Spalten
    # Thema (E) und Auditor (I) melden dann keinen Fehler mehr
    def _dv(m):
        tag = m.group(0)
        if re.search(r'sqref="[^"]*\b[EI]\d', tag):
            tag = re.sub(r'\s+showErrorMessage="[^"]*"', "", tag)
            tag = tag.replace("<dataValidation ", '<dataValidation showErrorMessage="0" ', 1)
        return tag
    s = re.sub(r"<dataValidation [^>]*>", _dv, s)
    s = re.sub(r"<sheetData>.*?</sheetData>|<sheetData/>", lambda _: "<sheetData>" + "".join(neu) + "</sheetData>", s, count=1, flags=re.S)
    s = re.sub(r'<dimension ref="[^"]*"/>', f'<dimension ref="A1:K{max(letzte, len(rows) + 1)}"/>', s, count=1)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            daten = s.encode("utf-8") if info.filename == pfad else zin.read(info.filename)
            zout.writestr(info, daten)
    return out.getvalue()


def _neu(rows: list[list], orte: list[str], auditoren: list[str]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Font
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = BLATT
    ws.append(KOPF)
    for c in ws[1]:
        c.font = Font(bold=True)
    for ref, text in KOMMENTARE.items():
        ws[ref].comment = Comment(text, "Author")
    for col, breite in zip("ABCDEFGHIJK", [14, 10, 10, 24, 40, 30, 22, 30, 22, 12, 10]):
        ws.column_dimensions[col].width = breite
    for r in rows:
        ws.append([date.fromisoformat(r[0]), *r[1:]])
        ws.cell(ws.max_row, 1).number_format = "YYYY-MM-DD"
        for c in (2, 3):
            ws.cell(ws.max_row, c).number_format = "@"
    lo = wb.create_sheet("locations")
    lo.append(["location"])
    for o in orte:
        lo.append([o])
    lo.sheet_state = "hidden"
    if orte:
        dv = DataValidation(type="list", formula1=f"=locations!$A$2:$A${len(orte) + 1}", allow_blank=True)
        dv.add("D2:D150")
        ws.add_data_validation(dv)
    if auditoren:
        # Auswahlliste als Hilfe – mehrere Auditoren (Komma) sind erlaubt, deshalb keine Fehlermeldung (Ben, 21.12.2026)
        dv = DataValidation(type="list", formula1='"' + ",".join(auditoren) + '"', allow_blank=True, showErrorMessage=False)
        dv.add("I2:I150")
        ws.add_data_validation(dv)
    for col in "JK":
        dv = DataValidation(type="list", formula1='"Ja,Nein"')
        dv.add(f"{col}2:{col}150")
        ws.add_data_validation(dv)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def exportieren(audit_id: str) -> dict:
    """Exportdatei in den Auditordner legen (vorher: Datenordner) und im Finder zeigen."""
    from . import audits, config, db
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    g = gemerkt(audit_id) or {}
    auditoren = list(g.get("auditoren") or []) or [n for n, _ in planung._auditoren_kz(sd)]
    rows, hinweise = export_zeilen(audit_id, sd, auditoren)
    vorlage = _vorlage_bytes(audit_id)
    daten = None
    if vorlage:
        try:
            daten = _xml_ausfuellen(vorlage, rows)
        except Exception:
            daten = None
    if daten is None:
        daten = _neu(rows, standorte(audit_id, sd), auditoren)
        if g:
            hinweise.append("Die abgelegte DQS-Datei ließ sich nicht ausfüllen – die Datei wurde im selben Aufbau neu erzeugt.")
    org = re.sub(r'[\\/:*?"<>|]+', "_", str(sd.get("Organisation") or "Audit")).strip() or "Audit"
    name = f"Auditzeitplan_DQS-Import_{org}.xlsx"
    folder = audits.audit_folder(a)
    if a["phase"] == "angelegt" and folder and folder.exists():
        ziel = folder / name
    else:
        ziel = config.data_dir() / "eigene" / audit_id / "export" / name
    ziel.parent.mkdir(parents=True, exist_ok=True)
    if ziel.exists():
        if ziel.read_bytes() == daten:
            daten = None
        else:
            sich = (folder / audits.MANAGED_DIR / "sicherungen") if folder and ziel.parent == folder else ziel.parent / ".sicherungen"
            wordsync.backup_file(ziel, sich, ziel.name)  # frühere Exportfassung aufbewahren
    if daten is not None:
        tmp = ziel.with_suffix(".tmp")
        tmp.write_bytes(daten)
        tmp.replace(ziel)
    with db.tx() as con:
        db.log(con, audit_id, "DQS-Auditzeitplan exportiert", f"{name}, {len(rows)} Zeile(n)")
    audits.open_path(ziel, reveal=True)
    return {"datei": name, "pfad": str(ziel), "zeilen": len(rows), "hinweise": hinweise,
            "aus_vorlage": bool(vorlage and g)}
