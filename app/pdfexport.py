"""PDF aus einem Word-Dokument des Auditordners erzeugen (Knopf „PDF erzeugen“ auf jeder Dokumentseite).

Wunsch Ben (14.12.2026): PDF im selben Ordner wie das Word-Dokument ablegen. Liegt dort schon eine PDF mit
demselben Namen, wird immer gefragt: überschreiben (die alte PDF wird vorher unter .auditmanager/sicherungen
gesichert) oder beide behalten (neue Datei „Name (2).pdf“).

Umwandlung auf dem Mac mit Microsoft Word (AppleScript, beste Treue zu Formularfeldern und Layout), sonst mit
LibreOffice. Word ist sandboxed: Word speichert die PDF in seinen eigenen Container-Ordner, die App verschiebt sie
von dort in den Auditordner. Ist das Dokument in Word geöffnet, wird der aktuelle Stand in Word verwendet
(auch ungespeicherte Änderungen) und das Dokument bleibt offen.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
import sys
import tempfile
import time
import uuid
from pathlib import Path

from . import audits, db, wordsync

WORD_ENDUNGEN = {".docx", ".doc", ".docm", ".dotx", ".rtf", ".odt"}
WORD_APP = "/Applications/Microsoft Word.app"


class Fehler(audits.Fehler):
    pass


def _pfad(audit_id: str, doc_id: int) -> tuple[Path, Path, str]:
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    r = db.conn().execute("SELECT * FROM documents WHERE id=? AND audit_id=?", (doc_id, audit_id)).fetchone()
    if not r or not folder:
        raise Fehler("Dokument nicht gefunden.", 404)
    p = folder / r["rel_path"]
    if not audits.inside(folder, p) or not p.is_file():
        raise Fehler("Datei nicht gefunden.", 404)
    if p.suffix.lower() not in WORD_ENDUNGEN:
        raise Fehler("Aus diesem Dateityp kann keine PDF erzeugt werden.")
    return folder, p, r["rel_path"]


def _frei(ziel: Path) -> Path:
    i = 2
    while True:
        k = ziel.with_name(f"{ziel.stem} ({i}){ziel.suffix}")
        if not k.exists():
            return k
        i += 1


def _as(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _osascript(skript: str, timeout: int = 180) -> str:
    r = subprocess.run(["osascript", "-e", skript], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise Fehler(f"Word: {r.stderr.strip() or 'unbekannter Fehler'}")
    return r.stdout.strip()


def _word_suche(src: Path) -> str:
    """AppleScript-Teil: Index des in Word geöffneten Dokuments src in „i“ (0 = nicht offen).
    „POSIX file“ muss außerhalb von Word ausgewertet werden („tell me“), sonst ist hfs leer; ohne offenes Dokument
    liefert Word „missing value“ (auf Bens Mac getestet, 14.12.2026).
    Kein „repeat with d in documents“: Word lehnt das ab („every document versteht count nicht“, -1708, Ben 14.12.2026);
    „full name of documents“ als Liste funktioniert."""
    return f'''
  set gesucht to {_as(str(src))}
  tell me to set hfs to (POSIX file gesucht) as text
  try
    set namen to full name of documents
  on error
    set namen to {{}}
  end try
  if namen is missing value then set namen to {{}}
  if class of namen is not list then set namen to {{namen}}
  set i to 0
  repeat with k from 1 to (length of namen)
    set fn to item k of namen
    if fn is gesucht or fn is hfs then
      set i to k
      exit repeat
    end if
  end repeat'''


def _mit_word(src: Path, ziel_tmp: Path, fmt: str = "format PDF", frist: int = 120) -> None:
    """src mit Microsoft Word als PDF (bzw. fmt) nach ziel_tmp (im Word-Container) speichern.
    Höchstens „frist“ Sekunden – hängt Word (z. B. an einem Dialog), geht es mit dem nächsten Weg weiter."""
    src = Path(os.path.realpath(src))  # /tmp → /private/tmp, so meldet Word den Pfad
    ende = time.time() + frist
    such = f'''
tell application "Microsoft Word"{_word_suche(src)}
  if i > 0 then return "offen"
  return "zu"
end tell'''
    war_offen = _osascript(such, 15) == "offen"  # Fehler hier (z. B. keine Berechtigung) sofort melden
    if not war_offen:  # über „open“ öffnen: damit hat Word (Sandbox) Zugriff auf die Datei
        subprocess.run(["open", "-g", "-a", "Microsoft Word", str(src)], capture_output=True, timeout=30)
        letzter = ""
        while True:
            time.sleep(1)
            try:
                if _osascript(such, 10) == "offen":
                    break
            except Fehler as e:
                letzter = str(e)
            except subprocess.TimeoutExpired:
                letzter = "Word antwortet nicht"
            if time.time() > ende:
                raise Fehler("Word hat das Dokument nicht rechtzeitig geöffnet (evtl. wartet Word auf eine Eingabe in einem Dialog)."
                             + (f" Letzte Meldung: {letzter}" if letzter else ""))
    skript = f'''
tell application "Microsoft Word"{_word_suche(src)}
  if i = 0 then return "nicht gefunden"
  set ziel to {_as(str(ziel_tmp))}
  save as document i file name ziel file format {fmt}
  {"" if war_offen else "close document i saving no"}
  return "ok"
end tell'''
    if _osascript(skript, int(max(30, ende - time.time()))) != "ok":
        raise Fehler("Word: Dokument nicht gefunden.")


def _soffice() -> str | None:
    for k in ("soffice", "libreoffice", "/Applications/LibreOffice.app/Contents/MacOS/soffice"):
        p = shutil.which(k) or (k if os.path.isfile(k) else None)
        if p:
            return p
    return None


def _mit_libreoffice(src: Path, ziel_tmp: Path, ext: str = "pdf") -> None:
    so = _soffice()
    if not so:
        raise Fehler("Keine Umwandlung möglich: weder Microsoft Word noch LibreOffice gefunden.")
    with tempfile.TemporaryDirectory() as td:
        r = subprocess.run([so, "--headless", f"-env:UserInstallation=file://{td}/profil", "--convert-to", ext,
                            "--outdir", td, str(src)], capture_output=True, text=True, timeout=180)
        erg = Path(td) / (src.stem + "." + ext)
        if not erg.is_file():
            raise Fehler(f"LibreOffice konnte die Datei nicht umwandeln. {r.stderr.strip()[-300:]}")
        shutil.move(str(erg), str(ziel_tmp))


def _word_tmp() -> Path | None:
    if sys.platform != "darwin" or not Path(WORD_APP).exists():
        return None
    d = Path.home() / "Library" / "Containers" / "com.microsoft.Word" / "Data" / "tmp" / "Auditmanager-PDF"
    try:
        d.mkdir(parents=True, exist_ok=True)
        return d
    except OSError:
        return None


def erzeugen(audit_id: str, doc_id: int, modus: str = "") -> dict:
    """modus: "" (bei vorhandener PDF nachfragen), "ueberschreiben" oder "beide"."""
    folder, src, rel = _pfad(audit_id, doc_id)
    ziel = src.with_suffix(".pdf")
    if ziel.exists():
        if modus not in ("ueberschreiben", "beide"):
            return {"existiert": True, "name": ziel.name, "neuer_name": _frei(ziel).name}
        if modus == "beide":
            ziel = _frei(ziel)
    hinweis = ""
    if wordsync.lock_file(src):
        hinweis = "Das Dokument ist in Word geöffnet."
    tmp = Path(tempfile.gettempdir()) / "nicht-vorhanden.pdf"
    try:
        tmp, weg = _konvertieren(src, f"{uuid.uuid4().hex}.pdf", "format PDF", "pdf")
        if weg == "LibreOffice" and hinweis:
            hinweis += " Ungespeicherte Änderungen in Word sind in der PDF nicht enthalten."
        if not tmp.is_file() or tmp.stat().st_size == 0:
            raise Fehler("Die PDF wurde nicht erzeugt.")
        sicherung = ""
        if ziel.exists():  # nur bei „überschreiben“: alte PDF vorher sichern
            b = wordsync.backup_file(ziel, folder / audits.MANAGED_DIR / "sicherungen", ziel.relative_to(folder).as_posix())
            sicherung = b.relative_to(folder).as_posix()
        shutil.move(str(tmp), str(ziel))
    finally:
        if tmp.exists():
            tmp.unlink()
    rel_pdf = ziel.relative_to(folder).as_posix()
    with db.tx() as con:
        db.log(con, audit_id, "PDF erzeugt", f"{rel} → {rel_pdf} ({weg})" + (f", alte PDF gesichert: {sicherung}" if sicherung else ""))
    try:
        audits.scan_audit_folder(audit_id)
    except Exception:
        pass
    return {"ok": True, "datei": rel_pdf, "name": ziel.name, "mit": weg, "sicherung": sicherung, "hinweis": hinweis}


def _mit_textutil(src: Path, ziel_tmp: Path) -> None:
    """macOS-Bordmittel (immer vorhanden): .doc → .docx. Tabellen und Text bleiben, Formularfelder können verloren gehen."""
    tu = shutil.which("textutil") or ("/usr/bin/textutil" if os.path.isfile("/usr/bin/textutil") else None)
    if not tu:
        raise Fehler("textutil nicht vorhanden.")
    r = subprocess.run([tu, "-format", "doc", "-convert", "docx", "-output", str(ziel_tmp), str(src)],
                       capture_output=True, text=True, timeout=120)
    if not ziel_tmp.is_file():
        raise Fehler(f"textutil konnte die Datei nicht umwandeln. {r.stderr.strip()[-300:]}")


def _konvertieren(src: Path, tmp_name: str, word_fmt: str, ext: str) -> tuple[Path, str]:
    """Nacheinander Word, LibreOffice und (nur .docx) textutil versuchen; jeder Weg mit Zeitlimit."""
    wtmp = _word_tmp()
    tmp = (wtmp or Path(tempfile.gettempdir())) / tmp_name
    fehler = []
    wege = []
    if wtmp:
        wege.append(("Microsoft Word", lambda: _mit_word(src, tmp, word_fmt)))
    if _soffice():
        wege.append(("LibreOffice", lambda: _mit_libreoffice(src, tmp, ext)))
    if ext == "docx" and sys.platform == "darwin":
        wege.append(("textutil (macOS)", lambda: _mit_textutil(src, tmp)))
    if not wege:
        raise Fehler("Keine Umwandlung möglich: weder Microsoft Word noch LibreOffice gefunden.")
    for name, f in wege:
        try:
            if tmp.exists():
                tmp.unlink()
            f()
            if tmp.is_file() and tmp.stat().st_size > 0:
                if ext == "docx":
                    from docx import Document
                    if wordsync.ist_altes_word(tmp):
                        raise Fehler("Ergebnis ist wieder im alten Format.")
                    Document(str(tmp))  # lesbar?
                return tmp, name
            fehler.append(f"{name}: keine Datei erzeugt")
        except Exception as e:  # Zeitüberschreitung, Dialog, kaputte Datei … → nächster Weg
            fehler.append(f"{name}: {e}")
    if tmp.exists():
        tmp.unlink()
    raise Fehler("Umwandlung fehlgeschlagen – " + " | ".join(fehler))


_umwandlung = threading.Lock()


def in_docx_umwandeln(audit_id: str, doc_id: int) -> dict:
    """Altes Word-Format (.doc) mit der Endung .docx in ein echtes .docx umwandeln (Original vorher gesichert)."""
    folder, src, rel = _pfad(audit_id, doc_id)
    if not wordsync.ist_altes_word(src):
        return {"ok": True, "unveraendert": True}
    if wordsync.lock_file(src):
        raise Fehler("Das Dokument ist in Word geöffnet. Bitte in Word schließen und erneut versuchen.", 409)
    if not _umwandlung.acquire(blocking=False):
        raise Fehler("Es läuft bereits eine Umwandlung – bitte einen Moment warten und dann erneut versuchen.", 409)
    try:
        # Kopie mit der richtigen Endung .doc umwandeln: mit .docx-Endung meldet Word „Datei beschädigt“ und
        # bleibt an diesem Dialog hängen (Ben, 14.12.2026).
        ablage = _word_tmp() or Path(tempfile.gettempdir())
        kopie = ablage / f"{uuid.uuid4().hex}.doc"
        shutil.copyfile(src, kopie)
        try:
            tmp, weg = _konvertieren(kopie, f"{uuid.uuid4().hex}.docx", "format document", "docx")
        finally:
            if kopie.exists():
                kopie.unlink()
        try:
            b = wordsync.backup_file(src, folder / audits.MANAGED_DIR / "sicherungen", rel)
            shutil.move(str(tmp), str(src))
        finally:
            if tmp.exists():
                tmp.unlink()
    finally:
        _umwandlung.release()
    with db.tx() as con:
        db.log(con, audit_id, "Dokument in .docx umgewandelt", f"{rel} ({weg}); Original gesichert: {b.relative_to(folder).as_posix()}")
    sync = ""
    try:
        sync = audits.sync_document(audit_id, doc_id, force=True).get("status", "")
    except Exception as e:
        sync = f"Fehler: {e}"
    hinweis = ("Umgewandelt mit dem macOS-Bordmittel textutil, weil Word/LibreOffice nicht geklappt haben – bitte Kopf-/Fußzeile "
               "und Formatierung kurz prüfen." if weg.startswith("textutil") else "")
    return {"ok": True, "mit": weg, "sicherung": b.relative_to(folder).as_posix(), "sync": sync, "hinweis": hinweis}
