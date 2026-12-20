"""SQLite-Datenhaltung. Jede auditbezogene Tabelle trägt audit_id als Pflichtfeld,
alle Abfragen filtern darüber – Daten verschiedener Audits werden nie vermischt."""
from __future__ import annotations

import json
import shutil
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, date
from pathlib import Path

from . import config

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS audits (
    id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    phase TEXT NOT NULL DEFAULT 'entwurf',      -- entwurf | bestaetigt | angelegt
    status TEXT NOT NULL DEFAULT 'Entwurf',     -- Bearbeitungsstatus (Liste)
    stammdaten TEXT NOT NULL DEFAULT '{}',
    quellen TEXT NOT NULL DEFAULT '{}',         -- feld -> {datei, fundstelle, wert}
    kandidaten TEXT NOT NULL DEFAULT '[]',      -- ausgelesene Werte aus Quelldokumenten
    confirmed_at TEXT,
    confirmed_hash TEXT,
    folder TEXT,
    archived INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS selections (
    audit_id TEXT NOT NULL REFERENCES audits(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,                     -- relativ zum Vorlagenordner
    selected INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'ausgewählt',  -- ausgewählt | übernommen | konflikt | übersprungen
    target_rel TEXT,                            -- relativ zum Auditordner
    copied_at TEXT,
    source_mtime REAL,
    source_hash TEXT,
    message TEXT,
    PRIMARY KEY (audit_id, rel_path)
);
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id TEXT NOT NULL REFERENCES audits(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    origin TEXT NOT NULL,                       -- vorlage | nachtrag | bericht | extern
    managed INTEGER NOT NULL DEFAULT 1,
    last_sync TEXT,
    sync_status TEXT NOT NULL DEFAULT 'neu',
    sync_message TEXT,
    last_written TEXT NOT NULL DEFAULT '{}',    -- feld -> zuletzt von der App geschriebener Wert
    file_mtime REAL,
    file_hash TEXT,
    UNIQUE (audit_id, rel_path)
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id TEXT NOT NULL REFERENCES audits(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    position INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_items_audit ON items(audit_id, kind);
CREATE TABLE IF NOT EXISTS pending (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id TEXT NOT NULL REFERENCES audits(id) ON DELETE CASCADE,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    field TEXT NOT NULL,
    kind TEXT NOT NULL,                         -- word_aenderung | konflikt
    doc_value TEXT,
    app_value TEXT,
    last_written TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    resolution TEXT
);
CREATE TABLE IF NOT EXISTS changelog (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id TEXT NOT NULL REFERENCES audits(id) ON DELETE CASCADE,
    ts TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT
);
"""

_local = threading.local()
_write_lock = threading.RLock()


def db_path() -> Path:
    return config.data_dir() / "auditmanager.db"


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    path = str(db_path())
    if c is None or getattr(_local, "path", None) != path:
        c = sqlite3.connect(path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        c.execute("PRAGMA journal_mode = WAL")
        c.create_function("undo_gruppe", 0, lambda: (getattr(_local, "undo", None) or (None, ""))[0])
        c.create_function("undo_titel", 0, lambda: (getattr(_local, "undo", None) or (None, ""))[1])
        _local.conn = c
        _local.path = path
        _local.undo_bereit = False
        _undo_trigger(c)
    return c


# ------------------------------------------------------------------ Rückgängig (Ben, 16.12.2026)
# Jede schreibende Anfrage bildet eine Gruppe. Solange eine Gruppe gesetzt ist, protokollieren (temporäre, nur für
# diese Verbindung angelegte) Trigger den vorherigen Stand jeder geänderten Zeile in undo_log; rueckgaengig.py stellt
# ihn wieder her. Automatische Hintergrundarbeiten (ohne Gruppe) werden nicht protokolliert.

UNDO_SCHEMA = """
CREATE TABLE IF NOT EXISTS undo_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    gruppe TEXT NOT NULL,
    titel TEXT,
    audit_id TEXT,
    op TEXT NOT NULL,             -- insert | update | delete (items), stammdaten (audits), datei (verschoben)
    item_id INTEGER,
    kind TEXT,
    data TEXT,
    position INTEGER,
    created_at TEXT,
    updated_at TEXT,
    am TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_undo_audit ON undo_log(audit_id, gruppe);
"""

_UNDO_TRIGGER = """
CREATE TEMP TRIGGER IF NOT EXISTS undo_items_ins AFTER INSERT ON main.items WHEN undo_gruppe() IS NOT NULL BEGIN
  INSERT INTO undo_log(gruppe, titel, audit_id, op, item_id, kind, am)
  VALUES (undo_gruppe(), undo_titel(), NEW.audit_id, 'insert', NEW.id, NEW.kind, datetime('now', 'localtime'));
END;
CREATE TEMP TRIGGER IF NOT EXISTS undo_items_upd AFTER UPDATE ON main.items
  WHEN undo_gruppe() IS NOT NULL AND (OLD.data IS NOT NEW.data OR OLD.position IS NOT NEW.position) BEGIN
  INSERT INTO undo_log(gruppe, titel, audit_id, op, item_id, kind, data, position, created_at, updated_at, am)
  VALUES (undo_gruppe(), undo_titel(), OLD.audit_id, 'update', OLD.id, OLD.kind, OLD.data, OLD.position, OLD.created_at,
          OLD.updated_at, datetime('now', 'localtime'));
END;
CREATE TEMP TRIGGER IF NOT EXISTS undo_items_del AFTER DELETE ON main.items WHEN undo_gruppe() IS NOT NULL BEGIN
  INSERT INTO undo_log(gruppe, titel, audit_id, op, item_id, kind, data, position, created_at, updated_at, am)
  VALUES (undo_gruppe(), undo_titel(), OLD.audit_id, 'delete', OLD.id, OLD.kind, OLD.data, OLD.position, OLD.created_at,
          OLD.updated_at, datetime('now', 'localtime'));
END;
CREATE TEMP TRIGGER IF NOT EXISTS undo_audits_upd AFTER UPDATE ON main.audits
  WHEN undo_gruppe() IS NOT NULL AND (OLD.stammdaten IS NOT NEW.stammdaten OR OLD.na IS NOT NEW.na) BEGIN
  INSERT INTO undo_log(gruppe, titel, audit_id, op, kind, data, am)
  VALUES (undo_gruppe(), undo_titel(), OLD.id, 'stammdaten', OLD.na, OLD.stammdaten, datetime('now', 'localtime'));
END;
"""


def _undo_trigger(c: sqlite3.Connection) -> None:
    if getattr(_local, "undo_bereit", False):
        return
    try:
        c.executescript(UNDO_SCHEMA + _UNDO_TRIGGER)
        _local.undo_bereit = True
    except sqlite3.OperationalError:   # neue Datenbank: Tabellen entstehen erst in init()
        pass


def undo_start(titel: str = "") -> tuple:
    """Neue Gruppe für die laufende Anfrage (dieser Thread)."""
    g = (uuid.uuid4().hex, titel[:200])
    _local.undo = g
    return g


def undo_setzen(g) -> None:
    _local.undo = g


def undo_aktuell():
    return getattr(_local, "undo", None)


def verschieben(audit_id: str, quelle, ziel) -> None:
    """Datei wiederherstellbar verschieben (nach „entfernt“) und für „Rückgängig“ vormerken."""
    shutil.move(str(quelle), str(ziel))
    g = undo_aktuell()
    if g:
        with tx() as c:
            c.execute("INSERT INTO undo_log(gruppe, titel, audit_id, op, data, am) VALUES (?,?,?,?,?,datetime('now','localtime'))",
                      (g[0], g[1], audit_id, "datei", json.dumps({"von": str(quelle), "nach": str(ziel)}, ensure_ascii=False)))


def init() -> None:
    c = conn()
    c.executescript(SCHEMA)
    _local.undo_bereit = False
    _undo_trigger(c)
    _hinweis_zu_anmerkung(c)
    cols = {r[1] for r in c.execute("PRAGMA table_info(documents)")}
    if "werte" not in cols:  # Werte, die nur dieses Dokument betreffen (Dokument-Reiter)
        c.execute("ALTER TABLE documents ADD COLUMN werte TEXT NOT NULL DEFAULT '{}'")
    if "na" not in cols:  # Felder, die in diesem Dokument als „n.A.“ (nicht anwendbar) markiert sind
        c.execute("ALTER TABLE documents ADD COLUMN na TEXT NOT NULL DEFAULT '[]'")
    if "vorlage" not in cols:  # Vorlage, aus der das Dokument stammt (für „Haken entfernen“)
        c.execute("ALTER TABLE documents ADD COLUMN vorlage TEXT")
        c.execute("UPDATE documents SET vorlage=(SELECT s.rel_path FROM selections s WHERE s.audit_id=documents.audit_id "
                  "AND s.target_rel=documents.rel_path) WHERE origin='vorlage'")
    if "standard" not in cols:  # Dokumente, die es je Standard einmal gibt (z. B. Freigabeprotokoll)
        c.execute("ALTER TABLE documents ADD COLUMN standard TEXT")
    if "auditor" not in cols:  # Dokumente, die es je Auditor einmal gibt (z. B. Notizen)
        c.execute("ALTER TABLE documents ADD COLUMN auditor TEXT")
    acols = {r[1] for r in c.execute("PRAGMA table_info(audits)")}
    if "na" not in acols:  # Stammdatenfelder, die als „n.A.“ markiert sind
        c.execute("ALTER TABLE audits ADD COLUMN na TEXT NOT NULL DEFAULT '[]'")
    if "art" not in acols:  # audit | transfer (Transferaudit, eigene Kategorie auf der Startseite)
        c.execute("ALTER TABLE audits ADD COLUMN art TEXT NOT NULL DEFAULT 'audit'")
    if "zertstelle" not in acols:  # Zertifizierungsstelle (Ben, 15.12.2026): TNC (alles Bisherige) | DQS
        c.execute("ALTER TABLE audits ADD COLUMN zertstelle TEXT NOT NULL DEFAULT 'TNC'")
    if "variante" not in acols:  # KRITIS-Audit: Prüfumfang kritis | sza | kritis_sza (Ben, 18.12.2026)
        c.execute("ALTER TABLE audits ADD COLUMN variante TEXT NOT NULL DEFAULT ''")
    if "jahr" not in acols:  # beim Anlegen gewähltes Auditjahr (Startmaske/Jahresreiter, Ben 18.12.2026)
        c.execute("ALTER TABLE audits ADD COLUMN jahr TEXT NOT NULL DEFAULT ''")
    # Ben (20.12.2026): „Transfer“ ist die Art des Audits, kein Status – Transferaudits haben dieselben Status
    c.execute("UPDATE audits SET status='Entwurf' WHERE art='transfer' AND status='Transfer'")
    c.commit()
    backup_db()


def backup_db() -> None:
    """Einmal täglich eine Kopie der Datenbank sichern (max. 30 Stück)."""
    src = db_path()
    if not src.exists():
        return
    bdir = config.data_dir() / "sicherungen" / "datenbank"
    bdir.mkdir(parents=True, exist_ok=True)
    target = bdir / f"auditmanager_{date.today().isoformat()}.db"
    if not target.exists():
        b = sqlite3.connect(str(target))
        with b:
            conn().backup(b)
        b.close()
    old = sorted(bdir.glob("auditmanager_*.db"))
    for p in old[:-30]:
        try:
            p.unlink()
        except OSError:
            pass


@contextmanager
def tx():
    with _write_lock:
        c = conn()
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise


def j(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def pj(s, default=None):
    if s is None:
        return default
    try:
        return json.loads(s)
    except (TypeError, json.JSONDecodeError):
        return default


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def log(c: sqlite3.Connection, audit_id: str, action: str, detail: str = "") -> None:
    c.execute("INSERT INTO changelog(audit_id, ts, action, detail) VALUES (?,?,?,?)",
              (audit_id, now(), action, detail))


def audit_row(audit_id: str) -> sqlite3.Row | None:
    return conn().execute("SELECT * FROM audits WHERE id=?", (audit_id,)).fetchone()


def audit_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["stammdaten"] = pj(d["stammdaten"], {})
    d["quellen"] = pj(d["quellen"], {})
    d["kandidaten"] = pj(d["kandidaten"], [])
    d["na"] = pj(d.get("na") or "[]", [])
    d["archived"] = bool(d["archived"])
    return d


def _hinweis_zu_anmerkung(c: sqlite3.Connection) -> int:
    """Ben (16.12.2026): Einstufung „Hinweis“ gibt es nicht mehr – in allen Audits zu „Anmerkung“ zusammenführen
    (Feststellungen, Vorschläge, Co-Auditoren-Vorschläge, Audittrail usw.)."""
    n = 0
    for r in c.execute("SELECT id, data FROM items WHERE data LIKE '%Hinweis%'").fetchall():
        try:
            d = json.loads(r["data"])
        except (TypeError, ValueError):
            continue
        if not isinstance(d, dict):
            continue
        geaendert = False
        for k in ("einstufung", "einstufung_vorher", "einstufung_alt"):
            if str(d.get(k) or "").strip().lower() == "hinweis":
                d[k], geaendert = "Anmerkung", True
        if geaendert:
            c.execute("UPDATE items SET data=? WHERE id=?", (json.dumps(d, ensure_ascii=False), r["id"]))
            n += 1
    if n:
        c.commit()
    return n
