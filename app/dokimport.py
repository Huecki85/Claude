"""Bestehende Auditdokumente einlesen (Ben, 17.12.2026) – gemeinsamer Importdienst für TNC und DQS.

Ablauf: Dateien ablegen → je Datei Format prüfen und lesen (app/imp_lesen.py) → Dokumentfamilie/Profil erkennen
(app/imp_klassifikation.py) → fachliche Werte mit Fundstelle auslesen (vorhandene Leser: extract, quellen_tuevnord,
dqs_bestellung, dqs_jat, dqs_plan, dqs_zeitplan, uebernahme; Excel-Pläne: app/imp_excelplan.py) → Auditbezug prüfen
(Kunde, Profil, Jahr) → Vorschau: neue/identische Felder, Konflikte (je Fachfeld genau einmal), Planung → „Eindeutige
Daten übernehmen“ schreibt nur Unstrittiges; alles Strittige bleibt als Klärungsbedarf (rechte Seitenleiste).

Grundsätze: nie still überschreiben, leere Quellen löschen nichts, Platzhalter/Beispielwerte/Standardwerte leerer
Formulare erzeugen keine Stammdaten, jede übernommene Information hat eine Fundstelle, keine externen Dienste (KI wird
hier nicht verwendet), keine Klartextkopien in technischen Logs (db.log enthält nur Feldnamen und Anzahlen).

Gespeichert wird je Import ein Eintrag items.kind = „dokimport“ (Import-ID, Dateien mit SHA-256, Ergebnis, Entscheidungen,
Protokoll). Die Quelldateien liegen unverändert als Arbeitskopie unter Datenordner/eigene/<aid>/import/ (für die Vorschau
mit markierter Fundstelle); der Auditordner bleibt unberührt (DQS-Bestellung/JAT wie bisher über dqs_bestellung.speichern).
"""
from __future__ import annotations

import base64
import hashlib
import re
import uuid
from pathlib import Path

from . import audits, config, db, imp_excelplan, imp_klassifikation as kl, imp_lesen, planung, wordsync

KIND = "dokimport"
MAX_DATEI = 60 * 1024 * 1024
PLATZHALTER = re.compile(
    r"^\s*(-+|–|—|_+|\.{2,}|…|x{2,}|leer|empty|n\.?\s?a\.?|tbd|\?+|\[.*\]|<.*>|\{\{.*\}\}|"
    r"klicken oder tippen sie hier.*|click or tap here.*|bitte (auswählen|eintragen|angeben).*|wählen sie ein element.*|"
    r"choose an item.*|z\.\s?b\..*|e\.\s?g\..*|beispieltext|beispielwert|mustertext|musterwert|text eingeben.*)\s*$", re.I)
PLANFAMILIEN = {"tnc_auditplan_s1", "tnc_auditplan_s2", "dqs_plan", "dqs_zeitplan", "excel_plan_klassisch",
                "excel_plan_optimiert", "word_auditplan"}
ART_TEXT = {"zielkonflikt": "Zielkonflikt", "unklare_zuordnung": "Unklare Zuordnung", "inkonsistenz": "Inkonsistenz",
            "fehlende_angabe": "Fehlende Angabe", "technisch": "Technisches Leseproblem", "hinweis": "Hinweis"}


class Fehler(audits.Fehler):
    pass


# ------------------------------------------------------------------ Ablage der Arbeitskopien

def _ordner(audit_id: str) -> Path:
    if not re.fullmatch(r"\w+", audit_id):
        raise Fehler("Ungültige Audit-ID.")
    p = config.data_dir() / "eigene" / audit_id / "import"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _kopie(audit_id: str, sha: str, name: str, roh: bytes) -> str:
    ziel = _ordner(audit_id) / f"{sha[:20]}{Path(name).suffix.lower()[:8]}"
    if not ziel.exists():
        with open(ziel, "xb") as f:   # nie überschreiben
            f.write(roh)
    return ziel.name


def quelldatei(audit_id: str, sha: str) -> tuple[Path, str]:
    for lauf in laeufe(audit_id):
        for d in lauf.get("dateien", []):
            if d["sha"] == sha:
                p = _ordner(audit_id) / d["kopie"]
                if p.exists():
                    return p, d["name"]
    raise Fehler("Quelldatei nicht gefunden.", 404)


# ------------------------------------------------------------------ Läufe

def laeufe(audit_id: str) -> list[dict]:
    return planung._items(audit_id, KIND)


def _lauf(audit_id: str, lid: str) -> dict:
    for l_ in laeufe(audit_id):
        if l_.get("id") == lid:
            return l_
    raise Fehler("Import nicht gefunden.", 404)


def _speichern(audit_id: str, lauf: dict) -> None:
    daten = {k: v for k, v in lauf.items() if k != "_id"}
    with db.tx() as con:
        if lauf.get("_id"):
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind=?",
                        (db.j(daten), db.now(), lauf["_id"], audit_id, KIND))
        else:
            pos = con.execute("SELECT COALESCE(MAX(position),0)+1 FROM items WHERE audit_id=? AND kind=?", (audit_id, KIND)).fetchone()[0]
            lauf["_id"] = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                                      (audit_id, KIND, db.j(daten), pos, db.now(), db.now())).lastrowid


def offener_lauf(audit_id: str) -> dict | None:
    offen = [l_ for l_ in laeufe(audit_id) if l_.get("status") in ("entwurf", "abgebrochen")]
    return offen[-1] if offen else None


# ------------------------------------------------------------------ Analyse

def analysieren(audit_id: str, dateien: list[dict]) -> dict:
    """Dateien lesen und dem offenen Import hinzufügen (nachträgliche Ergänzung möglich). Ändert keine Stammdaten."""
    from . import fortschritt
    a = audits.get_audit(audit_id)
    lauf = offener_lauf(audit_id) or {"id": uuid.uuid4().hex[:12], "status": "entwurf", "erstellt": db.now(), "dateien": [],
                                      "entscheidungen": {}, "entwurf": {}, "protokoll": []}
    frueher = {d["sha"]: l_ for l_ in laeufe(audit_id) if l_.get("id") != lauf["id"] and l_.get("status") == "uebernommen"
               for d in l_.get("dateien", [])}
    for i, f in enumerate(dateien):
        name = Path(str(f.get("name") or "Datei")).name
        fortschritt.melden(f"{name} wird gelesen …", i, len(dateien))
        try:
            roh = base64.b64decode(f.get("daten") or "")
        except Exception:
            lauf["dateien"].append(_datei_fehler(name, "", imp_lesen.LeseFehler("Übertragung fehlerhaft.", "Datei erneut ablegen.")))
            continue
        sha = hashlib.sha256(roh).hexdigest()
        if any(d["sha"] == sha for d in lauf["dateien"]):
            continue   # dieselbe Datei im selben Import: keine Dublette
        if len(roh) > MAX_DATEI:
            lauf["dateien"].append(_datei_fehler(name, sha, imp_lesen.LeseFehler("Datei ist größer als 60 MB.", "Datei verkleinern oder aufteilen.")))
            continue
        kopie = _kopie(audit_id, sha, name, roh)
        d = _datei_analysieren(audit_id, a, name, roh, sha)
        d["kopie"] = kopie
        if sha in frueher:
            d["frueher"] = {"lauf": frueher[sha]["id"], "am": frueher[sha].get("uebernommen_am") or frueher[sha].get("erstellt")}
            d["probleme"].append("Diese Datei wurde bereits übernommen (Import vom "
                                 f"{_de(d['frueher']['am'])}) – identische Angaben erzeugen keine Dubletten.")
        lauf["dateien"].append(d)
    fortschritt.melden("Zuordnung wird geprüft …", len(dateien), len(dateien))
    _auswerten(audit_id, lauf)
    _speichern(audit_id, lauf)
    with db.tx() as con:
        db.log(con, audit_id, "Auditdokumente eingelesen (Vorschau)", f"Import {lauf['id']}: {len(dateien)} Datei(en)")
    return ansicht(audit_id)


def _de(iso: str) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(iso or ""))
    return f"{m.group(3)}.{m.group(2)}.{m.group(1)}" if m else str(iso or "")


def _datei_fehler(name: str, sha: str, e: imp_lesen.LeseFehler) -> dict:
    return {"name": name, "sha": sha, "format": "", "status": "fehler", "familie": "unbekannt", "familie_name": "–",
            "profil": "", "werte": [], "probleme": [e.ursache], "naechster_schritt": e.naechster_schritt, "kopie": ""}


def _datei_analysieren(audit_id: str, a: dict, name: str, roh: bytes, sha: str, familie_manuell: str = "") -> dict:
    fmt, _ = imp_lesen.dateityp(name, roh)
    d = {"name": name, "sha": sha, "format": fmt, "groesse": len(roh), "status": "gelesen", "probleme": [],
         "unterstuetzung": imp_lesen.UNTERSTUETZUNG.get(fmt, ("", ""))[1], "werte": [], "plan": None}
    try:
        dok = imp_lesen.lesen(name, roh)
    except imp_lesen.LeseFehler as e:
        x = _datei_fehler(name, sha, e)
        x["format"] = fmt
        x["unterstuetzung"] = d["unterstuetzung"]
        return x
    except Exception as e:   # unerwartet: Ursache zeigen, Rest weiterverarbeiten
        x = _datei_fehler(name, sha, imp_lesen.LeseFehler(f"Datei konnte nicht gelesen werden ({e.__class__.__name__}).",
                                                           "Datei in der Originalanwendung öffnen, neu speichern und erneut ablegen."))
        x["format"] = fmt
        return x
    d["weg"] = dok.get("weg")
    d["probleme"] += dok.get("hinweise", [])
    lese = dok["roh_lesbar"]
    lf = dok.get("lese_format") or fmt
    text = dok["text"]
    if not text.strip() and lf not in ("xlsx", "xlsm"):
        d["status"] = "leer"
        d["probleme"].append("Kein lesbarer Inhalt gefunden.")
    # --- Familie: gezielte Erkennung vor allgemeinen Merkmalen
    fam, begr, sicher = _familie_gezielt(name, lese, lf, dok)
    if not fam:
        k = kl.klassifizieren(dok, name)
        fam, begr, sicher = k["familie"], k["begruendung"], k["sicher"]
    if familie_manuell:
        fam, begr, sicher = familie_manuell, "von dir zugeordnet", True
    fname, profil, kat = kl.name_von(fam)
    d.update(familie=fam, familie_name=fname, profil=profil, kategorie=kat, erkennung=begr, sicher=sicher,
             version=kl.version(text), aussteller=kl.aussteller(text, profil), stand=kl.stand(text))
    if not sicher and fam != "unbekannt":
        d["probleme"].append(f"Dokumenttyp unsicher ({begr}).")
    # --- Werte
    sd = a["stammdaten"]
    if fam in PLANFAMILIEN:
        d["werte"] = []   # Ben (15.12.2026): ein Auditplan liefert nur Sessions, nie Stammdaten
        d["plan"] = _plan_lesen(audit_id, a, fam, name, lese, sha)
        # Ben (17.12.2026): Auditzeitraum = erster bis letzter Tag des Auditplans (Stufe 1 getrennt)
        d["werte"] = _plan_zeitraum(d["plan"].pop("daten", []), name)
    else:
        d["werte"] = _werte(audit_id, fam, name, lese, lf, dok)
        if fam in ("dqs_bestellung", "dqs_jat"):
            d["dqs_datensatz"] = True
        if fam == "tnc_kalkulation":
            d["kalk_datensatz"] = True
    d["werte"], verworfen = _platzhalter_filtern(d["werte"])
    if verworfen:
        d["verworfen"] = verworfen
    # Ben (17.12.2026): Stammdaten kommen bei TNC ausschließlich aus Beauftragung, Kalkulation und Kundeninfo. Bei allen
    # anderen Dokumenten sind die erzeugten Dokumente im Auditordner maßgeblich: ihr Kopf kommt aus den Vorlagen, der
    # Inhalt des hochgeladenen Dokuments geht in das passende Auditdokument (Konflikte entscheidet Ben).
    from . import imp_inhalt
    if audits.stelle_von(a) != "DQS" and fam not in imp_inhalt.STAMMQUELLEN and fam not in PLANFAMILIEN:
        if d["werte"]:
            d["kopf_ignoriert"] = len(d["werte"])
            d["kopf_werte"] = d["werte"]   # nur für den Auditbezug (Kunde, Zeitraum), nicht für die Stammdaten
            d["werte"] = []
        if a.get("phase") == "angelegt":
            try:
                d["inhalt"] = imp_inhalt.inhalt_lesen(audit_id, fname, name, lese, lf, text)
            except Exception as e:   # Import nicht blockieren
                import sys
                import traceback
                traceback.print_exc(file=sys.stderr)
                d["inhalt"] = {"felder": [], "hinweis": f"Inhalt konnte nicht gelesen werden ({e.__class__.__name__}: {e})."}
    if not d["werte"] and not d.get("plan") and d["status"] == "gelesen" and fam not in PLANFAMILIEN \
            and not any(ih.get("felder") for ih in imp_inhalt.ziele(d.get("inhalt") or {})) and not d.get("kopf_ignoriert"):
        d["status"] = "ohne_werte"
        if verworfen:
            d["probleme"].append(f"Nur Platzhalter oder Standardwerte gefunden ({verworfen} Stück) – vermutlich leere Vorlage; nichts übernommen.")
            d["leere_vorlage"] = True
    # --- Auditbezug
    d["auditbezug"] = _auditbezug(a, d, text)
    return d


def _familie_gezielt(name: str, roh: bytes, fmt: str, dok: dict):
    from . import dqs_bestellung, dqs_jat, dqs_plan, dqs_zeitplan, quellen_tuevnord, uebernahme
    text = dok["text"]
    try:
        if fmt == "pdf":
            if dqs_bestellung.ist_bestellung(text):
                return "dqs_bestellung", "Inhalt: „Bestellung …DQS“ bzw. „Auftrag zur Begutachtung“", True
            if dqs_jat.ist_jat(text):
                return "dqs_jat", "Inhalt: „Justification of audit time“", True
            if dqs_plan.ist_dqs_plan(roh):
                return "dqs_plan", "Inhalt: DQS-Auditplan", True
            if quellen_tuevnord.ist_beauftragung(text):
                return "tnc_beauftragung", "Inhalt: „Beauftragung“ mit Auftrags-Nr.", True
            if uebernahme._plan_pdf(roh):
                return _planfamilie(text), "Inhalt: Plan-Tabelle „Nr./Uhrzeit“", True
        elif fmt in ("docx", "docm"):
            if quellen_tuevnord.ist_kundeninfo([t for tab in dok["tabellen"] for t in tab["zeilen"]]):
                return "tnc_kundeninfo", "Inhalt: „Branchenschlüssel (EA)“", True
            if uebernahme.ist_auditplan("x.docx", roh):
                return _planfamilie(text), "Inhalt: Plan-Tabelle „Audittag / Nr. / Uhrzeit“", True
        elif fmt in ("xlsx", "xlsm"):
            from . import tnc_kalkulation
            if tnc_kalkulation.ist_kalkulation(roh):
                return "tnc_kalkulation", "Blätter „Main data“, „Aggregation“, „Site Core Process List“ (ACE-Tool)", True
            if dqs_zeitplan.ist_zeitplan(name, roh):
                return "dqs_zeitplan", "Blatt „Auditzeitplan“ (DQS Audit-Manager)", True
            art = imp_excelplan.erkennen(roh)
            if art:
                return f"excel_plan_{art}", ("Blätter „Auditplan“ + „Control-Mapping“" if art == "optimiert"
                                             else "Blatt „Auditplan“ mit Datum/Beginn/Prozess"), True
    except Exception as e:
        dok["hinweise"].append(f"Gezielte Erkennung fehlgeschlagen ({e.__class__.__name__}).")
    return None, "", False


def _planfamilie(text: str) -> str:
    if re.search(r"A00F201|Stufe 1", text[:4000]):
        return "tnc_auditplan_s1"
    if re.search(r"A00F206", text[:4000]):
        return "tnc_auditplan_s2"
    return "word_auditplan"


def _werte(audit_id: str, fam: str, name: str, roh: bytes, fmt: str, dok: dict) -> list[dict]:
    from . import dqs_bestellung, dqs_jat, extract
    fdefs = config.field_defs()
    c = []
    if fam == "dqs_bestellung":
        r = dqs_bestellung.als_kandidaten(Path(name).stem + ".pdf", roh)
        if r:
            c = r[0]
    elif fam == "dqs_jat":
        r = dqs_jat.als_kandidaten(Path(name).stem + ".pdf", roh)
        if r:
            c = r[0]
    elif fam == "tnc_kalkulation":
        # Ben (17.12.2026): eigener Leser statt allgemeiner Tabellenauswertung (sonst Überschriften als Werte)
        from . import tnc_kalkulation
        c = tnc_kalkulation.kandidaten(tnc_kalkulation.lesen(roh), audits.get_audit(audit_id)["stammdaten"], name)
    else:
        if dok["seiten"] and any(s.get("ocr") for s in dok["seiten"]):
            # Scan/Bild: erkannter Text zeilenweise (Fundstelle = Seite/Zeile)
            txt = "\n".join(x["text"] for x in dok["abschnitte"])
            c, _ = extract.extract(Path(name).stem + ".txt", txt.encode("utf-8"), fdefs)
            orte = [x["ort"] for x in dok["abschnitte"]]
            for k in c:
                m = re.match(r"Zeile (\d+)", k.get("fundstelle") or "")
                if m and int(m.group(1)) - 1 < len(orte):
                    k["fundstelle"] = orte[int(m.group(1)) - 1]
                k["genauigkeit"] = "ocr"
        elif fmt == "csv":
            txt = "\n".join(f"{z[0]}: {next((x for x in z[1:] if str(x).strip()), '')}" for t in dok["tabellen"] for z in t["zeilen"] if len(z) > 1)
            c, _ = extract.extract(Path(name).stem + ".txt", txt.encode("utf-8"), fdefs)
        elif fmt in ("docx", "docm", "xlsx", "xlsm", "pdf", "txt"):
            ext = {"docm": ".docx"}.get(fmt, "." + fmt)
            c, _ = extract.extract(Path(name).stem + ext, roh, fdefs)
        elif fmt == "ods":
            txt = "\n".join(x["text"].replace(" | ", ": ", 1) for x in dok["abschnitte"])
            c, _ = extract.extract(Path(name).stem + ".txt", txt.encode("utf-8"), fdefs)
    for k in c:
        k["datei"] = name
    c = audits.standards_zuordnen(audit_id, c)
    return [{"feld": k["feld"], "wert": k["wert"], "datei": name, "fundstelle": k.get("fundstelle", ""),
             "genauigkeit": k.get("genauigkeit", "exakt")} for k in c if k.get("feld") in audits.fields()]


# Ben (17.12.2026): In Kalkulationen (A00F100) wurden Spaltenüberschriften als Werte übernommen
# (Standard 1 = „Norm“, Standort = „Strasse“). Ein Wert, der selbst eine Feldbezeichnung ist, ist keine Angabe.
KOPFWOERTER = {"norm", "normen", "strasse", "straße", "standort", "standorte", "name", "wert", "werte", "datum", "ort", "plz",
               "plz/ort", "firma", "anschrift", "adresse", "bezeichnung", "feld", "angabe", "angaben", "beschreibung", "land",
               "regelwerk", "standard", "auditart", "telefon", "e-mail", "email", "ansprechpartner", "mitarbeiter", "anzahl",
               "funktion", "stunden", "tage", "zeit", "von", "bis", "nr", "nr.", "nummer", "hausnummer",
               "geltungsbereich", "scope", "dauer", "revision", "änderung", "aenderung", "version", "ausgabe", "bemerkung",
               "bemerkungen", "kommentar", "status", "typ", "art", "summe", "gesamt", "land/region", "staat", "sprache"}


def _kopfwoerter() -> set:
    out = set(KOPFWOERTER)
    for k, f in audits.fields().items():
        for x in [k, f.get("label")] + list(f.get("synonyme") or []):
            if x:
                out.add(_kopf_norm(x))
    return out


def _kopf_norm(x) -> str:
    return re.sub(r"\s+", " ", str(x)).strip().strip(":*").strip().lower()


def ist_ueberschrift(wert, kopf: set | None = None) -> bool:
    """Wert ist nur eine Überschrift/Feldbezeichnung (z. B. „Norm“, „Strasse“), keine echte Angabe."""
    if not isinstance(wert, str):
        return False
    return _kopf_norm(wert) in (kopf if kopf is not None else _kopfwoerter())


def _platzhalter_filtern(werte: list[dict]) -> tuple[list[dict], int]:
    """Platzhalter, Ausfüllhinweise, unmarkierte Auswahl („---“), leere Werte und Standardwerte eines Formulars
    (Vorbelegung wie Land „Deutschland“, Sprache „Deutsch“) sind keine Bestätigung realer Stammdaten."""
    fmap = audits.fields()
    kopf = _kopfwoerter()
    out, weg = [], 0
    for w in werte:
        f = fmap.get(w["feld"], {})
        v = w["wert"]
        if isinstance(v, bool) or v in (None, ""):
            weg += 1
            continue
        s = str(v).strip()
        if PLATZHALTER.match(s) or s in (f.get("leerwerte") or []) or (f.get("vorbelegung") and s == str(f["vorbelegung"])) \
                or (f.get("typ") == "auswahl" and (f.get("optionen") or [None])[0] == s and s in ("---", "")) \
                or (ist_ueberschrift(s, kopf) and s not in (f.get("optionen") or [])) \
                or (f.get("typ") == "datum" and not wordsync.parse_date(s)):   # z. B. „Dauer Stuf“ als „Audit bis“
            weg += 1
            continue
        out.append(w)
    return out, weg


def _auditbezug(a: dict, d: dict, text: str) -> dict:
    """Passt das Dokument zu diesem Audit (Kunde, Zertifizierungsstelle, Jahr)?"""
    sd = a["stammdaten"]
    org_audit = str(sd.get("Organisation") or "").strip()
    kw = d["werte"] + (d.get("kopf_werte") or [])
    org_dok = next((w["wert"] for w in kw if w["feld"] == "Organisation"), "")
    erg = {"kunde": org_dok, "passt": True, "gruende": []}
    if org_audit and org_dok:
        g = kl.org_gleich(org_audit, org_dok)
        if g is False and not kl.org_im_text(org_audit, text):
            erg.update(passt=False)
            erg["gruende"].append(f"anderer Kunde („{org_dok}“ statt „{org_audit}“)")
    elif org_audit and not org_dok and text and d.get("familie") not in ("unbekannt",):
        erg["kunde"] = org_audit if kl.org_im_text(org_audit, text) else ""
    stelle = audits.stelle_von(a)
    if d.get("profil") in ("TNC", "DQS") and d["profil"] != stelle:
        erg["profil_abweichung"] = True
        erg["gruende"].append(f"{d['profil']}-Dokument in einem {stelle}-Audit")
    von = wordsync.parse_date(str(sd.get("Von") or ""))
    dok_von = next((wordsync.parse_date(str(w["wert"])) for w in kw if w["feld"] == "Von"), None)
    if von and dok_von and abs(von.year - dok_von.year) >= 1 and (von - dok_von).days > 200:
        erg["historisch"] = True
        erg["gruende"].append(f"früheres Audit ({dok_von:%d.%m.%Y})")
    erg["jahr"] = dok_von.year if dok_von else None
    return erg


# ------------------------------------------------------------------ Pläne

def _plan_lesen(audit_id: str, a: dict, fam: str, name: str, roh: bytes, sha: str) -> dict:
    sd = a["stammdaten"]
    if fam.startswith("excel_plan"):
        p = imp_excelplan.lesen(roh, name)
        team_app = [(n, k) for n, k in audits.auditoren(sd)]
        probleme = imp_excelplan.pruefen(p, sd, team_app) if p.get("art") else p.get("probleme", [])
        soll = imp_excelplan.sollwerte(p, sd) if p.get("art") else []
        return {"art": "excel", "variante": p.get("art"), "sessions": len(p.get("sessions") or []),
                "mappings": len(p.get("mappings") or []), "ohne_datum": p.get("ohne_datum") or [],
                "vorlage_leer": p.get("vorlage_leer"), "probleme": probleme + p.get("probleme", []), "soll": soll,
                "summen": imp_excelplan.summen(p) if p.get("art") else {}, "team": p.get("team") or [],
                "kopf": p.get("kopf"), "tage": _tage_vorschau(p, sd),
                "daten": [(_iso_tag(x["datum"]), imp_excelplan.stufe1(x, sd)) for x in (p.get("sessions") or []) if x.get("datum")]}
    from . import uebernahme
    try:
        if fam == "dqs_zeitplan":
            from . import dqs_zeitplan
            zp = dqs_zeitplan.lesen(roh)
            return {"art": "dqs_zeitplan", "sessions": len(zp["zeilen"]), "vorlage_leer": not zp["zeilen"], "probleme": [],
                    "daten": [(_iso_tag(z.get("datum")), False) for z in zp["zeilen"] if z.get("datum")]}
        if fam == "dqs_plan":
            from . import dqs_plan
            pl = dqs_plan.lesen(roh, name)
            return {"art": "dqs_plan", "sessions": sum(len(t.get("zeilen") or []) for t in pl["tage"]), "tage_n": len(pl["tage"]),
                    "stufe1": pl.get("stufe1"), "probleme": [],
                    "daten": [(_iso_tag(t.get("datum")), bool(pl.get("stufe1"))) for t in pl["tage"] if t.get("zeilen")]}
        tage = uebernahme.plan_lesen(name if Path(name).suffix.lower() in (".docx", ".pdf") else name + ".pdf", roh)
        st1 = fam == "tnc_auditplan_s1"
        return {"art": "word", "sessions": sum(len(t["zeilen"]) for t in tage), "tage_n": len(tage), "probleme": [],
                "daten": [(_iso_tag(t.get("datum")), bool(t.get("stufe1", st1))) for t in tage if t.get("zeilen")]}
    except Exception as e:
        return {"art": "fehler", "sessions": 0, "probleme": [{"art": "technisch", "text": f"Plan nicht lesbar: {e}", "blockierend": True}]}


def _plan_zeitraum(daten: list, name: str) -> list[dict]:
    """[(iso, stufe1)] → Kandidaten Von/Bis bzw. Stufe1Von/Stufe1Bis (erster/letzter Tag des Plans)."""
    out = []
    for st1, (fv, fb) in ((False, ("Von", "Bis")), (True, ("Stufe1Von", "Stufe1Bis"))):
        tage = sorted({x for x, s in daten if x and bool(s) == st1})
        if tage:
            wo = "Auditplan Stufe 1" if st1 else "Auditplan"
            out.append({"feld": fv, "wert": tage[0], "datei": name, "fundstelle": f"{wo}: erster Audittag", "genauigkeit": "exakt"})
            out.append({"feld": fb, "wert": tage[-1], "datei": name, "fundstelle": f"{wo}: letzter Audittag", "genauigkeit": "exakt"})
    return out


def _iso_tag(x) -> str:
    if not x:
        return ""
    if hasattr(x, "isoformat"):
        return x.isoformat()[:10]
    d = wordsync.parse_date(str(x))
    return d.isoformat() if d else ""


def _tage_vorschau(p: dict, sd: dict) -> list[dict]:
    if not p.get("art"):
        return []
    tage: dict = {}
    for s in p["sessions"]:
        st1 = imp_excelplan.stufe1(s, sd)
        t = tage.setdefault((st1, s["datum"] or ""), {"datum": s["datum"] or "", "stufe1": st1, "sessions": []})
        t["sessions"].append({"zeile": s["zeile"], "id": s.get("session_id") or s.get("nr"), "beginn": s["beginn"], "ende": s["ende"],
                              "dauer": s["dauer"], "prozess": s["prozess"] or s["schwerpunkt"], "auditoren": s["auditoren"],
                              "standort": s["standort"], "remote_anteil": s.get("remote_anteil"), "anrechenbar": s["anrechenbar"],
                              "pruefobjekte": sum(1 for x in p["mappings"] if s.get("session_id") and x["session_id"] == s["session_id"])})
    return sorted(tage.values(), key=lambda t: (not t["stufe1"], t["datum"] or "9999"))


# ------------------------------------------------------------------ Auswertung: Felder, Klärungen, Übersicht

def _vergleich(f: dict, wert) -> str:
    """Vergleichsschlüssel nach vorsichtiger Normalisierung; die Originalschreibweise bleibt erhalten.
    Telefonnummern: nur Ziffern (+49 → 0); sonst wordsync.canonical (Leerzeichen, Datum, Zahl)."""
    if re.search(r"(?i)telefon|fax|mobil", f.get("key", "") + f.get("label", "")):
        z = re.sub(r"\D", "", re.sub(r"^\s*\+49\s*(\(0\))?", "0", str(wert or "")))
        return z or wordsync.canonical(f, wert)
    return wordsync.canonical(f, wert)


def _kid(*teile) -> str:
    return hashlib.sha1("|".join(str(t) for t in teile).encode()).hexdigest()[:12]


def _aktiv(d: dict, entsch: dict) -> bool:
    """Datei zählt für die Übernahme (gelesen, passt zum Audit oder Zweck ausdrücklich gewählt, nicht ausgeschlossen)."""
    if d.get("status") in ("fehler",) or d.get("ausgeschlossen"):
        return False
    ab = d.get("auditbezug") or {}
    if not ab.get("passt", True) and not d.get("zuordnung_bestaetigt"):
        return False
    if (ab.get("profil_abweichung") or ab.get("historisch")) and not d.get("zweck"):
        return False
    if d.get("zweck") == "vorjahr":
        return False   # Vorjahresunterlagen: Historie, kein Ergebnis des aktuellen Audits
    return True


# Ben (17.12.2026): „Nimm die ZE aus der Beauftragung.“ Feld → maßgebliche Dokumentfamilie.
VORRANG = {"ZE": "tnc_beauftragung"}
VORRANG_TEXT = {"tnc_beauftragung": "Beauftragung"}


def _vorrang_schreiben(audit_id: str, werte: dict) -> list[str]:
    """Werte des maßgeblichen Dokuments setzen, auch wenn schon ein anderer Wert drinsteht (mit Herkunft und Vorwert)."""
    if not werte:
        return []
    out = []
    with audits.audit_lock(audit_id):
        with db.tx() as con:
            r = con.execute("SELECT stammdaten, quellen FROM audits WHERE id=?", (audit_id,)).fetchone()
            sd, qu = db.pj(r["stammdaten"], {}), db.pj(r["quellen"], {})
            for f, (w, datei, wo) in werte.items():
                alt = str(sd.get(f) or "")
                if alt == str(w):
                    continue
                sd[f] = w
                alt_q = qu.get(f) or {}
                qu[f] = {"wert": w, "datei": datei, "fundstelle": wo, "konflikt": False, "bestaetigt": True,
                         "alternativen": alt_q.get("alternativen") or [],
                         "korrigiert": {"vorher": alt, "zeit": db.now(), "grund": "maßgebliches Dokument"}}
                out.append(f)
            if out:
                con.execute("UPDATE audits SET stammdaten=?, quellen=?, updated_at=? WHERE id=?",
                            (db.j(sd), db.j(qu), db.now(), audit_id))
    return out


def _auswerten(audit_id: str, lauf: dict) -> None:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    fmap = audits.fields()
    entsch = lauf.setdefault("entscheidungen", {})
    aktive = [d for d in lauf["dateien"] if _aktiv(d, entsch)]
    # Organisation eines neuen Audits: Mehrheit der Dokumente; Minderheiten als fremder Kunde zurückstellen
    if not str(sd.get("Organisation") or "").strip():
        orgs: dict = {}
        for d in aktive:
            o = (d.get("auditbezug") or {}).get("kunde") or next((w["wert"] for w in d["werte"] if w["feld"] == "Organisation"), "")
            if o:
                orgs.setdefault(kl.org_schluessel(o), []).append(d)
        if len(orgs) > 1:
            haupt = max(orgs.values(), key=len)
            for gruppe in orgs.values():
                if gruppe is haupt:
                    continue
                for d in gruppe:
                    if not d.get("zuordnung_bestaetigt"):
                        d["auditbezug"].update(passt=False, gruende=[f"anderer Kunde als die übrigen Dokumente („{d['auditbezug'].get('kunde')}“)"])
            aktive = [d for d in lauf["dateien"] if _aktiv(d, entsch)]
    felder: dict = {}
    familie_von = {d["name"]: d.get("familie", "") for d in aktive}
    for d in aktive:
        for w in d["werte"]:
            felder.setdefault(w["feld"], []).append(w)
    zeilen, klaerungen = [], []
    for key, ws in felder.items():
        f = fmap.get(key)
        if not f:
            continue
        # Ben (17.12.2026): Für manche Felder ist ein Dokument maßgeblich (ZE → Beauftragung). Liefert es einen Wert,
        # zählen die übrigen Quellen nicht, und der Wert ersetzt einen abweichenden vorhandenen Wert ohne Klärung.
        vorrang = VORRANG.get(key)
        if vorrang and any(familie_von.get(w["datei"]) == vorrang for w in ws):
            ws = [w for w in ws if familie_von.get(w["datei"]) == vorrang]
        else:
            vorrang = None
        gruppen: dict = {}
        for w in ws:
            g = gruppen.setdefault(_vergleich(f, w["wert"]), {"wert": w["wert"], "quellen": []})
            if not any(q["datei"] == w["datei"] and q["fundstelle"] == w["fundstelle"] for q in g["quellen"]):
                g["quellen"].append({"datei": w["datei"], "fundstelle": w["fundstelle"], "genauigkeit": w.get("genauigkeit", "exakt"),
                                     "sha": next((d["sha"] for d in aktive if d["name"] == w["datei"]), "")})
        cur = sd.get(key)
        cur_c = _vergleich(f, cur)
        leer = audits.is_empty(f, cur) or ("vorbelegung" in f and cur == f["vorbelegung"])
        werte = list(gruppen.values())
        q = a["quellen"].get(key) or {}
        bekannt = {_vergleich(f, x.get("wert")) for x in q.get("alternativen") or []} | {cur_c}
        ersetzt = False
        if len(gruppen) == 1 and (leer or cur_c in gruppen):
            status = "identisch" if not leer and cur_c in gruppen else "neu"
        elif vorrang and len(gruppen) == 1:
            status, ersetzt = "neu", True   # maßgebliches Dokument: abweichenden Wert ersetzen
        elif (q.get("bestaetigt") or q.get("manuell")) and not leer and set(gruppen) <= bekannt:
            status = "entschieden"   # früher entschieden: dieselben Quellwerte öffnen den Widerspruch nicht wieder
        else:
            status = "konflikt"
        z = {"feld": key, "label": f.get("label", key), "gruppe": f.get("gruppe", ""), "typ": f.get("typ", "text"),
             "aktuell": "" if cur is None else cur, "status": status, "werte": werte}
        if ersetzt:
            z["ersetzt"] = VORRANG_TEXT.get(vorrang, vorrang)
        kid = _kid("feld", key, *sorted(str(k) for k in gruppen))
        e = entsch.get(kid)
        if status == "konflikt" or (status in ("entschieden", "identisch") and e):
            z["klaerung"] = kid
            empfehlung = _empfehlung(f, werte, cur, leer)
            klaerungen.append({"id": kid, "art": "zielkonflikt", "blockierend": True, "feld": key, "label": z["label"],
                               "vorhanden": "" if leer else cur, "werte": werte, "empfehlung": empfehlung,
                               "erklaerung": ("Die Quellen nennen unterschiedliche Werte." if len(gruppen) > 1
                                              else "Die Quelle weicht vom vorhandenen Wert ab – nichts wird still überschrieben."),
                               "ziel": {"art": "stammdaten", "feld": key}})
        if e and e.get("aktion") == "ausschliessen":
            z["status"] = "ausgeschlossen"
        zeilen.append(z)
    # Datei-bezogene Klärungen
    for d in lauf["dateien"]:
        ab = d.get("auditbezug") or {}
        if d.get("status") == "fehler":
            klaerungen.append({"id": _kid("lesen", d["sha"] or d["name"]), "art": "technisch", "blockierend": False, "datei": d["name"],
                               "sha": d["sha"], "erklaerung": "; ".join(d["probleme"]), "naechster_schritt": d.get("naechster_schritt", ""),
                               "label": d["name"]})
            continue
        if d.get("ausgeschlossen"):
            continue
        if not ab.get("passt", True) and not d.get("zuordnung_bestaetigt"):
            klaerungen.append({"id": _kid("kunde", d["sha"]), "art": "unklare_zuordnung", "blockierend": True, "datei": d["name"],
                               "sha": d["sha"], "label": d["name"], "kunde": ab.get("kunde"),
                               "erklaerung": "Zurückgestellt: " + "; ".join(ab.get("gruende") or ["Auditbezug unklar"]) +
                                             ". Die Datei verändert dieses Audit nicht.",
                               "optionen": ["diesem_audit", "ausschliessen"]})
        elif (ab.get("profil_abweichung") or ab.get("historisch")) and not d.get("zweck"):
            klaerungen.append({"id": _kid("zweck", d["sha"]), "art": "unklare_zuordnung", "blockierend": True, "datei": d["name"],
                               "sha": d["sha"], "label": d["name"],
                               "erklaerung": "Zweck bitte ausdrücklich wählen: " + "; ".join(ab.get("gruende") or []) + ".",
                               "optionen": ["zertifiziererwechsel", "vorjahr", "aktuelles_audit", "ausschliessen"]})
        if d.get("familie") == "unbekannt" and d.get("status") != "fehler":
            klaerungen.append({"id": _kid("typ", d["sha"]), "art": "unklare_zuordnung", "blockierend": False, "datei": d["name"],
                               "sha": d["sha"], "label": d["name"],
                               "erklaerung": "Dokumenttyp nicht erkannt. Bitte in der Dateiliste den Typ wählen, falls Angaben fehlen."})
        p = d.get("plan") or {}
        for pr in p.get("probleme") or []:
            if pr.get("art") == "hinweis" and not pr.get("blockierend"):
                art = "hinweis"
            else:
                art = pr.get("art") or "inkonsistenz"
            fs = pr.get("fundstelle") or {}
            klaerungen.append({"id": _kid("plan", d["sha"], pr.get("text")), "art": art, "blockierend": bool(pr.get("blockierend")),
                               "datei": d["name"], "sha": d["sha"], "label": "Auditplanung" + (f" – Session {pr['session']}" if pr.get("session") else ""),
                               "erklaerung": pr["text"], "fundstelle": fs,
                               "ziel": {"art": "planung", "session": pr.get("session"), "datei": d["name"]}})
        for sw in p.get("soll") or []:
            klaerungen.append({"id": _kid("soll", d["sha"], sw.get("text")), "art": sw["art"] if sw["art"] != "hinweis" else "hinweis",
                               "blockierend": False, "datei": d["name"], "sha": d["sha"], "label": "Auditzeit (Soll/Plan)",
                               "erklaerung": sw["text"], "fundstelle": sw.get("fundstelle") or {},
                               "werte": [{"wert": x["wert"], "quellen": [{"datei": x["quelle"], "fundstelle": ""}]} for x in sw.get("werte", [])],
                               "ziel": {"art": "stammdaten", "feld": sw.get("feld", "Beauftragt_Auditzeit")}})
        if p.get("ohne_datum"):
            klaerungen.append({"id": _kid("ohnedatum", d["sha"]), "art": "hinweis", "blockierend": False, "datei": d["name"], "sha": d["sha"],
                               "label": "Auditplanung", "erklaerung": f"{len(p['ohne_datum'])} vorbelegte Prozesszeile(n) ohne Datum, Zeit und "
                               "Auditor – im Entwurf sichtbar, es werden keine Termine erfunden.",
                               "fundstelle": p["ohne_datum"][0]["fundstelle"]})
    # Klärungen, die erst bei der Übernahme entstehen (Wert seit der Vorschau geändert), bleiben erhalten
    for z in lauf.get("zusatz_klaerungen") or []:
        if not any(k["id"] == z["id"] for k in klaerungen):
            x = dict(z)
            if x.get("feld"):
                x["vorhanden"] = sd.get(x["feld"])
            klaerungen.append(x)
    for k in klaerungen:
        e = entsch.get(k["id"])
        k["status"] = {"zurueckstellen": "zurueckgestellt", "ausschliessen": "ausgeschlossen"}.get((e or {}).get("aktion"), "erledigt" if e else "offen")
        if e:
            k["entscheidung"] = e
        k["art_text"] = ART_TEXT.get(k["art"], k["art"])
    lauf["felder"] = sorted(zeilen, key=lambda z: (["konflikt", "neu", "entschieden", "identisch", "ausgeschlossen"].index(z["status"])
                                                    if z["status"] in ("konflikt", "neu", "entschieden", "identisch", "ausgeschlossen") else 9, z["label"]))
    lauf["klaerungen"] = klaerungen
    lauf["uebersicht"] = _uebersicht(lauf, a)
    lauf["kontext"] = {"kunde": sd.get("Organisation") or "", "auditkennung": _auditkennung(a), "profil": audits.stelle_von(a),
                       "phase": a["phase"]}


def _empfehlung(f: dict, werte: list[dict], cur, leer: bool) -> dict | None:
    """Nur mit belastbarem Grund: eine Quelle mit mehreren unabhängigen Fundstellen gegen eine einzelne andere."""
    if len(werte) < 2:
        return None
    w = sorted(werte, key=lambda g: -len({q["datei"] for q in g["quellen"]}))
    if len({q["datei"] for q in w[0]["quellen"]}) >= 2 and len({q["datei"] for q in w[1]["quellen"]}) == 1:
        return {"wert": w[0]["wert"], "grund": f"in {len({q['datei'] for q in w[0]['quellen']})} Dokumenten gleich genannt"}
    return None


def _auditkennung(a: dict) -> str:
    sd = a["stammdaten"]
    if audits.stelle_von(a) == "DQS":
        return " · ".join(x for x in (f"AZ {sd.get('DQSAZ')}" if sd.get("DQSAZ") else "", sd.get("Auftragsnummer") or "") if x)
    za = [sd.get(f"ZA{i}") for i in range(1, 5) if sd.get(f"ZA{i}")]
    return " · ".join(x for x in ((f"ZA {', '.join(za)}" if za else ""), (f"ZE {sd['ZE']}" if sd.get("ZE") else "")) if x)


def _uebersicht(lauf: dict, a: dict) -> dict:
    ds = lauf["dateien"]
    erkannt = sum(1 for d in ds if d.get("status") != "fehler" and d.get("familie") != "unbekannt")
    planen = [d["plan"] for d in ds if d.get("plan") and _aktiv(d, lauf.get("entscheidungen", {}))]
    return {"dateien": len(ds), "erkannt": erkannt, "fehler": sum(1 for d in ds if d.get("status") == "fehler"),
            "neu": sum(1 for z in lauf["felder"] if z["status"] == "neu"),
            "identisch": sum(1 for z in lauf["felder"] if z["status"] == "identisch"),
            "konflikte": sum(1 for z in lauf["felder"] if z["status"] == "konflikt"),
            "sessions": sum(p.get("sessions") or 0 for p in planen), "zuordnungen": sum(p.get("mappings") or 0 for p in planen),
            "offen": sum(1 for k in lauf["klaerungen"] if k["status"] == "offen" and k["art"] != "hinweis"),
            "hinweise": sum(1 for k in lauf["klaerungen"] if k["status"] == "offen" and k["art"] == "hinweis"),
            "ausgeschlossen": sum(1 for d in ds if d.get("ausgeschlossen") or (d.get("status") != "fehler" and not _aktiv(d, {})
                                                                                and not d.get("zweck") == "vorjahr")),
            "zurueckgestellt": sum(1 for k in lauf["klaerungen"] if k["status"] == "zurueckgestellt")}


# ------------------------------------------------------------------ Ansicht

def ansicht(audit_id: str) -> dict:
    """Aktueller Import (Entwurf), offene Klärungen aller Importe, Verlauf. Betroffene Dokumente je neuem Feld."""
    a = audits.get_audit(audit_id)
    lauf = offener_lauf(audit_id)
    alle = laeufe(audit_id)
    if lauf:
        _auswerten(audit_id, lauf)
        _speichern(audit_id, lauf)
        keys = [z["feld"] for z in lauf["felder"] if z["status"] == "neu"]
        if keys:
            try:
                bd = audits.betroffene_dokumente(audit_id, keys)
                ids = {r["rel_path"]: r["id"] for r in db.conn().execute(
                    "SELECT id, rel_path FROM documents WHERE audit_id=?", (audit_id,)).fetchall()}
                for z in lauf["felder"]:
                    if z["status"] == "neu":
                        z["ziele"] = [{"datei": x["datei"], "kopfzeile": bool(x.get("kopfzeile")), "doc_id": ids.get(x["datei"]),
                                       "status": x.get("status", "")} for x in bd["dokumente"] if z["label"] in x["felder"]]
            except Exception as e:
                print(f"Import: betroffene Dokumente: {e}")
        lauf["plan_bestand"] = _plan_bestand(audit_id)
    # offene Klärungen früherer (übernommener) Importe bleiben sichtbar
    frueher = []
    for l_ in alle:
        if l_.get("status") == "uebernommen":
            for k in l_.get("klaerungen") or []:
                if k.get("status") in ("offen", "zurueckgestellt") and k["art"] != "hinweis":
                    frueher.append({**k, "lauf": l_["id"]})
    verlauf = [{"id": l_["id"], "status": l_.get("status"), "erstellt": l_.get("erstellt"), "uebernommen_am": l_.get("uebernommen_am"),
                "dateien": [d["name"] for d in l_.get("dateien", [])], "protokoll": len(l_.get("protokoll") or [])} for l_ in alle][::-1]
    return {"lauf": {k: v for k, v in lauf.items() if k != "_id"} if lauf else None, "fruehere_klaerungen": frueher,
            "verlauf": verlauf[:20], "familien": kl.alle_familien(), "formate": imp_lesen.UNTERSTUETZUNG,
            "kontext": {"kunde": a["stammdaten"].get("Organisation") or "", "auditkennung": _auditkennung(a),
                        "profil": audits.stelle_von(a), "phase": a["phase"]}}


def _plan_bestand(audit_id: str) -> dict:
    tage = [t for t in planung.tage(audit_id) if t.get("zeilen")]
    return {"tage": len(tage), "sessions": sum(len(t["zeilen"]) for t in tage),
            "stufe1": sum(1 for t in tage if t.get("stufe1")), "stufe2": sum(1 for t in tage if not t.get("stufe1"))}


# ------------------------------------------------------------------ Zuordnung ändern / Datei-Entscheidungen

def datei_setzen(audit_id: str, lid: str, sha: str, daten: dict) -> dict:
    """Erkannte Zuordnung ändern und neu prüfen: Dokumenttyp, Zweck (Zertifiziererwechsel/Vorjahr/aktuelles Audit),
    doch diesem Audit zuordnen, ausschließen."""
    lauf = _lauf(audit_id, lid)
    if lauf.get("status") == "uebernommen":
        raise Fehler("Dieser Import ist bereits übernommen.")
    d = next((x for x in lauf["dateien"] if x["sha"] == sha), None)
    if not d:
        raise Fehler("Datei nicht im Import.", 404)
    if "familie" in daten:
        p, name = quelldatei(audit_id, sha)
        neu = _datei_analysieren(audit_id, audits.get_audit(audit_id), name, p.read_bytes(), sha, str(daten["familie"] or ""))
        for k in ("kopie", "frueher", "zweck", "zuordnung_bestaetigt", "ausgeschlossen"):
            if k in d:
                neu[k] = d[k]
        neu["familie_manuell"] = bool(daten["familie"])
        d.clear()
        d.update(neu)
    if "zweck" in daten:
        z = str(daten["zweck"] or "")
        if z not in ("", "zertifiziererwechsel", "vorjahr", "aktuelles_audit"):
            raise Fehler("Unbekannter Zweck.")
        d["zweck"] = z
    if "diesem_audit" in daten:
        d["zuordnung_bestaetigt"] = bool(daten["diesem_audit"])
    if "ausschliessen" in daten:
        d["ausgeschlossen"] = bool(daten["ausschliessen"])
    if daten.get("entfernen"):
        lauf["dateien"] = [x for x in lauf["dateien"] if x["sha"] != sha]
    _auswerten(audit_id, lauf)
    _speichern(audit_id, lauf)
    return ansicht(audit_id)


def entwurf_setzen(audit_id: str, lid: str, feld: str, wert) -> dict:
    """Wert im bearbeitbaren Entwurf ändern (gilt nur für die Übernahme)."""
    lauf = _lauf(audit_id, lid)
    if feld not in audits.fields():
        raise Fehler("Unbekanntes Feld.")
    if wert in (None, ""):
        lauf.setdefault("entwurf", {}).pop(feld, None)
    else:
        lauf.setdefault("entwurf", {})[feld] = wert
    _speichern(audit_id, lauf)
    return {"ok": True}


def verwerfen(audit_id: str, lid: str) -> dict:
    lauf = _lauf(audit_id, lid)
    if lauf.get("status") == "uebernommen":
        raise Fehler("Ein übernommener Import kann nicht verworfen werden – dafür „Rückgängig“ verwenden.")
    lauf["status"] = "verworfen"
    _speichern(audit_id, lauf)
    return ansicht(audit_id)


# ------------------------------------------------------------------ Übernahme

def uebernehmen(audit_id: str, lid: str, plan_modus: str = "", erwartet: dict | None = None, inhalt_wahl: dict | None = None) -> dict:
    """„Eindeutige Daten übernehmen“: alle unstrittigen Änderungen in einem Schritt. Konflikte bleiben zurückgestellt.
    Vor dem Schreiben wird geprüft, ob sich die Stammdaten seit der Vorschau geändert haben (erwartet = {feld: wert}
    aus der Vorschau); abweichende Felder werden nicht geschrieben, sondern als Klärung gezeigt."""
    with audits.audit_lock(audit_id):
        lauf = _lauf(audit_id, lid)
        if lauf.get("status") == "uebernommen":
            if not (lauf.get("plan_offen") and plan_modus):
                raise Fehler("Dieser Import ist bereits übernommen.")
            erg = {"felder": [], "plan": _plaene_uebernehmen(audit_id, lauf, plan_modus), "dqs": [], "nicht_aktualisiert": [],
                   "veraendert": [], "hinweise": []}
            lauf["plan_offen"] = bool(erg["plan"] and erg["plan"].get("offen"))
            _speichern(audit_id, lauf)
            res = ansicht(audit_id)
            res["ergebnis"] = erg
            return res
        _auswerten(audit_id, lauf)
        a = audits.get_audit(audit_id)
        fmap = audits.fields()
        # Ben (17.12.2026): Konflikte bei Inhalten für die Auditdoku entscheidet Ben vor der Übernahme
        from . import imp_inhalt
        wahl = {**(lauf.get("inhalt_wahl") or {}), **(inhalt_wahl or {})}
        lauf["inhalt_wahl"] = wahl
        # Ben (17.12.2026): Zielkonflikte entscheidet er im Dokument (A/B) – sie halten die Übernahme nicht auf
        # Tabellen/Text schreibt die App nur in geschlossene Dokumente – vorher prüfen, damit nichts halb übernommen wird
        offen_word = sorted({ih["datei"] for d in lauf["dateien"] if _aktiv(d, lauf.get("entscheidungen") or {})
                             for ih in imp_inhalt.ziele(d.get("inhalt") or {}) if ih.get("datei") and any(
                                 f.get("art") in ("zelle", "zeile", "text") and (f["status"] == "neu" or wahl.get(imp_inhalt.schluessel(d["sha"], f.get("kname", f["name"]))) == "upload")
                                 for f in ih.get("felder") or [])
                             and wordsync.lock_file(audits.audit_folder(a) / ih["datei"])})
        if offen_word:
            _speichern(audit_id, lauf)
            raise Fehler("Bitte zuerst in Word schließen: " + ", ".join(offen_word)
                         + ". Tabellen und Text werden nur in geschlossene Dokumente eingetragen.")
        lauf["status"] = "uebernahme_laeuft"
        lauf["uebernahme_start"] = db.now()
        _speichern(audit_id, lauf)
        try:
            erg = _uebernehmen(audit_id, lauf, a, fmap, plan_modus, erwartet or {})
        except Exception as e:
            lauf["status"] = "abgebrochen"
            lauf["abbruch"] = f"{e.__class__.__name__}: {str(e)[:300]}"
            _speichern(audit_id, lauf)
            raise Fehler(f"Übernahme abgebrochen: {e}. Bereits geschriebene Schritte lassen sich mit „↶ Rückgängig“ zurücknehmen; "
                         "der Import bleibt als Entwurf erhalten und kann wiederholt werden.")
    res = ansicht(audit_id)
    res["ergebnis"] = erg
    return res


def plan_uebernehmen(audit_id: str, lid: str, plan_modus: str = "") -> dict:
    """Ben (17.12.2026): Die Auditplanung aus dem Import gehört in den Reiter Auditplanung, nicht in die Stammdaten –
    der Auditplan lässt sich darum allein (vor oder nach den Stammdaten) in die Auditplanung übernehmen."""
    with audits.audit_lock(audit_id):
        lauf = _lauf(audit_id, lid)
        if lauf.get("status") == "verworfen":
            raise Fehler("Dieser Import ist verworfen.")
        r = _plaene_uebernehmen(audit_id, lauf, plan_modus)
        if not r:
            raise Fehler("In diesem Import ist kein Auditplan.")
        lauf["plan_offen"] = bool(r.get("offen"))
        lauf["plan_uebernommen"] = not r.get("offen")
        _speichern(audit_id, lauf)
    res = ansicht(audit_id)
    res["ergebnis"] = {"felder": [], "plan": r, "dqs": [], "nicht_aktualisiert": [], "veraendert": [], "hinweise": []}
    return res


def _uebernehmen(audit_id: str, lauf: dict, a: dict, fmap: dict, plan_modus: str, erwartet: dict) -> dict:
    sd = a["stammdaten"]
    entwurf = lauf.get("entwurf") or {}
    kand, manuell, vorrang = [], {}, {}
    veraendert = [k for k in erwartet if k in fmap and wordsync.canonical(fmap[k], erwartet[k]) != wordsync.canonical(fmap[k], sd.get(k))]
    for z in lauf["felder"]:
        if z["status"] != "neu":
            continue
        key = z["feld"]
        if key in veraendert:
            continue   # seit der Vorschau geändert → nicht schreiben
        g = z["werte"][0]
        q = g["quellen"][0]
        if key in entwurf and wordsync.canonical(fmap[key], entwurf[key]) != wordsync.canonical(fmap[key], g["wert"]):
            manuell[key] = entwurf[key]
        elif z.get("ersetzt"):
            vorrang[key] = (g["wert"], q["datei"], q["fundstelle"])
        else:
            for q_ in g["quellen"]:
                kand.append({"feld": key, "wert": g["wert"], "datei": q_["datei"], "fundstelle": q_["fundstelle"]})
        lauf.setdefault("protokoll", []).append({"feld": key, "vorher": sd.get(key, ""), "neu": manuell.get(key, g["wert"]),
                                                 "quelle": {"datei": q["datei"], "sha": q.get("sha"), "fundstelle": q["fundstelle"]},
                                                 "ziele": [x["datei"] for x in z.get("ziele") or []], "entscheidung": "eindeutig" if key not in manuell else "im Entwurf geändert",
                                                 "zeit": db.now()})
    ergebnis = {"felder": [], "plan": None, "dqs": [], "nicht_aktualisiert": [], "veraendert": veraendert, "hinweise": []}
    if kand:
        r = audits.apply_candidates(audit_id, kand, [])
        ergebnis["felder"] = r["uebernommen"]
        ergebnis["konflikte_neu"] = r["konflikte"]
        if r.get("sync"):
            ergebnis["nicht_aktualisiert"] = _nicht_aktualisiert(r["sync"])
    if vorrang:
        ersetzt = _vorrang_schreiben(audit_id, vorrang)
        ergebnis["felder"] += ersetzt
        if ersetzt and a["phase"] == "angelegt" and not manuell:
            ergebnis["nicht_aktualisiert"] += _nicht_aktualisiert(audits.sync_all(audit_id))
    if manuell:
        audits.update_stammdaten(audit_id, manuell)
        ergebnis["felder"] += list(manuell)
        if a["phase"] == "angelegt":
            ergebnis["nicht_aktualisiert"] += _nicht_aktualisiert(audits.sync_all(audit_id))
    # DQS-Bestellung und JAT: Datensatz speichern („brauchen wir hinterher noch“), Datei in den Auditordner
    from . import dqs_bestellung, dqs_jat
    for d in lauf["dateien"]:
        if d.get("kalk_datensatz") and _aktiv(d, {}):
            from . import tnc_kalkulation
            p, name = quelldatei(audit_id, d["sha"])
            tnc_kalkulation.speichern(audit_id, name, p.read_bytes())
            # Ben (17.12.2026): Standorte der Kalkulation kommen in die Standortliste (neue, nicht angehakt);
            # Haken „dieses Jahr auditiert“ und Stunden setzt Ben im Reiter Kalkulation
            st = tnc_kalkulation.standorte_uebernehmen(audit_id, None, nur_neue=True)
            ergebnis["dqs"].append(name + f" (Reiter Kalkulation; {st['neu']} Standort(e) neu in der Standortliste)")
        if d.get("dqs_datensatz") and _aktiv(d, {}):
            p, name = quelldatei(audit_id, d["sha"])
            roh = p.read_bytes()
            mod = dqs_bestellung if d["familie"] == "dqs_bestellung" else dqs_jat
            r = mod.als_kandidaten(Path(name).stem + ".pdf", roh)
            if r:
                mod.speichern(audit_id, name, roh, r[1])
                if mod is dqs_bestellung:   # Ben (19.12.2026): Standorte der Bestellung in die Standortliste
                    st = dqs_bestellung.standorte_uebernehmen(audit_id, r[1])
                    if st["neu"] or st["ergaenzt"]:
                        ergebnis["hinweise"].append(f"{name}: Standortliste {st['neu']} Standort(e) neu, {st['ergaenzt']} ergänzt.")
                        if a["phase"] == "angelegt":
                            ergebnis["nicht_aktualisiert"] += _nicht_aktualisiert(audits.sync_all(audit_id))
                ergebnis["dqs"].append(name)
    # Inhalte hochgeladener Auditdokumente → passendes Dokument im Auditordner (Ben, 17.12.2026)
    from . import imp_inhalt
    geschrieben, nicht = imp_inhalt.uebernehmen(audit_id, [d for d in lauf["dateien"] if _aktiv(d, {})], lauf.get("inhalt_wahl") or {})
    ergebnis["inhalte"] = geschrieben
    ergebnis["hinweise"] += nicht
    ergebnis["zielkonflikte"] = len(imp_inhalt.konflikte(audit_id))
    # Planung
    if not lauf.get("plan_uebernommen"):   # schon über „In die Auditplanung übernehmen“ erledigt → nicht doppelt
        ergebnis["plan"] = _plaene_uebernehmen(audit_id, lauf, plan_modus)
        lauf["plan_offen"] = bool(ergebnis["plan"] and ergebnis["plan"].get("offen"))
    if veraendert:
        ergebnis["hinweise"].append("Seit der Vorschau geändert, nicht überschrieben: " + ", ".join(fmap[k]["label"] for k in veraendert))
    lauf["status"] = "uebernommen"
    lauf["uebernommen_am"] = db.now()
    _auswerten(audit_id, lauf)
    for k in [k for k in veraendert if not any(x.get("feld") == k and x["status"] == "offen" for x in lauf["klaerungen"])]:
        lauf.setdefault("zusatz_klaerungen", []).append({"id": _kid("veraendert", k, db.now()), "art": "zielkonflikt", "blockierend": True, "feld": k,
                                   "label": fmap[k]["label"], "status": "offen", "art_text": ART_TEXT["zielkonflikt"],
                                   "erklaerung": "Der Wert wurde seit der Vorschau geändert und deshalb nicht überschrieben.",
                                   "vorhanden": audits.get_audit(audit_id)["stammdaten"].get(k), "werte": next(
                                       (z["werte"] for z in lauf["felder"] if z["feld"] == k), []), "ziel": {"art": "stammdaten", "feld": k}})
    if lauf.get("zusatz_klaerungen"):
        _auswerten(audit_id, lauf)
    _speichern(audit_id, lauf)
    with db.tx() as con:
        db.log(con, audit_id, "Auditdokumente übernommen", f"Import {lauf['id']}: {len(ergebnis['felder'])} Feld(er)"
               + (f", Planung: {ergebnis['plan'].get('sessions', 0)} Session(s)" if ergebnis["plan"] else ""))
    audits.write_snapshot(audit_id)
    return ergebnis


def _nicht_aktualisiert(sync: dict) -> list[str]:
    return [f"{x.get('datei') or x.get('name') or '?'}: {x.get('meldung') or x.get('status')}" for x in (sync or {}).get("dokumente", [])
            if x.get("status") not in ("aktuell", "nicht verwaltet", "nicht unterstützt", None) and not x.get("unveraendert")]


def _plaene_uebernehmen(audit_id: str, lauf: dict, modus: str) -> dict | None:
    from . import uebernahme
    plaene = [d for d in lauf["dateien"] if d.get("plan") and _aktiv(d, {}) and not (d["plan"].get("vorlage_leer") and d["familie"] != "dqs_zeitplan")]
    if not plaene:
        return None
    out = {"sessions": 0, "tage": 0, "hinweise": [], "dateien": []}
    andere = [d for d in plaene if not d["familie"].startswith("excel_plan")]
    if andere:
        dateien = []
        for d in andere:
            p, name = quelldatei(audit_id, d["sha"])
            dateien.append({"name": name, "daten": base64.b64encode(p.read_bytes()).decode()})
        r = uebernahme.plan_uebernehmen(audit_id, dateien, ersetzen=(modus == "ersetzen"))
        if r.get("rueckfrage"):
            out["offen"] = True
            out["hinweise"].append(r["rueckfrage"] + " → „Plan ersetzen“ wählen, um den Plan zu übernehmen.")
        else:
            out["sessions"] += r.get("sitzungen", 0)
            out["tage"] += r.get("tage", 0)
            out["hinweise"] += r.get("hinweise", [])
        out["dateien"] += [d["name"] for d in andere]
    for d in plaene:
        if d["familie"].startswith("excel_plan"):
            r = excel_uebernehmen(audit_id, lauf, d, modus)
            if r.get("offen"):
                out["offen"] = True
            out["sessions"] += r["neu"] + r["aktualisiert"]
            out["tage"] += r["tage"]
            out["hinweise"] += r["hinweise"]
            out["dateien"].append(d["name"])
            out.setdefault("excel", []).append(r)
    return out


def excel_uebernehmen(audit_id: str, lauf: dict, d: dict, modus: str) -> dict:
    """Excel-Plan → Audittage. modus: '' (nur bei leerer Planung), 'ergaenzen', 'abgleichen', 'ersetzen'.
    Bestehende Sessions werden über Session-ID, Fingerabdruck (Datum, Zeit, Standort, Prozess, Beteiligte) und den
    früheren Importstand wiedererkannt; ihre uid (Notizen, Nachweise, Feststellungen, Transkripte) bleibt erhalten.
    Entfallene Termine werden nie gelöscht, sondern als Vorschlag gemeldet."""
    from . import eigennotizen
    a = audits.get_audit(audit_id)
    p, name = quelldatei(audit_id, d["sha"])
    plan = imp_excelplan.lesen(p.read_bytes(), name)
    neue_tage = imp_excelplan.als_zeilen(plan, {"datei": name, "sha": d["sha"], "lauf": lauf["id"], "sd": a["stammdaten"],
                                                "dqs": audits.stelle_von(a) == "DQS"})
    bestand = planung.tage(audit_id)
    stufen = {st for st, _ in neue_tage}
    betroffen = [t for t in bestand if bool(t.get("stufe1")) in stufen and t.get("zeilen")]
    res = {"datei": name, "neu": 0, "aktualisiert": 0, "unveraendert": 0, "entfallen": [], "tage": 0, "hinweise": [], "modus": modus}
    if betroffen and modus not in ("ergaenzen", "abgleichen", "ersetzen"):
        res["hinweise"].append(f"{name}: Es gibt schon eine Planung ({sum(len(t['zeilen']) for t in betroffen)} Session(s)). "
                               "Bitte „Ergänzen“, „Änderungen abgleichen“ oder „Plan ersetzen“ wählen – nichts übernommen.")
        res["offen"] = True
        return res
    if modus == "ersetzen" and betroffen:
        eigennotizen._neu(audit_id, "plansicherung", {"zeit": db.now(), "grund": f"Plan ersetzt durch {name}",
                                                      "tage": [{k: v for k, v in t.items() if k != "_id"} for t in betroffen]})
        with db.tx() as con:
            for t in betroffen:
                con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind='audittag'", (t["_id"], audit_id))
        res["hinweise"].append(f"Bisherige Planung gesichert ({len(betroffen)} Tag(e)) und ersetzt – wiederherstellbar über „↶ Rückgängig“.")
        betroffen = []
    # vorhandene Zeilen indexieren
    vorhanden = []
    for t in betroffen:
        for i, z in enumerate(t["zeilen"]):
            vorhanden.append((t, i, z))
    genutzt = set()

    def finden(z: dict):
        imp = z["import"]
        kand = []
        for t, i, alt in vorhanden:
            ai = alt.get("import") or {}
            if (t["_id"], i) in genutzt:
                continue
            if imp["session_id"] and ai.get("session_id") == imp["session_id"] and ai.get("sha") and Path(ai.get("datei", "")).stem[:6] == Path(imp["datei"]).stem[:6]:
                kand.append((3, t, i, alt))
            elif ai.get("fp") == imp["fp"]:
                kand.append((2, t, i, alt))
            elif (t.get("datum") or "") == (z.get("_datum") or "") and alt.get("von") == z.get("von") and \
                    (alt.get("prozess") or "").strip().lower() == (z.get("prozess") or "").strip().lower():
                kand.append((1, t, i, alt))
            elif (alt.get("prozess") or "").strip().lower() == (z.get("prozess") or "").strip().lower() and \
                    ((t.get("datum") or "") == (z.get("_datum") or "") or (alt.get("auditor") or "") == (z.get("auditor") or "")) \
                    and (alt.get("prozess") or "").strip():
                kand.append((0.5, t, i, alt))   # gleicher Prozess, Termin verschoben
        if not kand:
            return None, False
        kand.sort(key=lambda k: -k[0])
        eindeutig = len(kand) == 1 or kand[0][0] > kand[1][0]
        return kand[0], eindeutig

    for (st1, datum), zeilen in sorted(neue_tage.items(), key=lambda x: (not x[0][0], x[0][1] or "9999")):
        tag = next((t for t in planung.tage(audit_id) if bool(t.get("stufe1")) == st1 and (t.get("datum") or "") == datum), None)
        zu_neu = []
        for z in zeilen:
            z["_datum"] = datum
            treffer, eindeutig = finden(z) if modus in ("ergaenzen", "abgleichen") else (None, False)
            if treffer and not eindeutig:
                res["hinweise"].append(f"Zeile {z['import']['zeile']}: mehrere passende Sessions – nicht automatisch zugeordnet, als neue Session angelegt.")
                treffer = None
            if treffer:
                _, t, i, alt = treffer
                genutzt.add((t["_id"], i))
                if modus == "ergaenzen":
                    res["unveraendert"] += 1
                    continue
                if alt.get("import", {}).get("fp") == z["import"]["fp"] and (t.get("datum") or "") == datum:
                    res["unveraendert"] += 1
                    alt["import"] = z["import"]
                    _zeile_speichern(audit_id, t, i, alt)
                    continue
                neu_z = {**alt, **{k: v for k, v in z.items() if k not in ("uid", "_datum")}}
                neu_z["uid"] = alt.get("uid") or z["uid"]
                if (t.get("datum") or "") != datum:   # Termin verschoben: Session wandert in den neuen Tag, uid bleibt
                    _zeile_entfernen(audit_id, t, i)
                    zu_neu.append(neu_z)
                else:
                    _zeile_speichern(audit_id, t, i, neu_z)
                res["aktualisiert"] += 1
                continue
            z.pop("_datum", None)
            zu_neu.append(z)
        for z in zu_neu:
            z.pop("_datum", None)
        if not zu_neu:
            continue
        if tag:
            t = planung._items(audit_id, "audittag")
            t = next(x for x in t if x["_id"] == tag["_id"])
            t["zeilen"] = (t.get("zeilen") or []) + zu_neu
            t["zeilen"].sort(key=lambda z: z.get("von") or "99:99")
            eigennotizen._speichern(audit_id, t["_id"], {k: v for k, v in t.items() if k != "_id"})
        else:
            beginn = next((z["von"] for z in zu_neu if z.get("von")), "")
            eigennotizen._neu(audit_id, "audittag", {"datum": datum, "stufe1": st1, "beginn": beginn, "zeilen": zu_neu,
                                                     "aus_excel": name})
            res["tage"] += 1
        res["neu"] += len(zu_neu)
    if modus == "abgleichen":
        for t, i, alt in vorhanden:
            if (t["_id"], i) not in genutzt and (alt.get("import") or {}).get("datei"):
                res["entfallen"].append({"tag": t.get("datum"), "prozess": alt.get("prozess"), "von": alt.get("von"), "uid": alt.get("uid")})
        if res["entfallen"]:
            res["hinweise"].append(f"{len(res['entfallen'])} früher importierte Session(s) fehlen in der neuen Datei – nicht gelöscht, bitte prüfen: "
                                   + "; ".join(f"{_de(x['tag'])} {x['von'] or ''} {x['prozess'] or ''}".strip() for x in res["entfallen"][:8]))
    try:
        from . import dqs
        dqs.remote_abgleich(audit_id)
    except Exception as e:
        print(f"CF33-Abgleich: {e}")
    audits.write_snapshot(audit_id)
    return res


def _zeile_speichern(audit_id: str, tag: dict, i: int, z: dict) -> None:
    from . import eigennotizen
    t = next(x for x in planung._items(audit_id, "audittag") if x["_id"] == tag["_id"])
    t["zeilen"][i] = z
    eigennotizen._speichern(audit_id, t["_id"], {k: v for k, v in t.items() if k != "_id"})


def _zeile_entfernen(audit_id: str, tag: dict, i: int) -> None:
    from . import eigennotizen
    t = next(x for x in planung._items(audit_id, "audittag") if x["_id"] == tag["_id"])
    t["zeilen"][i] = {**t["zeilen"][i], "_verschoben": True}
    t["zeilen"] = [z for z in t["zeilen"] if not z.get("_verschoben")]
    eigennotizen._speichern(audit_id, t["_id"], {k: v for k, v in t.items() if k != "_id"})


# ------------------------------------------------------------------ Klärungen entscheiden

def entscheiden(audit_id: str, lid: str, kid: str, aktion: str, wert=None, feld: str = "") -> dict:
    """Aktionen der Seitenleiste: quelle (Quellwert übernehmen), behalten, manuell, zuordnung (anderes Feld),
    zusammenfuehren, zurueckstellen, ausschliessen, rueckgaengig. Gilt für denselben fachlichen Wert in allen Zielen."""
    with audits.audit_lock(audit_id):
        lauf = _lauf(audit_id, lid)
        gespeichert = next((x for x in lauf.get("klaerungen") or [] if x["id"] == kid), None)
        _auswerten(audit_id, lauf)
        k = next((x for x in lauf["klaerungen"] if x["id"] == kid), None)
        if not k and gespeichert:
            # Ben (17.12.2026): ältere Klärung, die die neue Auswertung nicht mehr erzeugt – weiter bearbeitbar
            k = dict(gespeichert)
            lauf.setdefault("zusatz_klaerungen", []).append(k)
            lauf["klaerungen"].append(k)
        if not k:
            if aktion in ("erledigt", "ausschliessen", "zurueckstellen", "behalten"):
                lauf.setdefault("entscheidungen", {})[kid] = {"aktion": aktion, "zeit": db.now()}
                _speichern(audit_id, lauf)
                return ansicht(audit_id)
            raise Fehler("Klärung nicht gefunden (vielleicht schon erledigt).", 404)
        fmap = audits.fields()
        a = audits.get_audit(audit_id)
        entsch = lauf.setdefault("entscheidungen", {})
        key = k.get("feld")
        vorher = a["stammdaten"].get(key) if key else None
        if aktion == "rueckgaengig":
            e = entsch.pop(kid, None)
            if e and key and "vorher" in e and e.get("aktion") in ("quelle", "manuell", "zusammenfuehren"):
                audits.update_stammdaten(audit_id, {key: e["vorher"]})
                if a["phase"] == "angelegt":
                    audits.sync_all(audit_id)
            if e and e.get("datei_aktion"):
                d = next((x for x in lauf["dateien"] if x["sha"] == k.get("sha")), None)
                if d:
                    for f_, v_ in e["datei_aktion"].items():
                        d[f_] = v_
            _auswerten(audit_id, lauf)
            _speichern(audit_id, lauf)
            return ansicht(audit_id)
        e = {"aktion": aktion, "zeit": db.now(), "vorher": vorher}
        if aktion in ("quelle", "manuell", "zusammenfuehren"):
            if not key or key not in fmap:
                raise Fehler("Diese Klärung betrifft kein Stammdatenfeld.")
            if aktion == "zusammenfuehren":
                if fmap[key].get("typ") not in ("textarea",):
                    raise Fehler("Zusammenführen geht nur bei Listen oder Freitexten.")
                teile = [str(g["wert"]).strip() for g in k.get("werte") or []]
                if vorher and str(vorher).strip() not in teile:
                    teile.insert(0, str(vorher).strip())
                wert = "\n".join(dict.fromkeys(t for t in teile if t))
            if wert is None:
                raise Fehler("Bitte einen Wert angeben.")
            g = next((g for g in k.get("werte") or [] if wordsync.canonical(fmap[key], g["wert"]) == wordsync.canonical(fmap[key], wert)), None)
            if aktion == "quelle" and g:
                q = g["quellen"][0]
                audits.choose_candidate(audit_id, key, g["wert"], q["datei"], q["fundstelle"])
            else:
                audits.update_stammdaten(audit_id, {key: wert})
            e["wert"] = wert
            _bekannte_werte_merken(audit_id, key, k.get("werte") or [])
            if a["phase"] == "angelegt":
                e["nicht_aktualisiert"] = _nicht_aktualisiert(audits.sync_all(audit_id))
        elif aktion == "behalten":
            _bekannte_werte_merken(audit_id, key, k.get("werte") or []) if key else None
        elif aktion == "zuordnung":
            if feld not in fmap:
                raise Fehler("Bitte ein Zielfeld wählen.")
            g = (k.get("werte") or [{}])[int(wert or 0)] if isinstance(wert, (int, str)) and str(wert).isdigit() else None
            if not g:
                raise Fehler("Bitte den Wert wählen, der zugeordnet werden soll.")
            for d in lauf["dateien"]:
                for w in d.get("werte") or []:
                    if w["feld"] == key and wordsync.canonical(fmap[key], w["wert"]) == wordsync.canonical(fmap[key], g["wert"]):
                        w["feld"] = feld
            e["feld"] = feld
        elif aktion in ("diesem_audit", "zertifiziererwechsel", "vorjahr", "aktuelles_audit"):
            d = next((x for x in lauf["dateien"] if x["sha"] == k.get("sha")), None)
            if not d:
                raise Fehler("Datei nicht gefunden.")
            e["datei_aktion"] = {"zweck": d.get("zweck", ""), "zuordnung_bestaetigt": d.get("zuordnung_bestaetigt", False)}
            if aktion == "diesem_audit":
                d["zuordnung_bestaetigt"] = True
            else:
                d["zweck"] = aktion
        elif aktion == "ausschliessen" and k.get("sha"):
            d = next((x for x in lauf["dateien"] if x["sha"] == k.get("sha")), None)
            if d:
                e["datei_aktion"] = {"ausgeschlossen": d.get("ausgeschlossen", False)}
                d["ausgeschlossen"] = True
        elif aktion not in ("zurueckstellen", "ausschliessen", "erledigt"):
            raise Fehler("Unbekannte Aktion.")
        entsch[kid] = e
        lauf.setdefault("protokoll", []).append({"klaerung": kid, "feld": key or "", "aktion": aktion, "vorher": vorher,
                                                 "neu": e.get("wert"), "zeit": e["zeit"]})
        _auswerten(audit_id, lauf)
        # Entscheidung bleibt an der Klärung, auch wenn sich ihre ID durch den neuen Wert ändert
        _speichern(audit_id, lauf)
        with db.tx() as con:
            db.log(con, audit_id, "Klärung entschieden", f"{k.get('label') or ''}: {aktion}")
    return ansicht(audit_id)


def _bekannte_werte_merken(audit_id: str, key: str, werte: list[dict]) -> None:
    """Entscheidung festhalten: diese Quellwerte öffnen den Widerspruch beim nächsten Einlesen nicht wieder."""
    if not key:
        return
    a = audits.get_audit(audit_id)
    quellen = dict(a["quellen"])
    q = dict(quellen.get(key) or {"wert": a["stammdaten"].get(key), "datei": "manuelle Eingabe", "fundstelle": ""})
    alts = list(q.get("alternativen") or [])
    for g in werte:
        for s in g.get("quellen") or []:
            if not any(x.get("datei") == s["datei"] and str(x.get("wert")) == str(g["wert"]) for x in alts):
                alts.append({"wert": g["wert"], "datei": s["datei"], "fundstelle": s.get("fundstelle", "")})
    q.update(alternativen=alts, bestaetigt=True, konflikt=False, wert=a["stammdaten"].get(key))
    quellen[key] = q
    with db.tx() as con:
        con.execute("UPDATE audits SET quellen=?, updated_at=? WHERE id=?", (db.j(quellen), db.now(), audit_id))


# ------------------------------------------------------------------ Vorschau einer Quelle mit markierter Fundstelle

def vorschau(audit_id: str, sha: str, ort: str = "", wert: str = "") -> dict:
    """Schreibgeschützte Vorschau: Abschnitte mit Fundstelle; die gesuchte Stelle wird markiert (mit Kontext).
    Excel: Blatt/Zeile/Zelle, Word: Absatz/Tabelle/Kopfzeile, PDF/Scan: Seite/Zeile, Text/CSV: Zeile."""
    p, name = quelldatei(audit_id, sha)
    roh = p.read_bytes()
    try:
        dok = imp_lesen.lesen(name, roh)
    except imp_lesen.LeseFehler as e:
        return {"name": name, "fehler": e.ursache, "abschnitte": []}
    out = {"name": name, "format": dok["format"], "weg": dok.get("weg"), "ort": ort, "abschnitte": [], "genauigkeit": "exakt"}
    ziel = _ort_index(dok, ort)
    if ziel is None:
        ziel = _text_index(dok, wert, ort)
    if ziel is None and (ort or wert):
        out["genauigkeit"] = "grob"
    for i, x in enumerate(dok["abschnitte"]):
        out["abschnitte"].append({"i": i, "ort": x["ort"], "text": x["text"][:2000], "treffer": i == ziel, "ocr": x.get("genauigkeit") == "ocr"})
    out["ziel"] = ziel
    if dok.get("lese_format") in ("xlsx", "xlsm") and ort:
        out["excel"] = _excel_ausschnitt(dok["roh_lesbar"], ort)
    return out


def _text_index(dok: dict, wert: str, ort: str):
    """Fundstellen wie „Anschrift Kunde“ sind sprechend statt positionsgenau: dann den Abschnitt mit dem Wert
    (Ziffern-/Leerzeichen-tolerant), sonst mit dem Stichwort aus der Fundstelle markieren."""
    norm = lambda t: re.sub(r"\s+", " ", str(t or "")).strip().lower()
    w = norm(wert)
    if len(w) >= 2:
        for i, x in enumerate(dok["abschnitte"]):
            if w in norm(x["text"]):
                return i
        wz = re.sub(r"\D", "", w)
        if len(wz) >= 5:
            for i, x in enumerate(dok["abschnitte"]):
                if wz in re.sub(r"\D", "", x["text"]):
                    return i
    for stich in re.findall(r"„([^“]{3,})“", ort or "") or [ort or ""]:
        st = norm(stich)
        if len(st) >= 4:
            for i, x in enumerate(dok["abschnitte"]):
                if st in norm(x["text"]):
                    return i
    return None


def _ort_index(dok: dict, ort: str):
    if not ort:
        return None
    o = ort.lower()
    for i, x in enumerate(dok["abschnitte"]):
        if x["ort"].lower() == o:
            return i
    m = re.search(r"blatt „([^“]+)“, zelle ([A-Z]+)(\d+)", ort, re.I) or re.search(r"^(.+?)!([A-Z]+)(\d+)$", ort)
    if m:
        for i, x in enumerate(dok["abschnitte"]):
            if f"blatt „{m.group(1).lower()}“, zeile {m.group(3)} " in x["ort"].lower():
                return i
    m = re.search(r"tabelle (\d+), zeile (\d+)", o)
    if m:
        for i, x in enumerate(dok["abschnitte"]):
            if x["ort"].lower().startswith(f"tabelle {m.group(1)}, zeile {m.group(2)}"):
                return i
    m = re.search(r"seite (\d+)", o)
    if m:
        for i, x in enumerate(dok["abschnitte"]):
            if x["ort"].lower().startswith(f"seite {m.group(1)},"):
                return i
    m = re.search(r"zeile (\d+)", o)
    if m:
        for i, x in enumerate(dok["abschnitte"]):
            if x["ort"].lower() == f"zeile {m.group(1)}":
                return i
    return None


def _excel_ausschnitt(roh: bytes, ort: str) -> dict | None:
    """Blatt und Zellbereich um die Fundstelle (±4 Zeilen, ±3 Spalten), die Zelle markiert."""
    m = re.search(r"blatt „([^“]+)“, zelle ([A-Z]+)(\d+)", ort, re.I) or re.search(r"^(.+?)!([A-Z]+)(\d+)$", ort)
    if not m:
        return None
    import openpyxl
    from openpyxl.utils import column_index_from_string
    from .extract import _col
    wb = openpyxl.load_workbook(__import__("io").BytesIO(roh), data_only=True, read_only=True)
    if m.group(1) not in wb.sheetnames:
        return None
    ws = wb[m.group(1)]
    c0, r0 = column_index_from_string(m.group(2).upper()), int(m.group(3))
    zeilen = []
    for r in range(max(1, r0 - 4), r0 + 5):
        zeilen.append({"nr": r, "zellen": [{"ref": f"{_col(c - 1)}{r}", "wert": imp_lesen._xl_text(ws.cell(row=r, column=c).value)
                                            if ws.cell(row=r, column=c).value is not None else "", "treffer": (r == r0 and c == c0)}
                                           for c in range(max(1, c0 - 3), c0 + 4)]})
    return {"blatt": m.group(1), "zelle": f"{m.group(2).upper()}{r0}", "spalten": [_col(c - 1) for c in range(max(1, c0 - 3), c0 + 4)], "zeilen": zeilen}


def plan_ziel(audit_id: str, datei: str = "", session: str = "", zeile: str = "") -> dict:
    """Planungssession zu einer Fundstelle (Datei + Session-ID oder Excel-Zeile) – für „Zum Ziel“."""
    for t in planung.tage(audit_id):
        for i, z in enumerate(t.get("zeilen") or []):
            imp = z.get("import") or {}
            if datei and imp.get("datei") != datei:
                continue
            if (session and (imp.get("session_id") == session or str(imp.get("zeile")) == session or imp.get("nr") == session)) or \
                    (zeile and str(imp.get("zeile")) == str(zeile)):
                return {"tag": t["_id"], "i": i, "stufe1": bool(t.get("stufe1")), "datum": t.get("datum"), "uid": z.get("uid")}
    return {}


# ------------------------------------------------------------------ Nachziehen vorhandener Audits (Ben, 17.12.2026)

LUECKEN_MARKE = ".import_luecken_20261217f"   # f: ZE aus der Beauftragung; e: Stunden je Standard der Beauftragung neu gelesen; d: Standortzeiten aus der Kalkulation; b: weitere Überschriften, ungültige Datumswerte; c: Überschriften auch manuell, Standard aus Kalkulation


def luecken_nachziehen(audit_id: str) -> dict:
    """Für ein vorhandenes Audit:
    1. als Wert übernommene Überschriften (z. B. Standard 1 „Norm“, Standort „Strasse“ aus A00F100) entfernen –
       nur, wenn der Wert aus einer Quelldatei stammt;
    2. leere Felder aus den abgelegten Arbeitskopien früherer Importe mit den neuen Regeln füllen
       (ZE = Servicemeldung, Auditart aus englischen Positionen, Standards „ISMS“/„BNetzA1b“, V/N englisch);
    3. leere Audit von/bis (Stufe 1 getrennt) aus erstem/letztem Tag der Auditplanung.
    Vorhandene Eingaben bleiben unangetastet; abweichende Angaben erscheinen wie gewohnt als Konflikt."""
    kopf = _kopfwoerter()
    erg = {"entfernt": [], "gefuellt": [], "konflikte": []}
    with audits.audit_lock(audit_id):
        with db.tx() as con:
            r = con.execute("SELECT stammdaten, quellen, kandidaten FROM audits WHERE id=?", (audit_id,)).fetchone()
            if not r:
                return erg
            sd, qu, ka = db.pj(r["stammdaten"], {}), db.pj(r["quellen"], {}), db.pj(r["kandidaten"], [])
            fm = audits.fields()
            ka_neu = [k for k in ka if not (isinstance(k, dict) and (ist_ueberschrift(k.get("wert"), kopf) or (
                fm.get(k.get("feld"), {}).get("typ") == "datum" and k.get("wert") and not wordsync.parse_date(str(k["wert"])))))]
            for feld, q in list(qu.items()):
                if isinstance(q, dict) and q.get("datei") and ist_ueberschrift(sd.get(feld), kopf) \
                        and str(sd.get(feld)) not in (audits.fields().get(feld, {}).get("optionen") or []):
                    erg["entfernt"].append({"feld": feld, "wert": sd.get(feld), "datei": q.get("datei")})
                    sd[feld] = ""
                    qu.pop(feld, None)
            # Ben (17.12.2026, Land „Geltungsbereich“): reine Formular-Überschriften sind nie ein Wert – auch nicht,
            # wenn sie über eine Klärung bestätigt wurden (Quelle „manuell“)
            for feld, v in list(sd.items()):
                f = fm.get(feld) or {}
                if isinstance(v, str) and v.strip() and _kopf_norm(v) in KOPFWOERTER and v not in (f.get("optionen") or []) \
                        and f.get("typ") in ("text", "auswahl") and feld in fm:
                    erg["entfernt"].append({"feld": feld, "wert": v, "datei": (qu.get(feld) or {}).get("datei", "")})
                    sd[feld] = str(f.get("vorbelegung") or "")
                    qu.pop(feld, None)
            if erg["entfernt"] or len(ka_neu) != len(ka):
                con.execute("UPDATE audits SET stammdaten=?, quellen=?, kandidaten=?, updated_at=? WHERE id=?",
                            (db.j(sd), db.j(qu), db.j(ka_neu), db.now(), audit_id))
    erg["standards"] = standards_pruefen(audit_id)
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    leer = lambda f: str(sd.get(f) or "").strip() in ("", "---")
    cands = []
    for lauf in laeufe(audit_id):
        if lauf.get("status") != "uebernommen":
            continue
        for d in lauf.get("dateien", []):
            if d.get("ausgeschlossen") or not d.get("kopie") or d.get("status") == "fehler":
                continue
            if (d.get("auditbezug") or {}).get("passt") is False and not d.get("zuordnung_bestaetigt"):
                continue
            p = _ordner(audit_id) / d["kopie"]
            if not p.exists():
                continue
            try:
                neu = _datei_analysieren(audit_id, a, d["name"], p.read_bytes(), d["sha"], d.get("familie_manuell", ""))
            except Exception:
                continue
            for w in neu.get("werte") or []:
                if leer(w["feld"]):
                    cands.append({"feld": w["feld"], "wert": w["wert"], "datei": d["name"], "fundstelle": w.get("fundstelle", "")})
    # Auditzeitraum aus der Planung
    daten = [(_iso_tag(t.get("datum")), bool(t.get("stufe1"))) for t in planung.tage(audit_id) if t.get("zeilen")]
    for w in _plan_zeitraum(daten, "Auditplanung"):
        if leer(w["feld"]) and not any(c["feld"] == w["feld"] for c in cands):
            cands.append({"feld": w["feld"], "wert": w["wert"], "datei": "Auditplanung", "fundstelle": w["fundstelle"]})
    if cands:
        r = audits.apply_candidates(audit_id, cands, [])
        erg["gefuellt"] = r.get("uebernommen", [])
        erg["konflikte"] = r.get("konflikte", [])
    elif erg["entfernt"] and a["phase"] == "angelegt":
        audits.sync_all(audit_id)
    return erg


def _ziffern_nah(a: str, b: str) -> bool:
    """„ISO 21001“ ≈ „ISO 27001“: gleiche Länge, genau eine Ziffer anders (typischer Lesefehler 7 ↔ 1)."""
    x, y = re.sub(r"\D", "", a), re.sub(r"\D", "", b)
    return len(x) == len(y) >= 4 and sum(1 for i, j in zip(x, y) if i != j) == 1


def standards_pruefen(audit_id: str) -> list[dict]:
    """Ben (17.12.2026): „ISO 21001“ stand als Standard 1, obwohl Kalkulation und Beauftragung ISO 27001 nennen.
    Ein Standard aus einer Quelldatei, der nur in einer Ziffer von einem Standard der Kalkulation abweicht und selbst
    nicht in der Kalkulation steht, wird durch den der Kalkulation ersetzt (Lesefehler)."""
    from . import tnc_kalkulation
    k = tnc_kalkulation.gespeichert(audit_id)
    if not k:
        return []
    soll = {z["standard"] for z in k["daten"].get("zertifikate") or [] if z.get("standard")}
    soll |= {s["standard"] for j in k["daten"].get("jahre") or [] for s in j.get("standards") or [] if s.get("standard")}
    a = audits.get_audit(audit_id)
    sd, qu = a["stammdaten"], a["quellen"]
    werte, out = {}, []
    for i in range(1, 5):
        v = str(sd.get(f"Standard{i}") or "")
        if not v or v in soll or (qu.get(f"Standard{i}") or {}).get("manuell") and not (qu.get(f"Standard{i}") or {}).get("datei"):
            continue
        treffer = [x for x in soll if _ziffern_nah(v, x) and x not in [sd.get(f"Standard{j}") for j in range(1, 5)]]
        if len(treffer) == 1:
            werte[f"Standard{i}"] = treffer[0]
            out.append({"feld": f"Standard{i}", "alt": v, "neu": treffer[0]})
    if werte:
        audits.update_stammdaten(audit_id, werte)
    return out


ZEITFELD = re.compile(r"Beauftragt_(Audit|VN|S1)[1-4]$")


def beauftragung_korrigieren(audit_id: str) -> list[dict]:
    """Ben (17.12.2026, Iberdrola): Beauftragt_Audit1 stand auf 53 h (Gesamtzeit aller Positionen), richtig sind 34 h
    – ein älterer Lesestand der Beauftragung hatte die Positionen ohne erkannten Standard (BNetzA, BSI-KritisV) dem
    ersten Standard zugeschlagen. Stunden je Standard, die aus einer Beauftragung stammen und nicht von Hand geändert
    wurden, werden mit dem heutigen Lesestand derselben Datei neu bestimmt; ohne Arbeitskopie hilft die Kalkulation,
    wenn die Summe je Standard sonst größer ist als die Gesamtauditzeit der Beauftragung."""
    a = audits.get_audit(audit_id)
    sd, qu = a["stammdaten"], a["quellen"]
    betroffen = {f: q for f, q in qu.items() if ZEITFELD.match(f) and isinstance(q, dict) and q.get("datei")
                 and re.search(r"beauftragung", str(q.get("datei")), re.I) and str(sd.get(f) or "") == str(q.get("wert") or "")}
    if not betroffen:
        return []
    neu = {}
    for lauf in laeufe(audit_id):
        for d in lauf.get("dateien", []):
            if d.get("familie") != "tnc_beauftragung" or not d.get("kopie"):
                continue
            p = _ordner(audit_id) / d["kopie"]
            if not p.exists():
                continue
            try:
                w = _datei_analysieren(audit_id, a, d["name"], p.read_bytes(), d["sha"], d.get("familie_manuell", ""))
            except Exception:
                continue
            for x in w.get("werte") or []:
                if x["feld"] in betroffen and betroffen[x["feld"]].get("datei") == d["name"]:
                    neu[x["feld"]] = (str(x["wert"]), d["name"], x.get("fundstelle", ""))
    if not neu:   # ohne Arbeitskopie: Kalkulation, aber nur bei widersprüchlicher Beauftragung
        from . import tnc_kalkulation
        k = tnc_kalkulation.gespeichert(audit_id)
        num = tnc_kalkulation._num
        ges = num(sd.get("Beauftragt_Auditzeit"))
        summe = sum(num(sd.get(f"Beauftragt_Audit{i}")) or 0 for i in range(1, 5))
        if k and ges is not None and summe > ges + 0.01:
            for z in tnc_kalkulation.gegenueberstellung(audit_id, k["daten"], sd)["zeilen"]:
                for art, kk in (("Audit", "k_audit"), ("VN", "k_vn")):
                    f = f"Beauftragt_{art}{z['feld']}"
                    if z["feld"] and f in betroffen and z[kk] is not None:
                        neu[f] = (tnc_kalkulation._h(z[kk]), k["datei"], f"Kalkulation {z['name']} (Beauftragung widersprüchlich)")
    out = []
    with audits.audit_lock(audit_id):
        with db.tx() as con:
            r = con.execute("SELECT stammdaten, quellen FROM audits WHERE id=?", (audit_id,)).fetchone()
            sd2, qu2 = db.pj(r["stammdaten"], {}), db.pj(r["quellen"], {})
            for f, (w, datei, wo) in neu.items():
                alt = str(sd2.get(f) or "")
                a_n, w_n = _zahl_de(alt), _zahl_de(w)
                if a_n is not None and w_n is not None and abs(a_n - w_n) < 0.01:
                    continue
                sd2[f] = w
                qu2[f] = {"wert": w, "datei": datei, "fundstelle": wo, "konflikt": False,
                          "korrigiert": {"vorher": alt, "zeit": db.now()}}
                out.append({"feld": f, "alt": alt, "neu": w, "datei": datei})
            if out:
                con.execute("UPDATE audits SET stammdaten=?, quellen=?, updated_at=? WHERE id=?",
                            (db.j(sd2), db.j(qu2), db.now(), audit_id))
    if out and a["phase"] == "angelegt":
        audits.sync_all(audit_id)
    return out


def _zahl_de(v) -> float | None:
    t = str(v or "").strip()
    if not t:
        return None
    try:
        return float(t.replace(".", "").replace(",", ".")) if "," in t else float(t)
    except ValueError:
        return None


def vorrang_korrigieren(audit_id: str) -> list[str]:
    """Ben (17.12.2026, Iberdrola): Die ZE stand auf 30084054 aus einem älteren Auditstammdatenblatt (A00F200_….pdf);
    die Servicemeldung der Beauftragung (30099188) lag nur als Alternative vor. Felder mit maßgeblichem Dokument
    (VORRANG) bekommen den Wert dieses Dokuments – aus den Importläufen oder aus den gespeicherten Alternativen."""
    a = audits.get_audit(audit_id)
    sd, qu = a["stammdaten"], a["quellen"]
    neu = {}
    for feld, fam in VORRANG.items():
        treffer = []
        for lauf in laeufe(audit_id):
            for d in lauf.get("dateien", []):
                if d.get("familie") == fam and not d.get("ausgeschlossen"):
                    treffer += [(str(w["wert"]), d["name"], w.get("fundstelle", "")) for w in d.get("werte") or [] if w.get("feld") == feld and w.get("wert")]
        if not treffer and fam == "tnc_beauftragung":
            q = qu.get(feld) or {}
            for x in [q] + list(q.get("alternativen") or []):
                if x.get("wert") and re.search(r"beauftragung", str(x.get("datei") or ""), re.I):
                    treffer.append((str(x["wert"]), x["datei"], x.get("fundstelle", "")))
        if not treffer:
            continue
        w = treffer[-1]   # jüngster Lesestand
        q = qu.get(feld) or {}
        if str(sd.get(feld) or "") != w[0] and not q.get("manuell"):
            neu[feld] = w
    out = _vorrang_schreiben(audit_id, neu)
    if out and a["phase"] == "angelegt":
        audits.sync_all(audit_id)
    return out


def luecken_nachziehen_alle() -> dict:
    """Einmalig beim Start: alle vorhandenen Audits nachziehen (Marke im Datenordner)."""
    marke = config.data_dir() / LUECKEN_MARKE
    if marke.exists():
        return {}
    out = {}
    for r in db.conn().execute("SELECT id FROM audits").fetchall():
        try:
            e = luecken_nachziehen(r["id"])
            from . import tnc_kalkulation
            tnc_kalkulation.zeiten_nachziehen(r["id"])
            beauftragung_korrigieren(r["id"])
            vorrang_korrigieren(r["id"])
            if e["entfernt"] or e["gefuellt"]:
                out[r["id"]] = e
        except Exception as ex:   # Start nicht blockieren
            out[r["id"]] = {"fehler": str(ex)}
    marke.write_text(db.now())
    return out
