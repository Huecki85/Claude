"""Finder-Tags je Zertifizierungsstelle (Ben, 19.12.2026).

Ben hat im Finder Tags je Zertifizierungsstelle angelegt (TNC blau, DQS lila, RINA gelb, Versatus rot, BHBC grün).
Jeder Auditordner bekommt samt allen Unterordnern und Dokumenten den Tag seiner Zertifizierungsstelle, der
Organisationsordner darüber die Tags aller Stellen, für die dort Audits liegen.

- Vorhandene Tags bleiben erhalten; es wird nur ergänzt. Beim Wechsel der Zertifizierungsstelle wird der Tag der
  alten Stelle entfernt (nur die Tags aus config finder_tags, nie Bens eigene).
- Technik: erweitertes Attribut com.apple.metadata:_kMDItemUserTags (binäre plist, Einträge „Name\\n<Farbe>“).
  Das Setzen ändert weder Inhalt noch Änderungsdatum der Dateien.
- Nur auf macOS; anderswo (Tests) tut das Modul nichts, außer ein Test setzt eigene Lese-/Schreibfunktionen.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import plistlib
import sys
import threading
from pathlib import Path

from . import config, db

ATTR = b"com.apple.metadata:_kMDItemUserTags"
# Farbnummern des Finders: 1 grau, 2 grün, 3 lila, 4 blau, 5 gelb, 6 rot, 7 orange
STANDARD_TAGS = {"TNC": ["TNC", 4], "DQS": ["DQS", 3], "RINA": ["RINA", 5], "Versatus": ["Versatus", 6],
                 "BHBC": ["BHBC", 2]}
_UEBERSPRINGEN = {".DS_Store"}


def _tag_liste() -> dict:
    try:
        eigene = config.load().get("finder_tags")
    except Exception:
        eigene = None
    if isinstance(eigene, dict):
        return {**STANDARD_TAGS, **{k: v for k, v in eigene.items() if isinstance(v, list) and v}}
    return dict(STANDARD_TAGS)


def tag_fuer(stelle: str) -> tuple[str, int] | None:
    t = _tag_liste().get(stelle or "TNC")
    if not t:
        return None
    return str(t[0]), int(t[1]) if len(t) > 1 else 0


def verwaltete_namen() -> set[str]:
    return {str(v[0]) for v in _tag_liste().values()}


# ------------------------------------------------------------ Lesen/Schreiben (macOS)

_libc = None


def _lib():
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        _libc.getxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t,
                                   ctypes.c_uint32, ctypes.c_int]
        _libc.getxattr.restype = ctypes.c_ssize_t
        _libc.setxattr.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t,
                                   ctypes.c_uint32, ctypes.c_int]
        _libc.setxattr.restype = ctypes.c_int
    return _libc


XATTR_NOFOLLOW = 0x0001


def _lesen_mac(p: Path) -> list[str]:
    lib = _lib()
    pfad = str(p).encode("utf-8")
    n = lib.getxattr(pfad, ATTR, None, 0, 0, XATTR_NOFOLLOW)
    if n <= 0:
        return []
    buf = ctypes.create_string_buffer(n)
    n = lib.getxattr(pfad, ATTR, buf, n, 0, XATTR_NOFOLLOW)
    if n <= 0:
        return []
    try:
        werte = plistlib.loads(buf.raw[:n])
    except Exception:
        return []
    return [str(w) for w in werte] if isinstance(werte, list) else []


def _schreiben_mac(p: Path, eintraege: list[str]) -> None:
    daten = plistlib.dumps(eintraege, fmt=plistlib.FMT_BINARY)
    if _lib().setxattr(str(p).encode("utf-8"), ATTR, daten, len(daten), 0, XATTR_NOFOLLOW) != 0:
        e = ctypes.get_errno()
        raise OSError(e, f"Finder-Tag nicht gesetzt: {p}")


# Für Tests austauschbar
lesen = _lesen_mac if sys.platform == "darwin" else None
schreiben = _schreiben_mac if sys.platform == "darwin" else None


def _name(eintrag: str) -> str:
    return eintrag.split("\n", 1)[0]


def anpassen(p: Path, hinzu: dict[str, int], weg: set[str] = frozenset()) -> bool:
    """Tags einer Datei/eines Ordners ergänzen (hinzu: Name → Farbe) und verwaltete Tags entfernen. True = geändert."""
    if lesen is None or schreiben is None:
        return False
    alt = lesen(p)
    namen = {_name(e) for e in alt}
    neu = [e for e in alt if _name(e) not in weg or _name(e) in hinzu]
    for name, farbe in hinzu.items():
        if name not in namen:
            neu.append(f"{name}\n{farbe}" if farbe else name)
    if neu == alt:
        return False
    schreiben(p, neu)
    return True


def _alle_pfade(ordner: Path):
    yield ordner
    for p in sorted(ordner.rglob("*")):
        if p.name in _UEBERSPRINGEN or p.is_symlink():
            continue
        if any(teil.startswith(".") for teil in p.relative_to(ordner).parts):
            continue   # .auditmanager und versteckte Dateien bleiben ohne Tag
        yield p


def ordner_taggen(ordner: Path, stelle: str, alte_entfernen: bool = False) -> int:
    """Auditordner samt Inhalt mit dem Tag der Zertifizierungsstelle versehen. Gibt die Zahl geänderter Pfade zurück."""
    t = tag_fuer(stelle)
    if not t or lesen is None or not ordner or not ordner.is_dir():
        return 0
    weg = (verwaltete_namen() - {t[0]}) if alte_entfernen else set()
    n = 0
    for p in _alle_pfade(ordner):
        try:
            n += anpassen(p, {t[0]: t[1]}, weg)
        except OSError as e:
            print(e)
    return n


def _org_ordner(audit_ordner: Path) -> Path | None:
    """Organisationsordner über dem Auditordner, nur wenn er direkt in der Auditablage liegt."""
    try:
        root = config.expand(config.load()["audit_ablage"]).resolve()
        org = audit_ordner.resolve().parent
        return org if org.parent == root else None
    except Exception:
        return None


def _audits_mit_ordner() -> list[dict]:
    rows = db.conn().execute("SELECT id, folder, zertstelle FROM audits WHERE folder IS NOT NULL AND folder!=''").fetchall()
    return [{"id": r["id"], "folder": r["folder"], "zertstelle": r["zertstelle"] or "TNC"} for r in rows]


def org_taggen(org: Path, stelle_wechsel: bool = False) -> int:
    """Organisationsordner: Tags aller Stellen der darin liegenden Audits (nur der Ordner selbst)."""
    if lesen is None or not org or not org.is_dir():
        return 0
    stellen = set()
    for a in _audits_mit_ordner():
        try:
            if Path(a["folder"]).resolve().parent == org.resolve():
                stellen.add(a["zertstelle"])
        except OSError:
            continue
    tags = dict(t for t in (tag_fuer(s) for s in stellen) if t)
    if not tags:
        return 0
    weg = (verwaltete_namen() - set(tags)) if stelle_wechsel else set()
    try:
        return int(anpassen(org, tags, weg))
    except OSError as e:
        print(e)
        return 0


def audit_taggen(audit_id: str, stelle_wechsel: bool = False) -> int:
    row = db.conn().execute("SELECT folder, zertstelle FROM audits WHERE id=?", (audit_id,)).fetchone()
    if not row or not row["folder"]:
        return 0
    ordner = Path(row["folder"])
    n = ordner_taggen(ordner, row["zertstelle"] or "TNC", alte_entfernen=stelle_wechsel)
    org = _org_ordner(ordner)
    if org:
        n += org_taggen(org, stelle_wechsel)
    return n


def alle_taggen() -> int:
    """Alle vorhandenen Audits nachträglich taggen (beim Start der App)."""
    n = 0
    for a in _audits_mit_ordner():
        try:
            n += audit_taggen(a["id"])
        except Exception as e:
            print(f"Finder-Tags {a['id']}: {e}")
    return n


def hintergrund_starten() -> None:
    if lesen is None:
        return

    def lauf():
        try:
            n = alle_taggen()
            if n:
                print(f"Finder-Tags gesetzt: {n} Datei(en)/Ordner.")
        except Exception as e:
            print(f"Finder-Tags: {e}")
    threading.Thread(target=lauf, daemon=True).start()
