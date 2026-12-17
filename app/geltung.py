"""Geltungsbereich je Standard in weiteren Sprachen und je Standort (Ben, 17.12.2026).

Stammdatenfeld „Geltungsbereich<i>_Sprachen“ (Typ „geltungsbereich_sprachen“, je Standard i = 1–4):

    {"sprachen":    [{"sprache": "Englisch", "text": "...", "manuell": false, "quelle": "<deutscher Text>"}],
     "je_standort": false,
     "standorte":   {"<Schlüssel>": {"text": "<deutsch>", "sprachen": [...]}}}

- „+“ im Stammdatenblatt legt eine weitere Sprache an (beim ersten Mal Englisch); der Text wird aus dem deutschen
  Geltungsbereich übersetzt (KI-Einsatzfall „uebersetzen“, Zwischenspeicher wie bei den zweisprachigen Dokumenten).
  Ein von Ben geänderter Text bleibt stehen (manuell).
- Zertifikatsbestellung (A00F261), Hauptstandort: Zeile 2–5 „Weitere Sprache“ = SpracheE/ScopeE, Sprache3/Scope3,
  Sprache4/Scope4, Sprache5/Scope5.
- „Individuelle Geltungsbereiche je Standort“ = Ja: je zusätzlichem Standort eigener deutscher Text und eigene
  Sprachen; sie gehen in die Karteikarte des Standorts (Sprache 1 = Deutsch, Sprache 2/3 = die ersten beiden weiteren).
"""
from __future__ import annotations

import re

from . import standorte, zweisprachig

SPRACHEN = ["Englisch", "Französisch", "Spanisch", "Italienisch", "Niederländisch", "Polnisch", "Tschechisch", "Dänisch",
            "Schwedisch", "Norwegisch", "Finnisch", "Portugiesisch", "Griechisch", "Ungarisch", "Rumänisch", "Bulgarisch",
            "Kroatisch", "Slowakisch", "Slowenisch", "Estnisch", "Lettisch", "Litauisch", "Türkisch", "Russisch",
            "Ukrainisch", "Arabisch", "Chinesisch", "Japanisch", "Koreanisch"]
HAUPT_ZEILEN = [("SpracheE", "ScopeE"), ("Sprache3", "Scope3"), ("Sprache4", "Scope4"), ("Sprache5", "Scope5")]
TYP = "geltungsbereich_sprachen"


def feld(i: int) -> str:
    return f"Geltungsbereich{i}_Sprachen"


def _sprachen(v) -> list[dict]:
    out = []
    for e in v if isinstance(v, list) else []:
        if not isinstance(e, dict):
            continue
        sp = str(e.get("sprache") or "").strip()
        if not sp:
            continue
        out.append({"sprache": sp, "text": str(e.get("text") or "").strip(), "manuell": bool(e.get("manuell")),
                    "quelle": str(e.get("quelle") or "").strip()})
    return out


def bereinigen(v) -> dict:
    if not isinstance(v, dict):
        return {"sprachen": [], "je_standort": False, "standorte": {}}
    st = {}
    for k, e in (v.get("standorte") or {}).items() if isinstance(v.get("standorte"), dict) else []:
        if isinstance(e, dict) and str(k).strip():
            st[str(k).strip()] = {"text": str(e.get("text") or "").rstrip(), "sprachen": _sprachen(e.get("sprachen"))}
    return {"sprachen": _sprachen(v.get("sprachen")), "je_standort": bool(v.get("je_standort")), "standorte": st}


def wert(sd: dict, i: int) -> dict:
    return bereinigen((sd or {}).get(feld(i)))


def schluessel(s: dict) -> str:
    """Standort wiedererkennen (Firmierung + Ort), auch wenn sich die Reihenfolge der Liste ändert."""
    n = standorte._n
    return f"{n(s.get('name'))}|{n(s.get('plz') or s.get('ort'))}"


def hauptstandort(sd: dict, i: int) -> dict[str, str]:
    """Werte für die Zeilen „Weitere Sprache“ des Hauptstandorts. Leer ({}), solange keine Sprache erfasst ist –
    dann gilt weiter die Regel der zweisprachigen Dokumente (ScopeE = Englisch)."""
    v = wert(sd, i)
    if not v["sprachen"] and (zweisprachig.aktiv(sd) or feld(i) not in (sd or {})):
        return {}
    out = {}
    for n, (k_sp, k_sc) in enumerate(HAUPT_ZEILEN):
        e = v["sprachen"][n] if n < len(v["sprachen"]) else {}
        out[k_sp] = e.get("sprache", "")
        out[k_sc] = e.get("text", "")
    return out


def karte(sd: dict, i: int, s: dict | None) -> dict[str, str]:
    """Sprachen/Geltungsbereiche einer Karteikarte, wenn für den Standard individuelle Geltungsbereiche gewünscht sind."""
    v = wert(sd, i)
    if not s or not v["je_standort"]:
        return {}
    e = v["standorte"].get(schluessel(s))
    if not e:
        return {}
    out = {"sprache1": "Deutsch", "scope1": e["text"]}
    for n in (2, 3):
        x = e["sprachen"][n - 2] if n - 2 < len(e["sprachen"]) else {}
        out[f"sprache{n}"] = x.get("sprache", "")
        out[f"scope{n}"] = x.get("text", "")
    return out


# ------------------------------------------------------------------ Übersetzung

def _cache_schluessel(de: str, sprache: str) -> str:
    return de if sprache == "Englisch" else f"⟦{sprache}⟧\n{de}"


def uebersetzen(text: str, sprache: str) -> str:
    """Deutschen Geltungsbereich in die gewählte Sprache übersetzen (blockierend, mit Zwischenspeicher)."""
    from . import ki
    de = zweisprachig._schluessel(text)
    sprache = str(sprache or "Englisch").strip() or "Englisch"
    if not de:
        return ""
    if sprache == "Deutsch":
        return de
    k = _cache_schluessel(de, sprache)
    alt = zweisprachig._laden().get(k)
    if alt:
        return alt
    st = ki.status("uebersetzen")
    if not st["bereit"]:
        raise RuntimeError("Übersetzung nicht möglich – " + str(st.get("text") or "KI nicht bereit") +
                           " (Seite „Prompts“ → „Übersetzen“: KI wählen). Den Text kannst du auch selbst eintragen.")
    r = ki.uebersetzen([de], sprache)
    neu = str(r.get(0) or "").strip()
    if not neu:
        raise RuntimeError("Die KI hat keine Übersetzung geliefert. Bitte erneut versuchen oder selbst eintragen.")
    zweisprachig._speichern({k: neu})
    return neu


def sprache_gueltig(s: str) -> bool:
    return bool(re.match(r"^[A-Za-zÄÖÜäöüß \-/()]{2,40}$", str(s or "")))
