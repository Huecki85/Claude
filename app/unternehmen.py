"""Startmaske mit Dashboard und Unternehmensübersicht je Zertifizierungsstelle (Ben, 18.12.2026).

Ein „Unternehmen“ ist keine eigene Tabelle: Audits mit gleichem Organisationsnamen (Groß-/Kleinschreibung und
Leerzeichen egal) und gleicher Zertifizierungsstelle bilden ein Unternehmen. Transferaudits zählen zu TNC.
Das Auditjahr kommt aus dem Auditzeitraum (Von, sonst Stufe 1), sonst aus dem beim Anlegen gewählten Jahr
(Spalte ``audits.jahr``), sonst aus dem Anlagedatum.
"""
from __future__ import annotations

import datetime as _dt
import re

from . import audits, db, wordsync

ZERTSTELLEN = ("TNC", "DQS")


def schluessel(name: str) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip()).lower()


def _jahr_aus_datum(v) -> str:
    d = wordsync.parse_date(str(v or ""))
    return str(d.year) if d else ""


def audit_jahr(a: dict) -> str:
    sd = a.get("stammdaten") or {}
    for k in ("Von", "Bis", "Stufe1Von", "Stufe1Bis"):
        j = _jahr_aus_datum(sd.get(k))
        if j:
            return j
    j = str(a.get("jahr") or "").strip()
    if re.fullmatch(r"\d{4}", j):
        return j
    return str(a.get("created_at") or "")[:4] or str(_dt.date.today().year)


def _iso(v) -> str:
    d = wordsync.parse_date(str(v or ""))
    return d.isoformat() if d else ""


def _eintrag(a: dict) -> dict:
    sd = a.get("stammdaten") or {}
    art = a.get("art") or "audit"
    stelle = "TNC" if art == "transfer" else (a.get("zertstelle") or "TNC")
    von, bis = _iso(sd.get("Von")), _iso(sd.get("Bis"))
    if not von:
        von, bis = _iso(sd.get("Stufe1Von")), _iso(sd.get("Stufe1Bis"))
    standards = [str(sd.get(f"Standard{i}") or "") for i in range(1, 5)]
    pend = db.conn().execute("SELECT COUNT(*) FROM pending WHERE audit_id=? AND resolved_at IS NULL",
                             (a["id"],)).fetchone()[0]
    return {
        "id": a["id"], "art": art, "stelle": stelle, "jahr": audit_jahr(a),
        "organisation": (sd.get("Organisation") or "").strip(),
        "auditname": sd.get("Auditname") or "", "auditart": sd.get("Auditart1") or "",
        "standards": ", ".join(s for s in standards if s and s != "---"),
        "von": von, "bis": bis or von, "status": a.get("status") or "", "phase": a.get("phase") or "",
        "archiviert": bool(a.get("archived")), "updated_at": a.get("updated_at") or "",
        "offene_pruefungen": pend,
    }


def _alle() -> list[dict]:
    out = []
    for r in db.conn().execute("SELECT * FROM audits ORDER BY updated_at DESC").fetchall():
        a = db.audit_dict(r)
        if a["phase"] == "angelegt" and not a.get("archived") and (a.get("art") or "audit") != "transfer":
            try:
                if audits.status_automatik(a["id"]):
                    a = audits.get_audit(a["id"])
            except Exception as e:  # Anzeige darf an der Statusautomatik nicht scheitern
                print(f"Statusautomatik {a['id']}: {e}")
        out.append(_eintrag(a))
    return out


def _jahre(audit_jahre, aktuell: str) -> list[str]:
    """Jahresreiter: ganz links das aktuelle Jahr, dann die früheren absteigend, spätere Jahre rechts."""
    rest = sorted({j for j in audit_jahre if j and j != aktuell})
    return [aktuell] + [j for j in reversed(rest) if j < aktuell] + [j for j in rest if j > aktuell]


def _firmen(eintraege: list[dict], aktuell: str, heute: str) -> dict:
    firmen: dict = {}
    for e in eintraege:
        if not e["organisation"]:
            continue
        k = (e["stelle"], schluessel(e["organisation"]))
        f = firmen.setdefault(k, {"stelle": e["stelle"], "key": k[1], "name": e["organisation"], "audits": []})
        f["audits"].append(e)
    for f in firmen.values():
        f["audits"].sort(key=lambda x: (x["jahr"], x["von"], x["updated_at"]), reverse=True)
        f["name"] = f["audits"][0]["organisation"]      # Schreibweise des neuesten Audits
        f["jahre"] = _jahre([x["jahr"] for x in f["audits"]], aktuell)
        f["aktuell"] = [x for x in f["audits"] if x["jahr"] == aktuell]
        kommend = sorted(x["von"] for x in f["audits"] if x["von"] and (x["bis"] or x["von"]) >= heute)
        f["naechster_termin"] = kommend[0] if kommend else ""
        f["offene_pruefungen"] = sum(x["offene_pruefungen"] for x in f["audits"])
        f["zuletzt"] = max(x["updated_at"] for x in f["audits"])
    return firmen


def uebersicht() -> dict:
    heute = _dt.date.today().isoformat()
    aktuell = heute[:4]
    alle = _alle()
    firmen = _firmen(alle, aktuell, heute)
    stellen = {s: sorted((f for f in firmen.values() if f["stelle"] == s), key=lambda f: f["name"].lower())
               for s in ZERTSTELLEN}
    offen = [e for e in alle if not e["archiviert"]]
    termine = sorted((e for e in offen if e["von"] and e["bis"] >= heute and e["organisation"]),
                     key=lambda e: e["von"])[:8]
    zaehle = lambda st: sum(1 for e in offen if e["status"] == st)
    return {
        "heute": heute, "jahr": aktuell,
        "kennzahlen": {
            "unternehmen": {s: len(stellen[s]) for s in ZERTSTELLEN},
            "audits_jahr": sum(1 for e in alle if e["jahr"] == aktuell and e["organisation"]),
            "in_durchfuehrung": zaehle("In Durchführung"),
            "bericht": zaehle("Bericht in Arbeit"),
            "in_vorbereitung": sum(1 for e in offen if e["status"] in ("Entwurf", "Stammdaten bestätigt", "Angelegt")),
            "offene_pruefungen": sum(e["offene_pruefungen"] for e in offen),
        },
        "termine": termine,
        "stellen": stellen,
        "ohne_organisation": [e for e in offen if not e["organisation"]],
    }


def firma(stelle: str, key: str) -> dict:
    heute = _dt.date.today().isoformat()
    aktuell = heute[:4]
    f = _firmen(_alle(), aktuell, heute).get((stelle, schluessel(key)))
    if not f:
        raise audits.Fehler("Unternehmen nicht gefunden.")
    f["jahr"] = aktuell
    return f


def firma_zu_audit(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    e = _eintrag(a)
    if not e["organisation"]:
        return {}
    f = firma(e["stelle"], e["organisation"])
    f["audit_jahr"] = e["jahr"]
    return f


# Felder, die ein neues Audit vom letzten Audit desselben Unternehmens übernimmt: nur die Stammdaten der
# Organisation (Anschrift, Ansprechpartner …). Termine, Zeiten, Standorte und Auditprofil kommen je Audit neu
# aus Beauftragung/Kalkulation (Ben, 17.12.2026: Stammdaten nur aus diesen Quellen).
UEBERNAHME_GRUPPEN = ("Stammdaten der Organisation",)


def vorbelegung(organisation: str, vorlage_id: str = "") -> dict:
    sd = {}
    if vorlage_id:
        try:
            alt = audits.get_audit(vorlage_id)["stammdaten"]
        except Exception:
            alt = {}
        from . import config
        for f in config.field_defs(audits.cfg()):
            if f.get("gruppe") in UEBERNAHME_GRUPPEN and alt.get(f["key"]) not in (None, ""):
                sd[f["key"]] = alt[f["key"]]
    if organisation:
        sd["Organisation"] = organisation.strip()
    if sd.get("Organisation"):
        sd["Auditname"] = sd["Organisation"]
    return sd
