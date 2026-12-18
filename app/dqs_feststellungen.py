"""DQS-Audit: Feststellungen für das Formular „Neuen Eintrag erstellen“ im DQS Audit-Manager (Ben, 16.12.2026).

Die Feststellungen selbst werden wie im TNC-Audit erfasst (Reiter „Feststellungen“: Einstufung, Normbezug, Sachverhalt,
objektiver Nachweis, Validieren, Zusammenführen). Für die DQS werden daraus die blauen Felder („Vom Auditor einzugeben“)
abgeleitet – zunächst Abschnitt 1 „Finding“:
Thema/Prozess, Standard, Referenz, Weitere Referenzen (optional), Feststellung der Abweichung/des
Verbesserungspotentials, Objektive Nachweise.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime

from . import audits, audittrail, dqs_prozesse, dqs_prozessmodell, planung, report

ABSCHNITT1 = [("thema", "Thema/Prozess", True), ("standard", "Standard", True), ("referenz", "Referenz", True),
              ("weitere", "Weitere Referenzen (optional)", False),
              ("feststellung", "Feststellung der Abweichung/des Verbesserungspotentials", True),
              ("nachweise", "Objektive Nachweise", True)]


def ist_dqs(audit_id: str) -> bool:
    return (audits.get_audit(audit_id).get("zertstelle") or "TNC") == "DQS"


def _ist_27001(teil: str) -> bool:
    t = teil.lower()
    return "27001" in t or not re.search(r"27019|itsikat|it-sikat|enwg|§|enr", t)


def _referenzen(kriterium: str) -> tuple[list[str], list[str]]:
    """Normbezug der Feststellung → (ISO-27001-Punkte in DQS-Schreibweise, sortiert; übrige Angaben wie 27019/IT-SiKat)."""
    iso, sonst = [], []
    for teil in [t.strip() for t in str(kriterium or "").split(";") if t.strip()]:
        if _ist_27001(teil):
            # Reihenfolge der Angaben bleibt (die erste ist die Referenz), innerhalb einer Angabe sortiert
            iso += [c for c in sorted(audittrail.norm_tokens(teil), key=planung._control_schluessel) if c not in iso]
        else:
            sonst.append(teil)
    return [dqs_prozesse.dqs_id(c) for c in iso], sonst


def _prozess(punkte: list[str], prozesse: list[dict]) -> dict | None:
    """Prozess der DQS-Prozessliste, dessen Referenz den ersten Normpunkt enthält (sonst einen weiteren)."""
    for c in punkte:
        n = dqs_prozesse.norm_id(c)
        for p in prozesse:
            if n in (p.get("iso27001") or []):
                return p
        k = n.rsplit(".", 1)[0] if re.fullmatch(r"\d+\.\d+\.\d+", n) else None   # 6.1.3 → Kapitel 6.1
        for p in prozesse:
            if k and k in (p.get("iso27001") or []):
                return p
    return None


def _liste(audit_id: str) -> dict:
    try:
        return dqs_prozesse.aufbauen(audit_id)
    except Exception:   # Prozessliste unvollständig – Thema dann aus „Bereich / Prozess“
        return {"prozesse": [], "standard": dqs_prozesse.STANDARD_NAME["iso27001"]}


def prozess_name(audit_id: str, kriterium: str) -> str:
    punkte, _ = _referenzen(kriterium)
    p = _prozess(punkte, _liste(audit_id).get("prozesse") or [])
    return p.get("prozess") if p else ""


def felder(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    pl = _liste(audit_id)
    namen = {str(q.get("prozess") or "").strip().lower(): q for q in pl.get("prozesse") or []}
    out = []
    for x in report.items(audit_id, "feststellung"):
        if ist_anmerkung(x):   # Ben (17.12.2026): Anmerkungen gehen bei DQS ins Textfeld, nicht als eigener Eintrag
            continue
        punkte, sonst = _referenzen(x.get("kriterium"))
        w_punkte, w_sonst = _referenzen(x.get("kriterium_weitere"))   # weitere betroffene Controls (Ben, 16.12.2026)
        if not punkte and w_punkte:
            punkte, w_punkte = w_punkte[:1], w_punkte[1:]
        bereich = str(x.get("bereich") or "").strip()
        p = namen.get(bereich.lower()) or namen.get(str(dqs_prozessmodell.dqs_name(bereich) or "").lower()) \
            or _prozess(punkte, pl.get("prozesse") or [])
        neu = False
        if p and not x.get("bereich_manuell") and x.get("bereich") != p.get("prozess"):
            # Ben (16.12.2026): Bereich/Prozess der Feststellung = Thema/Prozess im DQS-Formular
            x["bereich"], neu = p["prozess"], True
        if x.get("aus_vorschlag") and not x.get("rohtext") and x.get("sachverhalt"):
            x["rohtext"], neu = x["sachverhalt"], True   # übernommener Text als „Mein Text“ (für „Mit KI formulieren“)
        if neu:
            _bereich_speichern(audit_id, x)
        std = str(x.get("standard") or "")
        standard = pl.get("standard") if (not std or "27001" in std or re.search(r"1a|1b|enwg|itsikat", std, re.I)) else std
        # Ben (18.12.2026): Thema/Prozess genau wie in der Auswahlliste des DQS Audit-Managers, sonst scheitert der Import.
        # Eine abweichende eigene Bezeichnung bleibt als Hinweis „DQS-Prozess – bisheriger Text“ sichtbar.
        thema = (p.get("prozess") if p else "") or bereich
        if x.get("bereich_manuell") and bereich:
            thema = dqs_prozessmodell.dqs_name(bereich) or (p.get("prozess") if p else "") or bereich
        bisher = dqs_prozessmodell.mit_bisher(thema, bereich) if bereich and bereich != thema else ""
        werte = {
            "thema": thema,
            "standard": standard or "",
            "referenz": punkte[0] if punkte else "",
            "weitere": "; ".join(dict.fromkeys(punkte[1:] + [c for c in w_punkte if c not in punkte] + sonst + w_sonst)),
            "feststellung": str(x.get("sachverhalt") or x.get("rohtext") or "").strip(),
            "nachweise": str(x.get("nachweis") or "").strip(),
        }
        ue = x.get("dqs_uebertragen") or {}
        if ue.get("am") and ue.get("stand") != _stand(werte):
            werte = _auto_aenderung_zuruecknehmen(audit_id, x, werte, ue)
        out.append({"id": x["_id"], "nr": x.get("nr") or "", "einstufung": x.get("einstufung") or "",
                    "prozess_nr": p.get("nr") if p else "",
                    "thema_bisher": bisher,
                    # Ben (17.12.2026): Haken „in den DQS Audit-Manager übernommen“; Änderung danach wird angezeigt
                    "uebertragen": ue.get("am") or "",
                    "geaendert_seit": bool(ue.get("am")) and ue.get("stand") != _stand(werte),
                    "felder": [{"key": k, "label": l, "pflicht": pf, "wert": werte[k]} for k, l, pf in ABSCHNITT1],
                    "fehlt": [l for k, l, pf in ABSCHNITT1 if pf and not werte[k]]})
    return {"feststellungen": out, "zertstelle": a.get("zertstelle") or "TNC", "anmerkungen": anmerkungen(audit_id)}


def _auto_aenderung_zuruecknehmen(audit_id: str, x: dict, werte: dict, ue: dict) -> dict:
    """Ben (18.12.2026): Übertragene Findings erschienen wieder („seit Übertragung geändert“), weil die App den Text
    automatisch geändert hatte (Normverweise entfernt, KI-Antwort als JSON, weitere Referenzen ergänzt) – nicht Ben.
    Passt ein früherer Stand zum Fingerabdruck der Übertragung, wird der übertragene Text wiederhergestellt und
    automatisch ergänzte weitere Referenzen gelten als übernommen. Echte Änderungen bleiben sichtbar."""
    from itertools import combinations
    from . import db, fs_normfrei, ki
    sv_jetzt = str(x.get("sachverhalt") or "")
    ist_json = ki.ist_json_text(sv_jetzt)
    # den vorigen Text nur, wenn der jetzige automatisch entstand (Normverweise entfernt bzw. JSON) – nie nach Bens Änderung
    auto = ist_json or fs_normfrei.stempel(sv_jetzt) in (x.get("normfrei_aus"), x.get("json_ausgepackt"))
    texte = []
    for t in (sv_jetzt, ki.sachverhalt_bereinigen(sv_jetzt) if ist_json else None, x.get("sachverhalt_vorher") if auto else None):
        t = str(t or "").strip()
        if t and t not in texte:
            texte.append(t)
    teile = [t for t in str(werte.get("weitere") or "").split("; ") if t]
    varianten = [werte.get("weitere") or ""]
    if len(teile) <= 10:
        for n in range(len(teile) - 1, -1, -1):
            varianten += ["; ".join(c) for c in combinations(teile, n)]
    for t in texte:
        for w in varianten:
            if ue.get("stand") == _stand({**werte, "feststellung": t, "weitere": w}):
                neu = dict(werte, feststellung=t)
                d = {k: v for k, v in x.items() if not k.startswith("_")}
                if t != sv_jetzt.strip():
                    d["sachverhalt_auto"] = sv_jetzt          # automatische Fassung (nicht übertragen) zum Nachsehen
                    d["sachverhalt"] = t
                    x["sachverhalt"] = t
                d["dqs_uebertragen"] = dict(ue, stand=_stand(neu), auto_zurueck=datetime.now().isoformat(timespec="seconds"))
                x["dqs_uebertragen"] = d["dqs_uebertragen"]
                with db.tx() as con:
                    con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind='feststellung'",
                                (db.j(d), db.now(), x["_id"], audit_id))
                ue.update(d["dqs_uebertragen"])
                return neu
    return werte


def _bereich_speichern(audit_id: str, x: dict) -> None:
    from . import db
    with db.tx() as con:
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind='feststellung'",
                    (db.j({k: v for k, v in x.items() if not k.startswith("_")}), db.now(), x["_id"], audit_id))


def _stand(werte: dict) -> str:
    """Fingerabdruck der übertragenen Feldwerte (zeigt Änderungen nach der Übertragung)."""
    return hashlib.sha1(json.dumps(werte, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def uebertragen(audit_id: str, iid: int, ja: bool) -> dict:
    """Haken setzen/entfernen: Feststellung wurde in den DQS Audit-Manager übernommen (Datum + Stand der Felder)."""
    from . import db
    f = next((x for x in felder(audit_id)["feststellungen"] if x["id"] == iid), None)
    if not f:
        raise audits.Fehler("Feststellung nicht gefunden.", 404)
    werte = {y["key"]: y["wert"] for y in f["felder"]}
    with db.tx() as con:
        r = con.execute("SELECT data FROM items WHERE id=? AND audit_id=? AND kind='feststellung'", (iid, audit_id)).fetchone()
        d = db.pj(r["data"], {})
        if ja:
            d["dqs_uebertragen"] = {"am": datetime.now().isoformat(timespec="seconds"), "stand": _stand(werte)}
        else:
            d.pop("dqs_uebertragen", None)
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), iid, audit_id))
    return {"ok": True, "uebertragen": d.get("dqs_uebertragen", {}).get("am", "")}


# ---- Ben (17.12.2026): Anmerkungen stehen bei DQS nicht als Eintrag, sondern in einem Textfeld des DQS Audit-Managers.
# „Validieren“ erzeugt daraus einen Freitext (ein Absatz je Anmerkung). Bens eigene Änderungen am Text bleiben; ein neu
# erzeugter Text kommt dann nur als Vorschlag.
ANM_KIND = "dqsanmerkungen"


def ist_anmerkung(x: dict) -> bool:
    return bool(re.match(r"(?i)\s*anm", str(x.get("einstufung") or "")))


def _nr_schluessel(x: dict):
    m = re.match(r"\d+", str(x.get("nr") or ""))
    return (int(m.group()) if m else 10 ** 6, x.get("_id") or 0)


def anmerkungen_text(audit_id: str) -> tuple[str, int]:
    """Freitext aus allen Anmerkungen: ein Absatz je Anmerkung (Sachverhalt, sonst Mein Text)."""
    xs = sorted([x for x in report.items(audit_id, "feststellung") if ist_anmerkung(x)], key=_nr_schluessel)
    absaetze = [re.sub(r"\n{2,}", "\n", str(x.get("sachverhalt") or x.get("rohtext") or "").strip()) for x in xs]
    from . import dubletten
    eindeutig = []
    for t in absaetze:   # Ben (17.12.2026): inhaltlich doppelte Anmerkungen nur einmal
        if t and not any(dubletten.doppelt(t, u, streng=True) for u in eindeutig):
            eindeutig.append(t)
    return "\n\n".join(eindeutig), len(eindeutig)


def _laden(audit_id: str) -> dict:
    from . import db
    r = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind=? ORDER BY id LIMIT 1", (audit_id, ANM_KIND)).fetchone()
    return {**db.pj(r["data"], {}), "_id": r["id"]} if r else {}


def _ablegen(audit_id: str, d: dict) -> None:
    from . import db
    daten = db.j({k: v for k, v in d.items() if not k.startswith("_")})
    with db.tx() as con:
        if d.get("_id"):
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind=?",
                        (daten, db.now(), d["_id"], audit_id, ANM_KIND))
        else:
            con.execute("INSERT INTO items (audit_id, kind, data, created_at, updated_at) VALUES (?,?,?,?,?)",
                        (audit_id, ANM_KIND, daten, db.now(), db.now()))


def _text_stand(t: str) -> str:
    return hashlib.sha1(str(t or "").strip().encode()).hexdigest()[:12]


def anmerkungen(audit_id: str) -> dict:
    d = _laden(audit_id)
    _, n = anmerkungen_text(audit_id)
    text = str(d.get("text") or "")
    ue = d.get("uebertragen") or {}
    vorschlag = str(d.get("vorschlag") or "")
    # Ben (17.12.2026): Anmerkungen, die schon im Textfeld stehen (als Absatz) – für den Haken „… ausblenden“ in der
    # Übersicht. Ben (18.12.): maßgeblich ist das Textfeld selbst, nicht der Haken „übernommen“
    ids = []
    if text.strip():
        from . import dubletten
        absaetze = dubletten.absaetze(text)
        for x in report.items(audit_id, "feststellung"):
            t = re.sub(r"\n{2,}", "\n", str(x.get("sachverhalt") or x.get("rohtext") or "").strip())
            if ist_anmerkung(x) and t and any(t == a.strip() or dubletten.doppelt(t, a) for a in absaetze):
                ids.append(x["_id"])
    return {"text": text, "anzahl": n, "erzeugt_am": d.get("erzeugt_am") or "", "im_textfeld_ids": ids,
            "vorschlag": vorschlag if vorschlag.strip() != text.strip() else "",
            "vorher": str(d.get("vorher") or ""),
            "uebertragen": ue.get("am") or "", "geaendert_seit": bool(ue.get("am")) and ue.get("stand") != _text_stand(text)}


def anmerkungen_erzeugen(audit_id: str) -> dict:
    """Beim Validieren: Freitext aus allen Anmerkungen ins Textfeld. Hat Ben den Text geändert, bleibt er stehen und
    der neue Text wird als Vorschlag angeboten."""
    neu, n = anmerkungen_text(audit_id)
    d = _laden(audit_id)
    alt = str(d.get("text") or "")
    d["erzeugt_am"] = datetime.now().isoformat(timespec="seconds")
    if alt.strip() == neu.strip():
        d["generiert"], d["vorschlag"], status = neu, "", "unveraendert"
    elif not alt.strip() or alt.strip() == str(d.get("generiert") or "").strip():
        if alt.strip():
            d["vorher"] = alt
        d["text"], d["generiert"], d["vorschlag"], status = neu, neu, "", "eingefuegt"
    else:
        d["vorschlag"], status = neu, "vorschlag"
    _ablegen(audit_id, d)
    return {"status": status, "anzahl": n}


def anmerkungen_speichern(audit_id: str, text: str) -> dict:
    d = _laden(audit_id)
    d["text"] = str(text or "")
    _ablegen(audit_id, d)
    return anmerkungen(audit_id)


def anmerkungen_vorschlag(audit_id: str, annehmen: bool) -> dict:
    d = _laden(audit_id)
    if annehmen and str(d.get("vorschlag") or "").strip():
        d["vorher"], d["text"], d["generiert"] = str(d.get("text") or ""), d["vorschlag"], d["vorschlag"]
    elif not annehmen and str(d.get("vorher") or "") and not str(d.get("vorschlag") or "").strip():
        d["text"], d["vorher"] = d["vorher"], ""   # „Vorigen Text wiederherstellen“
    d["vorschlag"] = ""
    _ablegen(audit_id, d)
    return anmerkungen(audit_id)


def anmerkungen_uebertragen(audit_id: str, ja: bool) -> dict:
    d = _laden(audit_id)
    if ja:
        d["uebertragen"] = {"am": datetime.now().isoformat(timespec="seconds"), "stand": _text_stand(d.get("text"))}
    else:
        d.pop("uebertragen", None)
    _ablegen(audit_id, d)
    return anmerkungen(audit_id)
