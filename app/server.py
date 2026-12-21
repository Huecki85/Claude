"""Lokaler Webserver (nur 127.0.0.1). Start: python3 -m app.server"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import re
import sys
import threading
import time
import uuid
import traceback
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import ablageorte, abrechnung, veto, kritis, vorheriges_audit, audits, dqs_bewertung, dqs_checkliste, dqs_themen, chat, dokimport, tnc_kalkulation, audittrail, dqs_prozesse, logo, dqs_bestellung, dqs_jat, bericht, bild96, transfer, coauditoren, fs_validieren, fs_ki, unterschriften, vorjahr, fortschritt, bnetza, config, pdfexport, db, dokfelder, eigennotizen, extract, ki, normkatalog, planung, pruefgrundlagen, report, screenshots, uebernahme, vorschau, zusammenfassung, zf_wachsen, unternehmen, finder_tags

STATIC = Path(__file__).resolve().parent / "static"
ITEM_KINDS = {"kontakt", "notiz", "pruefbereich", "nachweis", "feststellung", "massnahme", "audittag", "teilnehmer", "planungsinfo", "eigennotiz", "eigendatei", "vorschlag"}
MAX_UPLOAD = 40 * 1024 * 1024
PORT = 8765

routes: list[tuple[str, re.Pattern, callable]] = []


def route(method: str, pattern: str):
    def deco(fn):
        routes.append((method, re.compile("^" + pattern + "$"), fn))
        return fn
    return deco


# ------------------------------------------------------------------ Hintergrundaufgaben (Ben, 14.12.2026)
# Eine schreibende Anfrage mit ?job=<Titel> läuft im Hintergrund weiter; die Antwort kommt sofort mit der Job-Id.
# Die Oberfläche zeigt laufende Aufgaben global an und meldet, wenn sie fertig sind – auch nach Reiterwechsel/Neuladen.

_jobs: dict = {}
_jobs_lock = threading.Lock()


def _job_eintragen(job: dict) -> None:
    with _jobs_lock:
        alt = [k for k, j in _jobs.items() if j["status"] != "laeuft"]
        for k in alt[:-40]:   # nur die letzten Ergebnisse behalten
            _jobs.pop(k, None)
        _jobs[job["id"]] = job


def _job_intern(titel: str, audit_id: str, ziel: str, schluessel: str) -> dict:
    """Aufgabe, die der Server selbst anstößt (z. B. Auditzusammenfassung nach Notiz-Änderung), sichtbar machen."""
    job = {"id": uuid.uuid4().hex[:12], "titel": titel[:120], "ziel": ziel[:300], "schluessel": schluessel[:120],
           "audit_id": audit_id, "status": "laeuft", "start": db.now(), "t0": time.time(), "ende": "", "ergebnis": None,
           "fehler": "", "details": None, "intern": True}
    _job_eintragen(job)
    return job


fortschritt.starter = _job_intern


def _job_starten(fn, h, body, q, gruppen: dict, undo=None) -> dict:
    jid = uuid.uuid4().hex[:12]
    job = {"id": jid, "titel": (q.get("job") or ["Aufgabe"])[0][:120], "ziel": (q.get("ziel") or [""])[0][:300],
           "schluessel": (q.get("schluessel") or [""])[0][:120], "audit_id": gruppen.get("aid") or "",
           "status": "laeuft", "start": db.now(), "t0": time.time(), "ende": "", "ergebnis": None, "fehler": "", "details": None}
    _job_eintragen(job)

    def lauf():
        fortschritt.setzen(job)
        db.undo_setzen(undo)
        try:
            res = fn(h, body, q, **gruppen)
            job.update(status="fertig", ergebnis=res if not (isinstance(res, tuple)) else None)
        except audits.Fehler as e:
            job.update(status="fehler", fehler=str(e), details=e.details, code=e.status)
        except audits.wordsync.AltesFormat as e:
            job.update(status="fehler", fehler=str(e), details={"umwandeln": True}, code=409)
        except Exception as e:
            traceback.print_exc()
            job.update(status="fehler", fehler=f"Interner Fehler: {e}", code=500)
        finally:
            fortschritt.setzen(None)
            db.undo_setzen(None)
            job["ende"] = db.now()
    threading.Thread(target=lauf, daemon=True).start()
    return {"job": jid}


@route("GET", r"/api/jobs")
def get_jobs(h, body, q):
    with _jobs_lock:
        return [{k: v for k, v in j.items() if k != "ergebnis"} for j in _jobs.values()]


@route("GET", r"/api/jobs/(?P<jid>\w+)")
def get_job(h, body, q, jid):
    with _jobs_lock:
        j = _jobs.get(jid)
    if not j:
        raise audits.Fehler("Aufgabe nicht gefunden (App neu gestartet?).", 404)
    return j


@route("POST", r"/api/jobs/(?P<jid>\w+)/gesehen")
def post_job_gesehen(h, body, q, jid):
    with _jobs_lock:
        if jid in _jobs and _jobs[jid]["status"] != "laeuft":
            _jobs.pop(jid)
    return {"ok": True}


# ------------------------------------------------------------------ Einstellungen

# Change Log (Ben, 16.12.2026): erzeugt aus der Git-Historie (scripts/changelog_erzeugen.py), auf dem Mac nur gelesen
CHANGELOG = Path(__file__).resolve().parent / "changelog"


@route("GET", r"/api/changelog")
def get_changelog(h, body, q):
    try:
        return json.loads((CHANGELOG / "changelog.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"stand": "", "eintraege": []}


@route("GET", r"/api/changelog/(?P<kurz>[0-9a-f]{7,12})/code")
def get_changelog_code(h, body, q, kurz):
    import gzip
    p = CHANGELOG / "diffs" / f"{kurz}.diff.gz"
    if not p.is_file():
        raise audits.Fehler("Zu dieser Änderung liegt kein Code vor.", 404)
    with gzip.open(p, "rt", encoding="utf-8", errors="replace") as fh:
        return {"hash": kurz, "code": fh.read()}


@route("GET", r"/api/config")
def get_config(h, body, q):
    c = config.load()
    c["felder"] = config.field_defs(c)
    c["datenordner"] = str(config.data_dir())
    return c


@route("PUT", r"/api/config")
def put_config(h, body, q):
    fmap = {f["key"] for f in config.field_defs()}
    if "pflichtfelder" in body:
        unknown = [k for k in body["pflichtfelder"] if k not in fmap]
        if unknown:
            raise audits.Fehler("Unbekannte Pflichtfelder: " + ", ".join(unknown))
    return config.save(body)


# ------------------------------------------------------------------ Audits

@route("GET", r"/api/audits")
def list_audits(h, body, q):
    return audits.list_audits(q.get("suche", [""])[0], q.get("status", [""])[0], q.get("archiv", ["0"])[0] == "1")


@route("POST", r"/api/audits")
def new_audit(h, body, q):
    b = body or {}
    return audits.create_draft(str(b.get("zertstelle") or "TNC"), str(b.get("organisation") or ""),
                               str(b.get("jahr") or ""), str(b.get("vorlage") or ""),
                               str(b.get("art") or "audit"), str(b.get("variante") or ""))


# KRITIS-Audit (Ben, 18.12.2026): Prüfumfang, Freigabe-Dashboard, Ablage in „Dokumente BSI“/„Dokumente TNC“
@route("POST", r"/api/audits/(?P<aid>\w+)/kritis/umfang")
def post_kritis_umfang(h, body, q, aid):
    kritis.umfang_setzen(aid, str((body or {}).get("umfang") or ""))
    audits.write_snapshot(aid)
    return _detail(aid)


@route("GET", r"/api/audits/(?P<aid>\w+)/kritis/freigabe")
def get_kritis_freigabe(h, body, q, aid):
    return kritis.freigabe(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/kritis/ablegen")
def post_kritis_ablegen(h, body, q, aid):
    b = body or {}
    return kritis.ablegen(aid, str(b.get("gruppe") or ""), b.get("datei") or {})


@route("POST", r"/api/audits/(?P<aid>\w+)/kritis/ordner-oeffnen")
def post_kritis_ordner(h, body, q, aid):
    return {"ok": True, "pfad": kritis.ordner_oeffnen(aid, str((body or {}).get("gruppe") or ""))}


# Startmaske: Dashboard und Unternehmen je Zertifizierungsstelle, Jahresreiter im Audit (Ben, 18.12.2026)
@route("GET", r"/api/unternehmen")
def get_unternehmen(h, body, q):
    return unternehmen.uebersicht()


@route("GET", r"/api/unternehmen/firma")
def get_firma(h, body, q):
    return unternehmen.firma(q.get("stelle", ["TNC"])[0], q.get("key", [""])[0])


@route("GET", r"/api/audits/(?P<aid>\w+)/unternehmen")
def get_audit_firma(h, body, q, aid):
    return unternehmen.firma_zu_audit(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/zertstelle")
def post_zertstelle(h, body, q, aid):
    audits.set_zertstelle(aid, str(body.get("zertstelle") or ""))
    audits.write_snapshot(aid)
    return _detail(aid)


_bereinigt: set = set()


def _detail(aid):
    if aid not in _bereinigt:  # einmal je Programmstart: Transkript-Spuren aus übernommenen Feststellungen entfernen
        _bereinigt.add(aid)
        try:
            eigennotizen.spuren_bereinigen(aid)
        except Exception as e:
            print(f"Bereinigung Feststellungen {aid}: {e}")
    try:
        audits.status_automatik(aid)
    except Exception as e:
        print(f"Statusautomatik {aid}: {e}")
    a = audits.get_audit(aid)
    if a["stammdaten"].get("Standorte"):   # Sitz der Organisation immer vorn, Anschrift aus den Stammdaten
        a["stammdaten"]["Standorte"] = audits.standorte.liste(a["stammdaten"])
    a["einstufungen"] = bericht.einstufungen(a["stammdaten"])
    a["pruefung"] = audits.validate(aid)
    a["vorschlag_auditname"] = audits.suggested_name(a["stammdaten"])
    a["offene_pruefungen"] = len(audits.list_pending(aid))
    return a


@route("GET", r"/api/audits/(?P<aid>\w+)")
def get_audit(h, body, q, aid):
    return _detail(aid)


@route("DELETE", r"/api/audits/(?P<aid>\w+)")
def delete_audit(h, body, q, aid):
    return audits.loeschen(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/stammdaten")
def put_stammdaten(h, body, q, aid):
    na = body.get("na") or {}
    if not isinstance(na, dict):
        raise audits.Fehler("Ungültige Angabe für n.A.")
    a = audits.update_stammdaten(aid, body.get("werte", {}), body.get("quellen_bestaetigen"), na=na)
    sync = None
    if a["phase"] == "angelegt":
        sync = audits.sync_all(aid)
        audits.write_snapshot(aid)
    d = _detail(aid)
    d["sync"] = sync
    d["geaendert"] = a.get("geaendert", [])
    if a.get("geaendert"):
        d["auswirkung"] = audits.betroffene_dokumente(aid, [k for k in a["geaendert"] if k != "Auditname"] or a["geaendert"], sync)
    return d


@route("POST", r"/api/audits/(?P<aid>\w+)/planung-abgeschlossen")
def post_planung_abgeschlossen(h, body, q, aid):
    return audits.planung_abgeschlossen(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/status")
def post_status(h, body, q, aid):
    audits.set_status(aid, body.get("status", ""))
    audits.write_snapshot(aid)
    return _detail(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/archiv")
def post_archiv(h, body, q, aid):
    audits.set_archived(aid, bool(body.get("archiviert")))
    return _detail(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/bestaetigen")
def post_confirm(h, body, q, aid):
    audits.confirm(aid)
    return _detail(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/bestaetigung-aufheben")
def post_unconfirm(h, body, q, aid):
    audits.unconfirm(aid)
    return _detail(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/quellen")
def post_sources(h, body, q, aid):
    audits.get_audit(aid)
    files = body.get("dateien", [])
    allc, notes = [], []
    fdefs = config.field_defs()
    plaene = []
    bestellungen = []   # Ben (19.12.2026): Standorte der DQS-Bestellung nach den Stammdaten in die Standortliste
    for f in files:
        data = base64.b64decode(f.get("daten", ""))
        if len(data) > MAX_UPLOAD:
            notes.append(f"{f.get('name')}: Datei zu groß.")
            continue
        if uebernahme.ist_auditplan(f.get("name", ""), data):
            # Ben (15.12.2026): ein Auditplan liefert nur die Auditsessions, nie Stammdaten
            plaene.append({"name": f.get("name", "Auditplan.docx"), "daten": f.get("daten", "")})
            notes.append(f"{f.get('name')}: Auditplan – nicht als Stammdatenquelle gelesen, nur die Auditsessions werden übernommen.")
            continue
        if audits.stelle_von(aid) == "DQS":
            # Ben (15.12.2026): DQS-Bestellung – alles auswerten und speichern, Datei in den Auditordner
            best = dqs_bestellung.als_kandidaten(f.get("name", "Bestellung.pdf"), data)
            if best:
                c, d_ = best
                e_ = dqs_bestellung.speichern(aid, f.get("name", "Bestellung.pdf"), data, d_)
                bestellungen.append(d_)
                allc.extend(c)
                notes.append(f"{f.get('name')}: DQS-Bestellung {d_.get('bestellnummer', '')} ausgewertet und gespeichert – "
                             + ("im Auditordner abgelegt." if e_["abgelegt"] == "auditordner"
                                else "wird beim Anlegen des Audits in den Auditordner gelegt."))
                continue
            jat = dqs_jat.als_kandidaten(f.get("name", "JAT.pdf"), data)
            if jat:
                c, d_ = jat
                e_ = dqs_jat.speichern(aid, f.get("name", "JAT.pdf"), data, d_)
                allc.extend(c)
                notes.append(f"{f.get('name')}: JAT {d_.get('calc_nr', '')} ausgewertet und gespeichert – "
                             + ("im Auditordner abgelegt." if e_["abgelegt"] == "auditordner"
                                else "wird beim Anlegen des Audits in den Auditordner gelegt."))
                continue
        c, n = extract.extract(f.get("name", "Datei"), data, fdefs)
        allc.extend(c)
        notes.extend(n)
    plan = uebernahme.plan_uebernehmen(aid, plaene) if plaene else None
    if plaene and not allc:   # nur Auditpläne: Stammdaten bleiben unberührt
        return {"uebernommen": [], "vorausgefuellt": [], "konflikte": [], "hinweise": notes, "plan": plan,
                "audit": _detail(aid), "kandidaten": []}
    allc = audits.standards_zuordnen(aid, allc)
    res = audits.apply_candidates(aid, allc, notes)
    for d_ in bestellungen:
        st_ = dqs_bestellung.standorte_uebernehmen(aid, d_)
        if st_["neu"] or st_["ergaenzt"]:
            res.setdefault("hinweise", []).append(f"Standortliste aus der DQS-Bestellung: {st_['neu']} Standort(e) neu, {st_['ergaenzt']} ergänzt.")
            if audits.get_audit(aid)["phase"] == "angelegt":
                res["sync"] = audits.sync_all(aid)
    if plan:
        res["plan"] = plan
    if res.get("sync"):
        res["auswirkung"] = audits.betroffene_dokumente(aid, res["uebernommen"] + res["vorausgefuellt"], res["sync"])
    res["audit"] = _detail(aid)
    res["kandidaten"] = allc
    return res


# ------------------------------------------------------------------ Bestehende Auditdokumente einlesen (Ben, 17.12.2026)

@route("GET", r"/api/audits/(?P<aid>\w+)/import")
def get_import(h, body, q, aid):
    audits.get_audit(aid)
    return dokimport.ansicht(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/import/analysieren")
def post_import_analysieren(h, body, q, aid):
    return dokimport.analysieren(aid, body.get("dateien") or [])


@route("POST", r"/api/audits/(?P<aid>\w+)/import/(?P<lid>\w+)/datei/(?P<sha>[0-9a-f]+)")
def post_import_datei(h, body, q, aid, lid, sha):
    return dokimport.datei_setzen(aid, lid, sha, body or {})


@route("POST", r"/api/audits/(?P<aid>\w+)/import/(?P<lid>\w+)/entwurf")
def post_import_entwurf(h, body, q, aid, lid):
    return dokimport.entwurf_setzen(aid, lid, str(body.get("feld") or ""), body.get("wert"))


@route("POST", r"/api/audits/(?P<aid>\w+)/import/(?P<lid>\w+)/uebernehmen")
def post_import_uebernehmen(h, body, q, aid, lid):
    res = dokimport.uebernehmen(aid, lid, str(body.get("plan_modus") or ""), body.get("erwartet") or {}, body.get("inhalt_wahl") or {})
    res["audit"] = _detail(aid)
    return res


@route("POST", r"/api/audits/(?P<aid>\w+)/import/(?P<lid>\w+)/plan")
def post_import_plan(h, body, q, aid, lid):
    res = dokimport.plan_uebernehmen(aid, lid, str(body.get("plan_modus") or ""))
    res["audit"] = _detail(aid)
    return res


@route("POST", r"/api/audits/(?P<aid>\w+)/import/(?P<lid>\w+)/klaerung/(?P<kid>\w+)")
def post_import_klaerung(h, body, q, aid, lid, kid):
    res = dokimport.entscheiden(aid, lid, kid, str(body.get("aktion") or ""), body.get("wert"), str(body.get("feld") or ""))
    res["audit"] = _detail(aid)
    return res


@route("POST", r"/api/audits/(?P<aid>\w+)/import/(?P<lid>\w+)/verwerfen")
def post_import_verwerfen(h, body, q, aid, lid):
    return dokimport.verwerfen(aid, lid)


@route("GET", r"/api/audits/(?P<aid>\w+)/import/planziel")
def get_import_planziel(h, body, q, aid):
    return dokimport.plan_ziel(aid, (q.get("datei") or [""])[0], (q.get("session") or [""])[0], (q.get("zeile") or [""])[0])


@route("GET", r"/api/audits/(?P<aid>\w+)/import/quelle/(?P<sha>[0-9a-f]+)")
def get_import_quelle(h, body, q, aid, sha):
    return dokimport.vorschau(aid, sha, (q.get("ort") or [""])[0], (q.get("wert") or [""])[0])


# TNC-Kalkulation (ACE-Tool, Ben 17.12.2026): eigener Reiter mit Ablagefeld
@route("POST", r"/api/audits/(?P<aid>\w+)/chat")
def post_chat(h, body, q, aid):
    """Chatfenster (Ben, 17.12.2026): Frage zum geöffneten Audit; liest nur, Änderungen nur als Vorschlag."""
    audits.get_audit(aid)
    return chat.antworten(aid, body.get("frage"), body.get("verlauf"))


@route("POST", r"/api/audits/(?P<aid>\w+)/chat/vorschau")
def post_chat_vorschau(h, body, q, aid):
    """Befehl aus dem Chat (Ben, 18.12.2026): Vorschau berechnen, schreibt nichts (bei Dokumenten als Hintergrundauftrag)."""
    from . import chat_befehle
    return chat_befehle.vorschau(aid, body.get("befehl") or {})


@route("GET", r"/api/audits/(?P<aid>\w+)/chat/vorschau")
def get_chat_vorschau(h, body, q, aid):
    """Zuletzt berechnete Vorschau eines Befehls (übersteht Neuladen und Reiterwechsel)."""
    from . import chat_befehle
    audits.get_audit(aid)
    return chat_befehle.gespeichert(aid, (q.get("befehl") or [""])[0])


@route("POST", r"/api/audits/(?P<aid>\w+)/chat/ausfuehren")
def post_chat_ausfuehren(h, body, q, aid):
    """Befehl aus dem Chat ausführen – nur auf Knopfdruck, mit „↶ Rückgängig“."""
    from . import chat_befehle
    r = chat_befehle.ausfuehren(aid, body.get("vorschau") or {})
    if r.get("kind") == "stammdaten":
        d = put_stammdaten(h, {"werte": r.pop("werte", {})}, q, aid) if r.get("werte") else {}
        r["auswirkung"] = d.get("auswirkung")
    elif r.get("kind") == "audittag" and r.get("ids"):
        audits.write_snapshot(aid)
        r.update(_live(aid, "audittag", r["ids"][0]))
    else:
        audits.write_snapshot(aid)
    return r


@route("GET", r"/api/audits/(?P<aid>\w+)/kalkulation")
def get_kalkulation(h, body, q, aid):
    return tnc_kalkulation.ansicht(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/kalkulation")
def post_kalkulation(h, body, q, aid):
    d = body.get("datei") or {}
    try:
        roh = base64.b64decode(str(d.get("daten") or ""))
    except Exception:
        raise audits.Fehler("Datei konnte nicht gelesen werden.")
    return tnc_kalkulation.speichern(aid, str(d.get("name") or "Kalkulation.xlsm"), roh)


@route("POST", r"/api/audits/(?P<aid>\w+)/kalkulation/stammdaten")
def post_kalkulation_stammdaten(h, body, q, aid):
    res = tnc_kalkulation.stammdaten_uebernehmen(aid)
    res["audit"] = _detail(aid)
    res.update(tnc_kalkulation.ansicht(aid))
    return res


@route("POST", r"/api/audits/(?P<aid>\w+)/kalkulation/standorte")
def post_kalkulation_standorte(h, body, q, aid):
    zeilen = body.get("zeilen") or []
    if not isinstance(zeilen, list):
        raise audits.Fehler("Ungültige Standortauswahl.")
    res = tnc_kalkulation.standorte_uebernehmen(aid, zeilen, str(body.get("haupt") or ""), kundendaten=bool(body.get("kundendaten")))
    a = audits.get_audit(aid)
    if a["phase"] == "angelegt":
        res["sync"] = audits.sync_all(aid)
        audits.write_snapshot(aid)
    res["audit"] = _detail(aid)
    res.update(tnc_kalkulation.ansicht(aid))
    return res


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs-bestellung/neu-auswerten")
def post_dqs_bestellung_neu(h, body, q, aid):
    """Ben (19.12.2026): Auditteam mit Stunden und Standorte aus der Bestellung (auch für schon eingelesene)."""
    res = dqs_bestellung.neu_auswerten(aid)
    if audits.get_audit(aid)["phase"] == "angelegt":
        res["sync"] = audits.sync_all(aid)
        audits.write_snapshot(aid)
    res["audit"] = _detail(aid)
    return res


@route("GET", r"/api/audits/(?P<aid>\w+)/dqs-bestellungen")
def get_dqs_bestellungen(h, body, q, aid):
    audits.get_audit(aid)
    return dqs_bestellung.liste(aid)


@route("GET", r"/api/audits/(?P<aid>\w+)/dqs-unterlagen")
def get_dqs_unterlagen(h, body, q, aid):
    """Bestellung(en), JAT und der Abgleich der Auditzeit (Ben, 15.12.2026)."""
    neu = None
    if any((e.get("version") or 0) < dqs_bestellung.AUSWERTUNG_VERSION for e in dqs_bestellung.liste(aid)):
        # Ben (19.12.2026): vor dem Update eingelesene Bestellung – Auditteam und Standorte jetzt nachziehen
        try:
            neu = dqs_bestellung.neu_auswerten(aid)
            if audits.get_audit(aid)["phase"] == "angelegt":
                audits.sync_all(aid)
                audits.write_snapshot(aid)
            neu["audit"] = _detail(aid)
        except audits.Fehler:
            neu = None
    a = audits.get_audit(aid)
    return {"bestellungen": dqs_bestellung.liste(aid), "jat": dqs_jat.liste(aid),
            "auditzeit": dqs_jat.abgleich(aid, a["stammdaten"]), "neu_ausgewertet": neu}


@route("POST", r"/api/audits/(?P<aid>\w+)/quelle-waehlen")
def post_choose(h, body, q, aid):
    a = audits.choose_candidate(aid, body["feld"], body.get("wert", ""), body.get("datei", ""), body.get("fundstelle", ""))
    d = _detail(aid)
    if a["phase"] == "angelegt":
        sync = audits.sync_all(aid)
        audits.write_snapshot(aid)
        d["auswirkung"] = audits.betroffene_dokumente(aid, [body["feld"]], sync)
    return d


# ------------------------------------------------------------------ Vorlagen & Dokumente

@route("GET", r"/api/audits/(?P<aid>\w+)/vorlagen")
def get_templates(h, body, q, aid):
    return audits.templates_for_audit(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/auswahl")
def put_selection(h, body, q, aid):
    res = audits.set_selection(aid, body["rel_path"], bool(body.get("ausgewaehlt")))
    return {**audits.templates_for_audit(aid), "ergebnis": res}


@route("POST", r"/api/audits/(?P<aid>\w+)/anlegen")
def post_create(h, body, q, aid):
    r = audits.create_audit_folder(aid)
    zf_wachsen.anstossen(aid, sofort=True)   # Unternehmensprofil und Zusammenfassung (Standardtexte) gleich erzeugen
    return r


@route("POST", r"/api/audits/(?P<aid>\w+)/dokumente-hinzufuegen")
def post_add_docs(h, body, q, aid):
    res = audits.copy_templates(aid, body.get("rel_paths", []), body.get("konflikt_aktionen"))
    audits.write_snapshot(aid)
    return res


@route("POST", r"/api/audits/(?P<aid>\w+)/dokumente/(?P<did>\d+)/entfernen")
def post_remove_doc(h, body, q, aid, did):
    return audits.dokument_entfernen(aid, int(did))


@route("GET", r"/api/audits/(?P<aid>\w+)/dokumente")
def get_docs(h, body, q, aid):
    a = audits.get_audit(aid)
    docs = audits.scan_audit_folder(aid)
    return {"ordner": a["folder"], "dokumente": docs, "pruefungen": audits.list_pending(aid)}


@route("POST", r"/api/audits/(?P<aid>\w+)/sync")
def post_sync(h, body, q, aid):
    res = audits.sync_all(aid)
    res["dokumente_liste"] = audits.list_documents(aid)
    res["pruefungen"] = audits.list_pending(aid)
    return res


@route("POST", r"/api/audits/(?P<aid>\w+)/dokumente/(?P<did>\d+)/verwalten")
def post_manage(h, body, q, aid, did):
    return audits.manage_document(aid, int(did))


@route("POST", r"/api/audits/(?P<aid>\w+)/dokumente/(?P<did>\d+)/sync")
def post_sync_doc(h, body, q, aid, did):
    return audits.sync_document(aid, int(did), force=True)


@route("POST", r"/api/audits/(?P<aid>\w+)/dokumente/(?P<did>\d+)/oeffnen")
def post_open(h, body, q, aid, did):
    return {"ergebnis": audits.open_document(aid, int(did))}


@route("POST", r"/api/audits/(?P<aid>\w+)/dokumente/(?P<did>\d+)/pdf")
def post_pdf(h, body, q, aid, did):
    """PDF aus dem Word-Dokument erzeugen; bei vorhandener PDF erst nachfragen (modus ueberschreiben|beide)."""
    with audits.audit_lock(aid):
        return pdfexport.erzeugen(aid, int(did), str(body.get("modus") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/dokumente/(?P<did>\d+)/in-docx")
def post_in_docx(h, body, q, aid, did):
    """Datei im alten Word-Format mit Endung .docx in ein echtes .docx umwandeln (Original wird gesichert)."""
    with audits.audit_lock(aid):
        return pdfexport.in_docx_umwandeln(aid, int(did))


@route("POST", r"/api/audits/(?P<aid>\w+)/ordner-oeffnen")
def post_open_folder(h, body, q, aid):
    a = audits.get_audit(aid)
    if not a["folder"]:
        raise audits.Fehler("Noch kein Auditordner angelegt.", 409)
    return {"ergebnis": audits.open_path(Path(a["folder"]))}


@route("POST", r"/api/audits/(?P<aid>\w+)/pruefungen/(?P<pid>\d+)")
def post_resolve(h, body, q, aid, pid):
    res = audits.resolve_pending(aid, int(pid), body.get("aktion", ""))
    res["audit"] = _detail(aid)
    return res


@route("POST", r"/api/audits/(?P<aid>\w+)/bericht")
def post_report(h, body, q, aid):
    return report.build_report(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/nk-formulare")
def post_nk(h, body, q, aid):
    return report.build_nk_forms(aid)


@route("GET", r"/api/audits/(?P<aid>\w+)/protokoll")
def get_log(h, body, q, aid):
    audits.get_audit(aid)
    rows = db.conn().execute("SELECT ts, action, detail FROM changelog WHERE audit_id=? ORDER BY id DESC LIMIT 300",
                             (aid,)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------ Dokument-Reiter

@route("POST", r"/api/audits/(?P<aid>\w+)/ki/formulieren")
def post_ki_formulieren(h, body, q, aid):
    """Feststellung bzw. Auditnotiz mit dem Prompt aus dem Reiter „Prompts“ umformulieren (KI je Audit-Einstellung)."""
    audits.get_audit(aid)
    text = str(body.get("text") or "").strip()
    if not text:
        raise audits.Fehler("Bitte zuerst einen eigenen Text eingeben.")
    art = "feststellung" if body.get("art") == "feststellung" else "notiz"
    kontext = {k: str(v) for k, v in (body.get("kontext") or {}).items() if isinstance(k, str)}
    zweck = f"feststellung_{kontext.get('einstufung', '').strip()}" if art == "feststellung" else "notiz_formulieren"
    st = ki.status(zweck)
    if not st.get("bereit"):
        raise audits.Fehler("Keine KI bereit: " + str(st.get("text") or "") + " (Auswahl je Prompt auf der Seite „Prompts“.)")
    norm = None
    if art == "feststellung" and body.get("norm_bestimmen"):
        # Ben (16.12.2026): erst den Normbezug fachlich bestimmen, dann zum richtigen Hauptbezug formulieren
        from . import fs_norm, fs_normbezug
        stds = fs_norm.standards(audits.get_audit(aid).get("stammdaten") or {})
        erg = fs_normbezug.bestimmen(text, stds, kontext.get("einstufung", ""), kontext.get("normbezug", ""), aid)
        if erg and erg.get("haupt"):
            k, w = fs_normbezug.zusammensetzen(kontext.get("normbezug", ""), str(body.get("weitere") or ""), erg, text)
            norm = {"kriterium": k, "weitere": w, "gruende": erg.get("gruende") or {}, "verworfen": erg.get("verworfen") or [],
                    "modus": erg.get("modus")}
            kontext["normbezug"] = k
            if w:
                kontext["weitere Normbezüge"] = w
    try:
        neu = ki.formulieren(art, text, kontext, aid)
    except ki.KiFehler as e:
        raise audits.Fehler(str(e))
    res = {"text": neu, "anbieter": st.get("anbieter")}
    if art == "feststellung":   # im Text genannte Kapitel/Controls: Hauptbezug + weitere (Ben, 16.12.2026)
        from . import fs_norm
        k, w = fs_norm.zusammenfuehren(kontext.get("normbezug"), (norm or {}).get("weitere", str(body.get("weitere") or "")), neu,
                                       fs_norm.standards(audits.get_audit(aid).get("stammdaten") or {}))
        res["norm"] = {**(norm or {}), "kriterium": k, "weitere": w}
    return res


@route("GET", r"/api/audits/(?P<aid>\w+)/fuellstand")
def get_fill(h, body, q, aid):
    return dokfelder.fuellstaende(aid)


@route("GET", r"/api/audits/(?P<aid>\w+)/dokumente/(?P<did>\d+)/felder")
def get_doc_fields(h, body, q, aid, did):
    return dokfelder.ansicht(aid, int(did))


@route("GET", r"/api/audits/(?P<aid>\w+)/dokumente/(?P<did>\d+)/vorschau")
def get_preview(h, body, q, aid, did):
    a = audits.get_audit(aid)
    r = db.conn().execute("SELECT rel_path FROM documents WHERE id=? AND audit_id=?", (int(did), aid)).fetchone()
    folder = audits.audit_folder(a)
    if not r or not folder:
        raise audits.Fehler("Dokument nicht gefunden.", 404)
    p = folder / r["rel_path"]
    if not audits.inside(folder, p) or not p.exists() or p.suffix.lower() not in (".docx",):
        raise audits.Fehler("Für dieses Dokument gibt es keine Vorschau.", 400)
    return {"html": vorschau.html(p)}


@route("POST", r"/api/audits/(?P<aid>\w+)/importkonflikte/(?P<iid>\d+)")
def post_importkonflikt(h, body, q, aid, iid):
    """Zielkonflikt aus dem Dokumentenimport entscheiden: wahl „a“ (Auditdoku bleibt) oder „b“ (Upload)."""
    from . import imp_inhalt
    return imp_inhalt.konflikt_entscheiden(aid, int(iid), str(body.get("wahl") or ""))


@route("PUT", r"/api/audits/(?P<aid>\w+)/dokumente/(?P<did>\d+)/felder")
def put_doc_fields(h, body, q, aid, did):
    werte = body.get("werte") or {}
    na = body.get("na") or {}
    if not isinstance(werte, dict) or not isinstance(na, dict):
        raise audits.Fehler("Ungültige Werte.")
    return dokfelder.speichern(aid, int(did), werte, na)


# ------------------------------------------------------------------ Einträge der Auditdokumentation

@route("POST", r"/api/audits/(?P<aid>\w+)/normbezug")
def post_normbezug(h, body, q, aid):
    """Vorschlag für Bereich und Normbezug einer Feststellung (lokaler Stichwortkatalog, kein KI-Dienst)."""
    a = audits.get_audit(aid)
    bereiche = []
    for t in report.items(aid, "audittag"):
        for z in t.get("zeilen") or []:
            for k in ("prozess", "ort"):
                v = str(z.get(k) or "").strip()
                if v and v not in bereiche and not re.search(r"besprechung|pause|rundgang", v, re.I):
                    bereiche.append(v)
    for f in report.items(aid, "feststellung"):
        v = str(f.get("bereich") or "").strip()
        if v and v not in bereiche:
            bereiche.append(v)
    return normkatalog.vorschlag(str(body.get("text") or ""), bericht._standards(a["stammdaten"]), None, bereiche)


@route("GET", r"/api/audits/(?P<aid>\w+)/planung")
def get_planung(h, body, q, aid):
    a = audits.get_audit(aid)
    return planung.info(aid, a["stammdaten"])


# Arbeitsblatt Auditzusammenfassung
@route("GET", r"/api/audits/(?P<aid>\w+)/zusammenfassung")
def get_zusammenfassung(h, body, q, aid):
    return {"stellen": zusammenfassung.stellen(aid), "workflow": zusammenfassung.workflow_plan(aid)}


@route("GET", r"/api/audits/(?P<aid>\w+)/zusammenfassung/offen")
def get_zf_offen(h, body, q, aid):
    return zusammenfassung.offene(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/zusammenfassung/(?P<did>\d+)/(?P<nr>\d+)")
def put_zusammenfassung(h, body, q, aid, did, nr):
    return zusammenfassung.speichern(aid, int(did), int(nr), str(body.get("text") or ""), str(body.get("stand") or ""),
                                     body.get("sicherung", True) is not False)


# ------------------------------------------------------------------ DQS: Bewertung des Managementsystems, ISO-27001-Checkliste (Ben, 18.12.2026)

@route("GET", r"/api/audits/(?P<aid>\w+)/dqs-bewertung")
def get_dqs_bewertung(h, body, q, aid):
    return dqs_bewertung.ansicht(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/dqs-bewertung")
def put_dqs_bewertung(h, body, q, aid):
    return dqs_bewertung.feld_speichern(aid, str(body.get("key") or ""), str(body.get("text") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs-bewertung/aktualisieren")
def post_dqs_bewertung_aktualisieren(h, body, q, aid):
    audits.get_audit(aid)
    if body.get("standard"):
        dqs_bewertung.standardtexte(aid)
    dqs_bewertung.anstossen(aid, sofort=True)
    return {"gestartet": True}


@route("PUT", r"/api/audits/(?P<aid>\w+)/dqs-bewertung/thema")
def put_dqs_bewertung_thema(h, body, q, aid):
    return dqs_bewertung.thema_setzen(aid, str(body.get("key") or ""),
                                      None if body.get("na") is None else bool(body.get("na")),
                                      None if body.get("erzwingen") is None else bool(body.get("erzwingen")))


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs-bewertung/vorschlag")
def post_dqs_bewertung_vorschlag(h, body, q, aid):
    return dqs_bewertung.vorschlag(aid, str(body.get("key") or ""), bool(body.get("uebernehmen")))


# Ben (18.12.2026): Reiter „Auditierte Themen“ (DQS-Formular „Eintrag bearbeiten“ je Thema)
@route("GET", r"/api/audits/(?P<aid>\w+)/dqs-themen")
def get_dqs_themen(h, body, q, aid):
    return dqs_themen.ansicht(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/dqs-themen")
def put_dqs_themen(h, body, q, aid):
    return dqs_themen.feld_speichern(aid, str(body.get("key") or ""), str(body.get("feld") or ""), str(body.get("text") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs-themen/vorschlag")
def post_dqs_themen_vorschlag(h, body, q, aid):
    return dqs_themen.vorschlag(aid, str(body.get("key") or ""), str(body.get("feld") or ""), bool(body.get("uebernehmen")))


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs-themen/aktualisieren")
def post_dqs_themen_aktualisieren(h, body, q, aid):
    audits.get_audit(aid)
    dqs_bewertung.anstossen(aid, sofort=True)
    return {"gestartet": True}


@route("GET", r"/api/audits/(?P<aid>\w+)/iso-checkliste")
def get_iso_checkliste(h, body, q, aid):
    return dqs_checkliste.ansicht(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/iso-checkliste")
def put_iso_checkliste(h, body, q, aid):
    return dqs_checkliste.feld_setzen(aid, str(body.get("ref") or ""), body.get("wert"))


@route("GET", r"/api/audits/(?P<aid>\w+)/iso-checkliste/stand")
def get_iso_checkliste_stand(h, body, q, aid):
    return dqs_checkliste.fuellstand(aid) or {}


@route("PUT", r"/api/audits/(?P<aid>\w+)/iso-checkliste/spalte")
def put_iso_checkliste_spalte(h, body, q, aid):
    return dqs_checkliste.spalte_setzen(aid, str(body.get("spalte") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/iso-checkliste/excel")
def post_iso_checkliste_excel(h, body, q, aid):
    return dqs_checkliste.excel_entscheiden(aid, bool(body.get("uebernehmen")))


@route("POST", r"/api/audits/(?P<aid>\w+)/iso-checkliste/aktualisieren")
def post_iso_checkliste_aktualisieren(h, body, q, aid):
    audits.get_audit(aid)
    dqs_checkliste.abgleich(aid)
    dqs_bewertung.anstossen(aid, sofort=True)
    return {"gestartet": True}


@route("GET", r"/api/audits/(?P<aid>\w+)/zusammenfassung/dashboard")
def get_zf_dashboard(h, body, q, aid):
    return {"stellen": zf_wachsen.dashboard(aid), "laeuft": zf_wachsen.laeuft(aid)}


@route("POST", r"/api/audits/(?P<aid>\w+)/zusammenfassung/aktualisieren")
def post_zf_aktualisieren(h, body, q, aid):
    audits.get_audit(aid)
    zf_wachsen.anstossen(aid, sofort=True)
    return {"gestartet": True}


@route("PUT", r"/api/audits/(?P<aid>\w+)/zusammenfassung/(?P<did>\d+)/(?P<nr>\d+)/na")
def put_zf_na(h, body, q, aid, did, nr):
    r = zf_wachsen.na_setzen(aid, int(did), int(nr), int(body.get("punkt") or 0), bool(body.get("na")),
                             None if body.get("erzwingen") is None else bool(body.get("erzwingen")))
    return r


@route("POST", r"/api/audits/(?P<aid>\w+)/zusammenfassung/(?P<did>\d+)/(?P<nr>\d+)/vorschlag")
def post_zf_vorschlag(h, body, q, aid, did, nr):
    return zf_wachsen.vorschlag_uebernehmen(aid, int(did), int(nr), bool(body.get("uebernehmen")))


@route("PUT", r"/api/audits/(?P<aid>\w+)/zusammenfassung/(?P<did>\d+)/(?P<nr>\d+)/entwurf")
def put_zusammenfassung_entwurf(h, body, q, aid, did, nr):
    return zusammenfassung.entwurf_speichern(aid, int(did), int(nr), str(body.get("text") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/zusammenfassung/(?P<did>\d+)/(?P<nr>\d+)/ki")
def post_zusammenfassung_ki(h, body, q, aid, did, nr):
    return zusammenfassung.ki_entwurf(aid, int(did), int(nr), str(body.get("text") or ""))


@route("GET", r"/api/audits/(?P<aid>\w+)/unterschriften")
def get_unterschriften(h, body, q, aid):
    """Reiter „Digitale Unterschriften“: Dokumente, Status nach tatsächlichem Inhalt von „unterschriebene Dokumente“."""
    return unterschriften.status(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/unterschriften/auswahl")
def put_unterschriften_auswahl(h, body, q, aid):
    return unterschriften.auswahl_setzen(aid, body.get("auswahl") or [])


@route("POST", r"/api/audits/(?P<aid>\w+)/unterschriften/pruefen")
def post_unterschriften_pruefen(h, body, q, aid):
    return unterschriften.pruefen(aid, body.get("auswahl") or [])


@route("POST", r"/api/audits/(?P<aid>\w+)/unterschriften/erzeugen")
def post_unterschriften_erzeugen(h, body, q, aid):
    return unterschriften.erzeugen(aid, body.get("auswahl") or [], body.get("ersetzen") or [])


@route("POST", r"/api/audits/(?P<aid>\w+)/unterschriften/oeffnen")
def post_unterschriften_oeffnen(h, body, q, aid):
    return unterschriften.oeffnen(aid, str(body.get("datei") or ""), bool(body.get("pdf")))


@route("GET", r"/api/audits/(?P<aid>\w+)/unterschriften/adobe")
def get_unterschriften_adobe(h, body, q, aid):
    """Verbindung (ohne Schlüssel) und Empfänger aus den Stammdaten."""
    return unterschriften.adobe_info(aid)


@route("PUT", r"/api/adobe-sign")
def put_adobe_sign(h, body, q):
    """Integrationsschlüssel prüfen und speichern bzw. Verbindung trennen. Der Schlüssel wird nie zurückgegeben."""
    from . import adobe_sign
    if body.get("trennen"):
        return adobe_sign.trennen()
    return adobe_sign.verbinden(str(body.get("schluessel") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/unterschriften/senden")
def post_unterschriften_senden(h, body, q, aid):
    return unterschriften.senden(aid, body.get("auswahl") or [], body.get("empfaenger") or [],
                                 str(body.get("nachricht") or ""), bool(body.get("nacheinander", True)))


@route("POST", r"/api/audits/(?P<aid>\w+)/unterschriften/aktualisieren")
def post_unterschriften_aktualisieren(h, body, q, aid):
    return unterschriften.aktualisieren(aid, str(body.get("datei") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/unterschriften/erinnern")
def post_unterschriften_erinnern(h, body, q, aid):
    return unterschriften.erinnern(aid, str(body.get("datei") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/unterschriften/abbrechen")
def post_unterschriften_abbrechen(h, body, q, aid):
    return unterschriften.abbrechen(aid, str(body.get("datei") or ""), str(body.get("grund") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/unterschriften/ordner-oeffnen")
def post_unterschriften_ordner(h, body, q, aid):
    return unterschriften.ordner_oeffnen(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/workflow-doku")
def post_workflow(h, body, q, aid):
    return zusammenfassung.workflow_starten(aid, str(body.get("modus") or ""))


@route("GET", r"/api/audits/(?P<aid>\w+)/workflow-doku/(?P<jid>\w+)")
def get_workflow(h, body, q, aid, jid):
    return zusammenfassung.workflow_status(aid, jid)


# Themenleiste der Auditplanung (gilt für alle Audits) und Prüfgrundlagen
@route("GET", r"/api/planung/einstellungen")
def get_planung_einstellungen(h, body, q):
    """Einstellungen → Auditplanung (Ben, 15.12.2026): Themen, Normspalten, Prüfgrundlagen, Pflichtthemen – für alle Audits."""
    return planung.einstellungen()


@route("PUT", r"/api/planung/themen/reihenfolge")
def put_themen_reihenfolge(h, body, q):
    return pruefgrundlagen.reihenfolge([str(x) for x in body.get("namen") or []])


@route("PUT", r"/api/planung/themen")
def put_thema(h, body, q):
    return pruefgrundlagen.thema_speichern(str(body.get("alt") or ""), body.get("thema") or {})


@route("POST", r"/api/planung/themen/loeschen")
def post_thema_loeschen(h, body, q):
    return pruefgrundlagen.thema_loeschen(str(body.get("thema") or ""))


@route("POST", r"/api/planung/pruefgrundlagen/analysieren")
def post_pg_analysieren(h, body, q):
    return pruefgrundlagen.analysieren(body.get("dateien") or [], str(body.get("kuerzel") or ""), str(body.get("name") or ""))


@route("POST", r"/api/planung/pruefgrundlagen")
def post_pg(h, body, q):
    return pruefgrundlagen.uebernehmen(body)


@route("POST", r"/api/planung/pruefgrundlagen/entfernen")
def post_pg_entfernen(h, body, q):
    return pruefgrundlagen.entfernen(str(body.get("kuerzel") or ""))


@route("GET", r"/api/audits/(?P<aid>\w+)/eintraege")
def get_items(h, body, q, aid):
    audits.get_audit(aid)
    kind = q.get("art", [""])[0]
    if kind not in ITEM_KINDS:
        raise audits.Fehler("Unbekannte Art.")
    if kind == "audittag":
        from . import dqs_plan
        dqs_plan.nachziehen(aid)   # früher eingelesene DQS-Pläne: Anrechenbar/Standort ergänzen (Ben, 15.12.2026)
    if kind == "feststellung":
        fs_ki.anstossen(aid)       # KI-Fassung fehlender Sachverhalte im Hintergrund (Ben, 16.12.2026)
    return report.items(aid, kind)


@route("POST", r"/api/audits/(?P<aid>\w+)/feststellungen/normbezug")
def post_fs_normbezug(h, body, q, aid):
    """Normbezug fachlich bestimmen (Knopf im Dialog): Hauptbezug + weitere Controls/Kapitel mit Begründung."""
    from . import fs_norm, fs_normbezug
    a = audits.get_audit(aid)
    stds = fs_norm.standards(a.get("stammdaten") or {})
    text = str(body.get("rohtext") or "").strip() or str(body.get("sachverhalt") or "").strip()
    if not text:
        raise audits.Fehler("Bitte zuerst „Mein Text“ oder den Sachverhalt ausfüllen.")
    erg = fs_normbezug.bestimmen(text, stds, str(body.get("einstufung") or ""), str(body.get("kriterium") or ""), aid)
    if not erg or not erg.get("haupt"):
        raise audits.Fehler("Kein passender Normpunkt gefunden (nur für ISO 27001 / 27019 / IT-Sicherheitskatalog).")
    k, w = fs_normbezug.zusammensetzen(str(body.get("kriterium") or ""), str(body.get("weitere") or ""), erg, text)
    return {"kriterium": k, "weitere": w, "gruende": erg.get("gruende") or {}, "modus": erg.get("modus"),
            "verworfen": erg.get("verworfen") or [], "hinweis": erg.get("fehler") or ""}


@route("GET", r"/api/audits/(?P<aid>\w+)/feststellungen/ki-status")
def get_fs_ki_status(h, body, q, aid):
    """Läuft die automatische KI-Formulierung der Feststellungen gerade? (für das Nachladen der Liste)"""
    audits.get_audit(aid)
    return {"laeuft": fs_ki.laeuft(aid)}


@route("POST", r"/api/audits/(?P<aid>\w+)/eintraege")
def post_item(h, body, q, aid):
    audits.get_audit(aid)
    kind = body.get("art")
    if kind == "feststellung":
        _zf_anstossen(aid)
    if kind not in ITEM_KINDS:
        raise audits.Fehler("Unbekannte Art.")
    data = {k: v for k, v in (body.get("daten") or {}).items() if not k.startswith("_")}
    if kind == "feststellung" and str(data.get("rohtext") or "").strip() and str(data.get("sachverhalt") or "").strip() \
            and fs_ki._n(data["rohtext"]) != fs_ki._n(data["sachverhalt"]) and not data.get("ki_hinweis"):
        data["ki_quelle"] = fs_ki.quelle(data)   # Sachverhalt schon formuliert (Dialog) → nicht noch einmal
    with db.tx() as con:
        pos = con.execute("SELECT COALESCE(MAX(position),0)+1 FROM items WHERE audit_id=? AND kind=?", (aid, kind)).fetchone()[0]
        cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                          (aid, kind, db.j(data), pos, db.now(), db.now()))
        con.execute("UPDATE audits SET updated_at=? WHERE id=?", (db.now(), aid))
        db.log(con, aid, f"Eintrag angelegt ({kind})")
    audits.write_snapshot(aid)
    res = {"id": cur.lastrowid, **_live(aid, kind, cur.lastrowid)}
    if kind == "feststellung":
        fs_ki.anstossen(aid)
    return res


def _item(aid, iid):
    r = db.conn().execute("SELECT * FROM items WHERE id=? AND audit_id=?", (iid, aid)).fetchone()
    if not r:
        raise audits.Fehler("Eintrag gehört nicht zu diesem Audit oder existiert nicht.", 404)
    return r


@route("PUT", r"/api/audits/(?P<aid>\w+)/eintraege/(?P<iid>\d+)")
def put_item(h, body, q, aid, iid):
    old = db.pj(_item(aid, int(iid))["data"], {})
    if _item(aid, int(iid))["kind"] == "feststellung":
        _zf_anstossen(aid)
    data = {k: v for k, v in (body.get("daten") or {}).items() if not k.startswith("_")}
    for k in ("nk_datei", "nk_nr", "nk_ausgestellt", "dqs_uebertragen"):  # Verknüpfung mit dem NC-Dokument bleibt erhalten
        if k in old:
            data[k] = old[k]
    if _item(aid, int(iid))["kind"] == "feststellung":   # Bens eigener Bereich/Prozess bleibt (Ben, 16.12.2026)
        if old.get("bereich_manuell") or (old.get("bereich") or "") != (data.get("bereich") or old.get("bereich") or ""):
            data["bereich_manuell"] = True
        # KI-Fassung (Ben, 16.12.2026): ändert Ben den Sachverhalt selbst, bleibt er; sonst gehört er weiter zu ki_quelle
        for k in ("ki_quelle", "ki_fehler", "norm_aus", "ki_kriterium", "normbezug_v", "norm_gruende", "kriterium_manuell",
                  "weitere_manuell", "norm_verworfen", "normfrei_aus"):
            if k in old and k not in data:
                data[k] = old[k]
        # Hauptbezug von Ben geändert (andere Punkte, nicht nur Schreibweise) → bleibt, wird nicht neu bestimmt
        if re.sub(r"\W", "", str(data.get("kriterium") or "").lower()) != re.sub(r"\W", "", str(old.get("kriterium") or "").lower()):
            data["kriterium_manuell"] = True
        if re.sub(r"\W", "", str(data.get("kriterium_weitere") or "").lower()) != re.sub(r"\W", "", str(old.get("kriterium_weitere") or "").lower()):
            data["weitere_manuell"] = True   # Bens eigene weitere Punkte bleiben bei der Neubestimmung
        if fs_ki._n(data.get("sachverhalt")) != fs_ki._n(old.get("sachverhalt")) and fs_ki._n(data.get("sachverhalt")):
            data["ki_quelle"] = fs_ki.quelle(data)
            data["ki_kriterium"] = data.get("kriterium") or ""
            data.pop("ki_hinweis", None)
    kind = _item(aid, int(iid))["kind"]
    nk_doc = None
    if kind == "feststellung" and old.get("nk_datei") and not bericht.is_nc(data):
        nk_doc = _nk_dokument(aid, old)
        if nk_doc:
            audits.pruefe_nicht_geoeffnet(aid, nk_doc)
        for k in ("nk_datei", "nk_nr", "nk_ausgestellt"):
            data.pop(k, None)
    with db.tx() as con:
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(data), db.now(), int(iid), aid))
        con.execute("UPDATE audits SET updated_at=? WHERE id=?", (db.now(), aid))
    entfernt = audits.dokument_entfernen(aid, nk_doc["id"]) if nk_doc else None
    audits.write_snapshot(aid)
    res = {"ok": True, **_live(aid, kind, int(iid))}
    if kind == "feststellung":
        fs_ki.anstossen(aid)
    if entfernt and "auswirkung" in res:
        res["auswirkung"]["entfernt"] = [entfernt["datei"]]
        res["auswirkung"]["hinweise"].append(
            f"Keine Nichtkonformität mehr: „{entfernt['datei']}“ wurde aus dem Auditordner entfernt"
            + (f" (wiederherstellbar unter {entfernt['verschoben_nach']})." if entfernt.get("verschoben_nach") else "."))
    return res


@route("GET", r"/api/audits/(?P<aid>\w+)/dqs/feststellungen")
def get_dqs_feststellungen(h, body, q, aid):
    """DQS: blaue Felder des Formulars „Neuen Eintrag erstellen“ (Abschnitt 1 „Finding“) je Feststellung."""
    from . import dqs_feststellungen
    return dqs_feststellungen.felder(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/dqs/anmerkungen")
def put_dqs_anmerkungen(h, body, q, aid):
    """DQS: Textfeld Anmerkungen (Ben, 17.12.2026) speichern."""
    from . import dqs_feststellungen
    return dqs_feststellungen.anmerkungen_speichern(aid, str(body.get("text") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs/anmerkungen/(?P<was>uebertragen|vorschlag)")
def post_dqs_anmerkungen(h, body, q, aid, was):
    """DQS: Textfeld Anmerkungen als übertragen abhaken bzw. neu erzeugten Vorschlag annehmen/verwerfen."""
    from . import dqs_feststellungen
    if was == "uebertragen":
        return dqs_feststellungen.anmerkungen_uebertragen(aid, bool(body.get("ja", True)))
    return dqs_feststellungen.anmerkungen_vorschlag(aid, bool(body.get("annehmen", True)))


@route("POST", r"/api/audits/(?P<aid>\w+)/geltungsbereich/uebersetzen")
def post_geltungsbereich_uebersetzen(h, body, q, aid):
    """Geltungsbereich in eine weitere Sprache übersetzen (Ben, 17.12.2026). Speichert nichts in den Stammdaten –
    das macht die Oberfläche, damit Bens eigene Fassung nie überschrieben wird."""
    from . import geltung
    audits.get_audit(aid)   # Audit muss existieren
    sprache = str(body.get("sprache") or "Englisch").strip()
    if not geltung.sprache_gueltig(sprache):
        raise audits.Fehler("Unbekannte Sprache.")
    try:
        return {"text": geltung.uebersetzen(str(body.get("text") or ""), sprache), "sprache": sprache}
    except RuntimeError as e:
        raise audits.Fehler(str(e))


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs/feststellungen/(?P<iid>\d+)/uebertragen")
def post_dqs_uebertragen(h, body, q, aid, iid):
    """DQS: Feststellung als „in den DQS Audit-Manager übernommen“ abhaken (oder Haken entfernen)."""
    from . import dqs_feststellungen
    return dqs_feststellungen.uebertragen(aid, int(iid), bool(body.get("ja", True)))


@route("GET", r"/api/audits/(?P<aid>\w+)/rueckgaengig")
def get_rueckgaengig(h, body, q, aid):
    from . import rueckgaengig
    return rueckgaengig.liste(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/rueckgaengig")
def post_rueckgaengig(h, body, q, aid):
    """Letzte Schritte zurücknehmen – bis einschließlich body.bis (Gruppe), sonst nur den letzten."""
    from . import rueckgaengig
    res = rueckgaengig.zuruecknehmen(aid, body.get("bis") or None)
    if res.get("dokumente"):   # Feststellungen/Stammdaten zurück → Auditdokumente nachziehen
        try:
            res["auswirkung"] = _live(aid, "feststellung", None).get("auswirkung")
        except Exception as e:
            res["hinweis"] = f"Auditdokumente nicht aktualisiert: {e}"
    return res


@route("POST", r"/api/audits/(?P<aid>\w+)/feststellungen/validieren")
def post_fs_validieren(h, body, q, aid):
    """Alle Feststellungen abgleichen (Doppelte → Vorschlag) und Texte gegen den Prompt der Einstufung prüfen."""
    return fs_validieren.pruefen(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/feststellungen/zusammenfuehren")
def post_fs_zusammenfuehren(h, body, q, aid):
    """Gruppe doppelter Feststellungen zu einer zusammenführen (auf Bens Klick): die behaltene bekommt den
    zusammengeführten Text, die übrigen werden gelöscht (NC-Dokumente wiederherstellbar entfernt)."""
    ids = [int(x) for x in body.get("ids") or []]
    behalten = int(body.get("behalten") or 0)
    if behalten not in ids or len(ids) < 2:
        raise audits.Fehler("Ungültige Gruppe.")
    for i in ids:
        if _item(aid, i)["kind"] != "feststellung":
            raise audits.Fehler("Nur Feststellungen können zusammengeführt werden.")
    alt = db.pj(_item(aid, behalten)["data"], {})
    daten = {k: v for k, v in (body.get("daten") or {}).items() if k in ("einstufung", "sachverhalt", "kriterium", "standard", "nachweis")}
    zusammen = {**alt, **daten, "zusammengefuehrt_aus": sorted(set(ids) - {behalten})}
    for i in ids:   # zuerst prüfen, ob ein betroffenes NC-Dokument in Word geöffnet ist
        d = db.pj(_item(aid, i)["data"], {})
        nk = _nk_dokument(aid, d) if (i != behalten or not bericht.is_nc(zusammen)) else None
        if nk:
            audits.pruefe_nicht_geoeffnet(aid, nk)
    for i in ids:
        if i != behalten:
            delete_item(h, {}, q, aid, str(i))
    return put_item(h, {"daten": zusammen}, q, aid, str(behalten))


@route("DELETE", r"/api/audits/(?P<aid>\w+)/eintraege/(?P<iid>\d+)")
def delete_item(h, body, q, aid, iid):
    r = _item(aid, int(iid))
    if r["kind"] == "feststellung":
        _zf_anstossen(aid)
    data = db.pj(r["data"], {})
    nk_doc = _nk_dokument(aid, data) if r["kind"] == "feststellung" else None
    if nk_doc:  # vorher prüfen: in Word geöffnet -> nichts löschen
        audits.pruefe_nicht_geoeffnet(aid, nk_doc)
    with db.tx() as con:
        con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (int(iid), aid))
        db.log(con, aid, f"Eintrag gelöscht ({r['kind']})", r["data"][:300])
        if r["kind"] == "feststellung":  # zugehörige Maßnahmen gehören zur Feststellung
            for m in con.execute("SELECT id, data FROM items WHERE audit_id=? AND kind='massnahme'", (aid,)).fetchall():
                if str(db.pj(m["data"], {}).get("feststellung")) == str(iid):
                    con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (m["id"], aid))
                    db.log(con, aid, "Maßnahme mit Feststellung gelöscht", m["data"][:300])
    entfernt = audits.dokument_entfernen(aid, nk_doc["id"]) if nk_doc else None
    audits.write_snapshot(aid)
    res = {"ok": True, **_live(aid, r["kind"], None)}
    if entfernt and "auswirkung" in res:
        res["auswirkung"]["entfernt"] = [entfernt["datei"]]
        res["auswirkung"]["hinweise"].append(
            f"Das NC-Dokument „{entfernt['datei']}“ wurde aus dem Auditordner entfernt"
            + (f" (wiederherstellbar unter {entfernt['verschoben_nach']})." if entfernt.get("verschoben_nach") else "."))
    return res


# ------------------------------------------------------------------ Meine Notizen

@route("GET", r"/api/audits/(?P<aid>\w+)/bnetza")
def get_bnetza(h, body, q, aid):
    return bnetza.uebersicht(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/bnetza/(?P<did>\d+)/alt")
def post_bnetza_alt(h, body, q, aid, did):
    return bnetza.ablegen(aid, int(did), body.get("dateien") or [])


@route("POST", r"/api/audits/(?P<aid>\w+)/bnetza/alt/(?P<iid>\d+)/entfernen")
def post_bnetza_alt_entfernen(h, body, q, aid, iid):
    return bnetza.entfernen(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/bnetza/(?P<did>\d+)/zuruecksetzen")
def post_bnetza_zuruecksetzen(h, body, q, aid, did):
    return bnetza.zuruecksetzen(aid, int(did))


@route("POST", r"/api/audits/(?P<aid>\w+)/bnetza/alt/(?P<iid>\d+)/verschieben")
def post_bnetza_alt_verschieben(h, body, q, aid, iid):
    return bnetza.verschieben(aid, int(iid), int(body.get("dok") or 0))


@route("GET", r"/api/audits/(?P<aid>\w+)/bnetza/alt/(?P<iid>\d+)/datei")
def get_bnetza_alt_datei(h, body, q, aid, iid):
    p, name = bnetza.datei_pfad(aid, int(iid))
    return ("__datei__", p.read_bytes(), mimetypes.guess_type(name)[0] or "application/octet-stream")


@route("GET", r"/api/audits/(?P<aid>\w+)/bnetza/alt/(?P<iid>\d+)/bericht")
def get_bnetza_bericht(h, body, q, aid, iid):
    return bnetza.bericht(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/bnetza/(?P<did>\d+)/pruefen")
def post_bnetza_pruefen(h, body, q, aid, did):
    return bnetza.pruefen(aid, int(did), int(body.get("alt") or 0), bool(body.get("bewertungen")), bool(body.get("trotzdem")))


@route("POST", r"/api/audits/(?P<aid>\w+)/bnetza/(?P<did>\d+)/uebernehmen")
def post_bnetza_uebernehmen(h, body, q, aid, did):
    return bnetza.uebernehmen(aid, int(did), int(body.get("alt") or 0), bool(body.get("bewertungen")), bool(body.get("trotzdem")))


@route("GET", r"/api/audits/(?P<aid>\w+)/eigene")
def get_eigene(h, body, q, aid):
    return eigennotizen.uebersicht(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/eigene/notiz")
def put_eigene_notiz(h, body, q, aid):
    return eigennotizen.notiz_speichern(aid, str(body.get("session") or eigennotizen.ALLGEMEIN), body)


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/dateien")
def post_eigene_dateien(h, body, q, aid):
    return eigennotizen.dateien_ablegen(aid, str(body.get("art") or ""), body.get("dateien") or [], str(body.get("session") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/screenshot-aufnehmen")
def post_screenshot_aufnehmen(h, body, q, aid):
    return screenshots.aufnehmen(aid, str(body.get("session") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/standorte/auslesen")
def post_standorte_auslesen(h, body, q, aid):
    return screenshots.standorte_lesen(aid, str(body.get("daten") or ""), bool(body.get("aufnehmen")))


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/screenshots-benennen")
def post_screenshots_benennen(h, body, q, aid):
    """Mit id: diesen Screenshot jetzt benennen (auch wenn er schon einen Namen hat). Ohne: alle unbenannten im Hintergrund."""
    if body.get("id"):
        try:
            return eigennotizen.screenshot_benennen(aid, int(body["id"]))
        except ki.KiFehler as e:
            raise audits.Fehler(str(e))
    return {"gestartet": eigennotizen.benennen_im_hintergrund(aid)}


@route("GET", r"/api/audits/(?P<aid>\w+)/eigene/benennung")
def get_benennung(h, body, q, aid):
    audits.get_audit(aid)
    return eigennotizen.benennung_status(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/aktiv")
def post_aktiv(h, body, q, aid):
    return screenshots.aktiv_melden(aid, str(body.get("session") or ""))


@route("GET", r"/api/audits/(?P<aid>\w+)/eigene/datei/(?P<iid>\d+)")
def get_eigene_datei(h, body, q, aid, iid):
    p, name = eigennotizen.datei_pfad(aid, int(iid))
    return ("__datei__", p.read_bytes(), mimetypes.guess_type(name)[0] or "application/octet-stream")


@route("PUT", r"/api/audits/(?P<aid>\w+)/eigene/datei/(?P<iid>\d+)")
def put_eigene_datei(h, body, q, aid, iid):
    return eigennotizen.datei_aendern(aid, int(iid), body)


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/(?P<iid>\d+)/loeschen")
def post_eigene_loeschen(h, body, q, aid, iid):
    return eigennotizen.loeschen(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/transkripte/alle-auswerten")
def post_eigene_alle_auswerten(h, body, q, aid):
    """Alle Transkripte nacheinander auswerten (läuft als eine Hintergrundaufgabe)."""
    tr = [d for d in eigennotizen._items(aid, "eigendatei") if d.get("art") == "transkript"]
    ok, fs, sc, modus, hinw, fehler = 0, 0, 0, "", [], []
    for i, d in enumerate(tr, 1):
        fortschritt.praefix(f"Transkript {i} von {len(tr)}: " if len(tr) > 1 else "")
        try:
            r = eigennotizen.analysieren(aid, d["_id"])
            ok += 1; fs += r.get("vorschlaege", 0); sc += r.get("screenshots", 0) or 0; modus = r.get("modus", "")
            hinw += [x for x in r.get("hinweise") or [] if x.startswith("Session")]
        except Exception as e:
            fehler.append(f"{d.get('name')}: {e}")
    fortschritt.praefix("")
    return {"gesamt": len(tr), "ok": ok, "vorschlaege": fs, "screenshots": sc, "modus": modus, "hinweise": hinw, "fehler": fehler}


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/transkripte/(?P<iid>\d+)/analysieren")
def post_eigene_analysieren(h, body, q, aid, iid):
    return eigennotizen.analysieren(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/uebernahme/(?P<iid>\d+)/auswerten")
def post_eigene_uebernahme(h, body, q, aid, iid):
    return uebernahme.notizen_auswerten(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/planung/uebernehmen")
def post_plan_uebernehmen(h, body, q, aid):
    return uebernahme.plan_uebernehmen(aid, body.get("dateien") or [], bool(body.get("ersetzen")))


@route("POST", r"/api/audits/(?P<aid>\w+)/planung/vorschlag")
def post_plan_vorschlag(h, body, q, aid):
    from . import planvorschlag
    return planvorschlag.erstellen(aid, body.get("stufen") or {}, str(body.get("beginn") or "09:00"),
                                   body.get("soll") or {}, bool(body.get("ersetzen")))


# Auditplan Creator (Ben, 19.12.2026): Tageszeiten, Auditzeit je Standort/Standard (halbe Stunden), Restverteilung
@route("POST", r"/api/audits/(?P<aid>\w+)/planung/creator/basis")
def post_plan_creator_basis(h, body, q, aid):
    from . import plancreator
    return plancreator.basis(aid, body.get("spalten") or [])


@route("POST", r"/api/audits/(?P<aid>\w+)/planung/creator")
def post_plan_creator(h, body, q, aid):
    from . import plancreator
    try:
        fahrzeit = max(0, int(body.get("fahrzeit") if body.get("fahrzeit") is not None else plancreator.FAHRZEIT))
    except (TypeError, ValueError):
        fahrzeit = plancreator.FAHRZEIT
    return plancreator.erstellen(aid, body.get("tage") or [], body.get("standorte") or [], body.get("soll_s1"),
                                 fahrzeit, bool(body.get("ersetzen")), body.get("stufe1_themen"))


# Stufe 1 im Auditplan Creator (Ben, 20.12.2026): Pflichtpunkte ISO/IEC 17021-1, Ergänzungen aus dem Unternehmensprofil
@route("GET", r"/api/audits/(?P<aid>\w+)/planung/creator/stufe1")
def get_plan_creator_stufe1(h, body, q, aid):
    from . import stufe1
    audits.get_audit(aid)
    return stufe1.ansicht(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/planung/creator/stufe1")
def post_plan_creator_stufe1(h, body, q, aid):
    from . import stufe1
    return stufe1.vorschlagen(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/planung/zyklusplan")
def post_plan_zyklusplan(h, body, q, aid):
    from . import planvorschlag
    return planvorschlag.zyklus_ablegen(aid, body.get("dateien") or [])


@route("PUT", r"/api/audits/(?P<aid>\w+)/planung/zyklusplan")
def put_plan_zyklusplan(h, body, q, aid):
    from . import planvorschlag
    return planvorschlag.zyklus_spalte(aid, str(body.get("spalte") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/planung/dqs-export")
def post_plan_dqs_export(h, body, q, aid):
    from . import dqs_zeitplan
    return dqs_zeitplan.exportieren(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/teilnehmer/uebernehmen")
def post_teilnehmer_uebernehmen(h, body, q, aid):
    return uebernahme.teilnehmer_uebernehmen(aid, body.get("dateien") or [])


@route("PUT", r"/api/audits/(?P<aid>\w+)/eigene/vorschlaege/(?P<iid>\d+)")
def put_eigener_vorschlag(h, body, q, aid, iid):
    return eigennotizen.vorschlag_aendern(aid, int(iid), body)


# ------------------------------------------------------------------ Vorjahresfeststellungen

# ------------------------------------------------------------------ Veto-Prozess (Ben, 20.12.2026)
@route("GET", r"/api/audits/(?P<aid>\w+)/veto")
def get_veto(h, body, q, aid):
    return veto.uebersicht(aid)


@route("GET", r"/api/audits/(?P<aid>\w+)/veto/zaehler")
def get_veto_zaehler(h, body, q, aid):
    return veto.zaehler(aid)


@route("GET", r"/api/audits/(?P<aid>\w+)/veto/ziel/(?P<ziel>\w+)")
def get_veto_ziel(h, body, q, aid, ziel):
    return veto.fuer_ziel(aid, ziel)


@route("GET", r"/api/audits/(?P<aid>\w+)/veto/antwort")
def get_veto_antwort(h, body, q, aid):
    return {"text": veto.antwortliste(aid)}


@route("POST", r"/api/audits/(?P<aid>\w+)/veto/dateien")
def post_veto_dateien(h, body, q, aid):
    return veto.ablegen(aid, body.get("dateien") or [])


@route("GET", r"/api/veto/lehren")
def get_veto_lehren(h, body, q):
    from . import veto_lehren
    z = (q.get("ziel") or [""])[0]
    return veto_lehren.fuer_ziel(z) if z else veto_lehren.alle()


@route("POST", r"/api/veto/lehren")
def post_veto_lehre(h, body, q):
    from . import veto_lehren
    return veto_lehren.neu(body)


@route("PUT", r"/api/veto/lehren/(?P<lid>\w+)")
def put_veto_lehre(h, body, q, lid):
    from . import veto_lehren
    return veto_lehren.aendern(lid, body)


@route("DELETE", r"/api/veto/lehren/(?P<lid>\w+)")
def delete_veto_lehre(h, body, q, lid):
    from . import veto_lehren
    return veto_lehren.loeschen(lid)


@route("POST", r"/api/audits/(?P<aid>\w+)/veto/muendlich")
def post_veto_muendlich(h, body, q, aid):
    return veto.muendlich(aid, body.get("text") or "", body.get("pruefer") or "", body.get("datum") or "")


@route("GET", r"/api/audits/(?P<aid>\w+)/veto/dateien/(?P<iid>\d+)/datei")
def get_veto_datei(h, body, q, aid, iid):
    p, name = veto.datei_pfad(aid, int(iid))
    return ("__datei__", p.read_bytes(), mimetypes.guess_type(name)[0] or "application/octet-stream")


@route("DELETE", r"/api/audits/(?P<aid>\w+)/veto/dateien/(?P<iid>\d+)")
def delete_veto_datei(h, body, q, aid, iid):
    return veto.datei_loeschen(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/veto/dateien/(?P<iid>\d+)/auswerten")
def post_veto_auswerten(h, body, q, aid, iid):
    return veto.auswerten(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/veto/auswerten")
def post_veto_alle(h, body, q, aid):
    return veto.alle_auswerten(aid, nur_neue=not body.get("alle"))


@route("POST", r"/api/audits/(?P<aid>\w+)/veto/zuordnen")
def post_veto_zuordnen(h, body, q, aid):
    return veto.neu_zuordnen(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/veto/punkte")
def post_veto_punkt(h, body, q, aid):
    return veto.punkt_neu(aid, body)


@route("PUT", r"/api/audits/(?P<aid>\w+)/veto/punkte/(?P<pid>\d+)")
def put_veto_punkt(h, body, q, aid, pid):
    return veto.punkt_aendern(aid, int(pid), body)


@route("DELETE", r"/api/audits/(?P<aid>\w+)/veto/punkte/(?P<pid>\d+)")
def delete_veto_punkt(h, body, q, aid, pid):
    return veto.punkt_loeschen(aid, int(pid))


@route("GET", r"/api/audits/(?P<aid>\w+)/vorjahr")
def get_vorjahr(h, body, q, aid):
    return vorjahr.uebersicht(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/vorjahr/dateien")
def post_vorjahr_dateien(h, body, q, aid):
    return vorjahr.ablegen(aid, body.get("dateien") or [])


@route("DELETE", r"/api/audits/(?P<aid>\w+)/vorjahr/dateien/(?P<iid>\d+)")
def delete_vorjahr_datei(h, body, q, aid, iid):
    return vorjahr.datei_loeschen(aid, int(iid))


@route("PUT", r"/api/audits/(?P<aid>\w+)/vorjahr/dateien/(?P<iid>\d+)")
def put_vorjahr_datei(h, body, q, aid, iid):
    with audits.audit_lock(aid):
        return vorjahr.art_aendern(aid, int(iid), str(body.get("art") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/vorjahr/dateien/(?P<iid>\d+)/auswerten")
def post_vorjahr_auswerten(h, body, q, aid, iid):
    return vorjahr.auswerten(aid, int(iid))


@route("PUT", r"/api/audits/(?P<aid>\w+)/vorjahr/punkte/(?P<iid>\d+)")
def put_vorjahr_punkt(h, body, q, aid, iid):
    return vorjahr.punkt_aendern(aid, int(iid), body)


@route("POST", r"/api/audits/(?P<aid>\w+)/vorjahr/punkte/(?P<iid>\d+)/nc")
def post_vorjahr_nc(h, body, q, aid, iid):
    with audits.audit_lock(aid):
        return vorjahr.nc_uebernehmen(aid, int(iid), body.get("abschnitt3"))


@route("POST", r"/api/audits/(?P<aid>\w+)/vorjahr/punkte/(?P<iid>\d+)/oeffnen")
def post_vorjahr_oeffnen(h, body, q, aid, iid):
    return vorjahr.oeffnen(aid, int(iid))


@route("GET", r"/api/unterschrift")
def get_unterschrift(h, body, q):
    return vorjahr.unterschrift_status()


@route("POST", r"/api/unterschrift")
def post_unterschrift(h, body, q):
    return vorjahr.unterschrift_speichern(str(body.get("daten") or ""))


@route("DELETE", r"/api/unterschrift")
def delete_unterschrift(h, body, q):
    return vorjahr.unterschrift_loeschen()


# ------------------------------------------------------------------ Co-Auditoren-Notizen

@route("GET", r"/api/audits/(?P<aid>\w+)/co")
def get_co(h, body, q, aid):
    return coauditoren.uebersicht(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/co/dateien")
def post_co_dateien(h, body, q, aid):
    return coauditoren.ablegen(aid, str(body.get("auditor") or ""), body.get("dateien") or [], bool(body.get("verbunden")))


@route("DELETE", r"/api/audits/(?P<aid>\w+)/co/dateien/(?P<iid>\d+)")
def delete_co_datei(h, body, q, aid, iid):
    return coauditoren.datei_loeschen(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/co/dateien/(?P<iid>\d+)/auswerten")
def post_co_auswerten(h, body, q, aid, iid):
    return coauditoren.auswerten(aid, int(iid))


@route("PUT", r"/api/audits/(?P<aid>\w+)/co/notizen/(?P<iid>\d+)")
def put_co_notiz(h, body, q, aid, iid):
    return coauditoren.notiz_aendern(aid, int(iid), body)


@route("DELETE", r"/api/audits/(?P<aid>\w+)/co/notizen/(?P<iid>\d+)")
def delete_co_notiz(h, body, q, aid, iid):
    return coauditoren.notiz_loeschen(aid, int(iid))


@route("GET", r"/api/audits/(?P<aid>\w+)/co/vorschlaege")
def get_co_vorschlaege(h, body, q, aid):
    return coauditoren.vorschlaege(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/co/abgleich")
def post_co_abgleich(h, body, q, aid):
    return coauditoren.abgleich(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/co/vorschlaege/(?P<iid>\d+)")
def put_co_vorschlag(h, body, q, aid, iid):
    return coauditoren.vorschlag_aendern(aid, int(iid), body)


@route("POST", r"/api/audits/(?P<aid>\w+)/co/vorschlaege/(?P<iid>\d+)/uebernehmen")
def post_co_uebernehmen(h, body, q, aid, iid):
    return coauditoren.uebernehmen(h, aid, int(iid), post_item)


# ------------------------------------------------------------------ Logo für die TNC-Zertifikatsbestellung (Ben, 15.12.2026)

@route("GET", r"/api/audits/(?P<aid>\w+)/logo")
def get_logos(h, body, q, aid):
    return {"logos": logo.liste(aid)}


@route("POST", r"/api/audits/(?P<aid>\w+)/logo")
def post_logo(h, body, q, aid):
    return logo.ablegen(aid, body.get("dateien") or [])


@route("GET", r"/api/audits/(?P<aid>\w+)/logo/(?P<name>[^/]+)")
def get_logo(h, body, q, aid, name):
    from urllib.parse import unquote
    p = logo.pfad(aid, unquote(name))
    return ("__datei__", p.read_bytes(), mimetypes.guess_type(p.name)[0] or "application/octet-stream")


# ------------------------------------------------------------------ DQS: Managementsystem und seine Prozesse (Ben, 15.12.2026)

@route("GET", r"/api/audits/(?P<aid>\w+)/dqs-prozesse")
def get_dqs_prozesse(h, body, q, aid):
    return dqs_prozesse.aufbauen(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/dqs-prozesse")
def put_dqs_prozesse(h, body, q, aid):
    return dqs_prozesse.aendern(aid, body)


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs-prozesse/dateien")
def post_dqs_prozesse_dateien(h, body, q, aid):
    return dqs_prozesse.ablegen(aid, body.get("dateien") or [])


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs-prozesse/export")
def post_dqs_prozesse_export(h, body, q, aid):
    return dqs_prozesse.exportieren(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs-teilnehmerliste")
def post_dqs_teilnehmerliste(h, body, q, aid):
    from . import dqs_teilnehmer
    return dqs_teilnehmer.ausfuellen(aid, bool(body.get("ersetzen")), bool(body.get("nur_vorhanden")))


@route("GET", r"/api/audits/(?P<aid>\w+)/erzeugt")
def get_erzeugt(h, body, q, aid):
    from . import erzeugt
    return erzeugt.liste(aid)


@route("GET", r"/api/audits/(?P<aid>\w+)/erzeugt/(?P<key>\w+)/datei")
def get_erzeugt_datei(h, body, q, aid, key):
    from . import erzeugt
    daten, typ = erzeugt.datei(aid, key, (q.get("name") or [""])[0])
    return ("__datei__", daten, typ)


@route("GET", r"/api/audits/(?P<aid>\w+)/erzeugt/(?P<key>\w+)/excel")
def get_erzeugt_excel(h, body, q, aid, key):
    from . import erzeugt
    return erzeugt.excel_ansicht(aid, key, (q.get("name") or [""])[0])


@route("POST", r"/api/audits/(?P<aid>\w+)/erzeugt/(?P<key>\w+)/oeffnen")
def post_erzeugt_oeffnen(h, body, q, aid, key):
    from . import erzeugt
    return erzeugt.oeffnen(aid, key, str(body.get("name") or ""), bool(body.get("finder")))


@route("GET", r"/api/audits/(?P<aid>\w+)/dqs-teilnehmerliste")
def get_dqs_teilnehmerliste(h, body, q, aid):
    from . import dqs_teilnehmer
    return dqs_teilnehmer.ansicht(aid)


@route("GET", r"/api/audits/(?P<aid>\w+)/dqs-teilnehmerliste/pdf")
def get_dqs_teilnehmerliste_pdf(h, body, q, aid):
    from . import dqs_teilnehmer
    return ("__datei__", dqs_teilnehmer.pdf(aid), "application/pdf")


@route("PUT", r"/api/audits/(?P<aid>\w+)/dqs-teilnehmerliste/kopf")
def put_dqs_teilnehmerliste_kopf(h, body, q, aid):
    from . import dqs_teilnehmer
    return dqs_teilnehmer.kopf_setzen(aid, body.get("kopf") or {})


@route("PUT", r"/api/audits/(?P<aid>\w+)/dqs-teilnehmerliste/team")
def put_dqs_teilnehmerliste_team(h, body, q, aid):
    from . import dqs_teilnehmer
    return dqs_teilnehmer.team_haken(aid, str(body.get("name") or ""), str(body.get("feld") or ""), bool(body.get("wert")))


@route("POST", r"/api/audits/(?P<aid>\w+)/dqs-teilnehmerliste/oeffnen")
def post_dqs_teilnehmerliste_oeffnen(h, body, q, aid):
    from . import dqs_teilnehmer
    return dqs_teilnehmer.oeffnen(aid)


# ------------------------------------------------------------------ Audittrail (Ben, 15.12.2026)

@route("GET", r"/api/audits/(?P<aid>\w+)/audittrail")
def get_audittrail(h, body, q, aid):
    return audittrail.uebersicht(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/erstellen")
def post_audittrail_erstellen(h, body, q, aid):
    return audittrail.erstellen(aid, body.get("sessions") or None, bool(body.get("recherche", True)))


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/recherche")
def post_audittrail_recherche(h, body, q, aid):
    return audittrail.recherche(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/fragen")
def post_audittrail_frage(h, body, q, aid):
    return audittrail.frage_neu(aid, str(body.get("session") or ""), str(body.get("frage") or ""))


@route("PUT", r"/api/audits/(?P<aid>\w+)/audittrail/(?P<art>frage|befund)/(?P<iid>\d+)")
def put_audittrail_eintrag(h, body, q, aid, art, iid):
    return audittrail.aendern(aid, art, int(iid), body)


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/befund/(?P<iid>\d+)/screenshot")
def post_audittrail_screenshot(h, body, q, aid, iid):
    return audittrail.screenshot_zum_befund(aid, int(iid), body.get("dateien") or None)


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/befund/(?P<iid>\d+)/zv-verwerfen")
def post_audittrail_zv_verwerfen(h, body, q, aid, iid):
    return audittrail.zv_verwerfen(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/(?P<art>frage|befund)/(?P<iid>\d+)/feststellung")
def post_audittrail_feststellung(h, body, q, aid, art, iid):
    return audittrail.in_feststellung(h, aid, art, int(iid), body, post_item)


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/dokumente")
def post_audittrail_dokumente(h, body, q, aid):
    return audittrail.ablegen(aid, body.get("dateien") or [], str(body.get("phase") or ""))


# Ben (18.12.2026): Unterlagen vorheriger Audits (ganzer Ordner, je Auditjahr) → Erkenntnisse in den Audittrail
@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/vorherige/(?P<jahr>\d{4})/dateien")
def post_vorherige_dateien(h, body, q, aid, jahr):
    return vorheriges_audit.ablegen(aid, jahr, body.get("dateien") or [], str(body.get("ordner") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/vorherige/(?P<jahr>\d{4})/analysieren")
def post_vorherige_analysieren(h, body, q, aid, jahr):
    return vorheriges_audit.analysieren(aid, jahr)


@route("DELETE", r"/api/audits/(?P<aid>\w+)/audittrail/vorherige/(?P<jahr>\d{4})")
def delete_vorherige(h, body, q, aid, jahr):
    return vorheriges_audit.entfernen(aid, jahr)


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/alle-pruefen")
def post_audittrail_alle_pruefen(h, body, q, aid):
    return audittrail.alle_pruefen(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/alle-validieren")
def post_audittrail_alle_validieren(h, body, q, aid):
    return audittrail.alle_validieren(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/audittrail/dokumente/(?P<iid>\d+)/pruefen")
def post_audittrail_pruefen(h, body, q, aid, iid):
    return audittrail.pruefen(aid, int(iid))


@route("DELETE", r"/api/audits/(?P<aid>\w+)/audittrail/dokumente/(?P<iid>\d+)")
def delete_audittrail_dokument(h, body, q, aid, iid):
    return audittrail.dokument_loeschen(aid, int(iid))


@route("GET", r"/api/audits/(?P<aid>\w+)/audittrail/dokumente/(?P<iid>\d+)/text")
def get_audittrail_text(h, body, q, aid, iid):
    return {"stellen": [{k: v for k, v in s.items() if k != "bbox"} for s in audittrail.stellen(aid, int(iid))]}


@route("GET", r"/api/audits/(?P<aid>\w+)/audittrail/dokumente/(?P<iid>\d+)/datei")
def get_audittrail_datei(h, body, q, aid, iid):
    p, name = audittrail.datei_pfad(aid, int(iid))
    return ("__datei__", p.read_bytes(), mimetypes.guess_type(name)[0] or "application/octet-stream")


@route("GET", r"/api/audits/(?P<aid>\w+)/audittrail/dokumente/(?P<iid>\d+)/seite/(?P<seite>\d+)")
def get_audittrail_seite(h, body, q, aid, iid, seite):
    nr = (q.get("nr") or [""])[0]
    return ("__datei__", audittrail.seite_bild(aid, int(iid), int(seite), int(nr) if nr.isdigit() else None), "image/png")


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/vorschlaege/(?P<iid>\d+)/validieren")
def post_eigener_vorschlag_validieren(h, body, q, aid, iid):
    return eigennotizen.validieren(h, aid, int(iid), post_item)


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/transkriptteil-entfernen")
def post_eigene_transkriptteil_entfernen(h, body, q, aid):
    audits.get_audit(aid)
    return eigennotizen.transkript_teil_entfernen(aid, str(body.get("session") or ""), int(body.get("quelle") or 0))


@route("GET", r"/api/ki")
def get_ki(h, body, q):
    """KI-Status je Einsatzfall (Seite „Prompts“). Der API-Schlüssel wird nie zurückgegeben."""
    einst = config.load().get("listen", {}).get("einstufung", [])
    return ki.alle_status(ki.EINSATZFAELLE_FEST + [f"feststellung_{e}" for e in einst])


@route("PUT", r"/api/ki")
def put_ki(h, body, q):
    if "schluessel" in body:
        ki.schluessel_speichern(str(body.get("schluessel") or ""))
    if body.get("neu_pruefen"):
        ki._cli_cache.clear()
    return {"ok": True, "schluessel": ki.schluessel_vorhanden()}


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/konsolidieren")
def post_eigene_konsolidieren(h, body, q, aid):
    return eigennotizen.konsolidieren(aid, bool((body or {}).get("nur_feststellungen")))


@route("POST", r"/api/audits/(?P<aid>\w+)/eigene/konsolidieren/uebernehmen")
def post_eigene_konsolidieren_uebernehmen(h, body, q, aid):
    return eigennotizen.konsolidierung_uebernehmen(aid, body)


def _nk_dokument(aid, data):
    nk = data.get("nk_datei")
    if not nk:
        return None
    return db.conn().execute("SELECT * FROM documents WHERE audit_id=? AND rel_path=?", (aid, nk)).fetchone()


def _zf_anstossen(aid):
    """Auditzusammenfassung (nur TNC) nach Änderungen an Feststellungen nachziehen."""
    if (audits.get_audit(aid).get("zertstelle") or "TNC") != "DQS":
        zf_wachsen.anstossen(aid)


def _live(aid, kind, iid):
    """Feststellungen/Maßnahmen sofort in die Auditdokumente übertragen."""
    if kind == "audittag":   # DQS: CF33 je nach Remote-Zeit anlegen bzw. entfernen (Ben, 17.12.2026)
        from . import dqs
        try:
            r = dqs.remote_abgleich(aid)
        except audits.Fehler as e:
            r = {"hinweis": f"CF33: {e}"}
        if not r:
            return {}
        return {"auswirkung": {"modus": "angelegt", "dokumente": [], "neu": r.get("neu") or [],
                               "entfernt": r.get("entfernt") or [], "hinweise": [r["hinweis"]] if r.get("hinweis") else []},
                "dokumente_geaendert": True}
    if kind not in ("feststellung", "massnahme"):
        return {}
    a = audits.get_audit(aid)
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder:
        return {"auswirkung": {"modus": "entwurf", "dokumente": [], "neu": [], "hinweise": [
            "Das Audit ist noch nicht angelegt. Die Einträge werden übertragen, sobald der Auditordner angelegt ist."]}}
    neu, hinweise = [], []
    if kind == "feststellung" and iid and (a.get("zertstelle") or "TNC") != "DQS":
        nk = bericht.nk_anlegen(aid, iid, folder, audits.template_root())
        if nk and nk.get("fehler"):
            hinweise.append(nk["fehler"])
        elif nk:
            neu.append(nk["datei"])
            d = db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND rel_path=?", (aid, nk["datei"])).fetchone()
            audits.sync_document(aid, d["id"], initial=True)
    sync = audits.sync_all(aid)
    docs = [{"datei": d["datei"], "status": d.get("status"), "meldung": d.get("meldung"),
             "aenderungen": d.get("aenderungen", []), "hinweise": d.get("hinweise", [])}
            for d in sync["dokumente"] if d.get("aenderungen") or d.get("datei") in neu
            or (d.get("status") not in ("aktuell", None) and not d.get("unveraendert"))]
    return {"sync": sync, "auswirkung": {"modus": "angelegt", "dokumente": docs, "neu": neu, "hinweise": hinweise}}



# ------------------------------------------------------------------ HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "Auditmanager"

    def log_message(self, fmt, *args):  # ruhig
        pass

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, status, payload, ctype="application/json; charset=utf-8"):
        data = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def _handle(self, method):
        if not self._host_ok():
            return self._send(403, {"fehler": "Nur lokaler Zugriff erlaubt."})
        url = urlparse(self.path)
        if not url.path.startswith("/api/"):
            if method != "GET":
                return self._send(405, {"fehler": "Nicht erlaubt"})
            return self._static(url.path)
        if method != "GET" and self.headers.get("X-Auditmanager") != "1":
            return self._send(403, {"fehler": "Anfrage abgelehnt."})
        body = {}
        if method in ("POST", "PUT"):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_UPLOAD * 2:
                return self._send(413, {"fehler": "Anfrage zu groß."})
            raw = self.rfile.read(n) if n else b""
            try:
                body = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                return self._send(400, {"fehler": "Ungültige Anfrage."})
        q = parse_qs(url.query)
        for m, pat, fn in routes:
            if m != method:
                continue
            mt = pat.match(url.path)
            if mt:
                # Rückgängig (Ben, 16.12.2026): jede schreibende Anfrage ist ein Schritt
                gruppe = db.undo_start(f"{method} {url.path}") if method != "GET" and not url.path.endswith("/rueckgaengig") else None
                if method in ("POST", "PUT") and q.get("job"):
                    db.undo_setzen(None)
                    return self._send(200, _job_starten(fn, self, body, q, mt.groupdict(), gruppe))
                try:
                    res = fn(self, body, q, **mt.groupdict())
                    if isinstance(res, tuple) and res and res[0] == "__datei__":
                        return self._send(200, res[1], res[2])
                    return self._send(200, res)
                except audits.Fehler as e:
                    return self._send(e.status, {"fehler": str(e), "details": e.details})
                except audits.wordsync.AltesFormat as e:
                    return self._send(409, {"fehler": str(e), "details": {"umwandeln": True}})
                except Exception as e:
                    traceback.print_exc()
                    return self._send(500, {"fehler": f"Interner Fehler: {e}"})
                finally:
                    db.undo_setzen(None)
        return self._send(404, {"fehler": "Nicht gefunden."})

    def _static(self, path):
        if path in ("", "/"):
            path = "/index.html"
        p = (STATIC / path.lstrip("/")).resolve()
        if not str(p).startswith(str(STATIC.resolve())) or not p.is_file():
            return self._send(404, b"Nicht gefunden", "text/plain; charset=utf-8")
        ctype = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        if p.suffix == ".webmanifest":
            ctype = "application/manifest+json"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        return self._send(200, p.read_bytes(), ctype)

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")



# ------------------------------------------------------------------ Transferaudit (Ben, 14.12.2026)

@route("GET", r"/api/transfer")
def get_transfer_liste(h, body, q):
    return transfer.liste(q.get("archiv") == "1")


@route("POST", r"/api/transfer")
def post_transfer_neu(h, body, q):
    return transfer.anlegen()


@route("GET", r"/api/transfer/(?P<aid>\w+)")
def get_transfer(h, body, q, aid):
    return transfer.uebersicht(aid)


@route("PUT", r"/api/transfer/(?P<aid>\w+)")
def put_transfer(h, body, q, aid):
    return transfer.werte_speichern(aid, body.get("werte") or {})


@route("POST", r"/api/transfer/(?P<aid>\w+)/beauftragung")
def post_transfer_beauftragung(h, body, q, aid):
    d = (body.get("dateien") or [None])[0]
    if not d:
        raise audits.Fehler("Keine Datei.")
    return transfer.beauftragung(aid, d)


@route("POST", r"/api/transfer/(?P<aid>\w+)/dateien")
def post_transfer_dateien(h, body, q, aid):
    return transfer.dateien_ablegen(aid, body.get("dateien") or [])


@route("POST", r"/api/transfer/(?P<aid>\w+)/auslesen")
def post_transfer_auslesen(h, body, q, aid):
    return transfer.neu_auslesen(aid)


@route("POST", r"/api/transfer/(?P<aid>\w+)/konflikte/(?P<kid>\w+)")
def post_transfer_konflikt(h, body, q, aid, kid):
    return transfer.konflikt_entscheiden(aid, kid, str(body.get("aktion") or ""))


@route("PUT", r"/api/transfer/(?P<aid>\w+)/dateien/(?P<iid>\d+)")
def put_transfer_datei(h, body, q, aid, iid):
    return transfer.datei_aendern(aid, int(iid), str(body.get("kategorie") or ""))


@route("POST", r"/api/transfer/(?P<aid>\w+)/dateien/(?P<iid>\d+)/entfernen")
def post_transfer_datei_entfernen(h, body, q, aid, iid):
    return transfer.datei_entfernen(aid, int(iid))


@route("POST", r"/api/transfer/(?P<aid>\w+)/dateien/(?P<iid>\d+)/oeffnen")
def post_transfer_datei_oeffnen(h, body, q, aid, iid):
    return {"ergebnis": audits.open_path(transfer.datei_pfad(aid, int(iid)))}


@route("POST", r"/api/transfer/vorlage")
def post_transfer_vorlage(h, body, q):
    d = (body.get("dateien") or [None])[0]
    if not d:
        raise audits.Fehler("Keine Datei.")
    return transfer.vorlage_ablegen(d)


@route("GET", r"/api/transfer/(?P<aid>\w+)/vorschau")
def get_transfer_vorschau(h, body, q, aid):
    return transfer.vorschau(aid)


@route("POST", r"/api/transfer/(?P<aid>\w+)/begruendung")
def post_transfer_begruendung(h, body, q, aid):
    return transfer.begruendung_formulieren(aid, str(body.get("text") or ""))


@route("POST", r"/api/transfer/(?P<aid>\w+)/pdf")
def post_transfer_pdf(h, body, q, aid):
    return transfer.erzeugen(aid, str(body.get("modus") or ""))


@route("POST", r"/api/transfer/(?P<aid>\w+)/archiv")
def post_transfer_archiv(h, body, q, aid):
    transfer._transfer(aid)
    audits.set_archived(aid, bool(body.get("archiviert", True)))
    return {"ok": True}


# ------------------------------------------------------------------ Auditabrechnung (Ben, 14.12.2026)

@route("GET", r"/api/audits/(?P<aid>\w+)/abrechnung")
def get_abrechnung(h, body, q, aid):
    return abrechnung.uebersicht(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/belege")
def post_abrechnung_belege(h, body, q, aid):
    return abrechnung.ablegen(aid, body.get("dateien") or [], str(body.get("auditor") or ""), bool(body.get("co")))


@route("PUT", r"/api/audits/(?P<aid>\w+)/abrechnung/belege/(?P<iid>\d+)")
def put_abrechnung_beleg(h, body, q, aid, iid):
    return abrechnung.aendern(aid, int(iid), body)


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/belege/(?P<iid>\d+)/auslesen")
def post_abrechnung_auslesen(h, body, q, aid, iid):
    return abrechnung.neu_auslesen(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/belege/(?P<iid>\d+)/entfernen")
def post_abrechnung_entfernen(h, body, q, aid, iid):
    return abrechnung.entfernen(aid, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/(?P<art>belege|co)/(?P<iid>\d+)/oeffnen")
def post_abrechnung_oeffnen(h, body, q, aid, art, iid):
    return {"ergebnis": audits.open_path(abrechnung.datei(aid, int(iid), "beleg" if art == "belege" else "coabrechnung"))}


@route("GET", r"/api/audits/(?P<aid>\w+)/abrechnung/(?P<art>belege|co)/(?P<iid>\d+)/datei")
def get_abrechnung_datei(h, body, q, aid, art, iid):
    """Vorschau im Zuordnungsfenster (nur lesen)."""
    p = abrechnung.datei(aid, int(iid), "beleg" if art == "belege" else "coabrechnung")
    return ("__datei__", p.read_bytes(), mimetypes.guess_type(p.name)[0] or "application/octet-stream")


@route("PUT", r"/api/audits/(?P<aid>\w+)/abrechnung/bemerkung")
def put_abrechnung_bemerkung(h, body, q, aid):
    return abrechnung.bemerkung_speichern(aid, body.get("text"))


@route("POST", r"/api/abrechnung/reise-berechnen")
def post_reise_berechnen(h, body, q):
    return abrechnung.reise_berechnen(body.get("start"), body.get("ziel"), str(body.get("datum") or ""), str(body.get("uhrzeit") or ""),
                                      str(body.get("dienst") or ""), bool(body.get("neu")))


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/zusatz-nachholen")
def post_abrechnung_zusatz(h, body, q, aid):
    return abrechnung.zusatz_nachholen(aid)


# ------------------------------------------------------------------ Einstellungen → Ablageorte (Ben, 19.12.2026)

@route("GET", r"/api/ablageorte")
def get_ablageorte(h, body, q):
    return ablageorte.liste()


@route("PUT", r"/api/ablageorte/(?P<key>\w+)")
def put_ablageort(h, body, q, key):
    return ablageorte.setzen(key, str(body.get("wert") or ""))


@route("POST", r"/api/ablageorte/(?P<key>\w+)/waehlen")
def post_ablageort_waehlen(h, body, q, key):
    return ablageorte.waehlen(key)


@route("POST", r"/api/ablageorte/(?P<key>\w+)/finder")
def post_ablageort_finder(h, body, q, key):
    return ablageorte.im_finder(key)


@route("POST", r"/api/abrechnung/routendienst")
def post_routendienst(h, body, q):
    return abrechnung.routendienst_setzen(str(body.get("dienst") or ""))


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/reisen")
def post_abrechnung_reise(h, body, q, aid):
    return abrechnung.reise_speichern(aid, body)


@route("PUT", r"/api/audits/(?P<aid>\w+)/abrechnung/reisen/(?P<iid>\d+)")
def put_abrechnung_reise(h, body, q, aid, iid):
    return abrechnung.reise_speichern(aid, body, int(iid))


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/reisen/(?P<iid>\d+)/entfernen")
def post_abrechnung_reise_weg(h, body, q, aid, iid):
    return abrechnung.entfernen(aid, int(iid), "reise")


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/co")
def post_abrechnung_co(h, body, q, aid):
    return abrechnung.co_abrechnung_ablegen(aid, body.get("dateien") or [])


@route("PUT", r"/api/audits/(?P<aid>\w+)/abrechnung/co/(?P<iid>\d+)")
def put_abrechnung_co(h, body, q, aid, iid):
    return abrechnung.co_aendern(aid, int(iid), body)


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/co/(?P<iid>\d+)/entfernen")
def post_abrechnung_co_weg(h, body, q, aid, iid):
    return abrechnung.entfernen(aid, int(iid), "coabrechnung")


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/excel")
def post_abrechnung_excel(h, body, q, aid):
    return abrechnung.excel_erzeugen(aid)


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/vorlage")
def post_abrechnung_vorlage_audit(h, body, q, aid):
    d = (body.get("dateien") or [None])[0]
    if not d:
        raise audits.Fehler("Keine Datei.")
    return abrechnung.vorlage_ablegen_audit(aid, d)


@route("GET", r"/api/audits/(?P<aid>\w+)/abrechnung/ansicht")
def get_abrechnung_ansicht(h, body, q, aid):
    return abrechnung.excel_ansicht(aid)


@route("PUT", r"/api/audits/(?P<aid>\w+)/abrechnung/zelle")
def put_abrechnung_zelle(h, body, q, aid):
    return abrechnung.zelle_aendern(aid, str(body.get("ref") or ""), body.get("wert"), bool(body.get("zuruecksetzen")))


@route("POST", r"/api/audits/(?P<aid>\w+)/abrechnung/oeffnen")
def post_abrechnung_datei_oeffnen(h, body, q, aid):
    return abrechnung.datei_oeffnen(aid, str(body.get("was") or "ausgabe"), bool(body.get("finder")))


@route("PUT", r"/api/audits/(?P<aid>\w+)/abrechnung/ohne-kosten")
def put_abrechnung_ohne_kosten(h, body, q, aid):
    return abrechnung.ohne_kosten_setzen(aid, str(body.get("auditor") or ""), bool(body.get("aktiv")), str(body.get("kommentar") or ""))


@route("POST", r"/api/abrechnung/vorlage")
def post_abrechnung_vorlage(h, body, q):
    d = (body.get("dateien") or [None])[0]
    if not d:
        raise audits.Fehler("Keine Datei.")
    return abrechnung.vorlage_ablegen(d)


def main():
    ap = argparse.ArgumentParser(description="Auditmanager – lokaler Server")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--kein-browser", action="store_true", help="Browser nicht automatisch öffnen")
    args = ap.parse_args()
    db.init()
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        # Läuft schon: nur Browser öffnen
        print(f"Auditmanager läuft bereits auf http://127.0.0.1:{args.port}")
        if not args.kein_browser:
            webbrowser.open(f"http://127.0.0.1:{args.port}/")
        return
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Auditmanager läuft: {url}  (Datenordner: {config.data_dir()})")
    screenshots.beobachter_starten()
    unterschriften.hintergrund_starten()
    bild96.hintergrund_starten()   # vorhandene Screenshots einmalig auf 96 ppi
    finder_tags.hintergrund_starten()   # Finder-Tag der Zert.-Stelle auf alle Auditordner (Ben, 19.12.2026)
    try:
        uebernahme.auditplan_quellen_bereinigen()   # einmalig: Auditpläne nicht mehr als Stammdatenquelle
    except Exception as e:  # Start nicht blockieren
        print(f"Bereinigung der Auditplan-Quellen fehlgeschlagen: {e}")
    try:
        n = dokimport.luecken_nachziehen_alle()   # einmalig (Ben, 17.12.2026): Import-Lücken in vorhandenen Audits schließen
        if n:
            print(f"Import-Lücken nachgezogen in {len(n)} Audit(s).")
    except Exception as e:  # Start nicht blockieren
        print(f"Nachziehen der Import-Lücken fehlgeschlagen: {e}")
    if not args.kein_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
