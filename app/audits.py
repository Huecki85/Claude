"""Fachlogik: Audits, Stammdaten, Vollständigkeit, Vorlagen, Ordneranlage, Dokumente,
Synchronisierung. Alle Funktionen arbeiten immer mit genau einer audit_id."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import date, datetime
from pathlib import Path

from . import bericht, feldberechnung, config, db, dokfelder, dqs, planung, standorte, wordsync, teamfelder, zusatzaufwand, zweisprachig

MANAGED_DIR = ".auditmanager"
TEMPLATE_SUFFIXES = {".docx", ".dotx", ".doc", ".dot", ".docm", ".xlsx", ".xls", ".xlsm",
                     ".pdf", ".pptx", ".txt", ".md", ".odt", ".rtf"}
_audit_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


class Fehler(Exception):
    """Fachlicher Fehler mit verständlicher Meldung (HTTP 400/409)."""

    def __init__(self, msg: str, status: int = 400, details=None):
        super().__init__(msg)
        self.status = status
        self.details = details


def audit_lock(audit_id: str) -> threading.RLock:
    with _locks_guard:
        return _audit_locks.setdefault(audit_id, threading.RLock())


# ============================================================ Hilfen

def cfg() -> dict:
    return config.load()


def fields() -> dict[str, dict]:
    return {f["key"]: f for f in config.field_defs()}


def is_empty(field: dict, value) -> bool:
    if field.get("typ") == "checkbox":
        return False
    if isinstance(value, dict):   # Geltungsbereich in weiteren Sprachen / je Standort
        return not value.get("sprachen") and not value.get("je_standort")
    if value is None:
        return True
    s = str(value).strip()
    return s == "" or s in field.get("leerwerte", [])


def safe_name(s: str, maxlen: int = 80) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", str(s or "")).strip().strip(".")
    s = re.sub(r"\s+", " ", s)
    return (s[:maxlen].strip() or "Unbenannt")


def audit_year(sd: dict) -> str:
    d = wordsync.parse_date(str(sd.get("Von") or ""))
    return str(d.year) if d else str(date.today().year)


# Bei neuen Rechenregeln erhöhen, damit bestehende Dokumente einmal neu durchgerechnet werden
NA_TEXT = "n.A."
SYNC_VERSION = "19"  # 18.12.2026: CF33 bei Remote-Zeit automatisch ausfüllen; davor 17.12.2026 abends: n.A.-Felder stehen als „n.A.“ in Word; davor 17.12.2026: Geltungsbereich in weiteren Sprachen/je Standort (A00F261); davor 15.12.2026: zweisprachige Dokumente; davor: Anlage Zusatzaufwand (Felder, Kopfzeile Audits (ZA)/Stand); vorher: 14.12.2026: Remote-Anteil aus der Auditplanung in den Auditbericht


def _standort_teile(v) -> list[str]:
    return [t.strip() for t in re.split(r"[,;\n]", str(v or "")) if t.strip()]


def standorte_aus_text(sd: dict, geaendert: bool) -> bool:
    """Mehrere Standorte, durch Komma getrennt im Feld „Standort“ (z. B. „Hamburg, Norden, Rendsburg“),
    werden zu Einträgen der Standortliste – daraus entstehen die Zeilen, Karteikarten usw. in den Dokumenten."""
    v = sd.get("Standort") or ""
    teile = _standort_teile(v)
    alt = standorte.liste(sd)
    altlast = not alt and not any(re.search(r"\d", t) for t in teile)  # früher eingegeben, keine Anschrift
    anschrift = any(re.match(r"^\d{4,5}\b", t) for t in teile)  # „…, 12345 Ort“ ist eine Anschrift
    if len(teile) < 2 or anschrift or not (geaendert or altlast) or v in [standorte.anzeige(x) for x in alt]:
        return False
    vorhanden = {x.get("name"): x for x in alt}
    sd["Standorte"] = standorte.bereinigen([vorhanden.get(t) or {"name": t} for t in teile])
    sd["Standort"] = ""  # wird aus dem ersten Listeneintrag neu gebildet
    return True


def daten_ok(sd: dict) -> bool:
    """Von/Bis gültig (Von ≤ Bis), ebenso die Daten je Standort – dann entfällt der rote Hinweis in A00F200."""
    paare = [(sd.get("Von"), sd.get("Bis"))]
    for s_ in standorte.liste(sd):
        if s_.get("von") or s_.get("bis"):
            paare.append((s_.get("von") or sd.get("Von"), s_.get("bis") or sd.get("Bis")))
    for v, b in paare:
        dv, db_ = wordsync.parse_date(str(v or "")), wordsync.parse_date(str(b or ""))
        if not dv or not db_ or dv > db_ or dv.year >= 2100 or db_.year <= 2000:
            return False
    return True


def suggested_name(sd: dict) -> str:
    """Auditname = Name der Organisation."""
    return (sd.get("Organisation") or "").strip()


def apply_prefill(old: dict, sd: dict) -> list[str]:
    """Auditname aus Organisation; gemeinsame Angaben in die Felder je Standard vorausfüllen.
    Ein Feld je Standard wird nur gesetzt, wenn es leer ist oder noch den bisher
    übernommenen Wert enthält – manuelle Änderungen bleiben erhalten."""
    changed = []
    fmap = fields()
    # Ausgabestand ohne führenden Doppelpunkt (die Vorlage setzt „Standard : Stand“ selbst zusammen)
    for i in range(1, 5):
        v = sd.get(f"Stand{i}")
        if isinstance(v, str) and v.lstrip().startswith(":"):
            sd[f"Stand{i}"] = v.lstrip().lstrip(":").strip()
            changed.append(f"Stand{i}")
    # Aus der Standortliste: erster Standort und Anzahl (nur, wenn leer oder noch automatisch gesetzt)
    # Ben, 14.12.2026: „Auditierte(r) Standort(e)“ ist bei vorhandener Liste immer der Sitz der Organisation
    alt_abl = standorte.ableitungen(old)
    for k, v in standorte.ableitungen(sd).items():
        if k in fmap and (k == "Standort" or is_empty(fmap[k], sd.get(k)) or str(sd.get(k, "")) == str(alt_abl.get(k, ""))) \
                and str(sd.get(k, "")) != v:
            sd[k] = v
            changed.append(k)
    # Ben (17.12.2026): Anzahl Standorte je Standard aus den Haken „relevant für“ (eigene Werte bleiben)
    alt_n = standorte.anzahl_je_standard(old)
    for k, v in standorte.anzahl_je_standard(sd).items():
        cur = str(sd.get(k, "") or "")
        if k in fmap and cur != v and (is_empty(fmap[k], sd.get(k)) or cur == str(alt_n.get(k, ""))
                                        or cur == str(old.get("Vorgabe_nStandorte", "") or "")):
            sd[k] = v
            changed.append(k)
    # Ausgabestand je Standard vorschlagen (nur wenn leer oder noch der Vorschlag des alten Standards)
    ausg = {k: v for k, v in cfg().get("standard_ausgaben", {}).items() if not k.startswith("_")}
    for i in range(1, 5):
        tgt = f"Stand{i}"
        if tgt not in fmap:
            continue
        neu, alt = ausg.get(sd.get(f"Standard{i}") or "", ""), ausg.get(old.get(f"Standard{i}") or "", "")
        cur = str(sd.get(tgt) or "")
        if neu and cur != neu and (is_empty(fmap[tgt], cur) or (alt and cur == alt)):
            sd[tgt] = neu
            changed.append(tgt)
    name = suggested_name(sd)
    if sd.get("Auditname", "") != name:
        sd["Auditname"] = name
        changed.append("Auditname")
    for src, pattern in cfg().get("vorausfuellen", {}).items():
        new_v = sd.get(src, "")
        old_v = old.get(src, "")
        if src in fmap and is_empty(fmap[src], new_v):
            new_v = ""
        for i in range(1, 5):
            std = sd.get(f"Standard{i}")
            if i > 1 and (not std or std == "---"):
                continue
            tgt = pattern.format(i=i)
            if tgt not in fmap:
                continue
            cur = sd.get(tgt, "")
            if is_empty(fmap[tgt], cur) or str(cur) == str(old_v) or (str(cur) == str(new_v)):
                if str(cur or "") != str(new_v or "") and new_v != "":
                    sd[tgt] = new_v
                    changed.append(tgt)
    return changed


def stammdaten_hash(sd: dict) -> str:
    return hashlib.sha256(json.dumps(sd, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def get_audit(audit_id: str) -> dict:
    row = db.audit_row(audit_id)
    if row is None:
        raise Fehler("Audit nicht gefunden.", 404)
    a = db.audit_dict(row)
    if a.get("folder") and not Path(a["folder"]).exists():
        neu = ordner_wiederfinden(a)
        if neu:
            a["folder"] = str(neu)
    return a


def ordner_wiederfinden(a: dict) -> Path | None:
    """Ben (16.12.2026): Der Auditordner wurde im Finder umbenannt oder verschoben. Gesucht wird der Ordner mit der
    Kennung dieses Audits (.auditmanager/audit-id) im bisherigen Kundenordner und in der Auditablage (zwei Ebenen).
    Bei genau einem Treffer wird der neue Pfad gemerkt (protokolliert); an den Dateien ändert sich nichts."""
    alt = Path(a["folder"])
    orte = [alt.parent]
    try:
        root = config.expand(cfg()["audit_ablage"])
        orte += [root] + [d for d in root.iterdir() if d.is_dir()]
    except (OSError, KeyError, TypeError):
        pass
    treffer = []
    for ort in orte:
        try:
            kinder = [d for d in ort.iterdir() if d.is_dir()]
        except OSError:
            continue
        for d in kinder:
            m = d / MANAGED_DIR / "audit-id"
            try:
                if m.is_file() and m.read_text(encoding="utf-8").strip() == a["id"] and d not in treffer:
                    treffer.append(d)
            except OSError:
                continue
    if len(treffer) != 1:
        return None
    neu = treffer[0]
    with db.tx() as con:
        con.execute("UPDATE audits SET folder=?, updated_at=? WHERE id=?", (str(neu), db.now(), a["id"]))
        db.log(con, a["id"], "Auditordner wiedergefunden", f"{alt} → {neu} (im Finder umbenannt oder verschoben)")
    return neu


VORHERIGE_AUDITS = "Vorherige Audits"   # Ordner für Unterlagen früherer Audits (app/vorheriges_audit.py, Ben 18.12.2026)


def audit_folder(a: dict) -> Path | None:
    return Path(a["folder"]) if a.get("folder") else None


def inside(base: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def write_snapshot(audit_id: str) -> None:
    """Nachvollziehbare Kopie der App-Daten im Auditordner (.auditmanager/audit.json)."""
    a = get_audit(audit_id)
    folder = audit_folder(a)
    if not folder or not folder.exists():
        return
    items = [dict(r) for r in db.conn().execute(
        "SELECT kind, data, created_at, updated_at FROM items WHERE audit_id=? ORDER BY kind, position, id",
        (audit_id,))]
    for it in items:
        it["data"] = db.pj(it["data"], {})
    snap = {"audit_id": a["id"], "stand": db.now(), "status": a["status"], "phase": a["phase"], "zertstelle": a.get("zertstelle") or "TNC",
            "stammdaten": a["stammdaten"], "quellen": a["quellen"], "eintraege": items}
    target = folder / MANAGED_DIR / "audit.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, target)


# ============================================================ Audits

def list_audits(suche: str = "", status: str = "", archiv: bool = False) -> list[dict]:
    rows = db.conn().execute("SELECT * FROM audits WHERE archived=? AND COALESCE(art,'audit')!='transfer' "
                             "ORDER BY updated_at DESC", (1 if archiv else 0,)).fetchall()
    out = []
    s = suche.lower().strip()
    for r in rows:
        a = db.audit_dict(r)
        if a["phase"] == "angelegt" and not archiv:
            try:
                if status_automatik(a["id"]):
                    a = get_audit(a["id"])
            except Exception as e:
                print(f"Statusautomatik {a['id']}: {e}")
        sd = a["stammdaten"]
        entry = {
            "id": a["id"], "organisation": sd.get("Organisation") or "", "auditname": sd.get("Auditname") or "",
            "von": sd.get("Von") or "", "bis": sd.get("Bis") or "", "standard": sd.get("Standard1") or "",
            "za": sd.get("ZA1") or "", "status": a["status"], "phase": a["phase"],
            "updated_at": a["updated_at"], "folder": a["folder"], "zertstelle": a.get("zertstelle") or "TNC",
            "art": a.get("art") or "audit", "variante": a.get("variante") or "",
        }
        hay = " ".join(str(v) for v in entry.values()).lower()
        if s and s not in hay:
            continue
        if status and a["status"] != status:
            continue
        pend = db.conn().execute("SELECT COUNT(*) FROM pending WHERE audit_id=? AND resolved_at IS NULL",
                                 (a["id"],)).fetchone()[0]
        entry["offene_pruefungen"] = pend
        out.append(entry)
    return out


ZERTSTELLEN = ("TNC", "DQS")


def set_zertstelle(audit_id: str, stelle: str) -> dict:
    """Zertifizierungsstelle des Audits (Ben, 15.12.2026). Ändert nur die Zuordnung, keine Dokumente."""
    if stelle not in ZERTSTELLEN:
        raise Fehler("Unbekannte Zertifizierungsstelle.")
    if (get_audit(audit_id).get("art") or "audit") == "kritis" and stelle != "TNC":
        raise Fehler("KRITIS-Audits gehören zu TNC.")
    with db.tx() as con:
        con.execute("UPDATE audits SET zertstelle=?, updated_at=? WHERE id=?", (stelle, db.now(), audit_id))
        db.log(con, audit_id, "Zertifizierungsstelle geändert", stelle)
    _finder_tags(audit_id, stelle_wechsel=True)
    return get_audit(audit_id)


def _finder_tags(audit_id: str, stelle_wechsel: bool = False) -> None:
    """Finder-Tag der Zertifizierungsstelle auf Auditordner und Dokumente (Ben, 19.12.2026)."""
    try:
        from . import finder_tags
        finder_tags.audit_taggen(audit_id, stelle_wechsel=stelle_wechsel)
    except Exception as e:  # nie die eigentliche Arbeit blockieren
        print(f"Finder-Tags: {e}")


def create_draft(zertstelle: str = "TNC", organisation: str = "", jahr: str = "", vorlage_id: str = "",
                 art: str = "audit", variante: str = "") -> dict:
    """Neuer Entwurf. Aus der Startmaske (Ben, 18.12.2026) auch für ein bestehendes Unternehmen: Organisation und
    Auditjahr vorgegeben, Stammdaten der Organisation aus dessen letztem Audit (unternehmen.vorbelegung)."""
    c = cfg()
    sd = {}
    for f in config.field_defs(c):
        if "vorbelegung" in f:
            sd[f["key"]] = f["vorbelegung"]
    if organisation or vorlage_id:
        from . import unternehmen
        sd.update(unternehmen.vorbelegung(organisation, vorlage_id))
    jahr = str(jahr or "").strip()
    if not re.fullmatch(r"\d{4}", jahr):
        jahr = ""
    from . import kritis
    if art == kritis.ART:   # KRITIS-Audit (Ben, 18.12.2026): gehört zu TNC, Prüfumfang KRITIS/SzA/KRITIS + SzA
        zertstelle = "TNC"
        variante = variante if variante in kritis.UMFAENGE else kritis.STANDARD_UMFANG
    else:
        art, variante = "audit", ""
    aid = db.new_id()
    with db.tx() as con:
        con.execute("INSERT INTO audits(id, created_at, updated_at, phase, status, stammdaten, zertstelle, jahr, art, variante) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (aid, db.now(), db.now(), "entwurf", "Entwurf", db.j(sd),
                     zertstelle if zertstelle in ZERTSTELLEN else "TNC", jahr, art, variante))
        db.log(con, aid, "Audit-Entwurf angelegt" if art != kritis.ART else f"KRITIS-Audit-Entwurf angelegt ({kritis.UMFAENGE[variante]})",
               f"{sd.get('Organisation', '')} {jahr}".strip())
    if art == kritis.ART:
        kritis.vorauswahl(aid)
    return get_audit(aid)


def set_status(audit_id: str, status: str) -> dict:
    a = get_audit(audit_id)
    if status not in (cfg().get("listen") or {}).get("auditstatus", STATUS_FOLGE):
        raise Fehler(f"Unbekannter Status „{status}“.")
    if a["phase"] != "angelegt" and status not in ("Entwurf", "Stammdaten bestätigt") and (a.get("art") or "audit") != "transfer":
        raise Fehler("Der Bearbeitungsstatus kann erst nach dem Anlegen des Audits frei gesetzt werden.")
    with db.tx() as con:
        con.execute("UPDATE audits SET status=?, updated_at=? WHERE id=?", (status, db.now(), audit_id))
        db.log(con, audit_id, "Status geändert", status)
    return get_audit(audit_id)


# ------------------------------------------------------------------ Status automatisch weiterschalten (Ben, 15.12.2026)
#   Entwurf → Stammdaten bestätigt: beim Bestätigen (confirm)
#   → Angelegt: Knopf „Auditplanung abgeschlossen“ (planung_abgeschlossen)
#   → In Durchführung: ab dem ersten Audittag (Von), → Bericht in Arbeit: nach dem letzten (Bis)
#   → Abgeschlossen: wenn die Workflow-Doku erzeugt ist (zusammenfassung._workflow_lauf)
# Jeder automatische Schritt geschieht je Audit nur einmal – eine spätere Handauswahl bleibt also stehen.
STATUS_FOLGE = ["Entwurf", "Stammdaten bestätigt", "Angelegt", "In Durchführung", "Bericht in Arbeit", "Abgeschlossen"]


def _status_rang(status: str) -> int:
    return STATUS_FOLGE.index(status) if status in STATUS_FOLGE else -1


def _automatik_erledigt(audit_id: str) -> tuple:
    row = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind='statusautomatik' ORDER BY id LIMIT 1",
                            (audit_id,)).fetchone()
    if not row:
        return None, set()
    return row["id"], set((db.pj(row["data"]) or {}).get("erledigt") or [])


def _automatik_merken(audit_id: str, schritt: str) -> None:
    iid, erledigt = _automatik_erledigt(audit_id)
    erledigt.add(schritt)
    data = db.j({"erledigt": sorted(erledigt)})
    with db.tx() as con:
        if iid:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (data, db.now(), iid, audit_id))
        else:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, "statusautomatik", data, 0, db.now(), db.now()))


def _status_setzen_auto(audit_id: str, status: str, grund: str) -> None:
    with db.tx() as con:
        con.execute("UPDATE audits SET status=?, updated_at=? WHERE id=?", (status, db.now(), audit_id))
        db.log(con, audit_id, "Status automatisch geändert", f"{status} ({grund})")


def status_automatik(audit_id: str, heute=None) -> bool:
    """Status nach den Auditterminen weiterschalten (nur vorwärts, jeder Schritt nur einmal). True = geändert."""
    a = get_audit(audit_id)
    if a["phase"] != "angelegt" or a.get("archived"):
        return False
    sd = a["stammdaten"]
    von, bis = wordsync.parse_date(str(sd.get("Von") or "")), wordsync.parse_date(str(sd.get("Bis") or sd.get("Von") or ""))
    if not von:
        return False
    heute = heute or date.today()
    von = von.date() if hasattr(von, "hour") else von
    bis = (bis.date() if hasattr(bis, "hour") else bis) if bis else von
    _, erledigt = _automatik_erledigt(audit_id)
    rang = _status_rang(a["status"])
    geaendert = False
    if heute > bis and "bericht" not in erledigt:
        if 0 < rang < _status_rang("Bericht in Arbeit"):
            _status_setzen_auto(audit_id, "Bericht in Arbeit", f"Auditzeitraum endete am {bis:%d.%m.%Y}")
            geaendert = True
        _automatik_merken(audit_id, "bericht")
        _automatik_merken(audit_id, "durchfuehrung")
    elif von <= heute <= bis and "durchfuehrung" not in erledigt:
        if 0 < rang < _status_rang("In Durchführung"):
            _status_setzen_auto(audit_id, "In Durchführung", f"erster Audittag {von:%d.%m.%Y}")
            geaendert = True
        _automatik_merken(audit_id, "durchfuehrung")
    return geaendert


def planung_abgeschlossen(audit_id: str) -> dict:
    """Knopf „Auditplanung abgeschlossen“: Status „Angelegt“, danach greift die Terminautomatik."""
    a = get_audit(audit_id)
    if a["phase"] != "angelegt":
        raise Fehler("Erst den Auditordner anlegen, dann die Auditplanung abschließen.")
    with db.tx() as con:
        con.execute("UPDATE audits SET status='Angelegt', updated_at=? WHERE id=?", (db.now(), audit_id))
        db.log(con, audit_id, "Auditplanung abgeschlossen", "Status: Angelegt")
    status_automatik(audit_id)
    return get_audit(audit_id)


def workflow_abgeschlossen(audit_id: str) -> None:
    a = get_audit(audit_id)
    if a["phase"] == "angelegt" and a["status"] != "Abgeschlossen":
        _status_setzen_auto(audit_id, "Abgeschlossen", "Workflow-Doku erzeugt")


def set_archived(audit_id: str, archived: bool) -> dict:
    get_audit(audit_id)
    with db.tx() as con:
        con.execute("UPDATE audits SET archived=?, updated_at=? WHERE id=?", (1 if archived else 0, db.now(), audit_id))
        db.log(con, audit_id, "Archiviert" if archived else "Aus Archiv geholt")
    return get_audit(audit_id)


def delete_draft(audit_id: str) -> None:
    """Früher nur Entwürfe; seit 14.12.2026 (Ben) löscht ✕ in der Übersicht jedes Audit samt seinem Ordner."""
    loeschen(audit_id)


PAPIERKORB = "papierkorb"
DATEN_JE_AUDIT = ("eigene", "abrechnung", "bnetza")   # Datenordner/<art>/<audit_id>


def _frei(ziel_dir: Path, name: str) -> Path:
    ziel, i = ziel_dir / name, 2
    while ziel.exists():
        ziel = ziel_dir / f"{name} ({i})"
        i += 1
    return ziel


def in_papierkorb(p: Path) -> str:
    """Ordner wiederherstellbar entfernen: auf dem Mac in den Papierkorb (Finder, mit „Zurücklegen“),
    sonst bzw. wenn das nicht geht in den Papierkorb des Datenordners. Gibt den Ort zurück."""
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["osascript", "-e",
                                f'tell application "Finder" to delete (POSIX file {json.dumps(str(p))} as alias)'],
                               capture_output=True, timeout=60)
            if r.returncode == 0 and not p.exists():
                return "Papierkorb"
        except Exception:
            pass
        try:
            ziel = _frei(Path.home() / ".Trash", p.name)
            shutil.move(str(p), str(ziel))
            return "Papierkorb"
        except Exception:
            pass
    ziel_dir = config.data_dir() / PAPIERKORB
    ziel_dir.mkdir(parents=True, exist_ok=True)
    ziel = _frei(ziel_dir, p.name)
    shutil.move(str(p), str(ziel))
    return str(ziel)


def _eigener_ordner(folder: Path, audit_id: str) -> bool:
    """Nur einen Ordner entfernen, den die App für genau dieses Audit angelegt hat (Kennung im .auditmanager-Ordner)."""
    marke = folder / MANAGED_DIR / "audit-id"
    try:
        return (folder.is_dir() and len(folder.resolve().parts) >= 4 and marke.is_file()
                and marke.read_text(encoding="utf-8").strip() == audit_id)
    except OSError:
        return False


def loeschen(audit_id: str) -> dict:
    """Audit (bzw. Transferaudit) aus der Liste löschen und den dafür angelegten Ordner entfernen (Ben, 14.12.2026).
    Nach Rückfrage in der Oberfläche. Der Ordner geht wiederherstellbar in den Papierkorb, die App-Daten des Audits
    (eigene Ablagen im Datenordner) in den Papierkorb des Datenordners; ein fremder Ordner bleibt unberührt."""
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        sd = a["stammdaten"]
        name = sd.get("Organisation") or "ohne Organisation"
        folder = audit_folder(a)
        ordner, behalten = "", ""
        if folder and folder.exists():
            if _eigener_ordner(folder, audit_id):
                offen = [x.name[2:] for x in folder.rglob("~$*") if x.is_file()]
                if offen:
                    raise Fehler(f"{offen[0]} ist noch in Word geöffnet – bitte schließen und erneut löschen.", 409)
                try:
                    write_snapshot(audit_id)   # Stand der App-Daten liegt danach im Ordner (.auditmanager/audit.json)
                except Exception:
                    pass
                eltern = folder.parent
                ordner = in_papierkorb(folder)
                try:
                    root = config.expand(cfg()["audit_ablage"]).resolve()
                    if eltern.resolve() != root and eltern.is_dir() and not any(eltern.iterdir()):
                        eltern.rmdir()   # leerer Organisationsordner
                except Exception:
                    pass
            else:
                behalten = str(folder)
        daten = []
        for art in DATEN_JE_AUDIT:
            p = config.data_dir() / art / audit_id
            if p.exists():
                ziel_dir = config.data_dir() / PAPIERKORB / f"{safe_name(name)} - {audit_id}"
                ziel_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(p), str(_frei(ziel_dir, art)))
                daten.append(art)
        with db.tx() as con:
            for t in ("selections", "documents", "items", "pending", "changelog"):
                con.execute(f"DELETE FROM {t} WHERE audit_id=?", (audit_id,))
            con.execute("DELETE FROM audits WHERE id=?", (audit_id,))
        try:
            prot = config.data_dir() / PAPIERKORB / "geloescht.txt"
            prot.parent.mkdir(parents=True, exist_ok=True)
            with open(prot, "a", encoding="utf-8") as fh:
                fh.write(f"{db.now()}\t{audit_id}\t{name}\t{sd.get('Auditname') or a.get('art') or ''}\t"
                         f"Ordner: {ordner or behalten or '-'}\n")
        except Exception:
            pass
    return {"ok": True, "ordner": ordner, "behalten": behalten, "daten": daten}


# ============================================================ Stammdaten

def update_stammdaten(audit_id: str, values: dict, source_confirm: list[str] | None = None,
                      na: dict | None = None) -> dict:
    """Speichert geänderte Stammdatenwerte. Nach dem Anlegen werden die Dokumente
    anschließend synchronisiert (Aufrufer)."""
    fmap = fields()
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        sd = dict(a["stammdaten"])
        quellen = dict(a["quellen"])
        changed = []
        na_alt = list(a.get("na") or [])
        na_set = set(na_alt)
        values = dict(values)
        # „n.A.“ (nicht anwendbar): Feld bleibt leer, gilt aber als bearbeitet
        for k, an in (na or {}).items():
            if k not in fmap or fmap[k].get("typ") in ("checkbox", "standortliste", "optionsgruppe", "geltungsbereich_sprachen") or fmap[k].get("nur_lesen"):
                continue
            if an:
                na_set.add(k)
                values[k] = ""
            else:
                na_set.discard(k)
        for k, v in values.items():
            if k not in fmap:
                continue
            if v not in (None, "", False) and k in na_set and not (na or {}).get(k):
                na_set.discard(k)  # Wert eingetragen -> nicht mehr n.A.
            if fmap[k].get("typ") == "checkbox":
                v = bool(v)
            elif fmap[k].get("typ") == "standortliste":
                v = standorte.ordnen(standorte.bereinigen(v), {**sd, **values})
            elif fmap[k].get("typ") == "geltungsbereich_sprachen":
                from . import geltung
                v = geltung.bereinigen(v)
            elif v is None:
                v = ""
            else:
                v = str(v).strip() if fmap[k].get("typ") != "textarea" else str(v).rstrip()
            if sd.get(k) != v:
                changed.append(k)
                sd[k] = v
                q = quellen.get(k)
                if q and q.get("wert") != v:
                    # Manuell geändert: Herkunft entsprechend kennzeichnen, Konflikt gilt als entschieden
                    quellen[k] = {**q, "manuell": True, "konflikt": False}
        if standorte_aus_text(sd, "Standort" in changed):
            changed.extend(k for k in ("Standorte", "Standort") if k not in changed)
        prefilled = apply_prefill(dict(a["stammdaten"]), sd) if (changed or source_confirm) else []
        for k in [k for k in prefilled if k in na_set]:
            sd[k] = ""  # als n.A. markierte Felder nicht vorausfüllen
            prefilled.remove(k)
        changed.extend(k for k in prefilled if k not in changed)
        for k in source_confirm or []:
            if k in quellen:
                quellen[k] = {**quellen[k], "konflikt": False, "bestaetigt": True}
        na_neu = sorted(na_set)
        if not changed and not source_confirm and na_neu == sorted(na_alt):
            a["geaendert"] = []
            return a
        phase = a["phase"]
        status = a["status"]
        if phase == "angelegt":
            pflicht = set(cfg()["pflichtfelder"])
            emptied = [fmap[k]["label"] for k in changed if k in pflicht and is_empty(fmap[k], sd.get(k))
                       and k not in na_set]
            if emptied:
                raise Fehler("Pflichtfelder dürfen nach dem Anlegen nicht geleert werden: " + ", ".join(emptied))
        elif phase == "bestaetigt" and changed:
            phase, status = "entwurf", "Entwurf"  # erneute Prüfung/Bestätigung nötig
        with db.tx() as con:
            con.execute("UPDATE audits SET stammdaten=?, quellen=?, phase=?, status=?, updated_at=?, na=? WHERE id=?",
                        (db.j(sd), db.j(quellen), phase, status, db.now(), db.j(na_neu), audit_id))
            if na_neu != sorted(na_alt):
                db.log(con, audit_id, "n.A. geändert", ", ".join(
                    f"{fmap[k]['label']}: {'n.A.' if k in na_set else 'wieder anwendbar'}"
                    for k in sorted(set(na_neu) ^ set(na_alt))))
            if changed:
                db.log(con, audit_id, "Stammdaten geändert",
                       ", ".join(f"{fmap[k]['label']}" for k in changed))
            if a["phase"] == "bestaetigt" and phase == "entwurf":
                db.log(con, audit_id, "Bestätigung aufgehoben", "Stammdaten nach Bestätigung geändert")
        res = get_audit(audit_id)
        res["geaendert"] = changed
        return res


def validate(audit_id: str) -> dict:
    a = get_audit(audit_id)
    sd = a["stammdaten"]
    c = cfg()
    fmap = fields()
    fehlend, fehler, warnungen = [], [], []
    na_set = set(a.get("na") or [])
    pflicht = pflichtfelder_fuer(a)
    for k in pflicht:
        f = fmap.get(k)
        if f and is_empty(f, sd.get(k)) and k not in na_set:
            fehlend.append({"feld": k, "label": f["label"], "gruppe": f.get("gruppe", "")})
    for k, q in a["quellen"].items():
        if q.get("konflikt"):
            werte = ", ".join(f"„{x['wert']}“ ({x['datei']})" for x in q.get("alternativen", []))
            fehler.append({"feld": k, "text": f"{fmap.get(k, {}).get('label', k)}: widersprüchliche Angaben in den "
                                              f"Quelldokumenten – bitte gültigen Wert bestätigen. {werte}"})

    def d(key):
        return wordsync.parse_date(str(sd.get(key) or ""))
    if d("Von") and d("Bis") and d("Von") > d("Bis"):
        fehler.append({"feld": "Bis", "text": "Audit bis liegt vor Audit von."})
    if d("Stufe1Von") and d("Stufe1Bis") and d("Stufe1Von") > d("Stufe1Bis"):
        fehler.append({"feld": "Stufe1Bis", "text": "Termin Stufe 1: Ende liegt vor Beginn."})
    for k in fmap:
        if fmap[k].get("typ") == "datum" and sd.get(k) and not is_empty(fmap[k], sd.get(k)) and not d(k):
            fehler.append({"feld": k, "text": f"{fmap[k]['label']}: kein gültiges Datum."})
    for k in ("EMail", "EMailAuditleiter"):
        v = (sd.get(k) or "").strip()
        if v and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
            warnungen.append({"feld": k, "text": f"{fmap[k]['label']}: Format prüfen."})
    if (sd.get("Land") or "").lower() == "deutschland" and sd.get("PLZ") and not re.fullmatch(r"\d{5}", sd["PLZ"]):
        warnungen.append({"feld": "PLZ", "text": "PLZ: in Deutschland fünfstellig."})
    for i in range(1, 5):
        std, art = sd.get(f"Standard{i}"), sd.get(f"Auditart{i}")
        if std and std != "---" and (not art or art == "---"):
            fehler.append({"feld": f"Auditart{i}", "text": f"Standard {i} ist gesetzt, aber die Auditart fehlt."})
        if art and art != "---" and (not std or std == "---"):
            fehler.append({"feld": f"Standard{i}", "text": f"Auditart {i} ist gesetzt, aber der Standard fehlt."})
    if d("Gueltig1") and d("Von") and d("Gueltig1") < d("Von"):
        warnungen.append({"feld": "Gueltig1", "text": "Zertifikat läuft vor dem Audittermin ab – bitte prüfen."})
    for h in planung.datum_hinweise(audit_id, sd):
        warnungen.append({"feld": "", "text": h["text"]})
    sel = db.conn().execute("SELECT COUNT(*) FROM selections WHERE audit_id=? AND selected=1", (audit_id,)).fetchone()[0]
    if sel == 0 and a["phase"] != "angelegt":
        warnungen.append({"feld": "", "text": "Es sind noch keine Dokumente zur Übernahme ausgewählt."})
    return {"vollstaendig": not fehlend and not fehler, "fehlend": fehlend, "fehler": fehler,
            "warnungen": warnungen, "phase": a["phase"],
            "bestaetigt": a["phase"] in ("bestaetigt", "angelegt"),
            "pflichtfelder_begruendung": c.get("_pflichtfelder_begruendung", "")}


def pflichtfelder_fuer(a: dict) -> list:
    c = cfg()
    if stelle_von(a) == "DQS":
        return c.get("pflichtfelder_dqs", [])
    if (a.get("art") or "audit") == "kritis":   # KRITIS: kein Standard/Auditart/ZA nötig (Ben, 18.12.2026)
        return c.get("pflichtfelder_kritis") or c["pflichtfelder"]
    return c["pflichtfelder"]


def confirm(audit_id: str) -> dict:
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        if a["phase"] == "angelegt":
            raise Fehler("Das Audit ist bereits angelegt.", 409)
        v = validate(audit_id)
        if not v["vollstaendig"]:
            raise Fehler("Die Stammdaten sind nicht vollständig oder widersprüchlich.", 400, v)
        with db.tx() as con:
            con.execute("UPDATE audits SET phase='bestaetigt', status='Stammdaten bestätigt', confirmed_at=?, "
                        "confirmed_hash=?, updated_at=? WHERE id=?",
                        (db.now(), stammdaten_hash(a["stammdaten"]), db.now(), audit_id))
            db.log(con, audit_id, "Stammdaten bestätigt")
        return get_audit(audit_id)


def unconfirm(audit_id: str) -> dict:
    a = get_audit(audit_id)
    if a["phase"] != "bestaetigt":
        raise Fehler("Nur bestätigte, noch nicht angelegte Audits können zurückgesetzt werden.", 409)
    with db.tx() as con:
        con.execute("UPDATE audits SET phase='entwurf', status='Entwurf', updated_at=? WHERE id=?", (db.now(), audit_id))
        db.log(con, audit_id, "Bestätigung aufgehoben")
    return get_audit(audit_id)


# ============================================================ Quelldokumente

def standards_zuordnen(audit_id: str, cands: list[dict]) -> list[dict]:
    """Je-Standard-Datensätze („@standard“) aus Beauftragung/Kundeninfo auf Standard 1–4 verteilen."""
    from . import quellen_tuevnord
    recs = [c["wert"] for c in cands if c["feld"] == "@standard"]
    rest = [c for c in cands if c["feld"] != "@standard"]
    if not recs:
        return rest
    sd = get_audit(audit_id)["stammdaten"]
    opts = fields().get("Standard1", {}).get("optionen", [])
    return rest + quellen_tuevnord.zuordnen(recs, sd, opts, cfg().get("nummern_zuordnung", "ze"))


def apply_candidates(audit_id: str, candidates: list[dict], notes: list[str]) -> dict:
    """Ausgelesene Werte übernehmen: eindeutige Werte füllen leere Felder (mit Herkunft),
    widersprüchliche Werte werden als Konflikt markiert und nicht übernommen."""
    fmap = fields()
    try:   # reine Formular-Überschriften („Geltungsbereich“ als Land) sind nie ein Wert (Ben, 17.12.2026)
        from .dokimport import KOPFWOERTER, _kopf_norm
        candidates = [c for c in candidates if not (isinstance(c.get("wert"), str) and _kopf_norm(c["wert"]) in KOPFWOERTER
                                                    and c["wert"] not in ((fmap.get(c.get("feld")) or {}).get("optionen") or []))]
    except ImportError:
        pass
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        angelegt = a["phase"] == "angelegt"
        sd = dict(a["stammdaten"])
        quellen = dict(a["quellen"])
        kand = [k for k in a["kandidaten"] if not any(
            k["datei"] == c["datei"] and k["feld"] == c["feld"] for c in candidates)]
        kand.extend(candidates)
        by_field: dict[str, list[dict]] = {}
        for c in kand:
            by_field.setdefault(c["feld"], []).append(c)
        uebernommen, konflikte = [], []
        for key, cands in by_field.items():
            f = fmap.get(key)
            if not f:
                continue
            distinct = {}
            for c in cands:
                distinct.setdefault(wordsync.canonical(f, c["wert"]), c)
            current = sd.get(key)
            q = quellen.get(key, {})
            cur_c = wordsync.canonical(f, current)
            if (q.get("bestaetigt") or q.get("manuell")) and all(k_ == cur_c for k_ in distinct):
                continue  # vom Benutzer entschieden und Quelle stimmt überein
            if q.get("bestaetigt") or q.get("manuell"):
                # schon entschieden: nur ein neues Dokument mit einem noch unbekannten Wert öffnet den Widerspruch wieder
                neu = {wordsync.canonical(f, c["wert"]) for c in candidates if c["feld"] == key}
                bekannt = {wordsync.canonical(f, x.get("wert")) for x in q.get("alternativen") or []} | {cur_c}
                if neu <= bekannt:
                    continue
            vorbelegt = "vorbelegung" in f and current == f["vorbelegung"]
            if len(distinct) == 1:
                c = next(iter(distinct.values()))
                frei = is_empty(f, current) or vorbelegt or cur_c == wordsync.canonical(f, c["wert"]) \
                    or (q.get("datei") and not angelegt and not q.get("manuell") and not q.get("bestaetigt"))
                if frei:
                    sd[key] = c["wert"]
                    quellen[key] = {"wert": c["wert"], "datei": c["datei"], "fundstelle": c["fundstelle"],
                                    "konflikt": False, "alternativen": cands,
                                    "vorher": q["vorher"] if "vorher" in q and q.get("datei") == c["datei"] else current}
                    uebernommen.append(key)
                else:
                    quellen[key] = {"wert": current, "datei": "manuelle Eingabe", "fundstelle": "",
                                    "konflikt": True,
                                    "alternativen": [{"wert": current, "datei": "bisheriger Eintrag", "fundstelle": ""}]
                                    + list(distinct.values())}
                    konflikte.append(key)
            else:
                quellen[key] = {"wert": current, "datei": "", "fundstelle": "", "konflikt": True,
                                "alternativen": list(distinct.values())}
                konflikte.append(key)
        uebernommen = [k for k in uebernommen if wordsync.canonical(fmap[k], a["stammdaten"].get(k))
                       != wordsync.canonical(fmap[k], sd.get(k))] if angelegt else uebernommen
        vorausgefuellt = [k for k in apply_prefill(dict(a["stammdaten"]), sd) if k not in uebernommen]
        phase, status = a["phase"], a["status"]
        if phase == "bestaetigt" and (uebernommen or konflikte):
            phase, status = "entwurf", "Entwurf"
        with db.tx() as con:
            con.execute("UPDATE audits SET stammdaten=?, quellen=?, kandidaten=?, phase=?, status=?, updated_at=? WHERE id=?",
                        (db.j(sd), db.j(quellen), db.j(kand), phase, status, db.now(), audit_id))
            files = sorted({c["datei"] for c in candidates})
            db.log(con, audit_id, "Quelldokumente ausgelesen",
                   f"{', '.join(files)}: {len(uebernommen)} übernommen, {len(konflikte)} Konflikte")
    res = {"uebernommen": uebernommen, "vorausgefuellt": vorausgefuellt, "konflikte": konflikte, "hinweise": notes}
    if angelegt and (uebernommen or vorausgefuellt):
        res["sync"] = sync_all(audit_id)  # mit Sicherung vor jedem Schreiben
        write_snapshot(audit_id)
    res["audit"] = get_audit(audit_id)
    return res


def quelle_entfernen(audit_id: str, datei: str) -> list[str]:
    """Ein Quelldokument wieder aus der Stammdaten-Herkunft nehmen (Ben, 15.12.2026: ein Auditplan aus einem verbundenen
    Audit darf nie Stammdatenquelle sein). Werte bleiben unverändert; entfernt werden seine Kandidaten, Herkunftsangaben
    und die Widersprüche, die erst durch dieses Dokument entstanden sind. Stimmt der aktuelle Wert mit einer verbleibenden
    Quelle überein, gilt er wieder als entschieden; sonst als manuelle Eingabe. Rückgabe: betroffene Felder."""
    fmap = fields()
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        sd, quellen = dict(a["stammdaten"]), dict(a["quellen"])
        kand = [k for k in a["kandidaten"] if k.get("datei") != datei]
        betroffen, geaendert = [], []
        for key, q in list(quellen.items()):
            alts = q.get("alternativen") or []
            if q.get("datei") != datei and not any(x.get("datei") == datei for x in alts):
                continue
            betroffen.append(key)
            f = fmap.get(key, {})
            rest = [x for x in alts if x.get("datei") not in (datei, "bisheriger Eintrag")]
            hatte_eintrag = any(x.get("datei") == "bisheriger Eintrag" for x in alts) or q.get("datei") == "manuelle Eingabe"
            cur = wordsync.canonical(f, sd.get(key)) if f else str(sd.get(key))
            gleich = next((x for x in rest if (wordsync.canonical(f, x.get("wert")) if f else str(x.get("wert"))) == cur), None)
            if q.get("datei") == datei and "vorher" in q and wordsync.canonical(f, sd.get(key)) == wordsync.canonical(f, q.get("wert")) \
                    and not any((wordsync.canonical(f, x.get("wert")) if f else str(x.get("wert"))) == cur for x in rest):
                # Wert kam nur aus diesem Dokument: vorherigen Wert wiederherstellen
                sd[key] = q["vorher"]
                geaendert.append(key)
                cur = wordsync.canonical(f, sd.get(key)) if f else str(sd.get(key))
                gleich = next((x for x in rest if (wordsync.canonical(f, x.get("wert")) if f else str(x.get("wert"))) == cur), None)
            if not rest and not hatte_eintrag:
                quellen.pop(key)
            elif gleich:
                verschieden = {(wordsync.canonical(f, x.get("wert")) if f else str(x.get("wert"))) for x in rest}
                quellen[key] = {"wert": sd.get(key), "datei": gleich.get("datei", ""), "fundstelle": gleich.get("fundstelle", ""),
                                "konflikt": False, "alternativen": rest, **({"bestaetigt": True} if len(verschieden) > 1 else {})}
            else:
                quellen[key] = {"wert": sd.get(key), "datei": "manuelle Eingabe", "fundstelle": "", "konflikt": False,
                                "manuell": True, "alternativen": rest}
        with db.tx() as con:
            con.execute("UPDATE audits SET stammdaten=?, quellen=?, kandidaten=?, updated_at=? WHERE id=?",
                        (db.j(sd), db.j(quellen), db.j(kand), db.now(), audit_id))
            db.log(con, audit_id, "Quelldokument aus den Stammdaten entfernt", f"{datei}: {len(betroffen)} Feld(er) bereinigt"
                   + (f", wiederhergestellt: {', '.join(geaendert)}" if geaendert else ""))
    if geaendert and a["phase"] == "angelegt":
        sync_all(audit_id)   # mit Sicherung vor jedem Schreiben
    write_snapshot(audit_id)
    return betroffen


def entschiedene_konflikte_schliessen(audit_id: str) -> list[str]:
    """Angelegtes Audit: Stammdaten waren beim Bestätigen widerspruchsfrei. Widersprüche, die ein späteres Einlesen
    wieder geöffnet hat, obwohl der gültige Wert einer der Quellen entspricht, gelten wieder als entschieden."""
    fmap = fields()
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        if a["phase"] != "angelegt":
            return []
        quellen, out = dict(a["quellen"]), []
        for key, q in quellen.items():
            f = fmap.get(key)
            if not f or not q.get("konflikt"):
                continue
            cur = wordsync.canonical(f, a["stammdaten"].get(key))
            gleich = next((x for x in q.get("alternativen") or [] if x.get("datei") != "bisheriger Eintrag"
                           and wordsync.canonical(f, x.get("wert")) == cur), None)
            if gleich:
                quellen[key] = {**q, "wert": a["stammdaten"].get(key), "datei": gleich.get("datei", ""),
                                "fundstelle": gleich.get("fundstelle", ""), "konflikt": False, "bestaetigt": True}
                out.append(key)
        if out:
            with db.tx() as con:
                con.execute("UPDATE audits SET quellen=?, updated_at=? WHERE id=?", (db.j(quellen), db.now(), audit_id))
                db.log(con, audit_id, "Wieder geöffnete Widersprüche geschlossen", ", ".join(out))
    if out:
        write_snapshot(audit_id)
    return out


def choose_candidate(audit_id: str, key: str, wert: str, datei: str, fundstelle: str) -> dict:
    a = get_audit(audit_id)
    quellen = dict(a["quellen"])
    q = quellen.get(key, {})
    quellen[key] = {**q, "wert": wert, "datei": datei, "fundstelle": fundstelle, "konflikt": False, "bestaetigt": True}
    sd = dict(a["stammdaten"])
    sd[key] = wert
    apply_prefill(dict(a["stammdaten"]), sd)
    phase, status = a["phase"], a["status"]
    if phase == "bestaetigt":
        phase, status = "entwurf", "Entwurf"
    if phase == "angelegt":
        f = fields().get(key, {})
        if key in cfg()["pflichtfelder"] and is_empty(f, wert):
            raise Fehler("Pflichtfelder dürfen nach dem Anlegen nicht geleert werden.")
    with db.tx() as con:
        con.execute("UPDATE audits SET stammdaten=?, quellen=?, phase=?, status=?, updated_at=? WHERE id=?",
                    (db.j(sd), db.j(quellen), phase, status, db.now(), audit_id))
        db.log(con, audit_id, "Wert aus Quelle bestätigt", f"{key}: {wert} ({datei})")
    return get_audit(audit_id)


# ============================================================ Vorlagen

_field_cache: dict[tuple[str, float], int] = {}


def template_root(stelle: str = "TNC") -> Path:
    """Vorlagenordner der Zertifizierungsstelle (Ben, 15.12.2026): unter dem Vorlagenordner liegen „TNC“ und „DQS“.
    Ohne Unterordner „TNC“ gilt der Vorlagenordner selbst für TNC (alte Ablage). Zeigt die Einstellung schon auf
    „…/TNC“, liegt „DQS“ daneben."""
    basis = config.expand(cfg()["vorlagen_ordner"])
    stelle = stelle if stelle in ZERTSTELLEN else "TNC"
    if basis.name.upper() in ZERTSTELLEN and not (basis / stelle).is_dir():
        if basis.name.upper() == stelle:
            return basis
        return basis.parent / stelle
    if (basis / stelle).is_dir() or stelle != "TNC":
        return basis / stelle
    return basis


def vorlagen_root(a: dict) -> Path:
    """Vorlagenordner dieses Audits: KRITIS-Audits nutzen den Unterordner „KRITIS“ des TNC-Ordners (Ben, 18.12.2026)."""
    if (a.get("art") or "audit") == "kritis":
        from . import kritis
        return kritis.vorlagen_root()
    return template_root(stelle_von(a))


def scan_templates_audit(a: dict) -> tuple[Path, list[dict], str | None]:
    if (a.get("art") or "audit") == "kritis":
        from . import kritis
        root, tpls, err = scan_templates("TNC", root=kritis.vorlagen_root())
        return root, [t for t in tpls if not kritis.ignoriert(t["rel_path"])], err
    return scan_templates(stelle_von(a))


def stelle_von(audit_id_oder_audit) -> str:
    a = audit_id_oder_audit if isinstance(audit_id_oder_audit, dict) else get_audit(audit_id_oder_audit)
    return a.get("zertstelle") or "TNC"


def scan_templates(stelle: str = "TNC", root: Path | None = None) -> tuple[Path, list[dict], str | None]:
    eigener_root = root is not None
    root = root or template_root(stelle)
    if not root.exists():
        if eigener_root:
            return root, [], (f"Der KRITIS-Vorlagenordner „{root}“ existiert nicht. Bitte im TNC-Vorlagenordner "
                              f"einen Unterordner „{root.name}“ mit den KRITIS-Vorlagen anlegen.")
        return root, [], f"Der Vorlagenordner „{root}“ existiert nicht. Bitte unter Einstellungen festlegen."
    kritis_ordner = ""
    if not eigener_root and stelle == "TNC":
        from . import kritis
        kritis_ordner = str(kritis.einstellungen().get("vorlagen_unterordner") or "").upper()
    recursive = cfg().get("vorlagen_unterordner_durchsuchen", True)
    it = root.rglob("*") if recursive else root.glob("*")
    out = []
    fmap = fields()
    derived = cfg().get("abgeleitete_felder", {})
    for p in sorted(it, key=lambda x: str(x).lower()):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part.startswith(".") or part.startswith("~$") for part in rel.parts):
            continue
        if len(rel.parts) > 1 and rel.parts[0].upper() in ZERTSTELLEN:
            continue  # Vorlagen einer anderen Zertifizierungsstelle (alte Ablage ohne Unterordner „TNC“)
        if kritis_ordner and len(rel.parts) > 1 and rel.parts[0].upper() == kritis_ordner:
            continue  # KRITIS-Vorlagen nur im KRITIS-Audit (Ben, 18.12.2026)
        if not eigener_root and stelle == "TNC" and len(rel.parts) > 1 and rel.parts[0].lower() == "transferaudit":
            continue  # Vorlage A00F500 nur im Transferaudit (Ben, 20.12.2026)
        if p.suffix.lower() not in TEMPLATE_SUFFIXES:
            continue
        st = p.stat()
        sfx = p.suffix.lower()
        if sfx in wordsync.EDITABLE_SUFFIXES or sfx in wordsync.CONVERT_SUFFIXES:
            support = "Felder werden befüllt"
        elif sfx in (".doc", ".dot"):
            support = "Nur Kopie (altes Word-Format – in Word als .docx speichern, dann befüllbar)"
        elif sfx == ".docm":
            support = "Nur Kopie (Dokument mit Makros wird nicht verändert)"
        else:
            support = "Nur Kopie"
        n = None
        if support == "Felder werden befüllt":
            ck = (str(p), st.st_mtime)
            if ck not in _field_cache:
                try:
                    wd = wordsync.WordDoc(p) if sfx == ".docx" else None
                    if wd is None:
                        import tempfile
                        with tempfile.TemporaryDirectory() as td:
                            t = Path(td) / "x.docx"
                            wordsync.dotx_to_docx(p, t)
                            wd = wordsync.WordDoc(t)
                            _field_cache[ck] = len(wordsync.anchors_in(wd, fmap, derived))
                    else:
                        _field_cache[ck] = len(wordsync.anchors_in(wd, fmap, derived))
                        if not _field_cache[ck] and dqs.felder_benennen(wd):  # nur im Speicher, Vorlage bleibt unverändert
                            _field_cache[ck] = len(wd.formfields) + len(wd.sdts)
                except Exception:
                    _field_cache[ck] = -1
            n = _field_cache[ck]
            if n == -1:
                support = "Datei konnte nicht gelesen werden – nur Kopie"
                n = None
        out.append({"rel_path": rel.as_posix(), "name": p.name, "ordner": rel.parent.as_posix() if rel.parent.as_posix() != "." else "",
                    "typ": sfx.lstrip(".").upper(), "groesse": st.st_size, "geaendert": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
                    "mtime": st.st_mtime, "unterstuetzung": support, "felder": n})
    return root, out, None


def ist_nk_vorlage(name: str) -> bool:
    """NK-Formular (A00F241): wird nicht ausgewählt, sondern je NC-Feststellung automatisch angelegt (Ben)."""
    muster = str(cfg().get("nk_vorlage", "A00F241") or "").lower()
    return bool(muster) and muster in Path(name).name.lower() and not re.search(r"\bNC\d+\b", Path(name).stem)


def templates_for_audit(audit_id: str) -> dict:
    a = get_audit(audit_id)
    if stelle_von(a) == "DQS" and a["phase"] != "angelegt":
        try:   # CF33 nur bei Remote-Zeit in der Auditplanung (Ben, 17.12.2026)
            dqs.remote_abgleich(audit_id)
        except Exception as e:
            print(f"CF33-Abgleich: {e}")
        try:   # ISO-27001-Checkliste gehört zu jedem DQS-Audit (Ben, 18.12.2026)
            from . import dqs_checkliste
            dqs_checkliste.abgleich(audit_id)
        except Exception as e:
            print(f"ISO-27001-Checkliste: {e}")
    kritis_u = None
    if (a.get("art") or "audit") == "kritis":
        from . import kritis
        kritis.vorauswahl(audit_id)   # nur solange noch nichts gewählt ist
        kritis_u = kritis.umfang(a)
    root, tpls, err = scan_templates_audit(a)
    tpls = [t for t in tpls if not ist_nk_vorlage(t["rel_path"])]
    if kritis_u:
        for t in tpls:
            t.update(kritis.vorlage_info(t["rel_path"], kritis_u))  # NK-Formular erscheint erst je NC-Feststellung
    sel = {r["rel_path"]: dict(r) for r in db.conn().execute("SELECT * FROM selections WHERE audit_id=?", (audit_id,))}
    known = set()
    for t in tpls:
        s = sel.get(t["rel_path"])
        known.add(t["rel_path"])
        t["ausgewaehlt"] = bool(s and s["selected"])
        if not s or (not s["selected"] and s["status"] == "ausgewählt"):
            t["status"] = "nicht ausgewählt"
        else:
            t["status"] = s["status"]
            t["ziel"] = s["target_rel"]
            t["kopiert_am"] = s["copied_at"]
            t["meldung"] = s["message"]
            if s["status"] == "übernommen" and s["source_mtime"] and abs(s["source_mtime"] - t["mtime"]) > 1:
                t["neuere_fassung"] = True
        if t["status"] == "ausgewählt" and a["phase"] == "angelegt":
            t["status"] = "ausgewählt"
    missing = [{"rel_path": k, "status": v["status"], "fehlt_im_vorlagenordner": True, "name": Path(k).name,
                "ziel": v["target_rel"], "kopiert_am": v["copied_at"]}
               for k, v in sel.items() if k not in known and v["selected"] and not ist_nk_vorlage(k)]
    return {"ordner": str(root), "fehler": err, "vorlagen": tpls, "nicht_mehr_vorhanden": missing, "phase": a["phase"]}


def set_selection(audit_id: str, rel_path: str, selected: bool) -> dict | None:
    """Haken in der Dokumentauswahl setzen/entfernen. Nach dem Anlegen des Audits wird ein Dokument
    beim Setzen sofort übernommen und beim Entfernen aus dem Auditordner entfernt
    (wiederherstellbar in .auditmanager/entfernt/)."""
    a = get_audit(audit_id)
    row = db.conn().execute("SELECT * FROM selections WHERE audit_id=? AND rel_path=?", (audit_id, rel_path)).fetchone()
    if a["phase"] == "angelegt" and not selected:
        if (row and row["status"] == "übernommen") or _docs_der_vorlage(audit_id, rel_path):
            return vorlage_abwaehlen(audit_id, rel_path)
    elif row and row["status"] == "übernommen" and a["phase"] != "angelegt":
        raise Fehler("Dieses Dokument wurde bereits in das Audit übernommen.", 409)
    root = vorlagen_root(a)
    if selected and (not (root / rel_path).is_file() or not inside(root, root / rel_path)):
        raise Fehler("Vorlage nicht gefunden – bitte Liste aktualisieren.", 404)
    if a["phase"] == "angelegt" and selected:
        res = copy_templates(audit_id, [rel_path])
        write_snapshot(audit_id)
        return res
    with db.tx() as con:
        if row:
            con.execute("UPDATE selections SET selected=?, status='ausgewählt', message=NULL WHERE audit_id=? AND rel_path=?",
                        (1 if selected else 0, audit_id, rel_path))
        else:
            con.execute("INSERT INTO selections(audit_id, rel_path, selected, status) VALUES (?,?,?, 'ausgewählt')",
                        (audit_id, rel_path, 1 if selected else 0))
        con.execute("UPDATE audits SET updated_at=? WHERE id=?", (db.now(), audit_id))
    return None


def _docs_der_vorlage(audit_id: str, rel_path: str) -> list:
    row = db.conn().execute("SELECT target_rel FROM selections WHERE audit_id=? AND rel_path=?",
                            (audit_id, rel_path)).fetchone()
    tgt = row["target_rel"] if row else None
    return db.conn().execute("SELECT * FROM documents WHERE audit_id=? AND (vorlage=? OR (vorlage IS NULL AND rel_path=?)) "
                             "ORDER BY rel_path", (audit_id, rel_path, tgt or "\x00")).fetchall()


def _entfernen_ziel(folder: Path) -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    return folder / MANAGED_DIR / "entfernt" / stamp


def _verschieben(audit_id: str, folder: Path, doc, ziel: Path) -> dict:
    path = folder / doc["rel_path"]
    nach = None
    if path.exists():
        ziel.mkdir(parents=True, exist_ok=True)
        dst = _unique(ziel / path.name)
        db.verschieben(audit_id, path, dst)   # wiederherstellbar, auch über „Rückgängig“
        nach = dst.relative_to(folder).as_posix()
    with db.tx() as con:
        con.execute("DELETE FROM pending WHERE document_id=? AND audit_id=?", (doc["id"], audit_id))
        con.execute("DELETE FROM documents WHERE id=? AND audit_id=?", (doc["id"], audit_id))
        db.log(con, audit_id, "Dokument entfernt",
               f"{doc['rel_path']} → {nach}" if nach else f"{doc['rel_path']} (Datei war nicht mehr vorhanden)")
    return {"datei": doc["rel_path"], "verschoben_nach": nach}


def _gesperrt_pruefen(folder: Path, docs) -> None:
    offen = [d["rel_path"] for d in docs if (folder / d["rel_path"]).exists() and wordsync.lock_file(folder / d["rel_path"])]
    if offen:
        raise Fehler("Bitte zuerst in Word schließen: " + ", ".join(offen) + ". Es wurde nichts entfernt.", 409)


def vorlage_abwaehlen(audit_id: str, rel_path: str) -> dict:
    """Haken entfernt: alle aus dieser Vorlage entstandenen Dokumente aus dem Auditordner nehmen.
    Nichts wird endgültig gelöscht – die Dateien liegen danach in .auditmanager/entfernt/<Zeitpunkt>/."""
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        folder = audit_folder(a)
        docs = _docs_der_vorlage(audit_id, rel_path)
        _gesperrt_pruefen(folder, docs)
        ziel = _entfernen_ziel(folder)
        entfernt = [_verschieben(audit_id, folder, d, ziel) for d in docs]
        with db.tx() as con:
            con.execute("UPDATE selections SET selected=0, status='ausgewählt', target_rel=NULL, message=NULL, copied_at=NULL "
                        "WHERE audit_id=? AND rel_path=?", (audit_id, rel_path))
            con.execute("UPDATE audits SET updated_at=? WHERE id=?", (db.now(), audit_id))
        write_snapshot(audit_id)
        return {"entfernt": entfernt, "ordner": str(ziel.relative_to(folder)) if entfernt else None}


def pruefe_nicht_geoeffnet(audit_id: str, doc) -> None:
    folder = audit_folder(get_audit(audit_id))
    if folder:
        _gesperrt_pruefen(folder, [doc])


def dokument_entfernen(audit_id: str, doc_id: int) -> dict:
    """Ein einzelnes Dokument aus dem Auditordner nehmen (wiederherstellbar in .auditmanager/entfernt/)."""
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        folder = audit_folder(a)
        d = db.conn().execute("SELECT * FROM documents WHERE id=? AND audit_id=?", (doc_id, audit_id)).fetchone()
        if not d:
            raise Fehler("Dokument nicht gefunden.", 404)
        if d["standard"] and d["vorlage"] and d["standard"] in [l for _, l in standard_labels(a["stammdaten"])]:
            raise Fehler(f"Dieses Dokument wird für „{d['standard']}“ benötigt und würde neu angelegt. "
                         "Bitte den Standard im Stammdatenblatt entfernen oder den Haken bei der Vorlage entfernen.", 409)
        aud = d["auditor"] if "auditor" in d.keys() else None
        if aud and d["vorlage"] and aud in [n for n, _ in auditoren(a["stammdaten"])]:
            raise Fehler(f"Dieses Dokument gehört zu „{aud}“ und würde neu angelegt. "
                         "Bitte den Auditor im Stammdatenblatt entfernen oder den Haken bei der Vorlage entfernen.", 409)
        _gesperrt_pruefen(folder, [d])
        res = _verschieben(audit_id, folder, d, _entfernen_ziel(folder))
        if d["vorlage"] and not _docs_der_vorlage(audit_id, d["vorlage"]):
            with db.tx() as con:
                con.execute("UPDATE selections SET selected=0, status='ausgewählt', target_rel=NULL, message=NULL "
                            "WHERE audit_id=? AND rel_path=?", (audit_id, d["vorlage"]))
        write_snapshot(audit_id)
        return res


# ============================================================ Dokumente je Standard (z. B. Freigabeprotokoll)

def je_standard(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    return any(str(b).strip() and str(b).lower() in name for b in cfg().get("je_standard_vorlagen") or [])


def je_auditor(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    return any(str(b).strip() and str(b).lower() in name for b in cfg().get("je_auditor_vorlagen") or [])


def auditoren(sd: dict) -> list[tuple[str, str]]:
    """[(Name, Kürzel)] für Auditteamleiter und Auditteam 1–6; doppelte Kürzel werden durchnummeriert."""
    out, kz = [], []
    for k in ["Auditleiter"] + [f"Auditor{i}" for i in range(1, 7)]:
        n = str(sd.get(k) or "").strip()
        if not n or n in [x[0] for x in out]:
            continue
        k_ = planung.kuerzel(n) or n[:2].upper()
        basis, j = k_, 2
        while k_ in kz:
            k_, j = f"{basis}{j}", j + 1
        kz.append(k_)
        out.append((n, k_))
    return out


def _einheiten(audit_id: str, art: str) -> list[tuple[str, str]]:
    """(gespeicherter Wert, Dateiendung) je Standard bzw. je Auditor."""
    sd = get_audit(audit_id)["stammdaten"]
    if art == "auditor":
        return auditoren(sd)
    return [(lab, safe_name(lab)) for _, lab in standard_labels(sd)]


def standard_label(sd: dict, i: int) -> str:
    v = str(sd.get(f"Standard{i}") or "").strip()
    if not v or re.fullmatch(r"[-–—.\s]*", v):
        return ""
    if v.lower().startswith("sonstig"):
        st = str(sd.get(f"Stand{i}") or "").strip()
        v = st.split(":")[0].strip() or v
    return v


def standard_labels(sd: dict) -> list[tuple[int, str]]:
    out, seen = [], set()
    for i in range(1, 5):
        lab = standard_label(sd, i)
        if lab and lab not in seen:
            seen.add(lab)
            out.append((i, lab))
    return out


def standard_nummer(sd: dict, label: str) -> int | None:
    return next((i for i, lab in standard_labels(sd) if lab == label), None)


def je_standard_basen(keys) -> set[str]:
    """Feldnamen ohne Nummer, die es je Standard gibt (Standard1–4, ZA1–4, nNCA1–4 …)."""
    keys = set(keys)
    return {k[:-1] for k in keys if k.endswith("1") and not k[-2:-1].isdigit()
            and all(f"{k[:-1]}{n}" in keys for n in (2, 3, 4)) and f"{k[:-1]}5" not in keys}


def _kopie_anlegen(src: Path, dst: Path) -> None:
    if src.suffix.lower() in wordsync.CONVERT_SUFFIXES:
        wordsync.dotx_to_docx(src, dst)
    else:
        with open(src, "rb") as fi, open(dst, "xb") as fo:  # 'x': niemals überschreiben
            shutil.copyfileobj(fi, fo)
        shutil.copystat(src, dst)


def _kopiere_je_standard(audit_id: str, rel: str, src: Path, folder: Path, action: str | None = None,
                         automatisch: bool = False, art: str = "standard") -> tuple[list, list, list]:
    """Je Standard (Freigabeprotokoll) bzw. je Auditor (Notizen) eine Kopie „<Vorlage>_<Standard|Kürzel>.docx“."""
    spalte = "auditor" if art == "auditor" else "standard"
    einheiten = _einheiten(audit_id, art)
    endung = dict(einheiten)
    kopiert, konflikte, uebersprungen = [], [], []
    if not einheiten:
        was = "Auditor" if art == "auditor" else "Standard"
        uebersprungen.append({"rel_path": rel, "grund": f"noch kein {was} eingetragen – wird je {was} angelegt, "
                                                       f"sobald {'das Auditteam' if art == 'auditor' else 'Standards'} erfasst ist"})
        return kopiert, konflikte, uebersprungen
    labels = [(None, w) for w, _ in einheiten]
    docs = _docs_der_vorlage(audit_id, rel)
    vorhanden = {d[spalte] for d in docs if d[spalte]}
    # Altbestand: eine einzelne Kopie ohne Standard gehört zum ersten Standard -> umbenennen
    for d in docs:
        if d[spalte] or labels[0][1] in vorhanden:
            continue
        lab = labels[0][1]
        p = folder / d["rel_path"]
        neu = p.with_name(f"{p.stem}_{endung[lab]}{p.suffix}")
        if p.exists() and not wordsync.lock_file(p) and not neu.exists():
            p.rename(neu)
            nrel = neu.relative_to(folder).as_posix()
            with db.tx() as con:
                con.execute(f"UPDATE documents SET rel_path=?, {spalte}=?, vorlage=? WHERE id=?", (nrel, lab, rel, d["id"]))
                con.execute("UPDATE selections SET target_rel=? WHERE audit_id=? AND rel_path=?", (nrel, audit_id, rel))
                db.log(con, audit_id, f"Dokument je {spalte.capitalize()} umbenannt", f"{d['rel_path']} → {nrel}")
            vorhanden.add(lab)
        break
    suffix = ".docx" if src.suffix.lower() in wordsync.CONVERT_SUFFIXES else src.suffix
    erster = None
    for i, lab in labels:
        if lab in vorhanden:
            continue
        dst = folder / f"{src.stem}_{endung[lab]}{suffix}"
        if dst.exists():
            if action == "neue_fassung":
                dst = _unique(dst)
            elif action == "ueberspringen":
                uebersprungen.append({"rel_path": rel, "grund": f"{dst.name} – vorhandene Datei bleibt"})
                continue
            else:
                konflikte.append({"rel_path": rel, "ziel": dst.name,
                                  "text": f"„{dst.name}“ existiert bereits im Auditordner."})
                continue
        try:
            _kopie_anlegen(src, dst)
        except FileExistsError:
            konflikte.append({"rel_path": rel, "ziel": dst.name, "text": "Zieldatei ist zwischenzeitlich entstanden."})
            continue
        target_rel = dst.relative_to(folder).as_posix()
        erster = erster or target_rel
        with db.tx() as con:
            con.execute(f"INSERT OR IGNORE INTO documents(audit_id, rel_path, origin, managed, sync_status, vorlage, {spalte}) "
                        "VALUES (?,?,?,?,?,?,?)", (audit_id, target_rel, "vorlage", 1, "neu", rel, lab))
            db.log(con, audit_id, f"Dokument je {spalte.capitalize()} übernommen" + (f" (neu im Audit)" if automatisch else ""),
                   f"{rel} → {target_rel}")
        doc = db.conn().execute("SELECT * FROM documents WHERE audit_id=? AND rel_path=?", (audit_id, target_rel)).fetchone()
        res = sync_document(audit_id, doc["id"], initial=True)
        kopiert.append({"rel_path": rel, "ziel": target_rel, "sync": res, spalte: lab})
    if kopiert or vorhanden:
        _set_sel(audit_id, rel, "übernommen", erster, src.stat().st_mtime if kopiert else None,
                 None, copied=bool(kopiert))
    elif konflikte and not automatisch:
        _set_sel(audit_id, rel, "konflikt", konflikte[0]["ziel"], None,
                 f"Im Auditordner gibt es bereits „{konflikte[0]['ziel']}“. Nichts wurde überschrieben.")
    return kopiert, konflikte, uebersprungen


def nc_verwaiste_entfernen(audit_id: str) -> list[str]:
    """NC-Dokumente, deren Feststellung gelöscht wurde (oder keine NC mehr ist), aus dem Auditordner nehmen –
    wiederherstellbar in .auditmanager/entfernt/. In Word geöffnete Dateien bleiben bis zum Schließen liegen."""
    a = get_audit(audit_id)
    folder = audit_folder(a)
    if a["phase"] != "angelegt" or not folder:
        return []
    benutzt = set()
    for r in db.conn().execute("SELECT data FROM items WHERE audit_id=? AND kind='feststellung'", (audit_id,)):
        x = db.pj(r["data"], {})
        if x.get("nk_datei") and bericht.is_nc(x):
            benutzt.add(x["nk_datei"])
    out = []
    for d in db.conn().execute("SELECT * FROM documents WHERE audit_id=? AND origin='nk-formular'", (audit_id,)).fetchall():
        if d["rel_path"] in benutzt:
            continue
        p = folder / d["rel_path"]
        if p.exists() and wordsync.lock_file(p):
            continue
        res = _verschieben(audit_id, folder, d, _entfernen_ziel(folder))
        out.append(res["datei"])
    return out


def je_standard_ergaenzen(audit_id: str) -> list[dict]:
    """Für neu eingetragene Standards fehlende Dokumente (z. B. Freigabeprotokoll) anlegen."""
    a = get_audit(audit_id)
    folder = audit_folder(a)
    if a["phase"] != "angelegt" or not folder or not folder.exists():
        return []
    root = vorlagen_root(a)
    out = []
    for s_ in db.conn().execute("SELECT rel_path FROM selections WHERE audit_id=? AND selected=1 AND status='übernommen'",
                                (audit_id,)).fetchall():
        rel = s_["rel_path"]
        src = root / rel
        art = "standard" if je_standard(rel) else "auditor" if je_auditor(rel) else None
        if not art or not src.is_file() or not inside(root, src):
            continue
        k, _, _ = _kopiere_je_standard(audit_id, rel, src, folder, automatisch=True, art=art)
        out.extend(k)
    return out


# ============================================================ Anlegen / Kopieren

def _target_folder(a: dict) -> Path:
    sd = a["stammdaten"]
    root = config.expand(cfg()["audit_ablage"])
    org = safe_name(sd.get("Organisation"))
    name = safe_name(f"{audit_year(sd)}_{sd.get('Auditname') or suggested_name(sd) or 'Audit'}")
    if stelle_von(a) == "DQS":  # dieselbe Organisation kann auch für die TNC auditiert werden
        name = safe_name(f"{name}_DQS")
    elif (a.get("art") or "audit") == "kritis" and "KRITIS" not in name.upper():
        name = safe_name(f"{name}_KRITIS")
    base = root / org / name
    cand = base
    i = 2
    while cand.exists():
        marker = cand / MANAGED_DIR / "audit-id"
        if marker.exists() and marker.read_text(encoding="utf-8").strip() == a["id"]:
            return cand  # gehört zu diesem Audit (z. B. nach Abbruch)
        cand = base.parent / f"{base.name} ({i})"
        i += 1
    return cand


def create_audit_folder(audit_id: str) -> dict:
    if stelle_von(audit_id) == "DQS" and get_audit(audit_id)["phase"] == "bestaetigt":
        try:   # CF33 nur bei Remote-Zeit in der Auditplanung (Ben, 17.12.2026)
            dqs.remote_abgleich(audit_id)
        except Exception as e:
            print(f"CF33-Abgleich: {e}")
        try:   # ISO-27001-Checkliste gehört zu jedem DQS-Audit (Ben, 18.12.2026)
            from . import dqs_checkliste
            dqs_checkliste.abgleich(audit_id)
        except Exception as e:
            print(f"ISO-27001-Checkliste: {e}")
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        if a["phase"] == "angelegt":
            raise Fehler("Das Audit ist bereits angelegt.", 409)
        if a["phase"] != "bestaetigt":
            raise Fehler("Bitte zuerst die Stammdaten vollständig erfassen und bestätigen.", 409)
        if a["confirmed_hash"] != stammdaten_hash(a["stammdaten"]):
            raise Fehler("Die Stammdaten wurden nach der Bestätigung geändert – bitte erneut bestätigen.", 409)
        v = validate(audit_id)
        if not v["vollstaendig"]:
            raise Fehler("Die Stammdaten sind nicht vollständig.", 400, v)
        folder = _target_folder(a)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / MANAGED_DIR).mkdir(exist_ok=True)
        (folder / MANAGED_DIR / "audit-id").write_text(a["id"], encoding="utf-8")
        nachweis = cfg().get("nachweis_unterordner")
        if nachweis:
            (folder / nachweis).mkdir(exist_ok=True)
        if (a.get("art") or "audit") == "kritis":   # „Dokumente BSI“ und „Dokumente TNC“ wie in den Makros der F202
            from . import kritis
            kritis.ordner_anlegen(folder)
        with db.tx() as con:
            # Status bleibt „Stammdaten bestätigt“; „Angelegt“ setzt der Knopf „Auditplanung abgeschlossen“ (Ben, 15.12.2026)
            con.execute("UPDATE audits SET folder=?, phase='angelegt', updated_at=? WHERE id=?",
                        (str(folder), db.now(), audit_id))
            db.log(con, audit_id, "Audit angelegt", str(folder))
        rel_paths = [r["rel_path"] for r in db.conn().execute(
            "SELECT rel_path FROM selections WHERE audit_id=? AND selected=1 AND status='ausgewählt'", (audit_id,))]
        result = copy_templates(audit_id, rel_paths)
        from . import dqs_bestellung
        abgelegt = dqs_bestellung.nach_anlegen(audit_id, folder)  # vorher eingelesene DQS-Bestellung in den Ordner
        if abgelegt:
            _log(audit_id, "DQS-Bestellung im Auditordner abgelegt", ", ".join(abgelegt))
        write_snapshot(audit_id)
        _finder_tags(audit_id)
        return {"audit": get_audit(audit_id), "ordner": str(folder), **result}


def copy_templates(audit_id: str, rel_paths: list[str], conflict_action: dict | None = None) -> dict:
    """Kopiert ausschließlich die angegebenen Vorlagen in den Ordner des Audits.
    Vorhandene Dateien werden nie still überschrieben."""
    a = get_audit(audit_id)
    folder = audit_folder(a)
    if a["phase"] != "angelegt" or not folder:
        raise Fehler("Dokumente können erst nach dem Anlegen des Audits kopiert werden.", 409)
    if not folder.exists():
        raise Fehler(f"Der Auditordner „{folder}“ wurde nicht gefunden.", 409)
    root = vorlagen_root(a)
    conflict_action = conflict_action or {}
    kopiert, konflikte, uebersprungen = [], [], []
    for rel in rel_paths:
        src = root / rel
        if not src.is_file() or not inside(root, src):
            uebersprungen.append({"rel_path": rel, "grund": "Vorlage nicht gefunden"})
            continue
        row = db.conn().execute("SELECT * FROM selections WHERE audit_id=? AND rel_path=?", (audit_id, rel)).fetchone()
        action = conflict_action.get(rel)
        if je_standard(rel) or je_auditor(rel):  # Freigabeprotokoll je Standard „…_ISO 9001.docx“, Notizen je Auditor „…_BH.docx“
            k_, kf_, u_ = _kopiere_je_standard(audit_id, rel, src, folder, action, art="standard" if je_standard(rel) else "auditor")
            kopiert += k_
            konflikte += kf_
            uebersprungen += u_
            continue
        if row and row["status"] == "übernommen" and action not in ("neue_fassung",):
            uebersprungen.append({"rel_path": rel, "grund": f"bereits übernommen als {row['target_rel']}"})
            continue
        name = src.name
        if src.suffix.lower() in wordsync.CONVERT_SUFFIXES:
            name = src.stem + ".docx"
        notizen = stelle_von(a) == "DQS" and dqs.ist_notizvorlage(rel)
        if notizen:   # DQS: Auditnotizen im Geschäftspapier (Ben, 15.12.2026)
            name = dqs.notizen_dateiname(a["stammdaten"])
        ziel_dir = folder
        if (a.get("art") or "audit") == "kritis":   # in „Dokumente BSI“ bzw. „Dokumente TNC“ (Ben, 18.12.2026)
            from . import kritis
            ziel_dir = folder / kritis.zielordner(rel)
            ziel_dir.mkdir(parents=True, exist_ok=True)
        dst = ziel_dir / name
        if action == "neue_fassung":
            dst = _unique(ziel_dir / f"{Path(name).stem} (Vorlage {date.today().strftime('%d.%m.%Y')}){Path(name).suffix}")
        elif dst.exists():
            if action == "ueberspringen":
                _set_sel(audit_id, rel, "übersprungen", None, None, "Vom Benutzer übersprungen – vorhandene Datei bleibt")
                uebersprungen.append({"rel_path": rel, "grund": "übersprungen"})
                continue
            if action == "ersetzen":
                bdir = folder / MANAGED_DIR / "sicherungen"
                b = wordsync.backup_file(dst, bdir, dst.name)
                _log(audit_id, "Vorhandene Datei vor Ersetzen gesichert", f"{dst.name} → {b.relative_to(folder)}")
                dst.unlink()
            else:
                _set_sel(audit_id, rel, "konflikt", name, None,
                         f"Im Auditordner gibt es bereits „{name}“. Nichts wurde überschrieben.")
                konflikte.append({"rel_path": rel, "ziel": name,
                                  "text": f"„{name}“ existiert bereits im Auditordner."})
                continue
        try:
            _kopie_anlegen(src, dst)
        except FileExistsError:
            konflikte.append({"rel_path": rel, "ziel": dst.name, "text": "Zieldatei ist zwischenzeitlich entstanden."})
            continue
        target_rel = dst.relative_to(folder).as_posix()
        _set_sel(audit_id, rel, "übernommen", target_rel, src.stat().st_mtime, None, copied=True)
        with db.tx() as con:
            con.execute("INSERT OR IGNORE INTO documents(audit_id, rel_path, origin, managed, sync_status, vorlage) VALUES (?,?,?,?,?,?)",
                        (audit_id, target_rel, "vorlage", 1, "neu", rel))
            con.execute("UPDATE documents SET vorlage=? WHERE audit_id=? AND rel_path=? AND vorlage IS NULL", (rel, audit_id, target_rel))
            db.log(con, audit_id, "Dokument übernommen", f"{rel} → {target_rel}")
            ich = str(cfg().get("ich") or "").strip()
            if notizen and ich in [n for n, _ in auditoren(a["stammdaten"])]:   # meine Notizen; Sessions anderer: „Siehe Notizen …“
                con.execute("UPDATE documents SET auditor=? WHERE audit_id=? AND rel_path=?", (ich, audit_id, target_rel))
        doc = db.conn().execute("SELECT * FROM documents WHERE audit_id=? AND rel_path=?", (audit_id, target_rel)).fetchone()
        res = sync_document(audit_id, doc["id"], initial=True)
        kopiert.append({"rel_path": rel, "ziel": target_rel, "sync": res})
    return {"kopiert": kopiert, "konflikte": konflikte, "uebersprungen": uebersprungen}


def _unique(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        c = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not c.exists():
            return c
        i += 1


def _log(audit_id, action, detail=""):
    with db.tx() as con:
        db.log(con, audit_id, action, detail)


def _set_sel(audit_id, rel, status, target, mtime, msg, copied=False):
    with db.tx() as con:
        row = con.execute("SELECT 1 FROM selections WHERE audit_id=? AND rel_path=?", (audit_id, rel)).fetchone()
        if not row:
            con.execute("INSERT INTO selections(audit_id, rel_path, selected, status) VALUES (?,?,1,?)", (audit_id, rel, status))
        con.execute("UPDATE selections SET selected=1, status=?, target_rel=COALESCE(?, target_rel), "
                    "source_mtime=COALESCE(?, source_mtime), message=?, copied_at=CASE WHEN ? THEN ? ELSE copied_at END "
                    "WHERE audit_id=? AND rel_path=?",
                    (status, target, mtime, msg, 1 if copied else 0, db.now(), audit_id, rel))


# ============================================================ Dokumente im Auditordner

def scan_audit_folder(audit_id: str) -> list[dict]:
    a = get_audit(audit_id)
    folder = audit_folder(a)
    if not folder or not folder.exists():
        return []
    nachweis = cfg().get("nachweis_unterordner") or ""
    found = set()
    for p in folder.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(folder)
        if any(part.startswith(".") or part.startswith("~$") for part in rel.parts):
            continue
        if rel.parts[0] == VORHERIGE_AUDITS:   # Unterlagen früherer Audits (Audittrail) – keine Dokumente dieses Audits
            continue
        found.add(rel.as_posix())
    known = {r["rel_path"]: r for r in db.conn().execute("SELECT * FROM documents WHERE audit_id=?", (audit_id,))}
    quellen = _eingelesene_quellen(audit_id)
    with db.tx() as con:
        for rel in sorted(found - set(known)):
            is_evidence = bool(nachweis) and rel.split("/")[0] == nachweis
            sfx = Path(rel).suffix.lower()
            if rel in quellen:
                con.execute("INSERT OR IGNORE INTO documents(audit_id, rel_path, origin, managed, sync_status, sync_message) VALUES (?,?,?,?,?,?)",
                            (audit_id, rel, "quelle", 0, "eingelesen", quellen[rel]))
                continue
            status = ("nicht verwaltet" if sfx in wordsync.EDITABLE_SUFFIXES
                      else "nicht unterstützt" if sfx in (".doc", ".dot") else "abgelegt")
            con.execute("INSERT OR IGNORE INTO documents(audit_id, rel_path, origin, managed, sync_status, sync_message) VALUES (?,?,?,?,?,?)",
                        (audit_id, rel, "nachweis" if is_evidence else "extern", 0, status,
                         "Neu im Auditordner erkannt" if status != "abgelegt" else "Neu im Auditordner erkannt – wird nur abgelegt, nicht bearbeitet"))
            db.log(con, audit_id, "Neue Datei im Auditordner erkannt", rel)
        for rel, r in known.items():
            # Ben (15.12.2026): eingelesene Bestellung/JAT nicht als „nicht unterstützt“ zeigen; PDFs u. Ä. sind nur abgelegt
            if r["managed"] or rel not in found:
                continue
            if rel in quellen and (r["origin"] != "quelle" or r["sync_message"] != quellen[rel]):
                con.execute("UPDATE documents SET origin='quelle', sync_status='eingelesen', sync_message=? WHERE id=?",
                            (quellen[rel], r["id"]))
            elif rel not in quellen and r["sync_status"] == "nicht unterstützt" \
                    and Path(rel).suffix.lower() not in (".doc", ".dot"):
                con.execute("UPDATE documents SET sync_status='abgelegt', sync_message=? WHERE id=?",
                            ("Wird nur abgelegt, nicht bearbeitet", r["id"]))
        for rel, r in known.items():
            if rel not in found and r["sync_status"] != "fehlt":
                con.execute("UPDATE documents SET sync_status='fehlt', sync_message='Datei nicht mehr im Auditordner' WHERE id=?", (r["id"],))
            elif rel in found and r["sync_status"] == "fehlt":
                con.execute("UPDATE documents SET sync_status='neu', sync_message=NULL, file_mtime=NULL WHERE id=?", (r["id"],))
    return list_documents(audit_id)


def _eingelesene_quellen(audit_id: str) -> dict[str, str]:
    """Im Auditordner abgelegte, von der App ausgewertete Unterlagen (DQS-Bestellung, JAT): rel_path -> Hinweis."""
    from . import dqs_bestellung, dqs_jat
    out = {}
    for d in dqs_bestellung.liste(audit_id):
        if d.get("ablage"):
            out[d["ablage"]] = (f"DQS-Bestellung {d.get('bestellnummer') or ''}".strip()
                                + " – ausgewertet, Angaben im Stammdatenblatt")
    for d in dqs_bestellung.liste(audit_id, "dqsplan"):
        if d.get("ablage"):
            out[d["ablage"]] = f"DQS-Auditplan {d.get('stufe') or ''}".strip() + " – ausgelesen, Sessions in der Auditplanung"
    for d in dqs_bestellung.liste(audit_id, "dqszeitplan"):
        if d.get("ablage"):
            out[d["ablage"]] = "DQS-Auditzeitplan (Excel) – Standorte/Auditoren gemerkt" + (", Sessions in der Auditplanung" if d.get("zeilen") else "")
    for d in dqs_bestellung.liste(audit_id, "dqsprozesse"):
        if d.get("ablage"):
            out[d["ablage"]] = "DQS-Prozesse (Excel) – im Reiter „Managementsystem und seine Prozesse“ konsolidiert"
    for d in dqs_jat.liste(audit_id):
        if d.get("ablage"):
            out[d["ablage"]] = (f"JAT {d.get('calc_nr') or ''}".strip()
                                + " – ausgewertet, Auditzeit im Stammdatenblatt abgeglichen")
    return out


def list_documents(audit_id: str) -> list[dict]:
    rows = db.conn().execute("SELECT * FROM documents WHERE audit_id=? ORDER BY origin, rel_path", (audit_id,)).fetchall()
    try:
        folder = audit_folder(get_audit(audit_id))
    except Exception:
        folder = None
    out = []
    for r in rows:
        d = dict(r)
        d.pop("last_written", None)
        d["offen"] = db.conn().execute("SELECT COUNT(*) FROM pending WHERE document_id=? AND resolved_at IS NULL",
                                       (r["id"],)).fetchone()[0]
        sfx = Path(r["rel_path"]).suffix.lower()
        d["bearbeitbar"] = sfx in wordsync.EDITABLE_SUFFIXES
        d["altes_format"] = bool(folder and sfx in wordsync.EDITABLE_SUFFIXES and wordsync.ist_altes_word(folder / r["rel_path"]))
        out.append(d)
    return out


def manage_document(audit_id: str, doc_id: int) -> dict:
    """Externe Datei in die Verwaltung aufnehmen (Kopfzeile/Stammdaten ergänzen).
    Nachweise: Original bleibt unverändert, es entsteht eine gekennzeichnete Arbeitsfassung.
    Sonstige Dokumente: Original wird vorher gesichert."""
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        folder = audit_folder(a)
        r = db.conn().execute("SELECT * FROM documents WHERE id=? AND audit_id=?", (doc_id, audit_id)).fetchone()
        if not r:
            raise Fehler("Dokument nicht gefunden.", 404)
        if r["managed"]:
            raise Fehler("Dokument wird bereits verwaltet.", 409)
        path = folder / r["rel_path"]
        if path.suffix.lower() not in wordsync.EDITABLE_SUFFIXES:
            raise Fehler("Nur .docx-Dokumente können automatisch ergänzt werden. Bitte in Word als .docx speichern.")
        if wordsync.lock_file(path):
            raise Fehler("Das Dokument ist in Word geöffnet. Bitte schließen und erneut versuchen.", 409)
        if r["origin"] == "nachweis":
            work = _unique(path.with_name(f"{path.stem} (Arbeitsfassung){path.suffix}"))
            shutil.copy2(path, work)
            rel = work.relative_to(folder).as_posix()
            with db.tx() as con:
                con.execute("INSERT INTO documents(audit_id, rel_path, origin, managed, sync_status) VALUES (?,?,?,?,?)",
                            (audit_id, rel, "arbeitsfassung", 1, "neu"))
                con.execute("UPDATE documents SET sync_message=? WHERE id=?",
                            (f"Original unverändert; Arbeitsfassung: {rel}", doc_id))
                db.log(con, audit_id, "Arbeitsfassung eines Nachweises erstellt", f"{r['rel_path']} → {rel}")
            new_id = db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND rel_path=?", (audit_id, rel)).fetchone()[0]
            return sync_document(audit_id, new_id, activate=True)
        b = wordsync.backup_file(path, folder / MANAGED_DIR / "originale", r["rel_path"])
        with db.tx() as con:
            con.execute("UPDATE documents SET managed=1, sync_status='neu' WHERE id=?", (doc_id,))
            db.log(con, audit_id, "Dokument in Verwaltung aufgenommen",
                   f"{r['rel_path']} (Original gesichert: {b.relative_to(folder).as_posix()})")
        return sync_document(audit_id, doc_id, activate=True)


# ============================================================ Synchronisierung

TEAM_SCHLUESSEL = ["Auditleiter"] + [f"Auditor{i}" for i in range(1, 7)] + [f"Experte{i}" for i in range(1, 7)]
TEAM_FREI = "_frei"


def team_ableitung(sd: dict) -> dict:
    """Unabhängigkeitsbestätigung: Namensfelder Auditteam1…13 lückenlos mit allen im Stammdatenblatt
    eingetragenen Teammitgliedern (Auditleiter, Auditoren, Experten/Trainees/Beobachter) belegen."""
    belegt, gesehen = [], set()
    for k in TEAM_SCHLUESSEL:
        v = str(sd.get(k) or "").strip()
        if v and v != "---" and v not in gesehen:
            gesehen.add(v)
            belegt.append(k)
    return {f"Auditteam{n}": (belegt[n - 1] if n <= len(belegt) else TEAM_FREI)
            for n in range(1, len(TEAM_SCHLUESSEL) + 1)}


def doc_values(a: dict) -> tuple[dict, dict]:
    """(Werte für Formularfelder inkl. abgeleiteter Felder, Werte für Dokumentvariablen)."""
    c = cfg()
    sd = dict(a["stammdaten"])
    vals = dict(sd)
    abl = standorte.ableitungen(sd)
    if abl.get("Standort"):  # erste Zeile der Standorttabelle = Sitz der Organisation (nicht ein alter Freitext)
        vals["Standort"] = abl["Standort"]
    for docfield, src in {**c.get("abgeleitete_felder", {}), **team_ableitung(sd)}.items():
        vals.setdefault(docfield, sd.get(src, ""))
        if docfield not in sd:
            vals[docfield] = sd.get(src, "")
    ctx = dict(sd)
    ctx["Jahr"] = audit_year(sd)
    dv = {}
    for name, tpl in c.get("dokumentvariablen", {}).items():
        dv[name] = _render_docvar(tpl, ctx)
    # „Stand:“ in Kopfzeilen (z. B. Anlage Zusatzaufwand): Bearbeitungsdatum, sonst letzter Audittag
    if "Stand" not in dv:
        d = wordsync.parse_date(str(sd.get("AStandEingabe") or sd.get("Bis") or sd.get("Von") or ""))
        dv["Stand"] = d.strftime("%d.%m.%Y") if d else "Leer"
    return vals, dv


def _render_docvar(tpl: str, ctx: dict) -> str:
    # Platzhalter ersetzen; leere Teile samt Trennzeichen weglassen
    parts = re.split(r"(\{[A-Za-z0-9_]+\})", tpl)
    if len([p for p in parts if p.startswith("{")]) > 1 and re.fullmatch(r"(\{[A-Za-z0-9_]+\}[^{}]*)+", tpl):
        tokens = re.findall(r"\{([A-Za-z0-9_]+)\}([^{}]*)", tpl)
        vals = []
        sep = tokens[0][1] if tokens else ""
        for key, s in tokens:
            v = str(ctx.get(key) or "").strip()
            if v and v != "---":
                vals.append(v)
        return sep.join(vals) if vals else "Leer"
    out = re.sub(r"\{([A-Za-z0-9_]+)\}", lambda m: str(ctx.get(m.group(1)) or ""), tpl).strip()
    return out or "Leer"


def sync_all(audit_id: str) -> dict:
    a = get_audit(audit_id)
    if a["phase"] != "angelegt":
        return {"dokumente": [], "hinweis": "Synchronisierung erst nach dem Anlegen des Audits."}
    # Altlast: Ausgabestand mit führendem Doppelpunkt („:2022“) einmalig bereinigen
    kaputt = {f"Stand{i}": a["stammdaten"][f"Stand{i}"].lstrip().lstrip(":").strip() for i in range(1, 5)
              if isinstance(a["stammdaten"].get(f"Stand{i}"), str) and a["stammdaten"][f"Stand{i}"].lstrip().startswith(":")}
    if kaputt:
        update_stammdaten(audit_id, kaputt)
    # Altlast: mehrere Standorte durch Komma im Feld „Standort“ -> Standortliste
    a = get_audit(audit_id)
    teile = _standort_teile(a["stammdaten"].get("Standort"))
    if not standorte.liste(a["stammdaten"]) and len(teile) > 1 and not any(re.search(r"\d", t) for t in teile):
        update_stammdaten(audit_id, {})
    neu_je_std = je_standard_ergaenzen(audit_id)
    verwaist = nc_verwaiste_entfernen(audit_id)
    try:   # DQS: CF33 nur, wenn die Auditplanung Remote-Zeit enthält (Ben, 17.12.2026)
        remote = dqs.remote_abgleich(audit_id)
    except Fehler as e:
        remote = {"hinweis": f"CF33: {e}"}
    try:   # ISO-27001-Checkliste gehört zu jedem DQS-Audit (Ben, 18.12.2026)
        from . import dqs_checkliste
        ck = dqs_checkliste.abgleich(audit_id)
        if ck.get("neu"):
            remote = {**remote, "neu": list(remote.get("neu") or []) + ck["neu"]}
    except Exception as e:
        print(f"ISO-27001-Checkliste: {e}")
    verwaist = verwaist + list(remote.get("entfernt") or [])
    scan_audit_folder(audit_id)
    results = []
    for r in db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND managed=1", (audit_id,)).fetchall():
        results.append(sync_document(audit_id, r["id"]))
    try:
        zweisprachig.anstossen(audit_id, get_audit(audit_id)["stammdaten"])
    except Exception as e:
        print(f"Zweisprachig: {e}")
    _finder_tags(audit_id)
    return {"dokumente": results, "zeit": db.now(), "neu_angelegt": [k["ziel"] for k in neu_je_std] + list(remote.get("neu") or []),
            "entfernt": verwaist, **({"hinweis_remote": remote["hinweis"]} if remote.get("hinweis") else {})}


def sync_document(audit_id: str, doc_id: int, initial: bool = False, activate: bool = False,
                  force: bool = False) -> dict:
    with audit_lock(audit_id):
        a = get_audit(audit_id)
        folder = audit_folder(a)
        r = db.conn().execute("SELECT * FROM documents WHERE id=? AND audit_id=?", (doc_id, audit_id)).fetchone()
        if not r:
            raise Fehler("Dokument nicht gefunden.", 404)
        path = folder / r["rel_path"]
        res = {"id": doc_id, "datei": r["rel_path"], "aenderungen": [], "hinweise": []}

        def finish(status, msg=None, **upd):
            sets = {"sync_status": status, "sync_message": msg, "last_sync": db.now(), **upd}
            with db.tx() as con:
                con.execute("UPDATE documents SET " + ", ".join(f"{k}=?" for k in sets) + " WHERE id=?",
                            (*sets.values(), doc_id))
            res.update(status=status, meldung=msg)
            return res

        if not path.exists():
            return finish("fehlt", "Datei nicht im Auditordner gefunden")
        if path.suffix.lower() not in wordsync.EDITABLE_SUFFIXES:
            return finish("nicht unterstützt", "Dieses Format wird nicht automatisch bearbeitet. "
                                               "In Word öffnen und als .docx speichern, um es einzubinden.")
        if not r["managed"]:
            return finish("nicht verwaltet", r["sync_message"])
        mtime = path.stat().st_mtime
        stamp = (stammdaten_hash(a["stammdaten"]) + str(cfg().get("dokumentvariablen"))
                 + bericht.items_hash(audit_id) + str(cfg().get("ergebnis_kapitel")) + SYNC_VERSION
                 + (str(cfg().get("dqs_cf33_vorgaben")) if stelle_von(a) == "DQS" else "")
                 + (zweisprachig.stand() if zweisprachig.aktiv(a["stammdaten"]) else ""))
        open_pending = db.conn().execute("SELECT COUNT(*) FROM pending WHERE document_id=? AND resolved_at IS NULL",
                                         (doc_id,)).fetchone()[0]
        locked = wordsync.lock_file(path)
        # Nichts geändert seit der letzten Synchronisierung? (Word-Datei und Stammdaten unverändert)
        if (not initial and not activate and not force and r["file_mtime"] == mtime and r["file_hash"]
                and r["file_hash"].endswith("|" + hashlib.md5(stamp.encode()).hexdigest())
                and r["sync_status"] in ("aktuell", "Prüfung erforderlich") and not locked):
            return {**res, "status": r["sync_status"], "meldung": r["sync_message"], "unveraendert": True}

        fmap = fields()
        c = cfg()
        derived = {k: v for k, v in {**c.get("abgeleitete_felder", {}), **team_ableitung(a["stammdaten"])}.items()
                   if k not in fmap}
        # Aus den Feststellungen berechnete Felder (Ergebnistabelle, NC-Zählung, NK-Formular)
        extra_vals, extra_fdefs = bericht.extra_felder(audit_id, a["stammdaten"], r["rel_path"])
        extra_fdefs = {k: v for k, v in extra_fdefs.items() if k not in fmap}
        fmap = {**fmap, **extra_fdefs}
        for k in extra_fdefs:
            if extra_fdefs[k].get("herkunft") != "standorte":
                derived[k] = k  # berechnete Felder: Änderungen in Word bleiben erhalten
        try:
            wd = wordsync.WordDoc(path)
        except Exception as e:
            return finish("Fehler", f"Dokument konnte nicht gelesen werden: {e}")
        # Standorte: Zeilen (A00F200) und Karteikarten (A00F261) an die Liste anpassen
        st_liste = standorte.fuer_dokumente(a["stammdaten"])
        struktur = []
        if standorte.zeilen_cfg(c)["anker"] in wd.formfields:  # auch ohne Liste: Felder der Musterzeile benennen
            m_ = standorte.zeilen_anpassen(wd, max(1, len(st_liste)), c)
            if m_:
                struktur.append(m_)
        m_ = teamfelder.datumsfelder_benennen(wd)
        if m_:
            struktur.append(m_)
        m_ = dqs.felder_benennen(wd)  # DQS-Formulare ohne Feldnamen (CF33)
        if m_:
            struktur.append(m_)
        if stelle_von(a) == "DQS":   # Auditnotizen im Geschäftspapier: Briefkopf benennen, Session-Tabelle einsetzen
            m_ = dqs.notizen_vorbereiten(wd, a["stammdaten"], r["rel_path"])
            if m_:
                struktur.append(m_)
        m_ = zusatzaufwand.felder_einfuegen(wd)
        if m_:
            struktur.append(m_)
        _std_k = r["standard"] if "standard" in r.keys() else None   # Zertifikatsbestellung je Standard: nur relevante Standorte
        si_k = standard_nummer(a["stammdaten"], _std_k) if _std_k else None
        n_karten = standorte.karten_ergaenzen(wd, len(standorte.weitere(a["stammdaten"], si_k)))
        if n_karten:
            struktur.append(f"{n_karten} Karteikarte(n) für Standorte ergänzt")
        labels = {k: f["label"] for k, f in fmap.items()}
        converted = wd.convert_placeholders(labels) if (initial or activate) else 0
        app_vals, docvars = doc_values(a)
        for k in extra_fdefs:
            app_vals[k] = extra_vals.get(k, "")
        # DQS-Formulare: aus den Stammdaten berechnete Felder (Regelwerke, Auditart-Kästchen)
        for k, (fdef_, wert_) in {**dqs.abgeleitete_werte(wd, a["stammdaten"], audit_id), **dqs.notizen_werte(wd, a["stammdaten"])}.items():
            if k not in fmap:
                fmap[k] = fdef_
                derived[k] = k
                app_vals[k] = wert_
        # Werte, die im Dokument-Reiter nur für dieses Dokument eingetragen wurden
        werte = db.pj(r["werte"], {}) if "werte" in r.keys() else {}
        if werte:
            fdefs_doc = {f["name"]: f for f in dokfelder.felder(path)}
            for k, v in werte.items():
                if k in fields():
                    continue
                f = fdefs_doc.get(k, {"typ": "text"})
                fmap[k] = {"key": k, "typ": f["typ"], "label": f.get("label", k)}
                opts = f.get("optionen") or []
                if opts:
                    fmap[k]["optionen"] = opts
                    if re.search(r"bitte|auswähl|select|^[-\s.]*$", str(opts[0]), re.I):
                        fmap[k]["leerwerte"] = [opts[0]]  # Platzhalter „--- Bitte auswählen ---“ gilt als leer
                derived.pop(k, None)
                extra_fdefs.pop(k, None)
                app_vals[k] = v
            # CF33: Einzelwahl (Bewertung 0–3, Ja/Nein) – eigene Wahl im Dokument-Reiter hebt die berechnete auf
            for gruppe in dqs.EINZELWAHL:
                if any(werte.get(g) is True for g in gruppe):
                    for g in gruppe:
                        if g not in werte and g in derived:
                            app_vals[g] = False
        # Vorbelegung einzelner Ergebnisfelder (z. B. „1“ im Auditbericht); Änderungen in Word/Dokument-Reiter bleiben
        for k, v in (c.get("dokument_standardwerte") or {}).items():
            if k not in werte and k not in fmap and k in wd.formfields:
                app_vals[k] = v
                derived[k] = k
        # Dokument je Standard: Felder ohne Nummer (Standard, Stand, ZA, ZNR, nNCA …) -> Werte dieses Standards
        std = r["standard"] if "standard" in r.keys() else None
        if std:
            si = standard_nummer(a["stammdaten"], std)
            if si is None:
                return finish("Standard nicht mehr im Audit",
                              f"„{std}“ ist nicht mehr als Standard eingetragen. Die Datei bleibt unverändert – "
                              "bei Bedarf unter „⚙ Dokumente verwalten“ entfernen.")
            for b in je_standard_basen(fmap):
                if b in fmap or b in werte:
                    continue
                derived[b] = f"{b}{si}"
                app_vals[b] = app_vals.get(f"{b}{si}", "")
        aud = r["auditor"] if "auditor" in r.keys() else None
        if aud:
            if aud not in [n for n, _ in auditoren(a["stammdaten"])]:
                return finish("Auditor nicht mehr im Audit",
                              f"„{aud}“ ist nicht mehr im Auditteam eingetragen. Die Datei bleibt unverändert – "
                              "bei Bedarf unter „⚙ Dokumente verwalten“ entfernen.")
            derived.pop("Auditor", None)
            fmap = {**fmap, "Auditor": {"key": "Auditor", "typ": "text", "label": "Auditor"}}
            app_vals["Auditor"] = aud
        # Geltungsbereich in weiteren Sprachen (Ben, 17.12.2026): Zertifikatsbestellung, Hauptstandort Zeilen 2–5
        si_gb = (standard_nummer(a["stammdaten"], std) if std else None) or 1
        if "ScopeE" in wd.formfields or "SpracheE" in wd.formfields:
            from . import geltung
            for k, wert_ in geltung.hauptstandort(a["stammdaten"], si_gb).items():
                if k not in wd.formfields or k in fmap or k in werte:
                    continue
                fmap = {**fmap, k: {"key": k, "typ": "text", "label": ("Weitere Sprache" if "Sprache" in k else "Geltungsbereich weitere Sprache")}}
                app_vals[k] = wert_
                derived[k] = k
        # Zweisprachige Dokumente (Ben, 15.12.2026): Zertifikatsbestellung – englischer Geltungsbereich (ScopeE)
        if zweisprachig.aktiv(a["stammdaten"]) and zweisprachig.dokument_passt(r["rel_path"]):
            de_scope = app_vals.get("Geltungsbereich") or a["stammdaten"].get("Geltungsbereich1") or ""
            for k, wert, label in (("ScopeE", lambda: zweisprachig.nur_englisch(audit_id, a["stammdaten"], de_scope),
                                    "Geltungsbereich Englisch"), ("SpracheE", lambda: "Englisch", "Weitere Sprache")):
                if k not in wd.formfields or k in fmap or k in werte:
                    continue
                wert = wert()
                if wert:
                    fmap = {**fmap, k: {"key": k, "typ": "text", "label": label}}
                    app_vals[k] = wert
                    derived[k] = k
        # Ben (17.12.2026): Felder mit n.A.-Kennzeichnung (Stammdaten oder Dokument) stehen auch in Word als „n.A.“
        na_alle = set(a.get("na") or []) | (set(db.pj(r["na"], [])) if "na" in r.keys() else set())
        if na_alle:
            for k in set(wd.formfields) & (set(fmap) | set(derived)):
                quelle_ = k if k in na_alle else derived.get(k) if derived.get(k) in na_alle else None
                fdef_ = fmap.get(k) or fmap.get(derived.get(k, ""), {}) or {}
                if (quelle_ and fdef_.get("typ", "text") in ("text", "textarea", "zahl")
                        and audits_empty(fdef_, app_vals.get(k, ""))):
                    app_vals[k] = NA_TEXT
        lw: dict = db.pj(r["last_written"], {})
        docread = wordsync.read_values(wd, fmap, derived)
        to_write: dict = {}
        new_pending = []
        for key, info in docread.items():
            fdef = fmap.get(key) or fmap.get(derived.get(key, ""), {}) or {}
            is_derived = key in derived
            appv = app_vals.get(key, "")
            docv = info["wert"]
            c_app = wordsync.canonical(fdef, appv)
            c_doc = wordsync.canonical(fdef, docv)
            lwv = lw.get(key)
            app_empty = audits_empty(fdef, appv)
            if initial and app_empty:
                # Vorbelegung der Vorlage bleibt stehen, bis in der App ein Wert erfasst wird
                lw[key] = {"vorlage": docv}
                continue
            if isinstance(lwv, dict):
                c_tpl = wordsync.canonical(fdef, lwv.get("vorlage"))
                if c_doc == c_app and not app_empty:
                    lw[key] = appv
                    continue
                if app_empty:
                    if c_doc != c_tpl and not is_derived:
                        new_pending.append((key, "word_aenderung", docv, appv, None))
                    continue
                if c_doc == c_tpl:
                    to_write[key] = appv
                elif not is_derived:
                    new_pending.append((key, "konflikt", docv, appv, None))
                continue
            c_lw = wordsync.canonical(fdef, lwv) if key in lw else None
            if info.get("abweichend") and not initial:
                res["hinweise"].append(f"{fdef.get('label', key)}: kommt mehrfach mit unterschiedlichen Werten vor")
                if c_lw is not None and c_doc == c_lw:
                    c_doc = "\x00abweichend"  # mindestens ein Vorkommen wurde in Word geändert
            if c_doc == c_app:
                lw[key] = appv
                continue
            if initial:
                to_write[key] = appv
                continue
            if fdef.get("herkunft") == "standorte" and not app_empty and (c_lw is None or c_doc in ("", False)):
                # Zeilen/Felder aus der Standortliste gehören der App; leere Felder (z. B. neu eingefügte oder
                # geleerte Zeilen) werden immer gefüllt – von Hand in Word eingetragene Werte bleiben Prüfpunkte
                to_write[key] = appv
                continue
            if c_lw is None:
                if app_empty:
                    lw[key] = {"vorlage": docv}
                    continue
                if c_doc in ("", False) or (fdef.get("leerwerte") and str(docv) in fdef["leerwerte"]):
                    to_write[key] = appv
                elif is_derived:
                    res["hinweise"].append(f"{key}: im Dokument abweichend ausgefüllt – bleibt erhalten")
                else:
                    new_pending.append((key, "konflikt", docv, appv, None))
            elif c_doc == c_lw:
                to_write[key] = appv
            elif c_app == c_lw:
                if is_derived:
                    res["hinweise"].append(f"{key}: in Word geändert – bleibt erhalten (abgeleitetes Feld)")
                else:
                    new_pending.append((key, "word_aenderung", docv, appv, lw.get(key)))
            else:
                if is_derived:
                    res["hinweise"].append(f"{key}: in Word geändert – bleibt erhalten (abgeleitetes Feld)")
                else:
                    new_pending.append((key, "konflikt", docv, appv, lw.get(key)))
        # Offene Prüfungen für diese Felder nicht überschreiben
        pend_fields = {p[0] for p in new_pending}
        # frühere Prüfpunkte, die nur wegen eines Auswahl-Platzhalters („--- Bitte auswählen ---“) entstanden sind, schließen
        with db.tx() as con:
            for row in con.execute("SELECT id, field, doc_value FROM pending WHERE document_id=? AND resolved_at IS NULL",
                                   (doc_id,)).fetchall():
                lv = (fmap.get(row["field"]) or {}).get("leerwerte") or []
                if lv and str(db.pj(row["doc_value"])) in lv and row["field"] not in pend_fields:
                    con.execute("UPDATE pending SET resolved_at=?, resolution='automatisch (Auswahl-Platzhalter gilt als leer)' "
                                "WHERE id=?", (db.now(), row["id"]))
        # offene Prüfpunkte zu Standort-Feldern, die im Dokument inzwischen leer sind: Wert aus der Standortliste gilt
        st_leer = {k for k in to_write if (fmap.get(k) or {}).get("herkunft") == "standorte"
                   and wordsync.canonical(fmap.get(k) or {}, (docread.get(k) or {}).get("wert")) in ("", False)}
        if st_leer:
            with db.tx() as con:
                for row in con.execute("SELECT id, field FROM pending WHERE document_id=? AND resolved_at IS NULL",
                                       (doc_id,)).fetchall():
                    if row["field"] in st_leer:
                        con.execute("UPDATE pending SET resolved_at=?, resolution='automatisch (Feld im Dokument leer – "
                                    "Wert aus der Standortliste)' WHERE id=?", (db.now(), row["id"]))
        for row in db.conn().execute("SELECT field FROM pending WHERE document_id=? AND resolved_at IS NULL", (doc_id,)):
            pend_fields.add(row["field"])
        for k in list(to_write):
            if k in pend_fields:
                to_write.pop(k)
        cur_dv = wd.get_docvars()
        dv_changes = {k: v for k, v in docvars.items() if cur_dv.get(k) != v
                      and (k in cur_dv or wd.docvar_fields.get(k) or not wd.header_has_docvars)}
        if stelle_von(a) != "TNC":
            dv_changes = {}  # Dokumentvariablen (Organisation, ZAListe …) gehören zu den TNC-Vorlagen
        need_header = (c.get("kopfzeile_ergaenzen", True) and stelle_von(a) == "TNC"
                       and (not wd.header_has_docvars or bool(wd.kopfzeile_luecken())))
        tab_write, tab_resolved = _plan_tables(audit_id, wd, lw, new_pending, pend_fields)
        karten_write, karten_resolved = _plan_karten(a, wd, lw, new_pending, pend_fields, si_gb, si_k)
        tab_resolved += karten_resolved
        plan_write, plan_resolved = planung.planen(audit_id, r["rel_path"], wd, lw, new_pending, pend_fields)
        tab_resolved += plan_resolved
        needs_write = bool(to_write or dv_changes or need_header or converted or tab_write or struktur or karten_write
                           or plan_write)

        if needs_write and locked:
            _store_pending(audit_id, doc_id, new_pending)
            msg = ("In Word geöffnet – Aktualisierung folgt, sobald das Dokument geschlossen ist "
                   f"({len(to_write) + len(dv_changes)} Änderung(en) ausstehend).")
            return finish("wartet (in Word geöffnet)", msg, last_written=db.j(lw))
        # Änderungen zunächst im Speicher anwenden, danach berechnete Felder (REF/IF/Formeln) neu rechnen
        calc = 0
        warn = False
        if needs_write:
            if need_header:
                h = wd.ensure_standard_header(Path(r["rel_path"]).stem)
                if h:
                    res["aenderungen"].append(h)
                    # nach Einfügen der Kopfzeile alle Variablen setzen
                    dv_changes = dict(docvars)
            n, notes = wordsync.write_values(wd, fmap, to_write)
            res["hinweise"].extend(notes)
            for k, v in dv_changes.items():
                wd.set_docvar(k, v)
            for key, (tbl, start, rows) in tab_write.items():
                bericht.schreibe_tabelle(tbl, start, rows)
            for key, (tbl, werte_) in karten_write.items():
                (standorte.karte_x_schreiben if key.startswith("_kartex:") else standorte.karte_schreiben)(tbl, werte_)
            for key, (fn, rows) in plan_write.items():
                fn(rows)
        if not locked:
            calc = wd.refresh_refs() + feldberechnung.aktualisieren(wd)
            warn = feldberechnung.datumswarnung(wd, daten_ok(a["stammdaten"]))
        if needs_write or calc or warn:
            if not initial:
                b = wordsync.backup_file(path, folder / MANAGED_DIR / "sicherungen", r["rel_path"])
                res["sicherung"] = b.relative_to(folder).as_posix()
            if converted:
                res["aenderungen"].append(f"{converted} Platzhalter in Felder umgewandelt")
            try:
                wd.save(expected_mtime=mtime)
            except Exception as e:
                return finish("Fehler", str(e))
            if calc:
                res["aenderungen"].append(f"{calc} berechnete(s) Feld(er) aktualisiert (z. B. Standards in Tabellenköpfen)")
            if warn:
                res["aenderungen"].append("Hinweis zu Von/Bis " + ("ausgeblendet" if daten_ok(a["stammdaten"]) else "eingeblendet"))
            for k, v in to_write.items():
                lw[k] = v
            for key, (tbl, werte_) in karten_write.items():
                lw[key] = werte_
            if karten_write:
                res["aenderungen"].append(f"{len(karten_write)} Standort-Karteikarte(n) aktualisiert")
            res["aenderungen"].extend(struktur)
            for key, (tbl, start, rows) in tab_write.items():
                lw["_tab:" + key] = rows
                res["aenderungen"].append(f"Tabelle „{key}“ aktualisiert")
            for key, (fn, rows) in plan_write.items():
                lw[key] = rows
                res["aenderungen"].append(f"Tabelle „{key[5:]}“ aktualisiert")
            if to_write:
                res["aenderungen"].append(f"{len(to_write)} Feld(er) aktualisiert: " + ", ".join(
                    sorted(extra_fdefs[k]["label"] if k in extra_fdefs else k for k in to_write)))
            if dv_changes:
                res["aenderungen"].append("Kopfzeile: " + ", ".join(sorted(dv_changes)))
            with db.tx() as con:
                db.log(con, audit_id, "Dokument aktualisiert", f"{r['rel_path']}: " + "; ".join(res["aenderungen"]))
        _store_pending(audit_id, doc_id, new_pending)
        # Erledigte Prüfungen automatisch schließen (Word- und App-Wert wieder gleich)
        with db.tx() as con:
            for f in tab_resolved:
                con.execute("UPDATE pending SET resolved_at=?, resolution='automatisch (Werte stimmen überein)' "
                            "WHERE document_id=? AND field=? AND resolved_at IS NULL", (db.now(), doc_id, f))
            for p in con.execute("SELECT * FROM pending WHERE document_id=? AND resolved_at IS NULL", (doc_id,)).fetchall():
                info = docread.get(p["field"])
                fdef = fmap.get(p["field"], {})
                if info and wordsync.canonical(fdef, info["wert"]) == wordsync.canonical(fdef, app_vals.get(p["field"])):
                    con.execute("UPDATE pending SET resolved_at=?, resolution='automatisch (Werte stimmen überein)' WHERE id=?",
                                (db.now(), p["id"]))
        open_pending = db.conn().execute("SELECT COUNT(*) FROM pending WHERE document_id=? AND resolved_at IS NULL",
                                         (doc_id,)).fetchone()[0]
        newm = path.stat().st_mtime
        status = "Prüfung erforderlich" if open_pending else "aktuell"
        msg = f"{open_pending} Abweichung(en) zwischen Word und App prüfen" if open_pending else (
            "; ".join(res["aenderungen"]) if res["aenderungen"] else "Keine Änderungen nötig")
        fh = wordsync.file_hash(path) + "|" + hashlib.md5(stamp.encode()).hexdigest()
        res["felder_im_dokument"] = len(docread)
        return finish(status, msg, last_written=db.j(lw), file_mtime=newm, file_hash=fh)


def _plan_karten(a, wd, lw, new_pending, pend_fields, si: int = 1, si_filter: int | None = None):
    """Karteikarten „Standort-Nr.“ (A00F261) mit den weiteren Standorten befüllen (je Standard nur die relevanten)."""
    ks = standorte.karten(wd)
    if not ks:
        return {}, []
    weitere = standorte.weitere(a["stammdaten"], si_filter)
    write, resolved = {}, []
    for i, tbl in enumerate(ks):
        field = f"_karte:{i + 1}"
        soll = standorte.karte_soll(weitere[i] if i < len(weitere) else None)
        cur = standorte.karte_lesen(tbl)
        lwv = lw.get(field)
        if cur == soll:
            lw[field] = soll
            resolved.append(field)
            continue
        if field in pend_fields:
            continue
        if (lwv is None and not any(cur)) or cur == lwv:
            write[field] = (tbl, soll)
        else:
            kind = "word_aenderung" if lwv is not None and soll == lwv else "konflikt"
            new_pending.append((field, kind, cur, soll, lwv))
            pend_fields.add(field)
    # Zusatzangaben je Karte (Registriernummer, Sprachen, PDF/A3/A4, Geltungsbereich) – eigener Prüfpunkt
    for i, tbl in enumerate(ks):
        field = f"_kartex:{i + 1}"
        cur = standorte.karte_x_lesen(tbl)
        s_ = weitere[i] if i < len(weitere) else None
        if s_ is not None:   # individuelle Geltungsbereiche je Standort (Ben, 17.12.2026)
            from . import geltung
            s_ = {**s_, **geltung.karte(a["stammdaten"], si, s_)}
        soll = standorte.karte_x_soll(s_, cur, tbl)
        lwv = lw.get(field)
        if cur == soll:
            lw[field] = soll
            resolved.append(field)
            continue
        if field in pend_fields:
            continue
        if (lwv is None and standorte.karte_x_leer(cur)) or cur == lwv:
            write[field] = (tbl, soll)
        else:
            kind = "word_aenderung" if lwv is not None and soll == lwv else "konflikt"
            new_pending.append((field, kind, cur, soll, lwv))
            pend_fields.add(field)
    return write, resolved


def _plan_tables(audit_id, wd, lw, new_pending, pend_fields):
    """Tabellen VP/PA/Anm/IS im Bericht: was ist zu schreiben, was ist in Word geändert worden?"""
    found = bericht.finde_tabellen(wd)
    if not found:
        return {}, []
    soll = bericht.tabellen_zeilen(audit_id)
    write, resolved = {}, []
    for key, (tbl, start) in found.items():
        field = "_tab:" + key
        cur = bericht.lies_tabelle(tbl, start)
        if field not in lw:
            # Erster Kontakt: vorhandene Zeilen (Vorlagentext oder in Word Eingetragenes) bleiben oben stehen
            lw["_tabvorlage:" + key] = cur
            lw[field] = cur
        target = lw.get("_tabvorlage:" + key, []) + soll.get(key, [])
        lwv = lw.get(field)
        if cur == target:
            lw[field] = target
            resolved.append(field)
            continue
        if field in pend_fields:
            continue
        if cur == lwv:
            write[key] = (tbl, start, target)
        else:
            kind = "word_aenderung" if target == lwv else "konflikt"
            new_pending.append((field, kind, cur, target, lwv))
            pend_fields.add(field)
    return write, resolved


def audits_empty(fdef: dict, v) -> bool:
    if fdef.get("typ") == "checkbox" or isinstance(v, bool):
        return not v
    return is_empty(fdef, v)


def _store_pending(audit_id, doc_id, items):
    with db.tx() as con:
        for key, kind, docv, appv, lwv in items:
            ex = con.execute("SELECT id FROM pending WHERE document_id=? AND field=? AND resolved_at IS NULL",
                             (doc_id, key)).fetchone()
            vals = (kind, db.j(docv), db.j(appv), db.j(lwv))
            if ex:
                con.execute("UPDATE pending SET kind=?, doc_value=?, app_value=?, last_written=? WHERE id=?", (*vals, ex["id"]))
            else:
                con.execute("INSERT INTO pending(audit_id, document_id, field, kind, doc_value, app_value, last_written, created_at) "
                            "VALUES (?,?,?,?,?,?,?,?)", (audit_id, doc_id, key, *vals, db.now()))
                db.log(con, audit_id, "Abweichung in Word erkannt", f"Dokument {doc_id}, Feld {key}")


def list_pending(audit_id: str) -> list[dict]:
    fmap = fields()
    rows = db.conn().execute(
        "SELECT p.*, d.rel_path FROM pending p JOIN documents d ON d.id=p.document_id "
        "WHERE p.audit_id=? AND p.resolved_at IS NULL ORDER BY p.created_at", (audit_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("doc_value", "app_value", "last_written"):
            d[k] = db.pj(d[k])
        d["label"] = fmap.get(r["field"], {}).get("label", r["field"])
        d["typ"] = fmap.get(r["field"], {}).get("typ", "text")
        if r["field"].startswith(("_karte:", "_kartex:")):
            d["label"] = (f"Standort-Karteikarte {r['field'][7:]}" if r["field"].startswith("_karte:")
                          else f"Standort-Karteikarte {r['field'][8:]} (Registriernummer, Sprachen, Geltungsbereich)")
            d["typ"] = "textarea"
            d["tabelle"] = True
            for k in ("doc_value", "app_value"):
                d[k] = " | ".join(d[k] or []) or "(leer)"
        elif r["field"].startswith("_tab:"):
            d["label"] = f"Tabelle „{r['field'][5:]}“"
            d["typ"] = "textarea"
            d["tabelle"] = True
            for k in ("doc_value", "app_value"):
                d[k] = bericht.zeilen_text(d[k] or [])
        out.append(d)
    return out


def resolve_pending(audit_id: str, pid: int, aktion: str) -> dict:
    """aktion: 'word' (Wert aus Word in die App übernehmen) oder 'app' (App-Wert in Word schreiben)."""
    with audit_lock(audit_id):
        p = db.conn().execute("SELECT * FROM pending WHERE id=? AND audit_id=? AND resolved_at IS NULL",
                              (pid, audit_id)).fetchone()
        if not p:
            raise Fehler("Prüfpunkt nicht gefunden oder bereits erledigt.", 404)
        doc = db.conn().execute("SELECT * FROM documents WHERE id=? AND audit_id=?", (p["document_id"], audit_id)).fetchone()
        lw = db.pj(doc["last_written"], {})
        docv = db.pj(p["doc_value"])
        if aktion == "word":
            fmap = fields()
            if p["field"].startswith(("_tab:", "_karte:", "_kartex:")):
                raise Fehler("Eine Tabelle kann nicht automatisch in die App übernommen werden. Bitte die Einträge "
                             "(Feststellungen, Auditplanung, Teilnehmer) in der App so anpassen, wie es in Word steht, "
                             "oder „App-Wert in Word schreiben“ wählen.")
            if p["field"] in fmap:
                update_stammdaten(audit_id, {p["field"]: docv})
            else:
                werte = db.pj(doc["werte"], {})
                werte[p["field"]] = docv  # dokumentbezogener Wert (Dokument-Reiter)
                with db.tx() as con:
                    con.execute("UPDATE documents SET werte=? WHERE id=?", (db.j(werte), doc["id"]))
            lw[p["field"]] = docv
            text = "Wert aus Word übernommen"
        elif aktion == "app":
            lw[p["field"]] = docv  # Dokumentwert gilt als 'zuletzt geschrieben' -> App-Wert wird geschrieben
            text = "App-Wert in Word geschrieben (vorherige Fassung gesichert)"
        else:
            raise Fehler("Unbekannte Aktion.")
        with db.tx() as con:
            con.execute("UPDATE documents SET last_written=?, file_mtime=NULL WHERE id=?", (db.j(lw), doc["id"]))
            con.execute("UPDATE pending SET resolved_at=?, resolution=? WHERE id=?", (db.now(), text, pid))
            db.log(con, audit_id, "Abweichung entschieden", f"{doc['rel_path']} / {p['field']}: {text}")
        result = sync_all(audit_id)
        write_snapshot(audit_id)
        return result


# ============================================================ Öffnen im Finder / in Word

def open_path(path: Path, reveal: bool = False, app: str | None = None) -> str:
    if sys.platform != "darwin":
        return f"Öffnen wird nur auf dem Mac unterstützt: {path}"
    if reveal:
        cmd = ["open", "-R", str(path)]
    elif app:
        cmd = ["open", "-a", app, str(path)]
    else:
        cmd = ["open", str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 and app:
        subprocess.run(["open", str(path)])
    return "geöffnet"


def open_document(audit_id: str, doc_id: int) -> str:
    a = get_audit(audit_id)
    folder = audit_folder(a)
    r = db.conn().execute("SELECT * FROM documents WHERE id=? AND audit_id=?", (doc_id, audit_id)).fetchone()
    if not r or not folder:
        raise Fehler("Dokument nicht gefunden.", 404)
    p = folder / r["rel_path"]
    if not inside(folder, p) or not p.exists():
        raise Fehler("Datei nicht gefunden.", 404)
    app = cfg().get("word_app") if p.suffix.lower() in (".docx", ".doc", ".docm", ".dotx") else None
    return open_path(p, app=app)


# ============================================================ Auswirkungen einer Änderung

_anchor_cache: dict = {}


def _doc_anchors(path: Path) -> tuple[set, set]:
    """(Formularfeld-/Steuerelementnamen, verwendete Dokumentvariablen) eines Dokuments – gecacht."""
    try:
        st = path.stat()
    except OSError:
        return set(), set()
    key = (str(path), st.st_mtime)
    if key not in _anchor_cache:
        names, dvs = set(), set()
        try:
            if path.suffix.lower() in wordsync.CONVERT_SUFFIXES:
                import tempfile
                with tempfile.TemporaryDirectory() as td:
                    t = Path(td) / "x.docx"
                    wordsync.dotx_to_docx(path, t)
                    wd = wordsync.WordDoc(t)
            else:
                wd = wordsync.WordDoc(path)
            names = set(wd.formfields) | set(wd.sdts)
            dvs = set(wd.docvar_fields)
            if not wd.header_has_docvars and cfg().get("kopfzeile_ergaenzen", True):
                dvs |= {"Organisation", "ZAListe", "Stand"}  # Kopfzeile wird ergänzt
        except Exception:
            pass
        _anchor_cache[key] = (names, dvs)
    return _anchor_cache[key]


def betroffene_dokumente(audit_id: str, keys: list[str], sync: dict | None = None) -> dict:
    """Welche Dokumente enthalten Felder, die von den geänderten Stammdaten abhängen?"""
    a = get_audit(audit_id)
    fmap = fields()
    c = cfg()
    keys = list(dict.fromkeys(keys))
    # Feldname im Dokument -> Stammdatenfeld
    docnames: dict[str, str] = {}
    for k in keys:
        f = fmap.get(k, {})
        if f.get("typ") == "optionsgruppe":
            for cb in f.get("checkboxen", {}).values():
                docnames[cb] = k
        else:
            docnames[k] = k
    for d, src in c.get("abgeleitete_felder", {}).items():
        if src in keys:
            docnames.setdefault(d, src)
    dv_hit: dict[str, list[str]] = {}
    for name, tpl in c.get("dokumentvariablen", {}).items():
        used = set(re.findall(r"\{([A-Za-z0-9_]+)\}", tpl))
        if "Jahr" in used:
            used.add("Von")
        hit = [k for k in keys if k in used]
        if hit:
            dv_hit[name] = hit

    if a["phase"] == "angelegt" and a["folder"]:
        folder = Path(a["folder"])
        rows = db.conn().execute("SELECT * FROM documents WHERE audit_id=? ORDER BY rel_path", (audit_id,)).fetchall()
        docs = [(r["rel_path"], folder / r["rel_path"], r) for r in rows]
        modus = "angelegt"
    else:
        root = vorlagen_root(a)
        rows = db.conn().execute("SELECT rel_path FROM selections WHERE audit_id=? AND selected=1", (audit_id,)).fetchall()
        docs = [(r["rel_path"], root / r["rel_path"], None) for r in rows]
        modus = "entwurf"
    sync_by = {d.get("datei"): d for d in (sync or {}).get("dokumente", [])}
    out = []
    nicht_betroffen = 0
    for rel, path, row in docs:
        sfx = path.suffix.lower()
        if sfx not in wordsync.EDITABLE_SUFFIXES and sfx not in wordsync.CONVERT_SUFFIXES:
            continue
        if row is not None and not row["managed"]:
            continue
        names, dvs = _doc_anchors(path)
        felder_hit = sorted({docnames[n] for n in names if n in docnames})
        kopf = sorted({k for dv in dvs if dv in dv_hit for k in dv_hit[dv]})
        if "Standorte" in keys and "Standorte" not in felder_hit and (
                (sync_by.get(rel) or {}).get("aenderungen") or names & {"Standortliste", "nSites", "Standort"}):
            felder_hit.append("Standorte")  # Zeilen/Karteikarten/Standortliste
        if not felder_hit and not kopf:
            nicht_betroffen += 1
            continue
        betr = sorted(set(felder_hit) | set(kopf))
        entry = {"datei": rel, "felder": [fmap.get(k, {}).get("label", k) for k in betr],
                 "kopfzeile": bool(kopf)}
        if modus == "angelegt":
            s_ = sync_by.get(rel) or {}
            st = s_.get("status") or (row["sync_status"] if row is not None else "")
            entry["status"] = st
            entry["meldung"] = s_.get("meldung") or (row["sync_message"] if row is not None else "")
            entry["aktualisiert"] = bool(s_.get("aenderungen"))
        else:
            entry["status"] = "wird beim Anlegen befüllt"
        out.append(entry)
    return {"modus": modus, "felder": [fmap.get(k, {}).get("label", k) for k in keys],
            "dokumente": out, "nicht_betroffen": nicht_betroffen}
