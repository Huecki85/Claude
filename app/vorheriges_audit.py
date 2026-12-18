"""Unterlagen vorheriger Audits im Audittrail (Ben, 18.12.2026).

Ben legt im Reiter „Audittrail“ einen ganzen Ordner mit den Unterlagen eines früheren Audits ab (Auditbericht,
Nichtkonformitäten, Notizen, Pläne, Nachweise …). Die App fragt nach dem Auditjahr, weil auch ältere Jahre abgelegt
werden. Der Ordner wird im Auditordner unter „Vorherige Audits/<Jahr>/“ gespeichert (Workaround, um alte Audits nach und
nach in die App zu überführen). Alle lesbaren Unterlagen werden analysiert; die Erkenntnisse kommen als offene
Prüfpunkte bzw. Inkonsistenzen mit Fundstelle in die passende Session des aktuellen Audittrails. Gesetzliche,
normative und sonstige Änderungen seit dem damaligen Audit werden zu Fragen in der passenden Session.

Items: atvorjahr (je Jahr: Ordnername, Dateien, Stand der Analyse). Analysierbare Dateien sind zusätzlich atdokument
(phase „vorheriges“, status „ausgewertet“) – so funktionieren Fundstellen, Textansicht und Seitenbild wie bei den
Dokumenten der Organisation. Die Befunde tragen quelle „vorheriges“ und jahr; die Änderungsfragen sind atfrage mit
quelle „aenderung“ und jahr.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
from datetime import date, datetime
from pathlib import Path, PurePosixPath

from . import audits, audittrail, config, db, eigennotizen, fortschritt, ki, planung

ORDNER = audits.VORHERIGE_AUDITS
VORHERIGES = audittrail.VORHERIGES
Z_UNTERLAGEN, Z_AENDERUNGEN = "audittrail_vorherige", "audittrail_aenderungen"

UNTERLAGEN_STANDARD = (
    "Die Unterlagen stammen aus einem früheren Audit derselben Organisation (Auditbericht, Nichtkonformitäten, Notizen, "
    "Auditplan, Nachweise, Korrespondenz). Leite daraus ab, was im aktuellen Audit geprüft oder nachgefragt werden muss: "
    "Nichtkonformitäten und deren Korrekturmaßnahmen (Wirksamkeit verifizieren), Verbesserungspotenziale, Empfehlungen und "
    "Hinweise (wurden sie aufgegriffen?), damals angekündigte Maßnahmen, Projekte oder Termine, wiederkehrende "
    "Schwachstellen, Stichproben bzw. Bereiche, die damals nicht oder nur eingeschränkt geprüft wurden, Veränderungen der "
    "Organisation (Geltungsbereich, Standorte, Mitarbeiterzahl, Dienstleister, IT-Systeme). Widersprüche zu den aktuellen "
    "Stammdaten sind Inkonsistenzen. Positive Aspekte und rein formale Angaben werden nicht übernommen.")
AENDERUNGEN_STANDARD = (
    "Nenne die gesetzlichen, normativen und sonstigen regulatorischen Änderungen, die seit dem angegebenen Audit in Kraft "
    "getreten, veröffentlicht oder anwendbar geworden sind und für die auditierten Standards, die Branche und den "
    "Geltungsbereich der Organisation relevant sind (z. B. neue Normausgaben und Amendments, Übergangsfristen, "
    "NIS-2/BSIG, IT-Sicherheitskataloge der Bundesnetzagentur, EnWG, DSGVO-Rechtsprechung, DORA, Cyber Resilience Act, "
    "KI-Verordnung, Vorgaben der Zertifizierungsstelle). Formuliere je Änderung eine neutrale Auditfrage, wie die "
    "Organisation die Änderung berücksichtigt hat. Nenne nur Änderungen, die du sicher kennst, mit Datum.")

# Fallback ohne KI (Stand 18.12.2026). standards: Teile der Standardbezeichnung, für die der Eintrag gilt ("*" = alle).
AENDERUNGEN_KATALOG = [
    {"datum": "2022-10-25", "titel": "ISO/IEC 27001:2022 veröffentlicht", "art": "norm", "standards": ["27001"],
     "normbezug": "ISO 27001 6.1.3", "frage": "Wie wurde die Umstellung auf ISO/IEC 27001:2022 (neue Anhang-A-Controls, "
     "Erklärung zur Anwendbarkeit, 6.3 Planung von Änderungen) umgesetzt? Bitte die aktuelle SoA zeigen."},
    {"datum": "2024-02-23", "titel": "ISO/IEC 27001:2022/Amd 1:2024 (Klimawandel)", "art": "norm", "standards": ["27001", "27019", "27017", "27018", "ITSiKat"],
     "normbezug": "ISO 27001 4.1", "frage": "Wie hat die Organisation bewertet, ob der Klimawandel ein relevantes Thema "
     "ist (4.1) und ob interessierte Parteien Anforderungen zum Klimawandel haben (4.2)?"},
    {"datum": "2024-10-01", "titel": "ISO/IEC 27019:2024 veröffentlicht", "art": "norm", "standards": ["27019", "ITSiKat"],
     "normbezug": "ISO 27001 6.1.3", "frage": "Wie wurden die Maßnahmen der ISO/IEC 27019:2024 in die Erklärung zur "
     "Anwendbarkeit übernommen (neue Nummerierung, entfallene und neue Maßnahmen)?"},
    {"datum": "2025-05-07", "titel": "IT-Sicherheitskataloge der Bundesnetzagentur aktualisiert", "art": "gesetz", "standards": ["ITSiKat"],
     "normbezug": "ISO 27001 4.2", "frage": "Wie wurden die geänderten Anforderungen der aktualisierten IT-Sicherheitskataloge "
     "der Bundesnetzagentur (§ 11 Abs. 1a/1b EnWG) bewertet und umgesetzt?"},
    {"datum": "2025-10-31", "titel": "Ende der Übergangsfrist ISO/IEC 27001:2013", "art": "norm", "standards": ["27001"],
     "normbezug": "ISO 27001 6.1.3", "frage": "Ist das ISMS vollständig nach ISO/IEC 27001:2022 umgestellt (Zertifikate nach "
     "der Fassung 2013 sind seit 31.10.2025 ungültig)?"},
    {"datum": "2025-12-06", "titel": "NIS2-Umsetzungsgesetz (neues BSIG) in Kraft", "art": "gesetz", "standards": ["*"],
     "normbezug": "ISO 27001 4.2", "frage": "Hat die Organisation geprüft, ob sie nach dem neuen BSIG (NIS2UmsuCG) eine "
     "wichtige oder besonders wichtige Einrichtung ist? Wie sind Registrierung, Meldepflichten, Risikomanagementmaßnahmen "
     "und die Schulung der Geschäftsleitung umgesetzt?"},
    {"datum": "2024-12-10", "titel": "Cyber Resilience Act in Kraft (Meldepflichten ab 11.09.2026)", "art": "gesetz", "standards": ["*"],
     "normbezug": "ISO 27001 4.2", "frage": "Stellt die Organisation Produkte mit digitalen Elementen her oder bringt sie in "
     "Verkehr? Falls ja: Wie werden die Melde- und Sicherheitspflichten des Cyber Resilience Act berücksichtigt?"},
]

SCHEMA_AENDERUNGEN = ki._obj({"aenderungen": {"type": "array", "items": ki._obj({
    "titel": ki._S, "art": ki._S, "datum": ki._S, "sachverhalt": ki._S, "quelle": ki._S, "frage": ki._S,
    "normbezug": ki._S, "session": ki._S})}})


def _items(audit_id: str, kind: str) -> list[dict]:
    return planung._items(audit_id, kind)


def _jahr(j) -> str:
    j = str(j or "").strip()
    if not re.fullmatch(r"(19|20)\d\d", j):
        raise audits.Fehler("Bitte ein Auditjahr mit vier Ziffern angeben (z. B. 2024).")
    return j


def _rel(rel: str) -> PurePosixPath:
    """Relativer Pfad im abgelegten Ordner – ohne „..“, ohne absolute Teile, ohne versteckte Dateien."""
    teile = [t for t in re.split(r"[\\/]+", str(rel or "")) if t not in ("", ".", "..")]
    teile = [re.sub(r'[\x00-\x1f:*?"<>|]', "_", t).strip() or "_" for t in teile]
    if not teile:
        raise audits.Fehler("Dateiname fehlt.")
    return PurePosixPath(*teile)


def _datenordner(audit_id: str, jahr: str) -> Path:
    p = audittrail.ordner(audit_id) / "vorherige" / jahr / "dateien"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _eintrag_jahr(audit_id: str, jahr: str) -> dict | None:
    return next((x for x in _items(audit_id, "atvorjahr") if str(x.get("jahr")) == jahr), None)


def _ohne_id(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def _versteckt(rel: PurePosixPath) -> bool:
    return any(t.startswith(".") or t.startswith("~$") or t in ("Thumbs.db", "desktop.ini", "__MACOSX") for t in rel.parts)


# ------------------------------------------------------------------ Ablage

def ablegen(audit_id: str, jahr: str, dateien: list[dict], ordnername: str = "") -> dict:
    """Dateien eines abgelegten Ordners speichern (wird je Datei bzw. in kleinen Paketen aufgerufen).
    dateien: [{name|rel, daten (base64)}]. Nichts wird überschrieben; bytegleiche Dateien desselben Jahres entfallen."""
    jahr = _jahr(jahr)
    audits.get_audit(audit_id)
    e = _eintrag_jahr(audit_id, jahr)
    if not e:
        iid = eigennotizen._neu(audit_id, "atvorjahr", {"jahr": jahr, "ordner": ordnername, "dateien": [], "abgelegt": db.now(),
                                                       "status": "neu"})
        e = eigennotizen._eintrag(audit_id, iid, "atvorjahr")
    elif ordnername and ordnername not in str(e.get("ordner") or "").split(" · "):
        e["ordner"] = " · ".join(x for x in (e.get("ordner"), ordnername) if x)
    vorhanden = {f.get("sha256") for f in e.get("dateien") or []}
    neu, doppelt, uebersprungen = [], [], []
    for f in dateien:
        rel = _rel(f.get("rel") or f.get("name") or "")
        if _versteckt(rel):
            uebersprungen.append(rel.as_posix())
            continue
        roh = base64.b64decode(f.get("daten") or "")
        h = hashlib.sha256(roh).hexdigest()
        if h in vorhanden:
            doppelt.append(rel.as_posix())
            continue
        ziel = _frei(_datenordner(audit_id, jahr) / rel)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        with open(ziel, "xb") as fh:
            fh.write(roh)
        rel_daten = ziel.relative_to(audittrail.ordner(audit_id)).as_posix()
        rel_neu = ziel.relative_to(_datenordner(audit_id, jahr)).as_posix()
        eintrag = {"rel": rel_neu, "sha256": h, "groesse": len(roh), "dok": None}
        if rel.suffix.lower() in audittrail.ENDUNGEN:
            eintrag["dok"] = eigennotizen._neu(audit_id, "atdokument", {
                "name": f"{jahr}: {rel_neu}", "datei": rel_daten, "abgelegt": db.now(), "sha256": h, "phase": VORHERIGES,
                "jahr": jahr, "status": "neu"})
        e.setdefault("dateien", []).append(eintrag)
        vorhanden.add(h)
        neu.append(rel_neu)
    e["status"] = "neu" if neu else e.get("status", "neu")
    eigennotizen._speichern(audit_id, e["_id"], _ohne_id(e))
    kopiert = in_auditordner(audit_id, jahr)
    return {"jahr": jahr, "neu": neu, "doppelt": doppelt, "uebersprungen": uebersprungen, "im_auditordner": kopiert}


def _frei(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        q = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not q.exists():
            return q
        i += 1


def auditordner_ziel(a: dict, jahr: str) -> Path | None:
    f = audits.audit_folder(a)
    return f / ORDNER / jahr if f and f.exists() else None


def in_auditordner(audit_id: str, jahr: str) -> int | None:
    """Dateien in den Auditordner „Vorherige Audits/<Jahr>/“ kopieren (sobald es ihn gibt). Vorhandene Dateien werden nie
    überschrieben: gleicher Inhalt → nichts tun, anderer Inhalt → „Name (2).ext“. Gibt die Zahl kopierter Dateien zurück,
    None ohne Auditordner."""
    a = audits.get_audit(audit_id)
    ziel = auditordner_ziel(a, jahr)
    e = _eintrag_jahr(audit_id, jahr)
    if ziel is None or not e:
        return None
    n, geaendert = 0, False
    quelle = _datenordner(audit_id, jahr)
    for f in e.get("dateien") or []:
        if f.get("im_auditordner"):
            continue
        src = quelle / f["rel"]
        if not src.is_file():
            continue
        dst = ziel / f["rel"]
        if dst.is_file() and hashlib.sha256(dst.read_bytes()).hexdigest() == f.get("sha256"):
            f["im_auditordner"] = dst.relative_to(audits.audit_folder(a)).as_posix()
            geaendert = True
            continue
        dst = _frei(dst)
        dst.parent.mkdir(parents=True, exist_ok=True)
        with open(src, "rb") as fi, open(dst, "xb") as fo:
            shutil.copyfileobj(fi, fo)
        f["im_auditordner"] = dst.relative_to(audits.audit_folder(a)).as_posix()
        n += 1
        geaendert = True
    if geaendert:
        eigennotizen._speichern(audit_id, e["_id"], _ohne_id(e))
    return n


def entfernen(audit_id: str, jahr: str) -> dict:
    """Jahr aus dem Audittrail entfernen: Dokumente und unbearbeitete Befunde/Fragen dieses Jahres entfallen (Dateien im
    Datenordner wandern nach „entfernt“). Die Kopie im Auditordner bleibt unangetastet."""
    jahr = _jahr(jahr)
    e = _eintrag_jahr(audit_id, jahr)
    if not e:
        raise audits.Fehler(f"Für {jahr} ist nichts abgelegt.", 404)
    doks = [d for d in _items(audit_id, "atdokument") if d.get("phase") == VORHERIGES and str(d.get("jahr")) == jahr]
    ids = {str(d["_id"]) for d in doks}
    weg = eigennotizen.ordner(audit_id) / "entfernt" / datetime.now().strftime("%Y%m%d-%H%M%S")
    for d in doks:   # zwischengespeicherte Texte mitnehmen
        p = audittrail._stellen_datei(audit_id, d)
        if p.is_file():
            weg.mkdir(parents=True, exist_ok=True)
            db.verschieben(audit_id, p, weg / p.name)
    with db.tx() as con:
        for b in _items(audit_id, "atbefund"):   # in Feststellungen umgewandelte und bearbeitete bleiben
            if str(b.get("dokument")) in ids and b.get("status", "offen") == "offen" and not b.get("notiz"):
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (b["_id"], audit_id))
        for d in doks:
            con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (d["_id"], audit_id))
        for f in _items(audit_id, "atfrage"):
            if f.get("quelle") == "aenderung" and str(f.get("jahr")) == jahr and f.get("status", "offen") == "offen" \
                    and not f.get("bearbeitet"):
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (f["_id"], audit_id))
        con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (e["_id"], audit_id))
        db.log(con, audit_id, "Audittrail: vorheriges Audit entfernt", jahr)
    rest = audittrail.ordner(audit_id) / "vorherige" / jahr
    if rest.is_dir():
        weg.mkdir(parents=True, exist_ok=True)
        db.verschieben(audit_id, rest, weg / f"vorheriges_audit_{jahr}")
    return {"ok": True}


# ------------------------------------------------------------------ Analyse

_NC = re.compile(r"(?i)\b(nicht\s*konformit\w*|nichtkonformit\w*|abweichung\w*|non[- ]?conformit\w*|\bNC\s?\d|haupt-?\s*abweichung|neben-?\s*abweichung)")
_VP = re.compile(r"(?i)\b(verbesserungspotenzial\w*|verbesserungspotential\w*|empfehlung\w*|hinweis(?:e)? für das nächste audit|"
                 r"opportunit(?:y|ies) for improvement|\bOFI\b|im nächsten audit|beim nächsten audit|nachweis (?:ist|wird) nachzureichen|"
                 r"nachzureichen|bis zum nächsten audit|geplant|angekündigt|vorgesehen)")
_FORMAL = re.compile(r"(?i)^(seite \d+|page \d+|tüv|tnc|dqs|formular|rev\.?\s*\d+|version \d)")


def lokal_auswerten(st: list[dict]) -> list[dict]:
    """Ohne KI: Textstellen zu Nichtkonformitäten, Verbesserungspotenzialen, Empfehlungen und angekündigten Maßnahmen."""
    out, gesehen = [], set()
    for s in st:
        t = re.sub(r"\s+", " ", str(s.get("text") or "")).strip()
        if len(t) < 25 or _FORMAL.match(t):
            continue
        m = _NC.search(t) or _VP.search(t)
        if not m:
            continue
        k = t[:80].lower()
        if k in gesehen:
            continue
        gesehen.add(k)
        nc = bool(_NC.search(t))
        kurz = t if len(t) <= 90 else t[:87].rsplit(" ", 1)[0] + " …"
        out.append({"art": "offen", "titel": ("Nichtkonformität aus vorherigem Audit: " if nc else "Aus vorherigem Audit: ") + kurz,
                    "beschreibung": ("Korrektur und Wirksamkeit der Korrekturmaßnahmen im aktuellen Audit verifizieren."
                                     if nc else "Stand der Umsetzung im aktuellen Audit nachfragen."),
                    "stellen": [s["nr"]], "zitat": t[:300],
                    "frage": ("Wie wurde die damalige Nichtkonformität behoben, und wie wurde die Wirksamkeit der Maßnahmen "
                              "überprüft? Bitte Nachweise zeigen." if nc else
                              "Wie wurde dieser Punkt aus dem vorherigen Audit aufgegriffen und umgesetzt?")})
        if len(out) >= 40:
            break
    return out


def _vorgabe(audit_id: str, jahr: str) -> dict:
    return {"zweck": Z_UNTERLAGEN, "aufgabe": UNTERLAGEN_STANDARD, "status": "ausgewertet", "ohne_feststellung": True,
            "lokal": lokal_auswerten, "zusatz": {"quelle": "vorheriges", "jahr": jahr},
            "einleitung": (f"Das folgende Dokument gehört zu den Unterlagen des Audits {jahr} (vorheriges Audit). Das aktuelle "
                           f"Audit ist {audits.audit_year(audits.get_audit(audit_id)['stammdaten'])}.\n"),
            "artregel": ("Feld art: „offen“ (offener Prüfpunkt für das aktuelle Audit, z. B. NC verifizieren, VP/Empfehlung "
                         "nachfragen, angekündigte Maßnahme prüfen) oder „inkonsistenz“ (Widerspruch zu den aktuellen "
                         "Stammdaten oder zwischen den Unterlagen). Keine neuen Feststellungen. Feld titel beginnt nicht mit "
                         "dem Jahr. ")}


def analysieren(audit_id: str, jahr: str) -> dict:
    """Alle Unterlagen des Jahres auswerten, danach die Änderungen seit dem damaligen Audit ermitteln."""
    jahr = _jahr(jahr)
    e = _eintrag_jahr(audit_id, jahr)
    if not e:
        raise audits.Fehler(f"Für {jahr} sind keine Unterlagen abgelegt.", 404)
    doks = [d for d in _items(audit_id, "atdokument") if d.get("phase") == VORHERIGES and str(d.get("jahr")) == jahr]
    n, fehler, modus = 0, [], "stichwort"
    vg = _vorgabe(audit_id, jahr)
    for i, d in enumerate(doks, 1):
        fortschritt.praefix(f"Audit {jahr}, Unterlage {i} von {len(doks)}: ")
        try:
            r = audittrail.pruefen(audit_id, d["_id"], bereinigen=False, vorgabe=vg)
            n += r["befunde"]
            modus = r["modus"]
        except audits.Fehler as ex:
            fehler.append(f"{d['name']}: {ex}")
        except Exception as ex:   # unlesbare Datei darf den Lauf nicht abbrechen
            fehler.append(f"{d['name']}: {ex}")
    fortschritt.praefix("")
    audittrail._dubletten(audit_id)
    fortschritt.melden(f"Änderungen seit {jahr} werden ermittelt …")
    try:
        ae = aenderungen(audit_id, jahr)
    except audits.Fehler as ex:
        ae = {"fragen": 0, "modus": "", "hinweis": str(ex)}
    e = _eintrag_jahr(audit_id, jahr)
    e.update(status="analysiert", analysiert_am=db.now(), modus=modus, befunde=n, aenderungen=ae["fragen"],
             aenderungen_modus=ae.get("modus"), fehler=fehler[:20])
    eigennotizen._speichern(audit_id, e["_id"], _ohne_id(e))
    return {"jahr": jahr, "dokumente": len(doks), "befunde": n, "modus": modus, "aenderungen": ae["fragen"],
            "aenderungen_modus": ae.get("modus"), "hinweis": ae.get("hinweis", ""), "fehler": fehler,
            "nicht_lesbar": len(e.get("dateien") or []) - len(doks)}


def _passt_standard(eintrag: dict, standards: list[str]) -> bool:
    s = eintrag.get("standards") or ["*"]
    if "*" in s:
        return True
    text = " ".join(standards).lower().replace(" ", "")
    return any(x.lower().replace(" ", "") in text for x in s)


def katalog(jahr: str, standards: list[str]) -> list[dict]:
    ab = f"{jahr}-01-01"
    eigene = (config.load().get("regelwerk_aenderungen") or [])
    return [x for x in AENDERUNGEN_KATALOG + [x for x in eigene if isinstance(x, dict)]
            if str(x.get("datum") or "") >= ab and str(x.get("datum") or "") <= date.today().isoformat() and _passt_standard(x, standards)]


def _zusammenfassung(audit_id: str, jahr: str) -> str:
    """Kurzfassung der Erkenntnisse aus den Unterlagen (für den Abgleich „sonstige Änderungen“)."""
    zeilen = [f"- {b.get('titel')}: {b.get('beschreibung') or ''}"[:300] for b in _items(audit_id, "atbefund")
              if b.get("quelle") == "vorheriges" and str(b.get("jahr")) == jahr and b.get("status") != "geloescht"]
    return "\n".join(zeilen[:60])


def aenderungen(audit_id: str, jahr: str) -> dict:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    ss = audittrail.sessions(audit_id, sd)
    ab = audittrail.abschluss_sessions(audit_id, sd)
    std = planung.standards(sd)
    st = ki.status(Z_AENDERUNGEN)
    liste, modus, hinweis = [], "katalog", ""
    if st["bereit"]:
        modus = st["anbieter"]
        sess = [{"id": s["id"], "session": s.get("nr"), "thema": s.get("thema"), "norm": s.get("norm") or ""} for s in ss]
        p = ("STAMMDATEN DES AKTUELLEN AUDITS\n" + audittrail._kontext(sd)
             + f"\n\nAuditierte Standards: {', '.join(std) or '–'}\nVorheriges Audit: {jahr}. Aktuelles Audit: "
             f"{audits.audit_year(sd)}. Heute: {date.today().isoformat()}.\n"
             + (f"\nERKENNTNISSE AUS DEN UNTERLAGEN DES AUDITS {jahr}\n{_zusammenfassung(audit_id, jahr)}\n" if _zusammenfassung(audit_id, jahr) else "")
             + "\nSessions (id, Nr., Thema, Normkapitel/Controls):\n" + json.dumps(sess, ensure_ascii=False)
             + "\n\nAufgabe: " + (ki.prompt(Z_AENDERUNGEN) or AENDERUNGEN_STANDARD) + "\n"
             "Zusätzlich als art „sonstiges“: wesentliche Unterschiede zwischen den Erkenntnissen von damals und den "
             "aktuellen Stammdaten (Geltungsbereich, Standorte, Standards, Mitarbeiterzahl), falls erkennbar.\n"
             "Feld art: „gesetz“, „norm“ oder „sonstiges“. Feld datum: ISO-Datum (Inkrafttreten/Veröffentlichung), sonst leer. "
             "Feld quelle: Fundstelle bzw. Quelle ohne Erfindung. Feld normbezug: Standard + Kapitel/Control, z. B. "
             "„ISO 27001 4.2“. Feld session: id der passenden Session, sonst „allgemein“. Nur Änderungen nach dem "
             f"01.01.{jahr}. Nichts erfinden; im Zweifel weglassen.\n"
             'JSON-Format: {"aenderungen": [{"titel": "...", "art": "...", "datum": "...", "sachverhalt": "...", "quelle": "...", '
             '"frage": "...", "normbezug": "...", "session": "..."}]}')
        try:
            r = ki.frage(ki.system(), p, Z_AENDERUNGEN, SCHEMA_AENDERUNGEN) or {}
            liste = [x for x in r.get("aenderungen") or [] if isinstance(x, dict) and str(x.get("frage") or "").strip()]
        except ki.KiFehler as ex:
            hinweis = f"KI ohne Ergebnis ({ex}); stattdessen der Katalog der App."
            modus = "katalog"
    if modus == "katalog":
        liste = [{**x, "sachverhalt": x.get("titel"), "quelle": "Katalog der App"} for x in katalog(jahr, std)]
    gueltig = {s["id"] for s in ss}
    nrn = {s.get("nr"): s["id"] for s in ss}
    neue = []
    for x in liste:
        sid = str(x.get("session") or "")
        sid = sid if sid in gueltig else nrn.get(sid, audittrail.ALLGEMEIN)
        nb = str(x.get("normbezug") or "").strip()
        sid = audittrail.session_nach_norm({"normbezug": nb}, ss, sid, datetime.now(), ab) if nb else sid
        art = {"gesetz": "Gesetz", "norm": "Norm", "sonstiges": "Sonstiges"}.get(str(x.get("art") or "").lower().strip(), "Änderung")
        datum = str(x.get("datum") or "").strip()
        hinweis_x = f"{art}: {x.get('titel') or ''}" + (f" ({'.'.join(reversed(datum.split('-')))})" if re.fullmatch(r"\d{4}-\d\d-\d\d", datum) else "") \
            + (f" – {x.get('sachverhalt')}" if x.get("sachverhalt") and x.get("sachverhalt") != x.get("titel") else "") \
            + (f" (Quelle: {x.get('quelle')})" if x.get("quelle") else "")
        neue.append({"session": sid, "frage": str(x.get("frage")).strip(), "bezug": nb, "hinweis": hinweis_x})
    # nur die Änderungsfragen dieses Jahres ersetzen (bearbeitete, abgehakte, gelöschte bleiben)
    with db.tx() as con:
        for f in _items(audit_id, "atfrage"):
            if f.get("quelle") == "aenderung" and str(f.get("jahr")) == jahr and f.get("status", "offen") == "offen" \
                    and not f.get("bearbeitet"):
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (f["_id"], audit_id))
    weg = {(f.get("session"), audittrail._k(f.get("frage"))) for f in _items(audit_id, "atfrage")}
    n = 0
    for x in neue:
        if (x["session"], audittrail._k(x["frage"])) in weg:
            continue
        eigennotizen._neu(audit_id, "atfrage", {**x, "quelle": "aenderung", "jahr": jahr, "status": "offen", "am": db.now()})
        weg.add((x["session"], audittrail._k(x["frage"])))
        n += 1
    return {"fragen": n, "modus": modus, "hinweis": hinweis}


# ------------------------------------------------------------------ Übersicht

def uebersicht(audit_id: str) -> list[dict]:
    out = []
    for e in sorted(_items(audit_id, "atvorjahr"), key=lambda x: str(x.get("jahr")), reverse=True):
        try:
            in_auditordner(audit_id, str(e.get("jahr")))   # Auditordner erst später angelegt → jetzt nachziehen
        except (OSError, audits.Fehler):
            pass
        e = _eintrag_jahr(audit_id, str(e.get("jahr"))) or e
        dateien = e.get("dateien") or []
        out.append({"_id": e["_id"], "jahr": e.get("jahr"), "ordner": e.get("ordner") or "", "dateien": len(dateien),
                    "lesbar": sum(1 for f in dateien if f.get("dok")), "im_auditordner": sum(1 for f in dateien if f.get("im_auditordner")),
                    "status": e.get("status"), "analysiert_am": e.get("analysiert_am"), "modus": e.get("modus"),
                    "befunde": e.get("befunde"), "aenderungen": e.get("aenderungen"), "aenderungen_modus": e.get("aenderungen_modus"),
                    "fehler": e.get("fehler") or [], "pfad": f"{ORDNER}/{e.get('jahr')}"})
    return out
