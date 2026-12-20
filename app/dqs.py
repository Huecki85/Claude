"""DQS-Formulare (Ben, 15.12.2026): zuerst CF33 „Risk assessment for remote audits“ (Bewertung des Remote-Audits).

Die Vorlage der DQS hat Formularfelder ohne (bzw. mit doppelten) Namen und Kontrollkästchen-Steuerelemente ohne Kennung.
Damit die Felder wie bei TNC in der App (Datenfelder und „Im Dokument bearbeiten“) bearbeitet werden können, bekommt die
Kopie im Auditordner beim Abgleich feste Namen – der Reihe nach, nur wenn Anzahl und Art genau zur bekannten Vorlage
passen. Die Vorlage selbst wird nie verändert.
"""
from __future__ import annotations

import re

from . import wordsync

W = wordsync.W
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"

KRITERIEN = [
    "Integrität des Auditprozesses und seiner Ergebnisse",
    "Wirksamkeit und Effizienz des Audits, Erreichen der Auditziele",
    "Risiken für die Objektivität und Gültigkeit der gesammelten Informationen",
    "Informationssicherheit für alle am Audit Beteiligten",
    "Machbarkeit und Fähigkeit in Bezug auf die gewählte Technologie",
    "IKT-Kompetenz der beteiligten Personen",
]
KRITERIEN_27001 = [
    "Live-Kameras / mobile Endgeräte zur virtuellen Besichtigung möglich",
    "Prüfungen durch Live-Demonstrationen von IT-Systemen möglich",
    "Nachweisdokumentation durch Screenshots möglich",
]
A_KOPF = "Angaben zum Audit"
A_GRUND = "Gründe für die Fernbewertung (mind. 1 Nennung)"
A_KRIT = "Bewertung der Kriterien (0 = keine Risiken … 3 = erhebliche Risiken)"
A_27001 = "Nur ISO/IEC 27001: Remote-Anteil über 50 %"
A_UNTER = "Datum und Auditleiter"
A_FREI1 = "Freigabe Schritt 1 (Auditleiter)"
A_FREI2 = "Freigabe Schritt 2 (zuständiges Büro)"

# Formularfelder (Text) in der Reihenfolge der Vorlage: (Name, Beschriftung, Abschnitt)
CF33_TEXT = [
    ("Organisation", "Organisation", A_KOPF),
    ("DQSAZ", "DQS-Aktenzeichen (AZ)", A_KOPF),
    ("Standort", "Betroffene(r) Standort(e)", A_KOPF),
    ("CF33_Regelwerke", "Regelwerk(e)", A_KOPF),
    ("Von", "Auditdatum von", A_KOPF),
    ("Bis", "Auditdatum bis", A_KOPF),
    ("CF33_ArtText", "Auditart „anderes“: welche", A_KOPF),
    ("CF33_GrundText", "Bemerkungen zu den Gründen", A_GRUND),
] + [(f"CF33_K{i}_Kommentar", f"{k}: Kommentar oder Maßnahme", A_KRIT) for i, k in enumerate(KRITERIEN, 1)] + [
    (f"CF33_Z{i}_Kommentar", f"{k}: Kommentar oder Maßnahme", A_27001) for i, k in enumerate(KRITERIEN_27001, 1)] + [
    ("CF33_Datum", "Datum", A_UNTER),
    ("Auditleiter", "Name des Auditleiters", A_UNTER),
    ("CF33_Mehr30Text", "Mehr als 30 % remote: Bemerkung", A_FREI1),
    ("CF33_RemoteBereiche", "Folgende Bereiche sollen fernbewertet werden", A_FREI1),
    ("CF33_S2_GruendeText", "Gründe/Risikobewertung nicht akzeptabel: Risiken und Auflagen", A_FREI2),
    ("CF33_S2_MSText", "Managementsystem nicht stabil: Risiken/KPIs und Auflagen", A_FREI2),
    ("CF33_S2_PlanText", "Auditplanung nicht akzeptabel: Auflagen", A_FREI2),
    ("CF33_S2_Bemerkung", "Bemerkung (Büro)", A_FREI2),
    ("CF33_S2_Name", "Freigabe durch: Name", A_FREI2),
    ("CF33_S2_Funktion", "Freigabe durch: Funktion", A_FREI2),
    ("CF33_S2_Datum", "Freigabe durch: Datum", A_FREI2),
]

# Kontrollkästchen-Steuerelemente in der Reihenfolge der Vorlage
CF33_KAESTCHEN = [
    ("CF33_ArtStufe1", "Auditart: Stufe 1 (Stage 1)", A_KOPF),
    ("CF33_ArtStufe2", "Auditart: Stufe 2 (Stage 2)", A_KOPF),
    ("CF33_ArtRezert", "Auditart: Re-Audit / Wiederholungsaudit", A_KOPF),
    ("CF33_ArtUeberw", "Auditart: Überwachungsaudit", A_KOPF),
    ("CF33_ArtSonder", "Auditart: Sonderaudit / Nachaudit", A_KOPF),
    ("CF33_ArtAnderes", "Auditart: anderes", A_KOPF),
    ("CF33_GrundReise", "Anreise nicht sinnvoll (Sicherheit, Reisebeschränkungen, Reisezeit, Umwelt …)", A_GRUND),
    ("CF33_GrundPlanung", "Unvermeidliche Änderungen in der Planung (Krankheit, Streik …)", A_GRUND),
    ("CF33_GrundUmfang", "Zu viele Standorte/Prozesse für den Zeitrahmen", A_GRUND),
    ("CF33_GrundUnbesetzt", "Standort/Einheit teilweise oder ganz unbesetzt", A_GRUND),
    ("CF33_GrundIATF", "Nur IATF 16949: Anforderungen CD03-1 Kap. 4 e., 2 erfüllt", A_GRUND),
    ("CF33_GrundSonst", "Bemerkungen", A_GRUND),
] + [(f"CF33_K{i}_{w}", f"{k}: {w}", A_KRIT) for i, k in enumerate(KRITERIEN, 1) for w in range(4)] + [
    (f"CF33_Z{i}_{w}", f"{k}: {w}", A_27001) for i, k in enumerate(KRITERIEN_27001, 1) for w in range(4)] + [
    ("CF33_Mehr30Ja", "Mehr als 30 % remote notwendig / geplant: Ja", A_FREI1),
    ("CF33_S2_GruendeJa", "Gründe und Risikobewertung akzeptabel: Ja", A_FREI2),
    ("CF33_S2_GruendeNein", "Gründe und Risikobewertung akzeptabel: Nein", A_FREI2),
    ("CF33_S2_MSJa", "Managementsystem mit niedrigem Risiko / stabil: Ja", A_FREI2),
    ("CF33_S2_MSNein", "Managementsystem mit niedrigem Risiko / stabil: Nein", A_FREI2),
    ("CF33_S2_PlanJa", "Auditplanung mit Remote-Bereichen akzeptabel: Ja", A_FREI2),
    ("CF33_S2_PlanNein", "Auditplanung mit Remote-Bereichen akzeptabel: Nein", A_FREI2),
]

BESCHRIFTUNG = {n: (l, a) for n, l, a in CF33_TEXT + CF33_KAESTCHEN}


def _reihenfolge() -> list:
    t = [n for n, _, _ in CF33_TEXT]
    k = [n for n, _, _ in CF33_KAESTCHEN]
    out = t[:6] + k[:6] + ["CF33_ArtText"] + k[6:12] + ["CF33_GrundText"]
    for i in range(1, 7):
        out += [f"CF33_K{i}_{w}" for w in range(4)] + [f"CF33_K{i}_Kommentar"]
    for i in range(1, 4):
        out += [f"CF33_Z{i}_{w}" for w in range(4)] + [f"CF33_Z{i}_Kommentar"]
    out += ["CF33_Datum", "Auditleiter", "CF33_Mehr30Ja", "CF33_Mehr30Text", "CF33_RemoteBereiche",
            "CF33_S2_GruendeJa", "CF33_S2_GruendeNein", "CF33_S2_GruendeText", "CF33_S2_MSJa", "CF33_S2_MSNein",
            "CF33_S2_MSText", "CF33_S2_PlanJa", "CF33_S2_PlanNein", "CF33_S2_PlanText",
            "CF33_S2_Bemerkung", "CF33_S2_Name", "CF33_S2_Funktion", "CF33_S2_Datum"]
    return out


REIHENFOLGE = {n: i for i, n in enumerate(_reihenfolge())}


def sortieren(felder: list) -> list:
    """Feldliste eines CF33-Dokuments in der Reihenfolge des Formulars (Textrahmen stehen im XML woanders)."""
    if not any(f["name"] == "CF33_Regelwerke" for f in felder):
        return felder
    rest = len(REIHENFOLGE)
    return sorted(felder, key=lambda f: REIHENFOLGE.get(f["name"], rest + f["pos"]))
_ERKENNUNG = ("Die Fernbewertung wird für reguläre Audits", "remote share may conducted")

# Gruppen, in denen höchstens ein Kästchen angehakt sein soll (Bewertung 0–3, Ja/Nein)
EINZELWAHL = [[f"CF33_K{i}_{w}" for w in range(4)] for i in range(1, 7)] + \
             [[f"CF33_Z{i}_{w}" for w in range(4)] for i in range(1, 4)] + \
             [["CF33_S2_GruendeJa", "CF33_S2_GruendeNein"], ["CF33_S2_MSJa", "CF33_S2_MSNein"],
              ["CF33_S2_PlanJa", "CF33_S2_PlanNein"]]


def beschriftung(name: str):
    return BESCHRIFTUNG.get(name)


def _body(wd):
    return wd.doc.element.body


def ist_cf33(wd) -> bool:
    text = "".join(t.text or "" for t in _body(wd).iter(W("w:t")))
    return any(e in text for e in _ERKENNUNG)


def _textfelder(wd) -> list:
    body = _body(wd)
    runs = list(body.iter(W("w:r")))  # Verweise halten: id() bleibt nur so eindeutig
    order = {id(r): i for i, r in enumerate(runs)}
    fs = [f for f in wordsync.scan_complex_fields(body) if f.kind == "text"]
    return sorted(fs, key=lambda f: order.get(id(f.begin_run), 0))


def _kaestchen(wd) -> list:
    out = []
    for sdt in _body(wd).iter(W("w:sdt")):
        if wordsync._sdt_checkbox(sdt) is not None:
            out.append(sdt)
    return out


def _bookmark_setzen(wd, cf, name: str) -> None:
    """Formularfelder heißen in Word wie ihre Textmarke – die Textmarke direkt vor dem Feld umbenennen bzw. anlegen."""
    begin = cf.begin_run
    davor = []
    vor = begin.getprevious()
    while vor is not None and vor.tag == W("w:bookmarkStart"):
        davor.append(vor)
        vor = vor.getprevious()
    nach = begin.getnext()  # Textmarke direkt hinter dem Feldbeginn (so legt Word sie oft an)
    while nach is not None and not (nach.tag == W("w:r") and nach.find(W("w:fldChar")) is not None):
        if nach.tag == W("w:bookmarkStart"):
            davor.insert(0, nach)
        nach = nach.getnext()
    if any(b.get(W("w:name")) == name for b in davor):
        return
    vergeben = {b.get(W("w:name")) for b in _body(wd).iter(W("w:bookmarkStart"))}
    if davor and name not in vergeben:
        davor[0].set(W("w:name"), name)
        return
    if name in vergeben or cf.end_run is None or cf.end_run.getparent() is not begin.getparent():
        return
    ids = [int(b.get(W("w:id"))) for b in _body(wd).iter(W("w:bookmarkStart")) if (b.get(W("w:id")) or "").isdigit()]
    nid = str(max(ids, default=0) + 1)
    bs = begin.makeelement(W("w:bookmarkStart"), {W("w:id"): nid, W("w:name"): name})
    be = begin.makeelement(W("w:bookmarkEnd"), {W("w:id"): nid})
    begin.addprevious(bs)
    cf.end_run.addnext(be)


def felder_benennen(wd) -> str | None:
    """CF33: Formularfelder und Kontrollkästchen der Reihe nach benennen (nur bei genau passender Vorlage)."""
    if all(n in wd.formfields for n in ("CF33_Regelwerke", "CF33_Datum")) and "CF33_ArtStufe1" in wd.sdts:
        return None
    if not ist_cf33(wd):
        return None
    tf, kb = _textfelder(wd), _kaestchen(wd)
    if len(tf) != len(CF33_TEXT) or len(kb) != len(CF33_KAESTCHEN):
        return None
    for cf, (name, _, _) in zip(tf, CF33_TEXT):
        n = cf.ffdata.find(W("w:name"))
        if n is None:
            n = cf.ffdata.makeelement(W("w:name"), {})
            cf.ffdata.insert(0, n)
        n.set(W("w:val"), name)
        _bookmark_setzen(wd, cf, name)
    for sdt, (name, label, _) in zip(kb, CF33_KAESTCHEN):
        pr = sdt.find(W("w:sdtPr"))
        for alt in pr.findall(W("w:tag")) + pr.findall(W("w:alias")):
            pr.remove(alt)
        al = pr.makeelement(W("w:alias"), {W("w:val"): label[:60]})
        tg = pr.makeelement(W("w:tag"), {W("w:val"): name})
        pos = 1 if pr.find(W("w:rPr")) is not None else 0
        pr.insert(pos, al)
        pr.insert(pos + 1, tg)
    wd._scan()
    return f"Felder der Bewertung des Remote-Audits (CF33) benannt ({len(tf)} Felder, {len(kb)} Kästchen)"


def _auditart(sd: dict) -> dict:
    art = " ".join(str(sd.get(f"Auditart{i}") or "") for i in range(1, 5) if str(sd.get(f"Auditart{i}") or "") not in ("", "---"))
    a = art.lower()
    k = {"CF33_ArtStufe1": bool(sd.get("Stufe1Von")) or "stufe 1" in a or "stage 1" in a,
         "CF33_ArtStufe2": "zertifizierungsaudit" in a and "re-zert" not in a or "stufe 2" in a or "stage 2" in a,
         "CF33_ArtRezert": bool(re.search(r"re-?zert|wiederhol|re-audit", a)),
         "CF33_ArtUeberw": "überwachung" in a or "surveillance" in a,
         "CF33_ArtSonder": bool(re.search(r"sonderaudit|nachaudit|besonderem anlass|special", a))}
    rest = [x for x in re.split(r"\s{2,}|,", art) if x.strip()]
    anderes = [x.strip() for x in rest if re.search(r"voraudit|erweiterung|transfer", x, re.I)]
    k["CF33_ArtAnderes"] = bool(anderes)
    k["CF33_ArtText"] = ", ".join(anderes)
    return k


def abgeleitete_werte(wd, sd: dict, audit_id: str | None = None) -> dict:
    """Aus den Stammdaten (und bei Remote-Zeit aus der Auditplanung) berechnete CF33-Felder:
    {Name: (Felddefinition, Wert)}. Änderungen in Word oder im Dokument-Reiter bleiben erhalten."""
    if "CF33_Regelwerke" not in wd.formfields:
        return {}
    out = {}
    stds = []
    for i in range(1, 5):
        v = str(sd.get(f"Standard{i}") or "").strip()
        if v and v != "---":
            stand = str(sd.get(f"Stand{i}") or "").strip()
            stds.append(f"{v}:{stand}" if stand and stand not in v else v)
    out["CF33_Regelwerke"] = ({"key": "CF33_Regelwerke", "typ": "text", "label": "Regelwerk(e)"}, ", ".join(stds))
    werte = dict(_auditart(sd))
    if audit_id:
        werte.update(remote_bewertung(audit_id, sd))
    for k, v in werte.items():
        if k in wd.formfields or k in wd.sdts:
            typ = "checkbox" if isinstance(v, bool) else "datum" if k == "CF33_Datum" else "text"
            out[k] = ({"key": k, "typ": typ, "label": BESCHRIFTUNG.get(k, (k,))[0]}, v)
    return out


# ------------------------------------------------------------------ CF33 automatisch ausfüllen (Ben, 18.12.2026)
# „Wenn du bei den DQS-Audits erkennst, dass remote auditiert wurde, soll direkt das CF33 ausgefüllt werden, auch die
# Haken.“ Grundlage ist die DQS-Auditplanung (Zeilen mit Remote). Bewertungen und Kommentare kommen aus
# config dqs_cf33_vorgaben; Remote-Anteil, Bereiche, Freigabe Schritt 1 und die ISO-27001-Zusatzkriterien aus dem Plan.
# Schritt 2 (zuständiges Büro) bleibt leer.

def _zeilen_minuten(tag: dict) -> list[tuple[dict, int]]:
    from . import planung
    out = []
    for z, (b, e) in zip(tag.get("zeilen") or [], planung.zeiten(tag)):
        m = planung.dauer(z)
        if m is None:
            vb = re.findall(r"\d{1,2}[:.]\d{2}", str(z.get("zeit") or ""))
            if len(vb) == 2:
                v_, b_ = planung._minuten(vb[0]), planung._minuten(vb[1])
                m = b_ - v_ if b_ >= v_ else None
        if m is None and b and e:
            m = planung._minuten(e) - planung._minuten(b)
        out.append((z, max(0, m or 0)))
    return out


def remote_anteil(audit_id: str) -> dict:
    """Remote-Anteil der Auditzeit laut Auditplanung, gesamt und je Stufe (nur anrechenbare Zeilen)."""
    from . import planung
    stufen: dict = {}
    bereiche: list = []
    for t in planung.tage(audit_id):
        st = "Stufe 1" if str(t.get("stufe") or "").lower() in ("stufe1", "stufe 1", "s1") else "Stufe 2"
        s = stufen.setdefault(st, {"gesamt": 0, "remote": 0})
        for z, m in _zeilen_minuten(t):
            if z.get("anrechenbar") is False:
                continue
            s["gesamt"] += m
            if z.get("remote"):
                s["remote"] += m
                from . import planung
                thema = planung.thema_text(z, einzeilig=True) or str(z.get("thema") or "").strip()
                ort = ", ".join(x.strip() for x in str(z.get("standort") or z.get("ort") or "").replace("(remote)", "").splitlines() if x.strip())
                if thema:
                    bereiche.append((ort, thema))
    for s in stufen.values():
        s["prozent"] = round(100 * s["remote"] / s["gesamt"]) if s["gesamt"] else (0 if not s["remote"] else 100)
    ges = sum(s["gesamt"] for s in stufen.values())
    rem = sum(s["remote"] for s in stufen.values())
    return {"gesamt": ges, "remote": rem, "prozent": round(100 * rem / ges) if ges else 0,
            "max_prozent": max((s["prozent"] for s in stufen.values() if s["remote"]), default=0),
            "stufen": stufen, "bereiche": bereiche}


def _h(minuten: int) -> str:
    return f"{minuten / 60:.1f}".replace(".", ",").replace(",0", "") + " h"


def _bereiche_text(bereiche: list) -> str:
    je_ort: dict = {}
    for ort, thema in bereiche:
        liste = je_ort.setdefault(ort, [])
        if thema not in liste:
            liste.append(thema)
    if len(je_ort) == 1:
        ort, themen = next(iter(je_ort.items()))
        return (f"{ort}: " if ort else "") + ", ".join(themen)
    return "; ".join((f"{o}: " if o else "") + ", ".join(t) for o, t in je_ort.items())


def ist_27001(sd: dict) -> bool:
    return any(re.search(r"27001", str(sd.get(f"Standard{i}") or "")) for i in range(1, 5))


def remote_bewertung(audit_id: str, sd: dict) -> dict:
    """CF33-Werte aus der Auditplanung; leer, wenn die Planung keine Remote-Zeit enthält."""
    from . import config, wordsync as ws
    if not hat_remote(audit_id):
        return {}
    ra = remote_anteil(audit_id)
    vg = config.load().get("dqs_cf33_vorgaben") or {}
    out: dict = {}
    gruende = set(vg.get("gruende") or ["CF33_GrundReise"])
    for n, _, a in CF33_KAESTCHEN:
        if a == A_GRUND:
            out[n] = n in gruende
    if vg.get("grund_text"):
        out["CF33_GrundSonst"] = True
        out["CF33_GrundText"] = str(vg["grund_text"])
    stufen_txt = ", ".join(f"{k}: {v['prozent']} %" for k, v in sorted(ra["stufen"].items()) if v["gesamt"])
    vorort = 100 - ra["prozent"]
    platz = {"vorort": f" Vor-Ort-Anteil {vorort} % für die physischen Bereiche." if vorort > 0 else "",
             "prozent": str(ra["prozent"])}

    def bewerten(prefix: str, liste: list, anzahl: int):
        for i in range(1, anzahl + 1):
            eintrag = liste[i - 1] if i - 1 < len(liste) else [None, ""]
            stufe = eintrag[0] if isinstance(eintrag, (list, tuple)) and eintrag else None
            text = eintrag[1] if isinstance(eintrag, (list, tuple)) and len(eintrag) > 1 else ""
            for w in range(4):
                out[f"{prefix}{i}_{w}"] = stufe is not None and int(stufe) == w
            try:
                out[f"{prefix}{i}_Kommentar"] = str(text or "").format(**platz)
            except (KeyError, ValueError, IndexError):
                out[f"{prefix}{i}_Kommentar"] = str(text or "")

    bewerten("CF33_K", vg.get("kriterien") or [], len(KRITERIEN))
    iso27001 = ist_27001(sd)
    schwelle = 50 if iso27001 else 30
    if iso27001 and ra["max_prozent"] > 50:
        bewerten("CF33_Z", vg.get("kriterien_27001") or [], len(KRITERIEN_27001))
    else:
        bewerten("CF33_Z", [], len(KRITERIEN_27001))
        for i in range(1, len(KRITERIEN_27001) + 1):
            out[f"CF33_Z{i}_Kommentar"] = ""
    # Freigabe Schritt 1 (Auditleiter): nur nötig über 30 % (ISO 27001: über 50 %)
    freigabe = ra["max_prozent"] > schwelle
    out["CF33_Mehr30Ja"] = freigabe
    anteil = f"Remote-Anteil laut Auditplanung {ra['prozent']} % ({_h(ra['remote'])} von {_h(ra['gesamt'])})"
    if len(ra["stufen"]) > 1 and stufen_txt:
        anteil += f"; {stufen_txt}"
    out["CF33_Mehr30Text"] = anteil if freigabe else ""
    out["CF33_RemoteBereiche"] = _bereiche_text(ra["bereiche"]) if freigabe else ""
    # Datum der Bewertung: vor dem Audit, also der erste Audittag (Stufe 1, sonst Audit)
    d = None
    for k in ("Stufe1Von", "Von"):
        d = d or ws.parse_date(str(sd.get(k) or ""))
    if d:
        out["CF33_Datum"] = d.isoformat()
    return out


# ------------------------------------------------------------------ Auditnotizen im Geschäftspapier (Ben, 15.12.2026)
# Die Notizen eines DQS-Audits stehen nicht in der TNC-Notizenvorlage, sondern in Bens Geschäftspapier
# (BHBC_Geschaeftspapier.docx im DQS-Vorlagenordner). Die Kopie im Auditordner heißt „Auditnotizen_<Organisation>.docx“.
# Beim ersten Abgleich bekommen die Inhaltssteuerelemente des Briefkopfs Feldnamen, und an die Stelle des Brieftextes
# tritt die Session-Tabelle (Session | Beschreibung | Normforderung). Sie wird danach wie die TNC-Notizen aus
# „Meine Notizen“ gefüllt (planung.session_zeilen, Screenshots, Konfliktprüfung bei eigenen Änderungen in Word).

NOTIZ_TAGS = {"FIRMA": ("Organisation", "Organisation"), "ANSPRECHPERSON": ("Auditbeauftragter", "Ansprechpartner"),
              "STRASSE": ("Strasse", "Straße"), "ORT": ("DQS_PLZOrt", "PLZ und Ort"), "LAND": ("Land", "Land"),
              "REFERENZ": ("DQSAZ", "DQS-Aktenzeichen (AZ)"), "DATUM": ("DQS_NotizDatum", "Datum (Auditende)"),
              "BETREFF": ("DQS_NotizBetreff", "Betreff")}
NOTIZ_ABGELEITET = {"DQS_PLZOrt": "PLZ und Ort", "DQS_NotizDatum": "Datum (Auditende)", "DQS_NotizBetreff": "Betreff"}
BESCHRIFTUNG.update({k: (l, "Briefkopf") for k, l in NOTIZ_ABGELEITET.items()})
NOTIZ_SPALTEN = [("Session", 1100), ("Beschreibung", 6255), ("Normforderung", 2000)]


def ist_notizvorlage(name: str) -> bool:
    from . import config
    n = str(name or "").rsplit("/", 1)[-1].lower()
    return any(str(k).strip() and str(k).lower() in n for k in (config.load().get("dqs_notizen_vorlagen") or []))


def notizen_dateiname(sd: dict) -> str:
    org = re.sub(r'[\\/:*?"<>|]+', " ", str(sd.get("Organisation") or "").strip()).strip() or "Audit"
    return f"Auditnotizen_{org}.docx"


def _inland(sd: dict) -> bool:
    return str(sd.get("Land") or "").strip().lower() in ("", "deutschland", "de", "germany", "d")


def _absatz_von(el):
    while el is not None and el.tag != W("w:p") and el.getparent() is not None and el.getparent().tag != W("w:body"):
        el = el.getparent()
    return el


def _lauf_rpr(halbpunkte: int, fett: bool = False):
    from lxml import etree
    rpr = etree.Element(W("w:rPr"))
    f = etree.SubElement(rpr, W("w:rFonts"))
    f.set(W("w:ascii"), "Arial")
    f.set(W("w:hAnsi"), "Arial")
    etree.SubElement(rpr, W("w:b")).set(W("w:val"), "1" if fett else "0")
    etree.SubElement(rpr, W("w:color")).set(W("w:val"), "000000")
    etree.SubElement(rpr, W("w:sz")).set(W("w:val"), str(halbpunkte))
    return rpr


def _zelle(text: str, breite: int, kopf: bool):
    from lxml import etree
    tc = etree.Element(W("w:tc"))
    tcpr = etree.SubElement(tc, W("w:tcPr"))
    tw = etree.SubElement(tcpr, W("w:tcW"))
    tw.set(W("w:w"), str(breite))
    tw.set(W("w:type"), "dxa")
    if kopf:
        sh = etree.SubElement(tcpr, W("w:shd"))
        sh.set(W("w:val"), "clear")
        sh.set(W("w:color"), "auto")
        sh.set(W("w:fill"), "E7E9EB")
    p = etree.SubElement(tc, W("w:p"))
    ppr = etree.SubElement(p, W("w:pPr"))
    sp = etree.SubElement(ppr, W("w:spacing"))
    sp.set(W("w:before"), "40")
    sp.set(W("w:after"), "40")
    sp.set(W("w:line"), "264")          # Geschäftspapier hat feste Zeilenhöhe; sonst überdecken Screenshots den Text
    sp.set(W("w:lineRule"), "auto")
    etree.SubElement(ppr, W("w:jc")).set(W("w:val"), "left")
    ppr.append(_lauf_rpr(19, kopf))   # Formatierung für den Text, den die App später einträgt (bericht._set_cell)
    if text:
        r = etree.SubElement(p, W("w:r"))
        r.append(_lauf_rpr(19, kopf))
        t = etree.SubElement(r, W("w:t"))
        t.text = text
    return tc


def _session_tabelle():
    from lxml import etree
    tbl = etree.Element(W("w:tbl"))
    pr = etree.SubElement(tbl, W("w:tblPr"))
    tw = etree.SubElement(pr, W("w:tblW"))
    tw.set(W("w:w"), str(sum(b for _, b in NOTIZ_SPALTEN)))
    tw.set(W("w:type"), "dxa")
    rand = etree.SubElement(pr, W("w:tblBorders"))
    for seite in ("top", "left", "bottom", "right", "insideH", "insideV"):
        b = etree.SubElement(rand, W(f"w:{seite}"))
        b.set(W("w:val"), "single")
        b.set(W("w:sz"), "4")
        b.set(W("w:space"), "0")
        b.set(W("w:color"), "A6ADB4")
    etree.SubElement(pr, W("w:tblLayout")).set(W("w:type"), "fixed")
    grid = etree.SubElement(tbl, W("w:tblGrid"))
    for _, b in NOTIZ_SPALTEN:
        etree.SubElement(grid, W("w:gridCol")).set(W("w:w"), str(b))
    kopf = etree.SubElement(tbl, W("w:tr"))
    trpr = etree.SubElement(kopf, W("w:trPr"))
    etree.SubElement(trpr, W("w:tblHeader"))
    for name, b in NOTIZ_SPALTEN:
        kopf.append(_zelle(name, b, True))
    daten = etree.SubElement(tbl, W("w:tr"))
    for _, b in NOTIZ_SPALTEN:
        daten.append(_zelle("", b, False))
    return tbl


def notizen_vorbereiten(wd, sd: dict, rel_path: str) -> str | None:
    """Geschäftspapier als Auditnotizen einrichten (einmalig; danach ist der Brieftext durch die Session-Tabelle ersetzt)."""
    if not ist_notizvorlage(rel_path) or "BRIEFTEXT" not in wd.sdts:
        return None
    body = wd.doc.element.body
    brief = wd.sdts["BRIEFTEXT"][0]
    if brief.getparent() is not body:
        return None
    # Briefkopf: Steuerelemente bekommen die Feldnamen der App (Kennung = Feldname)
    for tag, (name, label) in NOTIZ_TAGS.items():
        for sdt in wd.sdts.get(tag, []):
            pr = sdt.find(W("w:sdtPr"))
            if name == "Land" and _inland(sd):   # Inlandsanschrift: Zeile „Land“ fällt weg
                p = _absatz_von(sdt)
                if p is not None and p.getparent() is body:
                    body.remove(p)
                continue
            t = pr.find(W("w:tag"))
            t.set(W("w:val"), name)
            a = pr.find(W("w:alias"))
            if a is not None:
                a.set(W("w:val"), label)
    # Anrede, Grußformel, Unterschrift und Anlagen gehören nicht in Notizen
    for sdt in wd.sdts.get("ANREDE", []):
        p = _absatz_von(sdt)
        if p is not None and p.getparent() is body:
            body.remove(p)
    tbl = _session_tabelle()
    brief.addprevious(tbl)
    nach = [el for el in brief.itersiblings() if el.tag in (W("w:p"), W("w:sdt"))]
    body.remove(brief)
    for el in nach:
        body.remove(el)
    from lxml import etree
    leer = etree.Element(W("w:p"))   # Word braucht hinter einer Tabelle am Dokumentende einen Absatz
    tbl.addnext(leer)
    wd._scan()
    return "Geschäftspapier als Auditnotizen eingerichtet (Session-Tabelle)"


def notizen_werte(wd, sd: dict) -> dict:
    """Aus den Stammdaten berechnete Felder des Notizen-Briefkopfs: {Name: (Felddefinition, Wert)}."""
    if "DQS_NotizBetreff" not in wd.sdts and "DQS_PLZOrt" not in wd.sdts:
        return {}
    stds = []
    for i in range(1, 5):
        v = str(sd.get(f"Standard{i}") or "").strip()
        if v and v != "---":
            stand = str(sd.get(f"Stand{i}") or "").strip()
            stds.append(f"{v}:{stand}" if stand and stand not in v else v)

    def dat(k, fmt="%d.%m.%Y"):
        x = wordsync.parse_date(str(sd.get(k) or ""))
        return x.strftime(fmt) if x else ""
    von, bis = dat("Von"), dat("Bis")
    zeitraum = von if von == bis or not bis else (f"{dat('Von', '%d.%m.')}–{bis}" if von[-4:] == bis[-4:] else f"{von}–{bis}")
    art = str(sd.get("Auditart1") or "").strip()
    betreff = " · ".join(x for x in ["Auditnotizen " + ", ".join(stds) if stds else "Auditnotizen",
                                      art if art != "---" else "", zeitraum] if x)
    werte = {"DQS_PLZOrt": " ".join(x for x in [str(sd.get("PLZ") or "").strip(), str(sd.get("Ort") or "").strip()] if x),
             "DQS_NotizDatum": bis, "DQS_NotizBetreff": betreff}
    return {k: ({"key": k, "typ": "text", "label": NOTIZ_ABGELEITET[k]}, v) for k, v in werte.items() if k in wd.sdts}


# ------------------------------------------------------------------ CF33 nur bei Remote-Zeit (Ben, 17.12.2026)

CF33_MUSTER = re.compile(r"(?i)(?<![a-z0-9])CF\s*33(?!\d)")


def hat_remote(audit_id: str) -> bool:
    """Enthält die Auditplanung (Stufe 1 oder Stufe 2) mindestens eine Zeile mit Remote?"""
    from . import db
    for r in db.conn().execute("SELECT data FROM items WHERE audit_id=? AND kind='audittag'", (audit_id,)):
        if any(isinstance(z, dict) and z.get("remote") for z in (db.pj(r["data"], {}).get("zeilen") or [])):
            return True
    return False


def cf33_vorlage(root) -> str | None:
    """Relativer Pfad der CF33-Vorlage im DQS-Vorlagenordner (oder None)."""
    if not root or not root.is_dir():
        return None
    for p in sorted(root.rglob("*"), key=lambda x: str(x).lower()):
        rel = p.relative_to(root)
        if p.is_file() and CF33_MUSTER.search(p.name) and not any(t.startswith((".", "~$")) for t in rel.parts) \
                and p.suffix.lower() in (".docx", ".dotx", ".doc", ".dot", ".docm"):
            return rel.as_posix()
    return None


def remote_abgleich(audit_id: str) -> dict:
    """Ben (17.12.2026): Bei DQS-Audits gibt es CF33 (Dokument und Reiter) nur, wenn die Auditplanung Remote-Zeit enthält.
    Kommt Remote-Zeit dazu, wird CF33 aus der Vorlage angelegt; fällt sie weg, wird CF33 aus dem Auditordner genommen –
    wiederherstellbar in .auditmanager/entfernt/ (und über „Rückgängig“). In Word geöffnet: bleibt bis zum Schließen.
    Vor dem Anlegen des Audits wird nur der Haken in der Dokumentauswahl gesetzt bzw. entfernt."""
    from . import audits, db
    a = audits.get_audit(audit_id)
    if audits.stelle_von(a) != "DQS":
        return {}
    rel = cf33_vorlage(audits.template_root("DQS"))
    if not rel:
        return {}
    remote = hat_remote(audit_id)
    docs = audits._docs_der_vorlage(audit_id, rel)
    if not docs:   # CF33 von früher ohne Vorlagenbezug
        docs = [d for d in db.conn().execute("SELECT * FROM documents WHERE audit_id=?", (audit_id,)).fetchall()
                if CF33_MUSTER.search(d["rel_path"].rsplit("/", 1)[-1]) and d["managed"]]
    if a["phase"] != "angelegt":
        row = db.conn().execute("SELECT selected FROM selections WHERE audit_id=? AND rel_path=?", (audit_id, rel)).fetchone()
        if bool(row and row["selected"]) != remote:
            audits.set_selection(audit_id, rel, remote)
        return {}
    folder = audits.audit_folder(a)
    if not folder or not folder.exists():
        return {}
    if remote and not docs:
        res = audits.copy_templates(audit_id, [rel])
        audits.write_snapshot(audit_id)
        return {"neu": [k["ziel"] for k in res.get("kopiert") or [] if k.get("ziel")],
                "hinweis": "Remote-Zeit in der Auditplanung: Bewertung des Remote-Audits (CF33) angelegt."}
    if not remote and docs:
        if any((folder / d["rel_path"]).exists() and wordsync.lock_file(folder / d["rel_path"]) for d in docs):
            return {"hinweis": "Keine Remote-Zeit mehr in der Auditplanung: CF33 wird entfernt, sobald es in Word geschlossen ist."}
        ziel = audits._entfernen_ziel(folder)
        weg = [audits._verschieben(audit_id, folder, d, ziel) for d in docs]
        with db.tx() as con:
            con.execute("UPDATE selections SET selected=0, status='ausgewählt', target_rel=NULL, message=NULL, copied_at=NULL "
                        "WHERE audit_id=? AND rel_path=?", (audit_id, rel))
        audits.write_snapshot(audit_id)
        return {"entfernt": [w["datei"] for w in weg],
                "hinweis": "Keine Remote-Zeit mehr in der Auditplanung: CF33 aus dem Auditordner genommen (wiederherstellbar unter "
                           + str(ziel.relative_to(folder)) + ")."}
    return {}
