"""Rückgängig (Ben, 16.12.2026): versehentlich Gelöschtes oder Geändertes zurückholen.

Jede schreibende Anfrage ist ein Schritt (db.undo_start). Protokolliert werden je Audit die Einträge (items: angelegt,
geändert, gelöscht), die Stammdaten und Dateien, die nach „entfernt“ verschoben wurden (db.verschieben).
Zurückgenommen wird immer vom neuesten Schritt an rückwärts.
"""
from __future__ import annotations

import json
import shutil
from collections import Counter
from pathlib import Path

from . import audits, db

AUFBEWAHREN_TAGE = 30
MAX_SCHRITTE = 300

ARTEN = {
    "feststellung": ("Feststellung", "Feststellungen"), "massnahme": ("Maßnahme", "Maßnahmen"),
    "atbefund": ("Audittrail-Punkt", "Audittrail-Punkte"), "atfrage": ("Audittrail-Frage", "Audittrail-Fragen"),
    "atdokument": ("Audittrail-Dokument", "Audittrail-Dokumente"), "atrecherche": ("Recherche", "Recherchen"),
    "eigennotiz": ("Notiz", "Notizen"), "eigendatei": ("Datei/Screenshot", "Dateien/Screenshots"),
    "vorschlag": ("Feststellungsvorschlag", "Feststellungsvorschläge"),
    "conotiz": ("Co-Auditoren-Notiz", "Co-Auditoren-Notizen"), "codatei": ("Co-Auditoren-Datei", "Co-Auditoren-Dateien"),
    "covorschlag": ("Co-Auditoren-Vorschlag", "Co-Auditoren-Vorschläge"),
    "teilnehmer": ("Teilnehmer", "Teilnehmer"), "audittag": ("Audittag", "Audittage"),
    "beleg": ("Beleg", "Belege"), "reise": ("Reise", "Reisen"),
}
VERB = {"insert": "angelegt", "update": "geändert", "delete": "gelöscht"}


def _art(kind: str, n: int) -> str:
    e, m = ARTEN.get(kind or "", (kind or "Eintrag", kind or "Einträge"))
    return f"{e}" if n == 1 else f"{n} {m}"


def beschreibung(zeilen: list) -> str:
    z = Counter()
    teile = []
    for r in zeilen:
        if r["op"] in VERB:
            z[(r["op"], r["kind"])] += 1
    # gelöscht zuerst (das wird am häufigsten gesucht), dann geändert, dann angelegt
    for op in ("delete", "update", "insert"):
        for (o, k), n in sorted(z.items(), key=lambda x: -x[1]):
            if o == op:
                teile.append(f"{_art(k, n)} {VERB[op]}")
    if any(r["op"] == "stammdaten" for r in zeilen):
        teile.append("Stammdaten geändert")
    dateien = sum(1 for r in zeilen if r["op"] == "datei")
    if dateien and not teile:
        teile.append(f"{dateien} Datei(en) entfernt")
    return ", ".join(teile[:4]) + (" …" if len(teile) > 4 else "") or "Änderung"


def _aufraeumen(audit_id: str) -> None:
    c = db.conn()
    with db.tx() as con:
        con.execute(f"DELETE FROM undo_log WHERE am < datetime('now', 'localtime', '-{AUFBEWAHREN_TAGE} days')")
        alt = [r[0] for r in c.execute("SELECT gruppe FROM undo_log WHERE audit_id=? GROUP BY gruppe ORDER BY MAX(id) DESC "
                                        "LIMIT -1 OFFSET ?", (audit_id, MAX_SCHRITTE)).fetchall()]
        for g in alt:
            con.execute("DELETE FROM undo_log WHERE gruppe=? AND audit_id=?", (g, audit_id))


def _gruppen(audit_id: str, n: int = 25) -> list[dict]:
    c = db.conn()
    out = []
    for r in c.execute("SELECT gruppe, MAX(id) AS letzte, MAX(am) AS am FROM undo_log WHERE audit_id=? GROUP BY gruppe "
                       "ORDER BY letzte DESC LIMIT ?", (audit_id, n)).fetchall():
        zeilen = []
        for z in c.execute("SELECT op, kind, item_id, data FROM undo_log WHERE gruppe=? AND audit_id=?", (r["gruppe"], audit_id)).fetchall():
            op = z["op"]
            if op == "update":   # Ausblenden (Status „gelöscht“) heißt für Ben „gelöscht“
                jetzt = c.execute("SELECT data FROM items WHERE id=? AND audit_id=?", (z["item_id"], audit_id)).fetchone()
                vorher = json.loads(z["data"] or "{}").get("status")
                if jetzt and json.loads(jetzt["data"] or "{}").get("status") == "geloescht" and vorher != "geloescht":
                    op = "delete"
            zeilen.append({"op": op, "kind": z["kind"]})
        out.append({"gruppe": r["gruppe"], "am": r["am"], "beschreibung": beschreibung(zeilen)})
    return out


def liste(audit_id: str) -> dict:
    audits.get_audit(audit_id)
    _aufraeumen(audit_id)
    return {"schritte": _gruppen(audit_id)}


def _eine(audit_id: str, gruppe: str) -> tuple[list, set]:
    """Eine Gruppe zurücknehmen (rückwärts). Gibt Hinweise und betroffene Arten zurück."""
    c = db.conn()
    zeilen = c.execute("SELECT * FROM undo_log WHERE gruppe=? AND audit_id=? ORDER BY id DESC", (gruppe, audit_id)).fetchall()
    hinweise, arten = [], set()
    alt = db.undo_aktuell()
    db.undo_setzen(None)   # das Zurücknehmen selbst wird nicht protokolliert
    try:
        with db.tx() as con:
            for r in zeilen:
                arten.add(r["kind"] if r["op"] in VERB else r["op"])
                if r["op"] == "insert":
                    con.execute("DELETE FROM items WHERE id=? AND audit_id=?", (r["item_id"], audit_id))
                elif r["op"] in ("delete", "update"):
                    da = con.execute("SELECT 1 FROM items WHERE id=? AND audit_id=?", (r["item_id"], audit_id)).fetchone()
                    if da:
                        con.execute("UPDATE items SET data=?, position=?, updated_at=? WHERE id=? AND audit_id=?",
                                    (r["data"], r["position"], db.now(), r["item_id"], audit_id))
                    else:
                        con.execute("INSERT INTO items(id, audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                                    (r["item_id"], audit_id, r["kind"], r["data"], r["position"] or 0,
                                     r["created_at"] or db.now(), db.now()))
                elif r["op"] == "stammdaten":
                    con.execute("UPDATE audits SET stammdaten=?, na=?, updated_at=? WHERE id=?",
                                (r["data"], r["kind"] or "[]", db.now(), audit_id))
                elif r["op"] == "datei":
                    d = json.loads(r["data"] or "{}")
                    von, nach = Path(d.get("von", "")), Path(d.get("nach", ""))
                    if nach.is_file() and not von.exists():
                        von.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(nach), str(von))
                    elif not nach.is_file():
                        hinweise.append(f"Datei nicht mehr vorhanden: {nach.name}")
                    else:
                        hinweise.append(f"„{von.name}“ gibt es schon wieder – die entfernte Fassung bleibt unter {nach.parent}")
            con.execute("DELETE FROM undo_log WHERE gruppe=? AND audit_id=?", (gruppe, audit_id))
            db.log(con, audit_id, "Rückgängig", f"{len(zeilen)} Änderung(en)")
    finally:
        db.undo_setzen(alt)
    return hinweise, arten


def zuruecknehmen(audit_id: str, bis: str | None = None) -> dict:
    a = audits.get_audit(audit_id)
    gruppen = _gruppen(audit_id, MAX_SCHRITTE)
    if not gruppen:
        raise audits.Fehler("Es gibt nichts rückgängig zu machen.")
    if bis and bis not in [g["gruppe"] for g in gruppen]:
        raise audits.Fehler("Dieser Schritt kann nicht mehr rückgängig gemacht werden.")
    erledigt, hinweise, arten = [], [], set()
    for g in gruppen:
        h, ar = _eine(audit_id, g["gruppe"])
        erledigt.append(g["beschreibung"])
        hinweise += h
        arten |= ar
        if not bis or g["gruppe"] == bis:
            break
    audits.write_snapshot(audit_id)
    return {"ok": True, "zurueckgenommen": erledigt, "hinweise": hinweise,
            "dokumente": bool(arten & {"feststellung", "massnahme", "stammdaten"}) and a.get("phase") == "angelegt"}
