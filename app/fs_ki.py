"""KI-Fassung der Feststellungen automatisch im Hintergrund (Ben, 16.12.2026).

Liegt eine Feststellung in der Feststellungsliste, entsteht der „Sachverhalt – KI-angepasst“ ohne Klick auf
„✨ Mit KI formulieren“: aus „Mein Text“ (rohtext) mit dem Prompt der Einstufung (Seite Prompts).

- „Mein Text“ leer → der vorhandene Sachverhalt wird „Mein Text“ (übernommener Ausgangstext), dann formuliert.
- ki_quelle merkt sich, zu welchem Text und welcher Einstufung der Sachverhalt gehört. Ändert Ben „Mein Text“
  oder die Einstufung (ohne selbst den Sachverhalt zu ändern), wird neu formuliert.
- Ändert Ben den Sachverhalt selbst, bleibt er stehen (server.put_item setzt dann ki_quelle).
- Der vorige Sachverhalt bleibt in sachverhalt_vorher („Vorigen Text wiederherstellen“ im Dialog).
- Ohne gewählte KI wird nur „Mein Text“ nachgetragen. KI-Fehler: Hinweis am Eintrag, neuer Versuch nach 30 min.
"""
from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta

from . import audits, db, fs_norm, ki

_lock = threading.Lock()
_laeuft: set = set()
_nochmal: set = set()
WARTEN_NACH_FEHLER = timedelta(minutes=30)


def _n(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def quelle(d: dict) -> str:
    """Schlüssel, zu dem ein KI-Sachverhalt gehört: Mein Text + Einstufung."""
    return f"{_n(d.get('rohtext'))}\x1f{_n(d.get('einstufung'))}"


def _laden(audit_id: str) -> list:
    rows = db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind='feststellung' ORDER BY position, id",
                             (audit_id,)).fetchall()
    return [(r["id"], db.pj(r["data"], {})) for r in rows]


def _aendern(audit_id: str, iid: int, fn) -> bool:
    """Eintrag frisch lesen, fn(d) anwenden (True = geändert) und in derselben Transaktion speichern –
    so geht nichts verloren, was eine Anfrage inzwischen geschrieben hat (z. B. nk_datei)."""
    with db.tx() as con:
        r = con.execute("SELECT data FROM items WHERE id=? AND audit_id=? AND kind='feststellung'", (iid, audit_id)).fetchone()
        if not r:
            return False
        d = db.pj(r["data"], {})
        if not fn(d):
            return False
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), iid, audit_id))
        return True


def _vorbereiten(d: dict) -> bool:
    """Ältere Einträge einordnen (ohne KI). True = geändert."""
    if "ki_quelle" in d:
        return False
    roh, sv = _n(d.get("rohtext")), _n(d.get("sachverhalt"))
    if not roh and sv:
        d["rohtext"] = d.get("sachverhalt")   # Ausgangstext als „Mein Text“ (Ben: Feld war leer)
        return True
    if roh and sv and roh != sv and not d.get("ki_hinweis"):
        d["ki_quelle"] = quelle(d)            # schon eine KI- bzw. eigene Fassung vorhanden
        return True
    return False


def offen(d: dict) -> bool:
    """Braucht dieser Eintrag (noch) eine KI-Fassung?"""
    if not _n(d.get("rohtext")):
        return False
    if d.get("ki_quelle") == quelle(d) and not ki.gerust(d.get("sachverhalt")):
        return False   # Formulargerüst statt Sachverhalt (Ben, 16.12.2026) wird immer neu formuliert
    f = d.get("ki_fehler") or {}
    if f.get("quelle") == quelle(d):
        try:
            if datetime.now() - datetime.fromisoformat(f.get("am")) < WARTEN_NACH_FEHLER:
                return False
        except (TypeError, ValueError):
            pass
    return True


def nachziehen(audit_id: str) -> dict:
    """Alle Feststellungen des Audits durchgehen; je offene eine KI-Anfrage, jede sofort gespeichert."""
    geaendert, formuliert, fehler, doku = False, 0, [], False
    stds = _standards(audit_id)
    eintraege = _laden(audit_id)
    for iid, d in eintraege:
        if _vorbereiten(dict(d)) and _aendern(audit_id, iid, _vorbereiten):
            geaendert = True
        _vorbereiten(d)
        # Normbezüge aus dem (KI-)Sachverhalt übernehmen: Hauptbezug + weitere (Ben, 16.12.2026)
        vorher = d.get("kriterium")
        if fs_norm.anwenden(dict(d), stds) and _aendern(audit_id, iid, lambda x: fs_norm.anwenden(x, stds)):
            geaendert = True
            fs_norm.anwenden(d, stds)
            doku = doku or d.get("kriterium") != vorher
    todo = [(iid, d) for iid, d in eintraege if offen(d)]
    from . import fortschritt
    for i, (iid, d) in enumerate(todo):
        einst = _n(d.get("einstufung")) or "Anmerkung"
        if not ki.status(f"feststellung_{einst}").get("bereit"):
            continue
        fortschritt.melden(f"Feststellung {d.get('nr') or iid} formulieren", i, len(todo))
        q = quelle(d)
        try:
            text = ki.formulieren("feststellung", d.get("rohtext") or "",
                                  {"einstufung": einst, "normbezug": d.get("kriterium") or "", "bereich": d.get("bereich") or ""},
                                  audit_id)
            neu, err = text, None
        except ki.KiFehler as e:
            neu, err = None, str(e)
        ergebnis = {}

        def setzen(jetzt):
            if quelle(jetzt) != q or _n(jetzt.get("sachverhalt")) != _n(d.get("sachverhalt")):
                return False   # inzwischen von Ben geändert → nichts überschreiben
            if err:
                jetzt["ki_fehler"] = {"quelle": q, "am": datetime.now().isoformat(timespec="seconds"), "text": err}
                jetzt["ki_hinweis"] = f"KI-Formulierung nicht möglich: {err}"
            else:
                if _n(jetzt.get("sachverhalt")) and _n(jetzt.get("sachverhalt")) != _n(neu):
                    jetzt["sachverhalt_vorher"] = jetzt.get("sachverhalt")
                jetzt["sachverhalt"], jetzt["ki_quelle"] = neu, q
                fs_norm.anwenden(jetzt, stds)
                jetzt.pop("ki_fehler", None)
                jetzt.pop("ki_hinweis", None)
                ergebnis["ok"] = True
            return True
        if _aendern(audit_id, iid, setzen):
            geaendert = True
            if err:
                fehler.append(err)
            elif ergebnis.get("ok"):
                formuliert += 1
    if formuliert or doku:
        _dokumente(audit_id)
    return {"formuliert": formuliert, "fehler": fehler, "geaendert": geaendert}


def _standards(audit_id: str) -> list:
    try:
        return fs_norm.standards(audits.get_audit(audit_id).get("stammdaten") or {})
    except Exception:
        return []


def _dokumente(audit_id: str) -> None:
    """Neue Texte in die Auditdokumente übertragen (Word-Änderungen laufen wie immer über den Abgleich)."""
    try:
        a = audits.get_audit(audit_id)
        audits.write_snapshot(audit_id)
        if a["phase"] == "angelegt" and audits.audit_folder(a):
            audits.sync_all(audit_id)
        if (a.get("zertstelle") or "TNC") != "DQS":
            from . import zf_wachsen
            zf_wachsen.anstossen(audit_id)
    except Exception as e:
        print(f"Feststellungen: Auditdokumente nicht aktualisiert: {e}")


def braucht_arbeit(audit_id: str) -> int:
    """Zahl der Einträge, bei denen etwas nachzutragen oder zu formulieren ist."""
    stds = _standards(audit_id)
    return sum(1 for _, d in _laden(audit_id) if _vorbereiten(dict(d)) or offen(d) or fs_norm.anwenden(dict(d), stds))


def _mit_ki(audit_id: str) -> bool:
    """Gibt es offene Einträge, deren Einstufung eine KI gewählt hat?"""
    for _, d in _laden(audit_id):
        _vorbereiten(d)
        if offen(d) and ki.status(f"feststellung_{_n(d.get('einstufung')) or 'Anmerkung'}").get("bereit"):
            return True
    return False


def laeuft(audit_id: str) -> bool:
    with _lock:
        return audit_id in _laeuft


def anstossen(audit_id: str, warten: bool = False) -> bool:
    """Im Hintergrund nachziehen (eine Ausführung je Audit; Änderungen währenddessen → danach noch ein Durchlauf)."""
    with _lock:
        if audit_id in _laeuft:
            _nochmal.add(audit_id)
            return True
    if not braucht_arbeit(audit_id):
        return False
    with _lock:
        _laeuft.add(audit_id)

    def lauf():
        from . import fortschritt
        try:
            while True:
                with _lock:
                    _nochmal.discard(audit_id)
                if _mit_ki(audit_id):
                    fortschritt.als_job("Feststellungen mit KI formulieren", audit_id, f"#/audit/{audit_id}/feststellung",
                                        f"fs-ki-{audit_id}", lambda: nachziehen(audit_id))
                else:
                    nachziehen(audit_id)   # nur „Mein Text“ nachtragen, keine KI
                with _lock:
                    if audit_id not in _nochmal:
                        break
        except Exception as e:
            print(f"Feststellungen nicht formuliert: {e}")
        finally:
            with _lock:
                _laeuft.discard(audit_id)
                _nochmal.discard(audit_id)
    if warten:
        lauf()
    else:
        threading.Thread(target=lauf, daemon=True).start()
    return True
