"""Reiter „Meine Notizen“: eigene Auditnotizen je Session, eingesehene Dokumente, Screenshots, Transkripte
und daraus abgeleitete mögliche Feststellungen.

Alles bleibt lokal: Dateien liegen unter <Datenordner>/eigene/<audit_id>/, Einträge in der items-Tabelle.
Gelöschte Dateien werden nach eigene/<audit_id>/entfernt/ verschoben (nichts wird still gelöscht).
KI-Auswertung nur über app/ki.py (KI je Einsatzfall auf der Seite „Prompts“ wählbar; Voreinstellung lokal per Ollama).
"""
from __future__ import annotations

import difflib
import hashlib
import json
import io
import re
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path

from . import audits, bericht, config, db, dubletten, fortschritt, ki, normkatalog, planung, wordsync

ARTEN = {"screenshot": (".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic"),
         "transkript": (".txt", ".md", ".vtt", ".srt", ".docx", ".pdf", ".json"),
         "uebernahme": (".docx", ".pdf")}   # Notizen aus dem Audit eines verbundenen Unternehmens (Ben, 15.12.2026)
ALLGEMEIN = "allgemein"


def ordner(audit_id: str) -> Path:
    if not re.fullmatch(r"\w+", audit_id):
        raise audits.Fehler("Ungültige Audit-ID.")
    p = config.data_dir() / "eigene" / audit_id
    p.mkdir(parents=True, exist_ok=True)
    return p


def _items(audit_id, kind):
    return planung._items(audit_id, kind)


def _speichern(audit_id: str, iid: int, data: dict) -> None:
    with db.tx() as con:
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(data), db.now(), iid, audit_id))


def _neu(audit_id: str, kind: str, data: dict) -> int:
    with db.tx() as con:
        pos = con.execute("SELECT COALESCE(MAX(position),0)+1 FROM items WHERE audit_id=? AND kind=?", (audit_id, kind)).fetchone()[0]
        cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                          (audit_id, kind, db.j(data), pos, db.now(), db.now()))
        return cur.lastrowid


def _ohne_id(d: dict) -> dict:
    return {k: v for k, v in d.items() if k != "_id"}


# ------------------------------------------------------------------ Sessions aus dem Auditplan

def sessions(audit_id: str, sd: dict) -> list[dict]:
    """Alle Sessions des Auditplans mit stabiler uid (fehlende uids werden vergeben und gespeichert)."""
    team_kz = planung._auditoren_kz(sd)
    noetig, _ = planung.stufe1_noetig(sd)
    ts = planung.tage(audit_id)
    out = [{"id": ALLGEMEIN, "label": "Allgemein / nicht zugeordnet", "thema": "", "kuerzel": []}]
    from . import notizvorlagen   # Ben (15.12.2026): Ablauf-Themen brauchen keine Notizen, Eröffnung/Abschluss Textvorlage
    kat = {t["thema"].lower(): t for t in planung.themen()}
    for stufe1 in ([True, False] if noetig else [False]):
        st_tage = [t for t in ts if bool(t.get("stufe1")) == stufe1 or (not noetig and t.get("stufe1"))]
        for n, t in enumerate(st_tage, 1):
            geaendert = False
            x = wordsync.parse_date(str(t.get("datum") or ""))
            dat = x.strftime("%d.%m.") if x else ""
            for i, (z, (von, bis)) in enumerate(zip(t.get("zeilen") or [], planung.zeiten(t)), 1):
                if not z.get("uid"):
                    z["uid"] = uuid.uuid4().hex[:10]
                    geaendert = True
                kz = planung._session_kuerzel(z, team_kz)
                if not kz:
                    continue
                sid = f"S1-{n}.{i}" if stufe1 and noetig else f"{n}.{i}"
                thema = planung.thema_text(z, einzeilig=True)   # Zusammenfassung: Prozesse
                out.append({"id": z["uid"], "nr": sid, "stufe1": bool(stufe1 and noetig), "thema": thema, "kuerzel": kz, "datum": t.get("datum") or "",
                            "zeit": planung._zeit(von, bis), "partner": z.get("partner") or "", "ort": z.get("ort") or "",
                            "vorlage": notizvorlagen.art(thema), "ablauf": notizvorlagen.ist_ablauf(thema, kat),
                            "vorlage_text": notizvorlagen.text(notizvorlagen.art(thema), sd, audits.stelle_von(audit_id)) if notizvorlagen.art(thema) else "",
                            "label": f"{sid} · {dat} {planung._zeit(von, bis)} · {thema or '–'} ({', '.join(kz)})"})
            if geaendert:
                _speichern(audit_id, t["_id"], _ohne_id(t))
    return out


def _session_raten(text: str, ss: list[dict]) -> str:
    """Session zu einem Thema/Dateinamen erraten (Wortüberschneidung mit dem Thema der Session)."""
    w = set(re.findall(r"[a-zäöüß0-9]{4,}", (text or "").lower()))
    if not w:
        return ""
    best, wert = "", 0.0
    for s in ss[1:]:
        sw = set(re.findall(r"[a-zäöüß0-9]{4,}", (s["thema"] + " " + s.get("ort", "")).lower()))
        if not sw:
            continue
        v = len(w & sw) / len(sw)
        if s.get("nr") and re.search(rf"(?<![\d.]){re.escape(s['nr'])}(?![\d.])", text):
            v += 1
        if v > wert:
            best, wert = s["id"], v
    return best if wert >= 0.5 else ""


# ------------------------------------------------------------------ Übersicht

def uebersicht(audit_id: str) -> dict:
    try:   # Zeit-Session ergänzen (nur wenn sich etwas ändert)
        screenshots_zuordnen(audit_id)
    except Exception as e:
        print(f"Screenshots nicht nach Zeitstempel zugeordnet: {e}")
    _auditkopien(audit_id)
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    ss = sessions(audit_id, sd)
    for n in _items(audit_id, "eigennotiz"):   # Bestand einmal umstellen: jeder Nachweis mit Datum (Ben, 15.12.2026)
        if not n.get("nachweise_v1"):
            _speichern(audit_id, n["_id"], {**_ohne_id(n), "dokumente": nachweise_normieren(n.get("dokumente") or ""),
                                            "nachweise_v1": True})
    notizen = {n.get("session"): n for n in _items(audit_id, "eigennotiz")}
    dateien = _items(audit_id, "eigendatei")
    alle_v = _items(audit_id, "vorschlag")
    vorschlaege = [v for v in alle_v if v.get("status") != "zusammengefasst"]
    # in eine andere Feststellung aufgegangen: nicht mehr offen, nur zur Kontrolle sichtbar (Ben, 14.12.2026)
    zusammengefuehrt = [{"_id": v["_id"], "sachverhalt": v.get("sachverhalt", ""), "einstufung": v.get("einstufung", ""),
                         "in": v.get("zusammengefasst_in"), "doppelt_zu": v.get("doppelt_zu") or ""}
                        for v in alle_v if v.get("status") == "zusammengefasst"]
    gueltig = {s["id"] for s in ss}
    for d in dateien:   # Scrollleiste: neueste Screenshots oben (Ben, 14.12.2026)
        z = aufnahmezeit(d)
        d["zeit"] = z.isoformat(timespec="seconds") if z else ""
    for x in list(notizen.values()) + dateien + vorschlaege:
        if x.get("session") and x["session"] not in gueltig:
            x["session_verwaist"] = True
    c = config.load()
    return {"sessions": ss, "notizen": list(notizen.values()), "dateien": dateien, "vorschlaege": vorschlaege,
            "zusammengefuehrt": zusammengefuehrt,
            "einstufungen": bericht.einstufungen(sd), "ki": ki.status("notizen_transkript"),
            "ki_schluessel": ki.schluessel_vorhanden(), "benennung": benennung_status(audit_id),
            "ki_benennen": ki.wahl("screenshot_benennen"),
            "team": [{"name": n, "kuerzel": k} for n, k in planung._auditoren_kz(sd)], "ich": c.get("ich") or ""}


def _wachsen(audit_id: str) -> None:
    """Auditzusammenfassung wächst mit (nach Ruhezeit im Hintergrund, app/zf_wachsen.py)."""
    try:
        from . import zf_wachsen
        zf_wachsen.anstossen(audit_id)
    except Exception as e:
        print(f"Auditzusammenfassung nicht angestoßen: {e}")


def notiz_speichern(audit_id: str, session: str, daten: dict) -> dict:
    audits.get_audit(audit_id)
    _wachsen(audit_id)
    vorhanden = next((n for n in _items(audit_id, "eigennotiz") if n.get("session") == session), None)
    felder = {k: str(daten.get(k) or "") for k in ("notiz", "dokumente") if k in daten}
    if "dokumente" in felder and daten.get("normieren"):   # beim Verlassen des Felds: jede Zeile mit Datum
        felder["dokumente"] = nachweise_normieren(felder["dokumente"])
    if vorhanden:
        _speichern(audit_id, vorhanden["_id"], {**_ohne_id(vorhanden), **felder})
        return {"id": vorhanden["_id"]}
    return {"id": _neu(audit_id, "eigennotiz", {"session": session, "notiz": "", "dokumente": "", **felder})}


# ------------------------------------------------------------------ Dateien

def dateien_ablegen(audit_id: str, art: str, dateien: list[dict], session: str = "", automatisch: bool = False,
                    extra: dict | None = None) -> dict:
    """automatisch=True: Session nur vorläufig (z. B. Screenshot-Übernahme aus macOS) – „Alle auswerten“ darf sie
    anhand der Aufnahmezeit neu zuordnen. Eine beim Ablegen gewählte Session gilt sonst als bewusst gesetzt."""
    import base64
    a = audits.get_audit(audit_id)
    if art not in ARTEN:
        raise audits.Fehler("Unbekannte Dateiart.")
    ss = sessions(audit_id, a["stammdaten"])
    ziel = ordner(audit_id) / art
    ziel.mkdir(exist_ok=True)
    neu, abgelehnt, doppelt = [], [], []
    alt = [d for d in _items(audit_id, "eigendatei") if d.get("art") == "screenshot"] if art == "screenshot" else []
    vorhandene_hashes = {d["hash"] for d in alt if d.get("hash")}
    vorhandene_namen = {d.get("name") for d in alt
                        if re.search(r"\d{4}-\d{2}-\d{2}\D{1,6}?\d{1,2}[.:\-]\d{2}[.:\-]\d{2}", str(d.get("name") or ""))}
    for f in dateien:
        name = Path(str(f.get("name") or "datei")).name
        ext = Path(name).suffix.lower()
        if ext not in ARTEN[art]:
            abgelehnt.append(name)
            continue
        roh = base64.b64decode(f.get("daten") or "")
        if art == "screenshot":   # derselbe Screenshot nur einmal (Ben, 15.12.2026)
            h = hashlib.md5(roh).hexdigest()
            if h in vorhandene_hashes or name in vorhandene_namen:   # Name mit Zeitstempel = dieselbe Aufnahme
                doppelt.append(name)
                continue
            vorhandene_hashes.add(h)
        if art == "screenshot":   # im E-Mail-Format (96 ppi) speichern – Ben, 14.12.2026
            from . import bild96
            roh = bild96.umrechnen(roh, ext) or roh
        datei = f"{uuid.uuid4().hex}{ext}"
        with open(ziel / datei, "xb") as fh:
            fh.write(roh)
        thema = Path(name).stem if art == "transkript" else ""
        d = {"art": art, "datei": f"{art}/{datei}", "name": name, "thema": thema,
             "session": "" if art in ("transkript", "uebernahme") else (session or _session_raten(Path(name).stem, ss)), "abgelegt": db.now()}
        if art == "screenshot":
            # Ben (14.12.): nicht einfach die gerade gewählte Session – die KI ordnet nach Inhalt zu (auch mehreren);
            # bis dahin vorläufig nach Aufnahmezeit, sonst die gewählte
            d["session_manuell"], d["session_quelle"] = False, "vorlaeufig"
            d["hash"] = h
            if f.get("aufnahme"):
                d["aufnahme"] = str(f["aufnahme"])
        if art in ("transkript", "uebernahme"):
            try:
                if art == "uebernahme":
                    from . import uebernahme
                    d["text"] = uebernahme.notizen_text(name, roh)
                else:
                    d["text"] = transkript_text(name, roh)
            except Exception as e:  # Datei bleibt erhalten, Text kann fehlen
                d["text"], d["fehler"] = "", f"Text konnte nicht gelesen werden: {e}"
        if art == "screenshot":
            zsid = _session_zur_zeit(aufnahmezeit(d), ss, _mein_kuerzel(a["stammdaten"]))
            d["session"] = zsid or d["session"]
            d["sessionen"], d["session_zeit"] = ([d["session"]] if d["session"] else []), zsid
        if extra:   # z. B. Screenshot zu einem Prüfpunkt im Audittrail: Name und Session stehen fest
            d.update(extra)
        neu.append(_neu(audit_id, "eigendatei", d))
    if art == "screenshot" and neu:
        _auditkopien(audit_id)
        if not extra:
            benennen_im_hintergrund(audit_id, neu)
    return {"neu": neu, "abgelehnt": abgelehnt, "doppelt": doppelt}


# ------------------------------------------------------------------ Screenshots per KI benennen (Ben, 14.12.2026)

_benennung_laeuft: dict = {}   # audit_id -> Anzahl offener Screenshots
_benennung_lock = threading.Lock()


def _benennbar(d: dict) -> bool:
    """Noch von der KI anzusehen: ohne eigenes Thema, oder Session(s) noch nicht nach Inhalt zugeordnet."""
    if d.get("art") != "screenshot":
        return False
    ohne_name = not str(d.get("thema") or "").strip() and not d.get("thema_manuell")
    # ältere Screenshots ohne Stichworte (für die Stelle im Notiztext) einmal nachträglich ansehen lassen
    return (ohne_name or (not d.get("ki_geprueft") and not _session_von_hand(d)) or "stichworte" not in d
            or "dokumente" not in d)


def _session_von_hand(d: dict) -> bool:
    # früher galt auch die beim Ablegen gerade gewählte Session als „von Hand“; jetzt nur noch eine bewusst gewählte
    return d.get("session_quelle") == "hand"


def screenshot_sessions(d: dict) -> list[str]:
    """Alle Sessions eines Screenshots (ein Screenshot kann mehreren zugeordnet sein)."""
    ids = [x for x in (d.get("sessionen") or []) if x]
    if d.get("session") and d["session"] not in ids:
        ids.insert(0, d["session"])
    return _eindeutig(ids)


def _eindeutig(ids) -> list:
    """Jede Session nur einmal (Reihenfolge bleibt) – ein Screenshot kommt je Session nur einmal vor (Ben, 15.12.2026)."""
    out = []
    for x in ids:
        if x and x not in out:
            out.append(x)
    return out


def _mein_kuerzel(sd: dict) -> str:
    team = planung._auditoren_kz(sd)
    ich = str(config.load().get("ich") or "").strip()
    return next((k for n_, k in team if n_ == ich), team[0][1] if team else "")


def screenshot_benennen(audit_id: str, iid: int, nur_wenn_leer: bool = False) -> dict:
    """Bild an die KI (Einsatzfall screenshot_benennen, Voreinstellung lokal) → Thema = sprechender Name und –
    sofern nicht von Hand gewählt – die inhaltlich passenden Sessions (auch mehrere).
    Die Kopie im Auditordner („Screenshots/JJJJ_MM_TT_Name“) wird umbenannt."""
    d = _eintrag(audit_id, iid, "eigendatei")
    if d.get("art") != "screenshot":
        raise audits.Fehler("Nur Screenshots können benannt werden.")
    if nur_wenn_leer and not _benennbar(d):
        return {"name": d.get("thema") or "", "uebersprungen": True}
    pfad, _ = datei_pfad(audit_id, iid)
    a = audits.get_audit(audit_id)
    ss = [x for x in sessions(audit_id, a["stammdaten"]) if x["id"] != ALLGEMEIN]
    r = ki.screenshot_analyse(pfad, [(x.get("nr"), x.get("thema") or "") for x in ss if x.get("nr")])
    d = _eintrag(audit_id, iid, "eigendatei")   # frisch lesen: Ben kann inzwischen selbst etwas geändert haben
    name_neu = not nur_wenn_leer or (not str(d.get("thema") or "").strip() and not d.get("thema_manuell"))
    if name_neu:
        d["thema"], d["thema_ki"], d["thema_manuell"] = r["name"], True, False
    d["stichworte"] = r.get("stichworte") or []   # für die Stelle im Notiztext (planung.notiz_texte)
    d["dokumente"] = [dokument_zeile(x) for x in (r.get("dokumente") or [])]   # Ben (15.12.): in „Eingesehene Dokumente“
    if not _session_von_hand(d):
        # Ben (15.12.): Session laut Zeitstempel (Auditplan) zuerst, die inhaltlich passenden der KI zusätzlich
        zsid = _session_zur_zeit(aufnahmezeit(d), [{"id": ALLGEMEIN}] + ss, _mein_kuerzel(a["stammdaten"]))
        nr_id = {x.get("nr"): x["id"] for x in ss}
        ids = _eindeutig([zsid] + [nr_id[n] for n in (r["sessions"] or []) if n in nr_id])
        d["session_zeit"] = zsid
        if ids:
            d["session"], d["sessionen"], d["session_quelle"], d["session_manuell"] = ids[0], ids, "ki", False
    d["ki_geprueft"] = True
    _speichern(audit_id, iid, _ohne_id(d))
    dokumente_eintragen(audit_id, iid)
    _auditkopien(audit_id)
    return {"name": d.get("thema") or "", "sessions": screenshot_sessions(d)}


# ------------------------------------------------------------------ Dokumente aus Screenshots (Ben, 15.12.2026)

# Ben (15.12.2026): jeder Nachweis braucht ein konkretes Datum – sonst „(Tagesaktuelle Einsicht während des Audits)“
TAGESAKTUELL = "Tagesaktuelle Einsicht während des Audits"
_MONATE = r"(januar|februar|märz|maerz|april|mai|juni|juli|august|september|oktober|november|dezember|jan|feb|mär|apr|jun|jul|aug|sep|sept|okt|nov|dez)\.?"
_DATUM_RE = re.compile(r"\b\d{1,2}\.\s?\d{1,2}\.\s?(\d{4}|\d{2})\b|\b\d{1,2}\.\d{1,2}\.(?!\d)|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}/\d{4}\b|\b\d{1,2}\.\d{4}\b"
                       r"|\b(\d{1,2}\.\s?)?" + _MONATE + r"\s+\d{4}\b", re.I)


def hat_datum(z: str) -> bool:
    return bool(_DATUM_RE.search(z or "")) or TAGESAKTUELL.lower() in (z or "").lower()


def nachweis_normieren(z: str) -> str:
    """Eine Zeile „Eingesehene Dokumente“: ISO-Datum → TT.MM.JJJJ; ohne erkennbares Datum den Zusatz anhängen."""
    z = re.sub(r"\s+", " ", str(z or "")).strip().strip(";,")
    if not z:
        return ""
    z = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: f"{m[3]}.{m[2]}.{m[1]}", z)
    return z if hat_datum(z) else f"{z} ({TAGESAKTUELL})"


def nachweise_normieren(text: str) -> str:
    return "\n".join(x for x in (nachweis_normieren(z) for z in str(text or "").splitlines()) if x)


def dokument_zeile(x: dict) -> str:
    """„Dokumentname in der Version xy vom TT.MM.JJJJ“; ohne Datum „… (Tagesaktuelle Einsicht während des Audits)“."""
    name = str(x.get("name") or "").strip()
    version = re.sub(r"^(version|vers\.?|v\.?|rev\.?|revision)\s*", "", str(x.get("version") or "").strip(), flags=re.I)
    datum = str(x.get("datum") or "").strip()
    dt = wordsync.parse_date(datum) if datum else None
    if dt:
        datum = dt.strftime("%d.%m.%Y")
    elif datum and not _DATUM_RE.search(datum):
        datum = ""   # kein konkretes Datum
    return nachweis_normieren(name + (f" in der Version {version}" if version else "") + (f" vom {datum}" if datum else ""))


def _dok_schluessel(z: str) -> str:
    z = re.split(r" in der Version | vom | \(", z.strip(), maxsplit=1)[0]
    return re.sub(r"[\W_]+", " ", z.lower()).strip()


def _dokumente_ergaenzen(text: str, zeilen: list) -> tuple:
    """Zeilen in „Eingesehene Dokumente“ ergänzen – jedes Dokument nur einmal; ein bloßer Name wird durch die
    ausführlichere Angabe (Version/Datum) ersetzt. Rückgabe: (neuer Text, geändert)."""
    alt = [z for z in str(text or "").splitlines() if z.strip()]
    geaendert = False
    for neu in zeilen:
        k = _dok_schluessel(neu)
        if not k:
            continue
        treffer = [i for i, z in enumerate(alt) if _dok_schluessel(z) == k]
        if not treffer:
            alt.append(neu)
            geaendert = True
        else:
            vorher = alt[treffer[0]]
            bloss = _dok_schluessel(vorher) == re.sub(r"[\W_]+", " ", vorher.lower()).strip()
            ohne_datum = not _DATUM_RE.search(vorher)   # nur Name oder „Tagesaktuelle Einsicht“
            if (bloss or ohne_datum) and _DATUM_RE.search(neu) and neu != vorher:
                alt[treffer[0]] = neu   # ausführlichere Angabe mit konkretem Datum ersetzt die alte
                geaendert = True
            elif bloss and neu != vorher:
                alt[treffer[0]] = neu
                geaendert = True
    return "\n".join(alt), geaendert


def dokumente_eintragen(audit_id: str, iid: int) -> int:
    """Erkannte Dokumente eines Screenshots in die eingesehenen Dokumente aller seiner Sessions schreiben – je Session nur
    einmal (gemerkt in dok_sessions, damit eine von Ben gelöschte Zeile nicht wiederkommt)."""
    d = _eintrag(audit_id, iid, "eigendatei")
    zeilen = [nachweis_normieren(z) for z in (d.get("dokumente") or []) if str(z).strip()]
    if not zeilen:
        return 0
    erledigt = set(d.get("dok_sessions") or [])
    neu = [s for s in screenshot_sessions(d) if s and s != ALLGEMEIN and s not in erledigt]
    n = 0
    for sid in neu:
        notiz = next((x for x in _items(audit_id, "eigennotiz") if x.get("session") == sid), None)
        text, geaendert = _dokumente_ergaenzen((notiz or {}).get("dokumente") or "", zeilen)
        if geaendert:
            if notiz:
                _speichern(audit_id, notiz["_id"], {**_ohne_id(notiz), "dokumente": text})
            else:
                _neu(audit_id, "eigennotiz", {"session": sid, "notiz": "", "dokumente": text})
            n += 1
        erledigt.add(sid)
    if neu:
        d["dok_sessions"] = sorted(erledigt)
        _speichern(audit_id, iid, _ohne_id(d))
    return n


def benennen_im_hintergrund(audit_id: str, ids: list | None = None) -> int:
    """Neue bzw. noch unbenannte Screenshots im Hintergrund benennen (nur ohne eigenes Thema)."""
    if ki.wahl("screenshot_benennen") == "aus":
        return 0
    if ids is None:
        ids = [d["_id"] for d in _items(audit_id, "eigendatei") if _benennbar(d)]
    if not ids:
        return 0
    with _benennung_lock:
        _benennung_laeuft[audit_id] = _benennung_laeuft.get(audit_id, 0) + len(ids)

    def lauf():
        for iid in ids:
            try:
                with ki.nachrangig():   # Transkripte/Konsolidieren haben bei der lokalen KI Vorrang
                    screenshot_benennen(audit_id, iid, nur_wenn_leer=True)
            except Exception as e:  # z. B. Ollama aus: Screenshot bleibt ohne Namen, Ben kann es per ✨ erneut versuchen
                print(f"Screenshot {iid} nicht benannt: {e}")
                with _benennung_lock:
                    _benennung_fehler[audit_id] = str(e)
            finally:
                with _benennung_lock:
                    _benennung_laeuft[audit_id] = max(0, _benennung_laeuft.get(audit_id, 1) - 1)
    threading.Thread(target=lauf, daemon=True).start()
    return len(ids)


_benennung_fehler: dict = {}


def benennung_status(audit_id: str) -> dict:
    with _benennung_lock:
        return {"laeuft": _benennung_laeuft.get(audit_id, 0), "fehler": _benennung_fehler.pop(audit_id, "")}


def _auditkopien(audit_id: str) -> None:
    """Screenshots zusätzlich im Auditordner unter „Screenshots/“ ablegen (app/screenshots.py)."""
    from . import screenshots
    try:
        screenshots.abgleichen(audit_id)
    except Exception as e:  # die Ablage in der App bleibt gültig
        print(f"Screenshot-Kopie im Auditordner nicht möglich: {e}")


def datei_pfad(audit_id: str, iid: int) -> tuple[Path, str]:
    d = _eintrag(audit_id, iid, "eigendatei")
    p = (ordner(audit_id) / d["datei"]).resolve()
    if not str(p).startswith(str(ordner(audit_id).resolve())) or not p.is_file():
        raise audits.Fehler("Datei nicht gefunden.", 404)
    return p, d["name"]


def _eintrag(audit_id: str, iid: int, kind: str | None = None) -> dict:
    r = db.conn().execute("SELECT id, kind, data FROM items WHERE id=? AND audit_id=?", (iid, audit_id)).fetchone()
    if not r or (kind and r["kind"] != kind):
        raise audits.Fehler("Eintrag gehört nicht zu diesem Audit oder existiert nicht.", 404)
    d = db.pj(r["data"], {})
    d["_id"], d["_kind"] = r["id"], r["kind"]
    return d


def loeschen(audit_id: str, iid: int) -> dict:
    """Screenshot/Transkript (Datei wird nach entfernt/ verschoben) oder möglichen Feststellungsvorschlag löschen."""
    d = _eintrag(audit_id, iid)
    if d["_kind"] not in ("eigendatei", "vorschlag"):
        raise audits.Fehler("Dieser Eintrag kann hier nicht gelöscht werden.")
    verschoben = None
    if d["_kind"] == "eigendatei" and d.get("datei"):
        quelle = ordner(audit_id) / d["datei"]
        if quelle.is_file():
            ziel = ordner(audit_id) / "entfernt" / datetime.now().strftime("%Y%m%d-%H%M%S")
            ziel.mkdir(parents=True, exist_ok=True)
            verschoben = ziel / f"{Path(d['datei']).stem}_{Path(d['name']).name}"
            db.verschieben(audit_id, quelle, verschoben)
    if d["_kind"] == "eigendatei" and d.get("art") in ("transkript", "uebernahme"):
        _transkript_teile_entfernen(audit_id, iid)
    if d["_kind"] == "eigendatei" and d.get("art") == "screenshot":
        from . import screenshots
        screenshots.kopie_entfernen(audit_id, d)
    with db.tx() as con:
        con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (iid, audit_id))
        db.log(con, audit_id, f"Eigene Notizen: {d['_kind']} gelöscht", (d.get("name") or d.get("sachverhalt") or "")[:300])
    return {"ok": True, "verschoben_nach": str(verschoben) if verschoben else None}


_ZEITSTEMPEL = re.compile(r"^\s*(\d+\s*$|\d{1,2}:\d{2}(:\d{2})?([.,]\d+)?\s*-->.*$|WEBVTT.*$|NOTE\b.*$)")


def transkript_text(name: str, roh: bytes) -> str:
    ext = Path(name).suffix.lower()
    if ext == ".docx":
        import docx
        doc = docx.Document(io.BytesIO(roh))
        teile = [p.text for p in doc.paragraphs]
        for t in doc.tables:
            for r in t.rows:
                teile.append(" | ".join(c.text for c in r.cells))
        return "\n".join(teile).strip()
    if ext == ".pdf":
        import pdfplumber
        with pdfplumber.open(io.BytesIO(roh)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages).strip()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = roh.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if ext == ".json":
        import json
        try:
            j = json.loads(text)
            segs = j.get("segments") if isinstance(j, dict) else j
            if isinstance(segs, list):
                return "\n".join(f"{s.get('speaker', '')}: {s.get('text', '')}".strip(": ") for s in segs if isinstance(s, dict))
            return str(j.get("text", text)) if isinstance(j, dict) else text
        except ValueError:
            return text
    if ext in (".vtt", ".srt"):
        zeilen = [z for z in text.splitlines() if not _ZEITSTEMPEL.match(z) and z.strip()]
        out = []
        for z in zeilen:  # aufeinanderfolgende Wiederholungen (Untertitel) zusammenfassen
            if not out or out[-1] != z:
                out.append(z)
        return "\n".join(out)
    return text.strip()


def transkript_teil_entfernen(audit_id: str, session: str, quelle: int) -> dict:
    n = next((x for x in _items(audit_id, "eigennotiz") if x.get("session") == session), None)
    if n:
        d = _ohne_id(n)
        d["aus_transkripten"] = [t for t in (d.get("aus_transkripten") or []) if str(t.get("quelle")) != str(quelle)]
        _speichern(audit_id, n["_id"], d)
    return {"ok": True}


def datei_aendern(audit_id: str, iid: int, daten: dict) -> dict:
    d = _eintrag(audit_id, iid, "eigendatei")
    alte_haupt = d.get("session") or ""
    for k in ("thema", "session"):
        if k in daten:
            d[k] = str(daten[k] or "")
    if "thema" in daten:
        d["thema_manuell"], d["thema_ki"] = bool(d["thema"].strip()), False   # eigener Name: KI benennt nicht mehr um
    if "session" in daten:
        d["session_manuell"], d["session_quelle"] = True, "hand"   # von Hand: weder „Alle auswerten“ noch KI ändern das
        if d["session"] == ALLGEMEIN:
            d["session"] = ""
        # die bisherige Haupt-Session wird ersetzt, weitere (z. B. von der KI) bleiben
        rest = [x for x in (d.get("sessionen") or []) if x and x != d["session"] and x != alte_haupt]
        d["sessionen"] = ([d["session"]] if d["session"] else []) + rest
    if "sessionen" in daten:   # mehrere Sessions (Liste von ids); erste = Haupt-Session
        gueltig = {x["id"] for x in sessions(audit_id, audits.get_audit(audit_id)["stammdaten"])} - {ALLGEMEIN}
        ids = []
        for x in daten["sessionen"] or []:
            if x in gueltig and x not in ids:
                ids.append(x)
        d["sessionen"], d["session"] = ids, (ids[0] if ids else "")
        d["session_manuell"], d["session_quelle"] = True, "hand"
    _speichern(audit_id, iid, {k: v for k, v in d.items() if not k.startswith("_")})
    if d.get("art") == "screenshot":
        if "session" in daten or "sessionen" in daten:
            dokumente_eintragen(audit_id, iid)   # neue Session: erkannte Dokumente dort eintragen
        _auditkopien(audit_id)
    return {"ok": True}


# ------------------------------------------------------------------ mögliche Feststellungen

def _norm_vorschlag(audit_id: str, text: str, sd: dict) -> str:
    try:
        return normkatalog.vorschlag(text, bericht._standards(sd)).get("normbezug") or ""
    except Exception:
        return ""


def _einstufung(e: str, liste: list[str]) -> str:
    """Einstufung der KI auf die erlaubten Einstufungen abbilden. Hinweis und identifizierte Schwachstelle gibt es nur
    im Stufe-1-Verfahren (Ben, 14.12.2026); sonst werden sie zu Anmerkung bzw. Verbesserungspotenzial."""
    e = str(e or "").strip()
    if e in liste:
        return e
    el = e.lower()
    for kandidat, muster in (("NC A (major)", r"major|nc a|\bha\b|haupt"), ("NC B (minor)", r"minor|nc b|neben|\bna\b"),
                             ("Identifizierte Schwachstelle (IS)", r"schwachstelle|\bis\b"),
                             ("Verbesserungspotenzial (VP)", r"verbesser|vp|empfehl|schwachstelle|\bis\b"),
                             ("Positive Feststellung", r"positiv|stärke"), ("Anmerkung", r"anmerk|hinweis")):
        if re.search(muster, el) and kandidat in liste:
            return kandidat
    for rueckfall in ("Anmerkung",):
        if rueckfall in liste:
            return rueckfall
    return liste[0] if liste else e


def vorschlag_aendern(audit_id: str, iid: int, daten: dict) -> dict:
    v = _eintrag(audit_id, iid, "vorschlag")
    for k in ("sachverhalt", "einstufung", "normbezug", "session", "beleg", "nachweis"):
        if k in daten:
            v[k] = str(daten[k] or "")
    _speichern(audit_id, iid, {k: x for k, x in v.items() if not k.startswith("_")})
    return {"ok": True}


def transkript_teile(n: dict) -> list[str]:
    """Ältere Auswertungen, die noch getrennt neben der Notiz stehen (seit 14.12.2026 landen Auswertungen direkt
    im Notizfeld; die Einträge mit in_notiz dienen nur noch dem Ersetzen bei erneuter Auswertung)."""
    return [str(t.get("text") or "").strip() for t in (n.get("aus_transkripten") or [])
            if isinstance(t, dict) and not t.get("in_notiz") and str(t.get("text") or "").strip()]


def _text_raus(notiz: str, teil: str) -> tuple[str, bool]:
    """Unveränderten Auswertungstext aus der Notiz nehmen. (neue Notiz, gefunden?)"""
    if not teil or teil not in notiz:
        return notiz, False
    neu = notiz.replace(teil, "", 1)
    return re.sub(r"\n{3,}", "\n\n", neu).strip(), True


def _transkript_teil_setzen(audit_id: str, session: str, quelle: int, name: str, text: str, doks: list[str]) -> str:
    """Auswertung eines Transkripts direkt in das Notizfeld der Session schreiben (Ben, 14.12.2026), damit sie dort
    bearbeitet werden kann. Eigener Text bleibt stehen, die Auswertung wird angehängt. Eine frühere, unveränderte
    Auswertung derselben Datei wird ersetzt; wurde sie bearbeitet, bleibt sie stehen. Rückgabe: Hinweis oder ''."""
    n = next((x for x in _items(audit_id, "eigennotiz") if x.get("session") == session), None)
    d = _ohne_id(n) if n else {"session": session, "notiz": "", "dokumente": ""}
    notiz, hinweis = str(d.get("notiz") or ""), ""
    teile = []
    for t in d.get("aus_transkripten") or []:
        if not isinstance(t, dict) or str(t.get("quelle")) != str(quelle):
            teile.append(t)
            continue
        if t.get("in_notiz"):
            notiz, gefunden = _text_raus(notiz, str(t.get("text") or ""))
            if not gefunden and text.strip():
                hinweis = "frühere, von dir bearbeitete Auswertung bleibt stehen"
    text = text.strip()
    if text:
        notiz = (notiz.rstrip() + "\n\n" + text) if notiz.strip() else text
        teile.append({"quelle": quelle, "name": name, "text": text, "in_notiz": True})
    d["notiz"], d["aus_transkripten"] = notiz, teile
    if doks:   # je Dokument einmal, jedes mit konkretem Datum (Ben, 15.12.2026)
        d["dokumente"], _ = _dokumente_ergaenzen(nachweise_normieren(d.get("dokumente") or ""),
                                                 [nachweis_normieren(x) for x in doks if str(x).strip()])
    if n:
        _speichern(audit_id, n["_id"], d)
    else:
        _neu(audit_id, "eigennotiz", d)
    return hinweis


def _transkript_teile_entfernen(audit_id: str, quelle: int, sessions_ausser: set | None = None) -> None:
    """Auswertungen eines Transkripts entfernen (unveränderte Texte auch aus dem Notizfeld; bearbeitete bleiben)."""
    for n in _items(audit_id, "eigennotiz"):
        if sessions_ausser and n.get("session") in sessions_ausser:
            continue
        teile = n.get("aus_transkripten") or []
        rest = [t for t in teile if isinstance(t, dict) and str(t.get("quelle")) != str(quelle)]
        if len(rest) != len(teile):
            d = _ohne_id(n)
            for t in teile:
                if isinstance(t, dict) and str(t.get("quelle")) == str(quelle) and t.get("in_notiz"):
                    d["notiz"], _ = _text_raus(str(d.get("notiz") or ""), str(t.get("text") or ""))
            d["aus_transkripten"] = rest
            _speichern(audit_id, n["_id"], d)


def _session_finden(x: dict, ss: list[dict]) -> str:
    """Session-ID aus einer KI-Antwort: id, sonst Session-Nr. (lokale Modelle liefern oft „1.3“), sonst Thema."""
    gueltig = {s["id"] for s in ss}
    for k in ("id", "session"):
        v = str(x.get(k) or "").strip()
        if v in gueltig:
            return v
        kurz = re.sub(r"(?i)^session\s*", "", v).strip()
        treffer = next((s["id"] for s in ss if s.get("nr") and kurz.upper() == s["nr"].upper()), "") if v else ""
        if treffer:
            return treffer
    thema = str(x.get("thema") or x.get("session") or x.get("id") or "").strip().lower()
    if thema:
        t = next((s["id"] for s in ss[1:] if (s.get("thema") or "").strip().lower() == thema), "")
        if t:
            return t
    return ALLGEMEIN


def _abschnittsweise(audit_id: str, iid: int, d: dict, text: str, liste: list, standards: list, einst: list) -> dict:
    """Langes Transkript in Abschnitten auswerten. Jeder fertige Abschnitt wird sofort gespeichert; nach einem
    Fehler setzt eine erneute Auswertung beim ersten fehlenden Abschnitt fort (gleicher Text, gleiche KI-Wahl)."""
    import hashlib
    teile = ki.abschnitte(text, ki.abschnitt_groesse("notizen_transkript"))
    kenn = hashlib.sha1(json.dumps([ki.wahl("notizen_transkript"), ki.prompt("notizen_transkript"), liste, standards, einst],
                                   ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
    cache = d.get("teilergebnisse") if isinstance(d.get("teilergebnisse"), dict) else {}
    if cache.get("kenn") != kenn:
        cache = {"kenn": kenn, "teile": {}}
    sessions_, feststellungen, privat = [], [], []
    n = len(teile)
    for i, teil in enumerate(teile, 1):
        h = hashlib.sha1(teil.encode()).hexdigest()[:16]
        r = cache["teile"].get(h)
        if r is None:
            fortschritt.melden(f"Abschnitt {i} von {n} wird ausgewertet …" if n > 1 else "Transkript wird ausgewertet …", i - 1, n)
            fehler = None
            for versuch in range(2):   # ein automatischer zweiter Versuch je Abschnitt
                try:
                    r = ki.transkript_auswerten(teil, liste, standards, einst, audit_id, f"Abschnitt {i} von {n}" if n > 1 else "")
                    break
                except ki.KiFehler as e:
                    fehler = e
            if r is None:
                fertig = len(cache["teile"])
                raise audits.Fehler(f"{fehler}" + (f" – Abschnitt {i} von {n} ist fehlgeschlagen; {fertig} Abschnitt(e) sind "
                                                    "gespeichert. „Auswerten“ erneut starten setzt hier fort." if n > 1 else ""))
            cache["teile"][h] = r
            aktuell = _eintrag(audit_id, iid, "eigendatei")
            aktuell["teilergebnisse"] = cache
            _speichern(audit_id, iid, {k: v for k, v in aktuell.items() if not k.startswith("_")})
        sessions_ += [x for x in (r.get("sessions") or []) if isinstance(x, dict)]
        feststellungen += [x for x in (r.get("feststellungen") or []) if isinstance(x, dict)]
        privat += [str(x).strip()[:40] for x in (r.get("privat_ausgelassen") or []) if str(x).strip()]
    fortschritt.melden(f"{n} Abschnitt(e) ausgewertet – Ergebnisse werden eingetragen …", n, n)
    return {"sessions": sessions_, "feststellungen": feststellungen, "privat_ausgelassen": _eindeutig(privat)}


def privat_entfernen(text: str, stichworte: list[str]) -> tuple[str, int]:
    """Zusätzliche Absicherung (Ben, 15.12.2026): Sätze, die ein von der KI als privat weggelassenes Stichwort als ganzes
    Wort enthalten (z. B. „Urlaub“, nicht „Urlaubsvertretung“), fliegen aus der Notiz. Rückgabe: (Text, Anzahl)."""
    woerter = [w for w in (str(x).strip() for x in stichworte or []) if len(w) >= 4]
    if not woerter or not text:
        return text, 0
    muster = re.compile(r"(?i)(?<![\wäöüß])(" + "|".join(re.escape(w) for w in woerter) + r")(?![\wäöüß])")
    raus, absaetze = 0, []
    for absatz in str(text).split("\n"):
        saetze = re.split(r"(?<=[.!?])\s+", absatz)
        bleiben = [x for x in saetze if not muster.search(x)]
        raus += len(saetze) - len(bleiben)
        if bleiben or not absatz.strip():
            absaetze.append(" ".join(bleiben))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(absaetze)).strip(), raus


def analysieren(audit_id: str, iid: int) -> dict:
    """Transkript (allgemeine Ablage) auswerten: Inhalte thematisch den Sessions des Auditplans zuordnen,
    je Session eine neutrale Notiz, eingesehene Dokumente und mögliche Feststellungen."""
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    d = _eintrag(audit_id, iid, "eigendatei")
    if d.get("art") != "transkript":
        raise audits.Fehler("Nur Transkripte können ausgewertet werden.")
    text = d.get("text") or ""
    if not text.strip():
        raise audits.Fehler("Im Transkript wurde kein Text gefunden.")
    einst = bericht.einstufungen(sd)
    ss = sessions(audit_id, sd)
    gueltig = {s["id"] for s in ss}
    st = ki.status("notizen_transkript")
    hinweise, zugeordnet = [], []
    if st["bereit"]:
        liste = [{"id": s["id"], "session": s.get("nr") or "", "thema": s["thema"] or s["label"], "datum": s.get("datum", ""),
                  "zeit": s.get("zeit", ""), "auditoren": s["kuerzel"], "gespraechspartner": s.get("partner", "")} for s in ss]
        r = _abschnittsweise(audit_id, iid, d, text, liste, planung.standards(sd), einst)
        fs = [f for f in r.get("feststellungen") or []
              if not (isinstance(f, dict) and privat_entfernen(str(f.get("sachverhalt") or ""), r.get("privat_ausgelassen"))[1])]
        fs = ki.positiv_filtern(fs)   # Ben (15.12.2026): positive Aspekte nur bei ausdrücklicher Nennung
        neue, privat_saetze = {}, 0
        for x in r.get("sessions") or []:
            if not isinstance(x, dict):
                continue
            sid = _session_finden(x, ss)
            notiz = ki.ohne_transkript(str(x.get("notiz") or "").strip())
            notiz, k = privat_entfernen(notiz, r.get("privat_ausgelassen"))
            privat_saetze += k
            doks = [ki.ohne_transkript(str(y)) for y in (x.get("dokumente") or []) if str(y).strip()]
            if notiz or doks:
                alt = neue.setdefault(sid, ["", []])
                alt[0] = (alt[0] + "\n\n" + notiz).strip()
                alt[1] += doks
        _transkript_teile_entfernen(audit_id, iid, sessions_ausser=set(neue))
        for sid, (notiz, doks) in neue.items():
            h = _transkript_teil_setzen(audit_id, sid, iid, d["name"], notiz, doks)
            if h:
                hinweise.append(f"Session {next((s.get('nr') or 'allgemein' for s in ss if s['id'] == sid), sid)}: {h}.")
            zugeordnet.append(sid)
        if r.get("privat_ausgelassen"):
            hinweise.append(f"Private Gesprächsteile ohne Auditbezug nicht übernommen ({', '.join(r['privat_ausgelassen'])})"
                            + (f"; zusätzlich {privat_saetze} Satz/Sätze dazu aus den Notizen entfernt" if privat_saetze else "") + ".")
        for f in fs:
            if isinstance(f, dict):
                f["session"] = _session_finden(f, ss) if str(f.get("session") or "").strip() else ""
        modus = st["anbieter"]
    else:
        fs = ki.stichwort_vorschlaege(text)
        for f in fs:
            f["session"] = _session_raten(f.get("sachverhalt", ""), ss)
        modus = "stichwort"
        hinweise.append("Ohne KI keine automatische neutrale Notiz und keine Zuordnung der Inhalte zu den Sessions. Mögliche "
                        "Feststellungen wurden per Stichwortsuche („nicht“, „fehlt“, „veraltet“ …) vorgeschlagen.")
    # frühere, noch offene Vorschläge aus diesem Transkript ersetzen; validierte bleiben
    with db.tx() as con:
        for v in _items(audit_id, "vorschlag"):
            if str(v.get("quelle")) == str(iid) and v.get("status") == "offen":
                con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (v["_id"], audit_id))
    n = n_doppelt = 0
    for f in fs:
        if not isinstance(f, dict) or not str(f.get("sachverhalt") or "").strip():
            continue
        sv = ki.ohne_transkript(str(f["sachverhalt"]).strip())
        sid = f.get("session") if f.get("session") in gueltig and f.get("session") != ALLGEMEIN else ""
        # Ben (17.12.2026): schon erfasst (offen, übernommen oder als Feststellung)? Dann nicht noch einmal aufnehmen
        if _bei_aufnahme_doppelt(audit_id, {"sachverhalt": sv, "normbezug": str(f.get("normbezug") or ""),
                                            "nachweis": ki.ohne_transkript(str(f.get("nachweis") or "").strip()),
                                            "beleg": str(f.get("beleg") or "").strip(), "quelle_name": d["name"]}):
            n_doppelt += 1
            continue
        _neu(audit_id, "vorschlag", {"sachverhalt": sv, "einstufung": _einstufung(f.get("einstufung"), einst),
                                     "nachweis": ki.ohne_transkript(str(f.get("nachweis") or "").strip()),
                                     "normbezug": str(f.get("normbezug") or "").strip() or _norm_vorschlag(audit_id, sv, sd),
                                     "beleg": str(f.get("beleg") or "").strip(), "session": sid, "quelle": iid,
                                     "quelle_name": d["name"], "status": "offen", "modus": modus})
        n += 1
    if n_doppelt:
        hinweise.append(f"{n_doppelt} mögliche Feststellung(en) nicht neu aufgenommen – inhaltlich schon erfasst "
                        "(Beleg/Nachweis beim vorhandenen Eintrag ergänzt bzw. bereits als Feststellung übernommen).")
    d = _eintrag(audit_id, iid, "eigendatei")   # frisch lesen (Zwischenstände der Abschnitte)
    d.pop("teilergebnisse", None)
    # ausgewerteter Text zum Nachlesen im Pop-up (Ben, 15.12.2026)
    nr = {s["id"]: (s.get("nr") or "", s.get("thema") or s.get("label") or "") for s in ss}
    d["auswertung"] = {
        "sessions": [{"id": sid, "nr": nr.get(sid, ("", ""))[0], "thema": nr.get(sid, ("", ""))[1], "notiz": nt, "dokumente": dk}
                     for sid, (nt, dk) in (neue.items() if st["bereit"] else [])],
        "feststellungen": [{"einstufung": _einstufung(f.get("einstufung"), einst), "sachverhalt": ki.ohne_transkript(str(f.get("sachverhalt") or "").strip()),
                            "session": nr.get(f.get("session"), ("", ""))[0]} for f in fs if isinstance(f, dict) and str(f.get("sachverhalt") or "").strip()],
        "privat_ausgelassen": (r.get("privat_ausgelassen") or []) if st["bereit"] else []}
    d["analysiert_am"] = db.now()
    d["modus"] = modus
    d["sessions"] = sorted(set(zugeordnet))
    _speichern(audit_id, iid, {k: v for k, v in d.items() if not k.startswith("_")})
    sc = screenshots_zuordnen(audit_id)
    _wachsen(audit_id)
    return {"ok": True, "modus": modus, "vorschlaege": n, "sessions": len(set(zugeordnet) - {ALLGEMEIN}), "hinweise": hinweise,
            "screenshots": sc["zugeordnet"]}


def _nachweis(audit_id: str, v: dict, s: dict | None) -> str:
    """Objektiver Nachweis wie aus den eigenen Notizen: der neutral formulierte Nachweis der KI, sonst Session und
    eingesehene Dokumente. Nie die wörtliche Textstelle (beleg) – sie bleibt nur in der App (Ben, 14.12.2026)."""
    teile = []
    n = ki.ohne_transkript(str(v.get("nachweis") or "").strip())
    if n:
        teile.append(n)
    if s and s.get("nr"):
        doks = next((str(x.get("dokumente") or "") for x in _items(audit_id, "eigennotiz") if x.get("session") == s["id"]), "")
        doks = [d.strip() for d in doks.splitlines() if d.strip()]
        if not n:
            teile.append(f"Interview im Rahmen der Session {s['nr']} ({s['thema']})")
        else:
            teile.append(f"Session {s['nr']} ({s['thema']})")
        if doks and not n:
            teile.append("Eingesehen: " + "; ".join(doks))
    from . import nachweis_kurz   # Ben (17.12.2026): Nachweise straffen
    return nachweis_kurz.straffen("\n".join(teile))


def spuren_bereinigen(audit_id: str) -> int:
    """Bereits übernommene Feststellungen nachträglich bereinigen: wörtliche Textstellen/Zeitstempel aus Transkripten
    im objektiven Nachweis durch einen neutralen Nachweis ersetzen. Gibt die Zahl der geänderten Feststellungen zurück."""
    a = audits.get_audit(audit_id)
    ss = {x["id"]: x for x in sessions(audit_id, a["stammdaten"])}
    vorschlaege = {v.get("feststellung_id"): v for v in _items(audit_id, "vorschlag") if v.get("feststellung_id")}
    n = 0
    for f in _items(audit_id, "feststellung"):
        v = vorschlaege.get(f["_id"])
        alt_n, alt_s = str(f.get("nachweis") or ""), str(f.get("sachverhalt") or "")
        neu_n = alt_n
        if v and str(v.get("beleg") or "").strip() and str(v["beleg"]).strip() in alt_n:
            neu_n = _nachweis(audit_id, v, ss.get(v.get("session") or ""))
        neu_n, neu_s = ki.ohne_transkript(neu_n), ki.ohne_transkript(alt_s)
        neu_n = re.sub(r"(Session [\w.\-]+ \([^,()]+), [A-ZÄÖÜ]{1,4}(?:, [A-ZÄÖÜ]{1,4})*\)", r"\1)", neu_n)
        if (neu_n, neu_s) != (alt_n, alt_s):
            d = _ohne_id(f)
            d["nachweis"], d["sachverhalt"] = neu_n, neu_s
            _speichern(audit_id, f["_id"], d)
            n += 1
    return n


def validieren(h, audit_id: str, iid: int, post_item) -> dict:
    """Vorschlag als echte Feststellung übernehmen (fließt sofort in die Auditdokumente)."""
    a = audits.get_audit(audit_id)
    v = _eintrag(audit_id, iid, "vorschlag")
    if v.get("status") == "validiert" and v.get("feststellung_id"):
        raise audits.Fehler("Diese Feststellung wurde bereits übernommen.")
    ss = {s["id"]: s for s in sessions(audit_id, a["stammdaten"])}
    s = ss.get(v.get("session") or "")
    nr = len(_items(audit_id, "feststellung")) + 1
    nachweis = _nachweis(audit_id, v, s)
    nb = v.get("normbezug") or ""
    if not nb.strip():  # ohne Normbezug: lokaler Stichwortkatalog schlägt ihn vor (im Dialog änderbar)
        from . import normkatalog
        nb = normkatalog.vorschlag(v.get("sachverhalt") or "", bericht._standards(a["stammdaten"]))["normbezug"]
    treffer = sorted((nb.find(x), x) for x in planung.standards(a["stammdaten"]) if x and x in nb)
    std = treffer[0][1] if treffer else ""
    einst = _einstufung(v.get("einstufung"), bericht.einstufungen(a["stammdaten"]))
    bereich = (s or {}).get("thema") or ""
    if (a.get("zertstelle") or "TNC") == "DQS":   # Ben (16.12.2026): Prozess wie in der DQS-Prozessliste
        from . import dqs_feststellungen
        bereich = dqs_feststellungen.prozess_name(audit_id, nb) or bereich
    sv = ki.ohne_transkript(v.get("sachverhalt") or "")
    # Ben (17.12.2026): Übernahme gegen die vorhandenen Feststellungen prüfen – inhaltlich gleiche nicht doppelt anlegen,
    # sondern Normbezug und Nachweis bei der vorhandenen ergänzen
    vorh = next((f for f in _items(audit_id, "feststellung")
                 if dubletten.eintraege_doppelt({"sachverhalt": sv, "normbezug": nb}, f, streng=True)), None)
    if vorh is not None:
        f2 = _ohne_id(vorh)
        teile = [t.strip() for t in str(f2.get("kriterium") or "").split(";") if t.strip()]
        for t in str(nb or "").split(";"):
            if t.strip() and t.strip() not in teile:
                teile.append(t.strip())
        f2["kriterium"] = "; ".join(teile)
        if nachweis.strip() and nachweis.strip() not in str(f2.get("nachweis") or ""):
            from . import nachweis_kurz
            f2["nachweis"] = nachweis_kurz.straffen(str(f2.get("nachweis") or "").strip() + "\n" + nachweis.strip())
        f2.setdefault("auch_aus_vorschlag", []).append(iid)
        _speichern(audit_id, vorh["_id"], f2)
        v["status"], v["feststellung_id"], v["doppelt_zu"] = "validiert", vorh["_id"], str(vorh.get("nr") or "")
        _speichern(audit_id, iid, {k: x for k, x in v.items() if not k.startswith("_")})
        if a.get("phase") == "angelegt":
            try:
                audits.sync_all(audit_id)
            except Exception:
                pass
        return {"ok": True, "id": vorh["_id"], "zusammengefuehrt_mit": str(vorh.get("nr") or "")}
    daten = {"nr": str(nr), "einstufung": einst, "standard": std, "kriterium": nb, "bereich": bereich,
             "sachverhalt": sv, "nachweis": nachweis, "aus_vorschlag": iid}
    if v.get("modus") == "audittrail":
        # Ben (16.12.2026): wie im Dialog – übernommener Text in „Mein Text“, KI-Fassung gemäß Prompt der Einstufung
        daten["rohtext"] = sv
        if ki.status(f"feststellung_{einst}").get("bereit"):
            try:
                daten["sachverhalt"] = ki.formulieren("feststellung", sv, {"einstufung": einst, "normbezug": nb, "bereich": bereich}, audit_id)
            except ki.KiFehler as e:
                daten["ki_hinweis"] = f"KI-Formulierung nicht möglich: {e}"
        else:
            daten["ki_hinweis"] = "Keine KI für diese Einstufung gewählt – Sachverhalt = übernommener Text."
    res = post_item(h, {"art": "feststellung", "daten": daten}, {}, audit_id)
    v["status"], v["feststellung_id"] = "validiert", res.get("id")
    _speichern(audit_id, iid, {k: x for k, x in v.items() if not k.startswith("_")})
    return res


# ------------------------------------------------------------------ Screenshots den Sessions zuordnen

def aufnahmezeit(d: dict):
    """Aufnahmezeitpunkt eines Screenshots: aus dem Dateinamen (macOS „Bildschirmfoto 2026-12-14 um 09.15.02“,
    „Screenshot 2026-12-14-09-15-02“), sonst gemerkte Aufnahmezeit (Dateidatum), sonst Zeitpunkt der Ablage."""
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})\D{1,6}?(\d{1,2})[.:\-](\d{2})[.:\-](\d{2})", str(d.get("name") or ""))
    try:
        if m:
            return datetime(*[int(x) for x in m.groups()])
        for k in ("aufnahme", "abgelegt"):
            if d.get(k):
                return datetime.fromisoformat(str(d[k])[:19])
    except ValueError:
        pass
    return None


def _session_zur_zeit(zeit, ss: list[dict], mein: str = "") -> str:
    if not zeit:
        return ""
    treffer = []
    for s in ss[1:]:
        t = wordsync.parse_date(str(s.get("datum") or ""))
        m = re.match(r"(\d{1,2})[:.](\d{2})\s*[–-]\s*(\d{1,2})[:.](\d{2})", s.get("zeit") or "")
        if not t or not m or (t.date() if hasattr(t, "hour") else t) != zeit.date():
            continue
        von = zeit.replace(hour=int(m[1]), minute=int(m[2]), second=0)
        bis = zeit.replace(hour=int(m[3]), minute=int(m[4]), second=59)
        if von <= zeit <= bis:
            treffer.append(s)
    if not treffer:
        return ""
    eigene = [s for s in treffer if mein and mein in s.get("kuerzel", [])]   # parallele Sessions: die eigene
    return (eigene or treffer)[0]["id"]


def screenshots_zuordnen(audit_id: str) -> dict:
    """Screenshots ohne bewusst gewählte Session nach Aufnahmezeit (Auditplan) bzw. Thema den Sessions zuordnen."""
    a = audits.get_audit(audit_id)
    ss = sessions(audit_id, a["stammdaten"])
    team = planung._auditoren_kz(a["stammdaten"])
    ich = str(config.load().get("ich") or "").strip()
    mein = next((k for n, k in team if n == ich), team[0][1] if team else "")
    n = 0
    for d in _items(audit_id, "eigendatei"):
        if d.get("art") != "screenshot" or _session_von_hand(d):
            continue
        zsid = _session_zur_zeit(aufnahmezeit(d), ss, mein)
        if d.get("session_quelle") == "ki":
            ids = _eindeutig([zsid] + screenshot_sessions(d))
            if ids and (ids != (d.get("sessionen") or []) or ids[0] != d.get("session") or d.get("session_zeit") != zsid):
                d["session"], d["sessionen"], d["session_zeit"] = ids[0], ids, zsid
                _speichern(audit_id, d["_id"], _ohne_id(d))
                dokumente_eintragen(audit_id, d["_id"])
                n += 1
            continue
        sid = zsid or (_session_raten(d.get("thema") or "", ss) if d.get("thema") else "")
        if sid and (sid != d.get("session") or d.get("sessionen") != [sid]):
            d["session"], d["sessionen"], d["session_zeit"] = sid, [sid], zsid
            _speichern(audit_id, d["_id"], _ohne_id(d))
            n += 1
    if n:
        _auditkopien(audit_id)
    return {"zugeordnet": n}


# ------------------------------------------------------------------ Konsolidieren

def _aehnlich(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, re.sub(r"\W+", " ", a.lower()), re.sub(r"\W+", " ", b.lower())).ratio()


def _bei_aufnahme_doppelt(audit_id: str, neu: dict) -> bool:
    """Neue mögliche Feststellung schon erfasst? Offener Vorschlag → Beleg/Nachweis dort ergänzen; übernommener Vorschlag
    oder vorhandene Feststellung → nicht noch einmal aufnehmen (Ben, 17.12.2026)."""
    for f in _items(audit_id, "feststellung"):
        if dubletten.eintraege_doppelt(neu, f, streng=True):
            return True
    for v in _items(audit_id, "vorschlag"):
        if v.get("status") == "zusammengefasst" or not dubletten.eintraege_doppelt(neu, v, streng=True):
            continue
        if v.get("status") == "offen":
            v2 = _ohne_id(v)
            for k in ("beleg", "nachweis"):
                t = str(neu.get(k) or "").strip()
                if t and t not in str(v2.get(k) or ""):
                    v2[k] = (str(v2.get(k) or "").strip() + "\n" + t).strip()
            if neu.get("quelle_name") and neu["quelle_name"] not in str(v2.get("quelle_name") or ""):
                v2["quelle_name"] = ", ".join(x for x in (v2.get("quelle_name"), neu["quelle_name"]) if x)
            _speichern(audit_id, v["_id"], v2)
        return True
    return False


def vorschlaege_entdoppeln(audit_id: str) -> int:
    """Offene mögliche Feststellungen, die schon als Feststellung oder als früherer offener Vorschlag erfasst sind,
    als „zusammengefasst“ ausblenden (bleiben unter „zusammengeführte Einzel-Feststellungen“ sichtbar)."""
    fs = _items(audit_id, "feststellung")
    offen = sorted([v for v in _items(audit_id, "vorschlag") if v.get("status") == "offen" and str(v.get("sachverhalt") or "").strip()],
                   key=lambda v: v["_id"])
    behalten, n = [], 0
    for v in offen:
        ziel_f = next((f for f in fs if dubletten.eintraege_doppelt(v, f, streng=True)), None)
        ziel_v = None if ziel_f else next((w for w in behalten if dubletten.eintraege_doppelt(v, w, streng=True)), None)
        if not ziel_f and not ziel_v:
            behalten.append(v)
            continue
        v2 = _ohne_id(v)
        v2["status"] = "zusammengefasst"
        if ziel_f:
            v2["doppelt_zu"] = f"Feststellung {ziel_f.get('nr') or ''}".strip()
        else:
            v2["zusammengefasst_in"] = ziel_v["_id"]
            w2 = _ohne_id(ziel_v)
            for k in ("beleg", "nachweis"):
                t = str(v.get(k) or "").strip()
                if t and t not in str(w2.get(k) or ""):
                    w2[k] = (str(w2.get(k) or "").strip() + "\n" + t).strip()
            _speichern(audit_id, ziel_v["_id"], w2)
            ziel_v.update(w2)
        _speichern(audit_id, v["_id"], v2)
        n += 1
    return n


def _keine_neue_positive(e: str, quellen: list[dict], einst: list[str]) -> str:
    """Zusammenführen darf keine positive Feststellung erzeugen, wenn nicht alle Quellen positiv waren (Ben, 15.12.2026):
    dann gilt die schwerste Einstufung der Quellen."""
    if not ki.ist_positiv(e) or all(ki.ist_positiv(q.get("einstufung")) for q in quellen):
        return e
    rang = {x: i for i, x in enumerate(einst)}
    andere = [q.get("einstufung") for q in quellen if not ki.ist_positiv(q.get("einstufung"))]
    return min(andere, key=lambda x: rang.get(x, 99)) if andere else e


def konsolidieren(audit_id: str, nur_feststellungen: bool = False) -> dict:
    """Vorschlag zur Konsolidierung (wird erst nach Bestätigung übernommen). Mit `nur_feststellungen` (Ben, 14.12.2026):
    nur die nicht validierten möglichen Feststellungen zusammenführen – eigener Prompt „vorschlaege_konsolidieren“."""
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    ss = sessions(audit_id, sd)
    offen = [v for v in _items(audit_id, "vorschlag") if v.get("status") == "offen"]
    notizen = {n.get("session"): n for n in _items(audit_id, "eigennotiz")}
    einst = bericht.einstufungen(a["stammdaten"])
    if nur_feststellungen:
        st = ki.status("vorschlaege_konsolidieren")
        if len(offen) < 2:
            return {"modus": st["anbieter"], "sessions": [], "feststellungen": [],
                    "hinweis": "Es gibt weniger als zwei nicht validierte Feststellungen."}
        if st["bereit"]:
            gueltig = {s["id"]: s["label"] for s in ss}
            eingabe_f = [{"id": v["_id"], "sachverhalt": v.get("sachverhalt"), "einstufung": v.get("einstufung"),
                          "normbezug": v.get("normbezug"), "session": v.get("session"),
                          "session_thema": gueltig.get(v.get("session"), "")} for v in offen]
            try:
                r = ki.vorschlaege_konsolidieren(eingabe_f, einst, audit_id)
            except ki.KiFehler as e:
                raise audits.Fehler(str(e))
            nach_id = {v["_id"]: v for v in offen}
            f_neu, benutzt = [], set()
            for x in r.get("feststellungen") or []:
                ids = [int(i) for i in (x.get("ids") or []) if str(i).isdigit() and int(i) in nach_id and int(i) not in benutzt]
                text = str(x.get("sachverhalt") or "").strip()
                if not ids or not text:
                    continue
                benutzt.update(ids)
                if len(ids) == 1 and text == str(nach_id[ids[0]].get("sachverhalt") or "").strip():
                    continue   # unverändert
                sess = x.get("session") if x.get("session") in gueltig else nach_id[ids[0]].get("session", "")
                f_neu.append({"ids": ids, "sachverhalt": text, "einstufung": _keine_neue_positive(_einstufung(x.get("einstufung"), einst), [nach_id[i] for i in ids], einst),
                              "normbezug": str(x.get("normbezug") or ""), "session": sess})
            return {"modus": st["anbieter"], "sessions": [], "feststellungen": f_neu}
    st = ki.status("notizen_konsolidieren")
    if st["bereit"] and not nur_feststellungen:
        voll = lambda sid: "\n\n".join(t for t in [notizen.get(sid, {}).get("notiz", "").strip()] +
                                        transkript_teile(notizen.get(sid, {})) if t)
        eingabe_s = [{"id": s["id"], "session": s["label"], "notiz": voll(s["id"])} for s in ss if voll(s["id"]) or s["id"] != ALLGEMEIN]
        eingabe_f = [{"id": v["_id"], "sachverhalt": v.get("sachverhalt"), "einstufung": v.get("einstufung"),
                      "normbezug": v.get("normbezug"), "session": v.get("session")} for v in offen]
        try:
            r = ki.konsolidieren(eingabe_s, eingabe_f, einst, audit_id)
        except ki.KiFehler as e:
            raise audits.Fehler(str(e))
        gueltig = {s["id"] for s in ss}
        s_neu = []
        for x in r.get("sessions") or []:
            if not isinstance(x, dict) or x.get("id") not in gueltig:
                continue
            alt = voll(x["id"])
            neu = str(x.get("notiz") or "").strip()
            if neu and neu != alt.strip():
                s_neu.append({"id": x["id"], "label": next(s["label"] for s in ss if s["id"] == x["id"]), "alt": alt, "neu": neu})
        ids_ok = {v["_id"] for v in offen}
        f_neu = []
        for x in r.get("feststellungen") or []:
            ids = [int(i) for i in (x.get("ids") or []) if str(i).isdigit() and int(i) in ids_ok]
            if not ids or not str(x.get("sachverhalt") or "").strip():
                continue
            f_neu.append({"ids": ids, "sachverhalt": str(x["sachverhalt"]).strip(),
                          "einstufung": _keine_neue_positive(_einstufung(x.get("einstufung"), einst), [v for v in offen if v["_id"] in ids], einst),
                          "normbezug": str(x.get("normbezug") or ""), "session": x.get("session") if x.get("session") in gueltig else ""})
        return {"modus": st["anbieter"], "sessions": s_neu, "feststellungen": f_neu}
    # ohne KI: doppelte/ähnliche Feststellungen zusammenfassen
    gruppen, rest = [], list(offen)
    while rest:
        v = rest.pop(0)
        g = [v] + [w for w in rest if dubletten.eintraege_doppelt(v, w)]
        rest = [w for w in rest if w not in g]
        if len(g) > 1:
            rang = {e: i for i, e in enumerate(einst)}
            haupt = min(g, key=lambda x: rang.get(x.get("einstufung"), 99))
            gruppen.append({"ids": [x["_id"] for x in g], "sachverhalt": max((x.get("sachverhalt", "") for x in g), key=len),
                            "einstufung": haupt.get("einstufung", ""), "normbezug": "; ".join(dict.fromkeys(x.get("normbezug", "") for x in g if x.get("normbezug"))),
                            "session": haupt.get("session", "")})
    return {"modus": "stichwort", "sessions": [], "feststellungen": gruppen,
            "hinweis": "Ohne KI werden nur sehr ähnliche Feststellungen zusammengefasst; die Notizen bleiben unverändert."}


def konsolidierung_uebernehmen(audit_id: str, daten: dict) -> dict:
    audits.get_audit(audit_id)
    notizen = {n.get("session"): n for n in _items(audit_id, "eigennotiz")}
    n_s = n_f = 0
    for x in daten.get("sessions") or []:
        sid, neu = str(x.get("id") or ""), str(x.get("neu") or "")
        if not sid or not neu:
            continue
        n = notizen.get(sid)
        if n:
            d = _ohne_id(n)
            d.setdefault("frueher", []).append({"notiz": d.get("notiz", ""), "aus_transkripten": d.get("aus_transkripten") or [],
                                                "bis": db.now()})  # alte Fassung bleibt erhalten
            d["notiz"], d["aus_transkripten"] = neu, []
            _speichern(audit_id, n["_id"], d)
        else:
            _neu(audit_id, "eigennotiz", {"session": sid, "notiz": neu, "dokumente": ""})
        n_s += 1
    for x in daten.get("feststellungen") or []:
        ids = [int(i) for i in x.get("ids") or []]
        alte = [v for v in _items(audit_id, "vorschlag") if v["_id"] in ids and v.get("status") == "offen"]
        if not alte:
            continue
        neu_id = _neu(audit_id, "vorschlag", {"sachverhalt": str(x.get("sachverhalt") or ""), "einstufung": str(x.get("einstufung") or ""),
                                             "normbezug": str(x.get("normbezug") or ""), "session": str(x.get("session") or alte[0].get("session") or ""),
                                             "beleg": "\n".join(v.get("beleg", "") for v in alte if v.get("beleg")),
                                             "quelle_name": ", ".join(dict.fromkeys(v.get("quelle_name", "") for v in alte if v.get("quelle_name"))),
                                             "status": "offen", "konsolidiert_aus": ids})
        for v in alte:  # zusammengefasste bleiben gespeichert (ausgeblendet)
            v2 = _ohne_id(v)
            v2["status"], v2["zusammengefasst_in"] = "zusammengefasst", neu_id
            _speichern(audit_id, v["_id"], v2)
        n_f += 1
    return {"ok": True, "sessions": n_s, "feststellungen": n_f}
