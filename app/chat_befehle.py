"""Befehle aus dem Chat zum Audit (Ben, 18.12.2026).

Ben möchte, dass der Chat nicht nur antwortet, sondern Befehle ausführt, z. B. „Trage in jede Auditsession Bereich/
Abteilung … und Teilnehmer … ein, außer in Mittagspause und Auditorenzeit“ oder „Übernimm aus Dokumenten, Screenshots und
Notizen die Dokumente in den Reiter Managementsystem und seine Prozesse“.

Ablauf: Die Chat-KI erkennt den Befehl und liefert nur seine Parameter. Die App rechnet daraus selbst eine Vorschau
(was sich wo ändert). Erst „Ausführen“ schreibt – als normale Anfrage, also mit „↶ Rückgängig“. Beim Ausführen wird jeder
Punkt gegen den Stand der Vorschau geprüft; was sich inzwischen geändert hat, bleibt unberührt (Hinweis).

Befehle:
- sessions_setzen: Felder der Sessions in der Auditplanung (Bereich/Abteilung, Teilnehmer bzw. Gesprächspartner,
  Standort) in allen bzw. ausgewählten Sessions setzen, mit Ausnahmen (z. B. Mittagspause).
- prozesse_dokumente (nur DQS): Dokumente der Organisation aus den Audittrail-Dokumenten, Screenshots und Notizen
  lesen, den Prozessen zuordnen und in „Referenzdokumente“ eintragen – nur mit Version und/oder Freigabedatum, in
  Klammern hinter dem Namen. Eigner der Dokumente werden Eigner/Verantwortlicher des Prozesses, wenn dort noch nichts
  steht.
- stammdaten_setzen: ein Stammdatenfeld setzen (wie die bisherigen Vorschläge).
"""
from __future__ import annotations

import datetime as dt
import json
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

from . import audits, config, db, fortschritt, ki, planung, wordsync

BEFEHLE = ("sessions_setzen", "prozesse_dokumente", "stammdaten_setzen")
SESSION_FELDER = {"ort": "Bereich/Abteilung", "partner": "Teilnehmer/Gesprächspartner", "standort": "Standort"}
_FELD_ALIAS = {"bereich": "ort", "abteilung": "ort", "bereich/abteilung": "ort", "ort": "ort", "teilnehmer": "partner",
               "gesprächspartner": "partner", "gespraechspartner": "partner", "partner": "partner", "standort": "standort"}
ZWECK_DOKS = "chat_prozessdokumente"

STANDARD_PROMPT_DOKS = (
    "Lies aus dem Material alle Dokumente der Organisation (Richtlinien, Leitlinien, Verfahren, Prozessbeschreibungen, "
    "Arbeitsanweisungen, Konzepte, Handbücher, Pläne, Register, Formulare). Gib je Dokument den Namen so an, wie er im "
    "Material steht, dazu Version und Freigabedatum (bzw. Stand/Gültig ab), soweit angegeben, und den Eigner bzw. "
    "Verantwortlichen des Dokuments (Funktion oder Name, wie im Material). Prüfe für jedes Dokument genau, zu welchen "
    "Prozessen der Liste es fachlich passt (Titel, Inhalt, Normbezug), und nenne alle passenden (Nr.). Erfinde keine Version, kein Datum und keinen Eigner: was nicht im Material steht, "
    "bleibt leer. Nicht aufnehmen: Rechnungen, Angebote, Anschreiben, E-Mails, Screenshots, Auditunterlagen der "
    "Zertifizierungsstelle (Auditplan, Auditbericht). Als Name den Titel des Dokuments, nicht den Dateinamen (ohne "
    "Endung wie .pdf). Ein „Gültig bis“ oder „nächste Überprüfung“ ist kein Freigabedatum. Eigner ist eine Person oder "
    "Funktion der Organisation, nie ein Werkzeug oder eine KI.")


def _norm(t) -> str:
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _passt(text: str, stichworte: list[str]) -> bool:
    n = _norm(text)
    return any(s and s in n for s in (_norm(x) for x in stichworte or []))


# ------------------------------------------------------------------ Auditplanung: Sessions befüllen

def _zeilen(aid: str):
    for t in planung.tage(aid):
        for i, z in enumerate(t.get("zeilen") or []):
            if isinstance(z, dict):
                yield t, i, z


def vorschau_sessions(aid: str, b: dict) -> dict:
    felder = []
    for f in b.get("felder") or []:
        k = _FELD_ALIAS.get(_norm(f.get("feld")).replace(" ", "/") if isinstance(f, dict) else "", "")
        k = k or _FELD_ALIAS.get(str((f or {}).get("feld") or "").strip().lower(), "")
        if k and k not in [x[0] for x in felder]:
            felder.append((k, str(f.get("wert") or "").strip()))
    if not felder:
        raise audits.Fehler("Welches Feld der Sessions soll gesetzt werden? Möglich sind Bereich/Abteilung, Teilnehmer, Standort.")
    ergaenzen = str(b.get("modus") or "").lower().startswith("erg")
    ausser, nur = [x for x in b.get("ausser") or [] if str(x).strip()], [x for x in b.get("nur") or [] if str(x).strip()]
    aenderungen, ausgelassen = [], []
    for t, i, z in _zeilen(aid):
        thema = str(z.get("prozess") or "").strip()
        label = f"{_datum_de(t.get('datum'))} · {thema or '(ohne Thema)'}"
        if (ausser and _passt(thema, ausser)) or (nur and not _passt(thema, nur)):
            ausgelassen.append(label)
            continue
        for k, wert in felder:
            alt = str(z.get(k) or "")
            neu = wert
            if ergaenzen and alt.strip():
                teile = [x.strip() for x in re.split(r"[,;\n]", alt) if x.strip()]
                for w in re.split(r"[,;\n]", wert):
                    if w.strip() and _norm(w) not in {_norm(x) for x in teile}:
                        teile.append(w.strip())
                neu = ", ".join(teile)
            if neu != alt:
                aenderungen.append({"tag": t["_id"], "zeile": i, "thema": thema, "feld": k, "feldname": SESSION_FELDER[k],
                                    "alt": alt, "neu": neu, "label": label})
    if not aenderungen:
        raise audits.Fehler("In der Auditplanung gibt es dazu nichts zu ändern (keine passenden Sessions oder Werte schon gesetzt).")
    return {"befehl": "sessions_setzen", "titel": f"Auditplanung: {', '.join(SESSION_FELDER[k] for k, _ in felder)} in "
                                                  f"{len({(a['tag'], a['zeile']) for a in aenderungen})} Sessions",
            "aenderungen": aenderungen, "ausgelassen": ausgelassen}


def _datum_de(iso) -> str:
    d = wordsync.parse_date(str(iso or ""))
    return d.strftime("%d.%m.%Y") if d else str(iso or "")


def ausfuehren_sessions(aid: str, v: dict) -> dict:
    gesetzt, hinweise = 0, []
    je_tag: dict = {}
    for a in v.get("aenderungen") or []:
        je_tag.setdefault(int(a["tag"]), []).append(a)
    for tid, liste in je_tag.items():
        r = db.conn().execute("SELECT data FROM items WHERE id=? AND audit_id=? AND kind='audittag'", (tid, aid)).fetchone()
        if not r:
            hinweise.append("Ein Audittag gibt es nicht mehr.")
            continue
        d = db.pj(r["data"], {})
        zeilen = d.get("zeilen") or []
        for a in liste:
            i = int(a["zeile"])
            z = zeilen[i] if 0 <= i < len(zeilen) and isinstance(zeilen[i], dict) else None
            if z is None or str(z.get("prozess") or "").strip() != a.get("thema", ""):
                hinweise.append(f"„{a.get('thema')}“: Session wurde inzwischen verschoben oder gelöscht – nicht geändert.")
                continue
            if str(z.get(a["feld"]) or "") != a.get("alt", ""):
                hinweise.append(f"„{a.get('thema')}“: {a['feldname']} wurde inzwischen geändert – nicht überschrieben.")
                continue
            z[a["feld"]] = a["neu"]
            gesetzt += 1
        with db.tx() as con:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), tid, aid))
    return {"text": f"{gesetzt} Einträge in der Auditplanung gesetzt.", "hinweise": hinweise, "kind": "audittag",
            "ids": list(je_tag)}


# ------------------------------------------------------------------ DQS: Dokumente den Prozessen zuordnen

SCHEMA_DOKS = {"type": "object", "additionalProperties": False, "required": ["dokumente"], "properties": {
    "dokumente": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                             "required": ["name", "version", "freigabe", "eigner", "prozesse"],
                                             "properties": {"name": {"type": "string"}, "version": {"type": "string"},
                                                            "freigabe": {"type": "string"}, "eigner": {"type": "string"},
                                                            "prozesse": {"type": "array", "items": {"type": "string"}}}}}}}

_META = re.compile(r"version|revision|\bstand\b|freigabe|freigegeben|gültig|gueltig|eigner|verantwortlich|owner|"
                   r"erstellt|geprüft|geprueft|änderungshistorie|aenderungshistorie|dokumentenlenkung|ausgabe|\bv\s?\d", re.I)


def _dokumenttext(aid: str, d: dict) -> str:
    """Anfang des Dokuments (Titelblatt, Kopf) plus alle Absätze mit Lenkungsangaben (Version, Freigabe, Eigner)."""
    from . import audittrail
    try:
        st = audittrail.stellen(aid, d["_id"])
    except Exception as e:
        print(f"Chat-Befehl: Dokument {d.get('name')}: {e}")
        return ""
    texte = [str(s.get("text") or "") for s in st]
    kopf, rest = "\n".join(texte)[:3500], []
    laenge = 0
    for t in texte[8:]:
        if _META.search(t) and laenge < 3000:
            rest.append(t[:400])
            laenge += len(t[:400])
    return kopf + ("\n…\n" + "\n".join(rest) if rest else "")


_DATUM = re.compile(r"\b\d{1,2}\.\d{1,2}\.(?:19|20)?\d{2}\b|\b(?:19|20)\d{2}-\d{2}-\d{2}\b")
_OCR: dict = {}


def _screenshot_text(aid: str, d: dict) -> str:
    from . import eigennotizen, ocr, screenshots
    p = eigennotizen.ordner(aid) / str(d.get("datei") or "")
    schluessel = d.get("hash") or str(p)
    if schluessel in _OCR:
        return _OCR[schluessel]
    text = ""
    try:
        text = ocr.text(ocr.erkennen(screenshots._als_pdf(p.read_bytes()))).strip()
    except Exception as e:
        print(f"Chat-Befehl: Texterkennung {d.get('name')}: {e}")
    _OCR[schluessel] = text
    return text


def quellen(aid: str) -> list[dict]:
    """Material je KI-Anfrage: jedes Audittrail-Dokument, jeder Screenshot, die Notizen (in Abschnitten)."""
    from . import eigennotizen
    out = []
    for d in eigennotizen._items(aid, "atdokument"):
        if d.get("status") == "geloescht":
            continue
        out.append({"art": "Dokument", "name": d.get("name") or "Dokument", "lesen": (lambda d=d: _dokumenttext(aid, d))})
    for d in eigennotizen._items(aid, "eigendatei"):
        if d.get("art") == "screenshot" and d.get("status") != "geloescht":
            out.append({"art": "Screenshot", "name": d.get("name") or d.get("thema") or "Screenshot",
                        "lesen": (lambda d=d: _screenshot_text(aid, d))})
    notizen = []
    for n in eigennotizen._items(aid, "eigennotiz"):
        t = "\n".join(str(n.get(k) or "").strip() for k in ("notiz", "dokumente") if str(n.get(k) or "").strip())
        if t:
            notizen.append(t)
    for i, teil in enumerate(ki.abschnitte("\n\n".join(notizen), 9000), 1):
        out.append({"art": "Notizen", "name": f"Notizen Teil {i}", "lesen": (lambda teil=teil: teil)})
    return out


def _version_text(x: dict) -> str:
    v = str(x.get("version") or "").strip()
    v = re.sub(r"^(version|ver\.?|v\.?|revision|rev\.?)\s*", "", v, flags=re.I).strip()
    f = str(x.get("freigabe") or "").strip()
    fd = wordsync.parse_date(f)
    f = fd.strftime("%d.%m.%Y") if fd else f
    return ", ".join(t for t in (f"Version {v}" if v else "", f"Freigabe {f}" if f else "") if t)


def _grundname(zeile: str) -> str:
    return _norm(re.sub(r"\s*\([^()]*\)\s*$", "", str(zeile or "")))


def _neuer(a: dict, b: dict) -> bool:
    """Ist b aktueller als a? (Freigabedatum, sonst Version)"""
    da, dbb = wordsync.parse_date(str(a.get("freigabe") or "")), wordsync.parse_date(str(b.get("freigabe") or ""))
    if da and dbb and da != dbb:
        return dbb > da
    va = [int(x) for x in re.findall(r"\d+", str(a.get("version") or ""))]
    vb = [int(x) for x in re.findall(r"\d+", str(b.get("version") or ""))]
    return vb > va


def vorschau_prozesse(aid: str, b: dict | None = None) -> dict:
    from . import dqs_prozesse
    a = audits.get_audit(aid)
    if audits.stelle_von(a) != "DQS":
        raise audits.Fehler("Den Reiter „Managementsystem und seine Prozesse“ gibt es nur bei DQS-Audits.")
    if ki.wahl(ZWECK_DOKS) == "aus":
        raise audits.Fehler("Für „Dokumente den Prozessen zuordnen“ ist keine KI gewählt (Seite „Prompts“ → Chat zum Audit).")
    stand = dqs_prozesse.aufbauen(aid)
    prozesse = stand["prozesse"]
    if not prozesse:
        raise audits.Fehler("Im Reiter „Managementsystem und seine Prozesse“ gibt es noch keine Prozesse.")
    liste = "\n".join(f"{p['nr']}: {p['prozess']}" + (f" (Thema: {p['thema']})" if p.get("thema") and p["thema"] != p["prozess"] else "")
                      for p in prozesse)
    q = quellen(aid)
    if not q:
        raise audits.Fehler("Es gibt noch kein Material: Dokumente im Audittrail ablegen, Screenshots oder Notizen erfassen.")
    anweisung = ki.prompt(ZWECK_DOKS) or STANDARD_PROMPT_DOKS
    gefunden, fehler, gelesen = [], [], 0
    for n, s in enumerate(q, 1):
        fortschritt.melden(f"{s['art']} {n}/{len(q)}: {s['name']}")
        text = (s["lesen"]() or "").strip()
        if len(text) < 15:
            continue
        # Ben (18.12.2026): 87 Quellen einzeln dauerten mit der lokalen KI 11 Minuten. Screenshots und Notizen ohne
        # jede Versions-/Datumsangabe können kein eintragbares Dokument liefern und werden übersprungen.
        if s["art"] != "Dokument" and not (_META.search(text) or _DATUM.search(text)):
            continue
        gelesen += 1
        prompt = (f"{anweisung}\n\nPROZESSE (Nr.: Prozess):\n{liste}\n\nMATERIAL ({s['art']} „{s['name']}“):\n{text[:12000]}\n\n"
                  "AUSGABE: JSON {\"dokumente\": [{\"name\", \"version\", \"freigabe\" (Datum wie im Material), \"eigner\", "
                  "\"prozesse\" (Liste der Nr.)}]}. Leere Liste, wenn keine Dokumente genannt sind.")
        if s["art"] == "Dokument":
            prompt += (f" Das Material ist selbst ein Dokument der Organisation (Dateiname „{s['name']}“): nimm es mit "
                       "seinem Titel auf, wenn Version oder Freigabedatum darin stehen.")
        try:
            r = ki.frage(ki.system(), prompt, zweck=ZWECK_DOKS, schema=SCHEMA_DOKS)
        except ki.KiFehler as e:
            fehler.append(f"{s['name']}: {e}")
            continue
        for x in (r or {}).get("dokumente") or []:
            if isinstance(x, dict) and str(x.get("name") or "").strip():
                gefunden.append({**x, "quelle": f"{s['art']} „{s['name']}“"})
    try:
        team = [n for n, _ in planung.team_teilnehmer(a.get("stammdaten") or {})]
    except Exception:
        team = []
    kontext = {"personen": _personen(aid), "sessions": _sessions(aid), "team": team,
               "ki": ki.wahl(ZWECK_ABGLEICH) != "aus"}
    return _prozesse_auswerten(prozesse, gefunden, fehler, gelesen, kontext)


_ENDUNG = re.compile(r"\.(pdf|docx?|xlsx?|xlsm|pptx?|txt|rtf|odt|png|jpe?g|msg|eml)$", re.I)
_KEIN_DOKUMENT = re.compile(r"rechnung|anschreiben|angebot|invoice|bildschirmfoto|screenshot|e-?mail\b|lieferschein|"
                            r"auditplan|auditbericht|auditprogramm|zertifikat", re.I)
_KEIN_EIGNER = re.compile(r"\b(claude|chatgpt|gpt|copilot|gemini|ollama|ki|ai|unbekannt|n/?a|keine angabe)\b", re.I)


def _bereinigen(x: dict, heute: dt.date | None = None) -> dict | None:
    """Name ohne Dateiendung, keine Rechnungen/Schreiben, kein Werkzeug als Eigner, kein Freigabedatum in der Zukunft."""
    heute = heute or dt.date.today()
    name = _ENDUNG.sub("", str(x.get("name") or "").strip())
    name = re.sub(r"\s+", " ", name.replace("_", " ")).strip(" -–·")
    if len(name) < 3 or _KEIN_DOKUMENT.search(name):
        return None
    eigner = str(x.get("eigner") or "").strip()
    if _KEIN_EIGNER.search(eigner):
        eigner = ""
    freigabe = str(x.get("freigabe") or "").strip()
    d = wordsync.parse_date(freigabe)
    if d and (d.date() if hasattr(d, "date") else d) > heute:   # „gültig bis“ statt Freigabe
        freigabe = ""
    return {**x, "name": name, "eigner": eigner, "freigabe": freigabe}


def _klammer(n: str) -> str:
    m = re.search(r"\(([^()]*)\)\s*$", n)
    return _norm(m.group(1)) if m else ""


def _gleich(a: str, b: str) -> bool:
    """Gleiches Dokument? „IS-Politik“ = „Leitlinie zur Informationssicherheit (IS-Politik)“, kleine Abweichungen."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na == nb or _klammer(a) == nb or _klammer(b) == na:
        return True
    kurz, lang = sorted((na, nb), key=len)
    if len(kurz) >= 8 and len(kurz) >= 0.6 * len(lang) and re.search(rf"(^| ){re.escape(kurz)}( |$)", lang):
        return True
    return SequenceMatcher(None, na, nb).ratio() >= 0.88


def _prozesse_auswerten(prozesse: list[dict], gefunden: list[dict], fehler: list[str], gelesen: int,
                        kontext: dict | None = None) -> dict:
    nrs = {_norm(p["nr"]): p for p in prozesse}
    namen = {_norm(p["prozess"]): p for p in prozesse}
    ohne_version, ohne_prozess = [], []
    doks: dict = {}
    # Gruppen gleicher Dokumente (auch „IS-Politik“ = „Leitlinie zur Informationssicherheit (IS-Politik)“)
    gruppen: list[list[dict]] = []
    for x in gefunden:
        y = _bereinigen(x)
        if not y:
            continue
        g = next((g for g in gruppen if any(_gleich(z["name"], y["name"]) for z in g)), None)
        if g is None:
            gruppen.append([y])
        else:
            g.append(y)
    for g in gruppen:
        titel = max((z["name"] for z in g), key=len)   # der ausführlichere Titel bleibt
        mit = [z for z in g if _version_text(z)]
        if not mit:
            ohne_version.append(titel)
            continue
        beste = mit[0]
        for z in mit[1:]:
            if _neuer(beste, z):
                beste = z
        eigner = Counter(str(z.get("eigner") or "").strip() for z in g if str(z.get("eigner") or "").strip())
        doks[_norm(titel)] = {**beste, "name": titel,
                              "eigner": eigner.most_common(1)[0][0] if eigner else "",
                              "prozesse": list(dict.fromkeys(nr for z in g for nr in (z.get("prozesse") or [])))}
    je_prozess: dict = {}
    for x in doks.values():
        ziele = []
        for nr in x.get("prozesse") or []:
            p = nrs.get(_norm(nr)) or namen.get(_norm(nr))
            if not p:   # „P01 Kontext …“ oder nur die Nummer ohne führende Null
                m = re.match(r"\s*([A-Za-z]+)\.?\s*0*(\d+)", str(nr))
                if m:
                    p = next((q for q in prozesse if re.match(rf"{m.group(1)}\.?\s*0*{m.group(2)}$", str(q["nr"]), re.I)), None)
            if p and p not in ziele:
                ziele.append(p)
        for p in ziele:
            je_prozess.setdefault(p["prozess"], []).append(x)
    # Ben (18.12.2026): „überall ein Eigner/Verantwortlicher“ und möglichst überall Dokumente → Abgleich über alle Prozesse
    abgleich = _abgleich(prozesse, list(doks.values()), je_prozess, kontext) if kontext is not None else {}
    zugeordnet = {_norm(x["name"]) for liste in je_prozess.values() for x in liste}
    ohne_prozess = [f"{x['name']} ({_version_text(x)})" for k, x in doks.items() if k not in zugeordnet]
    aenderungen, ohne_dokument = [], []
    for p in prozesse:
        liste = je_prozess.get(p["prozess"]) or []
        alt_zeilen = [z for z in str(p.get("refdok") or "").splitlines() if z.strip()]
        neu_zeilen = list(alt_zeilen)
        for x in sorted(liste, key=lambda d: _norm(d["name"])):
            zeile = x.get("zeile") or f"{str(x['name']).strip()} ({_version_text(x)})"
            g = _norm(x["name"])
            pos = next((i for i, z in enumerate(neu_zeilen) if _grundname(z) == g), None)
            if pos is None:
                neu_zeilen.append(zeile)
            elif not x.get("zeile"):
                neu_zeilen[pos] = zeile
        if not neu_zeilen:
            ohne_dokument.append(f"{p['nr']} {p['prozess']}".strip())
        eigner_alt = str(p.get("eigner") or "").strip()
        eigner = Counter(str(x.get("eigner") or "").strip() for x in liste
                         if str(x.get("eigner") or "").strip() and not x.get("zeile"))
        eigner_neu = eigner_alt or ", ".join(e for e, _ in eigner.most_common(2))
        eigner_grund = "laut Dokument" if eigner_neu and not eigner_alt else ""
        if not eigner_neu and abgleich.get(p["prozess"]):
            eigner_neu, eigner_grund = abgleich[p["prozess"]]
        hinweis = ""
        if eigner_alt and eigner and _norm(eigner.most_common(1)[0][0]) not in _norm(eigner_alt):
            hinweis = f"In den Dokumenten steht als Eigner „{eigner.most_common(1)[0][0]}“ – Eintrag bleibt."
        refdok_neu = "\n".join(neu_zeilen)
        if refdok_neu != "\n".join(alt_zeilen) or eigner_neu != eigner_alt:
            aenderungen.append({"prozess": p["prozess"], "nr": p["nr"], "refdok_alt": str(p.get("refdok") or ""),
                                "refdok_neu": refdok_neu, "eigner_alt": eigner_alt, "eigner_neu": eigner_neu,
                                "eigner_grund": eigner_grund, "hinweis": hinweis,
                                "neu": [z for z in neu_zeilen if z not in alt_zeilen]})
    if not aenderungen and not ohne_prozess and doks:
        raise audits.Fehler(f"Alle {len(doks)} gefundenen Dokumente mit Version/Freigabedatum stehen bereits in der Tabelle"
                            " und jeder Prozess hat einen Eigner.")
    if not aenderungen and not ohne_prozess:
        raise audits.Fehler("Im Material wurden keine Dokumente mit Version oder Freigabedatum gefunden"
                            + (f" (gelesen: {gelesen} Quellen; Fehler: {'; '.join(fehler)[:300]})" if fehler else f" (gelesen: {gelesen} Quellen).")
                            + (f" Ohne Version/Datum: {', '.join(sorted(set(ohne_version))[:15])}." if ohne_version else ""))
    return {"befehl": "prozesse_dokumente", "titel": f"Managementsystem und Prozesse: Eigner und Dokumente in {len(aenderungen)} Prozessen",
            "aenderungen": aenderungen, "ohne_version": sorted(set(ohne_version)), "ohne_prozess": ohne_prozess,
            "ohne_dokument": ohne_dokument, "fehler": fehler, "gelesen": gelesen}


# ------------------------------------------------------------------ Abgleich: Eigner und Dokumente für jeden Prozess

ZWECK_ABGLEICH = "chat_prozesse_abgleich"
STANDARD_PROMPT_ABGLEICH = (
    "Du prüfst die Prozessliste eines Managementsystems (ISO/IEC 27001). Jeder Prozess braucht einen Eigner bzw. "
    "Verantwortlichen, und möglichst jeder Prozess soll die passenden Dokumente der Organisation haben. "
    "1) Eigner: Wähle für jeden Prozess die Person der Organisation, die fachlich verantwortlich ist. Grundlage sind die "
    "Teilnehmer mit ihrer Funktion, die Teilnehmer der Audit-Session zum selben Thema und die Eigner der zugeordneten "
    "Dokumente. Faustregeln: Leitung, Kontext, Politik, Ziele, Managementbewertung → Geschäftsführung (CEO); "
    "ISMS, Risiko, Audit, Vorfälle, Awareness → ISB; IT-Betrieb, Technik, Zugang, Netz, Backup, Entwicklung → CTO bzw. "
    "IT-Leitung; Personal → Personalverantwortliche; Lieferanten → Einkauf; Datenschutz → DSB. Gib den Namen so an, wie "
    "er in der Teilnehmerliste steht, mit Funktion in Klammern, z. B. „Max Muster (ISB)“. Nimm nie einen Auditor, eine "
    "KI oder ein Werkzeug. 2) Dokumente: Prüfe für jeden Prozess genau jedes Dokument der Liste und nenne alle, die "
    "fachlich zum Prozess gehören (Titel, Inhalt, Normbezug); ein Dokument darf zu mehreren Prozessen gehören. Nenne nur "
    "Dokumente aus der Liste, unverändert, und erfinde keine. Begründe den Eigner in wenigen Worten.")
SCHEMA_ABGLEICH = {"type": "object", "additionalProperties": False, "required": ["prozesse"], "properties": {
    "prozesse": {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                            "required": ["nr", "eigner", "grund", "dokumente"],
                                            "properties": {"nr": {"type": "string"}, "eigner": {"type": "string"},
                                                           "grund": {"type": "string"},
                                                           "dokumente": {"type": "array", "items": {"type": "string"}}}}}}}

# Fachgebiete: Prozess und Dokument gehören zusammen, wenn sie ein Stichwort desselben Gebiets enthalten (ohne KI)
GEBIETE = [
    ("leitung", r"leitung|leitlinie|politik|policy|kontext|interessierte|geltungsbereich|anwendungsbereich|(?<![a-zäöüß])ziele?\b|"
                r"managementbewertung|management ?review|führung|fuehrung|organisation|(?<![a-zäöüß])rollen|isms|(?<![a-zäöüß])handbuch"),
    ("risiko", r"risiko|risk|erklärung zur anwendbarkeit|soa\b|anwendbarkeit|schutzbedarf|bedrohung"),
    ("dokumentation", r"dokumentenlenkung|lenkung|dokumentation|aufzeichnung|vorlage"),
    ("audit", r"internes? audit|auditprogramm intern|bewertung|überwachung|ueberwachung|messung|kennzahl|kpi|wirksamkeit"),
    ("verbesserung", r"verbesserung|korrektur|nichtkonformit|abweichung|massnahme|maßnahme"),
    ("personal", r"personal|mitarbeit|onboarding|offboarding|eintritt|austritt|schulung|awareness|sensibilis|kompetenz|"
                 r"bewusstsein|vertraulichkeit|verpflichtung|disziplinar"),
    ("lieferant", r"lieferant|dienstleister|beschaffung|einkauf|auftragsverarbeit|outsourc|vertrag|cloud"),
    ("asset", r"asset|inventar|(?<![a-zäöüß])werte|klassifi|kennzeichnung|informationsaustausch|datenträger|datentraeger|entsorgung|löschung"),
    ("zugang", r"zugang|zugriff|berechtigung|identit|passwort|kennwort|authentifi|benutzer|rechte|privilegiert|mfa"),
    ("physisch", r"physisch|gebäude|gebaeude|zutritt|besucher|perimeter|facility|umgebung|clean desk|arbeitsplatz|"
                 r"versorgung|verkabelung"),
    ("betrieb", r"betrieb|änderung|aenderung|change|kapazität|kapazitaet|malware|virenschutz|schwachstell|patch|"
                r"konfiguration|penetration|härtung|haertung|backup|datensicherung|protokoll|logging|überwachung|monitoring|"
                r"zeitsynchron|software ?install"),
    ("netz", r"netz|netzwerk|firewall|segment|fernzugriff|vpn|web ?filter|telearbeit|homeoffice|mobil"),
    ("krypto", r"krypto|verschlüssel|verschluessel|schlüssel|schluessel|zertifikatsverwaltung"),
    ("entwicklung", r"entwicklung|software|sdlc|(?<![a-zäöüß])programm|(?<![a-zäöüß])code|(?<![a-zäöüß])test|projekt|anforderungsmanagement"),
    ("vorfall", r"vorfall|incident|störung|stoerung|ereignis|meldung|forensi|beweis"),
    ("notfall", r"notfall|kontinuität|kontinuitaet|bcm|krise|wiederanlauf|wiederherstell|ikt-bereitschaft|resilienz"),
    ("recht", r"(?<![a-zäöüß])recht|gesetz|compliance|datenschutz|dsgvo|privatsphäre|urheber|regulator|enwg|kritis|anforderung"),
    ("ot", r"leittechnik|netzleit|fernwirk|scada|prozessnetz|ot\b|steuerung|energieanlage"),
]
_GEBIET_RE = [(n, re.compile(m, re.I)) for n, m in GEBIETE]
# Funktion des Verantwortlichen je Fachgebiet (Reihenfolge = Vorrang; „isb“ als Rückfall für alles Übrige)
ROLLE = {"leitung": ["ceo", "geschäftsführ", "geschaeftsfuehr", "vorstand", "leitung"],
         "personal": ["personal", "hr", "human"], "lieferant": ["einkauf", "beschaffung", "lieferant"],
         "physisch": ["facility", "haustechnik", "gebäude", "standort"], "recht": ["datenschutz", "dsb", "compliance", "recht"],
         "zugang": ["cto", "it-leit", "it leit", "administrat", "it"], "betrieb": ["cto", "it-leit", "it leit", "betrieb", "it"],
         "netz": ["cto", "it-leit", "it leit", "netz", "it"], "krypto": ["cto", "it-leit", "it"],
         "entwicklung": ["cto", "entwicklung", "it"], "ot": ["leittechnik", "netzleit", "technik", "cto"],
         "notfall": ["bcm", "notfall", "isb", "cto"]}
_ISB = ["isb", "informationssicherheit", "ciso", "isms"]


def _gebiete(text: str) -> set:
    return {n for n, r in _GEBIET_RE if r.search(str(text or ""))}


def _personen(aid: str) -> list[dict]:
    """Personen der Organisation (Teilnehmer, Teilnehmer der Sessions) – ohne Auditteam."""
    try:
        sd = audits.get_audit(aid).get("stammdaten") or {}
    except Exception:
        sd = {}
    team = {_norm(n) for n, _ in planung.team_teilnehmer(sd)}
    out, gesehen = [], set()
    for t in planung._items(aid, "teilnehmer"):
        n = str(t.get("name") or "").strip()
        if n and _norm(n) not in team and _norm(n) not in gesehen:
            gesehen.add(_norm(n))
            out.append({"name": n, "funktion": str(t.get("funktion") or "").strip()})
    for _, _, z in _zeilen(aid):
        for n in re.split(r"[,;/\n]|\bund\b", str(z.get("partner") or "")):
            n = n.strip(" -–()")
            if len(n) > 2 and _norm(n) not in team and _norm(n) not in gesehen:
                gesehen.add(_norm(n))
                out.append({"name": n, "funktion": ""})
    return out


def _sessions(aid: str) -> list[dict]:
    out, gesehen = [], set()
    for _, _, z in _zeilen(aid):
        th = str(z.get("thema") or "").strip()
        k = (_norm(th), _norm(z.get("partner")), _norm(z.get("ort")))
        if th and str(z.get("partner") or z.get("ort") or "").strip() and k not in gesehen:
            gesehen.add(k)
            out.append({"thema": th, "abteilung": str(z.get("ort") or "").strip(), "teilnehmer": str(z.get("partner") or "").strip()})
    return out


def _person_text(p: dict) -> str:
    return f"{p['name']} ({p['funktion']})" if p.get("funktion") else p["name"]


def _person_fuer(personen: list[dict], stichworte: list[str]) -> dict | None:
    for s in stichworte:
        for p in personen:
            f = _norm(p.get("funktion"))
            if f and re.search(rf"(^| |-){re.escape(_norm(s))}", f):
                return p
    return None


def _eigner_lokal(p: dict, personen: list[dict], sessions: list[dict]) -> tuple[str, str]:
    """Eigner ohne KI: Teilnehmer der Session zum Thema, sonst Funktion nach Fachgebiet, sonst ISB/Leitung."""
    ziel = _norm(p.get("thema") or p.get("prozess"))
    for s in sessions:
        t = _norm(s["thema"])
        if t and ziel and (t == ziel or (min(len(t), len(ziel)) >= 6 and (t in ziel or ziel in t))
                           or SequenceMatcher(None, t, ziel).ratio() >= 0.8):
            namen = [n.strip(" -–()") for n in re.split(r"[,;/\n]|\bund\b", s["teilnehmer"]) if len(n.strip()) > 2]
            for n in namen:
                q = next((q for q in personen if _norm(q["name"]) == _norm(n)), None)
                if q:
                    return _person_text(q), f"Teilnehmer der Session „{s['thema']}“"
            if namen:
                return namen[0], f"Teilnehmer der Session „{s['thema']}“"
    geb = _gebiete(f"{p.get('prozess')} {p.get('thema')}")
    for g in [g for g, _ in GEBIETE if g in geb]:
        q = _person_fuer(personen, ROLLE.get(g, []))
        if q:
            return _person_text(q), f"Funktion passt zum Fachgebiet ({q.get('funktion')})"
    q = _person_fuer(personen, _ISB) or _person_fuer(personen, ROLLE["leitung"])
    if q:
        return _person_text(q), f"keine Fachfunktion gefunden – {q.get('funktion')} als Gesamtverantwortliche/r"
    if personen:
        return _person_text(personen[0]), "einzige bekannte Person der Organisation – bitte prüfen"
    return "ISB", "keine Teilnehmer erfasst – bitte Namen ergänzen"


def _dokumente_lokal(p: dict, katalog: list[dict]) -> list[dict]:
    geb = _gebiete(f"{p.get('prozess')} {p.get('thema')}")
    if not geb:
        return []
    return [d for d in katalog if _gebiete(d["name"]) & geb]


def _katalog(doks: list[dict], prozesse: list[dict]) -> list[dict]:
    """Alle Dokumente mit Version/Datum: neu gefundene und solche, die schon bei einem Prozess stehen."""
    out = list(doks)
    for p in prozesse:
        for z in str(p.get("refdok") or "").splitlines():
            z = z.strip()
            if z and "(" in z and not any(_gleich(d["name"], _grundname(z)) or _norm(d["name"]) == _grundname(z) for d in out):
                out.append({"name": re.sub(r"\s*\([^()]*\)\s*$", "", z), "zeile": z, "eigner": ""})
    return out


def _abgleich(prozesse: list[dict], doks: list[dict], je_prozess: dict, kontext: dict) -> dict:
    """Ergänzt je_prozess um passende Dokumente; liefert {prozess: (eigner, begründung)} für Prozesse ohne Eigner."""
    personen, sessions = kontext.get("personen") or [], kontext.get("sessions") or []
    katalog = _katalog(doks, prozesse)
    team = {_norm(n) for n in kontext.get("team") or []}
    ki_eigner: dict = {}
    if kontext.get("ki") and katalog + personen:
        anweisung = ki.prompt(ZWECK_ABGLEICH) or STANDARD_PROMPT_ABGLEICH
        pers = "\n".join(f"- {_person_text(p)}" for p in personen) or "(keine erfasst)"
        sess = "\n".join(f"- {s['thema']}: Abteilung {s['abteilung'] or '–'}; Teilnehmer {s['teilnehmer'] or '–'}"
                         for s in sessions[:80]) or "(keine)"
        dok = "\n".join(f"- {d['name']}" + (f" (Eigner: {d['eigner']})" if d.get("eigner") else "") for d in katalog) or "(keine)"
        for i in range(0, len(prozesse), 10):
            teil = prozesse[i:i + 10]
            fortschritt.melden(f"Abgleich Eigner und Dokumente: Prozesse {i + 1}–{i + len(teil)} von {len(prozesse)}")
            pl = "\n".join(
                f"- {p['nr']}: {p['prozess']}" + (f" (Thema: {p['thema']})" if p.get("thema") and p["thema"] != p["prozess"] else "")
                + f"; Controls: {', '.join((p.get('iso27001') or [])[:12]) or '–'}"
                + f"; Eigner bisher: {p.get('eigner') or '–'}"
                + f"; Dokumente bisher: {', '.join(x['name'] for x in je_prozess.get(p['prozess']) or []) or str(p.get('refdok') or '').replace(chr(10), ', ') or '–'}"
                for p in teil)
            prompt = (f"{anweisung}\n\nPERSONEN DER ORGANISATION:\n{pers}\n\nAUDIT-SESSIONS:\n{sess}\n\n"
                      f"DOKUMENTE (mit Version/Freigabe):\n{dok}\n\nPROZESSE:\n{pl}\n\n"
                      "AUSGABE: JSON {\"prozesse\": [{\"nr\", \"eigner\", \"grund\", \"dokumente\": [Namen aus der Liste]}]} – "
                      "für jeden Prozess der Liste genau ein Eintrag.")
            try:
                r = ki.frage(ki.system(), prompt, zweck=ZWECK_ABGLEICH, schema=SCHEMA_ABGLEICH)
            except ki.KiFehler as e:
                print(f"Chat-Befehl Abgleich: {e}")
                continue
            for x in (r or {}).get("prozesse") or []:
                if not isinstance(x, dict):
                    continue
                p = next((q for q in teil if _norm(q["nr"]) == _norm(x.get("nr")) or _norm(q["prozess"]) == _norm(x.get("nr"))), None)
                if not p:
                    continue
                e = str(x.get("eigner") or "").strip()
                if e and not _KEIN_EIGNER.search(e) and not any(t and t in _norm(e) for t in team):
                    ki_eigner[p["prozess"]] = (e, ("KI: " + str(x.get("grund") or "").strip()).strip(": "))
                for n in x.get("dokumente") or []:
                    d = next((d for d in katalog if _norm(d["name"]) == _norm(n)), None) \
                        or next((d for d in katalog if _gleich(d["name"], str(n))), None)
                    liste = je_prozess.setdefault(p["prozess"], [])
                    if d and not any(_norm(y["name"]) == _norm(d["name"]) for y in liste) \
                            and _norm(d["name"]) not in {_grundname(z) for z in str(p.get("refdok") or "").splitlines() if z.strip()}:
                        liste.append(d)
    # Dokumente, die noch bei keinem Prozess stehen: zu den Prozessen desselben Fachgebiets
    belegt = {_norm(x["name"]) for liste in je_prozess.values() for x in liste} | \
             {_grundname(z) for p in prozesse for z in str(p.get("refdok") or "").splitlines() if z.strip()}
    for d in katalog:
        if _norm(d["name"]) in belegt:
            continue
        geb = _gebiete(d["name"])
        for p in prozesse:
            if geb and geb & _gebiete(f"{p.get('prozess')} {p.get('thema')}"):
                je_prozess.setdefault(p["prozess"], []).append(d)
    out = {}
    for p in prozesse:
        liste = je_prozess.setdefault(p["prozess"], [])
        vorhanden = [z for z in str(p.get("refdok") or "").splitlines() if z.strip()]
        if not liste and not vorhanden:   # ohne KI-Treffer: Stichworte desselben Fachgebiets
            for d in _dokumente_lokal(p, katalog):
                liste.append(d)
        if not liste:
            je_prozess.pop(p["prozess"], None)
        if not str(p.get("eigner") or "").strip():
            out[p["prozess"]] = ki_eigner.get(p["prozess"]) or _eigner_lokal(p, personen, sessions)
    return out


def ausfuehren_prozesse(aid: str, v: dict) -> dict:
    from . import dqs_prozesse
    aktuell = {p["prozess"]: p for p in dqs_prozesse.aufbauen(aid)["prozesse"]}
    gesetzt, hinweise = 0, []
    for a in v.get("aenderungen") or []:
        p = aktuell.get(a.get("prozess"))
        if not p:
            hinweise.append(f"Prozess „{a.get('prozess')}“ gibt es nicht mehr.")
            continue
        daten = {"prozess": p["prozess"]}
        if str(p.get("refdok") or "") == a.get("refdok_alt", ""):
            daten["refdok"] = a["refdok_neu"]
        else:
            hinweise.append(f"„{p['prozess']}“: Referenzdokumente wurden inzwischen geändert – nicht überschrieben.")
        if a.get("eigner_neu") != a.get("eigner_alt"):
            if str(p.get("eigner") or "").strip() == a.get("eigner_alt", ""):
                daten["eigner"] = a["eigner_neu"]
            else:
                hinweise.append(f"„{p['prozess']}“: Eigner wurde inzwischen geändert – nicht überschrieben.")
        if len(daten) > 1:
            dqs_prozesse.aendern(aid, {"prozess": daten})
            gesetzt += 1
    alt = gespeichert(aid, "prozesse_dokumente")
    if alt:
        alt["ausgefuehrt"] = db.now()
        _ablage(aid, "prozesse_dokumente").write_text(json.dumps(alt, ensure_ascii=False), encoding="utf-8")
    return {"text": f"{gesetzt} Prozesse im Reiter „Managementsystem und seine Prozesse“ ergänzt.", "hinweise": hinweise,
            "kind": "msprozesse", "ids": []}


# ------------------------------------------------------------------ Stammdaten

def vorschau_stammdaten(aid: str, b: dict) -> dict:
    from . import chat
    vs = chat.aenderungen_pruefen(aid, b.get("felder") and [{"feld": f.get("feld"), "wert": f.get("wert"), "begruendung": ""}
                                                            for f in b.get("felder") or [] if isinstance(f, dict)])
    if not vs:
        raise audits.Fehler("Kein gültiges Stammdatenfeld zum Ändern gefunden.")
    return {"befehl": "stammdaten_setzen", "titel": "Stammdaten ändern", "aenderungen": vs}


def ausfuehren_stammdaten(aid: str, v: dict) -> dict:
    sd = audits.get_audit(aid)["stammdaten"]
    werte, hinweise = {}, []
    for a in v.get("aenderungen") or []:
        if str(sd.get(a["feld"]) or "") != a.get("alt", ""):
            hinweise.append(f"{a.get('label')}: inzwischen geändert – nicht überschrieben.")
            continue
        werte[a["feld"]] = a["wert"]
    return {"text": f"{len(werte)} Stammdatenfelder geändert.", "hinweise": hinweise, "kind": "stammdaten", "werte": werte}


# ------------------------------------------------------------------ Verteiler

def _ablage(aid: str, name: str):
    if not re.fullmatch(r"\w+", aid) or name not in BEFEHLE:
        raise audits.Fehler("Ungültige Angabe.")
    p = config.data_dir() / "chat"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{aid}_{name}.json"


def gespeichert(aid: str, name: str) -> dict:
    """Letzte Vorschau eines Befehls (Ben, 18.12.2026: die Auswertung dauert Minuten – sie darf beim Neuladen oder
    Reiterwechsel nicht verloren gehen)."""
    p = _ablage(aid, name)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def vorschau(aid: str, b: dict) -> dict:
    name = str((b or {}).get("befehl") or "")
    audits.get_audit(aid)
    if name == "prozesse_dokumente":
        try:
            v = vorschau_prozesse(aid, b)
        except audits.Fehler as e:   # auch der Fehler bleibt abrufbar (Seite neu geladen)
            _ablage(aid, name).write_text(json.dumps({"abbruch": str(e), "erstellt": db.now()}, ensure_ascii=False), encoding="utf-8")
            raise
        v["erstellt"] = db.now()
        _ablage(aid, name).write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
        return v
    if name == "sessions_setzen":
        return vorschau_sessions(aid, b)
    if name == "stammdaten_setzen":
        return vorschau_stammdaten(aid, b)
    raise audits.Fehler(f"Unbekannter Befehl „{name}“.")


def ausfuehren(aid: str, v: dict) -> dict:
    name = str((v or {}).get("befehl") or "")
    audits.get_audit(aid)
    if name == "sessions_setzen":
        return ausfuehren_sessions(aid, v)
    if name == "prozesse_dokumente":
        return ausfuehren_prozesse(aid, v)
    if name == "stammdaten_setzen":
        return ausfuehren_stammdaten(aid, v)
    raise audits.Fehler(f"Unbekannter Befehl „{name}“.")
