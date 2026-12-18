"""Audittrail (Ben, 15.12.2026) – Reiter für TNC und DQS.

- Fragen je Session des Auditplans, so viele, dass sie die Dauer der Session tragen (etwa eine Frage je 6 Minuten).
  Mit KI (Einsatzfall „audittrail_fragen“) aus Thema, Inhalten, Normbezug, Stammdaten und Recherche; ohne KI aus den
  Inhalten des Themas und den Titeln der verknüpften Controls.
- KI-Recherche zum Unternehmen (Einsatzfall „audittrail_recherche“, Internet nur mit Claude und Haken 🌐): Anlässe
  werden zu Fragen in der passenden Session (Kennzeichen 🔎).
- Dokumente (vor oder während des Audits) werden geprüft (Einsatzfall „audittrail_dokumente“): Feststellungen,
  Inkonsistenzen, offene Prüfpunkte – jeweils mit Fundstelle (Seite/Absatz, wörtliches Zitat). Offene Prüfpunkte
  erscheinen farblich hervorgehoben im Trail der Session. Ein Klick auf die Fundstelle öffnet das Dokument dort.
- Jeder Eintrag lässt sich abhaken (besprochen), löschen (ausgeblendet, kommt beim Neuerstellen nicht wieder) oder in
  eine Feststellung umwandeln (über einen validierten Vorschlag wie bei „Meine Notizen“).

Items: atfrage, atdokument, atbefund, atrecherche (alle je audit_id).
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import shutil
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from . import audits, bericht, config, db, eigennotizen, fortschritt, ki, normkatalog, planung

ENDUNGEN = (".pdf", ".docx", ".xlsx", ".txt", ".md", ".csv", ".rtf", ".odt", ".pages", ".doc", ".html", ".htm", ".json")
MIN_JE_FRAGE = 6
ARTEN = {"feststellung": "Feststellung", "inkonsistenz": "Inkonsistenz", "offen": "Offener Prüfpunkt"}
Z_FRAGEN, Z_RECHERCHE, Z_DOKUMENTE = "audittrail_fragen", "audittrail_recherche", "audittrail_dokumente"
ALLGEMEIN = eigennotizen.ALLGEMEIN
VORHERIGES = "vorheriges"   # Phase der Dokumente aus vorherigen Audits (app/vorheriges_audit.py)


def _items(audit_id: str, kind: str) -> list[dict]:
    return planung._items(audit_id, kind)


def _ohne_id(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def ordner(audit_id: str) -> Path:
    p = eigennotizen.ordner(audit_id) / "audittrail"
    p.mkdir(exist_ok=True)
    return p


# ------------------------------------------------------------------ Sessions

def _minuten(zeit: str) -> int:
    m = re.findall(r"(\d{1,2})[:.](\d{2})", str(zeit or ""))
    if len(m) >= 2:
        a, b = int(m[0][0]) * 60 + int(m[0][1]), int(m[1][0]) * 60 + int(m[1][1])
        if b > a:
            return b - a
    return 0


def anzahl(dauer: int) -> int:
    return max(3, min(25, round((dauer or 60) / MIN_JE_FRAGE)))


def sessions(audit_id: str, sd: dict) -> list[dict]:
    """Fachliche Sessions (ohne Ablauf-Themen wie Pause, Eröffnung, Abschluss) mit Dauer, Inhalten und Normbezug."""
    kat = {t["thema"].lower(): t for t in planung.themen()}
    spalten = planung.spalten_auswahl(audit_id, sd)
    zeilen = {z.get("uid"): z for t in planung.tage(audit_id) for z in t.get("zeilen") or [] if z.get("uid")}
    out = []
    for s in eigennotizen.sessions(audit_id, sd):
        if s["id"] == ALLGEMEIN or s.get("ablauf") or s.get("vorlage"):
            continue
        th = kat.get(str(s.get("thema") or "").lower()) or {}
        z = zeilen.get(s["id"]) or {}
        dauer = _minuten(s.get("zeit"))
        norm_roh = th.get("norm") or planung._norm_lesen(z.get("norm_dqs") or z.get("norm") or "")   # DQS-Plan: Normangabe der Zeile
        norm = planung.norm_text(th, sd, spalten) if th else str(z.get("norm_dqs") or z.get("norm") or "").strip()
        out.append({**s, "dauer": dauer, "anzahl": anzahl(dauer), "inhalt": list(th.get("inhalt") or []),
                    "norm": norm, "norm_roh": norm_roh})
    return out


# ------------------------------------------------------------------ Fragen ohne KI

_VORLAGEN = ["Wie ist „{t}“ geregelt, und wo ist das dokumentiert?",
             "Welche Nachweise gibt es zu „{t}“ (letzte Durchführung, Ergebnis, Freigabe)?",
             "Wer ist für „{t}“ verantwortlich, und wie wird die Wirksamkeit überprüft?",
             "Was hat sich seit dem letzten Audit bei „{t}“ geändert, und wie wurden die Änderungen gesteuert?",
             "Wie werden Abweichungen oder Vorfälle zu „{t}“ erkannt und behandelt? Bitte ein Beispiel zeigen."]


def _control_titel(code: str) -> str:
    c = str(code).strip()
    if c in normkatalog.HS:
        return normkatalog.HS[c][0]
    k = c if c.startswith("A.") else f"A.{c}"
    if k in normkatalog.ANHANG_A:
        return normkatalog.ANHANG_A[k][0]
    return ""


def fragen_lokal(s: dict) -> list[dict]:
    punkte = [(t, "") for t in s.get("inhalt") or []]
    for code in (s.get("norm_roh") or {}).get("ISO 27001") or []:
        t = _control_titel(code)
        if t:
            punkte.append((t, f"ISO 27001 {code}"))
    if not punkte:   # Thema ohne Inhalte/Controls: Teile des Themas („Kontext, Scope; ISMS“)
        punkte = [(t.strip(), "") for t in re.split(r"[,;/]| und ", s.get("thema") or "") if len(t.strip()) > 3] \
            or [(s.get("thema") or "das Thema", "")]
    out, i = [], 0
    while len(out) < s["anzahl"] and i < len(punkte) * len(_VORLAGEN):
        t, bezug = punkte[i % len(punkte)]
        out.append({"frage": _VORLAGEN[(i // len(punkte)) % len(_VORLAGEN)].format(t=t), "bezug": bezug})
        i += 1
    return out


# ------------------------------------------------------------------ KI: Fragen und Recherche

SCHEMA_FRAGEN = ki._obj({"fragen": {"type": "array", "items": ki._obj({"session": ki._S, "frage": ki._S, "bezug": ki._S})}})
SCHEMA_RECHERCHE = ki._obj({"profil": ki._S, "anlaesse": {"type": "array", "items": ki._obj({
    "thema": ki._S, "sachverhalt": ki._S, "quelle": ki._S, "frage": ki._S, "session": ki._S})}})
SCHEMA_DOK = ki._obj({"befunde": {"type": "array", "items": ki._obj({
    "art": ki._S, "titel": ki._S, "beschreibung": ki._S, "stellen": {"type": "array", "items": {"type": "integer"}},
    "zitat": ki._S, "einstufung": ki._S, "normbezug": ki._S, "session": ki._S, "frage": ki._S})}})

FRAGEN_STANDARD = ("Erstelle für jede Session einen Audittrail: konkrete, offene Auditfragen in sinnvoller Reihenfolge "
                   "(vom Überblick zu Nachweisen und Stichproben), die die Anforderungen der verknüpften Normkapitel und "
                   "Controls abdecken und die Dauer der Session tragen. Jede Frage verlangt nach Regelung, Umsetzung oder "
                   "Nachweis; keine Ja/Nein-Fragen, keine Beratung, keine Suggestivfragen. Berücksichtige Branche, "
                   "Geltungsbereich und Anlässe aus der Recherche.")
RECHERCHE_STANDARD = ("Recherchiere zum auditierten Unternehmen (Tätigkeit, Standorte, Konzernstruktur, aktuelle Ereignisse "
                      "wie Sicherheitsvorfälle, Datenschutzvorfälle, Übernahmen, Umstrukturierungen, neue Produkte oder "
                      "Dienstleistungen, Outsourcing, regulatorische Pflichten, Presseberichte). Nenne nur Anlässe, die für "
                      "das Audit relevant sind, und formuliere je Anlass eine neutrale Auditfrage für die passende Session.")
DOKUMENTE_STANDARD = ("Prüfe das Dokument, das die Organisation für das Audit bereitgestellt hat, gegen die auditierten "
                      "Standards. Finde 1) mögliche Feststellungen (Abweichungen, Verbesserungspotenziale), 2) Inkonsistenzen "
                      "(Widersprüche im Dokument oder zu den Stammdaten: Versionen, Daten, Rollen, Geltungsbereich, Zahlen) und "
                      "3) offene Prüfpunkte (Aussagen, die im Audit nachgewiesen oder hinterfragt werden müssen, Lücken, "
                      "„in Bearbeitung“, abgelaufene Prüftermine). Jeder Befund braucht die Fundstelle.")


def _kontext(sd: dict) -> str:
    felder = ["Organisation", "Konzern", "Strasse", "PLZ", "Ort", "Mitarbeiter", "Besonderheiten", "Webseite"]
    for i in range(1, 5):
        if str(sd.get(f"Standard{i}") or "").strip() not in ("", "---"):
            felder += [f"Standard{i}", f"Auditart{i}", f"Geltungsbereich{i}", f"EAC{i}"]
    for k in ("Geltungsbereich", "Auditart", "Standard"):
        if k not in felder:
            felder.append(k)
    return "\n".join(f"{k}: {sd.get(k)}" for k in felder if str(sd.get(k) or "").strip() not in ("", "---"))


def _recherche_text(audit_id: str) -> str:
    r = next(iter(_items(audit_id, "atrecherche")), None)
    if not r:
        return ""
    teile = [str(r.get("profil") or "")] + [f"- {x.get('thema')}: {x.get('sachverhalt')}" for x in r.get("anlaesse") or []]
    return "\n".join(t for t in teile if t.strip())[:6000]


def recherche(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    st = ki.status(Z_RECHERCHE)
    if not st["bereit"]:
        raise audits.Fehler(f"Für die Recherche ist keine KI bereit ({st.get('text') or 'Seite „Prompts“'}).")
    ss = sessions(audit_id, sd)
    liste = [{"id": s["id"], "session": s.get("nr"), "thema": s.get("thema")} for s in ss]
    p = ("STAMMDATEN DES AUDITS\n" + _kontext(sd) + "\n\nSessions (id, Nr., Thema):\n" + json.dumps(liste, ensure_ascii=False)
         + "\n\nAufgabe: " + (ki.prompt(Z_RECHERCHE) or RECHERCHE_STANDARD) + "\n"
         "Feld profil: kurzes Unternehmensprofil (3–6 Sätze). Feld anlaesse: je Anlass Thema, Sachverhalt (sachlich, "
         "mit Zeitangabe), Quelle (Name der Quelle bzw. Webseite, ohne Erfindung; ohne Internet: „Stammdaten“), Frage, "
         "session = id aus der Liste (ohne passende Session: „allgemein“). Keine Vermutungen als Tatsachen ausgeben; "
         "findest du nichts Belastbares, bleibt die Liste leer.\n"
         'JSON-Format: {"profil": "...", "anlaesse": [{"thema": "...", "sachverhalt": "...", "quelle": "...", "frage": "...", "session": "..."}]}')
    fortschritt.melden("Recherche zum Unternehmen läuft …")
    try:
        r = ki.frage(ki.system(), p, Z_RECHERCHE, SCHEMA_RECHERCHE) or {}
    except ki.KiFehler as e:
        raise audits.Fehler(f"KI: {e}")
    gueltig = {s["id"] for s in ss}
    nr = {s.get("nr"): s["id"] for s in ss}
    anl = []
    for x in r.get("anlaesse") or []:
        if not isinstance(x, dict) or not str(x.get("frage") or x.get("sachverhalt") or "").strip():
            continue
        sid = str(x.get("session") or "")
        sid = sid if sid in gueltig else nr.get(sid, ALLGEMEIN)
        anl.append({k: str(x.get(k) or "").strip() for k in ("thema", "sachverhalt", "quelle", "frage")} | {"session": sid})
    daten = {"profil": str(r.get("profil") or "").strip(), "anlaesse": anl, "am": db.now(), "modus": st["anbieter"],
             "internet": bool(st["anbieter"] == "claude" and ki.internet(Z_RECHERCHE))}
    alt = _items(audit_id, "atrecherche")
    if alt:
        eigennotizen._speichern(audit_id, alt[0]["_id"], daten)
    else:
        eigennotizen._neu(audit_id, "atrecherche", daten)
    # Fragen aus der Recherche ersetzen (bearbeitete bleiben)
    _fragen_ersetzen(audit_id, None, "recherche", [{"session": x["session"], "frage": x["frage"] or x["sachverhalt"],
                                                     "bezug": "", "hinweis": f"{x['thema']}: {x['sachverhalt']}"
                                                     + (f" (Quelle: {x['quelle']})" if x["quelle"] else "")} for x in anl])
    return {"anlaesse": len(anl), "modus": st["anbieter"], "internet": daten["internet"]}


def _fragen_ersetzen(audit_id: str, session_ids: set | None, quelle: str, neue: list[dict]) -> int:
    """Unbearbeitete Fragen dieser Quelle (und Sessions) ersetzen; abgehakte, gelöschte, umgewandelte und eigene bleiben."""
    with db.tx() as con:
        for f in _items(audit_id, "atfrage"):
            if f.get("quelle") == quelle and f.get("status", "offen") == "offen" and not f.get("bearbeitet") \
                    and (session_ids is None or f.get("session") in session_ids):
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (f["_id"], audit_id))
    weg = {(f.get("session"), _k(f.get("frage"))) for f in _items(audit_id, "atfrage")}
    n = 0
    for x in neue:
        t = str(x.get("frage") or "").strip()
        if not t or (x.get("session"), _k(t)) in weg:
            continue
        eigennotizen._neu(audit_id, "atfrage", {"session": x.get("session") or ALLGEMEIN, "frage": t,
                                                 "bezug": str(x.get("bezug") or "").strip(), "hinweis": str(x.get("hinweis") or ""),
                                                 "quelle": quelle, "status": "offen", "am": db.now()})
        n += 1
    return n


def _k(t) -> str:
    return re.sub(r"\W+", " ", str(t or "").lower()).strip()


def erstellen(audit_id: str, session_ids: list | None = None, mit_recherche: bool = True) -> dict:
    """Audittrail (neu) erstellen: erst die Recherche (falls eine KI gewählt ist), dann die Fragen je Session."""
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    ss = sessions(audit_id, sd)
    if session_ids:
        ss = [s for s in ss if s["id"] in set(session_ids)]
    if not ss:
        raise audits.Fehler("Im Auditplan gibt es noch keine fachlichen Sessions mit Auditor.")
    hinweise = []
    if mit_recherche and not session_ids and ki.wahl(Z_RECHERCHE) != "aus":
        try:
            r = recherche(audit_id)
            hinweise.append(f"Recherche: {r['anlaesse']} Anlass/Anlässe"
                            + ("" if r["internet"] else " (ohne Internet – nur aus den Stammdaten; für eine echte Recherche "
                                                         "auf der Seite „Prompts“ Claude mit 🌐 wählen)") + ".")
        except audits.Fehler as e:
            hinweise.append(f"Recherche nicht möglich: {e}")
    # Ben (16.12.2026): „Audittrail erstellen“ lief mit der lokalen KI sehr lange und brach dann ab (Zeitlimit, alles
    # verloren). Jetzt: eine Session je KI-Anfrage, Ergebnis sofort gespeichert, Fehler einer Session → Vorlagefragen
    # für diese Session, und ein abgebrochener Lauf wird beim nächsten Klick fortgesetzt (fertige Sessions übersprungen).
    st = ki.status(Z_FRAGEN)
    modus = st["anbieter"] if st["bereit"] else "vorlage"
    lauf = _lauf(audit_id, [s["id"] for s in ss], modus)
    erledigt = set(lauf.get("erledigt") or [])
    if erledigt:
        hinweise.append(f"Fortgesetzt: {len(erledigt)} von {len(ss)} Session(s) waren aus dem abgebrochenen Lauf schon fertig.")
    rech = _recherche_text(audit_id) if st["bereit"] else ""
    n, ki_fehler = 0, []
    offen = [s for s in ss if s["id"] not in erledigt]
    for k, s in enumerate(offen, 1):
        fortschritt.melden(f"Fragen für Session {s.get('nr') or ''} {s.get('thema') or ''} ({k} von {len(offen)}) …", k - 1, len(offen))
        fragen, quelle = None, "vorlage"
        if st["bereit"]:
            try:
                fragen = _ki_fragen(sd, s, rech)
                quelle = "ki"
            except ki.KiFehler as e:
                ki_fehler.append(f"{s.get('nr') or s.get('thema')}: {e}")
        if not fragen:
            fragen, quelle = [{**f, "session": s["id"]} for f in fragen_lokal(s)], "vorlage"
        _fragen_ersetzen(audit_id, {s["id"]}, "vorlage", [])   # alte unbearbeitete Fragen beider Quellen ersetzen
        _fragen_ersetzen(audit_id, {s["id"]}, "ki", [])
        n += _fragen_ersetzen(audit_id, {s["id"]}, quelle, fragen)
        erledigt.add(s["id"])
        _lauf_speichern(audit_id, lauf, erledigt)
    _lauf_ende(audit_id, lauf)
    if not st["bereit"]:
        hinweise.append("Ohne KI: Fragen aus den Inhalten der Themen und den Titeln der Controls.")
    if ki_fehler:
        hinweise.append(f"KI ohne Ergebnis für {len(ki_fehler)} Session(s), dort Vorlagefragen: " + "; ".join(ki_fehler[:3])
                        + (" …" if len(ki_fehler) > 3 else ""))
    return {"fragen": n, "sessions": len(ss), "modus": modus, "hinweise": hinweise}


def _ki_fragen(sd: dict, s: dict, rech: str) -> list[dict]:
    """Fragen für EINE Session von der KI (kleine Anfrage, damit die lokale KI im Zeitlimit bleibt)."""
    liste = [{"id": s["id"], "session": s.get("nr"), "thema": s.get("thema"), "dauer_min": s["dauer"],
              "anzahl_fragen": s["anzahl"], "inhalte": s["inhalt"], "normbezug": s["norm"],
              "gespraechspartner": s.get("partner"), "bereich": s.get("ort")}]
    from . import wissen   # Wissensablage als Suchgrundlage (Ben, 16.12.2026)
    wtext = wissen.kontext_fuer("audittrail", " ".join(str(x) for x in (s.get("thema"), s.get("inhalt"), s.get("norm")) if x), 3000)
    p = ("STAMMDATEN\n" + _kontext(sd) + (f"\n\nRECHERCHE ZUM UNTERNEHMEN\n{rech}" if rech else "")
         + (f"\n\n{wtext}" if wtext else "")
         + f"\n\nAuditierte Standards: {', '.join(planung.standards(sd)) or '–'}\n"
         + "Session (id, Nr., Thema, Dauer in Minuten, gewünschte Anzahl Fragen, Inhalte, Normbezug):\n"
         + json.dumps(liste, ensure_ascii=False) + "\n\nAufgabe: " + (ki.prompt(Z_FRAGEN) or FRAGEN_STANDARD) + "\n"
         f"Genau {s['anzahl']} Fragen für diese Session. Feld session = id der Session, Feld "
         "bezug = Norm und Kapitel/Control der Frage (z. B. „ISO 27001 A.5.15“), sonst leer.\n"
         'JSON-Format: {"fragen": [{"session": "...", "frage": "...", "bezug": "..."}]}')
    r = ki.frage(ki.system(), p, Z_FRAGEN, SCHEMA_FRAGEN) or {}
    return [{"session": s["id"], "frage": str(x.get("frage")).strip(), "bezug": x.get("bezug") or ""}
            for x in r.get("fragen") or [] if isinstance(x, dict) and str(x.get("frage") or "").strip()]


def _lauf(audit_id: str, ids: list, modus: str) -> dict:
    """Letzter Lauf von „Audittrail erstellen“: gleicher Umfang, nicht fertig, jünger als ein Tag → fortsetzen."""
    alt = next(iter(_items(audit_id, "atlauf")), None)
    jetzt = datetime.now()
    if alt and not alt.get("fertig") and sorted(alt.get("sessions") or []) == sorted(ids) and alt.get("modus") == modus:
        try:
            if jetzt - datetime.fromisoformat(str(alt.get("start"))[:19]) < timedelta(days=1):
                return alt
        except ValueError:
            pass
    daten = {"sessions": ids, "modus": modus, "start": jetzt.isoformat(timespec="seconds"), "erledigt": [], "fertig": False}
    if alt:
        eigennotizen._speichern(audit_id, alt["_id"], daten)
        return {**daten, "_id": alt["_id"]}
    return {**daten, "_id": eigennotizen._neu(audit_id, "atlauf", daten)}


def _lauf_speichern(audit_id: str, lauf: dict, erledigt: set) -> None:
    lauf["erledigt"] = sorted(erledigt)
    eigennotizen._speichern(audit_id, lauf["_id"], _ohne_id(lauf))


def _lauf_ende(audit_id: str, lauf: dict) -> None:
    lauf["fertig"] = True
    eigennotizen._speichern(audit_id, lauf["_id"], _ohne_id(lauf))


# ------------------------------------------------------------------ Dokumente: Text mit Fundstellen

def _pdf_stellen(roh: bytes) -> list[dict]:
    import pdfplumber
    out = []
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        for sn, page in enumerate(pdf.pages, 1):
            try:
                zeilen = page.extract_text_lines(strip=True)
            except Exception:
                zeilen = [{"text": t, "x0": 0, "x1": page.width, "top": 0, "bottom": 0} for t in (page.extract_text() or "").splitlines()]
            akt = None
            for z in zeilen:
                t = str(z.get("text") or "").strip()
                if not t:
                    continue
                hoehe = max(float(z["bottom"]) - float(z["top"]), 6)
                neu = akt is None or float(z["top"]) - akt["bbox"][3] > hoehe * 0.9 or len(akt["text"]) > 900 \
                    or re.match(r"^(\d+(\.\d+)*\.?|[•\-–▪]|[a-z]\))\s", t)
                if neu:
                    if akt:
                        out.append(akt)
                    akt = {"seite": sn, "text": t, "bbox": [float(z["x0"]), float(z["top"]), float(z["x1"]), float(z["bottom"])]}
                else:
                    akt["text"] += ("" if akt["text"].endswith("-") else " ") + t
                    b = akt["bbox"]
                    akt["bbox"] = [min(b[0], float(z["x0"])), b[1], max(b[2], float(z["x1"])), float(z["bottom"])]
            if akt:
                out.append(akt)
    return out


def _xlsx_stellen(roh: bytes) -> list[dict]:
    import openpyxl
    out = []
    wb = openpyxl.load_workbook(io.BytesIO(roh), read_only=True, data_only=True)
    for ws in wb.worksheets:
        for i, row in enumerate(ws.iter_rows(values_only=True), 1):
            werte = [str(v).strip() for v in row if v is not None and str(v).strip()]
            if werte:
                out.append({"blatt": ws.title, "zeile": i, "text": " | ".join(werte)[:1500]})
    return out


def stellen_lesen(name: str, roh: bytes) -> list[dict]:
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        st = _pdf_stellen(roh)
    elif ext == ".xlsx":
        st = _xlsx_stellen(roh)
    else:
        from . import coauditoren
        st = [{"text": b["text"]} for b in coauditoren.absaetze(coauditoren.bloecke(name, roh))]
    for i, s in enumerate(st, 1):
        s["nr"] = i
        s["ort"] = (f"S. {s['seite']}" if s.get("seite") else f"{s['blatt']}, Zeile {s['zeile']}" if s.get("blatt") else f"Abs. {i}")
    return st


def _stellen_datei(audit_id: str, d: dict) -> Path:
    if "/" in str(d["datei"]):   # Unterlagen vorheriger Audits: Originalnamen in Unterordnern → eindeutiger Name
        return ordner(audit_id) / ("vj_" + hashlib.sha1(str(d["datei"]).encode("utf-8")).hexdigest()[:24] + ".json")
    return ordner(audit_id) / (Path(d["datei"]).stem + ".json")


def stellen(audit_id: str, iid: int) -> list[dict]:
    d = eigennotizen._eintrag(audit_id, iid, "atdokument")
    p = _stellen_datei(audit_id, d)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    st = stellen_lesen(d["name"], (ordner(audit_id) / d["datei"]).read_bytes())
    p.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    return st


def _hashes(audit_id: str) -> set[str]:
    out = set()
    for d in _items(audit_id, "atdokument"):
        if d.get("phase") == VORHERIGES:
            continue
        h = d.get("sha256")
        if not h:
            try:
                h = hashlib.sha256((ordner(audit_id) / d["datei"]).read_bytes()).hexdigest()
            except OSError:
                continue
        out.add(h)
    return out


def ablegen(audit_id: str, dateien: list[dict], phase: str = "") -> dict:
    neu, abgelehnt, doppelt = [], [], []
    for f in dateien:
        name = Path(str(f.get("name") or "dokument")).name
        ext = Path(name).suffix.lower()
        if ext not in ENDUNGEN:
            abgelehnt.append(name)
            continue
        roh = base64.b64decode(f.get("daten") or "")
        h = hashlib.sha256(roh).hexdigest()
        if h in _hashes(audit_id):   # gleiche Datei schon abgelegt (z. B. „… (1).pdf“)
            doppelt.append(name)
            continue
        datei = f"{uuid.uuid4().hex}{ext}"
        with open(ordner(audit_id) / datei, "xb") as fh:
            fh.write(roh)
        neu.append(eigennotizen._neu(audit_id, "atdokument", {"name": name, "datei": datei, "abgelegt": db.now(), "sha256": h,
                                                               "phase": phase or "vorab", "status": "neu"}))
    return {"neu": neu, "abgelehnt": abgelehnt, "doppelt": doppelt}


def dokument_loeschen(audit_id: str, iid: int) -> dict:
    """Datei in „entfernt“ verschieben (wiederherstellbar), Befunde des Dokuments entfernen (umgewandelte bleiben)."""
    d = eigennotizen._eintrag(audit_id, iid, "atdokument")
    ziel = eigennotizen.ordner(audit_id) / "entfernt" / datetime.now().strftime("%Y%m%d-%H%M%S")
    for p in (ordner(audit_id) / d["datei"], _stellen_datei(audit_id, d)):
        if p.is_file():
            ziel.mkdir(parents=True, exist_ok=True)
            db.verschieben(audit_id, p, ziel / (f"{p.stem}_{d['name']}" if p.suffix != ".json" else p.name))
    with db.tx() as con:
        for b in _items(audit_id, "atbefund"):
            if str(b.get("dokument")) == str(iid) and b.get("status") != "feststellung":
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (b["_id"], audit_id))
        con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (iid, audit_id))
        db.log(con, audit_id, "Audittrail: Dokument entfernt", d.get("name", ""))
    return {"ok": True}


def datei_pfad(audit_id: str, iid: int) -> tuple[Path, str]:
    d = eigennotizen._eintrag(audit_id, iid, "atdokument")
    return ordner(audit_id) / d["datei"], d["name"]


def seite_bild(audit_id: str, iid: int, seite: int, nr: int | None = None) -> bytes:
    """PDF-Seite als PNG, die Fundstelle (Absatz nr) gelb markiert."""
    import pdfplumber
    p, name = datei_pfad(audit_id, iid)
    if Path(name).suffix.lower() != ".pdf":
        raise audits.Fehler("Seitenansicht gibt es nur für PDF-Dokumente.")
    bbox = None
    if nr:
        bbox = next((s.get("bbox") for s in stellen(audit_id, iid) if s.get("nr") == nr), None)
    with pdfplumber.open(str(p)) as pdf:
        if not 1 <= seite <= len(pdf.pages):
            raise audits.Fehler("Seite nicht gefunden.", 404)
        im = pdf.pages[seite - 1].to_image(resolution=200)   # scharf genug für Zoom und Lupe (Ben, 16.12.2026)
        if bbox:
            x0, top, x1, bottom = bbox
            im.draw_rect((x0 - 3, top - 3, x1 + 3, bottom + 3), fill=(255, 220, 0, 70), stroke=(230, 150, 0), stroke_width=2)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()


# ------------------------------------------------------------------ Dokumente prüfen

_OFFEN = re.compile(r"\b(tbd|todo|in bearbeitung|in arbeit|entwurf|noch (offen|festzulegen|zu klären|zu definieren|nicht|festgelegt|erstellt|ausstehend)|wird noch \w+|"
                    r"wird (noch|derzeit) (erstellt|erarbeitet|überarbeitet)|xx+|\?\?+|geplant (für|bis|ab))\b", re.I)
_VERSION = re.compile(r"\b(?:Version|Vers\.|Rev\.?|Revision)\s*:?\s*(\d+(?:\.\d+)*)", re.I)
_PRUEF = re.compile(r"(nächste (überprüfung|prüfung|review|revision)|gültig bis|review[- ]?datum)\D{0,20}(\d{1,2}\.\d{1,2}\.\d{2,4})", re.I)


def pruefen_lokal(st: list[dict]) -> list[dict]:
    out = []
    for s in st:
        m = _OFFEN.search(s["text"])
        if m:
            out.append({"art": "offen", "titel": f"Offener Punkt im Dokument („{m.group(0)}“)", "beschreibung":
                        "Die Textstelle ist als offen bzw. in Bearbeitung gekennzeichnet. Stand im Audit hinterfragen.",
                        "stellen": [s["nr"]], "zitat": s["text"][:300], "frage": "Wie ist der aktuelle Stand zu diesem Punkt?"})
        m = _PRUEF.search(s["text"])
        if m:
            try:
                tag, mon, jahr = [int(x) for x in m.group(3).split(".")]
                d = date(jahr + 2000 if jahr < 100 else jahr, mon, tag)
            except ValueError:
                d = None
            if d and d < date.today():
                out.append({"art": "offen", "titel": f"Prüftermin abgelaufen ({m.group(3)})", "beschreibung":
                            "Der angegebene Überprüfungs- bzw. Gültigkeitstermin liegt in der Vergangenheit.",
                            "stellen": [s["nr"]], "zitat": m.group(0), "frage": "Wurde das Dokument fristgerecht überprüft? Nachweis?"})
    versionen = {}
    for s in st:
        for v in _VERSION.findall(s["text"]):
            versionen.setdefault(v, s)
    if len(versionen) > 1:
        vs = list(versionen.items())
        out.append({"art": "inkonsistenz", "titel": "Unterschiedliche Versionsangaben im Dokument",
                    "beschreibung": "Im Dokument stehen verschiedene Versionsnummern: " + ", ".join(v for v, _ in vs[:6]) + ".",
                    "stellen": [x["nr"] for _, x in vs[:6]], "zitat": "", "frage": "Welche Version ist gültig und freigegeben?"})
    return out


def _stelle_finden(st: list[dict], nummern: list, zitat: str) -> tuple[int | None, bool]:
    """Fundstelle prüfen: das Zitat muss in einem der genannten Absätze stehen, sonst wird es im ganzen Dokument gesucht."""
    z = _k(zitat)
    nach_nr = {s["nr"]: s for s in st}
    kandidaten = [nach_nr[n] for n in nummern if n in nach_nr]
    if z:
        for s in kandidaten + st:
            if z[:120] in _k(s["text"]):
                return s["nr"], True
    return (kandidaten[0]["nr"] if kandidaten else None), False


# ------------------------------------------------------------------ Zuordnung zur Session über den Normbezug (Ben, 16.12.2026)
# Ben: Ein offener Punkt mit „9.1“ gehört nicht in „Kontext und ISMS“, sondern in „Leistungsbewertung und Verbesserung“.
# Die Session wird gegen die Kapitel/Controls der Sessions im Auditplan abgeglichen.

# Ben (16.12.2026, 2. Rückmeldung): Ein Punkt gehört nur in eine Session, deren Kapitel/Controls (Kopf der Session) seinen
# Normbezug abdecken: 6.1 ≠ 6.3, 6.1.3 gehört zu 6.1 (nicht umgekehrt). Offene Punkte aus Sessions, deren Zeitslot vorbei
# ist, wandern in eine noch kommende passende Session, sonst in die Abschlussbesprechung.

ZUORDNUNG_V = 4
_KAPITEL = re.compile(r"(?<![\d.])(10|[4-9])\.(\d{1,2})(?:\.(\d{1,2}))?(?![\d])")
_CONTROL = re.compile(r"\bA\s?\.?\s?(\d{1,2})\.(\d{1,2})\b")


_KLAUSELN = {"4.1", "4.2", "4.3", "4.4", "5.1", "5.2", "5.3", "6.1", "6.2", "6.3", "7.1", "7.2", "7.3", "7.4", "7.5",
             "8.1", "8.2", "8.3", "9.1", "9.2", "9.3", "10.1", "10.2"}
_CONTROL_WORT = re.compile(r"(?i)(control|maßnahme|massnahme|anhang|annex)\W{0,3}$")


def norm_tokens(text: str) -> set[str]:
    """Kapitel („9.1“, „7.5.3“) und Anhang-A-Controls („A.5.31“, auch „A.5.01“) aus einem Text.
    Ben (16.12.2026): „Control 5.22“ oder „ISO 27001 5.18“ ohne „A.“ sind Anhang-A-Controls – erkannt am Wort davor
    oder daran, dass es kein Kapitel 5.18 gibt."""
    t = str(text or "")
    out = {f"A.{int(m.group(1))}.{int(m.group(2))}" for m in _CONTROL.finditer(t)}
    rest = _CONTROL.sub(" ", t)
    for m in _KAPITEL.finditer(rest):
        teile = [str(int(x)) for x in m.groups() if x]
        k2 = ".".join(teile[:2])
        vor = rest[max(0, m.start() - 16):m.start()]
        if teile[0] in ("5", "6", "7", "8") and len(teile) == 2 and (_CONTROL_WORT.search(vor) or k2 not in _KLAUSELN):
            out.add("A." + k2)
        else:
            out.add(".".join(teile))
    return out


def _session_tokens(s: dict) -> set[str]:
    """Kapitel/Controls, die im Kopf der Session stehen (Normangabe laut Auditplan)."""
    t = norm_tokens(s.get("norm") or "")
    if t:
        return t
    roh = s.get("norm_roh") or {}
    if isinstance(roh, dict):
        return norm_tokens(" ".join(str(x) for k in ("ISO 27001", "ISO 27019") for x in roh.get(k) or []))
    return norm_tokens(str(roh))


_DOK_KAP = re.compile(r"(?i)(?<![a-z0-9])kap(?:itel)?[ ._-]?((?:10|[4-9])\.\d{1,2}(?:\.\d{1,2})?)(?![\d])")
_DOK_CTRL = re.compile(r"(?i)(?<![a-z0-9])a[ ._-]?(\d{1,2})\.(\d{1,2})(?![\d])")


def _dok_tokens(name: str) -> list[str]:
    """Normpunkt aus dem Dateinamen, z. B. „2026-12-10_kap9.1_kennzahlen.pdf“ → 9.1, „…_a5.29_bia.pdf“ → A.5.29."""
    n = str(name or "")
    out = [m.group(1) for m in _DOK_KAP.finditer(n)]
    out += [f"A.{int(m.group(1))}.{int(m.group(2))}" for m in _DOK_CTRL.finditer(n)]
    return out


def norm_ermitteln(b: dict, ss: list[dict]) -> str:
    """Ben (16.12.2026): Jeder Prüfpunkt bekommt den am besten zutreffenden Normpunkt, wenn die Prüfung keinen geliefert hat.
    Reihenfolge: Kapitel/Controls im Titel, in der Beschreibung oder Frage; Stichwortkatalog (normkatalog) über Titel,
    Beschreibung, Zitat und Frage; Normpunkt im Dateinamen. Bevorzugt wird ein Punkt, den eine Session im Plan abdeckt."""
    kand: list[str] = []
    for t in sorted(norm_tokens(" ".join(str(b.get(k) or "") for k in ("titel", "beschreibung", "frage")))):
        kand.append(t)
    try:
        v = normkatalog.vorschlag(" ".join(str(b.get(k) or "") for k in ("titel", "beschreibung", "zitat", "frage")),
                                  {1: "ISO/IEC 27001:2022"})
        for x in v.get("je_standard") or []:
            kand += [x.get("kapitel")] + [a.get("kapitel") for a in x.get("alternativen") or []]
    except Exception:
        pass
    kand += _dok_tokens(b.get("dokument_name"))
    kand = [str(k) for k in kand if k and str(k)[0] in "A456789" or str(k).startswith("10")]
    kand = [k for k in kand if norm_tokens(k)]
    if not kand:
        return ""
    abgedeckt = [k for k in kand if any(_passt(t, u) for t in norm_tokens(k) for s in ss for u in _session_tokens(s))]
    code = (abgedeckt or kand)[0]
    return f"ISO 27001 {code}"


def _passt(t: str, u: str) -> bool:
    """Deckt der Session-Eintrag u den Normbezug t ab? 6.1.3 unter 6.1 ja, 6.1 unter 6.1.3 oder 6.3 nein."""
    return t == u or t.startswith(u + ".")


def _zeitpunkt(s: dict, ende: bool) -> datetime | None:
    try:
        d = date.fromisoformat(str(s.get("datum") or "")[:10])
    except ValueError:
        return None
    m = re.findall(r"(\d{1,2})[:.](\d{2})", str(s.get("zeit") or ""))
    if ende:
        h, mi = (int(m[1][0]), int(m[1][1])) if len(m) >= 2 else (23, 59)
    else:
        h, mi = (int(m[0][0]), int(m[0][1])) if m else (0, 0)
    return datetime(d.year, d.month, d.day, min(h, 23), min(mi, 59))


def vorbei(s: dict, jetzt: datetime) -> bool:
    e = _zeitpunkt(s, True)
    return e is not None and e <= jetzt


def abschluss_sessions(audit_id: str, sd: dict) -> list[dict]:
    """Abschlussbesprechung(en) laut Auditplan (Ablauf-Themen mit Textvorlage „abschluss“)."""
    return [s for s in eigennotizen.sessions(audit_id, sd) if s.get("vorlage") == "abschluss"]


def _abschluss(ab: list[dict], stufe1, jetzt: datetime | None) -> dict | None:
    if not ab:
        return None
    kommend = [s for s in ab if jetzt is None or not vorbei(s, jetzt)]
    if kommend:
        kommend.sort(key=lambda s: (0 if stufe1 is None or bool(s.get("stufe1")) == stufe1 else 1,
                                    _zeitpunkt(s, False) or datetime.max))
        return kommend[0]
    return max(ab, key=lambda s: _zeitpunkt(s, True) or datetime.min)


def session_nach_norm(b: dict, ss: list[dict], sid: str, jetzt: datetime | None = None,
                      abschluss: list[dict] | None = None) -> str:
    """Session für einen Befund.
    - Normbezug vorhanden: die bisherige Session, wenn ihre Kapitel/Controls ihn abdecken, sonst die Session mit den meisten
      Treffern (bei Stufe 1/2 bevorzugt dieselbe Stufe, dann die früheste). Deckt keine Session ihn ab: „Allgemein“.
    - Mit jetzt (nur für offene Punkte): Sessions, deren Zeitslot vorbei ist, scheiden aus. Gibt es keine kommende passende
      Session mehr, kommt der Punkt in die Abschlussbesprechung."""
    toks = norm_tokens(b.get("normbezug"))
    offen = jetzt is not None and b.get("status", "offen") == "offen"
    ab = abschluss or []
    ab_ids = {s["id"] for s in ab}
    alt = next((s for s in ss if s["id"] == sid), None) or next((s for s in ab if s["id"] == sid), None)
    stufe = bool(alt.get("stufe1")) if alt is not None else None

    def treffer(s):
        st = s.get("_tok")
        if st is None:
            st = s["_tok"] = _session_tokens(s)
        return sum(1 for t in toks if any(_passt(t, u) for u in st))

    def noch(s):
        return not offen or not vorbei(s, jetzt)

    def ins_abschluss():
        z = _abschluss(ab, stufe, jetzt)
        return z["id"] if z else sid

    if not toks:   # ohne Normangabe bleibt die Session; ist sie vorbei, geht der offene Punkt in die Abschlussbesprechung
        if offen and alt is not None and sid not in ab_ids and vorbei(alt, jetzt):
            return ins_abschluss()
        if offen and sid in ab_ids:
            return ins_abschluss()
        return sid
    if not ss:
        return sid
    if alt is not None and sid not in ab_ids and treffer(alt) and noch(alt):
        return sid
    passend = [(treffer(s), s) for s in ss]
    passend = [(n, s) for n, s in passend if n]
    if not passend:
        return ALLGEMEIN   # keine Session im Plan deckt den Normbezug ab
    kand = [(n, s) for n, s in passend if noch(s)]
    if not kand:   # nur vergangene Sessions passen: offener Punkt bleibt für die Abschlussbesprechung
        return ins_abschluss()
    kand.sort(key=lambda x: (-x[0], 0 if stufe is None or bool(x[1].get("stufe1")) == stufe else 1,
                             _zeitpunkt(x[1], False) or datetime.max))
    return kand[0][1]["id"]


def zuordnung_nachziehen(audit_id: str, ss: list[dict] | None = None, alle: bool = False,
                         jetzt: datetime | None = None, abschluss: list[dict] | None = None) -> int:
    """Befunde gegen den Auditplan abgleichen: neue Regelversion (zuordnung_v) oder alle=True („Alle validieren“) für alle,
    sonst nur offene Punkte nach der Uhrzeit (jetzt). Gespeichert wird nur, was sich ändert."""
    sd = None
    if ss is None or abschluss is None:
        sd = audits.get_audit(audit_id)["stammdaten"]
    if ss is None:
        ss = sessions(audit_id, sd)
    if abschluss is None:
        abschluss = abschluss_sessions(audit_id, sd)
    n = 0
    for b in _items(audit_id, "atbefund"):
        if b.get("status") == "geloescht":
            continue
        voll = alle or b.get("zuordnung_v") != ZUORDNUNG_V
        if not voll and (jetzt is None or b.get("status", "offen") != "offen"):
            continue
        geaendert = False
        if voll and not norm_tokens(b.get("normbezug")):
            nb = norm_ermitteln(b, ss)
            if nb:
                b["normbezug"] = (str(b.get("normbezug") or "").strip() + "; " if str(b.get("normbezug") or "").strip() else "") + nb
                b["normbezug_auto"] = True
                geaendert = True
        alt = str(b.get("session") or ALLGEMEIN)
        # von Ben selbst umgehängte Punkte: nur noch nach der Uhrzeit weiterschieben, nicht nach dem Normbezug
        neu = session_nach_norm({**b, "normbezug": ""} if b.get("session_manuell") else b, ss, alt, jetzt, abschluss)
        if neu == alt and b.get("zuordnung_v") == ZUORDNUNG_V and not geaendert:
            continue
        if neu != alt:
            b["session_vorher"] = alt
            b["session"] = neu
            b["verschoben_am"] = db.now()
            n += 1
            _screenshots_mitziehen(audit_id, b["_id"], neu)
        b["zuordnung_v"] = ZUORDNUNG_V
        eigennotizen._speichern(audit_id, b["_id"], _ohne_id(b))
    for s in ss:
        s.pop("_tok", None)
    return n


def pruefen(audit_id: str, iid: int, bereinigen: bool = True, vorgabe: dict | None = None) -> dict:
    """vorgabe (Ben, 18.12.2026, Unterlagen vorheriger Audits): zweck, aufgabe, einleitung, artregel, lokal (Funktion
    ohne KI), zusatz (Felder je Befund), ohne_feststellung (mögliche Feststellungen werden offene Prüfpunkte)."""
    vg = vorgabe or {}
    zweck = vg.get("zweck") or Z_DOKUMENTE
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    d = eigennotizen._eintrag(audit_id, iid, "atdokument")
    fortschritt.melden(f"{d['name']}: Text wird gelesen …")
    st = stellen(audit_id, iid)
    if not st:
        raise audits.Fehler("Im Dokument wurde kein Text gefunden (gescanntes PDF?).")
    ss = sessions(audit_id, sd)
    ab = abschluss_sessions(audit_id, sd)
    einst = [e for e in bericht.einstufungen(sd) if not ki.ist_positiv(e)]
    status = ki.status(zweck)
    befunde, modus = [], "stichwort"
    if status["bereit"]:
        modus = status["anbieter"]
        groesse = ki.abschnitt_groesse(zweck)
        teile, akt, laenge = [], [], 0
        for s in st:
            zeile = f"[{s['nr']}] ({s['ort']}) {s['text']}"
            if akt and laenge + len(zeile) > groesse:
                teile.append(akt); akt, laenge = [], 0
            akt.append(zeile); laenge += len(zeile) + 1
        if akt:
            teile.append(akt)
        liste = [{"id": s["id"], "session": s.get("nr"), "thema": s.get("thema"), "norm": s.get("norm") or ""} for s in ss]
        for k, teil in enumerate(teile, 1):
            fortschritt.melden(f"{d['name']}: Abschnitt {k} von {len(teile)} wird geprüft …", k - 1, len(teile))
            p = ("STAMMDATEN\n" + _kontext(sd) + f"\n\nAuditierte Standards: {', '.join(planung.standards(sd)) or '–'}\n"
                 f"Mögliche Einstufungen für Feststellungen: {', '.join(einst)}\n"
                 "Sessions (id, Nr., Thema, Normkapitel/Controls laut Auditplan):\n" + json.dumps(liste, ensure_ascii=False) + "\n\n"
                 + (vg.get("einleitung") or "")
                 + "Aufgabe: " + (ki.prompt(zweck) or vg.get("aufgabe") or DOKUMENTE_STANDARD) + "\n"
                 + (vg.get("artregel") or "Feld art: „feststellung“, „inkonsistenz“ oder „offen“ (offener Prüfpunkt). ")
                 + "Feld stellen: Nummern der "
                 "Absätze in eckigen Klammern. Feld zitat: die Textstelle WÖRTLICH aus dem Dokument (höchstens 2 Sätze). "
                 "Feld einstufung nur bei art feststellung (aus der Liste), sonst leer. Feld normbezug (Pflicht, nie leer): "
                 "Standard + das am besten zutreffende Kapitel/Control, z. B. „ISO 27001 9.1“ oder „ISO 27001 A.5.29“. Feld session: id der Session, in der der Punkt im Audit besprochen werden sollte – "
                 "die Session, deren Normkapitel/Controls den Normbezug enthalten (z. B. 9.1 → Session mit 9.1), sonst "
                 "„allgemein“. Feld frage: Auditfrage, mit der der Punkt im Audit geklärt wird. Keine positiven "
                 "Feststellungen. Nichts erfinden; findest du nichts, bleibt die Liste leer.\n"
                 'JSON-Format: {"befunde": [{"art": "...", "titel": "...", "beschreibung": "...", "stellen": [1], "zitat": "...", '
                 '"einstufung": "...", "normbezug": "...", "session": "...", "frage": "..."}]}\n'
                 + (f"Dies ist Abschnitt {k} von {len(teile)} des Dokuments.\n" if len(teile) > 1 else "")
                 + f"\nDOKUMENT „{d['name']}“:\n" + "\n".join(teil))
            try:
                r = ki.frage(ki.system(), p, zweck, SCHEMA_DOK) or {}
            except ki.KiFehler as e:
                raise audits.Fehler(f"KI: {e}")
            befunde += [b for b in r.get("befunde") or [] if isinstance(b, dict)]
    else:
        befunde = (vg.get("lokal") or pruefen_lokal)(st)
    gueltig = {s["id"] for s in ss}
    nrn = {s.get("nr"): s["id"] for s in ss}
    nach_nr = {s["nr"]: s for s in st}
    with db.tx() as con:   # frühere, unbearbeitete Befunde dieses Dokuments ersetzen
        for b in _items(audit_id, "atbefund"):
            if str(b.get("dokument")) == str(iid) and b.get("status", "offen") == "offen":
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (b["_id"], audit_id))
    bleiben = {_k(b.get("titel")) for b in _items(audit_id, "atbefund") if str(b.get("dokument")) == str(iid)}
    n = 0
    for b in befunde:
        art = str(b.get("art") or "").lower().strip()
        art = "offen" if art.startswith("offen") or "prüfpunkt" in art else "inkonsistenz" if art.startswith("inkons") else \
            "feststellung" if art.startswith("festst") else ""
        titel = str(b.get("titel") or "").strip() or str(b.get("beschreibung") or "").strip()[:80]
        if art == "feststellung" and vg.get("ohne_feststellung"):
            art = "offen"
        if not art or not titel or _k(titel) in bleiben:
            continue
        if art == "feststellung" and ki.ist_positiv(b.get("einstufung")):
            continue
        nummern = []
        for x in b.get("stellen") or []:
            try:
                nummern.append(int(x))
            except (TypeError, ValueError):
                pass
        nr, belegt = _stelle_finden(st, nummern, str(b.get("zitat") or ""))
        s = nach_nr.get(nr) or {}
        sid = str(b.get("session") or "")
        sid = sid if sid in gueltig else nrn.get(sid, ALLGEMEIN)
        normbezug, nb_auto = str(b.get("normbezug") or "").strip(), False
        if not norm_tokens(normbezug):   # Ben (16.12.): ohne Normpunkt den am besten zutreffenden ermitteln
            nb = norm_ermitteln({"titel": titel, "beschreibung": b.get("beschreibung"), "zitat": b.get("zitat"),
                                 "frage": b.get("frage"), "dokument_name": d["name"]}, ss)
            if nb:
                normbezug, nb_auto = (normbezug + "; " if normbezug else "") + nb, True
        sid = session_nach_norm({"normbezug": normbezug}, ss, sid, datetime.now(), ab)
        eigennotizen._neu(audit_id, "atbefund", {"zuordnung_v": ZUORDNUNG_V,
            "dokument": iid, "dokument_name": d["name"], "art": art, "titel": titel,
            "beschreibung": str(b.get("beschreibung") or "").strip(), "zitat": str(b.get("zitat") or "").strip(),
            "zitat_belegt": belegt, "nr": nr, "weitere": [x for x in nummern if x != nr and x in nach_nr],
            "seite": s.get("seite"), "ort": s.get("ort") or "",
            "einstufung": eigennotizen._einstufung(b.get("einstufung"), einst) if art == "feststellung" else "",
            "normbezug": normbezug, "normbezug_auto": nb_auto, "session": sid,
            "frage": str(b.get("frage") or "").strip(), "status": "offen", "modus": modus, "am": db.now(),
            **(vg.get("zusatz") or {})})
        bleiben.add(_k(titel))
        n += 1
    d = eigennotizen._eintrag(audit_id, iid, "atdokument")
    d.update(status=vg.get("status") or "geprueft", geprueft_am=db.now(), modus=modus, stellen=len(st), befunde=n)
    eigennotizen._speichern(audit_id, iid, _ohne_id(d))
    if bereinigen:   # doppelte Befunde (auch aus anderen Dokumenten) gleich ausblenden
        _dubletten(audit_id)
        umsetzung_pruefen(audit_id)
    return {"befunde": n, "modus": modus}


def alle_pruefen(audit_id: str) -> dict:
    """Ben (15.12.2026): Knopf „Alle Dokumente prüfen“."""
    doks = [d for d in _items(audit_id, "atdokument") if d.get("phase") != VORHERIGES]
    if not doks:
        raise audits.Fehler("Es sind noch keine Dokumente abgelegt.")
    n, fehler = 0, []
    for i, d in enumerate(doks, 1):
        fortschritt.praefix(f"Dokument {i} von {len(doks)}: ")
        try:
            n += pruefen(audit_id, d["_id"], bereinigen=False)["befunde"]
        except audits.Fehler as e:
            fehler.append(f"{d['name']}: {e}")
    fortschritt.praefix("")
    _dubletten(audit_id)
    zv = umsetzung_pruefen(audit_id)
    return {"dokumente": len(doks), "befunde": n, "fehler": fehler, "zu_validieren": zv}


def _aehnlich(a: str, b: str) -> float:
    import difflib
    a, b = _k(a), _k(b)
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def alle_validieren(audit_id: str) -> dict:
    """Ben (15.12.2026): Knopf „Alle validieren“ – Befunde bereinigen: Fundstellen und Zitate erneut gegen den Text der
    Dokumente prüfen und doppelte Befunde (gleiche Art, gleicher Inhalt, auch über Dokumente hinweg) ausblenden."""
    befunde = [b for b in _items(audit_id, "atbefund") if b.get("status") != "geloescht"]
    texte, geprueft, nicht_belegt, doppelt = {}, 0, 0, 0
    for b in befunde:
        did = b.get("dokument")
        if did not in texte:
            try:
                texte[did] = stellen(audit_id, did)
            except Exception:
                texte[did] = None
        st = texte[did]
        if st is None:
            continue
        nr, belegt = _stelle_finden(st, [b["nr"]] if b.get("nr") else [], str(b.get("zitat") or ""))
        s = next((x for x in st if x["nr"] == nr), {})
        neu = {"nr": nr, "seite": s.get("seite"), "ort": s.get("ort") or b.get("ort", ""),
               "zitat_belegt": belegt if b.get("zitat") else None, "validiert_am": db.now()}
        if b.get("zitat") and not belegt:
            nicht_belegt += 1
        b.update(neu)
        geprueft += 1
    doppelt = _dubletten(audit_id, befunde)
    umgehaengt = zuordnung_nachziehen(audit_id, alle=True, jetzt=datetime.now())
    zv = umsetzung_pruefen(audit_id)
    return {"geprueft": geprueft, "doppelt": doppelt, "nicht_belegt": nicht_belegt, "umgehaengt": umgehaengt, "zu_validieren": zv}


def _dok_basis(name) -> str:
    """Dateiname ohne Kopie-Zusatz („ (1)“, „ Kopie“) und ohne Endung – Kopien derselben Datei gelten als ein Dokument."""
    n = str(name or "").lower().rsplit(".", 1)[0]
    n = re.sub(r"(\s*\(\d+\)|\s+kopie(\s*\d+)?|\s+copy(\s*\d+)?)+$", "", n)
    return _k(n)


def _fundstelle(b: dict) -> str:
    n = str(b.get("dokument_name") or "")
    return f"{n} · S. {b['seite']}" if n and b.get("seite") else n


def _titel_gleich(x: dict, y: dict) -> bool:
    tx, ty = _k(x.get("titel")), _k(y.get("titel"))
    if not tx or not ty:
        return False
    if tx == ty:
        return True
    import difflib
    sm = difflib.SequenceMatcher(None, tx, ty, autojunk=False)
    if sm.real_quick_ratio() < 0.8 or sm.quick_ratio() < 0.8:
        return False
    if sm.ratio() >= 0.85:
        return True
    # gleiche Wörter (eines enthält das andere, mind. 3 Wörter) und derselbe Normpunkt
    wx, wy = _worte(tx), _worte(ty)
    return len(min(wx, wy, key=len)) >= 3 and (wx <= wy or wy <= wx) and bool(norm_tokens(x.get("normbezug")) & norm_tokens(y.get("normbezug")))


def _ist_dublette(k: dict, b: dict) -> bool:
    if k.get("art") != b.get("art"):
        return False
    if _titel_gleich(k, b):
        return True
    zk, zb = _k(k.get("zitat")), _k(b.get("zitat"))
    if not zk or not zb or min(len(zk), len(zb)) < 0.9 * max(len(zk), len(zb)):
        return False
    import difflib
    sm = difflib.SequenceMatcher(None, zk, zb, autojunk=False)
    if sm.quick_ratio() >= 0.9 and sm.ratio() >= 0.9:
        # gleiches Zitat: aus einer Kopie desselben Dokuments oder mit ähnlicher Überschrift
        return _dok_basis(k.get("dokument_name")) == _dok_basis(b.get("dokument_name")) or _aehnlich(k.get("titel"), b.get("titel")) >= 0.5
    return False


_DUB_STAND: dict = {}


def _dubletten_bei_aenderung(audit_id: str) -> int:
    """Wie _dubletten, aber nur, wenn sich seit dem letzten Lauf Befunde geändert haben (spart Zeit bei jedem Öffnen)."""
    befunde = [b for b in _items(audit_id, "atbefund") if b.get("status") != "geloescht"]
    stand = hash(tuple((b["_id"], b.get("status"), b.get("art"), b.get("titel"), b.get("zitat"), b.get("notiz")) for b in befunde))
    stand = hash((stand, tuple((d["_id"], d.get("geprueft_am")) for d in _items(audit_id, "atdokument"))))
    if _DUB_STAND.get(audit_id) == stand:
        return None
    n = _dubletten(audit_id, befunde)
    _DUB_STAND[audit_id] = hash((hash(tuple((b["_id"], b.get("status"), b.get("art"), b.get("titel"), b.get("zitat"), b.get("notiz"))
                                           for b in befunde if b.get("status") != "geloescht")),
                                 tuple((d["_id"], d.get("geprueft_am")) for d in _items(audit_id, "atdokument"))))
    return n


def _dubletten(audit_id: str, befunde: list[dict] | None = None) -> int:
    """Ben (15./16.12.2026): Doppelte Befunde zusammenfassen – gleiche Art und gleiche bzw. fast gleiche Überschrift, oder
    gleiches Zitat (auch aus Kopien wie „… (1).pdf“), auch über Dokumente hinweg. Behalten wird der Punkt, an dem Ben schon
    gearbeitet hat (Feststellung, abgehakt, Vermerk, Screenshot), sonst der älteste. Die anderen werden ausgeblendet; ihre
    Fundstellen kommen unter „auch in: …“, Vermerk und Screenshots wandern zum behaltenen Punkt. Gespeichert wird nur,
    was sich ändert."""
    import json as _json
    if befunde is None:
        befunde = [b for b in _items(audit_id, "atbefund") if b.get("status") != "geloescht"]
    vorher = {b["_id"]: _json.dumps(_ohne_id(b), sort_keys=True, ensure_ascii=False) for b in befunde}
    bilder = _screenshots_je_befund(audit_id)
    rang = {"feststellung": 0, "besprochen": 1, "offen": 2}
    doppelt, umzuhaengen = 0, {}
    behalten: list[dict] = []
    for b in sorted(befunde, key=lambda x: (rang.get(x.get("status"), 2), not (x.get("notiz") or bilder.get(x["_id"])), x["_id"])):
        gleich = next((k for k in behalten if _ist_dublette(k, b)), None)
        if not gleich or b.get("status") == "feststellung":
            behalten.append(b)
            continue
        b["status"], b["dublette_von"] = "geloescht", gleich["_id"]
        if not norm_tokens(gleich.get("normbezug")) and norm_tokens(b.get("normbezug")):
            gleich["normbezug"] = b["normbezug"]
            gleich.pop("normbezug_auto", None)
        weitere = gleich.setdefault("auch_in", [])
        for f in [_fundstelle(b)] + list(b.get("auch_in") or []):
            gleiche_stelle = f == _fundstelle(gleich) or (_dok_basis(f.split(" · S. ")[0]) == _dok_basis(gleich.get("dokument_name"))
                                                          and f.split(" · S. ")[1:] == _fundstelle(gleich).split(" · S. ")[1:])
            if f and not gleiche_stelle and f not in weitere:
                weitere.append(f)
        if not weitere:
            gleich.pop("auch_in")
        nb = str(b.get("notiz") or "").strip()
        if nb and nb not in str(gleich.get("notiz") or ""):
            gleich["notiz"] = (str(gleich.get("notiz") or "").rstrip() + "\n" + nb).strip()
        if bilder.get(b["_id"]):
            umzuhaengen[b["_id"]] = gleich["_id"]
        doppelt += 1
    for b in befunde:
        if _json.dumps(_ohne_id(b), sort_keys=True, ensure_ascii=False) != vorher[b["_id"]]:
            eigennotizen._speichern(audit_id, b["_id"], _ohne_id(b))
    if umzuhaengen:
        ziel = {b["_id"]: b for b in befunde}
        for d in eigennotizen._items(audit_id, "eigendatei"):
            if d.get("art") == "screenshot" and d.get("befund") in umzuhaengen:
                k = ziel[umzuhaengen[d["befund"]]]
                s = "" if k.get("session") == ALLGEMEIN else (k.get("session") or "")
                d["befund"], d["session"], d["sessionen"] = k["_id"], s, [s] if s else []
                eigennotizen._speichern(audit_id, d["_id"], _ohne_id(d))
    return doppelt


# ------------------------------------------------------------------ Ältere offene Punkte im neueren Bericht umgesetzt?
# Ben (16.12.2026): Werden mehrere Berichte zu einem Thema abgelegt, prüft die App, ob ein offener Punkt aus einem älteren
# Dokument im neueren berücksichtigt bzw. umgesetzt wurde. Dann wird der Punkt „zu validieren“ (mit Fundstelle im neueren
# Dokument). Er bleibt offen, bis Ben ihn im Audit bestätigt (abhakt).

SCHEMA_ZV = ki._obj({"umgesetzt": {"type": "array", "items": ki._obj({"id": {"type": "integer"}, "stelle": {"type": "integer"},
                                                                        "begruendung": ki._S})}})
_UMGESETZT = re.compile(r"(?i)\b(umgesetzt|erledigt|abgeschlossen|behoben|geschlossen|implementiert|eingeführt|nachgereicht|"
                        r"nachgewiesen|durchgeführt|aktualisiert|ergänzt|überarbeitet|erfolgt|vorgelegt|freigegeben|"
                        r"liegt\s+(?:jetzt\s+|nun\s+)?vor|status:?\s*(?:erledigt|done|grün|abgeschlossen))\b")
_NOCH_OFFEN = re.compile(r"(?i)\b(noch\s+(?:nicht|offen|ausstehend)|nicht\s+umgesetzt|in\s+(?:arbeit|bearbeitung|planung)|"
                         r"ausstehend|offen\b|geplant\s+bis|wird\s+nachgereicht)")
_DATUM_NAME = re.compile(r"(?<!\d)(20\d\d)[-_.]?(\d\d)[-_.]?(\d\d)(?!\d)")


def _dok_datum(d: dict) -> str:
    """Stand eines Dokuments: Datum im Dateinamen (2026-12-09_…), sonst der Zeitpunkt der Ablage."""
    m = _DATUM_NAME.search(str(d.get("name") or ""))
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else str(d.get("abgelegt") or "")[:10]


def _name_worte(name: str) -> set:
    n = _DATUM_NAME.sub(" ", _dok_basis(name))
    return {w for w in _worte(n) if not w.isdigit()}


def gleiches_thema(a: dict, b: dict) -> bool:
    """Zwei Dokumente gehören zum selben Thema: gleicher Normpunkt im Dateinamen (kap9.3, a5.35) oder ähnlicher Name."""
    ta, tb = set(_dok_tokens(a.get("name"))), set(_dok_tokens(b.get("name")))
    if ta and tb:
        return bool(ta & tb)
    wa, wb = _name_worte(a.get("name")), _name_worte(b.get("name"))
    return bool(wa and wb) and len(wa & wb) / len(wa | wb) >= 0.5


def _kandidaten(b: dict, st: list[dict], n: int = 3) -> list[tuple]:
    wb = _worte(" ".join(str(b.get(k) or "") for k in ("titel", "beschreibung", "zitat", "frage")))
    if len(wb) < 3:
        return []
    out = []
    for s in st:
        ws = _worte(s.get("text"))
        gem = len(wb & ws)
        if gem >= 2:
            out.append((gem / len(wb), s))
    out.sort(key=lambda x: -x[0])
    return out[:n]


def umsetzung_pruefen(audit_id: str, mit_ki: bool = True) -> int:
    """Offene Befunde älterer Dokumente gegen neuere Dokumente desselben Themas abgleichen. Gefunden → Feld
    zu_validieren (Fundstelle im neueren Dokument). Mit KI entscheidet die KI über die besten Textstellen, ohne KI zählt
    eine Textstelle mit denselben Stichworten und einem Wort wie „umgesetzt“, „erledigt“, „nachgereicht“.
    Von Ben verworfene Hinweise (zv_verworfen) kommen nicht wieder. Gibt die Zahl neu markierter Punkte zurück."""
    doks = [d for d in _items(audit_id, "atdokument") if d.get("status") == "geprueft"]
    if len(doks) < 2:
        return 0
    befunde = [b for b in _items(audit_id, "atbefund") if b.get("status") == "offen" and b.get("dokument")]
    status = ki.status(Z_DOKUMENTE) if mit_ki else {"bereit": False}
    texte: dict = {}

    def text(did):
        if did not in texte:
            try:
                texte[did] = stellen(audit_id, did)
            except Exception:
                texte[did] = []
        return texte[did]

    neu = 0
    nach_id = {d["_id"]: d for d in doks}
    for b in befunde:
        alt = nach_id.get(int(b["dokument"])) if str(b.get("dokument")).isdigit() else None
        if not alt:
            continue
        verworfen = set(b.get("zv_verworfen") or [])
        neuere = [d for d in doks if d["_id"] != alt["_id"] and d["_id"] not in verworfen and _dok_datum(d) > _dok_datum(alt)
                  and _dok_basis(d.get("name")) != _dok_basis(alt.get("name")) and gleiches_thema(alt, d)]
        treffer = None
        for d in sorted(neuere, key=_dok_datum, reverse=True):
            kand = _kandidaten(b, text(d["_id"]))
            if not kand:
                continue
            if status.get("bereit"):
                p = ("Ein offener Punkt aus einem älteren Bericht und Textstellen aus einem NEUEREN Bericht zum selben Thema.\n"
                     "Aufgabe: Entscheide, ob der neuere Bericht zeigt, dass der Punkt berücksichtigt bzw. umgesetzt wurde "
                     "(z. B. Maßnahme erledigt, Nachweis nachgereicht, Dokument aktualisiert). Nur wenn das klar aus einer "
                     "Textstelle hervorgeht, gib diese an; sonst bleibt die Liste leer. Nichts erfinden.\n"
                     'JSON-Format: {"umgesetzt": [{"id": <id des Punkts>, "stelle": <Nr. der Textstelle>, "begruendung": "..."}]}\n\n'
                     f"OFFENER PUNKT (id {b['_id']}, aus „{alt.get('name')}“): {b.get('titel')}: {b.get('beschreibung') or ''} "
                     f"Zitat: „{b.get('zitat') or ''}“\n\nNEUERER BERICHT „{d.get('name')}“:\n"
                     + "\n".join(f"[{s['nr']}] ({s.get('ort', '')}) {s['text']}" for _, s in kand))
                try:
                    r = ki.frage(ki.system(), p, Z_DOKUMENTE, SCHEMA_ZV) or {}
                    gut = [x for x in r.get("umgesetzt") or [] if isinstance(x, dict) and any(s["nr"] == x.get("stelle") for _, s in kand)]
                    if gut:
                        s = next(s for _, s in kand if s["nr"] == gut[0]["stelle"])
                        treffer = (d, s, str(gut[0].get("begruendung") or ""))
                    else:
                        continue
                except ki.KiFehler:
                    pass   # dann wie ohne KI
            if not treffer:
                for anteil, s in kand:
                    t = str(s.get("text") or "")
                    if anteil >= 0.3 and _UMGESETZT.search(t) and not _NOCH_OFFEN.search(t):
                        treffer = (d, s, "")
                        break
            if treffer:
                break
        alt_zv = b.get("zu_validieren")
        if treffer:
            d, s, grund = treffer
            zv = {"dokument": d["_id"], "dokument_name": d.get("name"), "nr": s["nr"], "seite": s.get("seite"),
                  "ort": s.get("ort") or "", "text": str(s.get("text") or "")[:400], "begruendung": grund}
            if not alt_zv or any(alt_zv.get(k) != zv[k] for k in ("dokument", "nr")):
                zv["am"] = db.now()
                b["zu_validieren"] = zv
                eigennotizen._speichern(audit_id, b["_id"], _ohne_id(b))
                neu += 0 if alt_zv else 1
        elif alt_zv and alt_zv.get("dokument") not in nach_id:   # neueres Dokument entfernt
            b.pop("zu_validieren")
            eigennotizen._speichern(audit_id, b["_id"], _ohne_id(b))
    return neu


def zv_verwerfen(audit_id: str, iid: int) -> dict:
    """Ben verwirft den Hinweis „zu validieren“; für dieses neuere Dokument kommt er nicht wieder."""
    b = eigennotizen._eintrag(audit_id, iid, "atbefund")
    zv = b.pop("zu_validieren", None)
    if zv:
        b.setdefault("zv_verworfen", []).append(zv.get("dokument"))
        eigennotizen._speichern(audit_id, iid, _ohne_id(b))
    return {"ok": True}


# ------------------------------------------------------------------ Übersicht und Bearbeiten

def uebersicht(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    ss = sessions(audit_id, sd)
    ab = abschluss_sessions(audit_id, sd)
    # neue Regelversion: alle Befunde einmalig; danach bei jedem Aufruf offene Punkte aus vergangenen Sessions weiterschieben
    zuordnung_nachziehen(audit_id, ss, jetzt=datetime.now(), abschluss=ab)
    if _dubletten_bei_aenderung(audit_id) is not None:
        umsetzung_pruefen(audit_id, mit_ki=False)   # Ben (16.12.2026): ältere offene Punkte im neueren Bericht umgesetzt?
    mein = eigennotizen._mein_kuerzel(sd)
    fragen = [f for f in _items(audit_id, "atfrage") if f.get("status") != "geloescht"]
    befunde = [b for b in _items(audit_id, "atbefund") if b.get("status") != "geloescht"]
    verknuepfen(audit_id, befunde)
    bilder = _screenshots_je_befund(audit_id)
    for b in befunde:
        b["screenshots"] = bilder.get(b["_id"], [])
    dokumente = _items(audit_id, "atdokument")
    rech = next(iter(_items(audit_id, "atrecherche")), None)
    from . import vorheriges_audit
    return {"vorherige": vorheriges_audit.uebersicht(audit_id), "sessions": [{k: s.get(k) for k in ("id", "nr", "stufe1", "thema", "kuerzel", "datum", "zeit", "partner", "ort",
                                                 "dauer", "anzahl", "norm", "label")} for s in ss]
                        + [{**{k: s.get(k) for k in ("id", "nr", "stufe1", "thema", "kuerzel", "datum", "zeit", "partner", "ort",
                                                      "label")}, "dauer": _minuten(s.get("zeit")), "norm": "", "abschluss": True}
                           for s in ab],
            "fragen": fragen, "befunde": befunde, "dokumente": dokumente, "recherche": rech, "mein": mein,
            "einstufungen": bericht.einstufungen(sd),
            "ki": {z: ki.status(z) for z in (Z_FRAGEN, Z_RECHERCHE, Z_DOKUMENTE, "audittrail_vorherige", "audittrail_aenderungen")},
            "internet": ki.internet(Z_RECHERCHE)}


# Ben (16.12.2026): Welche Inkonsistenzen und möglichen Feststellungen gehören zu welchem offenen Prüfpunkt? Wird der
# Prüfpunkt geschlossen (abgehakt), werden die zugehörigen mit geschlossen; wird er wieder geöffnet, auch sie.

def _worte(t: str) -> set:
    return {w[:7] for w in re.findall(r"[a-zäöüß0-9]{4,}", str(t or "").lower())}


def _merkmale(b: dict) -> tuple:
    m = b.get("_mm")
    if m is None:
        m = b["_mm"] = (_worte(" ".join(str(b.get(k) or "") for k in ("titel", "beschreibung", "zitat"))), norm_tokens(b.get("normbezug")))
    return m


def _passen_zusammen(o: dict, f: dict) -> bool:
    if o.get("dokument") and o.get("dokument") == f.get("dokument") and o.get("nr") and o.get("nr") == f.get("nr"):
        return True   # dieselbe Fundstelle
    (wo, no), (wf, nf) = _merkmale(o), _merkmale(f)
    if not wo or not wf:
        return False
    j = len(wo & wf) / len(wo | wf)
    gleiche_norm = bool(no & nf)
    return j >= 0.45 or (gleiche_norm and j >= 0.2)


def verknuepfen(audit_id: str, befunde: list[dict] | None = None) -> int:
    """Jede Inkonsistenz/mögliche Feststellung dem passenden offenen Prüfpunkt zuordnen (Feld gehoert_zu = Prüfpunkt-id,
    beim Prüfpunkt Liste zugehoerig). Gespeichert wird nur, was sich ändert."""
    if befunde is None:
        befunde = [b for b in _items(audit_id, "atbefund") if b.get("status") != "geloescht"]
    pp = [b for b in befunde if b.get("art") == "offen"]
    neu_zu: dict = {}
    for f in befunde:
        if f.get("art") == "offen":
            continue
        z = next((o["_id"] for o in pp if _passen_zusammen(o, f)), None)
        neu_zu[f["_id"]] = z
    zugehoerig: dict = {}
    for fid, z in neu_zu.items():
        if z:
            zugehoerig.setdefault(z, []).append(fid)
    n = 0
    for b in befunde:
        if b.get("art") == "offen":
            alt, neu = b.get("zugehoerig") or [], sorted(zugehoerig.get(b["_id"], []))
            if alt != neu:
                b["zugehoerig"] = neu
                eigennotizen._speichern(audit_id, b["_id"], _ohne_id(b)); n += 1
        else:
            if b.get("gehoert_zu") != neu_zu.get(b["_id"]):
                b["gehoert_zu"] = neu_zu.get(b["_id"])
                eigennotizen._speichern(audit_id, b["_id"], _ohne_id(b)); n += 1
    for b in befunde:
        b.pop("_mm", None)
    return n


def _mit_schliessen(audit_id: str, o: dict, status: str) -> int:
    """Status eines offenen Prüfpunkts an die zugehörigen Befunde weitergeben (nicht an schon umgewandelte)."""
    n = 0
    for fid in o.get("zugehoerig") or []:
        try:
            f = eigennotizen._eintrag(audit_id, int(fid), "atbefund")
        except Exception:
            continue
        if f.get("status") in ("feststellung", "geloescht"):
            continue
        if status == "besprochen" and f.get("status") == "offen":
            f["status"], f["geschlossen_mit"] = "besprochen", o["_id"]
        elif status == "offen" and f.get("geschlossen_mit") == o["_id"]:
            f["status"] = "offen"
            f.pop("geschlossen_mit", None)
        else:
            continue
        eigennotizen._speichern(audit_id, int(fid), _ohne_id(f))
        n += 1
    return n


def screenshot_zum_befund(audit_id: str, iid: int, dateien: list[dict] | None = None,
                          programm: str = "/usr/sbin/screencapture") -> dict:
    """Ben (16.12.2026): Screenshot neben dem Vermerk zur Abarbeitung – wie in „Meine Notizen“ (Bereich aufnehmen oder Bild
    ablegen/einfügen). Das Bild wird ein Screenshot der Session des Prüfpunkts (Auditordner „Screenshots“, Name = Titel)
    und steht im Notizen-Dokument zusammen mit Sachverhalt und Vermerk."""
    import base64
    from . import screenshots
    b = eigennotizen._eintrag(audit_id, iid, "atbefund")
    sid = str(b.get("session") or "")
    sid = "" if sid == ALLGEMEIN else sid
    jetzt = datetime.now()
    if not dateien:
        roh = screenshots._bild_aufnehmen(programm)
        if roh is None:
            return {"abgebrochen": True, "hinweis": screenshots.ABGEBROCHEN}
        dateien = [{"name": f"Screenshot {jetzt:%Y-%m-%d-%H-%M-%S}.png", "daten": base64.b64encode(roh).decode(),
                    "aufnahme": jetzt.isoformat(timespec="seconds")}]
    extra = {"befund": iid, "thema": str(b.get("titel") or "")[:80], "thema_manuell": True, "session": sid,
             "sessionen": [sid] if sid else [], "session_quelle": "hand", "session_manuell": True,
             "stichworte": [w for w in re.findall(r"[A-Za-zÄÖÜäöüß0-9\-]{4,}", str(b.get("titel") or ""))][:8],
             "dokumente": [], "ki_geprueft": True}
    r = eigennotizen.dateien_ablegen(audit_id, "screenshot", dateien, session=sid, extra=extra)
    if r["neu"]:
        with db.tx() as con:
            db.log(con, audit_id, "Screenshot zum Prüfpunkt", str(b.get("titel") or ""))
    return {"abgebrochen": False, **r}


def _screenshots_je_befund(audit_id: str) -> dict:
    out: dict = {}
    for d in eigennotizen._items(audit_id, "eigendatei"):
        if d.get("art") == "screenshot" and d.get("befund"):
            out.setdefault(int(d["befund"]), []).append(d["_id"])
    return out


def _screenshots_mitziehen(audit_id: str, iid: int, sid: str) -> None:
    """Wandert ein Prüfpunkt in eine andere Session, gehen seine Screenshots mit."""
    s = "" if sid == ALLGEMEIN else sid
    for d in eigennotizen._items(audit_id, "eigendatei"):
        if d.get("art") == "screenshot" and d.get("befund") == iid and d.get("session") != s:
            d["session"], d["sessionen"] = s, [s] if s else []
            eigennotizen._speichern(audit_id, d["_id"], _ohne_id(d))


def notiz_texte(audit_id: str) -> dict:
    """Session -> Vermerke der bearbeiteten Prüfpunkte für das Notizen-Dokument (ohne den Prüfpunkt selbst).
    Die Screenshots der Prüfpunkte setzt planung.notiz_texte dazu."""
    mit_bild = _screenshots_je_befund(audit_id)
    out: dict = {}
    for b in _items(audit_id, "atbefund"):
        if b.get("status") == "geloescht" or not b.get("session") or b["session"] == ALLGEMEIN:
            continue
        if not str(b.get("notiz") or "").strip() and not mit_bild.get(b["_id"]):
            continue
        # Ben (17.12.2026): der Prüfpunkt selbst (Titel, Sachverhalt, Normbezug) bleibt nur zum Bearbeiten in der App;
        # in die Notizen kommen nur sein Vermerk und – über planung.notiz_texte – seine Screenshots
        t = str(b.get("notiz") or "").strip()
        if t:
            out.setdefault(b["session"], []).append(t)
    for f in _items(audit_id, "atfrage"):   # auch Bens Vermerke zu Fragen, ohne die Frage selbst
        t = str(f.get("notiz") or "").strip()
        if t and f.get("status") != "geloescht" and f.get("session") and f["session"] != ALLGEMEIN:
            out.setdefault(f["session"], []).append(t)
    return {k: "\n\n".join(v) for k, v in out.items()}


def _kind(art: str) -> str:
    if art not in ("frage", "befund"):
        raise audits.Fehler("Unbekannte Art.")
    return "atfrage" if art == "frage" else "atbefund"


def aendern(audit_id: str, art: str, iid: int, daten: dict) -> dict:
    kind = _kind(art)
    x = eigennotizen._eintrag(audit_id, iid, kind)
    erlaubt = ("status", "frage", "notiz", "session", "bezug") if kind == "atfrage" else ("status", "notiz", "session")
    for k in erlaubt:
        if k in daten:
            v = daten[k]
            if k == "status" and v not in ("offen", "besprochen", "geloescht"):
                raise audits.Fehler("Ungültiger Status.")
            x[k] = str(v or "") if k != "status" else v
            if k == "session" and kind == "atbefund":
                x["session_manuell"] = True
                _screenshots_mitziehen(audit_id, iid, str(v or ""))
            if k == "frage":
                x["bearbeitet"] = True
    if daten.get("status") == "besprochen":
        x["besprochen_am"] = db.now()
    eigennotizen._speichern(audit_id, iid, _ohne_id(x))
    mit = 0
    if kind == "atbefund" and x.get("art") == "offen" and daten.get("status") in ("besprochen", "offen"):
        mit = _mit_schliessen(audit_id, {**x, "_id": iid}, daten["status"])
    return {"ok": True, "mitgeschlossen": mit}


def frage_neu(audit_id: str, session: str, frage: str) -> dict:
    if not frage.strip():
        raise audits.Fehler("Bitte eine Frage eingeben.")
    iid = eigennotizen._neu(audit_id, "atfrage", {"session": session or ALLGEMEIN, "frage": frage.strip(), "bezug": "",
                                                   "quelle": "eigen", "status": "offen", "am": db.now(), "bearbeitet": True})
    return {"id": iid}


def in_feststellung(h, audit_id: str, art: str, iid: int, daten: dict, post_item) -> dict:
    """Eintrag in eine Feststellung umwandeln: als Vorschlag anlegen und sofort validieren (wie in „Meine Notizen“)."""
    kind = _kind(art)
    x = eigennotizen._eintrag(audit_id, iid, kind)
    if x.get("status") == "feststellung":
        raise audits.Fehler("Dieser Eintrag ist bereits eine Feststellung.")
    sv = str(daten.get("sachverhalt") or "").strip()
    if not sv:
        raise audits.Fehler("Bitte den Sachverhalt eingeben.")
    nachweis = str(daten.get("nachweis") or "").strip()
    if not nachweis and kind == "atbefund":
        nachweis = f"Eingesehen: {x.get('dokument_name')}" + (f", {x['ort']}" if x.get("ort") else "")
    from . import nachweis_kurz   # Ben (17.12.2026): Nachweise straffen („auch in: …“ entfällt)
    nachweis = nachweis_kurz.straffen(nachweis)
    vid = eigennotizen._neu(audit_id, "vorschlag", {
        "sachverhalt": sv, "einstufung": str(daten.get("einstufung") or ""), "nachweis": nachweis,
        "normbezug": str(daten.get("normbezug") or x.get("normbezug") or x.get("bezug") or ""),
        "beleg": x.get("zitat") or x.get("frage") or "", "session": x.get("session") if x.get("session") != ALLGEMEIN else "",
        "quelle": f"audittrail-{art}-{iid}", "quelle_name": "Audittrail", "status": "offen", "modus": "audittrail"})
    res = eigennotizen.validieren(h, audit_id, vid, post_item)
    x["status"], x["feststellung_id"] = "feststellung", res.get("id")
    eigennotizen._speichern(audit_id, iid, _ohne_id(x))
    return {"ok": True, "feststellung_id": res.get("id")}
