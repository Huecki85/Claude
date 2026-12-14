"""Auditzusammenfassung, die während des Audits „wächst“ (Ben, 14.12.2026).

- Punkte: aus den Ausfüllhinweisen der Vorlage (z. B. „Hervorzuhebende Aspekte …“, „Risikobasierter Ansatz …“).
  Punkte, die nur für nicht auditierte Standards gelten (ISO 14001, SCC/SCP …), entfallen automatisch; Ben kann
  einzelne Punkte auf n.A. setzen.
- Die KI schreibt je Punkt einen Absatz (Grundlage: Notizen je Session, Transkript-Auswertungen, Transkripte,
  Feststellungen, Stammdaten). Das Dashboard zeigt, ob zu jedem Punkt etwas im Text steht.
- Ändern sich Notizen/Feststellungen, wird die Zusammenfassung nach kurzer Ruhezeit im Hintergrund neu erzeugt.
  Ins Dokument geht sie automatisch nur, solange Ben den Text nicht selbst geändert hat – sonst als Vorschlag
  zum Übernehmen (nichts still überschreiben).
"""
from __future__ import annotations

import difflib
import hashlib
import re
import threading

from . import audits, db

RUHEZEIT = 90          # Sekunden nach der letzten Änderung, bevor neu erzeugt wird
_timer: dict = {}
_laeuft: set = set()
_lock = threading.Lock()

# Hinweiszeilen, die nur für bestimmte Standards gelten (Kürzel wie in den Stammdaten)
_NUR = [
    (re.compile(r"umwelt|bindende[rn]? verpflichtung|lebensweg|14001", re.I), ("14001",)),
    (re.compile(r"\bSCC\b|\bSCP\b|unfall|baustelle|arbeitsschutz|45001|ohsas", re.I), ("SCC", "SCP", "45001")),
    (re.compile(r"energie|50001", re.I), ("50001",)),
]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def punkte(hinweis: str, standards: list[str]) -> list[dict]:
    """Ausfüllhinweise -> [{nr, punkt, gilt, grund}] (gilt=False: Standard nicht auditiert)."""
    out, gruppe = [], None
    zeilen = [_norm(z) for z in str(hinweis or "").split("\n") if _norm(z)]
    std = " ".join(standards).upper()
    for i, z in enumerate(zeilen):
        zl = z.lower()
        if i == 0 and (z.endswith(":") or "hinterlegte text" in zl):
            continue                      # Einleitung („Zusammenfassung:“, „Firmenprofil mit folgenden Angaben …“)
        if re.fullmatch(r"u\.?\s?a\.?|usw\.?|etc\.?|…", zl):
            continue
        if re.match(r"^für\s", zl):       # Gruppenkopf, z. B. „Für SCC/SCP-Verfahren“
            gruppe = z
            continue
        if zl.startswith("bei bedarf"):
            gruppe = None
        text = re.sub(r"^ISO\s*\d+(\s*/\s*ISO\s*\d+)*\s*[-–]\s*", "", z).strip()   # „ISO 9001/ISO 14001 - Aussage …“
        nur = None
        for muster, kuerzel in _NUR:
            if muster.search(text) or (gruppe and muster.search(gruppe)):
                nur = kuerzel
                break
        gilt = nur is None or any(k.upper() in std for k in nur)
        out.append({"nr": len(out) + 1, "punkt": text, "gilt": gilt, "optional": zl.startswith("bei bedarf"),
                    "grund": "" if gilt else f"nur bei {'/'.join(nur)}"})
    return out


# ------------------------------------------------------------------ Zustand je Stelle (items kind zf_wachsen)

def _schluessel(dok: int, nr: int) -> str:
    return f"{dok}/{nr}"


def zustand(audit_id: str, dok: int, nr: int) -> dict:
    k = _schluessel(dok, nr)
    for r in db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind='zf_wachsen'", (audit_id,)).fetchall():
        d = db.pj(r["data"], {})
        if d.get("schluessel") == k:
            return {**d, "_id": r["id"]}
    return {"schluessel": k, "dok": dok, "nr": nr}


def _zustand_speichern(audit_id: str, z: dict) -> None:
    d = {k: v for k, v in z.items() if not k.startswith("_")}
    with db.tx() as con:
        if z.get("_id"):
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), z["_id"], audit_id))
        else:
            cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                              (audit_id, "zf_wachsen", db.j(d), 0, db.now(), db.now()))
            z["_id"] = cur.lastrowid


def na_setzen(audit_id: str, dok: int, nr: int, punkt: int, na: bool) -> dict:
    audits.get_audit(audit_id)
    z = zustand(audit_id, dok, nr)
    s = set(z.get("na") or [])
    (s.add if na else s.discard)(int(punkt))
    z["na"] = sorted(s)
    _zustand_speichern(audit_id, z)
    return {"ok": True}


# ------------------------------------------------------------------ Abdeckung (Dashboard)

def _absaetze(text: str) -> list[str]:
    return [_norm(a) for a in re.split(r"\n\s*\n|\n", str(text or "")) if _norm(a)]


def _worte(s: str) -> set:
    return {w for w in re.findall(r"[a-zäöüß]{5,}", s.lower())} - {"sowie", "werden", "wurde", "wurden", "durch", "einer", "eines"}


def abdeckung(st: dict, z: dict, standards: list[str]) -> list[dict]:
    """Je Punkt: ok (Absatz der KI noch im Text), erkannt (Stichworte im Text), fehlt, na, entfaellt."""
    pkt = punkte(st.get("hinweis") or "", standards)
    text = st.get("text") or ""
    abs_ = _absaetze(text)
    ki = {int(a.get("nr") or 0): _norm(a.get("text")) for a in z.get("abschnitte") or [] if isinstance(a, dict)}
    na = set(z.get("na") or [])
    out = []
    for p in pkt:
        if not p["gilt"]:
            status = "entfaellt"
        elif p["nr"] in na:
            status = "na"
        elif ki.get(p["nr"]) and any(difflib.SequenceMatcher(None, ki[p["nr"]], a).ratio() >= 0.5 or ki[p["nr"]] in a for a in abs_):
            status = "ok"
        else:
            w = _worte(p["punkt"])
            status = "erkannt" if w and any(len(w & _worte(a)) >= max(1, min(2, len(w) // 2)) for a in abs_) else "fehlt"
            if status == "fehlt" and p["optional"]:
                status = "optional"
        out.append({**p, "status": status})
    return out


# ------------------------------------------------------------------ KI: Absatz je Punkt

def schreiben_lassen(audit_id: str, st: dict, eigener_text: str = "") -> dict:
    """KI-Text mit einem Absatz je zutreffendem Punkt. -> {text, abschnitte}"""
    from . import ki, planung, zusammenfassung as zf
    a = audits.get_audit(audit_id)
    stds = planung.standards(a["stammdaten"])
    z = zustand(audit_id, st["dok"], st["nr"])
    na = set(z.get("na") or [])
    pkt = [p for p in punkte(st.get("hinweis") or "", stds) if p["gilt"] and p["nr"] not in na]
    zweck = st["zweck"]
    aufgabe = ki.prompt(zweck) or "Schreibe den Text für diese Stelle des Auditberichts."
    liste = "\n".join(f"{p['nr']}. {p['punkt']}" + (" (nur wenn das Material etwas dazu hergibt)" if p["optional"] else "") for p in pkt)
    prompt = (f"{aufgabe}\n\nSTELLE IM DOKUMENT: {st['titel']}\nAUDITIERTE STANDARDS: {', '.join(stds)}\n"
              + (f"\nPUNKTE (zu jedem Punkt ein eigener Absatz, in dieser Reihenfolge; ohne Überschrift, ohne Nummer, der Absatz "
                 f"beginnt direkt mit dem Inhalt):\n{liste}\n" if pkt else "")
              + (f"\nBISHERIGER TEXT (Vorrang: Inhalte und Formulierungen beibehalten, nur ergänzen und aktualisieren):\n{eigener_text.strip()}\n"
                 if eigener_text.strip() else "")
              + f"\nMATERIAL AUS DEM AUDIT:\n{zf._kontext(audit_id, a, mit_transkripten=True)}\n\n"
              "Erfinde nichts. Gibt das Material zu einem Punkt (noch) nichts her, schreibe einen kurzen sachlichen Satz zum "
              "Stand (z. B. dass der Punkt im Audit betrachtet wurde und keine Auffälligkeiten bestanden) nur, wenn das Material "
              "das trägt; sonst lass den Absatz leer. "
              'JSON-Format: {"abschnitte": [{"nr": 1, "text": "..."}], "text": "nur falls keine Punkte vorgegeben"}')
    r = ki.frage(ki.system(), prompt, zweck, SCHEMA if pkt else ki.SCHEMA_TEXT)
    abschnitte = [{"nr": int(x.get("nr") or 0), "text": ki.ohne_transkript(str(x.get("text") or "").strip())}
                  for x in (r.get("abschnitte") or []) if isinstance(x, dict)]
    gueltig = {p["nr"] for p in pkt}
    abschnitte = sorted((x for x in abschnitte if x["nr"] in gueltig and x["text"]), key=lambda x: x["nr"])
    text = "\n\n".join(x["text"] for x in abschnitte) if abschnitte else ki.ohne_transkript(str(r.get("text") or "").strip())
    if not text:
        raise zf.Fehler("Die KI hat keinen Text geliefert.")
    return {"text": text, "abschnitte": abschnitte}


SCHEMA = {"type": "object", "additionalProperties": False, "required": ["abschnitte"],
          "properties": {"abschnitte": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["nr", "text"],
              "properties": {"nr": {"type": "integer"}, "text": {"type": "string"}}}}}}


# ------------------------------------------------------------------ Wachsen: automatisch nach Änderungen

def material_hash(audit_id: str, st: dict) -> str:
    from . import ki, zusammenfassung as zf
    a = audits.get_audit(audit_id)
    z = zustand(audit_id, st["dok"], st["nr"])
    roh = zf._kontext(audit_id, a, mit_transkripten=True) + "|" + st.get("hinweis", "") + "|" + ki.prompt(st["zweck"]) \
        + "|" + ",".join(map(str, z.get("na") or []))
    return hashlib.sha1(roh.encode("utf-8")).hexdigest()[:16]


def _wachsende_stellen(audit_id: str) -> list[dict]:
    from . import zusammenfassung as zf
    try:
        return [s for s in zf.stellen(audit_id) if s["art"] == "audit" and not s["komplex"]]
    except Exception:
        return []


def aktualisieren(audit_id: str, nur_wenn_geaendert: bool = True) -> list[dict]:
    """Zusammenfassung(en) neu erzeugen, wenn sich das Material geändert hat."""
    from . import ki, zusammenfassung as zf
    erg = []
    for st in _wachsende_stellen(audit_id):
        if ki.wahl(st["zweck"]) == "aus":
            continue
        z = zustand(audit_id, st["dok"], st["nr"])
        h = material_hash(audit_id, st)
        if nur_wenn_geaendert and z.get("material") == h:
            continue
        if not str(z.get("auto_text") or "").strip() and not st["text"].strip() and not _hat_material(audit_id):
            continue   # noch nichts aufgeschrieben: nichts zu erzeugen
        aktuell = st["text"].strip()
        unveraendert = not aktuell or aktuell == str(z.get("auto_text") or "").strip()
        try:
            r = schreiben_lassen(audit_id, st, "" if unveraendert else aktuell)
        except Exception as e:
            z["fehler"], z["zeit_fehler"], z["fehler_material"] = str(e), db.now(), h
            _zustand_speichern(audit_id, z)
            erg.append({"stelle": st["titel"], "fehler": str(e)})
            continue
        z.update({"material": h, "zeit": db.now(), "fehler": ""})
        if unveraendert:
            try:
                zf.speichern(audit_id, st["dok"], st["nr"], r["text"], st["stand"])
                z.update({"auto_text": r["text"], "abschnitte": r["abschnitte"], "vorschlag": "", "vorschlag_abschnitte": []})
                erg.append({"stelle": st["titel"], "geschrieben": True})
            except Exception as e:   # z. B. Word offen: als Vorschlag behalten
                z.update({"vorschlag": r["text"], "vorschlag_abschnitte": r["abschnitte"], "fehler": str(e)})
                erg.append({"stelle": st["titel"], "vorschlag": True})
        else:
            z.update({"vorschlag": r["text"], "vorschlag_abschnitte": r["abschnitte"]})
            erg.append({"stelle": st["titel"], "vorschlag": True})
        _zustand_speichern(audit_id, z)
    return erg


def _hat_material(audit_id: str) -> bool:
    from . import bericht
    return any(str(n.get("notiz") or "").strip() or n.get("aus_transkripten") for n in bericht._items(audit_id, "eigennotiz")) \
        or bool(bericht._items(audit_id, "feststellung"))


def vorschlag_uebernehmen(audit_id: str, dok: int, nr: int, uebernehmen: bool) -> dict:
    from . import zusammenfassung as zf
    z = zustand(audit_id, dok, nr)
    if uebernehmen and str(z.get("vorschlag") or "").strip():
        st = next((s for s in zf.stellen(audit_id) if s["dok"] == dok and s["nr"] == nr), None)
        if not st:
            raise zf.Fehler("Textstelle nicht gefunden.", 404)
        zf.speichern(audit_id, dok, nr, z["vorschlag"], st["stand"])
        z.update({"auto_text": z["vorschlag"], "abschnitte": z.get("vorschlag_abschnitte") or []})
    z.update({"vorschlag": "", "vorschlag_abschnitte": [], "fehler": ""})
    _zustand_speichern(audit_id, z)
    return {"ok": True}


def ki_ergebnis_merken(audit_id: str, dok: int, nr: int, text: str, abschnitte: list) -> None:
    """Manueller KI-Entwurf: Absätze für das Dashboard merken (wird gleich danach ins Dokument übernommen)."""
    z = zustand(audit_id, dok, nr)
    z.update({"auto_text": text, "abschnitte": abschnitte})
    _zustand_speichern(audit_id, z)


def anstossen(audit_id: str, sofort: bool = False) -> None:
    """Nach einer Änderung an Notizen/Feststellungen: nach der Ruhezeit im Hintergrund aktualisieren."""
    def lauf():
        with _lock:
            if audit_id in _laeuft:
                return
            _laeuft.add(audit_id)
        try:
            aktualisieren(audit_id)
        except Exception as e:
            print(f"Auditzusammenfassung nicht aktualisiert: {e}")
        finally:
            with _lock:
                _laeuft.discard(audit_id)
    with _lock:
        alt = _timer.pop(audit_id, None)
        if alt:
            alt.cancel()
        t = threading.Timer(0.1 if sofort else RUHEZEIT, lauf)
        t.daemon = True
        _timer[audit_id] = t
    t.start()


def laeuft(audit_id: str) -> bool:
    with _lock:
        return audit_id in _laeuft


def dashboard(audit_id: str) -> list[dict]:
    from . import ki, planung, zusammenfassung as zf
    a = audits.get_audit(audit_id)
    stds = planung.standards(a["stammdaten"])
    material = _hat_material(audit_id)
    out, anstoss = [], False
    for st in zf.stellen(audit_id):
        z = zustand(audit_id, st["dok"], st["nr"])
        pk = abdeckung(st, z, stds)
        offen = [p for p in pk if p["status"] == "fehlt"]
        wachsend = st["art"] == "audit" and not st["komplex"]
        aktuell = True
        if wachsend and material and ki.wahl(st["zweck"]) != "aus":
            h = material_hash(audit_id, st)
            aktuell = z.get("material") == h
            if not aktuell and z.get("fehler_material") != h:
                anstoss = True   # z. B. Notizen von vor dem Update: einmal nachziehen
        out.append({"dok": st["dok"], "nr": st["nr"], "titel": st["titel"], "art": st["art"], "punkte": pk,
                    "offen": len(offen), "vorschlag": z.get("vorschlag") or "", "fehler": z.get("fehler") or "",
                    "zeit": z.get("zeit") or "", "wachsend": wachsend, "aktuell": aktuell})
    if anstoss and not laeuft(audit_id):
        anstossen(audit_id, sofort=True)
    return out
