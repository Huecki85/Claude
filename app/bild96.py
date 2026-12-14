"""Screenshots im E-Mail-Format (96 ppi), wie Word „Bilder komprimieren → E-Mail (96 ppi)“. Ben, 14.12.2026.

- Ablage: Bilder mit höherer Auflösung (Retina-Screenshots haben 144 ppi) werden auf 96 ppi umgerechnet, also bei
  gleicher Darstellungsgröße weniger Pixel; die Auflösung in der Datei steht danach auf 96 ppi.
- Einfügen in Word: das Bild wird so verkleinert, dass es in der eingefügten Breite (max. 8 cm) 96 ppi hat.
- Bestand: vorhandene Screenshots (App-Ablage, Kopie im Auditordner, Bilder in den Word-Dokumenten) werden einmal
  umgerechnet; das Original wird vorher gesichert (.auditmanager/sicherungen bzw. Datenordner/eigene/<audit>/original).
"""
from __future__ import annotations

import io
import posixpath
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

PPI = 96
BREITE_CM = 8.0
EMU_JE_ZOLL = 914400
FORMATE = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".gif": "GIF", ".webp": "WEBP"}


def _dpi(im) -> float:
    d = im.info.get("dpi")
    try:
        x = float(d[0]) if isinstance(d, (tuple, list)) else float(d)
    except (TypeError, ValueError, IndexError):
        return 0.0
    return x if 20 <= x <= 1200 else 0.0


def umrechnen(roh: bytes, ext: str, max_breite_px: int | None = None) -> bytes | None:
    """Bild mit 96 ppi. max_breite_px begrenzt zusätzlich die Breite (Einfügen in Word).
    None: Format nicht umrechenbar (HEIC, ohne Pillow) oder schon passend – dann das Original verwenden."""
    fmt = FORMATE.get(ext.lower())
    if not fmt:
        return None
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        with Image.open(io.BytesIO(roh)) as im:
            if getattr(im, "is_animated", False):
                return None
            dpi = _dpi(im)
            f = PPI / dpi if dpi > PPI + 0.5 else 1.0
            w = im.width * f
            if max_breite_px and w > max_breite_px:
                f *= max_breite_px / w
            if f >= 0.999 and abs(dpi - PPI) <= 0.5:
                return None
            neu = im if f >= 0.999 else im.resize((max(1, round(im.width * f)), max(1, round(im.height * f))), Image.LANCZOS)
            if fmt == "JPEG" and neu.mode not in ("RGB", "L"):
                neu = neu.convert("RGB")
            b = io.BytesIO()
            opt = {"dpi": (PPI, PPI)}
            if fmt == "PNG":
                opt["optimize"] = True
            elif fmt == "JPEG":
                opt["quality"] = 85
            neu.save(b, fmt, **opt)
            return b.getvalue()
    except Exception:
        return None


def fuer_word(pfad: Path, breite_cm: float = BREITE_CM) -> tuple[io.BytesIO | str, float]:
    """(Bilddaten für python-docx, Breite in cm): höchstens breite_cm, bei 96 ppi; kleinere Bilder in Originalgröße."""
    pfad = Path(pfad)
    max_px = round(breite_cm / 2.54 * PPI)
    roh = pfad.read_bytes()
    neu = umrechnen(roh, pfad.suffix, max_px)
    daten = neu if neu is not None else roh
    try:
        from PIL import Image
        with Image.open(io.BytesIO(daten)) as im:
            px = im.width
            dpi = _dpi(im) or PPI
        cm = min(breite_cm, px / dpi * 2.54)
    except Exception:
        cm = breite_cm
    return (io.BytesIO(daten) if neu is not None else str(pfad)), cm


# ------------------------------------------------------------------ Bestand

def _ersetzen(p: Path, daten: bytes) -> None:
    tmp = p.with_name(p.name + ".96ppi.tmp")
    with open(tmp, "xb") as fh:
        fh.write(daten)
    tmp.replace(p)


def datei(p: Path, sicherung: Path) -> bool:
    """Eine Bilddatei auf 96 ppi umrechnen; vorher Kopie nach sicherung. True, wenn geändert."""
    if not p.is_file():
        return False
    neu = umrechnen(p.read_bytes(), p.suffix)
    if neu is None:
        return False
    sicherung.parent.mkdir(parents=True, exist_ok=True)
    if not sicherung.exists():
        shutil.copy2(p, sicherung)
    _ersetzen(p, neu)
    return True


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def word_bilder(pfad: Path, ist_screenshot) -> dict[str, bytes]:
    """Neue Inhalte der Bilder in einem .docx, die Screenshots der App sind (ist_screenshot(descr) → True),
    so umgerechnet, dass sie in der eingefügten Breite 96 ppi haben. {zip-Pfad: Bytes}; leer = nichts zu tun."""
    from lxml import etree
    out: dict[str, bytes] = {}
    with zipfile.ZipFile(pfad) as z:
        namen = set(z.namelist())
        for teil in sorted(n for n in namen if re.fullmatch(r"word/(document|header\d*|footer\d*)\.xml", n)):
            relpfad = f"word/_rels/{posixpath.basename(teil)}.rels"
            if relpfad not in namen:
                continue
            rels = {r.get("Id"): r.get("Target") for r in etree.fromstring(z.read(relpfad)).iter(REL + "Relationship")
                    if r.get("TargetMode") != "External"}
            xml = etree.fromstring(z.read(teil))
            for inl in list(xml.iter(WP + "inline")) + list(xml.iter(WP + "anchor")):
                dp, ext, blip = inl.find(WP + "docPr"), inl.find(WP + "extent"), next(inl.iter(A + "blip"), None)
                if dp is None or ext is None or blip is None or not ist_screenshot(dp.get("descr") or ""):
                    continue
                ziel = rels.get(blip.get(R + "embed"))
                if not ziel:
                    continue
                media = posixpath.normpath(posixpath.join("word", ziel)) if not ziel.startswith("/") else ziel[1:]
                if media not in namen or media in out:
                    continue
                try:
                    max_px = round(int(ext.get("cx")) / EMU_JE_ZOLL * PPI)
                except (TypeError, ValueError):
                    continue
                neu = umrechnen(z.read(media), posixpath.splitext(media)[1], max_px)
                if neu is not None:
                    out[media] = neu
    return out


def word_schreiben(pfad: Path, ersatz: dict[str, bytes]) -> None:
    """Das .docx mit ersetzten Bildteilen neu schreiben (alle übrigen Teile unverändert)."""
    with tempfile.NamedTemporaryFile(dir=pfad.parent, prefix=".96ppi-", suffix=".docx", delete=False) as tmp:
        tmp_pfad = Path(tmp.name)
    try:
        with zipfile.ZipFile(pfad) as zin, zipfile.ZipFile(tmp_pfad, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                zout.writestr(item, ersatz.get(item.filename, zin.read(item.filename)))
        tmp_pfad.replace(pfad)
    except Exception:
        tmp_pfad.unlink(missing_ok=True)
        raise


def ist_screenshot(descr: str) -> bool:
    from . import planung
    return descr.startswith(planung.BILD_MARKE)


def bestand_audit(audit_id: str) -> dict:
    """Alle vorhandenen Screenshots eines Audits auf 96 ppi bringen (idempotent; Originale vorher gesichert)."""
    from datetime import datetime
    from . import audits, db, eigennotizen, wordsync
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    basis = eigennotizen.ordner(audit_id)
    erg = {"screenshots": 0, "kopien": 0, "dokumente": 0, "fehler": []}
    for d in eigennotizen._items(audit_id, "eigendatei"):
        if d.get("art") != "screenshot" or not d.get("datei"):
            continue
        try:
            p = basis / d["datei"]
            if audits.inside(basis, p) and datei(p, basis / "original" / Path(d["datei"]).name):
                erg["screenshots"] += 1
            if folder and d.get("auditkopie"):
                k = folder / d["auditkopie"]
                if audits.inside(folder, k) and k.is_file():
                    neu = umrechnen(k.read_bytes(), k.suffix)
                    if neu is not None:
                        wordsync.backup_file(k, folder / audits.MANAGED_DIR / "sicherungen", d["auditkopie"])
                        _ersetzen(k, neu)
                        erg["kopien"] += 1
        except Exception as e:
            erg["fehler"].append(f"{d.get('name') or d.get('datei')}: {e}")
    if folder and folder.is_dir():
        for r in db.conn().execute("SELECT rel_path FROM documents WHERE audit_id=?", (audit_id,)).fetchall():
            rel = r["rel_path"]
            p = folder / rel
            if p.suffix.lower() != ".docx" or not p.is_file() or not audits.inside(folder, p) or p.name.startswith("~$"):
                continue
            try:
                with audits.audit_lock(audit_id):   # nicht gleichzeitig mit dem Abgleich schreiben
                    ersatz = word_bilder(p, ist_screenshot)
                    if not ersatz:
                        continue
                    wordsync.backup_file(p, folder / audits.MANAGED_DIR / "sicherungen", rel)
                    word_schreiben(p, ersatz)
                erg["dokumente"] += 1
            except Exception as e:
                erg["fehler"].append(f"{rel}: {e}")
    if erg["screenshots"] or erg["kopien"] or erg["dokumente"]:
        with db.tx() as con:
            db.log(con, audit_id, "Screenshots auf 96 ppi (E-Mail-Format) umgerechnet",
                   f"{erg['screenshots']} Screenshots, {erg['kopien']} Kopien im Auditordner, {erg['dokumente']} Word-Dokumente; "
                   f"Originale gesichert ({stamp})")
    return erg


def bestand_alle() -> dict:
    from . import db
    ges = {}
    for r in db.conn().execute("SELECT id FROM audits").fetchall():
        try:
            e = bestand_audit(r["id"])
            if e["screenshots"] or e["kopien"] or e["dokumente"] or e["fehler"]:
                ges[r["id"]] = e
        except Exception as e:
            ges[r["id"]] = {"fehler": [str(e)]}
    if ges:
        print(f"Screenshots auf 96 ppi umgerechnet: {ges}")
    return ges


def hintergrund_starten() -> None:
    import threading
    threading.Thread(target=bestand_alle, daemon=True, name="bild96").start()
