"""Auswertung von Transkripten: neutrale Auditnotiz, mögliche Feststellungen, Konsolidieren.

Anbieter (Einstellung „ki“ → „anbieter“):
- „aus“ (Voreinstellung): keine KI. Mögliche Feststellungen werden per Stichwortsuche vorgeschlagen,
  eine neutrale Notiz entsteht nicht automatisch. Nichts verlässt den Rechner.
- „ollama“: lokales Modell über Ollama (http://127.0.0.1:11434). Nichts verlässt den Rechner.

Ein Cloud-Anbieter ist bewusst nicht eingebaut, solange Ben das nicht ausdrücklich entschieden hat.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

from . import config

STANDARD = {"anbieter": "aus", "ollama_url": "http://127.0.0.1:11434", "ollama_modell": "qwen2.5:14b", "zeitlimit": 600}


def einstellungen() -> dict:
    k = config.load().get("ki") or {}
    return {**STANDARD, **(k if isinstance(k, dict) else {})}


def status() -> dict:
    e = einstellungen()
    if e["anbieter"] == "ollama":
        try:
            with urllib.request.urlopen(e["ollama_url"].rstrip("/") + "/api/tags", timeout=3) as r:
                tags = json.loads(r.read() or b"{}")
            modelle = [m.get("name") for m in tags.get("models", [])]
            ok = any(m == e["ollama_modell"] or m.split(":")[0] == e["ollama_modell"].split(":")[0] for m in modelle)
            return {"anbieter": "ollama", "bereit": ok, "modell": e["ollama_modell"], "modelle": modelle,
                    "text": f"Lokales Modell {e['ollama_modell']} (Ollama)" if ok else
                    f"Ollama läuft, aber das Modell „{e['ollama_modell']}“ fehlt – im Terminal: ollama pull {e['ollama_modell']}"}
        except Exception:
            return {"anbieter": "ollama", "bereit": False, "modell": e["ollama_modell"],
                    "text": "Ollama ist nicht erreichbar – bitte Ollama starten (https://ollama.com)."}
    return {"anbieter": "aus", "bereit": False,
            "text": "Keine KI eingerichtet: Feststellungen werden per Stichwortsuche vorgeschlagen."}


class KiFehler(Exception):
    pass


def _ollama(system: str, prompt: str) -> str:
    e = einstellungen()
    body = json.dumps({"model": e["ollama_modell"], "stream": False, "format": "json",
                       "options": {"temperature": 0.2, "num_ctx": 32768},
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(e["ollama_url"].rstrip("/") + "/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=int(e["zeitlimit"])) as r:
            return json.loads(r.read())["message"]["content"]
    except urllib.error.URLError as ex:
        raise KiFehler(f"Ollama nicht erreichbar: {ex}")


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise KiFehler("Die KI hat keine auswertbare Antwort geliefert.")
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        raise KiFehler("Die KI-Antwort war kein gültiges JSON.")


def frage(system: str, prompt: str) -> dict:
    e = einstellungen()
    if e["anbieter"] == "ollama":
        return _json(_ollama(system, prompt))
    raise KiFehler("Keine KI eingerichtet.")


SYSTEM = ("Du bist erfahrener Zertifizierungsauditor (ISO/IEC 17021-1, ISO/IEC 27006). Du schreibst sachlich, neutral, "
          "in der dritten Person und im Präteritum, ohne Wertungen über Personen und ohne Namen von Gesprächspartnern "
          "(nur Funktionen). Du erfindest nichts: nur, was im Material steht. Antworte ausschließlich mit JSON.")


def transkript_auswerten(text: str, session: str, standards: list[str], einstufungen: list[str]) -> dict:
    prompt = (f"Audit-Session: {session or 'nicht zugeordnet'}\nAuditierte Standards: {', '.join(standards) or '–'}\n"
              f"Mögliche Einstufungen: {', '.join(einstufungen)}\n\n"
              "Aufgabe: 1) Schreibe aus dem Transkript eine neutrale Auditnotiz (was wurde besprochen, welche Nachweise "
              "wurden gezeigt/eingesehen, welche Regelungen bestehen). 2) Liste mögliche Feststellungen mit Sachverhalt, "
              "Einstufung (aus der Liste), Normbezug (Standard + Kapitel/Annex, falls erkennbar) und dem Beleg aus dem Transkript. "
              "3) Nenne eingesehene Dokumente. 4) Inhalte, die thematisch zu einer anderen Session gehören, unter „andere_themen“.\n"
              'JSON-Format: {"notiz": "...", "dokumente": ["..."], "feststellungen": [{"sachverhalt": "...", "einstufung": "...", '
              '"normbezug": "...", "beleg": "..."}], "andere_themen": [{"thema": "...", "text": "..."}]}\n\n'
              f"TRANSKRIPT:\n{text[:60000]}")
    return frage(SYSTEM, prompt)


def konsolidieren(sessions: list[dict], vorschlaege: list[dict], einstufungen: list[str]) -> dict:
    prompt = ("Konsolidiere die Auditnotizen und möglichen Feststellungen eines Audits.\n"
              "- Ordne Inhalte, die in einer Session besprochen wurden, aber thematisch zu einer anderen Session gehören, dort ein.\n"
              "- Fasse doppelte oder überlappende Feststellungen zusammen (Liste der zusammengefassten IDs angeben).\n"
              "- Formuliere neutral; erfinde nichts.\n"
              f"Mögliche Einstufungen: {', '.join(einstufungen)}\n"
              'JSON-Format: {"sessions": [{"id": "...", "notiz": "..."}], "feststellungen": [{"ids": [1, 2], "sachverhalt": "...", '
              '"einstufung": "...", "normbezug": "...", "session": "..."}]}\n\n'
              f"SESSIONS:\n{json.dumps(sessions, ensure_ascii=False)[:50000]}\n\n"
              f"FESTSTELLUNGEN:\n{json.dumps(vorschlaege, ensure_ascii=False)[:20000]}")
    return frage(SYSTEM, prompt)


# ------------------------------------------------------------------ ohne KI: Stichwortsuche

HINWEISWOERTER = re.compile(
    r"\b(nicht|kein(e|en|er)?|fehl(t|en|end)|veraltet|überfällig|abweich\w*|unvollständig|nicht (dokumentiert|umgesetzt|geregelt|"
    r"nachgewiesen|durchgeführt|aktuell)|noch offen|vergessen|ausstehend|lücke|mangel|problem)\b", re.I)


SPRECHER = re.compile(r"^\s*(\[?\d{1,2}:\d{2}(:\d{2})?\]?\s*)?([A-ZÄÖÜ][\w./ -]{0,30}?|Sprecher \d+|Speaker \d+)\s*:\s+")


def saetze(text: str) -> list[str]:
    out = []
    for zeile in (text or "").splitlines():
        zeile = SPRECHER.sub("", zeile).strip()
        zeile = re.sub(r"\s+", " ", zeile)
        out += [s.strip() for s in re.split(r"(?<=[.!?])\s+", zeile) if len(s.strip()) > 25]
    return out


def stichwort_vorschlaege(text: str) -> list[dict]:
    out, gesehen = [], set()
    for s in saetze(text):
        if not HINWEISWOERTER.search(s):
            continue
        k = s.lower()[:80]
        if k in gesehen:
            continue
        gesehen.add(k)
        sv = re.sub(r"^((ach|also|ja|naja|ähm?|und)\b[,\s]*)+", "", s, flags=re.I)
        out.append({"sachverhalt": sv[:1].upper() + sv[1:], "einstufung": "Hinweis", "normbezug": "", "beleg": s})
    return out[:25]
