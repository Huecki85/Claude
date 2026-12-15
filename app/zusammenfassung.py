"""Arbeitsblatt „Auditzusammenfassung“ (Wunsch Ben, 14.12.2026).

1. Freitextstellen der Dokumente (z. B. im Auditbericht „Firmenprofil“ und „Zusammenfassung“) finden, anzeigen
   und bearbeiten. Erkennung allgemein: In formulargeschützten Word-Vorlagen sind Freitextbereiche eigene, nicht
   geschützte Abschnitte (w:sectPr/w:formProt = 0). Als Zusammenfassungsstelle gilt ein solcher Abschnitt, wenn
   direkt davor ausgeblendete Ausfüllhinweise stehen (wie „Firmenprofil mit folgenden Angaben …“) oder er den
   Platzhalter „<Beliebig bearbeitbarer Text>“ enthält. Freie Abschnitte unter Tabellen (zum Ergänzen von Zeilen)
   zählen nicht dazu.
2. KI-Entwurf je Stelle (Einsatzfälle zusammenfassung_firmenprofil / zusammenfassung_audit, Prompt + KI-Wahl auf
   der Seite „Prompts“). Seit 14.12.2026 (Ben) gehen Text und Entwurf automatisch ins Dokument; die Zusammenfassung
   wächst mit den Notizen (app/zf_wachsen.py, nie über Bens eigene Änderungen hinweg).
3. Übersicht offener Stellen in allen Dokumenten.
4. „Workflow-Doku erzeugen“: alle Dokumente außer den Freigabeprotokollen als PDF in den Ordner „<Jahr>_<Organisation>“.

Schreiben: nur nach Klick, Sperrcheck (Word offen), Sicherung, Abgleich gegen den gelesenen Stand (nichts still
überschreiben). Bereiche mit Tabellen oder Bildern werden nicht aus der App überschrieben.
"""
from __future__ import annotations

import copy
import hashlib
import re
import threading
import uuid
from pathlib import Path

from docx.oxml.ns import qn

from . import audits, config, db, wordsync

PLATZHALTER = re.compile(r"^\s*<\s*beliebig bearbeitbarer text\s*>\s*$", re.I)
FREIGABE = re.compile(r"freigabeprotokoll|A00F251", re.I)


class Fehler(audits.Fehler):
    pass


# ------------------------------------------------------------------ Freitextbereiche im Word-Dokument

def _text(el) -> str:
    if el.tag == qn("w:tbl"):
        return " | ".join(_text(p) for p in el.iter(qn("w:p")))
    return "".join(t.text or "" for t in el.iter(qn("w:t")))


def _versteckt(el) -> bool:
    runs = [r for r in el.iter(qn("w:r")) if r.find(qn("w:t")) is not None and (r.find(qn("w:t")).text or "").strip()]
    if not runs:
        return False
    for r in runs:
        rpr = r.find(qn("w:rPr"))
        v = rpr.find(qn("w:vanish")) if rpr is not None else None
        if v is None or v.get(qn("w:val")) in ("0", "false"):
            return False
    return True


def _sectpr(el):
    if el.tag == qn("w:sectPr"):
        return el
    if el.tag == qn("w:p"):
        ppr = el.find(qn("w:pPr"))
        return ppr.find(qn("w:sectPr")) if ppr is not None else None
    return None


def bereiche(doc) -> list[dict]:
    """Zusammenfassungsstellen eines python-docx-Dokuments: [{nr, titel, hinweis, text, start, ende, komplex}]."""
    kids = list(doc.element.body)
    out, start = [], 0
    for i, el in enumerate(kids):
        sp = _sectpr(el)
        if sp is None:
            continue
        fp = sp.find(qn("w:formProt"))
        if fp is not None and fp.get(qn("w:val")) in ("0", "false"):
            region = kids[start:i + 1]
            # Ausfüllhinweise (ausgeblendet) und Überschrift davor
            j, hinweise, titel = start - 1, [], ""
            while j >= 0:
                t = _text(kids[j]).strip()
                if not t:
                    j -= 1
                    continue
                if kids[j].tag == qn("w:p") and _versteckt(kids[j]):
                    hinweise.insert(0, t)
                    j -= 1
                    continue
                if kids[j].tag == qn("w:tbl"):  # Überschrift als Tabellenzeile (wie in den Vorlagen)
                    zellen = [_text(p).strip() for p in kids[j].iter(qn("w:p")) if _text(p).strip()]
                    t = zellen[-1] if zellen else ""
                if len(t) <= 80:
                    titel = t.rstrip(":").strip()
                break
            texte = [_text(x) for x in region]
            platzhalter = any(PLATZHALTER.match(t) for t in texte)
            if hinweise or platzhalter:
                inhalt = "\n".join("" if PLATZHALTER.match(t) else t for t in texte).strip("\n")
                inhalt = re.sub(r"\n{3,}", "\n\n", inhalt).strip()
                komplex = any(x.tag == qn("w:tbl") for x in region) or any(True for _ in _iter_bilder(region))
                from . import zweisprachig
                out.append({"nr": len(out) + 1, "titel": titel or (hinweise[0][:60] if hinweise else "Freitext"),
                            "hinweis": "\n".join(hinweise), "text": zweisprachig.deutsch(inhalt), "roh": inhalt,
                            "start": start, "ende": i,
                            "komplex": komplex, "leer": not inhalt})
        start = i + 1
    return out


def _iter_bilder(region):
    for x in region:
        for _ in x.iter(qn("w:drawing")):
            yield True
        for _ in x.iter(qn("w:pict")):
            yield True


def _stand(text: str) -> str:
    return hashlib.sha1(text.strip().encode("utf-8")).hexdigest()[:16]


def _absatz_vorlage(region):
    """Absatz, dessen Format neue Absätze übernehmen: der Platzhalter, sonst der erste mit Text, sonst der erste."""
    ps = [x for x in region if x.tag == qn("w:p") and _sectpr(x) is None]
    for p in ps:
        if PLATZHALTER.match(_text(p)):
            return p
    for p in ps:
        if _text(p).strip():
            return p
    return ps[0] if ps else None


def schreiben_in(doc, nr: int, text: str) -> None:
    b = next((x for x in bereiche(doc) if x["nr"] == nr), None)
    if not b:
        raise Fehler("Die Textstelle wurde im Dokument nicht mehr gefunden.", 409)
    if b["komplex"]:
        raise Fehler("In dieser Textstelle stehen Tabellen oder Bilder – bitte direkt in Word bearbeiten.", 409)
    body = doc.element.body
    kids = list(body)
    region = kids[b["start"]:b["ende"] + 1]
    ende = region[-1]
    vorlage = _absatz_vorlage(region)
    run_vorlage = None
    if vorlage is not None:
        r = vorlage.find(qn("w:r"))
        run_vorlage = r.find(qn("w:rPr")) if r is not None else None
    for x in region[:-1]:
        body.remove(x)
    # Text im Endabsatz (mit Abschnittswechsel) entfernen, Absatz selbst bleibt
    for r in list(ende.findall(qn("w:r"))):
        ende.remove(r)
    for zeile in text.replace("\r\n", "\n").split("\n"):
        if vorlage is not None:
            p = copy.deepcopy(vorlage)
            for k in list(p):
                if k.tag != qn("w:pPr"):
                    p.remove(k)
        else:
            from docx.oxml import OxmlElement
            p = OxmlElement("w:p")
        if zeile:
            from docx.oxml import OxmlElement
            r = OxmlElement("w:r")
            if run_vorlage is not None:
                rpr = copy.deepcopy(run_vorlage)
                for v in rpr.findall(qn("w:vanish")):
                    rpr.remove(v)
                r.append(rpr)
            t = OxmlElement("w:t")
            t.text = zeile
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            r.append(t)
            p.append(r)
        ende.addprevious(p)


# ------------------------------------------------------------------ Stellen im Audit

def _art(titel: str, hinweis: str) -> str:
    t = (titel + " " + hinweis).lower()
    if "profil" in t:
        return "firmenprofil"
    return "audit"


def _dokumente(audit_id: str) -> tuple[dict, Path, list[dict]]:
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder:
        raise Fehler("Bitte zuerst den Auditordner anlegen.")
    docs = [d for d in audits.list_documents(audit_id)
            if d.get("bearbeitbar") and not d.get("altes_format") and (folder / d["rel_path"]).exists()]
    return a, folder, docs


# ------------------------------------------------------------------ Entwürfe (Ben, 14.12.2026: nichts darf verloren gehen)

def _entwurf_schluessel(doc_id: int, nr: int) -> str:
    return f"{doc_id}/{nr}"


def entwuerfe(audit_id: str) -> dict:
    rows = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind='zf_entwurf'", (audit_id,)).fetchall()
    out = {}
    for r in rows:
        d = db.pj(r["data"], {})
        out[d.get("schluessel")] = {**d, "_id": r["id"]}
    return out


def entwurf_speichern(audit_id: str, doc_id: int, nr: int, text: str, quelle: str = "eingabe") -> dict:
    """Text sofort in der App-Datenbank sichern – unabhängig davon, ob das Schreiben ins Dokument gelingt."""
    audits.get_audit(audit_id)
    k = _entwurf_schluessel(doc_id, nr)
    vorh = entwuerfe(audit_id).get(k)
    d = {"schluessel": k, "dok": doc_id, "nr": nr, "text": text, "quelle": quelle, "zeit": db.now()}
    with db.tx() as con:
        if vorh:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), vorh["_id"], audit_id))
        else:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, "zf_entwurf", db.j(d), 0, db.now(), db.now()))
    return {"ok": True, "zeit": d["zeit"]}


def stellen(audit_id: str) -> list[dict]:
    a, folder, docs = _dokumente(audit_id)
    out = []
    for d in docs:
        p = folder / d["rel_path"]
        try:
            doc = wordsync._oeffnen(p)
        except Exception:
            continue
        for b in bereiche(doc):
            out.append({"dok": d["id"], "datei": d["rel_path"], "nr": b["nr"], "titel": b["titel"], "hinweis": b["hinweis"],
                        "text": b["text"], "leer": b["leer"], "komplex": b["komplex"], "stand": _stand(b["text"]),
                        "art": _art(b["titel"], b["hinweis"]), "zweck": f"zusammenfassung_{_art(b['titel'], b['hinweis'])}"})
    # gesicherter Entwurf, der (noch) nicht im Dokument steht: wieder anzeigen
    ew = entwuerfe(audit_id)
    for x in out:
        e = ew.get(_entwurf_schluessel(x["dok"], x["nr"]))
        if e and str(e.get("text") or "").strip() and str(e["text"]).strip() != x["text"].strip():
            if _alter_entwurf_vor_bausteinen(audit_id, x):
                continue   # Entwurf aus der Zeit vor den Textbausteinen: wird durch die neue Fassung ersetzt
            x["entwurf"], x["entwurf_zeit"], x["entwurf_quelle"] = e["text"], e.get("zeit", ""), e.get("quelle", "")
    return out


def _alter_entwurf_vor_bausteinen(audit_id: str, x: dict) -> bool:
    from . import zf_wachsen
    try:
        return zf_wachsen.mit_bausteinen(x) and zf_wachsen.zustand(audit_id, x["dok"], x["nr"]).get("modus") != zf_wachsen.MODUS
    except Exception:
        return False


def speichern(audit_id: str, doc_id: int, nr: int, text: str, stand: str, sicherung: bool = True) -> dict:
    """sicherung=False: automatisches Weiterspeichern derselben Bearbeitung (die erste Speicherung hat schon gesichert)."""
    with audits.audit_lock(audit_id):
        a, folder, docs = _dokumente(audit_id)
        d = next((x for x in docs if x["id"] == doc_id), None)
        if not d:
            raise Fehler("Dokument nicht gefunden.", 404)
        p = folder / d["rel_path"]
        if wordsync.lock_file(p):
            raise Fehler("Das Dokument ist in Word geöffnet. Bitte dort speichern und schließen, dann erneut versuchen.", 409)
        mtime = p.stat().st_mtime
        wd = wordsync.WordDoc(p)
        b = next((x for x in bereiche(wd.doc) if x["nr"] == nr), None)
        if not b:
            raise Fehler("Die Textstelle wurde im Dokument nicht mehr gefunden.", 409)
        if stand and _stand(b["text"]) != stand:  # in Word geändert, seit die Seite geladen wurde
            raise Fehler("Der Text wurde inzwischen im Dokument geändert. Bitte die Seite neu laden – "
                         "dein Text bleibt im Eingabefeld stehen.", 409, {"aktuell": b["text"], "stand": _stand(b["text"])})
        from . import zweisprachig
        ziel = zweisprachig.text(audit_id, a["stammdaten"], text.strip(), d["rel_path"])  # ggf. Deutsch + Englisch
        if text.strip() == b["text"].strip() and ziel.strip() == b["roh"].strip():
            return {"ok": True, "unveraendert": True, "stand": _stand(b["text"])}
        schreiben_in(wd.doc, nr, ziel.strip())
        bk = wordsync.backup_file(p, folder / audits.MANAGED_DIR / "sicherungen", d["rel_path"]) if sicherung else None
        wd.save(expected_mtime=mtime)
        # Entwurf = Dokumentstand: sonst würde ein älterer Entwurf beim nächsten Öffnen den neuen Text überschreiben
        # (Ben, 14.12.2026: neue Fassung aus den Textbausteinen wurde durch den alten Entwurf ersetzt)
        entwurf_speichern(audit_id, doc_id, nr, text.strip(), "dokument")
        with db.tx() as con:
            db.log(con, audit_id, "Auditzusammenfassung gespeichert",
                   f"{d['rel_path']} – {b['titel']}" + (f" (Sicherung: {bk.relative_to(folder).as_posix()})" if bk else ""))
        if d.get("managed"):
            try:
                audits.sync_document(audit_id, doc_id, force=True)
            except Exception:
                pass
        if zweisprachig.offen(audit_id):
            zweisprachig.anstossen(audit_id, a["stammdaten"])
        return {"ok": True, "stand": _stand(text.strip()), "sicherung": bk.relative_to(folder).as_posix() if bk else ""}


# ------------------------------------------------------------------ KI-Entwurf

def _kontext(audit_id: str, a: dict, mit_transkripten: bool = False) -> str:
    from . import bericht, eigennotizen, planung
    sd = a["stammdaten"]
    teile = []
    felder = ["Organisation", "Konzern", "Strasse", "PLZ", "Ort", "Mitarbeiter", "Schichtbetrieb", "Besonderheiten"]
    for i in range(1, 5):
        if str(sd.get(f"Standard{i}") or "").strip() not in ("", "---"):
            felder += [f"Standard{i}", f"Auditart{i}", f"Geltungsbereich{i}", f"EAC{i}", f"Ausschluss{i}", f"Gueltig{i}"]
    zeilen = [f"{k}: {sd.get(k)}" for k in felder if str(sd.get(k) or "").strip() not in ("", "---")]
    standorte = [s.get("name") or s.get("anschrift") for s in sd.get("Standorte") or [] if isinstance(s, dict)]
    if standorte:
        zeilen.append("Standorte: " + "; ".join(str(s) for s in standorte if s))
    teile.append("STAMMDATEN\n" + "\n".join(zeilen))
    fs = bericht._items(audit_id, "feststellung")
    if fs:
        teile.append("FESTSTELLUNGEN\n" + "\n".join(
            f"- [{x.get('einstufung', '')}] {x.get('bereich', '')} {x.get('kriterium', '')}: {x.get('sachverhalt') or x.get('rohtext') or ''}".strip()
            for x in fs))
    try:
        ses = {s["id"]: s for s in eigennotizen.sessions(audit_id, sd)}
    except Exception:
        ses = {}
    notizen = []
    for n in bericht._items(audit_id, "eigennotiz"):
        txt = [str(n.get("notiz") or "").strip()] + [str(t.get("text") or "").strip() for t in n.get("aus_transkripten") or [] if isinstance(t, dict) and not t.get("in_notiz")]
        txt = " ".join(t for t in txt if t)
        if txt:
            s = ses.get(n.get("session")) or {}
            notizen.append(f"- {s.get('label') or s.get('thema') or n.get('session')}: {txt}")
    if notizen:
        teile.append("AUDITNOTIZEN JE SESSION\n" + "\n".join(notizen))
    if mit_transkripten:   # Transkripte als Hintergrund (nie zitieren, keine Zeitstempel – siehe NEUTRAL in ki.py)
        tr = [f"[{d.get('name')}]\n{str(d.get('text') or '').strip()}" for d in bericht._items(audit_id, "eigendatei")
              if d.get("art") == "transkript" and str(d.get("text") or "").strip()]
        if tr:
            teile.append("TRANSKRIPTE (nur als Hintergrund; nichts wörtlich übernehmen, keine Zeitangaben, nicht erwähnen, "
                         "dass es Transkripte gibt)\n" + "\n\n".join(tr)[:30000])
    else:
        themen = []
        for t in planung.tage(audit_id):
            themen += [str(z.get("prozess") or "").strip() for z in t.get("zeilen") or [] if str(z.get("prozess") or "").strip()]
        if themen:
            teile.append("AUDITIERTE THEMEN (Auditplan)\n" + ", ".join(dict.fromkeys(themen)))
    return "\n\n".join(teile)[:60000]


def ki_entwurf(audit_id: str, doc_id: int, nr: int, eigener_text: str = "") -> dict:
    from . import ki
    st = next((x for x in stellen(audit_id) if x["dok"] == doc_id and x["nr"] == nr), None)
    if not st:
        raise Fehler("Textstelle nicht gefunden.", 404)
    zweck = st["zweck"]
    status = ki.status(zweck)
    if not status.get("bereit"):
        raise Fehler(f"Keine KI bereit: {status.get('text')} (KI für diesen Einsatzfall auf der Seite „Prompts“ wählen.)")
    a = audits.get_audit(audit_id)
    aufgabe = ki.prompt(zweck) or ("Schreibe den Text für diese Stelle des Auditberichts.")
    prompt = (f"{aufgabe}\n\nSTELLE IM DOKUMENT: {st['titel']} ({Path(st['datei']).name})\n"
              + (f"AUSFÜLLHINWEISE DER VORLAGE:\n{st['hinweis']}\n" if st["hinweis"] else "")
              + (f"\nMEINE STICHPUNKTE / BISHERIGER TEXT (Vorrang, nichts davon weglassen):\n{eigener_text.strip()}\n" if eigener_text.strip() else "")
              + f"\nMATERIAL AUS DEM AUDIT:\n{_kontext(audit_id, a)}\n\n"
              "Schreibe nur den fertigen Text für diese Stelle (Absätze durch Leerzeilen, keine Überschrift, kein Markdown). "
              'Erfinde nichts; was im Material fehlt, lässt du weg. JSON-Format: {"text": "..."}')
    from . import zf_wachsen
    try:
        if st["hinweis"] or zf_wachsen.mit_bausteinen(st):   # Absatz je Punkt bzw. je Textbaustein (Dashboard)
            erg = zf_wachsen.schreiben_lassen(audit_id, st, eigener_text)
            text, abschnitte = erg["text"], erg["abschnitte"]
        else:
            r = ki.frage(ki.system(), prompt, zweck, ki.SCHEMA_TEXT)
            text, abschnitte = str(r.get("text") or "").strip(), []
    except ki.KiFehler as e:
        raise Fehler(f"KI: {e}")
    if not text:
        raise Fehler("Die KI hat keinen Text geliefert.")
    entwurf_speichern(audit_id, doc_id, nr, text, "ki")
    if abschnitte:
        zf_wachsen.ki_ergebnis_merken(audit_id, doc_id, nr, text, abschnitte)   # sofort gesichert, auch wenn die Seite verlassen wird
    return {"text": text, "anbieter": status.get("anbieter"), "zweck": zweck}


# ------------------------------------------------------------------ Offene Stellen

def offene(audit_id: str) -> dict:
    from . import dokfelder
    _dokumente(audit_id)
    dokumente = []
    for f in dokfelder.fuellstaende(audit_id):
        if f["gefuellt"] >= f["gesamt"]:
            continue
        try:
            v = dokfelder.ansicht(audit_id, f["id"])
        except Exception:
            continue
        leer = [{"name": x["name"], "label": x.get("label") or x["name"], "abschnitt": x.get("abschnitt", "")}
                for x in v["felder"] if x.get("leer") and x.get("relevant")]
        if leer:
            dokumente.append({"id": f["id"], "datei": f["datei"], "gefuellt": f["gefuellt"], "gesamt": f["gesamt"], "leer": leer})
    pruefungen = db.conn().execute("SELECT COUNT(*) FROM pending WHERE audit_id=? AND resolved_at IS NULL", (audit_id,)).fetchone()[0]
    texte = [{"dok": s["dok"], "datei": s["datei"], "titel": s["titel"]} for s in stellen(audit_id) if s["leer"]]
    return {"dokumente": dokumente, "texte": texte, "pruefungen": pruefungen}


# ------------------------------------------------------------------ Workflow-Doku (PDFs)

_jobs: dict[str, dict] = {}


def ordnername(a: dict) -> str:
    sd = a["stammdaten"]
    return audits.safe_name(f"{audits.audit_year(sd)}_{str(sd.get('Organisation') or 'Organisation').strip()}", 120)


def workflow_plan(audit_id: str) -> dict:
    a, folder, _ = _dokumente(audit_id)
    ziel = folder / ordnername(a)
    quellen = []
    for d in audits.list_documents(audit_id):
        p = folder / d["rel_path"]
        if p.suffix.lower() not in (".docx", ".doc", ".docm") or not p.exists() or p.name.startswith("~$"):
            continue
        if FREIGABE.search(p.name) or audits.ist_nk_vorlage(d["rel_path"]) and d.get("origin") != "nk-formular":
            continue
        if Path(d["rel_path"]).parts[0] == ziel.name:
            continue
        quellen.append({"id": d["id"], "datei": d["rel_path"], "pdf": p.with_suffix(".pdf").name})
    vorhanden = [q["pdf"] for q in quellen if (ziel / q["pdf"]).exists()]
    ausgelassen = [d["rel_path"] for d in audits.list_documents(audit_id) if FREIGABE.search(Path(d["rel_path"]).name)]
    # Ben, 14.12.2026: PDFs aus „unterschriebene Dokumente“ haben Vorrang (werden unverändert übernommen)
    from . import unterschriften
    for q in quellen:
        sig = unterschriften.vorhandene_pdf(folder, q["datei"], q["pdf"])
        q["unterschrieben"] = sig.name if sig is not None else ""
    return {"ordner": ziel.name, "dokumente": quellen, "vorhanden": vorhanden, "ausgelassen": ausgelassen,
            "uebernahme": sum(1 for q in quellen if q["unterschrieben"]), "unterschrieben_ordner": unterschriften.ORDNER}


def workflow_starten(audit_id: str, modus: str = "") -> dict:
    plan = workflow_plan(audit_id)
    if not plan["dokumente"]:
        raise Fehler("Keine Dokumente für die Workflow-Doku gefunden.")
    if plan["vorhanden"] and modus not in ("ueberschreiben", "beide"):
        return {"nachfragen": True, **plan}
    if any(j["audit"] == audit_id and not j["fertig"] for j in _jobs.values()):
        raise Fehler("Die Workflow-Doku wird gerade erzeugt.", 409)
    jid = uuid.uuid4().hex[:12]
    job = {"id": jid, "audit": audit_id, "fertig": False, "gesamt": len(plan["dokumente"]), "erledigt": 0,
           "aktuell": "", "ergebnisse": [], "fehler": [], "warnungen": [], "uebernommen": 0, "neu": 0, "ordner": plan["ordner"]}
    _jobs[jid] = job
    threading.Thread(target=_workflow_lauf, args=(job, plan, modus), daemon=True).start()
    return {"job": jid, **plan}


def _workflow_lauf(job: dict, plan: dict, modus: str) -> None:
    import shutil
    from . import pdfexport
    try:
        a = audits.get_audit(job["audit"])
        folder = audits.audit_folder(a)
        ziel_ordner = folder / plan["ordner"]
        ziel_ordner.mkdir(exist_ok=True)
        from . import unterschriften
        for q in plan["dokumente"]:
            job["aktuell"] = q["datei"]
            src = folder / q["datei"]
            ziel = ziel_ordner / q["pdf"]
            # Prüfung je Dokument am tatsächlichen Bestand in „unterschriebene Dokumente“ (unabhängig von der Auswahl dort)
            try:
                vorhanden = unterschriften.vorhandene_pdf(folder, q["datei"], q["pdf"])
            except OSError as e:
                job["fehler"].append({"datei": q["datei"], "fehler": f"Ordner „{unterschriften.ORDNER}“ nicht lesbar: {e} – "
                                      "keine neue PDF erzeugt, um eine unterschriebene Fassung nicht zu ersetzen."})
                job["erledigt"] += 1
                continue
            if vorhanden is not None:   # Fall A/C: vorhandene PDF unverändert übernehmen, nie neu erzeugen
                try:
                    if src.exists() and src.stat().st_mtime > vorhanden.stat().st_mtime + unterschriften.TOLERANZ:
                        job["warnungen"].append({"datei": q["datei"], "pdf": vorhanden.name,
                                                 "text": "Original wurde nach der vorhandenen PDF geändert – vorhandene PDF verwendet."})
                    if ziel.exists() and modus == "beide":
                        ziel = pdfexport._frei(ziel)
                    elif ziel.exists():
                        wordsync.backup_file(ziel, folder / audits.MANAGED_DIR / "sicherungen", ziel.relative_to(folder).as_posix())
                    h = unterschriften.uebernehmen(vorhanden, ziel)
                    job["ergebnisse"].append({"datei": q["datei"], "pdf": ziel.name, "mit": "übernommen", "quelle": vorhanden.name, "sha256": h})
                    job["uebernommen"] += 1
                except Exception as e:
                    job["fehler"].append({"datei": q["datei"], "fehler": f"Vorhandene PDF „{vorhanden.name}“ konnte nicht übernommen werden ({e}) "
                                          "– es wurde KEINE neue PDF erzeugt."})
                job["erledigt"] += 1
                continue
            try:
                if ziel.exists() and modus == "beide":
                    ziel = pdfexport._frei(ziel)
                tmp, weg = pdfexport._konvertieren(src, f"{uuid.uuid4().hex}.pdf", "format PDF", "pdf")
                try:
                    if ziel.exists():  # überschreiben: alte PDF sichern
                        wordsync.backup_file(ziel, folder / audits.MANAGED_DIR / "sicherungen", ziel.relative_to(folder).as_posix())
                    shutil.move(str(tmp), str(ziel))
                finally:
                    if tmp.exists():
                        tmp.unlink()
                job["ergebnisse"].append({"datei": q["datei"], "pdf": ziel.name, "mit": weg})
                job["neu"] += 1
            except Exception as e:
                job["fehler"].append({"datei": q["datei"], "fehler": str(e)})
            job["erledigt"] += 1
        with db.tx() as con:
            db.log(con, job["audit"], "Workflow-Doku erzeugt",
                   f"{plan['ordner']}: {job['uebernommen']} übernommen, {job['neu']} neu erzeugt, {len(job['fehler'])} Fehler")
        if job["uebernommen"] + job["neu"]:   # Ben (15.12.): Workflow-Doku erzeugt → Status „Abgeschlossen“
            audits.workflow_abgeschlossen(job["audit"])
            job["status_abgeschlossen"] = True
    except Exception as e:
        job["fehler"].append({"datei": "", "fehler": str(e)})
    finally:
        job["aktuell"] = ""
        job["fertig"] = True


def workflow_status(audit_id: str, jid: str) -> dict:
    j = _jobs.get(jid)
    if not j or j["audit"] != audit_id:
        raise Fehler("Auftrag nicht gefunden.", 404)
    return {k: v for k, v in j.items() if k != "audit"}
