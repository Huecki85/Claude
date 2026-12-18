"""DQS-Audit: Reiter „Auditierte Themen“ (Ben, 18.12.2026).

Ben: „Liste mir jedes Thema aus dem Audit auf. Doppelt auditierte Themen listest du nur einmal auf. Ausgefüllt werden
müssen alle Infos“ – die Felder des DQS-Formulars „Eintrag bearbeiten“ (Audit-Manager):
  Thema/Prozess · Thema/Prozess Gruppe · Auditiert · Auditdetails (auditierte Aktivitäten, Projekte, eingesehene
  Nachweise) · Auditierter Eigentümer/Verantwortlicher · Referenzdokumente (Verfahren, Prozesse, Beschreibungen usw.) ·
  Relevante gesetzliche oder sonstige Anforderungen (falls zutreffend), Genehmigungen usw.
- Referenzdokumente: nur Dokumente mit Versionsstand UND Datum (Ben).
- Auditdetails: ein Absatz, neutral geschrieben und auf das Audit individualisiert (KI-Einsatzfall dqs_themen; ohne KI
  aus den Notizen zusammengesetzt).
- Alle Felder werden aktualisiert, sobald sich die Notizen ändern (gleicher Anstoß wie die Bewertung des
  Managementsystems, app/dqs_bewertung.anstossen). Was Ben selbst ändert, bleibt; eine neue automatische Fassung wird
  dann als Vorschlag angeboten (nichts still überschreiben).

Meine Lesart (nicht von Ben bestätigt):
- Themen = fachliche Sessions der Auditplanung (ohne Ablauf-Themen wie Eröffnung/Abschluss); gleiches Thema (Name ohne
  Zusätze wie „(Fortsetzung)“, „Teil 2“) = ein Eintrag, Material aller Sessions zusammen.
- Gruppe = Prozess aus dem Reiter „Managementsystem und seine Prozesse“ (DQS-Prozessmodell K01–K04/P01–P14), über den
  Normbezug der Session bzw. die Controls des Themas in der Themenliste.
- Eigentümer = Eigner des Prozesses aus jenem Reiter, sonst die Gesprächspartner der Sessions.
- Anforderungen = Anforderungen des Prozesses aus jenem Reiter, dazu Gesetze/Verträge aus den Notizen (KI) und bei
  § 11 Abs. 1a/1b der IT-Sicherheitskatalog; sonst der Normbezug (ISO/IEC 27001:2022 mit Controls).
"""
from __future__ import annotations

import hashlib
import json
import re

from . import audits, db

KIND = "dqs_themen"
ZWECK = "dqs_themen"
MODUS = "v3"   # v2: kurzer Absatz ohne Dokumentliste; v3: je Thema ein Eintrag, eigener Text (Ben, 18.12.2026 nachmittags)
FELDER = [
    ("thema", "Thema/Prozess"),
    ("gruppe", "Thema/Prozess Gruppe"),
    ("auditiert", "Auditiert"),
    ("details", "Auditdetails (auditierte Aktivitäten, Projekte, eingesehene Nachweise)"),
    ("eigner", "Auditierter Eigentümer/Verantwortlicher"),
    ("refdok", "Referenzdokumente (Verfahren, Prozesse, Beschreibungen usw.)"),
    ("anforderungen", "Relevante gesetzliche oder sonstige Anforderungen (falls zutreffend), Genehmigungen usw."),
]
FELD_KEYS = [k for k, _ in FELDER]
BLOCK = 4


class Fehler(audits.Fehler):
    pass


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def ist_dqs(audit_id: str) -> bool:
    try:
        return audits.stelle_von(audit_id) == "DQS"
    except Exception:
        return False


# ------------------------------------------------------------------ Version und Datum (Ben: nur solche Dokumente)

_MONATE = r"(?:jan(?:uar)?|feb(?:ruar)?|märz|maerz|mär|apr(?:il)?|mai|juni?|juli?|aug(?:ust)?|sep(?:tember)?|okt(?:ober)?|nov(?:ember)?|dez(?:ember)?|march|may|june|july|oct(?:ober)?|dec(?:ember)?)"
DATUM = re.compile(r"(?i)\b(?:\d{1,2}\.\s?\d{1,2}\.\s?(?:19|20)?\d{2}|(?:19|20)\d{2}-\d{1,2}-\d{1,2}|\d{1,2}/(?:19|20)\d{2}|"
                   r"\d{1,2}\.(?:19|20)\d{2}|" + _MONATE + r"\.?\s+(?:19|20)\d{2})\b")
VERSION = re.compile(r"(?i)(?:\bv(?:ersion|ers\.?)?\s*\.?\s*\d+(?:[.,]\d+)*|\brev(?:ision)?\.?\s*\d+(?:\.\d+)*|"
                     r"\bversionsstand\s*:?\s*\d+(?:\.\d+)*|\bausgabe\s*:?\s*\d+(?:\.\d+)*|\bindex\s*:?\s*[a-z0-9]+\b|"
                     r"\b(?:freigabe|release)\s*:?\s*\d+(?:\.\d+)+)")


def hat_version_und_datum(text: str) -> bool:
    t = str(text or "")
    if not DATUM.search(t):
        return False
    rest = DATUM.sub(" ", t)   # ein Datum allein ist keine Version (z. B. „v 01.02.2025“ zählt nicht doppelt)
    return bool(VERSION.search(rest))


def _dok_schluessel(t: str) -> str:
    t = DATUM.sub(" ", VERSION.sub(" ", str(t or "").lower()))
    return re.sub(r"[^a-zäöüß0-9]+", "", t)[:60]


_NICHT_DOK = re.compile(r"(?i)\b(?:fällig|faellig|erledigt\s+am|bis\s+zum|termin)\b")
_EINSICHT = re.compile(r"\s*\((?:[^()]*\b(?:tagesaktuell|einsicht|eingesehen|live)\b[^()]*)\)", re.I)


def hat_stand(text: str) -> bool:
    """Ben (18.12.2026 nachmittags): eingesehene Dokumente mit Datum („Managementbewertung H2 vom 25.09.2026“) gelten als
    Dokument mit Stand; ohne Datum („Tagesaktuelle Einsicht“) nicht. Fälligkeiten/Erledigungsdaten zählen nicht."""
    t = str(text or "")
    return bool(DATUM.search(t)) and not _NICHT_DOK.search(t)


def dok_bereinigen(text: str) -> str:
    return _norm(_EINSICHT.sub("", str(text or ""))).strip("-•·;, ")


def refdoks_filtern(kandidaten, nur_mit_version: bool = False) -> list[str]:
    """nur_mit_version: aus Fließtext (Notizen, KI) nur Einträge mit Version UND Datum; eingesehene Dokumente: Datum genügt."""
    out, seen = [], set()
    for k in kandidaten:
        for zeile in re.split(r"\n|;\s(?=\S)", str(k or "")):
            z = dok_bereinigen(zeile)
            if not z or not (hat_version_und_datum(z) if nur_mit_version else hat_stand(z)):
                continue
            s = _dok_schluessel(z) or z.lower()
            if s in seen:
                continue
            seen.add(s)
            out.append(z)
    return out


# ------------------------------------------------------------------ Themen aus der Auditplanung und den Notizen

def thema_schluessel(thema: str) -> str:
    t = _norm(thema).lower()
    for _ in range(3):
        t = re.sub(r"\s*(?:\((?:fortsetzung|forts\.?|teil\s*\d+|\d+)\)|[-–:,]?\s*(?:teil|part)\s*\d+|[-–:,]?\s*fortsetzung|"
                   r"[-–:,]?\s*forts\.)\s*$", "", t).strip()
    t = re.sub(r"^\s*(?:[kp]\s?\.?\d{1,2}|e\.\d{2})\s*[-–:]?\s*", "", t)   # „P05 Physische Sicherheit“ = „Physische Sicherheit“
    return re.sub(r"[^a-zäöüß0-9]+", " ", t).strip()


def _key(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:10]


def _titel(thema: str) -> str:
    t = _norm(thema)
    t2 = re.sub(r"\s*(?:\((?:fortsetzung|forts\.?|teil\s*\d+|\d+)\)|[-–:,]?\s*(?:teil|part)\s*\d+|[-–:,]?\s*fortsetzung)\s*$",
                "", t, flags=re.I).strip()
    return t2 or t


def themen_teilen(thema: str) -> list[str]:
    """Ben (18.12.2026 nachmittags): „nichts zusammenfassen – je Prozess ein Kästchen“. Eine Session mit mehreren Themen
    („System- und Netzwerksicherheit; Sichere Konfiguration; Applikationssicherheit“) ergibt je Thema einen Eintrag."""
    teile = [_norm(t).strip("-–•· ") for t in re.split(r"\s*(?:;|\n|\s\+\s|\s\|\s)\s*", str(thema or ""))]
    return [t for t in teile if t and thema_schluessel(t)]


def _ascii(t: str) -> str:
    t = str(t or "").lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return t


_STOP = {"und", "der", "die", "das", "des", "von", "fuer", "mit", "sicherheit", "informationssicherheit", "management",
         "prozess", "prozesse", "verwaltung", "system", "systeme", "informationen", "information"}


def _stamm(w: str) -> str:
    return w if len(w) <= 6 else w[:max(6, len(w) - 2)]


def stichworte(titel: str, controls) -> tuple[set, list[str]]:
    """Wortstämme des Themennamens und Schlagworte der zugehörigen Controls (normkatalog) für die Zuordnung von Sätzen
    und Dokumenten innerhalb einer Session mit mehreren Themen."""
    from . import normkatalog
    staemme = {_stamm(w) for w in re.findall(r"[a-z]{4,}", _ascii(titel)) if w not in _STOP}
    for w in re.findall(r"[a-z]{4,}", _ascii(titel)):   # Wortanfang ohne Endung „-sicherheit“ („Netzwerksicherheit“ ~ „Netzplan“)
        w = re.sub(r"(sicherheit|management|verwaltung|prozess|steuerung)$", "", w)
        if len(w) >= 4 and w not in _STOP:
            staemme.add("p:" + w[:4])
    worte = []
    for c in controls or []:
        e = normkatalog.ANHANG_A.get(c) or normkatalog.HS.get(c)
        if e:
            staemme |= {_stamm(w) for w in re.findall(r"[a-z]{5,}", _ascii(e[0])) if w not in _STOP}
            worte += [w for w in e[1] if len(w) >= 4]
    return staemme, worte


def relevanz(text: str, sw: tuple[set, list[str]]) -> int:
    t = _ascii(text)
    ws = re.findall(r"[a-z]{4,}", t)
    staemme = {_stamm(w) for w in ws} | {"p:" + w[:4] for w in ws}
    return len(staemme & sw[0]) + sum(2 for w in sw[1] if w in t)


def _saetze(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", str(text or "")) if x.strip()]


def _zuteilen(stuecke: list[str], sws: list[tuple]) -> list[list[str]]:
    """Jedes Stück (Satz/Dokument) zum Thema bzw. den Themen mit der höchsten Relevanz; ohne Treffer zu keinem."""
    out = [[] for _ in sws]
    for x in stuecke:
        werte = [relevanz(x, sw) for sw in sws]
        m = max(werte) if werte else 0
        if m <= 0:
            continue
        for i, w in enumerate(werte):
            if w == m:
                out[i].append(x)
    return out


def _controls_thema(titel: str, kat: dict, session_controls: set, mehrere: bool) -> set:
    from . import audittrail, dqs_prozessmodell
    sk = thema_schluessel(titel)
    for nr, name, cs in dqs_prozessmodell.MODELL:
        if thema_schluessel(name) == sk:
            return set(cs)
    k = kat.get(sk)
    if k:
        roh = [str(c) for c in ((k.get("norm") or {}).get("ISO 27001") or [])]
        cs = set(audittrail.norm_tokens("; ".join(roh))) or set(roh)
        if mehrere and session_controls:   # Normbezug der Session, soweit er zu diesem Thema gehört
            return (cs & session_controls) or cs
        return session_controls or cs
    return set() if mehrere else session_controls


def material(audit_id: str) -> list[dict]:
    """Je Thema (gleicher Name = ein Eintrag): Sessions mit Notizen/Dokumenten, Controls, Gesprächspartner. Sessions mit
    mehreren Themen werden aufgeteilt; Sätze und Dokumente gehen an das jeweils passende Thema (nicht an alle)."""
    from . import audittrail, bericht, eigennotizen, planung
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    plan = {}
    for t in planung.tage(audit_id):
        for zl in t.get("zeilen") or []:
            if zl.get("uid"):
                plan[zl["uid"]] = zl
    kat = {thema_schluessel(t["thema"]): t for t in planung.themen()}
    notizen = {n.get("session"): n for n in bericht._items(audit_id, "eigennotiz")}
    try:
        sessions = eigennotizen.sessions(audit_id, sd)
    except Exception:
        sessions = []
    themen: dict = {}
    for s in sessions:
        if s["id"] == eigennotizen.ALLGEMEIN or s.get("ablauf") or s.get("vorlage") or not _norm(s.get("thema")):
            continue
        teile = themen_teilen(s["thema"])
        if not teile:
            continue
        mehrere = len(teile) > 1
        n = notizen.get(s["id"]) or {}
        txt = [str(n.get("notiz") or "").strip()] + [str(t.get("text") or "").strip() for t in n.get("aus_transkripten") or []
                                                     if isinstance(t, dict) and not t.get("in_notiz")]
        txt = "\n".join(t for t in txt if t)
        doks = [x.strip() for x in str(n.get("dokumente") or "").splitlines() if x.strip()]
        zl = plan.get(s["id"]) or {}
        s_controls = set(audittrail.norm_tokens(str(zl.get("norm") or "")))
        cs_teile = [_controls_thema(t, kat, s_controls, mehrere) for t in teile]
        sws = [stichworte(t, cs) for t, cs in zip(teile, cs_teile)]
        if mehrere:
            saetze_je = _zuteilen(_saetze(txt), sws)
            doks_je = _zuteilen(doks, sws)
        else:
            saetze_je, doks_je = [_saetze(txt)], [doks]
        for i, teil in enumerate(teile):
            sk = thema_schluessel(teil)
            th = themen.setdefault(sk, {"key": _key(sk), "titel": _titel(teil), "sessions": [], "controls": set(),
                                        "partner": [], "dokumente": [], "itsikat": set()})
            k = kat.get(sk)
            if k:
                th["itsikat"] |= {str(x).strip() for x in ((k.get("norm") or {}).get("ITSiKat") or []) if str(x).strip()}
            th["controls"] |= cs_teile[i]
            for p in re.split(r"\s*[,;\n]\s*(?![^()]*\))", str(s.get("partner") or "")):
                if p.strip() and p.strip() not in th["partner"]:
                    th["partner"].append(p.strip())
            for d in doks_je[i]:
                if d not in th["dokumente"]:
                    th["dokumente"].append(d)
            th["sessions"].append({"id": s["id"], "nr": s.get("nr") or "", "thema": teil,
                                   "datum": s.get("datum") or "", "partner": s.get("partner") or "", "ort": s.get("ort") or "",
                                   "stufe1": bool(s.get("stufe1")), "text": "\n".join(saetze_je[i]), "text_voll": txt,
                                   "dokumente": doks_je[i], "dokumente_voll": doks,
                                   "weitere": [t for t in teile if t != teil], "notiert": bool(txt or doks)})
    out = []
    for th in themen.values():
        th["controls"] = sorted(th["controls"], key=_ctl_sort)
        th["itsikat"] = sorted(th["itsikat"])
        th["auditiert"] = any(x["notiert"] for x in th["sessions"])
        out.append(th)
    return out


def _ctl_sort(c: str):
    from . import planung
    try:
        return planung._control_schluessel(c)
    except Exception:
        return (str(c),)


# ------------------------------------------------------------------ Prozess (Gruppe, Eigner, Anforderungen)

def _prozesse(audit_id: str) -> tuple[list[dict], dict]:
    from . import dqs_prozesse
    try:
        r = dqs_prozesse.aufbauen(audit_id)
        return r.get("prozesse") or [], r.get("haken") or {}
    except Exception as e:
        print(f"Auditierte Themen: Prozesse nicht gelesen: {e}")
        return [], {}


def prozess_fuer(th: dict, prozesse: list[dict]) -> dict | None:
    from . import dqs_prozesse, dqs_prozessmodell
    sk = th["titel"]
    for p in prozesse:   # gleichnamiger Prozess
        if thema_schluessel(p.get("prozess")) == thema_schluessel(sk):
            return p
    zaehl: dict = {}
    for c in th["controls"]:
        n = dqs_prozesse.norm_id(c)
        k = n.rsplit(".", 1)[0] if re.fullmatch(r"\d+\.\d+\.\d+", n) else None
        for i, p in enumerate(prozesse):
            cs = p.get("iso27001") or []
            if n in cs or (k and k in cs):
                zaehl[i] = zaehl.get(i, 0) + 1
    if zaehl:
        return prozesse[max(zaehl, key=lambda i: (zaehl[i], -i))]
    m = dqs_prozessmodell.bester(th["controls"])
    if m:
        return next((p for p in prozesse if dqs_prozessmodell.nr_norm(p.get("nr")) == m),
                    {"nr": m, "prozess": dqs_prozessmodell.NR[m][0], "eigner": "", "refdok": "", "anforderungen": ""})
    return None


def _gruppe(p: dict | None) -> str:
    if not p:
        return ""
    from . import dqs_prozessmodell
    nr = dqs_prozessmodell.nr_norm(p.get("nr"))
    return " ".join(x for x in [nr, _norm(p.get("prozess"))] if x)


SIKAT = {"1a": "IT-Sicherheitskatalog gemäß § 11 Abs. 1a EnWG", "1b": "IT-Sicherheitskatalog gemäß § 11 Abs. 1b EnWG"}


def _anforderungen_lokal(th: dict, p: dict | None, haken: dict, ki_anf: list[str]) -> str:
    from . import dqs_prozesse
    zeilen = []
    for z in str((p or {}).get("anforderungen") or "").splitlines():
        if _norm(z) and _norm(z) not in zeilen:
            zeilen.append(_norm(z))
    for k in ("1a", "1b"):
        if haken.get(k) and not any(re.search(rf"1\s*{k[-1]}\b", z) for z in zeilen):
            zeilen.append(SIKAT[k] + (f" ({', '.join(th['itsikat'])})" if th.get("itsikat") else ""))
    for z in ki_anf:
        if _norm(z) and not any(_norm(z).lower() in x.lower() for x in zeilen):
            zeilen.append(_norm(z))
    if not zeilen and th["controls"]:
        zeilen.append("ISO/IEC 27001:2022 – " + "; ".join(dqs_prozesse.dqs_id(c) for c in th["controls"]))
    elif not zeilen:
        zeilen.append("ISO/IEC 27001:2022")
    return "\n".join(zeilen)


def _de(iso: str) -> str:
    from . import wordsync
    x = wordsync.parse_date(str(iso or ""))
    return x.strftime("%d.%m.%Y") if x else ""


def details_lokal(th: dict) -> str:
    """Ohne KI: ein kurzer Absatz aus Datum und den ersten vollständigen Sätzen der Notizen – keine Dokumentliste
    (die gehört in „Referenzdokumente“; Ben 18.12.2026: „knallt alles in ein Feld“)."""
    if not th["auditiert"]:
        return ""
    daten = sorted({_de(s["datum"]) for s in th["sessions"] if s["datum"] and s.get("notiert")} - {""})
    kopf = f"Das Thema „{th['titel']}“ wurde{(' am ' + ' und '.join(daten)) if daten else ''} auditiert."
    saetze, laenge = [], 0
    for s in th["sessions"]:
        for x in re.split(r"(?<=[.!?])\s+|\n+", s["text"]):
            x = _norm(x).lstrip("-•·* ")
            # nur ganze Sätze: keine Stichpunkte/Überschriften („Kennzahlen (KPIs)“, „… zu erfassen:“)
            if len(x) < 30 or x.endswith(":") or len(x.split()) < 5 or x in saetze:
                continue
            if laenge + len(x) > 450:
                break
            saetze.append(x if x.endswith((".", "!", "?")) else x + ".")
            laenge += len(x)
    return " ".join([kopf] + saetze)


# ------------------------------------------------------------------ KI (Auditdetails, Referenzdokumente, Anforderungen)

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["themen"],
          "properties": {"themen": {"type": "array", "items": {
              "type": "object", "additionalProperties": False,
              "required": ["key", "auditdetails", "referenzdokumente", "anforderungen"],
              "properties": {"key": {"type": "string"}, "auditdetails": {"type": "string"},
                             "referenzdokumente": {"type": "array", "items": {"type": "string"}},
                             "anforderungen": {"type": "array", "items": {"type": "string"}}}}}}}


def _material_text(th: dict) -> str:
    out = []
    for s in th["sessions"]:
        if not s.get("notiert"):
            continue
        kopf = f"Session {s['nr']} am {_de(s['datum'])}" + (f" (Gesprächspartner: {s['partner']})" if s["partner"] else "")
        if s.get("weitere"):
            kopf += (f" – in dieser Session wurden außerdem die Themen {', '.join('„' + w + '“' for w in s['weitere'])} "
                     "auditiert; daraus NICHTS übernehmen, nur was zu diesem Thema gehört")
        out.append(kopf + ":\n" + s["text_voll"][:4000])
        if s.get("dokumente_voll"):
            out.append("Eingesehene Dokumente der Session: " + "; ".join(s["dokumente_voll"]))
    return "\n".join(out)


def _ki_hash(th: dict) -> str:
    from . import ki
    return hashlib.sha1((MODUS + th["titel"] + "\n" + _material_text(th) + "\n" + ki.prompt(ZWECK)).encode("utf-8")).hexdigest()[:16]


def ki_erzeugen(audit_id: str, themen: list[dict], cache: dict) -> dict:
    from . import fortschritt, ki
    if ki.wahl(ZWECK) == "aus" or not ki.status(ZWECK).get("bereit"):
        return cache
    a = audits.get_audit(audit_id)
    org = _norm(a["stammdaten"].get("Organisation"))
    offen = [th for th in themen if th["auditiert"] and (cache.get(th["key"]) or {}).get("h") != _ki_hash(th)]
    fehler = 0
    for i in range(0, len(offen), BLOCK):
        teil = offen[i:i + BLOCK]
        fortschritt.melden(f"Auditierte Themen: {i + 1}–{i + len(teil)} von {len(offen)} …", i, max(1, len(offen)))
        liste = "\n\n".join(f"THEMA key={th['key']}: {th['titel']}\nMATERIAL:\n{_material_text(th)}" for th in teil)
        prompt = (f"{ki.prompt(ZWECK) or 'Schreibe je Thema die Auditdetails als einen neutralen Absatz.'}\n\n"
                  f"Organisation: {org or '–'}\n\n{liste}\n\n"
                  "Je Thema genau ein Eintrag mit demselben key. „auditdetails“: genau ein kurzer Absatz (höchstens 5 Sätze), keine Aufzählung der eingesehenen Dokumente (die gehören in „referenzdokumente“). Jeder Absatz ist eigenständig für sein Thema formuliert – keine gleichen oder kopierten Sätze bei verschiedenen Themen, auch wenn sie in derselben Session auditiert wurden; nur Inhalte, die zu diesem Thema gehören. Referenzdokumente nur, wenn sie zu diesem Thema gehören. „referenzdokumente“: nur "
                  "Dokumente (Richtlinien, Verfahren, Berichte, Listen), zu denen im Material ein Versionsstand und/oder Datum genannt "
                  "ist, je Eintrag „Titel, Version x, TT.MM.JJJJ“ bzw. „Titel, Stand TT.MM.JJJJ“; ohne Zusätze wie „Tagesaktuelle "
                  "Einsicht“; keine Fälligkeiten; sonst leere Liste. „anforderungen“: nur ausdrücklich im Material genannte gesetzliche, vertragliche oder "
                  "behördliche Anforderungen/Genehmigungen (z. B. DSGVO, EnWG, Kundenverträge), sonst leere Liste. Nichts erfinden. "
                  'JSON-Format: {"themen": [{"key": "...", "auditdetails": "...", "referenzdokumente": [], "anforderungen": []}]}')
        try:
            r = ki.frage(ki.system(), prompt, ZWECK, SCHEMA)
        except Exception as e:
            print(f"Auditierte Themen: KI nicht erreichbar: {e}")
            fehler += 1
            if fehler >= 2:
                raise
            continue
        hs = {th["key"]: _ki_hash(th) for th in teil}
        for x in r.get("themen") or []:
            if not isinstance(x, dict) or str(x.get("key") or "").strip() not in hs:
                continue
            k = str(x["key"]).strip()
            det = ki.ohne_transkript(re.sub(r"\s*\n\s*", " ", str(x.get("auditdetails") or "")).strip())
            cache[k] = {"h": hs[k], "details": det,
                        "refdok": [str(d) for d in x.get("referenzdokumente") or [] if str(d).strip()],
                        "anforderungen": [str(d) for d in x.get("anforderungen") or [] if str(d).strip()]}
    return cache


# ------------------------------------------------------------------ Zustand (ein item je Audit)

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


def auto_felder(audit_id: str, z: dict | None = None, themen: list[dict] | None = None) -> list[dict]:
    """Automatische Werte aller Felder je Thema (lokal + zwischengespeicherte KI-Antwort, wenn das Material passt)."""
    z = z if z is not None else zustand(audit_id)
    themen = themen if themen is not None else material(audit_id)
    prozesse, haken = _prozesse(audit_id)
    cache = z.get("ki") or {}
    out = []
    for th in themen:
        p = prozess_fuer(th, prozesse)
        k = cache.get(th["key"]) or {}
        aktuell = k.get("h") == _ki_hash(th)
        ki_anf = k.get("anforderungen") or [] if aktuell else []
        eigner = _norm((p or {}).get("eigner")) or ", ".join(th["partner"])
        refdok = refdoks_filtern(th["dokumente"] + str((p or {}).get("refdok") or "").splitlines()
                                 + ((k.get("refdok") or []) if aktuell else []))
        refdok += [d for d in refdoks_filtern([z2 for s in th["sessions"] for z2 in re.split(r"\n", s["text"]) if len(z2) < 250],
                                              nur_mit_version=True)
                   if _dok_schluessel(d) not in {_dok_schluessel(x) for x in refdok}]
        werte = {"thema": th["titel"], "gruppe": _gruppe(p), "auditiert": "Ja" if th["auditiert"] else "",
                 "details": ((k.get("details") if aktuell else "") or details_lokal(th)),
                 "eigner": eigner if th["auditiert"] else "", "refdok": "\n".join(refdok),
                 "anforderungen": _anforderungen_lokal(th, p, haken, ki_anf) if th["auditiert"] else ""}
        out.append({"key": th["key"], "titel": th["titel"], "werte": werte, "auditiert": th["auditiert"],
                    "sessions": [{"nr": s["nr"], "datum": s["datum"], "mit_notiz": bool(s.get("notiert"))}
                                 for s in th["sessions"]],
                    "ki_aktuell": aktuell or not th["auditiert"]})
    return out


def material_hash(audit_id: str, themen: list[dict] | None = None) -> str:
    from . import ki
    themen = themen if themen is not None else material(audit_id)
    roh = json.dumps([[th["key"], _ki_hash(th)] for th in themen if th["auditiert"]]) + ki.wahl(ZWECK)
    return hashlib.sha1(roh.encode("utf-8")).hexdigest()[:16]


def noetig(audit_id: str) -> bool:
    from . import ki
    try:
        if not ist_dqs(audit_id) or ki.wahl(ZWECK) == "aus":
            return False
        return zustand(audit_id).get("material") != material_hash(audit_id)
    except Exception:
        return False


def aktualisieren(audit_id: str) -> dict:
    """Im Hintergrund (nach Änderungen an den Notizen): KI-Texte für geänderte Themen erzeugen."""
    if not ist_dqs(audit_id):
        return {}
    z = zustand(audit_id)
    themen = material(audit_id)
    h = material_hash(audit_id, themen)
    if z.get("material") == h:
        return {"unveraendert": True}
    try:
        z["ki"] = ki_erzeugen(audit_id, themen, dict(z.get("ki") or {}))
    except Exception as e:
        z.update({"fehler": str(e), "zeit_fehler": db.now()})
        _speichern(audit_id, z)
        raise
    z.update({"material": h, "zeit": db.now(), "fehler": ""})
    _speichern(audit_id, z)
    return {"geschrieben": True}


# ------------------------------------------------------------------ Anzeige und Bearbeitung

def ansicht(audit_id: str) -> dict:
    from . import dqs_bewertung, ki
    if not ist_dqs(audit_id):
        raise Fehler("Nur bei DQS-Audits.", 409)
    z = zustand(audit_id)
    themen = material(audit_id)
    auto = auto_felder(audit_id, z, themen)
    eigen = z.get("eigen") or {}
    h = material_hash(audit_id, themen)
    aktuell = z.get("material") == h or ki.wahl(ZWECK) == "aus"
    if not aktuell and not dqs_bewertung.laeuft(audit_id):
        dqs_bewertung.anstossen(audit_id, sofort=True)
    liste = []
    for t in auto:
        e = eigen.get(t["key"]) or {}
        felder = []
        for f, label in FELDER:
            a = t["werte"].get(f, "")
            x = e.get(f)
            if isinstance(x, dict):
                text, status = x.get("text", ""), "eigen"
                vorschlag = a if _norm(a) != _norm(x.get("basis")) and _norm(a) != _norm(text) else ""
            else:
                text, status, vorschlag = a, "auto", ""
            felder.append({"feld": f, "label": label, "text": text, "status": status, "vorschlag": vorschlag,
                           "auto": a, "leer": not _norm(text)})
        fehlen = [f["label"].split(" (")[0] for f in felder if f["leer"]]
        liste.append({"key": t["key"], "titel": t["titel"], "auditiert": t["auditiert"], "sessions": t["sessions"],
                      "felder": felder, "fehlen": fehlen, "vollstaendig": not fehlen})
    liste.sort(key=lambda x: (not x["auditiert"],))
    s = ki.status(ZWECK)
    return {"themen": liste, "aktuell": aktuell, "laeuft": dqs_bewertung.laeuft(audit_id), "zeit": z.get("zeit") or "",
            "fehler": z.get("fehler") or "",
            "ki": {"wahl": ki.wahl(ZWECK), "bereit": bool(s.get("bereit")), "modell": s.get("modell") or ""}}


def _auto_wert(audit_id: str, z: dict, key: str, feld: str) -> str:
    t = next((t for t in auto_felder(audit_id, z) if t["key"] == key), None)
    if not t:
        raise Fehler("Thema nicht gefunden.", 404)
    return t["werte"].get(feld, "")


def feld_speichern(audit_id: str, key: str, feld: str, text: str) -> dict:
    if not ist_dqs(audit_id):
        raise Fehler("Nur bei DQS-Audits.", 409)
    if feld not in FELD_KEYS:
        raise Fehler("Unbekanntes Feld.", 400)
    z = zustand(audit_id)
    a = _auto_wert(audit_id, z, key, feld)
    eigen = dict(z.get("eigen") or {})
    e = dict(eigen.get(key) or {})
    alt = e.get(feld)
    if _norm(text) == _norm(a):
        e.pop(feld, None)   # wieder wie automatisch → folgt künftig den Notizen
    else:
        e[feld] = {"text": str(text or ""), "basis": (alt or {}).get("basis", a) if isinstance(alt, dict) else a}
    eigen[key] = e
    z["eigen"] = {k: v for k, v in eigen.items() if v}
    _speichern(audit_id, z)
    return {"ok": True, "zeit": db.now()}


def vorschlag(audit_id: str, key: str, feld: str, uebernehmen: bool) -> dict:
    z = zustand(audit_id)
    eigen = dict(z.get("eigen") or {})
    e = dict(eigen.get(key) or {})
    if not isinstance(e.get(feld), dict):
        raise Fehler("Kein Vorschlag zu diesem Feld.", 404)
    if uebernehmen:
        e.pop(feld)
    else:
        e[feld] = {**e[feld], "basis": _auto_wert(audit_id, z, key, feld)}
    eigen[key] = e
    z["eigen"] = {k: v for k, v in eigen.items() if v}
    _speichern(audit_id, z)
    return {"ok": True}
