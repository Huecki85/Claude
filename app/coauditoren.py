"""Arbeitsblatt „Co-Auditoren-Notizen“ (Wunsch Ben, 14.12.2026).

Je Co-Auditor (Auditteam 1–6 im Stammdatenblatt, ohne „Ich“) eine Ablage für dessen Notizen in beliebigen
Formaten (Word, PDF, Text, RTF, Excel …). Die Inhalte werden im genauen Wortlaut den Sessions des Co-Auditors
laut Auditplan zugeordnet und stehen dann in seinem Notizen-Exemplar (Spalte Beschreibung der Session-Tabelle,
`planung.session_zeilen`). Mögliche Feststellungen werden gegen die eigenen Feststellungen abgeglichen; neue
erscheinen im Reiter „Feststellungen“ in einem Abschnitt je Co-Auditor (Text des Co-Auditors, KI-Fassung,
Übernahme per Haken).

Zuordnung: zuerst fest (Session-Tabelle mit Session-Nr., Überschriften mit Session-Nr. oder Thema), dann – falls
für den Einsatzfall „conotizen_auswerten“ eine KI gewählt ist – die KI, die nur Absatznummern zurückgibt. Der Text
selbst wird nie umformuliert.
"""
from __future__ import annotations

import base64
import io
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from . import audits, bericht, config, db, eigennotizen, fortschritt, ki, normkatalog, planung

ENDUNGEN = (".docx", ".doc", ".pdf", ".txt", ".md", ".rtf", ".odt", ".pages", ".xlsx", ".csv", ".json", ".vtt", ".srt", ".html", ".htm")
ALLGEMEIN = eigennotizen.ALLGEMEIN
EINSATZ = "conotizen_auswerten"


# ------------------------------------------------------------------ Team

def co_auditoren(sd: dict) -> list[dict]:
    """Co-Auditoren = Auditleiter und Auditteam 1–6 ohne „Ich“ (Einstellung „ich“, Standard: Auditleiter)."""
    team = planung._auditoren_kz(sd)
    ich = str(config.load().get("ich") or "").strip() or str(sd.get("Auditleiter") or "").strip()
    out = []
    for name, kz in team:
        if name == ich:
            continue
        nr = next((i for i in range(1, 7) if str(sd.get(f"Auditor{i}") or "").strip() == name), None)
        email = str(sd.get(f"EMailAuditor{nr}") or "").strip() if nr else str(sd.get("EMailAuditleiter") or "").strip()
        out.append({"name": name, "kuerzel": kz, "email": email})
    return out


def _co(audit_id: str, name: str) -> tuple[dict, dict]:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    c = next((x for x in co_auditoren(sd) if x["name"] == name), None)
    if not c:
        raise audits.Fehler("Dieser Co-Auditor steht nicht (mehr) im Stammdatenblatt.")
    return c, sd


def sessions_von(audit_id: str, sd: dict, kuerzel: str) -> list[dict]:
    return [s for s in eigennotizen.sessions(audit_id, sd)[1:] if kuerzel in s.get("kuerzel", [])]


# ------------------------------------------------------------------ Dateien lesen

def _textutil(roh: bytes, ext: str) -> str:
    tu = shutil.which("textutil") or ("/usr/bin/textutil" if Path("/usr/bin/textutil").is_file() else None)
    if not tu:
        raise audits.Fehler(f"{ext}-Dateien kann die App nur auf dem Mac lesen (macOS textutil). Bitte als .docx oder PDF ablegen.")
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / f"notizen{ext}"
        p.write_bytes(roh)
        r = subprocess.run([tu, "-convert", "txt", "-stdout", str(p)], capture_output=True, timeout=120)
    if r.returncode != 0:
        raise audits.Fehler(f"Die Datei konnte nicht gelesen werden ({r.stderr.decode(errors='replace')[-200:]}).")
    return r.stdout.decode("utf-8", errors="replace")


BILD_ENDUNGEN = {".png", ".jpg", ".jpeg", ".gif", ".bmp"}


def bloecke(name: str, roh: bytes, bild_ablage: Path | None = None) -> list[dict]:
    """Inhalt als Folge von Blöcken {text, zellen?} in Dokumentreihenfolge (Absätze und Tabellenzeilen).
    Mit bild_ablage (Ben, 15.12.2026): eingebettete Bilder (Screenshots des Co-Auditors) werden dort gespeichert und
    stehen an ihrer Stelle im Text als Zeile „Bild: <Datei>“ – beim Schreiben des Exemplars wird daraus wieder das Bild."""
    ext = Path(name).suffix.lower()
    if ext == ".docx":
        import docx
        from docx.oxml.ns import qn
        doc = docx.Document(io.BytesIO(roh))
        A_BLIP, R_EMBED, WP_DOCPR = qn("a:blip"), qn("r:embed"), qn("wp:docPr")
        bilder_n = [0]

        def bild(blip) -> str:
            if bild_ablage is None:
                return ""
            zeichnung = next((a for a in blip.iterancestors() if a.tag == qn("w:drawing")), None)
            if zeichnung is not None and any(str(d.get("descr") or "").startswith(planung.BILD_MARKE)
                                             for d in zeichnung.iter(WP_DOCPR)):
                return ""   # von der App eingesetztes Bild (zurückgeschicktes Exemplar): nicht noch einmal übernehmen
            try:
                teil = doc.part.related_parts[blip.get(R_EMBED)]
            except KeyError:
                return ""
            endung = Path(str(teil.partname)).suffix.lower()
            if endung not in BILD_ENDUNGEN:
                return ""
            bilder_n[0] += 1
            datei = f"{bild_ablage.name}_{Path(name).stem}_Bild{bilder_n[0]:02d}{endung}"
            bild_ablage.mkdir(parents=True, exist_ok=True)
            (bild_ablage / datei).write_bytes(teil.blob)
            return "\n" + planung.BILD_MARKE + datei + "\n"

        def ptext(p) -> str:   # Text eines Absatzes mit Zeilenumbrüchen, Tabs und Bildern
            teile = []
            for x in p.iter(qn("w:t"), qn("w:br"), qn("w:cr"), qn("w:tab"), A_BLIP):
                if x.tag == A_BLIP:
                    teile.append(bild(x))
                else:
                    teile.append(x.text or "" if x.tag == qn("w:t") else "\t" if x.tag == qn("w:tab") else "\n")
            t = "".join(teile)
            return re.sub(r"\n{2,}", "\n", t).strip("\n") if planung.BILD_MARKE in t else t
        out, tabellen = [], [0]
        for el in doc.element.body.iterchildren():
            if el.tag == qn("w:p"):
                for zeile in ptext(el).split("\n"):
                    out.append({"text": zeile})
            elif el.tag == qn("w:tbl"):
                tabellen[0] += 1
                tab, erste = tabellen[0], True
                for tr in el.iter(qn("w:tr")):
                    zellen = []
                    for tc in tr.iterchildren(qn("w:tc")):
                        absaetze = [ptext(p) for p in tc.iterchildren(qn("w:p"))]
                        zellen.append("\n".join(absaetze).strip())
                    if any(zellen):
                        out.append({"text": " | ".join(z for z in zellen if z), "zellen": zellen, "tab": tab, "erste": erste})
                        erste = False
        return out
    if ext == ".pdf":
        try:
            return _pdf_bloecke(name, roh, bild_ablage)
        except Exception as e:   # Aufbau nicht lesbar: wie bisher nur der Text
            print(f"Co-Auditoren: PDF-Aufbau nicht lesbar ({e}) – nur Text.")
    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(roh), data_only=True, read_only=True)
        out = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                zellen = ["" if v is None else str(v).strip() for v in row]
                if any(zellen):
                    out.append({"text": " | ".join(z for z in zellen if z), "zellen": zellen})
        return out
    if ext in (".doc", ".rtf", ".odt", ".pages", ".html", ".htm"):
        text = _textutil(roh, ext) if ext not in (".html", ".htm") or sys.platform == "darwin" else re.sub(r"<[^>]+>", "\n", roh.decode("utf-8", "replace"))
    else:
        text = eigennotizen.transkript_text(name, roh)
    return [{"text": z} for z in text.splitlines()]


def _pdf_bloecke(name: str, roh: bytes, bild_ablage: Path | None) -> list[dict]:
    """PDF der Co-Auditoren (Ben, 15.12.2026): Zeilen und Tabellenzeilen in Leserichtung, eingebettete Bilder
    (Screenshots) an ihrer Stelle als „Bild: <Datei>“. Tabellenzeilen, die auf der nächsten Seite ohne Nummer
    weitergehen, werden an die Zeile davor angehängt."""
    import pdfplumber
    out: list[dict] = []
    alias: dict = {}
    n_bild = [0]

    def bild_speichern(page, bb) -> str:
        if bild_ablage is None:
            return ""
        x0, top, x1, bottom = max(bb[0], 0), max(bb[1], 0), min(bb[2], page.width), min(bb[3], page.height)
        if x1 - x0 < 20 or bottom - top < 20:
            return ""
        img = page.crop((x0, top, x1, bottom), strict=False).to_image(resolution=144).original
        n_bild[0] += 1
        datei = f"{bild_ablage.name}_{Path(name).stem}_Bild{n_bild[0]:02d}.png"
        bild_ablage.mkdir(parents=True, exist_ok=True)
        img.save(bild_ablage / datei, "PNG", dpi=(144, 144))
        return planung.BILD_MARKE + datei

    def zeilen_liste(woerter, bilder_, page) -> list:
        """Wörter und Bilder eines Bereichs nach Höhe zu Zeilen ordnen: [(Höhe, Text, rechter Rand, Breite 1. Wort)]."""
        stuecke = [(w["top"], w["x0"], w) for w in woerter] + [(b["top"], -1, ("BILD", b)) for b in bilder_]
        stuecke.sort(key=lambda x: (round(x[0] / 3), x[1]))
        zeilen, akt, akt_top = [], [], None

        def fertig():
            zeilen.append((akt_top, " ".join(w["text"] for w in akt), max(w["x1"] for w in akt), akt[0]["x1"] - akt[0]["x0"]))
        for top, x, t in stuecke:
            if isinstance(t, tuple):
                if akt:
                    fertig(); akt = []
                m = bild_speichern(page, (t[1]["x0"], t[1]["top"], t[1]["x1"], t[1]["bottom"]))
                if m:
                    zeilen.append((top, m, 0, 0))
                akt_top = None
                continue
            if akt and akt_top is not None and abs(top - akt_top) > 3:
                fertig(); akt = []
            if not akt:
                akt_top = top
            akt.append(t)
        if akt:
            fertig()
        return zeilen

    def zeilen_aus(woerter, bilder_, page, rechts=None, links=None) -> str:
        """Zeilen eines Tabellenfelds. Vom PDF-Zeilenumbruch getrennte Sätze werden wieder verbunden (das erste Wort
        der Folgezeile hätte nicht mehr in die Zeile davor gepasst) – sonst bleibt der Wortlaut, wie er ist."""
        out_, vor = [], None
        liste = zeilen_liste(woerter, bilder_, page)
        if links is not None:
            # Maß für eine volle Zeile: die breiteste Zeile des Felds (Ränder der Tabelle sind oft weiter)
            rechts_voll = max([x for _, _, x, _ in liste if x] or [rechts])
        for _, t, x1, breite in liste:
            umbruch = (vor is not None and rechts is not None and vor[2] and x1 and not t.startswith(planung.BILD_MARKE)
                       and not re.search(r"[.:;!?]$", out_[-1]) and vor[2] + breite + 4 > rechts - 2
                       and (links is None or vor[2] - links > 0.7 * (rechts_voll - links)))
            if umbruch:
                out_[-1] += " " + t
            else:
                out_.append(t)
            vor = (t, None, x1)
        return "\n".join(out_)

    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        for page in pdf.pages:
            woerter = page.extract_words(keep_blank_chars=False, use_text_flow=False)
            bilder_ = [b for b in page.images if (b["x1"] - b["x0"]) >= 20 and (b["bottom"] - b["top"]) >= 20]
            tabellen = page.find_tables()
            stuecke = []   # (top, block)
            belegt = []
            for t in tabellen:
                for ri, row in enumerate(t.rows):
                    zellen_bb = [c for c in row.cells]
                    zellen = []
                    for c in zellen_bb:
                        if c is None:
                            zellen.append("")
                            continue
                        x0, top, x1, bottom = c
                        ws = [w for w in woerter if x0 - 1 <= (w["x0"] + w["x1"]) / 2 <= x1 + 1 and top - 1 <= (w["top"] + w["bottom"]) / 2 <= bottom + 1]
                        bs = [b for b in bilder_ if x0 - 1 <= (b["x0"] + b["x1"]) / 2 <= x1 + 1 and top - 1 <= (b["top"] + b["bottom"]) / 2 <= bottom + 1]
                        zellen.append(zeilen_aus(ws, bs, page, x1, x0).strip())
                    bb = row.bbox
                    belegt.append(bb)
                    if any(zellen):
                        stuecke.append((bb[1], {"text": " | ".join(z for z in zellen if z), "zellen": zellen,
                                                "tab": f"pdf{id(t)}", "erste": ri == 0, "seitenanfang": ri == 0}))

            def frei(o):
                mx, my = (o["x0"] + o["x1"]) / 2, (o["top"] + o["bottom"]) / 2
                return not any(b[0] - 1 <= mx <= b[2] + 1 and b[1] - 1 <= my <= b[3] + 1 for b in belegt)
            fw, fb = [w for w in woerter if frei(w)], [b for b in bilder_ if frei(b)]
            # freie Zeilen in Leserichtung (Absätze außerhalb von Tabellen)
            for top, z, _, _ in zeilen_liste(fw, fb, page):
                stuecke.append((top, {"text": z}))
            stuecke.sort(key=lambda x: x[0])
            for _, b in stuecke:
                letzte = next((x for x in reversed(out) if x.get("zellen")), None)
                if b.get("zellen"):
                    b["tab"] = alias.get(b["tab"], b["tab"])
                    if b.get("seitenanfang") and letzte is not None and abs(len(letzte["zellen"]) - len(b["zellen"])) <= 1:
                        n = max(len(letzte["zellen"]), len(b["zellen"]))
                        letzte["zellen"] += [""] * (n - len(letzte["zellen"]))
                        b["zellen"] += [""] * (n - len(b["zellen"]))
                        alias[b["tab"]] = letzte["tab"]   # Tabelle geht auf der neuen Seite weiter
                        b["tab"] = letzte["tab"]
                        if not b["zellen"][0].strip():    # Zeile ohne Nummer = Fortsetzung der letzten Zeile
                            letzte["zellen"] = [(x + "\n" + y).strip() if y else x for x, y in zip(letzte["zellen"], b["zellen"])]
                            letzte["text"] = " | ".join(z for z in letzte["zellen"] if z)
                            continue
                out.append(b)
    for b in out:
        b.pop("seitenanfang", None)
    return out


def absaetze(bl: list[dict]) -> list[dict]:
    """Leerzeilen entfernen, Zeilen ohne Leerzeile dazwischen bleiben einzelne Absätze (Wortlaut unverändert)."""
    return [b for b in bl if str(b.get("text") or "").strip()]


# ------------------------------------------------------------------ Ablage

def bild_ordner(audit_id: str) -> Path:
    return eigennotizen.ordner(audit_id) / "co_bilder"


def bilder(audit_id: str) -> dict:
    """„Bild: <Datei>“ -> Pfad aller Bilder aus Notizen der Co-Auditoren (für das Notizen-Exemplar)."""
    out = {}
    o = bild_ordner(audit_id)
    if o.is_dir():
        for p in sorted(o.glob("*/*")):
            if p.is_file():
                out[planung.BILD_MARKE + p.name] = p
    return out


def ordner(audit_id: str) -> Path:
    p = eigennotizen.ordner(audit_id) / "co"
    p.mkdir(exist_ok=True)
    return p


def ablegen(audit_id: str, auditor: str, dateien: list[dict], verbunden: bool = False) -> dict:
    """verbunden=True: Notizen aus dem Audit eines verbundenen Unternehmens (Ben, 15.12.2026) – bei der Auswertung
    wird der Text je Session zusätzlich inhaltsgleich umformuliert."""
    c, _ = _co(audit_id, auditor)
    neu, abgelehnt = [], []
    for f in dateien:
        name = Path(str(f.get("name") or "notizen")).name
        ext = Path(name).suffix.lower()
        if ext not in ENDUNGEN:
            abgelehnt.append(name)
            continue
        roh = base64.b64decode(f.get("daten") or "")
        datei = f"{uuid.uuid4().hex}{ext}"
        with open(ordner(audit_id) / datei, "xb") as fh:
            fh.write(roh)
        neu.append(eigennotizen._neu(audit_id, "codatei", {"auditor": c["name"], "kuerzel": c["kuerzel"], "name": name,
                                                            "datei": f"co/{datei}", "abgelegt": db.now(),
                                                            **({"verbunden": True} if verbunden else {})}))
    return {"neu": neu, "abgelehnt": abgelehnt}


def datei_loeschen(audit_id: str, iid: int) -> dict:
    d = eigennotizen._eintrag(audit_id, iid, "codatei")
    quelle = eigennotizen.ordner(audit_id) / d.get("datei", "")
    if d.get("datei") and quelle.is_file():
        ziel = eigennotizen.ordner(audit_id) / "entfernt" / datetime.now().strftime("%Y%m%d-%H%M%S")
        ziel.mkdir(parents=True, exist_ok=True)
        db.verschieben(audit_id, quelle, ziel / f"{Path(d['datei']).stem}_{d.get('name')}")
    with db.tx() as con:
        for kind in ("conotiz", "covorschlag"):
            for x in planung._items(audit_id, kind):
                if str(x.get("quelle")) == str(iid) and not (kind == "covorschlag" and x.get("status") == "uebernommen"):
                    con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (x["_id"], audit_id))
        con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (iid, audit_id))
        db.log(con, audit_id, "Co-Auditoren-Notizen: Datei entfernt", f"{d.get('auditor')}: {d.get('name')}")
    return {"ok": True}


# ------------------------------------------------------------------ Zuordnung

_NR = re.compile(r"^\s*(?:Session\s*)?(S1-)?(\d{1,2})\.(\d{1,2})\.?(?=\s|$|[:)\-–])", re.I)


def _nr(text: str) -> str:
    m = _NR.match(text or "")
    return f"{m[1] or ''}{m[2]}.{m[3]}".upper() if m else ""


def _kopf_entfernen(zelle: str, kopf: str) -> str:
    """Vom App-Exemplar vorgegebenen Sessionkopf (Datum, Zeit, Thema …) vor dem Text des Co-Auditors entfernen."""
    z = zelle.strip()
    kopf = (kopf or "").strip()
    if kopf and z.startswith(kopf):
        return z[len(kopf):].strip()
    erste = kopf.split("\n")[0].strip() if kopf else ""
    if erste and z.split("\n")[0].strip() == erste:
        return "\n".join(z.split("\n")[1:]).strip()
    return z


def fest_zuordnen(bl: list[dict], ss: list[dict], alle: list[dict], koepfe: dict) -> list[str]:
    """Je Block eine Session-id ('' = offen). Session-Tabellen (Spalte 1 = Session-Nr.) und Überschriften."""
    nr_zu = {s["nr"]: s["id"] for s in alle if s.get("nr")}
    out, aktuell = [], ""
    for b in bl:
        z = b.get("zellen")
        if z and _nr(z[0]) and _nr(z[0]) in nr_zu:
            sid = nr_zu[_nr(z[0])]
            rest = _kopf_entfernen(z[1] if len(z) > 1 else "", koepfe.get(_nr(z[0]), ""))
            b["text"] = rest
            out.append(sid if rest and not rest.startswith("Siehe Notizen") else "-")
            aktuell = ""
            continue
        t = str(b.get("text") or "").strip()
        n = _nr(t)
        if n and n in nr_zu and len(t) < 200:
            aktuell = nr_zu[n]
            rest = _NR.sub("", t, count=1).strip(" :–-")
            s = next(x for x in alle if x["id"] == aktuell)
            # reine Überschrift (Nr. + Thema) gehört nicht zum Wortlaut
            out.append("-" if not rest or eigennotizen._aehnlich(rest, s.get("thema") or "") > 0.6 else aktuell)
            continue
        if len(t) < 100 and len(t.split()) <= 10:
            treffer = [s for s in ss if s.get("thema") and eigennotizen._aehnlich(t.strip(" :#*"), s["thema"]) > 0.8]
            if treffer:
                aktuell = treffer[0]["id"]
                out.append("-")
                continue
        out.append(aktuell)
    return out


# ------------------------------------------------------------------ eigene Session-Tabelle des Co-Auditors
# Ben (15.12.2026): Der Co-Auditor schreibt in sein eigenes Exemplar mit eigener Nummerierung (1, 2, 3 …) und einem
# Abschnitt „Feststellungen OFI / Anmerkung / Positiv“ (Zeilen „4/1“ = Feststellung 1 zu seiner Zeile 4). Ziel: Der
# Text jeder Zeile (Spalte Beschreibung, Wortlaut unverändert) landet bei der passenden Session dieses Audits.
_FS_KOPF = re.compile(r"^(fe?st?stellungen?\b.*|ofis?|vps?|verbesserungspotenzial\w*|anmerkung(en)?|hinweis(e)?|positiv\w*"
                      r"|positive feststellung(en)?|nc\s*[ab]?\b.*|nichtkonformit\w*|abweichung(en)?)$", re.I)
_OHNE_SESSION = re.compile(r"^(pause|mittagspause|ende des audittages|ende des audits)$", re.I)
_LFD = re.compile(r"(?:session|sitzung|nr\.?|no\.?|#)?\s*(\d{1,2})\.?", re.I)   # laufende Nummer: 4, 4., Nr. 4, Session 4


def _nur_bild(text: str) -> bool:
    zs = [z for z in str(text or "").split("\n") if z.strip()]
    return bool(zs) and all(z.startswith(planung.BILD_MARKE) for z in zs)


_FS_NR = re.compile(r"^\s*(\d{1,2})\s*/\s*(\d{1,2})\s*$")


def _thema_zeile(text: str, kuerzel: set) -> str:
    """Erste aussagekräftige Zeile (eine Zeile nur mit dem Kürzel eines anderen Auditors zählt nicht)."""
    for z in str(text or "").split("\n"):
        z = z.strip(" :-–/")
        if z and z.upper() not in kuerzel:
            return z
    return ""


def _nur_kuerzel(text: str, kuerzel: set) -> bool:
    zs = [z.strip(" :-–/") for z in str(text or "").split("\n") if z.strip(" :-–/")]
    return bool(zs) and all(z.upper() in kuerzel for z in zs)


def _aehnlichkeit(text: str, thema: str) -> float:
    t, th = re.sub(r"\W+", " ", text.lower()).strip(), re.sub(r"\W+", " ", (thema or "").lower()).strip()
    if not t or not th:
        return 0.0
    if len(t) >= 6 and (t in th or th in t):
        return 0.95
    return eigennotizen._aehnlich(t, th)


def _ausrichten(zeilen: list[str], themen: list[str], schwelle: float = 0.6) -> dict:
    """Zeilen des Co-Auditors und Sessions des Plans in gleicher Reihenfolge einander zuordnen (größte Summe der
    Ähnlichkeiten, ohne Überkreuzungen). Rückgabe: Zeilenindex -> Sessionindex."""
    n, m = len(zeilen), len(themen)
    sim = [[_aehnlichkeit(z, t) if z else 0.0 for t in themen] for z in zeilen]
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            w = sim[i][j] if sim[i][j] >= schwelle else -1.0
            best[i][j] = max(best[i + 1][j], best[i][j + 1], (w + best[i + 1][j + 1]) if w > 0 else -1.0)
    out, i, j = {}, 0, 0
    while i < n and j < m:
        w = sim[i][j]
        if w >= schwelle and abs(best[i][j] - (w + best[i + 1][j + 1])) < 1e-9:
            out[i] = j
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    # Lücken: gleich viele offene Zeilen wie Sessions dazwischen -> der Reihe nach
    paare = [(-1, -1)] + sorted(out.items()) + [(n, m)]
    for (i0, j0), (i1, j1) in zip(paare, paare[1:]):
        offen_z = [i for i in range(i0 + 1, i1)]
        offen_s = list(range(j0 + 1, j1))
        if offen_z and len(offen_z) == len(offen_s):
            for i, j in zip(offen_z, offen_s):
                out[i] = j
    return out


def struktur_zuordnen(bl: list[dict], ss: list[dict], alle: list[dict], einst: list[str]) -> tuple | None:
    """Notizen in einer eigenen Session-Tabelle (Spalte 1 = laufende Nummer des Co-Auditors). Rückgabe
    (Zuordnung je Block, Feststellungen) oder None, wenn das Dokument keine solche Tabelle hat."""
    zeilen_idx = [i for i, b in enumerate(bl) if b.get("zellen") and len(b["zellen"]) >= 2
                  and _LFD.fullmatch(b["zellen"][0].strip())]
    if len(zeilen_idx) < 3:
        return None
    tab = bl[zeilen_idx[0]].get("tab")
    kuerzel = {str(k).upper() for s in alle for k in (s.get("kuerzel") or [])}
    eigene = {s["id"] for s in ss}
    zu = ["-"] * len(bl)
    nr_zu_zeile, texte_ = {}, []
    for i in zeilen_idx:
        if bl[i].get("tab") != tab:
            continue
        # nur Spalte „Beschreibung“, Wortlaut unverändert (mehrere Leerzeilen hintereinander werden zu einer)
        bl[i]["text"] = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", bl[i]["zellen"][1].strip())
        nr_zu_zeile[_LFD.fullmatch(bl[i]["zellen"][0].strip())[1]] = i
        texte_.append(i)
    themen = [_thema_zeile(bl[i]["text"], kuerzel) for i in texte_]
    # Pausen und „Ende des Audittages“ haben keine Session: aus der Ausrichtung herausnehmen
    mit = [k for k, t in enumerate(themen) if not _OHNE_SESSION.match(t)]
    roh = _ausrichten([themen[k] for k in mit], [s.get("thema") or "" for s in alle])
    zuordnung = {mit[k]: j for k, j in roh.items()}
    for k, i in enumerate(texte_):
        text = bl[i]["text"]
        if not text or _nur_kuerzel(text, kuerzel) or _OHNE_SESSION.match(themen[k]):
            continue                                  # „BH“ (Session eines anderen Auditors), Pause, Ende des Audittages
        j = zuordnung.get(k)
        if j is None:
            zu[i] = ""                                # offen -> KI
            continue
        # auch eine Zeile nur mit dem Thema bleibt stehen (Ben: zu jeder seiner Sessions soll etwas stehen)
        zu[i] = alle[j]["id"] if alle[j]["id"] in eigene else ALLGEMEIN
    # Feststellungen-Abschnitt („4/1 | OFI: …“)
    funde, kopf = [], ""
    for i, b in enumerate(bl):
        if b.get("tab") != tab or i in nr_zu_zeile.values():
            continue
        z = [x.strip() for x in b.get("zellen") or [] if x.strip()]
        if not z:
            continue
        m = _FS_NR.match(b["zellen"][0])
        if m and len(z) >= 2:
            j = nr_zu_zeile.get(m[1])
            sid = zu[j] if j is not None and zu[j] not in ("-", "", ALLGEMEIN) else ""
            if not sid and j is not None:
                k = texte_.index(j)
                if zuordnung.get(k) is not None and alle[zuordnung[k]]["id"] in eigene:
                    sid = alle[zuordnung[k]]["id"]
            text = z[-1]
            if "ofi" in kopf.lower() or re.match(r"^\s*ofi\b", text, re.I):
                e = "Verbesserungspotenzial"
            elif "positiv" in kopf.lower():
                e = "Positive Feststellung"
            else:
                e = kopf or "Anmerkung"
            funde.append({"rohtext": text, "einstufung": eigennotizen._einstufung(e, einst), "normbezug": "", "session": sid})
        elif len(z) == 1 and _FS_KOPF.match(z[0]):
            kopf = z[0]
    return zu, funde


def _vorlagentext(audit_id: str, name: str) -> set:
    """Feste Texte des Notizen-Exemplars des Co-Auditors (Überschriften, Hinweise) – schickt er das ausgefüllte
    App-Exemplar zurück, gehören diese Zeilen nicht zu seinen Notizen."""
    out = set()
    try:
        ordner_ = Path(audits.get_audit(audit_id)["folder"] or "")
    except Exception:
        return out
    for r in db.conn().execute("SELECT rel_path FROM documents WHERE audit_id=? AND auditor=?", (audit_id, name)):
        p = ordner_ / r["rel_path"]
        if p.suffix.lower() == ".docx" and p.is_file():
            try:
                out |= {b["text"].strip() for b in bloecke(p.name, p.read_bytes()) if not b.get("zellen") and b["text"].strip()}
            except Exception:
                pass
    return out


def _koepfe(audit_id: str, sd: dict, name: str) -> dict:
    zeilen = planung.session_zeilen(audit_id, "", sd, auditor=name, ohne_notizen=True) or []
    return {z[0]: z[1] for z in zeilen}


def auswerten(audit_id: str, iid: int) -> dict:
    d = eigennotizen._eintrag(audit_id, iid, "codatei")
    c, sd = _co(audit_id, d.get("auditor"))
    alle = eigennotizen.sessions(audit_id, sd)[1:]
    ss = [s for s in alle if c["kuerzel"] in s.get("kuerzel", [])]
    fortschritt.melden(f"{c['kuerzel']}: Datei wird gelesen …")
    roh = (eigennotizen.ordner(audit_id) / d["datei"]).read_bytes()
    ablage = bild_ordner(audit_id) / str(iid)
    if ablage.is_dir():   # Bilder einer früheren Auswertung dieser Datei ersetzen
        for x in ablage.iterdir():
            x.unlink()
    bl = [b for b in absaetze(bloecke(d["name"], roh, ablage)) if b.get("zellen") or b["text"].strip() not in _vorlagentext(audit_id, c["name"])]
    if not bl:
        raise audits.Fehler(f"In „{d['name']}“ wurde kein Text gefunden (Scan ohne Text?).")
    einst = bericht.einstufungen(sd)
    struktur = struktur_zuordnen(bl, ss, alle, einst)
    feste_funde = []
    if struktur:
        zu, feste_funde = struktur
    else:
        zu = fest_zuordnen(bl, ss, alle, _koepfe(audit_id, sd, c["name"]))
    gueltig = {s["id"] for s in alle}
    st = ki.status(EINSATZ)
    standards = planung.standards(sd)
    funde, hinweise = [], []
    modus = st["anbieter"] if st["bereit"] else "ohne KI"
    if struktur:
        modus = "Session-Tabelle" + (" + " + st["anbieter"] if st["bereit"] and "" in zu else "")
    if st["bereit"] and (not struktur or "" in zu):
        liste = [{"id": s["id"], "session": s.get("nr"), "thema": s["thema"], "datum": s.get("datum"), "zeit": s.get("zeit")} for s in ss]
        nummeriert = [(i + 1, b["text"]) for i, b in enumerate(bl) if zu[i] != "-" and (not struktur or zu[i] == "")
                      and not _nur_bild(b["text"])]
        groesse = ki.abschnitt_groesse(EINSATZ)
        teile, akt, laenge = [], [], 0
        for n, t in nummeriert:
            if akt and laenge + len(t) > groesse:
                teile.append(akt); akt, laenge = [], 0
            akt.append((n, t)); laenge += len(t) + 6
        if akt:
            teile.append(akt)
        for k, teil in enumerate(teile, 1):
            fortschritt.melden(f"{c['kuerzel']}: Abschnitt {k} von {len(teile)} wird zugeordnet …", k - 1, len(teile))
            try:
                r = ki.co_auswerten(teil, liste, standards, einst, f"Abschnitt {k} von {len(teile)}" if len(teile) > 1 else "")
            except ki.KiFehler as e:
                raise audits.Fehler(f"KI: {e}")
            for x in r.get("zuordnung") or []:
                try:
                    i = int(x.get("absatz")) - 1
                except (TypeError, ValueError):
                    continue
                sid = str(x.get("session") or "")
                sid = next((s["id"] for s in alle if sid in (s["id"], s.get("nr"))), "")
                if 0 <= i < len(zu) and not zu[i] and sid:   # feste Zuordnung hat Vorrang
                    zu[i] = sid
            funde += ki.positiv_filtern([f for f in r.get("feststellungen") or [] if isinstance(f, dict)], ("zitat",))
    else:
        hinweise.append("Ohne KI: Zuordnung nur über Session-Nummern und Themen-Überschriften, mögliche Feststellungen per Stichwortsuche.")
    # Bilder ohne eigenen Text gehören zum Text davor (gleiche Session wie der Absatz, unter dem sie stehen)
    vorher = ""
    for i, b in enumerate(bl):
        if _nur_bild(b["text"]):
            if zu[i] in ("", ALLGEMEIN) and vorher:
                zu[i] = vorher
        elif zu[i] not in ("-", ""):
            vorher = zu[i]
    # Notizen im Wortlaut je Session speichern (vorherige Auswertung dieser Datei wird ersetzt)
    je = {}
    for b, sid in zip(bl, zu):
        if sid == "-":
            continue
        sid = sid if sid in gueltig else ALLGEMEIN
        je.setdefault(sid, []).append(b["text"].strip())
    if d.get("verbunden"):   # aus einem verbundenen Audit: Inhalt bleibt, Sätze werden umgestellt (Ben, 15.12.2026)
        if ki.status("notizen_uebernahme")["bereit"]:
            for k, (sid, zeilen) in enumerate(list(je.items()), 1):
                fortschritt.melden(f"{c['kuerzel']}: Notizen werden umformuliert ({k} von {len(je)}) …", k - 1, len(je))
                try:
                    je[sid] = [ki.notiz_umformulieren("\n".join(zeilen))]
                except ki.KiFehler as e:
                    hinweise.append(f"Umformulieren nicht möglich ({e}) – Wortlaut übernommen.")
                    break
        else:
            hinweise.append("Für das Umformulieren der Notizen aus dem verbundenen Audit ist keine KI gewählt "
                            "(Seite Prompts, „Notizen aus verbundenem Audit übernehmen“) – Wortlaut übernommen.")
        from . import uebernahme   # alle Daten in den Auditzeitraum dieses Audits (Ben, 15.12.2026)
        plan = uebernahme.datumsplan([b["text"] for b in bl] + ["\n".join(z) for z in je.values()],
                                     uebernahme.audittage(audit_id, sd))
        je = {sid: [uebernahme.datum_anpassen(z, plan) for z in zeilen] for sid, zeilen in je.items()}
        if plan:
            hinweise.append("Daten in den Auditzeitraum übernommen: " + ", ".join(
                f"{q:%d.%m.} → {z:%d.%m.%Y}" for q, z in sorted(plan.items())) + ".")
    with db.tx() as con:
        for x in planung._items(audit_id, "conotiz"):
            if str(x.get("quelle")) == str(iid):
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (x["_id"], audit_id))
    for sid, zeilen in je.items():
        eigennotizen._neu(audit_id, "conotiz", {"auditor": c["name"], "kuerzel": c["kuerzel"], "session": sid, "quelle": iid,
                                                 "quelle_name": d["name"], "text": "\n".join(zeilen)})
    # mögliche Feststellungen: Wortlaut des Co-Auditors
    vorschlaege = list(feste_funde)
    if feste_funde:
        funde = []    # eigener Feststellungen-Abschnitt des Co-Auditors hat Vorrang (keine Doppelten durch die KI)
    for f in funde:
        zitat = str(f.get("zitat") or "").strip()
        nrn = [n for n in (f.get("absaetze") or []) if isinstance(n, int) and 1 <= n <= len(bl)]
        voll = "\n".join(bl[n - 1]["text"] for n in nrn)
        roh = zitat if zitat and (zitat in voll or any(zitat in b["text"] for b in bl)) else voll
        if not roh.strip():
            continue
        sid = str(f.get("session") or "")
        sid = next((s["id"] for s in alle if sid in (s["id"], s.get("nr"))), "") or (zu[nrn[0] - 1] if nrn and zu[nrn[0] - 1] not in ("-", "") else "")
        vorschlaege.append({"rohtext": roh.strip(), "einstufung": eigennotizen._einstufung(f.get("einstufung"), einst),
                            "normbezug": str(f.get("normbezug") or "").strip(), "session": sid if sid in gueltig else ""})
    if not st["bereit"] and not feste_funde:
        for i, b in enumerate(bl):
            for v in ki.stichwort_vorschlaege(b["text"]):
                vorschlaege.append({"rohtext": v["beleg"], "einstufung": eigennotizen._einstufung(v.get("einstufung"), einst),
                                    "normbezug": "", "session": zu[i] if zu[i] in gueltig else ""})
    n = _vorschlaege_speichern(audit_id, c, iid, d["name"], vorschlaege, sd)
    fortschritt.melden(f"{c['kuerzel']}: Abgleich mit deinen Feststellungen …")
    abgleich(audit_id)
    _formulieren(audit_id, c["name"])
    d = eigennotizen._eintrag(audit_id, iid, "codatei")
    d.update(analysiert_am=db.now(), modus=modus, sessions=sorted(set(je) - {ALLGEMEIN}), version=AUSWERTUNG_VERSION)
    eigennotizen._speichern(audit_id, iid, {k: v for k, v in d.items() if not k.startswith("_")})
    offen = len([s for s in ss if s["id"] not in set(texte(audit_id, c["name"])) and not s.get("ablauf")])
    return {"ok": True, "modus": modus, "sessions": len(set(je) - {ALLGEMEIN}), "allgemein": len(je.get(ALLGEMEIN, [])),
            "vorschlaege": n, "ohne_notizen": offen, "hinweise": hinweise}


def _vorschlaege_speichern(audit_id: str, c: dict, iid: int, name: str, liste: list[dict], sd: dict) -> int:
    alt = [v for v in planung._items(audit_id, "covorschlag") if str(v.get("quelle")) == str(iid)]
    behalten = {re.sub(r"\s+", " ", v.get("rohtext", "")).strip(): v for v in alt}
    with db.tx() as con:
        for v in alt:
            if v.get("status") in ("offen", "doppelt"):
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (v["_id"], audit_id))
    n, gesehen = 0, set()
    for v in liste:
        k = re.sub(r"\s+", " ", v["rohtext"]).strip()
        if k in gesehen:
            continue
        gesehen.add(k)
        frueher = behalten.get(k)
        if frueher and frueher.get("status") in ("uebernommen", "verworfen"):
            continue   # schon entschieden
        nb = v["normbezug"] or normkatalog.vorschlag(v["rohtext"], bericht._standards(sd))["normbezug"]
        eigennotizen._neu(audit_id, "covorschlag", {
            "auditor": c["name"], "kuerzel": c["kuerzel"], "quelle": iid, "quelle_name": name, "rohtext": v["rohtext"],
            "sachverhalt": (frueher or {}).get("sachverhalt") or "", "einstufung": (frueher or {}).get("einstufung") or v["einstufung"],
            "normbezug": (frueher or {}).get("normbezug") or nb, "session": v["session"], "status": "offen",
            "abgleich_aus": bool((frueher or {}).get("abgleich_aus"))})
        n += 1
    return n


def _formulieren(audit_id: str, auditor: str) -> None:
    """KI-Fassung je offenem Vorschlag nach dem Prompt der Einstufung (nur wenn dafür eine KI gewählt ist)."""
    offen = [v for v in planung._items(audit_id, "covorschlag") if v.get("auditor") == auditor and v.get("status") == "offen"
             and not str(v.get("sachverhalt") or "").strip()]
    for i, v in enumerate(offen, 1):
        if not ki.status(f"feststellung_{v.get('einstufung') or ''}")["bereit"]:
            continue
        fortschritt.melden(f"{v.get('kuerzel')}: Feststellung {i} von {len(offen)} wird formuliert …", i - 1, len(offen))
        try:
            v["sachverhalt"] = ki.formulieren("feststellung", v["rohtext"], {"einstufung": v.get("einstufung"),
                                                                              "normbezug": v.get("normbezug")}, audit_id)
        except ki.KiFehler as e:
            v["fehler"] = str(e)
        eigennotizen._speichern(audit_id, v["_id"], {k: x for k, x in v.items() if not k.startswith("_")})


# ------------------------------------------------------------------ Abgleich mit den eigenen Feststellungen

def _eigene(audit_id: str) -> list[dict]:
    out = []
    for f in planung._items(audit_id, "feststellung"):
        out.append({"key": f"F{f.get('nr') or f['_id']}", "text": str(f.get("sachverhalt") or f.get("rohtext") or ""),
                    "titel": f"Feststellung {f.get('nr') or ''} ({f.get('einstufung') or ''})".strip()})
    for v in planung._items(audit_id, "vorschlag"):
        if v.get("status") == "offen":
            out.append({"key": f"V{v['_id']}", "text": str(v.get("sachverhalt") or ""), "titel": "Mögliche Feststellung aus „Meine Notizen“"})
    return [x for x in out if x["text"].strip()]


def _woerter(t: str) -> set:
    return set(re.findall(r"[a-zäöüß0-9]{5,}", (t or "").lower()))


def abgleich(audit_id: str) -> dict:
    """Offene/doppelte Vorschläge der Co-Auditoren gegen die eigenen Feststellungen prüfen (lokal, mit KI zusätzlich)."""
    eigene = _eigene(audit_id)
    vs = [v for v in planung._items(audit_id, "covorschlag") if v.get("status") in ("offen", "doppelt") and not v.get("abgleich_aus")]
    ki_treffer = {}
    if vs and eigene and ki.status(EINSATZ)["bereit"]:
        try:
            r = ki.co_abgleich([{"id": v["_id"], "text": v.get("rohtext")} for v in vs],
                               [{"schluessel": e["key"], "text": e["text"]} for e in eigene])
            ki_treffer = {int(x["id"]): str(x.get("gleich") or "") for x in r.get("ergebnisse") or [] if str(x.get("id", "")).isdigit()}
        except (ki.KiFehler, ValueError, TypeError, KeyError):
            ki_treffer = {}
    doppelt = 0
    for v in vs:
        treffer = None
        k = ki_treffer.get(v["_id"])
        if k:
            treffer = next((e for e in eigene if e["key"] == k), None)
        if treffer is None and v["_id"] not in ki_treffer:
            wv = _woerter(v.get("rohtext"))
            for e in eigene:
                we = _woerter(e["text"])
                jac = len(wv & we) / max(1, len(wv | we))
                if eigennotizen._aehnlich(v.get("rohtext", ""), e["text"]) >= 0.6 or jac >= 0.5:
                    treffer = e
                    break
        neu = "doppelt" if treffer else "offen"
        if neu != v.get("status") or (treffer and v.get("gleich") != treffer["titel"]):
            v["status"] = neu
            v["gleich"] = treffer["titel"] if treffer else ""
            v["gleich_text"] = treffer["text"][:400] if treffer else ""
            eigennotizen._speichern(audit_id, v["_id"], {k: x for k, x in v.items() if not k.startswith("_")})
        doppelt += bool(treffer)
    return {"geprueft": len(vs), "doppelt": doppelt}


# ------------------------------------------------------------------ Lesen für Word, Oberfläche, Feststellungen

def texte(audit_id: str, auditor: str | None) -> dict:
    """Session-uid -> Notizen des Co-Auditors im Wortlaut (für sein Notizen-Exemplar)."""
    out: dict = {}
    if not auditor:
        return out
    for n in planung._items(audit_id, "conotiz"):
        if n.get("auditor") == auditor and n.get("session") and n.get("session") != ALLGEMEIN and str(n.get("text") or "").strip():
            out[n["session"]] = (out[n["session"]] + "\n\n" + n["text"]) if out.get(n["session"]) else n["text"]
    return out


AUSWERTUNG_VERSION = 4   # 4: PDF mit Tabellen und Bildern; 2: eigene Session-Tabelle des Co-Auditors; 3: Screenshots aus den Notizen (Ben, 15.12.2026)


def _nachauswerten(audit_id: str, sd: dict) -> list[str]:
    """Früher ausgewertete Dateien mit eigener Session-Tabelle einmal neu zuordnen (alte Zuordnung war falsch,
    Ben 15.12.2026). Nur wenn dafür keine KI nötig ist – sonst bleibt es beim Knopf „Auswerten“."""
    erledigt = []
    for d in planung._items(audit_id, "codatei"):
        if not d.get("analysiert_am") or int(d.get("version") or 1) >= AUSWERTUNG_VERSION or d.get("verbunden"):
            continue
        try:
            c, _ = _co(audit_id, d.get("auditor"))
            alle = eigennotizen.sessions(audit_id, sd)[1:]
            ss = [x for x in alle if c["kuerzel"] in x.get("kuerzel", [])]
            roh = (eigennotizen.ordner(audit_id) / d["datei"]).read_bytes()
            bl = absaetze(bloecke(d["name"], roh))
            st = struktur_zuordnen(bl, ss, alle, bericht.einstufungen(sd))
            if st and "" not in st[0]:
                auswerten(audit_id, d["_id"])
                erledigt.append(d["name"])
            else:
                eigennotizen._speichern(audit_id, d["_id"], {**{k: v for k, v in d.items() if not k.startswith("_")},
                                                            "version": AUSWERTUNG_VERSION})
        except Exception as e:
            print(f"Co-Auditoren: {d.get('name')} nicht neu zugeordnet: {e}")
    return erledigt


def uebersicht(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    neu_zugeordnet = _nachauswerten(audit_id, sd)
    alle = eigennotizen.sessions(audit_id, sd)
    notizen = planung._items(audit_id, "conotiz")
    dateien = planung._items(audit_id, "codatei")
    vs = planung._items(audit_id, "covorschlag")
    out = []
    for c in co_auditoren(sd):
        eigene_s = [s for s in alle[1:] if c["kuerzel"] in s.get("kuerzel", [])]
        ns = [n for n in notizen if n.get("auditor") == c["name"]]
        mit = {n.get("session") for n in ns if str(n.get("text") or "").strip()}
        # Ablauf-Themen brauchen keine Notizen; Eröffnung/Abschluss haben die Textvorlage (Ben, 15.12.2026)
        out.append({**c, "sessions": [{**s, "notizen": s["id"] in mit or bool(s.get("vorlage"))} for s in eigene_s],
                    "notizen": ns, "dateien": [{k: v for k, v in x.items() if k != "text"} for x in dateien if x.get("auditor") == c["name"]],
                    "vorschlaege": {st: len([v for v in vs if v.get("auditor") == c["name"] and v.get("status") == st])
                                    for st in ("offen", "doppelt", "uebernommen")}})
    return {"coauditoren": out, "sessions": alle, "ki": ki.status(EINSATZ), "neu_zugeordnet": neu_zugeordnet,
            "hinweis": "" if out else "Im Stammdatenblatt sind keine Co-Auditoren eingetragen (Auditteam 1–6)."}


def notiz_aendern(audit_id: str, iid: int, daten: dict) -> dict:
    n = eigennotizen._eintrag(audit_id, iid, "conotiz")
    if "session" in daten:
        n["session"] = str(daten["session"] or ALLGEMEIN)
    eigennotizen._speichern(audit_id, iid, {k: v for k, v in n.items() if not k.startswith("_")})
    return {"ok": True}


def notiz_loeschen(audit_id: str, iid: int) -> dict:
    eigennotizen._eintrag(audit_id, iid, "conotiz")
    with db.tx() as con:
        con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (iid, audit_id))
    return {"ok": True}


def vorschlaege(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    ss = {s["id"]: s for s in eigennotizen.sessions(audit_id, sd)}
    vs = planung._items(audit_id, "covorschlag")
    out = []
    for c in co_auditoren(sd):
        eig = [dict(v, session_label=(ss.get(v.get("session")) or {}).get("label", "")) for v in vs if v.get("auditor") == c["name"]]
        out.append({**c, "vorschlaege": eig})
    namen = {c["name"] for c in co_auditoren(sd)}
    rest = [v for v in vs if v.get("auditor") not in namen and v.get("status") != "uebernommen"]
    if rest:   # Co-Auditor inzwischen aus dem Stammdatenblatt entfernt: Vorschläge nicht verlieren
        out.append({"name": "Ehemalige Co-Auditoren", "kuerzel": "", "email": "", "vorschlaege": rest})
    return {"coauditoren": out, "einstufungen": bericht.einstufungen(sd)}


def vorschlag_aendern(audit_id: str, iid: int, daten: dict) -> dict:
    v = eigennotizen._eintrag(audit_id, iid, "covorschlag")
    for k in ("rohtext", "sachverhalt", "einstufung", "normbezug", "session"):
        if k in daten:
            v[k] = str(daten[k] or "")
    if daten.get("status") in ("offen", "verworfen"):
        if daten["status"] == "offen" and v.get("status") == "doppelt" and daten.get("gleich_ignorieren"):
            v["abgleich_aus"] = True   # Ben: doch eigene Feststellung – nicht wieder als doppelt markieren
            v["gleich"] = v["gleich_text"] = ""
        v["status"] = daten["status"]
    eigennotizen._speichern(audit_id, iid, {k: x for k, x in v.items() if not k.startswith("_")})
    return {"ok": True}


def uebernehmen(h, audit_id: str, iid: int, post_item) -> dict:
    """Vorschlag eines Co-Auditors als Feststellung übernehmen (fließt sofort in die Auditdokumente)."""
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    v = eigennotizen._eintrag(audit_id, iid, "covorschlag")
    if v.get("status") == "uebernommen":
        raise audits.Fehler("Diese Feststellung wurde bereits übernommen.")
    s = {x["id"]: x for x in eigennotizen.sessions(audit_id, sd)}.get(v.get("session") or "")
    nb = v.get("normbezug") or normkatalog.vorschlag(v.get("rohtext") or "", bericht._standards(sd))["normbezug"]
    treffer = sorted((nb.find(x), x) for x in planung.standards(sd) if x and x in nb)
    nachweis = f"Session {s['nr']} ({s['thema']}), Auditor {v.get('kuerzel')}" if s and s.get("nr") else f"Notizen Auditor {v.get('kuerzel')}"
    daten = {"nr": str(len(planung._items(audit_id, "feststellung")) + 1),
             "einstufung": eigennotizen._einstufung(v.get("einstufung"), bericht.einstufungen(sd)),
             "standard": treffer[0][1] if treffer else "", "kriterium": nb, "bereich": (s or {}).get("thema") or "",
             "rohtext": v.get("rohtext") or "", "sachverhalt": (v.get("sachverhalt") or v.get("rohtext") or "").strip(),
             "nachweis": nachweis, "aus_covorschlag": iid, "auditor": v.get("kuerzel") or ""}
    res = post_item(h, {"art": "feststellung", "daten": daten}, {}, audit_id)
    v["status"], v["feststellung_id"], v["feststellung_nr"] = "uebernommen", res.get("id"), daten["nr"]
    eigennotizen._speichern(audit_id, iid, {k: x for k, x in v.items() if not k.startswith("_")})
    return res
