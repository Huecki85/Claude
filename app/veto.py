"""Reiter „Veto-Prozess“ (Ben, 20.12.2026) – für alle Auditfälle (TNC-Audit, KRITIS, DQS, Transferaudit).

„Dort werde ich die Rückmeldungen von den Veto-Prüfern hochladen. Diese Rückmeldungen sollen analysiert werden und die
entsprechenden Punkte sollen mir in der Auditdoku angezeigt werden, damit ich das korrigieren kann.“

Ablauf
- Ben legt Rückmeldungen ab: E-Mails (.eml, Anhänge werden mit abgelegt), PDF, Word, Text. Die Datei kommt in den
  Datenordner des Audits und – nie überschreibend – in den Auditordner unter „Veto-Prozess/“.
- Auswerten macht daraus einzelne Punkte (vetopunkt):
  * Word-Kommentare und Änderungen im Überarbeitungsmodus → je Kommentar/Absatz ein Punkt mit der markierten Stelle.
  * PDF-Kommentare (Notiz, Textfeld, Markierung, Durchstreichung …) → je Kommentar ein Punkt mit der markierten Stelle.
  * Sonst der Text (E-Mail, Brief, Freigabeprotokoll): mit der gewählten KI (Einsatzfall veto_auswerten), ohne KI
    nach Aufzählungen/Absätzen.
- Jeder Punkt wird einem Dokument des Audits (Reiter unten), wo möglich einem Feld darin, und einem Arbeitsblatt
  zugeordnet. Die Dokumentansicht markiert die Felder bzw. Absätze rot und listet die Punkte oben; im Arbeitsblatt
  erscheint ein Hinweis. Ben hakt ab (korrigiert) oder lehnt mit Stellungnahme ab; die Zuordnung ist änderbar.

Die App ändert an der Auditdoku nichts selbst – korrigiert wird von Ben im Dokument.
"""
from __future__ import annotations

import base64
import email
import email.policy
import hashlib
import html as htmlmod
import io
import re
import zipfile
from pathlib import Path

from . import audits, db, eigennotizen, fortschritt, ki, planung

ORDNER = "Veto-Prozess"
Z_VETO = "veto_auswerten"
K_DATEI, K_PUNKT = "vetodatei", "vetopunkt"
ENDUNGEN = (".pdf", ".docx", ".eml", ".txt", ".md", ".rtf", ".odt", ".doc", ".html", ".htm", ".xlsx", ".pages")
STATUS = ("offen", "korrigiert", "abgelehnt")

VETO_STANDARD = (
    "Die Texte sind Rückmeldungen von Veto-Prüfern (Vetoprüfung/Freigabe der Zertifizierungsstelle) zu einer "
    "Auditdokumentation. Liste jeden einzelnen Punkt, den der Auditor korrigieren, ergänzen, nachreichen oder klären soll, "
    "als eigenen Eintrag – auch wenn mehrere Punkte in einem Satz stehen. beanstandung: was falsch ist oder fehlt, "
    "sachlich und vollständig; korrektur: was konkret zu ändern ist, falls genannt, sonst leer; dokument: das betroffene "
    "Dokument – möglichst genau einer der unten genannten Dateinamen, sonst so wie genannt (z. B. Auditbericht, Auditplan, "
    "Zertifikatsbestellung, NC 2), leer, wenn keins erkennbar; stelle: Kapitel, Abschnitt, Feld, Tabelle oder Seite, falls "
    "genannt; zitat: die betroffene Textstelle der Auditdoku wörtlich, nur wenn sie im Text steht; pruefer: Name des "
    "Veto-Prüfers, falls erkennbar. Begrüßung, Dank, Signatur, Weiterleitungsköpfe und reine Freigabevermerke ohne "
    "Handlungsbedarf sind keine Punkte. Erfinde nichts.")
SCHEMA = ki._obj({"punkte": {"type": "array", "items": ki._obj({
    "beanstandung": ki._S, "korrektur": ki._S, "dokument": ki._S, "stelle": ki._S, "zitat": ki._S, "pruefer": ki._S})}})

# Arbeitsblätter, die ein Punkt betreffen kann (Schlüssel wie die Reiter in app.js); erste passende Regel gewinnt
ZIELE = [
    ("vorjahr", "Vorjahresfeststellungen", r"vorjahr|vorherigen audit|vorangegangenen audit|aus dem letzten audit"),
    ("feststellung", "Feststellungen", r"feststellung|nichtkonformit|\bn[ck]\s*-?\s*\d|\bn[ck]s?\b|verbesserungspotenzial|\bvps?\b|"
                                       r"abweichung|\bofi\b|anmerkung|einstufung|korrekturma(ß|ss)nahme"),
    ("kalkulation", "Kalkulation", r"kalkulation|auditprogramm|auditzeitberechnung|a00f011|a00f030"),
    ("planung", "Auditplanung", r"auditplan|zeitplan|agenda|audittag|auditdauer|auditzeit|personentag|manntag|remote-anteil"),
    ("teilnehmer", "Teilnehmer", r"teilnehmer"),
    ("abrechnung", "Auditabrechnung", r"abrechnung|reisekosten|beleg"),
    ("unterschriften", "Digitale Unterschriften", r"unterschrift|unterzeichn|signatur|signiert"),
    ("zusammenfassung", "Auditzusammenfassung", r"zusammenfassung|unternehmensprofil|firmenprofil"),
    ("bnetza", "BNetzA-Dokumente", r"bnetza|bundesnetzagentur|betriebsst(ä|ae)tte"),
    ("msthemen", "Auditierte Themen", r"auditierte themen"),
    ("msbewertung", "Bewertung des Managementsystems", r"bewertung des managementsystems"),
    ("msprozesse", "Managementsystem und seine Prozesse", r"prozesslandschaft|prozessmodell|managementsystem und seine prozesse"),
    ("meinenotizen", "Meine Notizen", r"notizen|aufzeichnungen zum audit|auditprotokoll"),
    ("stammdaten", "Stammdatenblatt", r"stammdaten|geltungsbereich|scope|standort|anschrift|mitarbeiter(zahl|anzahl)|"
                                      r"zertifikatsnummer|registriernummer|eac|nace"),
]
ZIEL_LABEL = {k: l for k, l, _ in ZIELE}
ZIEL_LABEL.update({"allgemein": "Allgemein", "transfer": "Transfer-Checkliste A00F500"})


def _items(audit_id: str, kind: str) -> list[dict]:
    return planung._items(audit_id, kind)


def _ohne_id(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def _eintrag(audit_id: str, iid: int, kind: str) -> dict:
    return eigennotizen._eintrag(audit_id, iid, kind)


def datenordner(audit_id: str) -> Path:
    p = eigennotizen.ordner(audit_id) / "veto"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _norm(t) -> str:
    return re.sub(r"\s+", " ", str(t or "")).strip().lower()


def _knapp(t) -> str:
    """Vergleichsform: nur Buchstaben/Ziffern."""
    return re.sub(r"[^0-9a-zäöüß]+", "", str(t or "").lower())


def _sicherer_name(name: str) -> str:
    n = Path(str(name or "").replace("\\", "/")).name
    n = re.sub(r'[\x00-\x1f:*?"<>|/]', "_", n).strip().lstrip(".") or "Rückmeldung"
    return n[:150]


def _frei(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        q = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not q.exists():
            return q
        i += 1


def _auditordner(a: dict) -> Path | None:
    if a.get("art") == "transfer":
        from . import transfer
        return transfer.ordner(a["id"], anlegen_=False)
    return audits.audit_folder(a)


# ------------------------------------------------------------------ Ablage

def ablegen(audit_id: str, dateien: list[dict], aus: str = "") -> dict:
    """Rückmeldungen speichern. dateien: [{name, daten (base64)}]. Bytegleiche Dateien entfallen. E-Mails (.eml):
    Anhänge werden als eigene Rückmeldungen mit abgelegt. Rückgabe: neue Datei-Ids."""
    a = audits.get_audit(audit_id)
    vorhanden = {x.get("sha256") for x in _items(audit_id, K_DATEI)}
    runde = max([int(x.get("runde") or 1) for x in _items(audit_id, K_DATEI)] or [0])
    neu, doppelt, fehler = [], [], []
    for f in dateien:
        name = _sicherer_name(f.get("name"))
        try:
            roh = base64.b64decode(f.get("daten") or "")
        except Exception:
            fehler.append(f"{name}: Datei nicht lesbar")
            continue
        h = hashlib.sha256(roh).hexdigest()
        if h in vorhanden:
            doppelt.append(name)
            continue
        ext = Path(name).suffix.lower()
        if ext == ".msg":
            fehler.append(f"{name}: Outlook-Nachrichten (.msg) kann die App nicht lesen – bitte in Outlook als .eml "
                          "(„Speichern unter“) oder als PDF ablegen.")
            continue
        ziel = _frei(datenordner(audit_id) / name)
        with open(ziel, "xb") as fh:
            fh.write(roh)
        iid = eigennotizen._neu(audit_id, K_DATEI, {
            "name": name, "datei": ziel.name, "sha256": h, "groesse": len(roh), "abgelegt": db.now(),
            "status": "neu", "aus": aus, "runde": runde if aus else runde + (0 if neu else 1)})
        vorhanden.add(h)
        neu.append(iid)
        if ext == ".eml":
            try:
                anh = _eml_anhaenge(roh)
            except Exception:
                anh = []
            if anh:
                r = ablegen(audit_id, anh, aus=name)
                neu += r["neu"]
                doppelt += r["doppelt"]
                fehler += r["fehler"]
    if neu:
        with db.tx() as con:
            db.log(con, audit_id, "Veto-Prozess", f"{len(neu)} Rückmeldung(en) abgelegt")
    in_auditordner(audit_id, a)
    return {"neu": neu, "doppelt": doppelt, "fehler": fehler}


MUENDLICH_HINWEIS = (
    "Diese Rückmeldung kam mündlich (Telefonat oder Gespräch): eigene Stichpunkte des Auditors oder ein Transkript. "
    "Nimm nur, was der Veto-Prüfer beanstandet oder zu korrigieren bittet, als Punkt auf – keine Rückfragen, Zustimmungen, "
    "Erklärungen des Auditors oder Gesprächsorganisation. Bei einem Transkript ohne Sprecherangabe gilt: Aufforderungen und "
    "Beanstandungen stammen vom Veto-Prüfer.")


def muendlich(audit_id: str, text: str, pruefer: str = "", datum: str = "") -> dict:
    """Mündliche Rückmeldung (Ben, 21.12.2026): Stichpunkte oder Transkript werden wie eine abgelegte Rückmeldung
    gespeichert (Textdatei im Datenordner und im Auditordner „Veto-Prozess/“) und danach ausgewertet."""
    text = str(text or "").strip()
    if not text:
        raise audits.Fehler("Bitte die mündliche Rückmeldung eintragen (Stichpunkte oder Transkript).")
    pruefer = re.sub(r"\s+", " ", str(pruefer or "")).strip()[:80]
    datum = str(datum or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", datum):
        datum = db.now()[:10]
    name = f"Mündliche Rückmeldung {datum}" + (f" ({pruefer})" if pruefer else "") + ".txt"
    r = ablegen(audit_id, [{"name": name, "daten": base64.b64encode(text.encode("utf-8")).decode()}])
    if r["doppelt"] and not r["neu"]:
        raise audits.Fehler("Genau diese Rückmeldung ist schon abgelegt.")
    for iid in r["neu"]:
        d = _eintrag(audit_id, iid, K_DATEI)
        d.update(muendlich=True, pruefer=pruefer, datum=datum)
        eigennotizen._speichern(audit_id, iid, _ohne_id(d))
    return r


def in_auditordner(audit_id: str, a: dict | None = None) -> int:
    """Rückmeldungen in den Auditordner „Veto-Prozess/“ kopieren – nie überschreiben (gleicher Inhalt → nichts,
    anderer Inhalt → „Name (2).ext“)."""
    a = a or audits.get_audit(audit_id)
    f = _auditordner(a)
    if not f or not f.is_dir():
        return 0
    n = 0
    for d in _items(audit_id, K_DATEI):
        if d.get("im_auditordner"):
            continue
        src = datenordner(audit_id) / d["datei"]
        if not src.is_file():
            continue
        zord = f / ORDNER
        zord.mkdir(exist_ok=True)
        dst = zord / d["name"]
        if dst.is_file() and hashlib.sha256(dst.read_bytes()).hexdigest() == d.get("sha256"):
            pass
        else:
            dst = _frei(dst)
            with open(dst, "xb") as fh:
                fh.write(src.read_bytes())
            n += 1
        d["im_auditordner"] = dst.relative_to(f).as_posix()
        eigennotizen._speichern(audit_id, d["_id"], _ohne_id(d))
    return n


def datei_pfad(audit_id: str, iid: int) -> tuple[Path, str]:
    d = _eintrag(audit_id, iid, K_DATEI)
    p = datenordner(audit_id) / d["datei"]
    if not p.is_file() or p.resolve().parent != datenordner(audit_id).resolve():
        raise audits.Fehler("Datei nicht gefunden.", 404)
    return p, d["name"]


def datei_loeschen(audit_id: str, iid: int) -> dict:
    """Rückmeldung aus der App entfernen (die Kopie im Auditordner bleibt). Ihre Punkte verschwinden mit, außer
    solchen, die Ben schon bearbeitet hat (Status oder Stellungnahme)."""
    d = _eintrag(audit_id, iid, K_DATEI)
    weg = [p["_id"] for p in _items(audit_id, K_PUNKT) if p.get("datei_id") == iid and not _bearbeitet(p)]
    with db.tx() as con:
        con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind=?", (iid, audit_id, K_DATEI))
        for pid in weg:
            con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind=?", (pid, audit_id, K_PUNKT))
        db.log(con, audit_id, "Veto-Prozess", f"Rückmeldung „{d['name']}“ entfernt")
    p = datenordner(audit_id) / d["datei"]
    if p.is_file() and not any(x.get("datei") == d["datei"] for x in _items(audit_id, K_DATEI)):
        p.unlink()
    return uebersicht(audit_id)


# ------------------------------------------------------------------ Lesen

def _eml_teile(roh: bytes):
    return email.message_from_bytes(roh, policy=email.policy.default)


def _eml_anhaenge(roh: bytes) -> list[dict]:
    m = _eml_teile(roh)
    out = []
    for teil in m.iter_attachments():
        name = teil.get_filename() or ""
        if not name or Path(name).suffix.lower() not in ENDUNGEN + (".msg",):
            continue
        daten = teil.get_payload(decode=True) or b""
        if daten:
            out.append({"name": name, "daten": base64.b64encode(daten).decode()})
    return out


def _html_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style|head).*?</\1>", " ", h)
    h = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>|<li[^>]*>", "\n", h)
    h = re.sub(r"(?s)<[^>]+>", " ", h)
    return re.sub(r"[ \t\xa0]+", " ", htmlmod.unescape(h))


def eml_text(roh: bytes) -> tuple[str, str]:
    """(Text, Absender) einer E-Mail."""
    m = _eml_teile(roh)
    body = m.get_body(preferencelist=("plain", "html"))
    t = ""
    if body is not None:
        t = body.get_content()
        if body.get_content_type() == "text/html":
            t = _html_text(t)
    kopf = f"Betreff: {m.get('subject', '')}\n"
    return kopf + t, str(m.get("from", "") or "")


def _pdf_text(roh: bytes) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages)


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _w_text(el) -> str:
    teile = []
    for x in el.iter():
        if x.tag in (W + "t", W + "delText"):
            teile.append(x.text or "")
        elif x.tag == W + "tab":
            teile.append(" ")
        elif x.tag in (W + "br", W + "cr"):
            teile.append("\n")
        elif x.tag == W + "p" and teile:
            teile.append("\n")
    return re.sub(r"[ \t]+", " ", "".join(teile)).strip()


def docx_anmerkungen(roh: bytes) -> list[dict]:
    """Word-Kommentare (mit markierter Stelle) und Änderungen im Überarbeitungsmodus (je Absatz)."""
    from lxml import etree
    z = zipfile.ZipFile(io.BytesIO(roh))
    namen = set(z.namelist())
    if "word/document.xml" not in namen:
        return []
    doc = etree.fromstring(z.read("word/document.xml"))
    kommentare = {}
    if "word/comments.xml" in namen:
        for c in etree.fromstring(z.read("word/comments.xml")).iter(W + "comment"):
            kommentare[c.get(W + "id")] = {"autor": c.get(W + "author") or "", "datum": (c.get(W + "date") or "")[:10],
                                          "text": _w_text(c)}
    anker, offen, absatz_von = {}, set(), {}
    for el in doc.iter():
        if el.tag == W + "commentRangeStart":
            offen.add(el.get(W + "id"))
        elif el.tag == W + "commentRangeEnd":
            offen.discard(el.get(W + "id"))
        elif el.tag in (W + "t", W + "delText"):
            for i in offen:
                anker.setdefault(i, []).append(el.text or "")
        elif el.tag == W + "commentReference":
            p = next((x for x in el.iterancestors() if x.tag == W + "p"), None)
            if p is not None:
                absatz_von[el.get(W + "id")] = _w_text(p)
    out = []
    for i, k in kommentare.items():
        if not k["text"]:
            continue
        zitat = re.sub(r"\s+", " ", "".join(anker.get(i, []))).strip() or absatz_von.get(i, "")
        out.append({"herkunft": "kommentar", "beanstandung": k["text"], "zitat": zitat[:600], "pruefer": k["autor"],
                    "datum": k["datum"]})
    for p in doc.iter(W + "p"):
        ins = [x for x in p.iter(W + "ins")]
        dele = [x for x in p.iter(W + "del")]
        if not ins and not dele:
            continue
        neu_t = " ".join(t for t in (_w_text(x) for x in ins) if t)
        alt_t = " ".join(t for t in (_w_text(x) for x in dele) if t)
        if not neu_t and not alt_t:
            continue
        # Absatz ohne Einfügungen = Stand der Auditdoku
        teile = []
        for x in p.iter(W + "t", W + "delText"):
            if next((a for a in x.iterancestors() if a.tag == W + "ins"), None) is None:
                teile.append(x.text or "")
        vorher = re.sub(r"\s+", " ", "".join(teile)).strip()
        autor = (ins or dele)[0].get(W + "author") or ""
        b = "Änderungsvorschlag im Überarbeitungsmodus: " + "; ".join(
            x for x in ((f"streichen „{alt_t}“" if alt_t else ""), (f"einfügen „{neu_t}“" if neu_t else "")) if x)
        out.append({"herkunft": "aenderung", "beanstandung": b, "korrektur": (f"„{alt_t}“ → „{neu_t}“" if alt_t and neu_t
                    else f"einfügen: „{neu_t}“" if neu_t else f"streichen: „{alt_t}“"), "zitat": vorher[:600],
                    "pruefer": autor})
    return out


_PDF_ARTEN = {"/Text": "Notiz", "/FreeText": "Textfeld", "/Highlight": "Markierung", "/Underline": "Unterstreichung",
              "/StrikeOut": "Durchstreichung", "/Squiggly": "Wellenlinie", "/Square": "Rahmen", "/Circle": "Kreis",
              "/Ink": "Freihand", "/Caret": "Einfügemarke", "/Stamp": "Stempel", "/Polygon": "Form", "/Line": "Linie"}


def pdf_anmerkungen(roh: bytes) -> list[dict]:
    """PDF-Kommentare mit Text bzw. markierter Stelle."""
    from pypdf import PdfReader
    try:
        r = PdfReader(io.BytesIO(roh))
    except Exception:
        return []
    roh_liste = []
    for sn, page in enumerate(r.pages, 1):
        try:
            annots = page.get("/Annots") or []
            annots = annots.get_object() if hasattr(annots, "get_object") else annots
        except Exception:
            continue
        for ref in annots:
            try:
                an = ref.get_object()
            except Exception:
                continue
            st = str(an.get("/Subtype") or "")
            if st not in _PDF_ARTEN:
                continue
            if an.get("/IRT") is not None and str(an.get("/RT") or "") == "/Group":
                continue
            inhalt = str(an.get("/Contents") or "").strip()
            rect = [float(x) for x in (an.get("/Rect") or [])][:4]
            qp = [float(x) for x in (an.get("/QuadPoints") or [])]
            roh_liste.append({"seite": sn, "art": st, "inhalt": inhalt, "autor": str(an.get("/T") or "").strip(),
                              "rect": rect, "quads": qp})
    if not roh_liste:
        return []
    zitate = _pdf_zitate(roh, roh_liste)
    out = []
    for i, x in enumerate(roh_liste):
        z = zitate.get(i, "")
        if not x["inhalt"] and not z:
            continue
        art = _PDF_ARTEN[x["art"]]
        if x["art"] == "/StrikeOut":
            b = x["inhalt"] or f"Streichen: „{z}“"
        elif x["inhalt"]:
            b = x["inhalt"]
        else:
            b = f"{art} ohne Kommentar"
        out.append({"herkunft": "kommentar", "beanstandung": b, "zitat": z[:600], "pruefer": x["autor"],
                    "stelle": f"S. {x['seite']}", "seite": x["seite"]})
    return out


def _pdf_zitate(roh: bytes, liste: list[dict]) -> dict:
    """Text unter Markierungen (QuadPoints bzw. Rechteck)."""
    out = {}
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(roh)) as pdf:
            for i, x in enumerate(liste):
                if x["art"] not in ("/Highlight", "/Underline", "/StrikeOut", "/Squiggly", "/Square", "/Caret"):
                    continue
                page = pdf.pages[x["seite"] - 1]
                h = float(page.height)
                kaesten = []
                q = x["quads"]
                for j in range(0, len(q) - 7, 8):
                    xs, ys = q[j:j + 8:2], q[j + 1:j + 8:2]
                    kaesten.append((min(xs), h - max(ys), max(xs), h - min(ys)))
                if not kaesten and len(x["rect"]) == 4:
                    x0, y0, x1, y1 = x["rect"]
                    kaesten.append((min(x0, x1), h - max(y0, y1), max(x0, x1), h - min(y0, y1)))
                teile = []
                for (x0, top, x1, bottom) in kaesten:
                    bb = (max(0, x0 - 1), max(0, top - 1), min(float(page.width), x1 + 1), min(h, bottom + 1))
                    try:
                        t = page.within_bbox(bb).extract_text() or ""
                    except Exception:
                        t = ""
                    if t.strip():
                        teile.append(t.strip())
                out[i] = re.sub(r"\s+", " ", " ".join(teile)).strip()
    except Exception:
        pass
    return out


def datei_lesen(name: str, roh: bytes) -> dict:
    """{anmerkungen: [...], text: str, absender: str} einer Rückmeldung."""
    ext = Path(name).suffix.lower()
    if ext == ".eml":
        t, von = eml_text(roh)
        return {"anmerkungen": [], "text": t, "absender": von}
    if ext == ".pdf":
        an = pdf_anmerkungen(roh)
        return {"anmerkungen": an, "text": "" if an else _pdf_text(roh), "absender": ""}
    if ext == ".docx":
        an = docx_anmerkungen(roh)
        if an:
            return {"anmerkungen": an, "text": "", "absender": ""}
    if ext in (".html", ".htm"):
        return {"anmerkungen": [], "text": _html_text(roh.decode("utf-8", "replace")), "absender": ""}
    if ext in (".txt", ".md"):
        return {"anmerkungen": [], "text": roh.decode("utf-8", "replace"), "absender": ""}
    if ext == ".xlsx":
        from . import audittrail
        return {"anmerkungen": [], "text": "\n".join(s["text"] for s in audittrail.stellen_lesen(name, roh)), "absender": ""}
    from . import coauditoren
    bl = coauditoren.bloecke(name, roh)
    return {"anmerkungen": [], "text": "\n".join(b["text"] for b in bl), "absender": ""}


# ------------------------------------------------------------------ Text → Punkte

_GRUSS = re.compile(r"^\s*(mit freundlichen|freundliche grüße|viele grüße|beste grüße|liebe grüße|herzliche grüße|"
                    r"gruß|grüße|best regards|kind regards|regards|--\s*$|-----\s*original|von:\s|from:\s|gesendet:)", re.I)
_ANREDE = re.compile(r"^\s*(hallo|guten (morgen|tag|abend)|sehr geehrte[rn]?|liebe[rs]?|hi|moin|servus)\b[^.!?]{0,60}[,!]?\s*$", re.I)
_PUNKT = re.compile(r"^\s*(?:\d{1,2}(?:\.\d{1,2})*[.)]|[-•*▪–·]|[a-z]\)|\(\d+\)|\[\s?\])\s+")
_FLOSKEL = re.compile(r"^\s*(betreff:|anbei|vielen dank|danke|bitte um (rückmeldung|kurze rückmeldung)|ich habe die|"
                      r"die vetoprüfung|bei fragen|für rückfragen)", re.I)


def lokal_punkte(text: str) -> list[dict]:
    """Ohne KI: Aufzählungspunkte, sonst Absätze (ohne Anrede, Grußformel, Signatur, zitierte Mails)."""
    zeilen = []
    for z in str(text or "").splitlines():
        if _GRUSS.match(z):
            break
        if z.lstrip().startswith(">"):
            continue
        zeilen.append(z.rstrip())
    punkte = []
    if sum(1 for z in zeilen if _PUNKT.match(z)) >= 1:
        akt = None
        for z in zeilen:
            if _PUNKT.match(z):
                if akt:
                    punkte.append(akt)
                akt = _PUNKT.sub("", z).strip()
            elif akt is not None and z.strip():
                akt += " " + z.strip()
            elif akt is not None and not z.strip():
                punkte.append(akt)
                akt = None
        if akt:
            punkte.append(akt)
    else:
        absatz = []
        for z in zeilen + [""]:
            if z.strip():
                absatz.append(z.strip())
            elif absatz:
                punkte.append(" ".join(absatz))
                absatz = []
    out = []
    for p in punkte:
        p = re.sub(r"\s+", " ", p).strip()
        if len(p) < 15 or _ANREDE.match(p) or _FLOSKEL.match(p):
            continue
        out.append({"beanstandung": p, "korrektur": "", "dokument": "", "stelle": "", "zitat": "", "pruefer": ""})
    return out


def ki_punkte(text: str, dokumente: list[str], kontext: str = "") -> list[dict]:
    aufgabe = ki.prompt(Z_VETO) or VETO_STANDARD
    out = []
    teile = ki.abschnitte(text, ki.abschnitt_groesse(Z_VETO))
    for i, t in enumerate(teile, 1):
        if len(teile) > 1:
            fortschritt.melden(f"Abschnitt {i} von {len(teile)} wird ausgewertet …", i - 1, len(teile))
        p = (f"{kontext}\nDokumente dieses Audits (Dateinamen):\n" + "\n".join(f"- {d}" for d in dokumente)
             + f"\n\nAufgabe: {aufgabe}\n\nRückmeldung:\n<<<\n{t}\n>>>")
        r = ki.frage(ki.system(), p, Z_VETO, SCHEMA) or {}
        for x in r.get("punkte") or []:
            if isinstance(x, dict) and str(x.get("beanstandung") or "").strip():
                out.append({k: str(x.get(k) or "").strip() for k in ("beanstandung", "korrektur", "dokument", "stelle", "zitat", "pruefer")})
    return out


# ------------------------------------------------------------------ Zuordnung

class _Kontext:
    """Dokumente und Felder des Audits für die Zuordnung (einmal je Auswertung gelesen)."""

    def __init__(self, audit_id: str):
        self.audit_id = audit_id
        self.a = audits.get_audit(audit_id)
        self.transfer = self.a.get("art") == "transfer"
        self.doks = []
        self._felder = {}
        if not self.transfer:
            from . import dokfelder
            try:
                self.doks = [{"id": d["id"], "datei": d["datei"]} for d in dokfelder.fuellstaende(audit_id)]
            except Exception:
                self.doks = []

    def felder(self, doc_id: int) -> list[dict]:
        if doc_id not in self._felder:
            from . import dokfelder
            try:
                self._felder[doc_id] = dokfelder.ansicht(self.audit_id, doc_id)["felder"]
            except Exception:
                self._felder[doc_id] = []
        return self._felder[doc_id]

    def transfer_felder(self) -> list[dict]:
        from . import transfer
        if "t" not in self._felder:
            w = transfer.werte(self.a)
            self._felder["t"] = [{"name": k, "label": l, "wert": w.get(k, "")} for k, l, t, s in transfer.FELDER]
        return self._felder["t"]


_CODE = re.compile(r"\b(A\d{2}F\s?\d{3}|A50\d?-?F-?\d{3}|CF\s?\d{2,3}|S\d_F\d{3}|ISMS_F\d{3})", re.I)
_NC_NR = re.compile(r"\b(?:NC|NK|Nichtkonformit(?:ät|aet))\s*(?:Nr\.?\s*)?-?\s*(\d{1,2})\b", re.I)
_UNWICHTIG = {"docx", "audit", "vorlage", "dokument", "formular", "anlage", "teil", "stufe", "management", "rev",
              "deutsch", "englisch", "kopie", "final", "entwurf"}
_SYN = {"bericht": "auditbericht", "plan": "auditplan", "nk": "nichtkonformität", "nc": "nichtkonformität",
        "zertifikat": "zertifikatsbestellung"}


def _wortliste(t: str) -> set[str]:
    w = {x for x in re.findall(r"[a-zäöüß]{4,}", str(t or "").lower()) if x not in _UNWICHTIG}
    return w | {_SYN[x] for x in re.findall(r"[a-zäöüß]+", str(t or "").lower()) if x in _SYN}


def dokument_finden(ctx: _Kontext, hinweis: str, text: str, datei: str = "") -> int | None:
    """Dokument des Audits zu einem Punkt: zuerst der Dateiname der Rückmeldung (kommentierte Auditdoku), dann Kennungen
    (A00F207, CF151 …), NC-Nummer, dann Wörter des Dateinamens im Hinweis bzw. Text."""
    if not ctx.doks:
        return None
    def stamm(n):
        return _knapp(re.sub(r"\s*\(\d+\)$", "", Path(n).stem))
    if datei:
        s = stamm(datei)
        for d in ctx.doks:
            ds = stamm(d["datei"])
            if s and ds and (s == ds or (len(ds) > 8 and ds in s) or (len(s) > 8 and s in ds)):
                return d["id"]
    for quelle in (hinweis, text, datei):
        if not quelle:
            continue
        nc = _NC_NR.search(quelle)
        if nc:
            n = nc.group(1)
            for d in ctx.doks:
                if re.search(rf"(?:NC|NK)\s*{n}(?!\d)", Path(d["datei"]).stem, re.I):
                    return d["id"]
        for c in _CODE.findall(quelle):
            k = _knapp(c)
            treffer = [d for d in ctx.doks if k in _knapp(d["datei"])]
            if treffer:
                return treffer[0]["id"]
    for quelle, mindest in ((hinweis, 1), (text, 1)):
        if not quelle:
            continue
        w = _wortliste(quelle)
        best, bscore = None, 0
        for d in ctx.doks:
            dw = _wortliste(re.sub(_CODE, " ", Path(d["datei"]).stem))
            s = len(w & dw)
            if s > bscore:
                best, bscore = d["id"], s
        if best and bscore >= mindest:
            return best
    return None


def feld_finden(felder: list[dict], zitat: str, text: str) -> str:
    """Feld zur Stelle: Zitat im Feldwert, sonst Feldbezeichnung im Text (längste gewinnt)."""
    zk = _knapp(zitat)
    if len(zk) >= 6:
        for f in felder:
            wk = _knapp(f.get("wert"))
            if len(wk) >= 6 and (zk in wk or (len(wk) >= 10 and wk in zk)):
                return f["name"]
    t = _norm(text)
    # „Feld Ort“, „im Feld „Datum““: genannte Feldbezeichnung, auch wenn sie kurz ist
    for m in re.finditer(r"\bfeld(?:es|er)?\s*[„\"'»]?([^„\"'“”«»,.;:()]{2,40})", t):
        genannt = m.group(1).strip()
        for f in felder:
            lab = _norm(f.get("label")).rstrip(":").strip()
            if lab and (genannt == lab or genannt.startswith(lab + " ")):
                return f["name"]
    # Wert eines Felds wörtlich im Text (z. B. „Musterstadt statt Hamburg“)
    tk = _knapp(text)
    treffer = [f for f in felder if len(_knapp(f.get("wert"))) >= 6 and not re.fullmatch(r"[\d\-.: ]+", str(f.get("wert") or ""))
               and _knapp(f.get("wert")) in tk]
    if treffer:
        return max(treffer, key=lambda f: len(_knapp(f.get("wert"))))["name"]
    best = ""
    blen = 0
    for f in felder:
        lab = _norm(re.sub(r"\s*[–-]\s*(ISO|IEC|ITSi|DIN|BSI).*$", "", str(f.get("label") or "")))
        lab = lab.rstrip(":").strip()
        if len(lab) >= 6 and not lab.startswith("feld ") and re.search(rf"(?<![a-zäöüß]){re.escape(lab)}(?![a-zäöüß])", t) \
                and len(lab) > blen:
            best, blen = f["name"], len(lab)
    if best:
        return best
    # Bezeichnung nur teilweise genannt („Begründung des Antrages“ für „Begründung des Antrages auf Transfer …“):
    # mindestens zwei lange Wörter der Bezeichnung und die Hälfte davon; nur ein eindeutig bester Treffer zählt
    tw = set(re.findall(r"[a-zäöüß]{5,}", t))
    wertung = []
    for f in felder:
        lw = set(re.findall(r"[a-zäöüß]{5,}", _norm(f.get("label"))))
        n = len(lw & tw)
        if lw and n >= 2 and n * 2 >= len(lw):
            wertung.append((n / len(lw), n, f["name"]))
    wertung.sort(reverse=True)
    if wertung and (len(wertung) == 1 or wertung[0][:2] != wertung[1][:2]):
        return wertung[0][2]
    return ""


def ziel_finden(text: str) -> str:
    """Arbeitsblatt, das im Text zuerst genannt wird (das zuerst Genannte ist meist der Gegenstand)."""
    t = str(text or "").lower()
    best, pos = "allgemein", None
    for k, _, rx in ZIELE:
        m = re.search(rx, t)
        if m and (pos is None or m.start() < pos):
            best, pos = k, m.start()
    return best


def zuordnen(ctx: _Kontext, p: dict, datei: str = "") -> dict:
    gesamt = " ".join(str(p.get(k) or "") for k in ("dokument", "stelle", "beanstandung", "korrektur"))
    if ctx.transfer:
        p["doc_id"] = None
        p["feld"] = feld_finden(ctx.transfer_felder(), p.get("zitat", ""), gesamt)
        p["ziel"] = "transfer"
        return p
    did = dokument_finden(ctx, p.get("dokument", ""), gesamt, datei if p.get("herkunft") in ("kommentar", "aenderung") else "")
    p["doc_id"] = did
    p["feld"] = feld_finden(ctx.felder(did), p.get("zitat", ""), " ".join(str(p.get(k) or "") for k in ("stelle", "beanstandung"))) if did else ""
    p["ziel"] = ziel_finden(" ".join(str(p.get(k) or "") for k in ("dokument", "stelle", "beanstandung")))
    return p


# ------------------------------------------------------------------ Auswerten

def _bearbeitet(p: dict) -> bool:
    return p.get("status", "offen") != "offen" or bool(str(p.get("stellungnahme") or "").strip()) or bool(p.get("von_hand"))


def _eigene_namen(a: dict) -> set[str]:
    sd = a.get("stammdaten") or {}
    return {_knapp(sd.get(k)) for k in ("Auditleiter",) if _knapp(sd.get(k))}


def auswerten(audit_id: str, iid: int, ctx: _Kontext | None = None) -> dict:
    """Eine Rückmeldung in Punkte zerlegen und zuordnen. Unbearbeitete Punkte dieser Datei werden ersetzt; was Ben
    schon bearbeitet hat (Status, Stellungnahme, Zuordnung von Hand), bleibt."""
    d = _eintrag(audit_id, iid, K_DATEI)
    p_, name = datei_pfad(audit_id, iid)
    roh = p_.read_bytes()
    ctx = ctx or _Kontext(audit_id)
    fortschritt.melden(f"„{name}“ wird gelesen …")
    try:
        inhalt = datei_lesen(name, roh)
    except audits.Fehler:
        raise
    except Exception as ex:
        raise audits.Fehler(f"„{name}“ konnte nicht gelesen werden: {ex}")
    eigene = _eigene_namen(ctx.a)
    punkte, modus, hinweis = [], "", ""
    if inhalt["anmerkungen"]:
        modus = "kommentare"
        punkte = [x for x in inhalt["anmerkungen"] if not (x.get("pruefer") and _knapp(x["pruefer"]) in eigene)]
    elif inhalt["text"].strip():
        st = ki.status(Z_VETO)
        if st.get("bereit"):
            fortschritt.melden(f"„{name}“ wird mit KI ausgewertet …")
            try:
                doks = [Path(x["datei"]).name for x in ctx.doks] if not ctx.transfer else ["A00F500 Transfer-Checkliste"]
                kontext = f"Organisation: {(ctx.a.get('stammdaten') or {}).get('Organisation', '')}"
                if d.get("muendlich"):
                    kontext += "\n" + MUENDLICH_HINWEIS
                punkte = ki_punkte(inhalt["text"], doks, kontext)
                modus = st.get("anbieter") or "ki"
            except ki.KiFehler as ex:
                hinweis = f"KI nicht erreichbar ({ex}) – Punkte ohne KI aus Aufzählungen/Absätzen."
        if not modus:
            punkte = lokal_punkte(inhalt["text"])
            modus = "lokal"
        von = inhalt.get("absender") or d.get("pruefer") or ""
        for x in punkte:
            if not x.get("pruefer") and von:
                x["pruefer"] = re.sub(r"\s*<[^>]+>", "", von).strip().strip('"')
            x.setdefault("herkunft", "muendlich" if d.get("muendlich") else "text")
    else:
        hinweis = "Kein Text gefunden (z. B. eingescanntes PDF ohne Textebene) – bitte als Text/Word ablegen oder Punkte von Hand anlegen."
        modus = "leer"
    alt = [x for x in _items(audit_id, K_PUNKT) if x.get("datei_id") == iid]
    bleiben = [x for x in alt if _bearbeitet(x)]
    schon = {_knapp(x.get("beanstandung")) + "|" + _knapp(x.get("zitat")) for x in bleiben}
    neu = []
    for i, x in enumerate(punkte, 1):
        x = {k: str(v).strip() if isinstance(v, str) else v for k, v in x.items()}
        key = _knapp(x.get("beanstandung")) + "|" + _knapp(x.get("zitat"))
        if key in schon:
            continue
        schon.add(key)
        zuordnen(ctx, x, name)
        x.update(datei_id=iid, datei=name, runde=d.get("runde") or 1, nr=i, status="offen", stellungnahme="", erstellt=db.now())
        neu.append(x)
    # unbearbeitete Punkte mit gleichem Inhalt behalten ihre Id (Sprünge/Links bleiben gültig)
    frei = {}
    for x in alt:
        if not _bearbeitet(x):
            frei.setdefault(_knapp(x.get("beanstandung")) + "|" + _knapp(x.get("zitat")), []).append(x)
    with db.tx() as con:
        for x in neu:
            kand = frei.get(_knapp(x.get("beanstandung")) + "|" + _knapp(x.get("zitat"))) or []
            if kand:
                y = kand.pop(0)
                if y.get("zuordnung_von_hand"):
                    x.update(doc_id=y.get("doc_id"), ziel=y.get("ziel"), feld=y.get("feld"), zuordnung_von_hand=True)
                con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind=?",
                            (db.j(x), db.now(), y["_id"], audit_id, K_PUNKT))
            else:
                con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (audit_id, K_PUNKT, db.j(x), 0, db.now(), db.now()))
        for rest in frei.values():
            for x in rest:
                con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind=?", (x["_id"], audit_id, K_PUNKT))
        db.log(con, audit_id, "Veto-Prozess", f"„{name}“ ausgewertet: {len(neu)} Punkt(e)")
    d = _eintrag(audit_id, iid, K_DATEI)
    d.update(status="ausgewertet", ausgewertet_am=db.now(), modus=modus, punkte=len(neu) + len(bleiben), hinweis=hinweis)
    eigennotizen._speichern(audit_id, iid, _ohne_id(d))
    return {"datei": name, "punkte": len(neu), "behalten": len(bleiben), "modus": modus, "hinweis": hinweis}


def alle_auswerten(audit_id: str, nur_neue: bool = True) -> dict:
    ds = [x for x in _items(audit_id, K_DATEI) if not nur_neue or x.get("status") != "ausgewertet"]
    ctx = _Kontext(audit_id)
    erg, fehler = [], []
    for i, d in enumerate(ds, 1):
        fortschritt.praefix(f"Rückmeldung {i} von {len(ds)}: ")
        try:
            erg.append(auswerten(audit_id, d["_id"], ctx))
        except audits.Fehler as ex:
            fehler.append(f"{d['name']}: {ex}")
        except Exception as ex:   # eine unlesbare Datei bricht den Lauf nicht ab
            fehler.append(f"{d['name']}: {ex}")
    fortschritt.praefix("")
    return {"dateien": len(ds), "punkte": sum(x["punkte"] for x in erg), "ergebnisse": erg, "fehler": fehler,
            "hinweise": [x["hinweis"] for x in erg if x.get("hinweis")]}


def neu_zuordnen(audit_id: str) -> dict:
    """Zuordnung aller nicht von Hand zugeordneten Punkte neu berechnen (z. B. nachdem Dokumente dazukamen)."""
    ctx = _Kontext(audit_id)
    n = 0
    for p in _items(audit_id, K_PUNKT):
        if p.get("zuordnung_von_hand"):
            continue
        vorher = (p.get("doc_id"), p.get("feld"), p.get("ziel"))
        zuordnen(ctx, p, p.get("datei", ""))
        if (p.get("doc_id"), p.get("feld"), p.get("ziel")) != vorher:
            eigennotizen._speichern(audit_id, p["_id"], _ohne_id(p))
            n += 1
    return {"geaendert": n, **uebersicht(audit_id)}


# ------------------------------------------------------------------ Bearbeiten

def punkt_aendern(audit_id: str, pid: int, body: dict) -> dict:
    p = _eintrag(audit_id, pid, K_PUNKT)
    vorher = dict(p)
    if "status" in body:
        s = str(body.get("status") or "")
        if s not in STATUS:
            raise audits.Fehler("Unbekannter Status.")
        p["status"] = s
        p["status_am"] = db.now()
    if "stellungnahme" in body:
        p["stellungnahme"] = str(body.get("stellungnahme") or "")[:4000]
    if "doc_id" in body or "ziel" in body or "feld" in body:
        if "doc_id" in body:
            did = body.get("doc_id")
            did = int(did) if str(did or "").isdigit() else None
            if did is not None and not db.conn().execute("SELECT 1 FROM documents WHERE id=? AND audit_id=?", (did, audit_id)).fetchone():
                raise audits.Fehler("Dokument nicht gefunden.", 404)
            if did != p.get("doc_id"):
                p["feld"] = ""
            p["doc_id"] = did
        if "ziel" in body:
            z = str(body.get("ziel") or "allgemein")
            if z not in ZIEL_LABEL:
                raise audits.Fehler("Unbekanntes Arbeitsblatt.")
            p["ziel"] = z
        if "feld" in body:
            p["feld"] = str(body.get("feld") or "")[:120]
        p["zuordnung_von_hand"] = True
    for k in ("beanstandung", "korrektur"):
        if k in body:
            p[k] = str(body.get(k) or "")[:4000]
            p["von_hand"] = True
    eigennotizen._speichern(audit_id, pid, _ohne_id(p))
    if "status" in body and p["status"] != vorher.get("status", "offen"):
        from . import veto_lehren   # aus korrigierten Fehlern lernen (Ben, 21.12.2026)
        veto_lehren.nach_status(audit_id, pid, p["status"], vorher)
        p = _eintrag(audit_id, pid, K_PUNKT)
    return _punkt_aus(p, _doknamen(audit_id))


def punkt_neu(audit_id: str, body: dict) -> dict:
    text = str(body.get("beanstandung") or "").strip()
    if not text:
        raise audits.Fehler("Bitte die Beanstandung eintragen.")
    p = {"beanstandung": text[:4000], "korrektur": str(body.get("korrektur") or "")[:4000], "dokument": "", "stelle": "",
         "zitat": "", "pruefer": str(body.get("pruefer") or ""), "herkunft": "hand", "datei_id": None, "datei": "",
         "runde": 0, "status": "offen", "stellungnahme": "", "erstellt": db.now(), "von_hand": True}
    zuordnen(_Kontext(audit_id), p)
    pid = eigennotizen._neu(audit_id, K_PUNKT, p)
    return _punkt_aus(_eintrag(audit_id, pid, K_PUNKT), _doknamen(audit_id))


def punkt_loeschen(audit_id: str, pid: int) -> dict:
    _eintrag(audit_id, pid, K_PUNKT)
    with db.tx() as con:
        con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind=?", (pid, audit_id, K_PUNKT))
    return {"ok": True}


# ------------------------------------------------------------------ Anzeige

def _doknamen(audit_id: str) -> dict:
    return {r["id"]: r["rel_path"] for r in db.conn().execute("SELECT id, rel_path FROM documents WHERE audit_id=?", (audit_id,))}


def _punkt_aus(p: dict, doks: dict) -> dict:
    out = {k: v for k, v in p.items() if not k.startswith("_")}
    out["id"] = p["_id"]
    out["dokument_datei"] = doks.get(p.get("doc_id"), "") if p.get("doc_id") else ""
    out["ziel_label"] = ZIEL_LABEL.get(p.get("ziel") or "allgemein", "Allgemein")
    return out


def punkte(audit_id: str) -> list[dict]:
    doks = _doknamen(audit_id)
    ps = [_punkt_aus(p, doks) for p in _items(audit_id, K_PUNKT)]
    ps.sort(key=lambda x: (x.get("runde") or 0, x.get("datei_id") or 0, x.get("nr") or 0, x["id"]))
    return ps


def uebersicht(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    in_auditordner(audit_id, a)
    ds = []
    for d in _items(audit_id, K_DATEI):
        x = _ohne_id(d)
        x["id"] = d["_id"]
        ds.append(x)
    ds.sort(key=lambda x: (x.get("runde") or 0, x["id"]))
    ps = punkte(audit_id)
    doks = []
    if a.get("art") != "transfer":
        from . import dokfelder
        try:
            doks = [{"id": d["id"], "datei": d["datei"]} for d in dokfelder.fuellstaende(audit_id)]
        except Exception:
            doks = []
    from . import veto_lehren
    return {"dateien": ds, "punkte": ps, "dokumente": doks, "ziele": [[k, l] for k, l in ZIEL_LABEL.items()],
            "lehren": veto_lehren.alle(), "ki_lehre": ki.status(veto_lehren.Z_LEHRE),
            "ki": ki.status(Z_VETO), "ordner": ORDNER, "transfer": a.get("art") == "transfer",
            "offen": sum(1 for p in ps if p.get("status", "offen") == "offen")}


def zaehler(audit_id: str) -> dict:
    """Offene Punkte je Dokument und je Arbeitsblatt (für Reiter-Abzeichen und Hinweise)."""
    dok, ziel, n = {}, {}, 0
    for p in _items(audit_id, K_PUNKT):
        if p.get("status", "offen") != "offen":
            continue
        n += 1
        if p.get("doc_id"):
            dok[str(p["doc_id"])] = dok.get(str(p["doc_id"]), 0) + 1
        z = p.get("ziel") or "allgemein"
        ziel[z] = ziel.get(z, 0) + 1
    return {"offen": n, "dok": dok, "ziel": ziel}


def fuer_dokument(audit_id: str, doc_id: int, felder: list[dict]) -> list[dict]:
    """Offene Punkte eines Dokuments; Felder bekommen „veto“ (Liste von {id, text}) für die rote Markierung."""
    doks = _doknamen(audit_id)
    out = [_punkt_aus(p, doks) for p in _items(audit_id, K_PUNKT)
           if p.get("doc_id") == doc_id and p.get("status", "offen") == "offen"]
    namen = {f["name"]: f for f in felder}
    for p in out:
        f = namen.get(p.get("feld") or "")
        if f is not None:
            f.setdefault("veto", []).append({"id": p["id"], "text": p.get("beanstandung", "")})
    out.sort(key=lambda x: (x.get("runde") or 0, x.get("nr") or 0, x["id"]))
    return out


def fuer_ziel(audit_id: str, ziel: str) -> list[dict]:
    doks = _doknamen(audit_id)
    return [_punkt_aus(p, doks) for p in _items(audit_id, K_PUNKT)
            if (p.get("ziel") or "allgemein") == ziel and p.get("status", "offen") == "offen"]


def antwortliste(audit_id: str) -> str:
    """Text zum Zurückschicken an den Veto-Prüfer: je Punkt Status und Stellungnahme."""
    a = audits.get_audit(audit_id)
    zeilen = [f"Veto-Rückmeldungen – {(a.get('stammdaten') or {}).get('Organisation', '')}", ""]
    st = {"offen": "offen", "korrigiert": "korrigiert", "abgelehnt": "nicht geändert"}
    for i, p in enumerate(punkte(audit_id), 1):
        ort = Path(p["dokument_datei"]).stem if p.get("dokument_datei") else p.get("ziel_label", "")
        zeilen.append(f"{i}. {p.get('beanstandung', '')}" + (f" ({ort})" if ort else ""))
        zeilen.append(f"   → {st.get(p.get('status', 'offen'), p.get('status'))}"
                      + (f": {p['stellungnahme']}" if str(p.get("stellungnahme") or "").strip() else ""))
    return "\n".join(zeilen)
