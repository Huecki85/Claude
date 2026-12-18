"""Chatfenster zum geöffneten Audit (Ben, 17.12.2026).

Ben möchte Fragen direkt in der App stellen und prüfen können, z. B. bei Inkonsistenzen. Der Chat nutzt die KI-Anbindung
der App (Einsatzfall „audit_chat“ auf der Seite Prompts: lokale KI, Claude oder keine) und bekommt die Daten des geöffneten
Audits als Kontext: Stammdaten, Prüfergebnis, Kalkulation, Auditplanung, Teilnehmer, Feststellungen, offene Klärungen
aus dem Dokumentenimport und (gekürzt) die eigenen Notizen.

Regeln:
- Der Chat liest nur. Er ändert nichts an den Daten. Schlägt die KI eine Korrektur eines Stammdatenfeldes vor, zeigt die
  Oberfläche sie als Vorschlag mit „Übernehmen“; erst dieser Klick schreibt – über die normale Stammdaten-Anfrage, also
  mit „↶ Rückgängig“ und dem üblichen Nachziehen der Auditdokumente.
- ki.system() hängt die PRIVAT_REGEL an (private Kommunikation erscheint nie im Ergebnis).
- Der Verlauf bleibt lokal im Browser (localStorage je Audit); an die KI gehen nur die letzten Beiträge.
"""
from __future__ import annotations

import json
import re

from . import audits, db, ki, wissen

ZWECK = "audit_chat"
_FELDWERT = {"type": "object", "additionalProperties": False, "required": ["feld", "wert"],
             "properties": {"feld": {"type": "string"}, "wert": {"type": "string"}}}
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["antwort", "aenderungen", "befehle"],
          "properties": {"antwort": {"type": "string"},
                         "aenderungen": {"type": "array", "items": {
                             "type": "object", "additionalProperties": False, "required": ["feld", "wert", "begruendung"],
                             "properties": {"feld": {"type": "string"}, "wert": {"type": "string"},
                                            "begruendung": {"type": "string"}}}},
                         # Ben (18.12.2026): der Chat soll Befehle ausführen – die KI liefert nur die Parameter
                         "befehle": {"type": "array", "items": {
                             "type": "object", "additionalProperties": False,
                             "required": ["befehl", "felder", "ausser", "nur", "modus"],
                             "properties": {"befehl": {"type": "string"},
                                            "felder": {"type": "array", "items": _FELDWERT},
                                            "ausser": {"type": "array", "items": {"type": "string"}},
                                            "nur": {"type": "array", "items": {"type": "string"}},
                                            "modus": {"type": "string"}}}}}}

STANDARD_PROMPT = ("Du beantwortest Fragen des Auditors zum geöffneten Audit und prüfst die Auditdaten auf Inkonsistenzen "
                   "(z. B. Termine, Auditzeiten, Standorte, Mitarbeiterzahlen, Geltungsbereich, Planung gegen Kalkulation, "
                   "Feststellungen gegen Normbezug). Stütze dich nur auf die mitgegebenen Auditdaten und benenne, wo eine "
                   "Angabe steht (Bereich und Feld). Fehlt etwas in den Daten, sage das. Antworte knapp, sachlich und auf Deutsch.")

REGEL = ("AUSGABE: JSON mit „antwort“, „aenderungen“ und „befehle“. „antwort“ ist der Text für den Auditor (einfache "
         "Absätze oder Spiegelstriche mit „- “, kein weiteres Markdown). "
         "BEFEHLE: Verlangt der Auditor, dass etwas eingetragen, übernommen, befüllt oder geändert wird, führst du das "
         "über „befehle“ aus (die App zeigt eine Vorschau, der Auditor bestätigt mit einem Klick). Sage dann in „antwort“ "
         "kurz, was der Befehl tut, und behaupte nicht, die Daten gäben das nicht her. Mögliche Befehle:\n"
         "1. „sessions_setzen“: Felder der Sessions in der Auditplanung setzen. „felder“: Liste aus {feld, wert} mit feld "
         "„ort“ (Bereich/Abteilung), „partner“ (Teilnehmer bzw. Gesprächspartner) oder „standort“; wert genau wie vom "
         "Auditor genannt (mehrere Namen mit Komma). „ausser“: Stichworte der Sessions (Thema/Prozess), die nicht befüllt "
         "werden (z. B. „Mittagspause“, „Auditorenzeit“). „nur“: Stichworte, wenn nur bestimmte Sessions gemeint sind, sonst "
         "leer. „modus“: „ersetzen“ (Standard) oder „ergaenzen“ (an vorhandene Einträge anhängen).\n"
         "2. „prozesse_dokumente“ (nur DQS): Dokumente aus den bereitgestellten Dokumenten, Screenshots und Notizen in den "
         "Reiter „Managementsystem und seine Prozesse“ übernehmen und den Prozessen zuordnen, mit Version/Freigabedatum und "
         "Eigner. Keine weiteren Parameter (leere Listen, modus leer). Die App liest das Material dafür selbst.\n"
         "3. „stammdaten_setzen“: Stammdatenfelder setzen; „felder“ mit dem Feldschlüssel aus den Stammdaten (in eckigen "
         "Klammern) und dem Wert (Datum als JJJJ-MM-TT).\n"
         "Ohne Auftrag des Auditors keine Befehle (leere Liste). "
         "„aenderungen“: nur wenn du bei einer Prüfung ein Stammdatenfeld findest, das nach den Daten eindeutig falsch oder "
         "leer ist: {feld (Feldschlüssel), wert, begruendung mit Fundstelle}; sonst leere Liste. Du änderst selbst nichts.")

_MAX_TEXT = 600


def _kurz(v, n: int = _MAX_TEXT) -> str:
    s = re.sub(r"\s+", " ", str(v if v is not None else "")).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def _leer(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _flach(obj, n: int = _MAX_TEXT):
    """Interne Schlüssel (_id …) und leere Werte weglassen, lange Texte kürzen."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if str(k).startswith("_") or _leer(v):
                continue
            v = _flach(v, n)
            if not _leer(v):
                out[k] = v
        return out
    if isinstance(obj, list):
        return [x for x in (_flach(v, n) for v in obj) if not _leer(x)]
    if isinstance(obj, str):
        return _kurz(obj, n)
    return obj


def _j(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def _items(aid: str, kind: str) -> list[dict]:
    rows = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind=? ORDER BY position, id", (aid, kind)).fetchall()
    out = []
    for r in rows:
        d = db.pj(r["data"], {})
        if isinstance(d, dict) and d.get("status") not in ("geloescht",):
            out.append(d)
    return out


def _abschnitte(aid: str) -> list[tuple[str, str]]:
    """(Überschrift, Inhalt) in fester Reihenfolge; jeder Teil für sich fehlertolerant."""
    a = audits.get_audit(aid)
    sd = a.get("stammdaten") or {}
    teile: list[tuple[str, str]] = []

    def teil(titel, fn):
        try:
            inhalt = fn()
        except Exception as e:  # ein fehlender Bereich darf den Chat nicht verhindern
            print(f"Chat-Kontext {titel}: {e}")
            return
        if inhalt:
            teile.append((titel, inhalt if isinstance(inhalt, str) else _j(inhalt)))

    def stammdaten():
        fmap = audits.fields()
        zeilen = []
        for k, v in sd.items():
            if _leer(v) or k.startswith("_"):
                continue
            lab = (fmap.get(k) or {}).get("label") or k
            zeilen.append(f"{lab} [{k}]: {_kurz(_j(v) if isinstance(v, (list, dict)) else v, 1500)}")
        na = a.get("na") or []
        if na:
            zeilen.append("Als n.A. markiert: " + ", ".join(na))
        return "\n".join(zeilen)

    teil("AUDIT", lambda: _j({"Zertifizierungsstelle": audits.stelle_von(a), "Phase": a.get("phase"), "Status": a.get("status"),
                              "Name": a.get("name")}))
    teil("STAMMDATEN (Feldbezeichnung [Feldschlüssel]: Wert)", stammdaten)
    teil("PRÜFUNG DER STAMMDATEN DURCH DIE APP", lambda: _flach(audits.validate(aid)))

    def kalkulation():
        from . import tnc_kalkulation
        k = tnc_kalkulation.ansicht(aid)
        if not k.get("kalkulation"):
            return None
        return _j(_flach({"jahr": k.get("jahr"), "vergleich_mit_stammdaten": k.get("vergleich"),
                       "standorte_abgleich": k.get("standorte_abgleich"), "hauptstandort": k.get("hauptstandort"),
                       "daten": (k["kalkulation"] or {}).get("daten")}, 300))
    teil("KALKULATION (TNC)", lambda: (kalkulation() or "")[:8000] or None)

    def prozesse():
        if audits.stelle_von(a) != "DQS":
            return None
        from . import dqs_prozesse
        return _flach([{"nr": p.get("nr"), "prozess": p.get("prozess"), "eigner": p.get("eigner"), "referenzdokumente": p.get("refdok")}
                       for p in dqs_prozesse.aufbauen(aid)["prozesse"]], 400)
    teil("DQS: MANAGEMENTSYSTEM UND SEINE PROZESSE", prozesse)

    def planung_():
        from . import planung
        tage = []
        for t in planung.tage(aid):
            tage.append(_flach({k: v for k, v in t.items() if k not in ("roh",)}, 300))
        return tage
    teil("AUDITPLANUNG (Audittage mit Sessions)", planung_)
    teil("TEILNEHMER", lambda: _flach(_items(aid, "teilnehmer"), 200))
    teil("FESTSTELLUNGEN", lambda: _flach([{k: v for k, v in f.items() if k not in ("sachverhalt_vorher", "ki_quelle")}
                                           for f in _items(aid, "feststellung")], 800))

    def klaerungen():
        from . import dokimport
        out = []
        for l_ in dokimport.laeufe(aid):
            for k in l_.get("klaerungen") or []:
                if k.get("status", "offen") in ("offen", "zurueckgestellt") and k.get("art") != "hinweis":
                    out.append(_flach(k, 400))
        return out
    teil("OFFENE KLÄRUNGEN AUS DEM DOKUMENTENIMPORT", klaerungen)
    teil("MÖGLICHE FESTSTELLUNGEN AUS DEN NOTIZEN", lambda: _flach(
        [{k: v for k, v in x.items() if k in ("sachverhalt", "einstufung", "normbezug", "session", "status")}
         for x in _items(aid, "vorschlag")], 400))
    teil("EIGENE AUDITNOTIZEN JE SESSION (gekürzt)", lambda: _flach(
        [{k: v for k, v in n.items() if k in ("session", "notiz", "dokumente")} for n in _items(aid, "eigennotiz")], 1200))
    return teile


def _grenze() -> int:
    """Zeichen für den Auditkontext, passend zum Kontextfenster der KI."""
    if ki.wahl(ZWECK) == "claude":
        return 120000
    tokens = int(ki.einstellungen().get("ollama_kontext") or 32768)
    return max(12000, min(120000, int(tokens * 2.2)))


def kontext(aid: str, grenze: int | None = None) -> tuple[str, list[str]]:
    """Auditdaten als Text. Bereiche, die nicht mehr passen, werden gekürzt bzw. weggelassen (Liste zurück)."""
    grenze = grenze or _grenze()
    text, gekuerzt = [], []
    rest = grenze
    for titel, inhalt in _abschnitte(aid):
        if rest < 400:
            gekuerzt.append(titel)
            continue
        if len(inhalt) > rest:
            inhalt = inhalt[: rest - 1] + "…"
            gekuerzt.append(titel)
        text.append(f"### {titel}\n{inhalt}")
        rest -= len(inhalt) + len(titel) + 6
    return "\n\n".join(text), gekuerzt


def _verlauf(verlauf) -> str:
    zeilen = []
    for b in (verlauf or [])[-10:]:
        if not isinstance(b, dict):
            continue
        wer = "Auditor" if b.get("rolle") == "ich" else "Assistent"
        zeilen.append(f"{wer}: {_kurz(b.get('text'), 2000)}")
    return "\n".join(zeilen)


def antworten(aid: str, frage: str, verlauf=None) -> dict:
    frage = str(frage or "").strip()
    if not frage:
        raise audits.Fehler("Bitte eine Frage eingeben.")
    if ki.wahl(ZWECK) == "aus":
        raise audits.Fehler("Für den Chat ist keine KI gewählt (Seite „Prompts“ → Chat zum Audit).")
    ktext, gekuerzt = kontext(aid)
    wtext = ""
    try:
        wtext = wissen.kontext_fuer("feststellung", frage, 3000)
    except Exception as e:
        print(f"Chat Wissensablage: {e}")
    anweisung = ki.prompt(ZWECK) or STANDARD_PROMPT
    teile = [anweisung, REGEL, "AUDITDATEN:\n" + ktext]
    if wtext:
        teile.append(wtext)
    v = _verlauf(verlauf)
    if v:
        teile.append("BISHERIGER CHATVERLAUF:\n" + v)
    teile.append("FRAGE DES AUDITORS:\n" + frage)
    try:
        r = ki.frage(ki.system(), "\n\n".join(teile), zweck=ZWECK, schema=SCHEMA)
    except ki.KiFehler as e:
        raise audits.Fehler(str(e))
    antwort = str(r.get("antwort") or "").strip() if isinstance(r, dict) else str(r)
    return {"antwort": antwort or "(keine Antwort)", "aenderungen": aenderungen_pruefen(aid, (r or {}).get("aenderungen")),
            "befehle": befehle_ergaenzen(aid, frage, befehle_pruefen((r or {}).get("befehle"))), "gekuerzt": gekuerzt,
            "ki": ki.wahl(ZWECK)}


_AUFTRAG = re.compile(r"übernimm|uebernimm|übernehm|trag|füll|fuell|ordne|zuordn|ergänz|ergaenz|setz", re.I)


def befehle_ergaenzen(aid: str, frage: str, befehle: list[dict]) -> list[dict]:
    """Ben (18.12.2026): Die lokale KI erkennt den Befehl nicht immer. Eindeutige Aufträge, die keine weiteren
    Parameter brauchen, erkennt die App deshalb zusätzlich selbst."""
    if any(b["befehl"] == "prozesse_dokumente" for b in befehle):
        return befehle
    f = frage.lower()
    if (_AUFTRAG.search(f) and "dokument" in f and re.search(r"prozess|managementsystem", f)
            and audits.stelle_von(audits.get_audit(aid)) == "DQS"):
        befehle = befehle + [{"befehl": "prozesse_dokumente", "felder": [], "ausser": [], "nur": [], "modus": ""}]
    return befehle


def befehle_pruefen(liste) -> list[dict]:
    from . import chat_befehle
    out = []
    for b in liste if isinstance(liste, list) else []:
        if isinstance(b, dict) and str(b.get("befehl") or "").strip() in chat_befehle.BEFEHLE:
            out.append({"befehl": b["befehl"].strip(), "felder": [f for f in b.get("felder") or [] if isinstance(f, dict)],
                        "ausser": [str(x) for x in b.get("ausser") or []], "nur": [str(x) for x in b.get("nur") or []],
                        "modus": str(b.get("modus") or "")})
    return out[:4]


def aenderungen_pruefen(aid: str, liste) -> list[dict]:
    """Nur Vorschläge zu vorhandenen Stammdatenfeldern, die sich vom aktuellen Wert unterscheiden."""
    if not isinstance(liste, list):
        return []
    sd = audits.get_audit(aid).get("stammdaten") or {}
    fmap = audits.fields()
    out, gesehen = [], set()
    for x in liste:
        if not isinstance(x, dict):
            continue
        feld = str(x.get("feld") or "").strip().strip("[]")
        f = fmap.get(feld)
        if not f or feld in gesehen or feld in ("Auditname", "Standorte") or f.get("typ") in ("liste", "tabelle"):
            continue
        wert = str(x.get("wert") if x.get("wert") is not None else "").strip()
        alt = sd.get(feld)
        if isinstance(alt, (list, dict)) or str(alt or "").strip() == wert:
            continue
        gesehen.add(feld)
        out.append({"feld": feld, "label": f.get("label") or feld, "alt": "" if alt is None else str(alt), "wert": wert,
                    "begruendung": _kurz(x.get("begruendung"), 400)})
    return out[:8]
