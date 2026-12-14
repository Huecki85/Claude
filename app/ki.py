"""Auswertung von Transkripten: neutrale Auditnotiz, mögliche Feststellungen, Konsolidieren.

Anbieter (Einstellung „ki“ → „anbieter“):
- „aus“ (Voreinstellung): keine KI. Mögliche Feststellungen werden per Stichwortsuche vorgeschlagen,
  eine neutrale Notiz entsteht nicht automatisch. Nichts verlässt den Rechner.
- „ollama“: lokales Modell über Ollama (http://127.0.0.1:11434). Nichts verlässt den Rechner.
- „claude“ (Anthropic-API): nur für Einsatzfälle (Prompts), bei denen es auf der Seite „Prompts“ ausdrücklich
  gewählt wurde (Entscheidung Ben, 14.12.2026: KI je Einsatzfall wählbar, Voreinstellung lokal). Dann werden die
  Texte dieses Einsatzfalls an Anthropic übertragen. Der API-Schlüssel liegt nur im Datenordner (Datei anthropic_api_key, nur für den Benutzer lesbar)
  oder kommt aus ANTHROPIC_API_KEY bzw. `ant auth login`.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

import os
from pathlib import Path

from . import config, db

STANDARD = {"stand": 2, "anbieter": "ollama", "ollama_url": "http://127.0.0.1:11434", "ollama_modell": "gemma4:26b", "zeitlimit": 900,
            "claude_modell": "claude-opus-5-5", "claude_effort": "high"}


def einstellungen() -> dict:
    k = config.load().get("ki") or {}
    k = dict(k) if isinstance(k, dict) else {}
    if int(k.get("stand") or 0) < 2:  # ältere Einstellung: neue Voreinstellung (Ben, 13.12.: Ollama mit gemma4:26b)
        for f in ("stand", "anbieter", "ollama_modell", "zeitlimit"):
            k.pop(f, None)
    return {**STANDARD, **k}


# ------------------------------------------------------------------ Claude je Audit

def _schluessel_datei() -> Path:
    return config.data_dir() / "anthropic_api_key"


def schluessel_vorhanden() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or (_schluessel_datei().is_file() and _schluessel_datei().read_text().strip()))


def schluessel_speichern(schluessel: str) -> None:
    p = _schluessel_datei()
    schluessel = (schluessel or "").strip()
    if not schluessel:
        if p.is_file():
            p.write_text("")
        return
    fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(schluessel)
    os.chmod(str(p), 0o600)


def _sdk():
    try:
        import anthropic
        return anthropic
    except ImportError:
        return None


# Einsatzfälle (= Prompts auf der Seite „Prompts“); je Einsatzfall wählbar: lokal | claude | aus
EINSATZFAELLE_FEST = ["notiz_formulieren", "notizen_transkript", "notizen_konsolidieren", "bnetza_zuordnung", "bnetza_27019", "planung_pruefgrundlage", "zusammenfassung_firmenprofil", "zusammenfassung_audit"]
WAHL = ("lokal", "claude", "aus")


def wahl(zweck: str) -> str:
    """KI für einen Einsatzfall: Auswahl auf der Prompts-Seite (config ki_auswahl), sonst lokal."""
    w = (config.load().get("ki_auswahl") or {})
    v = str(w.get(zweck) or "").strip()
    if not v and zweck.startswith("feststellung_"):
        v = str(w.get("feststellung") or "").strip()
    return v if v in WAHL else "lokal"


def _claude_status(e: dict) -> dict:
    if _sdk() is None:
        return {"anbieter": "claude", "bereit": False, "claude": True,
                "text": "Das Paket „anthropic“ fehlt – bitte das Installationsskript erneut ausführen."}
    if not schluessel_vorhanden() and not Path.home().joinpath(".config", "anthropic").exists():
        return {"anbieter": "claude", "bereit": False, "claude": True,
                "text": "Kein API-Schlüssel hinterlegt (Seite „Prompts“ → KI-Einstellungen) bzw. keine Anmeldung per ant auth login."}
    return {"anbieter": "claude", "bereit": True, "claude": True, "modell": e["claude_modell"],
            "text": f"Claude ({e['claude_modell']}) über die Anthropic-API – die Texte dieses Einsatzfalls werden an Anthropic übertragen."}


def status(zweck: str = "", audit_id: str = "") -> dict:
    """Status der KI für einen Einsatzfall (audit_id nur noch aus Kompatibilität)."""
    e = einstellungen()
    w = wahl(zweck) if zweck else "lokal"
    if w == "claude":
        st = _claude_status(e)
    elif w == "aus":
        st = {"anbieter": "aus", "bereit": False, "claude": False, "text": "Für diesen Einsatzfall ist keine KI gewählt."}
    else:
        st = _lokal_status({**e, "anbieter": "ollama"})
        st["claude"] = False
    st["wahl"] = w
    st["zweck"] = zweck
    return st


def alle_status(zwecke: list[str]) -> dict:
    e = einstellungen()
    lokal = _lokal_status({**e, "anbieter": "ollama"})
    claude = _claude_status(e)
    out = {}
    for z in zwecke:
        w = wahl(z)
        out[z] = {"wahl": w, **(claude if w == "claude" else lokal if w == "lokal" else
                                {"anbieter": "aus", "bereit": False, "text": "keine KI"})}
    return {"zwecke": out, "lokal": lokal, "claude": claude, "schluessel": schluessel_vorhanden()}


def _lokal_status(e: dict) -> dict:
    if e["anbieter"] == "ollama":
        try:
            with urllib.request.urlopen(e["ollama_url"].rstrip("/") + "/api/tags", timeout=3) as r:
                tags = json.loads(r.read() or b"{}")
            modelle = [m.get("name") for m in tags.get("models", []) if m.get("name")]
            modell, ersatz = modell_waehlen(e["ollama_modell"], modelle)
            if not modell:
                return {"anbieter": "ollama", "bereit": False, "modell": e["ollama_modell"], "modelle": modelle,
                        "text": "Ollama läuft, aber es ist kein Sprachmodell installiert – im Terminal: ollama pull gemma4:26b"}
            return {"anbieter": "ollama", "bereit": True, "modell": modell, "modelle": modelle,
                    "text": f"Lokales Modell {modell} (Ollama)" + (f" – „{e['ollama_modell']}“ ist nicht installiert, daher wird "
                                                                  f"„{modell}“ verwendet" if ersatz else "")}
        except Exception:
            return {"anbieter": "ollama", "bereit": False, "modell": e["ollama_modell"],
                    "text": "Ollama ist nicht erreichbar – bitte Ollama starten (https://ollama.com)."}
    return {"anbieter": "aus", "bereit": False,
            "text": "Keine KI eingerichtet: Feststellungen werden per Stichwortsuche vorgeschlagen."}


def modell_waehlen(gewuenscht: str, modelle: list[str]) -> tuple[str, bool]:
    """Eingestelltes Modell, wenn installiert; sonst ein installiertes Sprachmodell (gemma bevorzugt). (Name, Ersatz?)"""
    g = (gewuenscht or "").strip()
    if g in modelle:
        return g, False
    if g and ":" not in g and f"{g}:latest" in modelle:
        return f"{g}:latest", False
    sprach = [m for m in modelle if not re.search(r"embed|bge|minilm|nomic|rerank|vision|llava|whisper", m, re.I)]
    for vorzug in ("gemma4", "gemma", "qwen", "llama", "mistral"):
        treffer = [m for m in sprach if m.lower().startswith(vorzug)]
        if treffer:
            return treffer[0], True
    return (sprach[0], True) if sprach else ("", False)


def _ollama_modell(e: dict) -> str:
    try:
        with urllib.request.urlopen(e["ollama_url"].rstrip("/") + "/api/tags", timeout=3) as r:
            modelle = [m.get("name") for m in json.loads(r.read() or b"{}").get("models", []) if m.get("name")]
        return modell_waehlen(e["ollama_modell"], modelle)[0] or e["ollama_modell"]
    except Exception:
        return e["ollama_modell"]


class KiFehler(Exception):
    pass


def _ollama(system: str, prompt: str, schema: dict | None = None) -> str:
    e = einstellungen()
    # Kontextlänge nach Umfang (ca. 3 Zeichen je Token), mindestens 32k
    ctx = 32768 if len(prompt) < 80000 else 65536 if len(prompt) < 180000 else 131072
    body = json.dumps({"model": _ollama_modell(e), "stream": False, "format": schema or "json",
                       "options": {"temperature": 0.2 if not schema else 0, "num_ctx": ctx},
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


def _claude(system: str, prompt: str, schema: dict | None) -> str:
    anthropic = _sdk()
    if anthropic is None:
        raise KiFehler("Das Paket „anthropic“ ist nicht installiert.")
    e = einstellungen()
    datei = _schluessel_datei()
    schluessel = os.environ.get("ANTHROPIC_API_KEY") or (datei.read_text().strip() if datei.is_file() else "")
    client = anthropic.Anthropic(api_key=schluessel) if schluessel else anthropic.Anthropic()
    output_config = {"effort": e["claude_effort"]}
    if schema:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    try:
        with client.beta.messages.stream(
            model=e["claude_modell"], max_tokens=64000, system=system,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config=output_config,
            messages=[{"role": "user", "content": prompt}],
        ) as stream:
            r = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise KiFehler("Claude: API-Schlüssel ungültig.")
    except anthropic.PermissionDeniedError:
        raise KiFehler("Claude: Zugriff verweigert (Berechtigung des API-Schlüssels prüfen).")
    except anthropic.RateLimitError:
        raise KiFehler("Claude: Anfragelimit erreicht – bitte später erneut versuchen.")
    except anthropic.APIStatusError as ex:
        raise KiFehler(f"Claude: Fehler {ex.status_code}: {getattr(ex, 'message', ex)}")
    except anthropic.APIConnectionError:
        raise KiFehler("Claude: keine Verbindung zur Anthropic-API.")
    if r.stop_reason == "refusal":
        raise KiFehler("Claude hat die Auswertung abgelehnt.")
    if r.stop_reason == "max_tokens":
        raise KiFehler("Claude: Antwort zu lang (abgeschnitten).")
    return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")


def frage(system: str, prompt: str, zweck: str = "", schema: dict | None = None) -> dict:
    w = wahl(zweck) if zweck else "lokal"
    if w == "claude":
        return _json(_claude(system, prompt, schema))
    if w == "lokal":
        return _json(_ollama(system, prompt, schema))
    raise KiFehler("Für diesen Einsatzfall ist keine KI gewählt (Seite „Prompts“).")


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_S = {"type": "string"}
SCHEMA_TRANSKRIPT = _obj({
    "sessions": {"type": "array", "items": _obj({"id": _S, "notiz": _S, "dokumente": {"type": "array", "items": _S}})},
    "feststellungen": {"type": "array", "items": _obj({"sachverhalt": _S, "einstufung": _S, "normbezug": _S, "beleg": _S, "session": _S})}})
SCHEMA_KONSOLIDIEREN = _obj({
    "sessions": {"type": "array", "items": _obj({"id": _S, "notiz": _S})},
    "feststellungen": {"type": "array", "items": _obj({"ids": {"type": "array", "items": {"type": "integer"}}, "sachverhalt": _S,
                                                        "einstufung": _S, "normbezug": _S, "session": _S})}})


SYSTEM = ("Du bist erfahrener Zertifizierungsauditor (ISO/IEC 17021-1, ISO/IEC 27006). Du schreibst sachlich, neutral, "
          "in der dritten Person und im Präteritum, ohne Wertungen über Personen und ohne Namen von Gesprächspartnern "
          "(nur Funktionen). Du erfindest nichts: nur, was im Material steht. Antworte ausschließlich mit JSON.")


# Prompts (Reiter „Prompts“ auf der Startseite, gelten für alle Audits). Technische Teile (Datenformat) bleiben fest.
def prompt(name: str) -> str:
    p = config.load().get("ki_prompts") or {}
    return str(p.get(name) or "").strip()


def system(json_antwort: bool = True) -> str:
    basis = prompt("allgemein") or SYSTEM.replace(" Antworte ausschließlich mit JSON.", "")
    return basis + (" Antworte ausschließlich mit JSON." if json_antwort else "")


SCHEMA_TEXT = _obj({"text": _S})


def formulieren(art: str, text: str, kontext: dict | None = None, audit_id: str = "") -> str:
    """Freitext (Feststellung je Einstufung, Auditnotiz) mit dem passenden Prompt umformulieren."""
    kontext = kontext or {}
    if art == "feststellung":
        einst = str(kontext.get("einstufung") or "").strip()
        anweisung = prompt(f"feststellung_{einst}") or prompt("feststellung_Hinweis") or "Formuliere die Feststellung auditfest."
    else:
        anweisung = prompt("notiz_formulieren") or "Formuliere die Stichpunkte als neutrale Auditnotiz."
    ktext = "\n".join(f"{k}: {v}" for k, v in kontext.items() if str(v or "").strip())
    p = (f"{anweisung}\n\n" + (f"KONTEXT:\n{ktext}\n\n" if ktext else "") + f"TEXT:\n{text}\n\n"
         'Gib nur den fertigen Text zurück. JSON-Format: {"text": "..."}')
    zweck = (f"feststellung_{str(kontext.get('einstufung') or '').strip()}" if art == "feststellung" else "notiz_formulieren")
    r = frage(system(), p, zweck, SCHEMA_TEXT)
    out = str((r or {}).get("text") or "").strip()
    if not out:
        raise KiFehler("Die KI hat keinen Text geliefert.")
    return out


def transkript_auswerten(text: str, sessions: list[dict], standards: list[str], einstufungen: list[str], audit_id: str = "") -> dict:
    prompt_ = (f"Auditierte Standards: {', '.join(standards) or '–'}\nMögliche Einstufungen: {', '.join(einstufungen)}\n\n"
              "Sessions des Auditplans (id, Session-Nr., Thema, Datum, Zeit, Auditoren, Gesprächspartner):\n"
              f"{json.dumps(sessions, ensure_ascii=False)}\n\n"
              "Das Transkript ist keiner bestimmten Session zugeordnet; es kann Inhalte mehrerer Sessions enthalten.\n"
              "Aufgabe: " + (prompt("notizen_transkript") or "Ordne die Inhalte den Sessions zu, schreibe neutrale Auditnotizen und liste mögliche Feststellungen.") + "\n"
              "Feld id = id aus der Sessionliste (ohne passende Session: „allgemein“).\n"
              'JSON-Format: {"sessions": [{"id": "...", "notiz": "...", "dokumente": ["..."]}], "feststellungen": [{"sachverhalt": "...", '
              '"einstufung": "...", "normbezug": "...", "beleg": "...", "session": "..."}]}\n\n'
              f"TRANSKRIPT:\n{text if wahl('notizen_transkript') == 'claude' else text[:60000]}")
    return frage(system(), prompt_, "notizen_transkript", SCHEMA_TRANSKRIPT)


def konsolidieren(sessions: list[dict], vorschlaege: list[dict], einstufungen: list[str], audit_id: str = "") -> dict:
    prompt_ = ((prompt("notizen_konsolidieren") or "Konsolidiere die Auditnotizen und möglichen Feststellungen eines Audits.") + "\n"
              "Bei zusammengefassten Feststellungen die Liste der zusammengefassten IDs angeben.\n"
              f"Mögliche Einstufungen: {', '.join(einstufungen)}\n"
              'JSON-Format: {"sessions": [{"id": "...", "notiz": "..."}], "feststellungen": [{"ids": [1, 2], "sachverhalt": "...", '
              '"einstufung": "...", "normbezug": "...", "session": "..."}]}\n\n'
              f"SESSIONS:\n{json.dumps(sessions, ensure_ascii=False)[:50000]}\n\n"
              f"FESTSTELLUNGEN:\n{json.dumps(vorschlaege, ensure_ascii=False)[:20000]}")
    return frage(system(), prompt_, "notizen_konsolidieren", SCHEMA_KONSOLIDIEREN)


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
