"""Themen der Auditplanung pflegen und neue Prüfgrundlagen (Normen, B3S, BSI-Dokumente …) aufnehmen.

Wunsch Ben (14.12.2026):
- Themen in der Themenleiste per Drag & Drop umsortieren, mit „+“ neue Themen anlegen (mit Normbezügen je Norm),
  bestehende bearbeiten.
- Ablagefeld für neue Prüfgrundlagen: Die KI (Einsatzfall „planung_pruefgrundlage“, wählbar auf der Seite
  „Prompts“) liest die Anforderungen und ordnet sie den ISO-27001-Controls zu. Was sich nicht zuordnen lässt, wird
  eigenes Control der Prüfgrundlage und einem passenden Thema zugeordnet (sonst einem neuen Thema).
- Ergebnis erst als Vorschau, übernommen wird nach Bestätigung. Die Prüfgrundlage wird eine weitere Normspalte der
  Auditplanung (config pruefgrundlagen); die Themen erhalten ihre Normbezüge über die ISO-27001-Zuordnung.

Die Texte der Prüfgrundlagen bleiben lokal (Datenordner); an eine KI gehen sie nur nach der Wahl auf der Prompts-Seite.
"""
from __future__ import annotations

import base64
import io
import json
import re
from pathlib import Path

from . import audits, config, db, normkatalog

ZWECK = "planung_pruefgrundlage"
ENDUNGEN = (".pdf", ".docx", ".txt", ".md", ".xlsx", ".csv")


class Fehler(audits.Fehler):
    pass


# ------------------------------------------------------------------ Themen

def themen_roh() -> list[dict]:
    return [t for t in config.load().get("planung_themen") or [] if isinstance(t, dict) and t.get("thema")]


def _liste(x) -> list[str]:
    if isinstance(x, str):
        x = re.split(r"[\n;,]", x)
    return [str(v).strip() for v in (x or []) if str(v).strip()]


def thema_speichern(alt_name: str, daten: dict) -> dict:
    name = str(daten.get("thema") or "").strip()
    if not name:
        raise Fehler("Bitte einen Namen für das Thema eingeben.")
    t = {"thema": name, "art": "ablauf" if daten.get("art") == "ablauf" else "thema"}
    try:
        t["dauer"] = max(0, int(daten.get("dauer") or 0))
    except (TypeError, ValueError):
        raise Fehler("Dauer bitte in Minuten angeben.")
    inhalt = [str(v).strip() for v in (daten.get("inhalt") if isinstance(daten.get("inhalt"), list)
                                         else str(daten.get("inhalt") or "").split("\n")) if str(v).strip()]
    if inhalt:
        t["inhalt"] = inhalt
    norm = {}
    for k, v in (daten.get("norm") or {}).items():
        werte = _liste(v)
        if werte:
            norm[str(k)] = werte
    if norm:
        t["norm"] = norm
    if str(daten.get("norm_allgemein") or "").strip():
        t["norm_allgemein"] = str(daten["norm_allgemein"]).strip()
    liste = themen_roh()
    if any(x["thema"] == name for x in liste) and name != alt_name:
        raise Fehler(f"Ein Thema „{name}“ gibt es schon.")
    pos = next((i for i, x in enumerate(liste) if x["thema"] == alt_name), None)
    if pos is None:
        liste.append(t)
    else:
        alt = liste[pos]
        liste[pos] = {**{k: v for k, v in alt.items() if k not in ("thema", "art", "dauer", "inhalt", "norm", "norm_allgemein")}, **t}
    _speichern(liste, entfernt_weg=[name])
    return {"ok": True, "thema": t}


def thema_loeschen(name: str) -> dict:
    liste = themen_roh()
    if not any(x["thema"] == name for x in liste):
        raise Fehler("Thema nicht gefunden.", 404)
    _speichern([x for x in liste if x["thema"] != name], entfernt_dazu=[name])
    return {"ok": True}


def reihenfolge(namen: list[str]) -> dict:
    liste = themen_roh()
    pos = {n: i for i, n in enumerate(namen)}
    alt = {x["thema"]: i for i, x in enumerate(liste)}
    liste.sort(key=lambda x: pos.get(x["thema"], len(pos) + alt[x["thema"]]))
    _speichern(liste)
    return {"ok": True}


def _speichern(liste: list[dict], entfernt_dazu=(), entfernt_weg=()) -> None:
    c = config.load()
    ent = [x for x in (c.get("planung_themen_entfernt") or []) if x not in entfernt_weg] + [x for x in entfernt_dazu]
    config.save({"planung_themen": liste, "planung_themen_entfernt": sorted(set(ent))})


# ------------------------------------------------------------------ Prüfgrundlagen

def liste() -> list[dict]:
    return [p for p in config.load().get("pruefgrundlagen") or [] if isinstance(p, dict) and p.get("kuerzel")]


def iso27001_controls() -> list[tuple[str, str]]:
    out = [(k, v[0]) for k, v in normkatalog.HS.items() if not k.startswith("10.")]
    out += [("10.1", "Fortlaufende Verbesserung"), ("10.2", "Nichtkonformität und Korrekturmaßnahmen")]
    out += [(k, v[0]) for k, v in normkatalog.ANHANG_A.items()]
    return out


def _norm_ctrl(c: str) -> str:
    """„A5.1“, „A.5.1“, „ISO 27001 A.5.1“, „6.1.2“ → einheitliche Kennung („A.5.1“ bzw. „6.1“)."""
    c = str(c or "").strip().upper().replace(" ", "")
    c = re.sub(r"^(ISO(/IEC)?)?27001(:2022)?[:\-]?", "", c)
    m = re.match(r"^(A\.?)?(\d+)\.(\d+)", c)
    if not m:
        return ""
    return f"A.{m.group(2)}.{m.group(3)}" if m.group(1) else f"{m.group(2)}.{m.group(3)}"


def text_aus_datei(name: str, roh: bytes) -> str:
    ext = Path(name).suffix.lower()
    if ext == ".pdf":
        import pdfplumber
        with pdfplumber.open(io.BytesIO(roh)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    if ext == ".docx":
        from docx import Document
        d = Document(io.BytesIO(roh))
        teile = [p.text for p in d.paragraphs]
        for t in d.tables:
            for r in t.rows:
                zellen = []
                for c in r.cells:
                    if c.text not in zellen:
                        zellen.append(c.text)
                teile.append(" | ".join(zellen))
        return "\n".join(teile)
    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(roh), read_only=True, data_only=True)
        teile = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                werte = [str(v) for v in row if v not in (None, "")]
                if werte:
                    teile.append(" | ".join(werte))
        return "\n".join(teile)
    return roh.decode("utf-8", errors="replace")


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_S = {"type": "string"}
SCHEMA = _obj({
    "kuerzel": _S, "name": _S,
    "anforderungen": {"type": "array", "items": _obj({
        "id": _S, "titel": _S, "iso27001": {"type": "array", "items": _S}, "thema": _S})}})


def _teile(text: str, n: int) -> list[str]:
    if len(text) <= n:
        return [text]
    out, i = [], 0
    while i < len(text):
        out.append(text[i:i + n])
        i += n - 1000  # etwas Überlappung, damit keine Anforderung zerschnitten verloren geht
    return out


def analysieren(dateien: list[dict], kuerzel: str = "", name: str = "") -> dict:
    """Vorschau: Anforderungen der Prüfgrundlage per KI lesen und den ISO-27001-Controls zuordnen. Schreibt nichts."""
    from . import ki
    if not dateien:
        raise Fehler("Bitte eine Datei ablegen (PDF, Word, Excel oder Text).")
    texte, namen = [], []
    for f in dateien:
        n = Path(str(f.get("name") or "datei")).name
        if Path(n).suffix.lower() not in ENDUNGEN:
            raise Fehler(f"„{n}“: nur PDF, Word (.docx), Excel (.xlsx) oder Text.")
        try:
            texte.append(text_aus_datei(n, base64.b64decode(f.get("daten") or "")))
        except Exception as e:
            raise Fehler(f"„{n}“ konnte nicht gelesen werden: {e}")
        namen.append(n)
    text = "\n\n".join(texte).strip()
    if len(text) < 50:
        raise Fehler("In der Datei wurde kaum Text gefunden (gescanntes PDF?). Bitte eine Fassung mit Text ablegen.")
    st = ki.status(ZWECK)
    if not st.get("bereit"):
        raise Fehler(f"Keine KI bereit: {st.get('text')} (KI für „Neue Prüfgrundlage zuordnen“ auf der Seite „Prompts“ wählen.)")
    ctrls = iso27001_controls()
    themen = [{"thema": t["thema"], "iso27001": (t.get("norm") or {}).get("ISO 27001", [])} for t in themen_roh() if t.get("art") != "ablauf"]
    aufgabe = ki.prompt(ZWECK) or ("Lies die Anforderungen der Prüfgrundlage und ordne jede den passenden ISO/IEC 27001:2022-Controls zu.")
    teile = _teile(text, 200000 if st.get("anbieter") == "claude" else 45000)
    alle, kz, nm = {}, kuerzel.strip(), name.strip()
    for nr, teil in enumerate(teile, 1):
        p = (f"{aufgabe}\n\n"
             f"ISO/IEC 27001:2022 – Kapitel und Controls (nur diese Kennungen verwenden):\n"
             f"{json.dumps([f'{k} {v}' for k, v in ctrls], ensure_ascii=False)}\n\n"
             f"Themen der Auditplanung (mit ihren ISO-27001-Bezügen):\n{json.dumps(themen, ensure_ascii=False)}\n\n"
             "Regeln:\n- Jede prüfbare Anforderung einzeln mit ihrer Kennung aus dem Dokument (id) und einem kurzen Titel.\n"
             "- iso27001: Kennungen der inhaltlich passenden Controls/Kapitel; leer, wenn es keine sinnvolle Entsprechung gibt.\n"
             "- thema: Name des passendsten Themas aus der Liste; leer, wenn keines passt.\n"
             "- kuerzel/name: kurzes Kürzel (z. B. „B3S WA“) und Name der Prüfgrundlage.\n- Nichts erfinden.\n"
             + (f"(Teil {nr} von {len(teile)} des Dokuments.)\n" if len(teile) > 1 else "")
             + 'JSON-Format: {"kuerzel": "...", "name": "...", "anforderungen": [{"id": "...", "titel": "...", "iso27001": ["A.5.1"], "thema": "..."}]}\n\n'
             f"DOKUMENT ({', '.join(namen)}):\n{teil}")
        try:
            r = ki.frage(ki.system(), p, ZWECK, SCHEMA)
        except ki.KiFehler as e:
            raise Fehler(f"KI: {e}")
        kz = kz or str(r.get("kuerzel") or "").strip()
        nm = nm or str(r.get("name") or "").strip()
        for a in r.get("anforderungen") or []:
            if not isinstance(a, dict) or not str(a.get("id") or "").strip():
                continue
            i = str(a["id"]).strip()
            x = alle.setdefault(i, {"id": i, "titel": str(a.get("titel") or "").strip(), "iso27001": [], "thema": ""})
            for c in a.get("iso27001") or []:
                n = _norm_ctrl(c)
                if n and n in dict(ctrls) and n not in x["iso27001"]:
                    x["iso27001"].append(n)
            if not x["thema"] and str(a.get("thema") or "").strip() in {t["thema"] for t in themen}:
                x["thema"] = str(a["thema"]).strip()
    if not alle:
        raise Fehler("Die KI hat keine Anforderungen erkannt.")
    kz = kz or Path(namen[0]).stem[:20]
    return {"kuerzel": kz, "name": nm or kz, "dateien": namen, "anbieter": st.get("anbieter"),
            "anforderungen": list(alle.values()), "zuordnung": _themen_zuordnung(list(alle.values()))}


def _themen_zuordnung(anf: list[dict]) -> dict[str, list[str]]:
    """Thema → IDs der Anforderungen: über gemeinsame ISO-27001-Controls, ohne Entsprechung über das KI-Thema."""
    out = {}
    for t in themen_roh():
        iso = {_norm_ctrl(c) for c in (t.get("norm") or {}).get("ISO 27001", [])}
        ids = [a["id"] for a in anf if iso & set(a.get("iso27001") or [])]
        ids += [a["id"] for a in anf if not a.get("iso27001") and a.get("thema") == t["thema"] and a["id"] not in ids]
        if ids:
            out[t["thema"]] = ids
    return out


def uebernehmen(daten: dict) -> dict:
    """Bestätigte Prüfgrundlage speichern: neue Normspalte + Normbezüge der Themen; nicht zuordenbare Anforderungen
    ohne Thema kommen in ein neues Thema „<Kürzel> – weitere Anforderungen“."""
    kz = str(daten.get("kuerzel") or "").strip()
    if not kz:
        raise Fehler("Bitte ein Kürzel für die Prüfgrundlage angeben.")
    from . import planung
    if kz in planung.THEMEN_SPALTEN:
        raise Fehler(f"„{kz}“ ist bereits eine feste Normspalte – bitte ein anderes Kürzel wählen.")
    anf = []
    for a in daten.get("anforderungen") or []:
        if isinstance(a, dict) and str(a.get("id") or "").strip():
            anf.append({"id": str(a["id"]).strip(), "titel": str(a.get("titel") or "").strip(),
                        "iso27001": [n for n in (_norm_ctrl(c) for c in _liste(a.get("iso27001"))) if n],
                        "thema": str(a.get("thema") or "").strip(), "eigen": not _liste(a.get("iso27001"))})
    if not anf:
        raise Fehler("Keine Anforderungen zum Übernehmen.")
    zu = _themen_zuordnung(anf)
    liste_t = themen_roh()
    for t in liste_t:
        norm = dict(t.get("norm") or {})
        if zu.get(t["thema"]):
            norm[kz] = zu[t["thema"]]
        else:
            norm.pop(kz, None)
        if norm:
            t["norm"] = norm
    zugeordnet = {i for ids in zu.values() for i in ids}
    rest = [a["id"] for a in anf if a["id"] not in zugeordnet]
    neues = ""
    if rest:
        neues = f"{kz} – weitere Anforderungen"
        t = next((x for x in liste_t if x["thema"] == neues), None)
        if not t:
            t = {"thema": neues, "art": "thema", "dauer": 60, "inhalt": [], "norm": {}}
            liste_t.append(t)
        t["norm"] = {**(t.get("norm") or {}), kz: rest}
        t["inhalt"] = [f"{a['id']} {a['titel']}".strip() for a in anf if a["id"] in rest][:40]
    pg = [p for p in liste() if p["kuerzel"] != kz]
    pg.append({"kuerzel": kz, "name": str(daten.get("name") or kz).strip(), "dateien": daten.get("dateien") or [],
               "anforderungen": anf, "erstellt": db.now()})
    config.save({"planung_themen": liste_t, "pruefgrundlagen": pg})
    return {"ok": True, "kuerzel": kz, "themen": len(zu), "eigene": len([a for a in anf if a["eigen"]]), "neues_thema": neues}


def entfernen(kuerzel: str) -> dict:
    pg = liste()
    if not any(p["kuerzel"] == kuerzel for p in pg):
        raise Fehler("Prüfgrundlage nicht gefunden.", 404)
    liste_t = themen_roh()
    for t in liste_t:
        if kuerzel in (t.get("norm") or {}):
            t["norm"] = {k: v for k, v in t["norm"].items() if k != kuerzel}
    config.save({"planung_themen": liste_t, "pruefgrundlagen": [p for p in pg if p["kuerzel"] != kuerzel]})
    return {"ok": True}
