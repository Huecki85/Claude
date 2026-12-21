"""Auswertung von Transkripten: neutrale Auditnotiz, mögliche Feststellungen, Konsolidieren.

Anbieter (Einstellung „ki“ → „anbieter“):
- „aus“ (Voreinstellung): keine KI. Mögliche Feststellungen werden per Stichwortsuche vorgeschlagen,
  eine neutrale Notiz entsteht nicht automatisch. Nichts verlässt den Rechner.
- „ollama“: lokales Modell über Ollama (http://127.0.0.1:11434). Nichts verlässt den Rechner.
- „claude“: nur für Einsatzfälle (Prompts), bei denen es auf der Seite „Prompts“ ausdrücklich
  gewählt wurde (Entscheidung Ben, 14.12.2026: KI je Einsatzfall wählbar, Voreinstellung lokal). Dann werden die
  Texte dieses Einsatzfalls an Anthropic übertragen. Zwei Wege (Einstellung ki.claude_weg):
  - „abo“ (Voreinstellung, Ben 14.12.): über die lokal installierte Claude-Code-CLI (`claude -p`), angemeldet mit
    Bens Claude-Abo (Pro/Max) – keine separaten API-Kosten. Ohne Werkzeuge, ohne Sitzungsspeicherung, in leerem Ordner.
  - „api“ (Rückfall): Anthropic-API mit Schlüssel im Datenordner (Datei anthropic_api_key, nur für den Benutzer lesbar),
    ANTHROPIC_API_KEY oder `ant auth login` – wird separat abgerechnet.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request

import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from . import config, db, fortschritt

STANDARD = {"stand": 2, "anbieter": "ollama", "ollama_url": "http://127.0.0.1:11434", "ollama_modell": "gemma4:26b", "zeitlimit": 900,
            "claude_modell": "claude-opus-5-5", "claude_effort": "high", "claude_weg": "abo", "claude_abo_modell": "",
            "claude_cli": "", "ollama_bildmodell": "", "ollama_denken": False, "ollama_kontext": 32768}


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
EINSATZFAELLE_FEST = ["screenshot_benennen", "veto_auswerten", "veto_lehre", "standorte_auslesen", "feststellungen_abgleich", "notiz_formulieren", "notizen_transkript", "notizen_konsolidieren", "vorschlaege_konsolidieren", "conotizen_auswerten", "vorjahr_auswerten", "bnetza_zuordnung", "bnetza_27019", "planung_pruefgrundlage", "planung_stufe1", "zusammenfassung_firmenprofil", "zusammenfassung_audit", "belege_auslesen", "reise_berechnen", "transfer_begruendung", "transfer_auslesen", "notizen_uebernahme", "uebersetzen", "audittrail_fragen", "audittrail_recherche", "audittrail_dokumente", "audittrail_vorherige", "audittrail_aenderungen", "normbezug_bestimmen", "audit_chat", "chat_prozessdokumente", "chat_prozesse_abgleich", "dqs_bewertung", "dqs_checkliste", "dqs_themen"]
WAHL = ("lokal", "claude", "aus")


INTERNET_STANDARD = {"zusammenfassung_firmenprofil": True, "reise_berechnen": True, "audittrail_recherche": True,
                     "audittrail_aenderungen": True}
OHNE_INTERNET = ("Du hast in dieser Anfrage keinen Internetzugriff. Verlangt die Anweisung eine Recherche im Internet, "
                 "nutze stattdessen nur das mitgegebene Material (und allgemein bekanntes Wissen, nur wenn sicher). "
                 "Schreibe trotzdem den vollständigen Text und erwähne die fehlende Recherche nicht im Text.")


def internet(zweck: str) -> bool:
    """Darf die KI für diesen Einsatzfall im Internet recherchieren? (nur Claude; Haken auf der Prompts-Seite)"""
    w = config.load().get("ki_internet") or {}
    if zweck in w:
        return bool(w[zweck])
    return bool(INTERNET_STANDARD.get(zweck))


def wahl(zweck: str) -> str:
    """KI für einen Einsatzfall: Auswahl auf der Prompts-Seite (config ki_auswahl), sonst lokal."""
    w = (config.load().get("ki_auswahl") or {})
    v = str(w.get(zweck) or "").strip()
    if not v and zweck.startswith("feststellung_"):
        v = str(w.get("feststellung") or "").strip()
    return v if v in WAHL else "lokal"


# ------------------------------------------------------------------ Claude über das Abo (Claude-Code-CLI)

ANLEITUNG_CLI = ("Claude Code installieren: im Terminal  curl -fsSL https://claude.ai/install.sh | bash  "
                 "– danach einmal  claude  starten und mit deinem Claude-Konto (Pro/Max) anmelden.")
_cli_cache: dict = {}


def claude_cli() -> str:
    """Pfad der Claude-Code-CLI. Die App läuft ohne Terminal-PATH, daher auch die üblichen Installationsorte prüfen."""
    eigen = str(einstellungen().get("claude_cli") or "").strip()
    if eigen and os.access(os.path.expanduser(eigen), os.X_OK):
        return os.path.expanduser(eigen)
    gefunden = shutil.which("claude")
    if gefunden:
        return gefunden
    h = Path.home()
    for p in (h / ".local/bin/claude", h / ".claude/local/claude", Path("/opt/homebrew/bin/claude"),
              Path("/usr/local/bin/claude"), h / ".npm-global/bin/claude", h / ".bun/bin/claude"):
        if p.is_file() and os.access(str(p), os.X_OK):
            return str(p)
    return ""


def _cli_env() -> dict:
    """Umgebung für die CLI: ohne API-Schlüssel, damit sicher das Abo genutzt wird (nicht die API-Abrechnung)."""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
                                                            "CLAUDE_CODE_USE_VERTEX", "ANTHROPIC_BASE_URL")}
    env["PATH"] = env.get("PATH", "/usr/bin:/bin") + os.pathsep + os.pathsep.join(
        [str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"])
    env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] = "1"
    return env


def _abo_status(cache_sek: float = 60) -> dict:
    jetzt = time.time()
    if _cli_cache.get("zeit", 0) > jetzt - cache_sek:
        return _cli_cache["status"]
    cli = claude_cli()
    if not cli:
        st = {"anbieter": "claude", "weg": "abo", "bereit": False, "claude": True, "installiert": False,
              "text": "Claude Code ist nicht installiert. " + ANLEITUNG_CLI}
    else:
        try:
            r = subprocess.run([cli, "auth", "status"], capture_output=True, text=True, timeout=20, env=_cli_env(),
                               cwd=tempfile.gettempdir())
            try:
                info = json.loads(r.stdout or "{}")
            except json.JSONDecodeError:
                info = {}
            methode = str(info.get("authMethod") or ("none" if r.returncode else "")).strip()
            if r.returncode != 0 or methode == "none":
                st = {"anbieter": "claude", "weg": "abo", "bereit": False, "claude": True, "installiert": True,
                      "text": "Claude Code ist installiert, aber nicht angemeldet – im Terminal  claude  starten und mit deinem Claude-Konto anmelden."}
            elif methode in ("claude.ai", "oauth_token", ""):
                st = {"anbieter": "claude", "weg": "abo", "bereit": True, "claude": True, "installiert": True,
                      "text": "Claude über dein Claude-Abo (Claude Code) – die Texte dieses Einsatzfalls werden an Anthropic übertragen."}
            else:
                st = {"anbieter": "claude", "weg": "abo", "bereit": False, "claude": True, "installiert": True,
                      "text": f"Claude Code ist mit „{methode}“ angemeldet, nicht mit dem Claude-Abo – im Terminal  claude auth login  ausführen."}
        except Exception as ex:
            st = {"anbieter": "claude", "weg": "abo", "bereit": False, "claude": True, "installiert": True,
                  "text": f"Claude Code antwortet nicht ({ex})."}
    _cli_cache.update({"zeit": jetzt, "status": st})
    return st


def _claude_abo(system: str, prompt: str, schema: dict | None, web: bool = False) -> str:
    cli = claude_cli()
    if not cli:
        raise KiFehler("Claude Code ist nicht installiert. " + ANLEITUNG_CLI)
    e = einstellungen()
    if schema:
        prompt = (prompt + "\n\nAntworte ausschließlich mit einem JSON-Objekt nach diesem JSON-Schema, ohne Text davor oder danach:\n"
                  + json.dumps(schema, ensure_ascii=False))
    # Ohne Werkzeuge; bei erlaubter Internetrecherche nur WebSearch/WebFetch (keine Datei- oder Befehlswerkzeuge)
    werkzeuge = ["--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch,WebFetch"] if web else ["--tools", ""]
    befehl = [cli, "-p", "--output-format", "json", *werkzeuge, "--system-prompt", system,
              "--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands",
              "--max-turns", "25" if web else "2"]
    if str(e.get("claude_abo_modell") or "").strip():
        befehl += ["--model", str(e["claude_abo_modell"]).strip()]
    with tempfile.TemporaryDirectory(prefix="auditmanager-ki-") as leer:   # leerer Arbeitsordner: keine Projektdateien sichtbar
        try:
            r = subprocess.run(befehl, input=prompt, capture_output=True, text=True, timeout=int(e["zeitlimit"]),
                               cwd=leer, env=_cli_env())
        except subprocess.TimeoutExpired:
            raise KiFehler(f"Claude (Abo): keine Antwort nach {int(e['zeitlimit'])} s.")
        except OSError as ex:
            raise KiFehler(f"Claude Code konnte nicht gestartet werden: {ex}")
    try:
        out = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        out = {}
    text = str(out.get("result") or "")
    if r.returncode != 0 or out.get("is_error") or not text:
        grund = (text or r.stderr or r.stdout or "").strip()[:400]
        _cli_cache.clear()
        if re.search(r"log ?in|auth|credential|unauthori", grund, re.I):
            raise KiFehler("Claude (Abo): nicht angemeldet – im Terminal  claude  starten und anmelden. " + grund)
        if re.search(r"limit|usage|quota|rate", grund, re.I):
            raise KiFehler("Claude (Abo): Nutzungslimit deines Abos erreicht – später erneut versuchen. " + grund)
        raise KiFehler("Claude (Abo): " + (grund or f"Fehler (Code {r.returncode})."))
    return text


def _claude_status(e: dict) -> dict:
    if e.get("claude_weg") != "api":
        return _abo_status()
    return {**_api_status(e), "weg": "api"}


def _api_status(e: dict) -> dict:
    if _sdk() is None:
        return {"anbieter": "claude", "bereit": False, "claude": True,
                "text": "Das Paket „anthropic“ fehlt – bitte das Installationsskript erneut ausführen."}
    if not schluessel_vorhanden() and not Path.home().joinpath(".config", "anthropic").exists():
        return {"anbieter": "claude", "bereit": False, "claude": True,
                "text": "Kein API-Schlüssel hinterlegt (Seite „Prompts“ → KI-Einstellungen) bzw. keine Anmeldung per ant auth login."}
    return {"anbieter": "claude", "bereit": True, "claude": True, "modell": e["claude_modell"],
            "weg": "api", "text": f"Claude ({e['claude_modell']}) über die Anthropic-API (separat abgerechnet) – die Texte dieses Einsatzfalls werden an Anthropic übertragen."}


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
    return {"zwecke": out, "lokal": lokal, "claude": claude, "schluessel": schluessel_vorhanden(),
            "claude_weg": "api" if e.get("claude_weg") == "api" else "abo", "anleitung_cli": ANLEITUNG_CLI}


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


_bildmodell_cache: dict = {}


def _faehigkeiten(e: dict, modell: str) -> list[str]:
    body = json.dumps({"model": modell}).encode()
    req = urllib.request.Request(e["ollama_url"].rstrip("/") + "/api/show", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return list(json.loads(r.read() or b"{}").get("capabilities") or [])


def _ollama_bildmodell(e: dict) -> str:
    """Lokales Modell, das Bilder versteht (Ollama-Fähigkeit „vision“): eingestelltes Modell zuerst."""
    gewuenscht = str(e.get("ollama_bildmodell") or "").strip() or _ollama_modell(e)
    if _bildmodell_cache.get("fuer") == gewuenscht and time.time() - _bildmodell_cache.get("t", 0) < 300:
        return _bildmodell_cache["modell"]
    try:
        with urllib.request.urlopen(e["ollama_url"].rstrip("/") + "/api/tags", timeout=3) as r:
            modelle = [m.get("name") for m in json.loads(r.read() or b"{}").get("models", []) if m.get("name")]
    except Exception as ex:
        raise KiFehler(f"Ollama nicht erreichbar: {ex}")
    kandidaten = ([gewuenscht] if gewuenscht in modelle else []) + sorted(
        (m for m in modelle if m != gewuenscht), key=lambda m: (not re.match(r"gemma|qwen.*vl|llava|llama3\.2-vision|minicpm", m, re.I), m))
    for m in kandidaten:
        try:
            if "vision" in _faehigkeiten(e, m):
                _bildmodell_cache.update({"fuer": gewuenscht, "modell": m, "t": time.time()})
                return m
        except Exception:
            continue
    raise KiFehler("Kein lokales Modell installiert, das Bilder versteht – im Terminal z. B.:  ollama pull gemma3:12b")


def bild_vorbereiten(pfad) -> tuple[bytes, str]:
    """Bild für die KI: verkleinert (max. 1568 px) als JPEG; ohne Pillow macOS sips, sonst unverändert (PNG/JPEG)."""
    pfad = Path(pfad)
    try:
        from PIL import Image
        import io
        with Image.open(pfad) as im:
            im = im.convert("RGB")
            im.thumbnail((1568, 1568))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=85)
            return b.getvalue(), "image/jpeg"
    except Exception:
        pass
    if Path("/usr/bin/sips").exists():
        with tempfile.TemporaryDirectory(prefix="auditmanager-bild-") as tmp:
            ziel = Path(tmp) / "bild.jpg"
            r = subprocess.run(["/usr/bin/sips", "-Z", "1568", "-s", "format", "jpeg", str(pfad), "--out", str(ziel)],
                               capture_output=True, timeout=60)
            if r.returncode == 0 and ziel.is_file():
                return ziel.read_bytes(), "image/jpeg"
    ext = pfad.suffix.lower()
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".webp"):
        return pfad.read_bytes(), {"png": "image/png", "gif": "image/gif", "webp": "image/webp"}.get(ext[1:], "image/jpeg")
    raise KiFehler(f"Bildformat {ext} kann ohne Umwandlung nicht an die KI gegeben werden.")


# Ollama bearbeitet Anfragen ohnehin nacheinander; laufen mehrere Aufgaben gleichzeitig (Transkript, Konsolidieren,
# Screenshot-Namen), warten sie im Hintergrund auf Ollama, jede mit eigenem Zeitlimit, und Modellwechsel (Bildmodell,
# andere Kontextlänge) laden das Modell neu. Deshalb: immer nur eine Anfrage an Ollama; Aufgaben, die Ben angestoßen
# hat, vor Hintergrund-Benennungen von Screenshots.
_kanal = threading.Condition()
_kanal_belegt = False
_kanal_wartend_vorrang = 0
_niedrig = threading.local()


class nachrangig:
    """Kontext: Anfragen in diesem Thread lassen anderen den Vortritt (z. B. Screenshot-Namen im Hintergrund)."""
    def __enter__(self):
        self._alt = getattr(_niedrig, "an", False)
        _niedrig.an = True
        return self

    def __exit__(self, *a):
        _niedrig.an = self._alt


def _kanal_holen() -> None:
    global _kanal_belegt, _kanal_wartend_vorrang
    vorrang = not getattr(_niedrig, "an", False)
    with _kanal:
        if _kanal_belegt or (not vorrang and _kanal_wartend_vorrang):
            fortschritt.detail("wartet auf die lokale KI (eine andere Aufgabe nutzt sie gerade) …")
        if vorrang:
            _kanal_wartend_vorrang += 1
        try:
            while _kanal_belegt or (not vorrang and _kanal_wartend_vorrang):
                _kanal.wait(1.0)
        finally:
            if vorrang:
                _kanal_wartend_vorrang -= 1
        _kanal_belegt = True


def _kanal_freigeben() -> None:
    global _kanal_belegt
    with _kanal:
        _kanal_belegt = False
        _kanal.notify_all()


_faehig_cache: dict = {}


def _kann(e: dict, modell: str, faehigkeit: str) -> bool:
    k = (e["ollama_url"], modell)
    if k not in _faehig_cache:
        try:
            _faehig_cache[k] = _faehigkeiten(e, modell)
        except Exception:
            return False
    return faehigkeit in _faehig_cache[k]


def _ollama(system: str, prompt: str, schema: dict | None = None, bilder: list | None = None) -> str:
    _kanal_holen()
    try:
        return _ollama_anfrage(system, prompt, schema, bilder)
    finally:
        _kanal_freigeben()


def _ollama_anfrage(system: str, prompt: str, schema: dict | None = None, bilder: list | None = None) -> str:
    import base64
    e = einstellungen()
    # Feste Kontextlänge (Wechsel erzwingt Neuladen des Modells); nur bei sehr langen Eingaben größer (ca. 3 Zeichen je Token)
    try:
        basis = max(8192, int(e.get("ollama_kontext") or 32768))
    except (TypeError, ValueError):
        basis = 32768
    noetig = (len(prompt) + len(system)) // 3 + 8192
    ctx = basis
    while ctx < noetig and ctx < 131072:
        ctx *= 2
    user = {"role": "user", "content": prompt}
    if bilder:
        user["images"] = [base64.b64encode(b).decode() for b, _ in bilder]
    modell = _ollama_bildmodell(e) if bilder else _ollama_modell(e)
    anfrage = {"model": modell, "stream": True, "format": schema or "json", "keep_alive": "30m",
               "options": {"temperature": 0.2 if not schema else 0, "num_ctx": ctx},
               "messages": [{"role": "system", "content": system}, user]}
    # Denkmodus (z. B. gemma4) kostet bei Auswertungen viel Zeit ohne erkennbaren Nutzen → aus, außer eingestellt
    if not e.get("ollama_denken") and _kann(e, modell, "thinking"):
        anfrage["think"] = False
    req = urllib.request.Request(e["ollama_url"].rstrip("/") + "/api/chat", data=json.dumps(anfrage).encode(),
                                 headers={"Content-Type": "application/json"})
    # Gestreamt lesen: das Zeitlimit gilt dann je Lesevorgang (Stillstand), nicht für die ganze Antwort –
    # lange Auswertungen laufen so durch, solange Ollama arbeitet.
    teile, gedacht, zuletzt = [], 0, 0.0
    fortschritt.detail("KI liest den Text …")
    try:
        with urllib.request.urlopen(req, timeout=int(e["zeitlimit"])) as r:
            for zeile in r:
                zeile = zeile.strip()
                if not zeile:
                    continue
                try:
                    stueck = json.loads(zeile)
                except json.JSONDecodeError:
                    continue
                if stueck.get("error"):
                    raise KiFehler(f"Ollama: {str(stueck['error'])[:300]}")
                msg = stueck.get("message") or {}
                teile.append(str(msg.get("content") or ""))
                gedacht += len(str(msg.get("thinking") or ""))
                if time.time() - zuletzt > 1.5:
                    zuletzt = time.time()
                    n = sum(len(t) for t in teile)
                    fortschritt.detail(f"KI schreibt … {n:,} Zeichen".replace(",", ".") if n
                                       else f"KI denkt nach … {gedacht:,} Zeichen".replace(",", "."))
                if stueck.get("done"):
                    break
        return "".join(teile)
    except (TimeoutError, socket.timeout):
        raise KiFehler(f"Ollama hat {int(e['zeitlimit'])} s lang nichts geliefert (Zeitlimit in den KI-Einstellungen).")
    except urllib.error.HTTPError as ex:
        raise KiFehler(f"Ollama: {ex.read().decode(errors='replace')[:300] or ex}")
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


def _claude(system: str, prompt: str, schema: dict | None, bilder: list | None = None, web: bool = False) -> str:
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
    extra = {"tools": [{"type": "web_search_20260318", "name": "web_search", "max_uses": 8},
                       {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 8}]} if web else {}
    nachrichten = [{"role": "user", "content": _inhalt(prompt, bilder)}]
    try:
        for _ in range(6):   # Websuche: Server kann die Runde unterbrechen (pause_turn) – dann fortsetzen
            with client.beta.messages.stream(
                model=e["claude_modell"], max_tokens=64000, system=system, **extra,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                output_config=output_config,
                messages=nachrichten,
            ) as stream:
                r = stream.get_final_message()
            if r.stop_reason != "pause_turn":
                break
            nachrichten = nachrichten + [{"role": "assistant", "content": r.content}]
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


def _inhalt(prompt: str, bilder: list | None):
    if not bilder:
        return prompt
    import base64
    return [{"type": "image", "source": {"type": "base64", "media_type": mt, "data": base64.b64encode(b).decode()}}
            for b, mt in bilder] + [{"type": "text", "text": prompt}]


def frage(system: str, prompt: str, zweck: str = "", schema: dict | None = None, bilder: list | None = None) -> dict:
    """bilder: [(Bytes, Medientyp)] – z. B. ein Screenshot (bild_vorbereiten)."""
    w = wahl(zweck) if zweck else "lokal"
    web = w == "claude" and bool(zweck) and internet(zweck) and not bilder
    if not web:
        system = system + " " + OHNE_INTERNET
    else:
        system = system + (" Für diese Anfrage darfst du im Internet recherchieren (Websuche, Webseiten abrufen). "
                           "Nutze nur seriöse Quellen (Unternehmenswebseite, Register, Geschäftsberichte) und übernimm nur gesicherte Angaben. "
                           "Keine Quellenangaben oder Links im Text, außer die Anweisung verlangt sie.")
    if w == "claude":
        if einstellungen().get("claude_weg") != "api":
            if bilder:
                raise KiFehler("Bilder kann die App nicht über das Claude-Abo senden – für diesen Einsatzfall auf der Seite "
                               "„Prompts“ die lokale KI wählen (oder Claude mit API-Schlüssel).")
            return _json(_claude_abo(system, prompt, schema, web))
        return _json(_claude(system, prompt, schema, bilder, web))
    if w == "lokal":
        return _json(_ollama(system, prompt, schema, bilder))
    raise KiFehler("Für diesen Einsatzfall ist keine KI gewählt (Seite „Prompts“).")


# ------------------------------------------------------------------ keine Spuren eines Transkripts in den Dokumenten

_ZEITSTEMPEL = re.compile(r"\s*(?:[\(\[]\s*\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?\s*(?:[-–]\s*\d{1,2}:\d{2}(?::\d{2})?)?\s*[\)\]]"
                          r"|\b\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?\b)")
_TRANSKRIPT = re.compile(r"\s*\(?\b(?:(?:laut|gemäß|lt\.|im|in dem|aus dem|aus|siehe|vgl\.)\s+)?(?:dem\s+)?"
                         r"(?:Transkript|Transcript|Mitschnitt|Gesprächsmitschnitt|Audioaufnahme|Tonaufnahme|Aufzeichnung des Gesprächs)"
                         r"(?:[\w.\-]*)\)?", re.I)
_SPRECHER = re.compile(r"(?m)^\s*(?:Sprecher|Speaker)\s*\d+\s*:\s*|\b(?:Sprecher|Speaker)\s*\d+\b", re.I)


def ohne_transkript(text: str) -> str:
    """Entfernt alles, was in Auditdokumenten auf ein Transkript hinweist (Zeitstempel, „laut Transkript“, Sprecher,
    Dateinamen). Ben, 14.12.2026: Inhalte sollen wie aus den eigenen Notizen wirken."""
    t = str(text or "")
    if not t:
        return t
    t = re.sub(r"\b[\w\-]*transkript[\w\-]*\.(?:txt|docx|pdf|vtt|srt|json|md)\b", "", t, flags=re.I)
    t = _SPRECHER.sub("", t)
    t = _ZEITSTEMPEL.sub("", t)
    t = _TRANSKRIPT.sub("", t)
    t = re.sub(r"\(\s*(?:siehe|vgl\.|s\.)?\s*\)", "", t, flags=re.I)
    t = re.sub(r"(?m)^(\s*)([a-zäöü])", lambda m: m.group(1) + m.group(2).upper(), t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = re.sub(r" +([.,;:])", r"\1", t)
    return "\n".join(z.strip() for z in t.splitlines()).strip()


NEUTRAL = ("WICHTIG: Schreibe alle Texte (Notizen, Sachverhalte, Nachweise) so, als stammten sie aus den eigenen Notizen "
           "des Auditors: keine Zeitstempel, keine wörtlichen Zitate, keine Umgangssprache, keine Hinweise auf ein Transkript, "
           "eine Aufnahme, einen Mitschnitt oder Sprecher; Gesprächspartner nur mit ihrer Funktion.")


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_S = {"type": "string"}
SCHEMA_TRANSKRIPT = _obj({
    "sessions": {"type": "array", "items": _obj({"id": _S, "notiz": _S, "dokumente": {"type": "array", "items": _S}})},
    "privat_ausgelassen": {"type": "array", "items": _S},
    "feststellungen": {"type": "array", "items": _obj({"sachverhalt": _S, "einstufung": _S, "normbezug": _S, "nachweis": _S,
                                                        "beleg": _S, "session": _S})}})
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


# Ben (15.12.2026): private Kommunikation ohne Auditbezug darf nie in Notizen, Feststellungen oder Zusammenfassungen
# einfließen. Die Regel hängt an jedem Systemprompt (auch an einem eigenen Prompt „allgemein“) und ist nicht abschaltbar.
PRIVAT_REGEL = ("Private Kommunikation ohne erkennbaren Auditbezug (z. B. Gespräche über Familie, Urlaub, Gesundheit, Freizeit, "
                "Sport, Wetter, Anreise, Essen, Kollegen oder Persönliches, Small Talk, Witze, private Telefonate) wird auf keinen "
                "Fall berücksichtigt: nicht zusammenfassen, nicht andeuten, nicht zitieren, keine Namen oder Details daraus "
                "übernehmen – auch nicht in Notizen, Feststellungen, Nachweisen oder Zusammenfassungen. Im Zweifel weglassen. "
                "Betriebliche Themen mit ähnlichen Wörtern (z. B. Urlaubsvertretung, Krankheitsvertretung, Notfallerreichbarkeit) "
                "sind Auditinhalt.")


# Ben (15.12.2026): zu viele positive Aspekte. Positive Feststellungen nur, wenn im Material ausdrücklich jemand einen
# positiven Aspekt benennt („hierfür positiver Aspekt“, „das ist eine Stärke“ …) oder etwas klar erkennbar besonders gut ist.
# Die Regel hängt an allen Feststellungs-Prompts und ist nicht abschaltbar; dazu filtert positiv_filtern das Ergebnis.
POSITIV_REGEL = ("Positive Feststellungen (positive Aspekte, Stärken, Good Practice) nur aufnehmen, wenn im Material ausdrücklich "
                 "ein positiver Aspekt benannt wird (z. B. „hierfür positiver Aspekt“, „das nehmen wir als Stärke auf“, "
                 "„Good Practice“) oder wenn klar ersichtlich ist, dass etwas weit über das Übliche hinaus besonders gut "
                 "umgesetzt ist. Normale Erfüllung der Anforderungen, ordentliche Dokumentation oder ein funktionierender "
                 "Prozess sind kein positiver Aspekt. Im Zweifel keine positive Feststellung.")
POSITIV_MARKER = re.compile(r"positiv|stärke|staerke|good[ -]?practice|best[ -]?practice|vorbildlich|beispielhaft|hervorragend|"
                            r"herausragend|ausgezeichnet|exzellent|lobenswert|besonders gut|überdurchschnittlich|"
                            r"weit über|sehr ausgereift|benchmark", re.I)


def ist_positiv(einstufung) -> bool:
    return bool(re.match(r"\s*(positiv|pa\b|stärke)", str(einstufung or ""), re.I))


def positiv_erlaubt(*belege) -> bool:
    """Darf eine positive Feststellung bleiben? Nur bei ausdrücklicher Nennung oder klar Besonderem im Beleg."""
    return any(POSITIV_MARKER.search(str(b or "")) for b in belege)


def positiv_filtern(liste: list, felder=("beleg", "zitat", "rohtext")) -> list:
    """Positive Feststellungen ohne ausdrückliche Nennung bzw. klar Besonderes im Beleg entfernen. Ohne Belegfeld
    zählt der Sachverhalt selbst."""
    out = []
    for f in liste or []:
        if isinstance(f, dict) and ist_positiv(f.get("einstufung")):
            belege = [f.get(k) for k in felder if str(f.get(k) or "").strip()]
            if not positiv_erlaubt(*(belege or [f.get("sachverhalt")])):
                continue
        out.append(f)
    return out


def lehren_text(hoechstens: int = 30) -> str:
    """Aktive Lehren aus dem Veto-Prozess (app/veto_lehren.py, Ben 21.12.2026) für jede KI-Anfrage."""
    try:
        ls = [x for x in (config.load().get("veto_lehren") or []) if isinstance(x, dict) and x.get("aktiv", True)
              and str(x.get("regel") or "").strip()]
    except Exception:
        return ""
    if not ls:
        return ""
    ls.sort(key=lambda x: -int(x.get("anzahl") or 0))
    zeilen = [f"- {('[' + x['bereich'] + '] ') if x.get('bereich') else ''}{str(x['regel']).strip()}" for x in ls[:hoechstens]]
    return (" Lehren aus früheren Veto-Prüfungen der Zertifizierungsstelle – diese Fehler sind schon vorgekommen und "
            "dürfen nicht wieder passieren; beachte sie, soweit sie den erzeugten Text betreffen:\n" + "\n".join(zeilen) + "\n")


def system(json_antwort: bool = True, mit_lehren: bool = True) -> str:
    basis = prompt("allgemein") or SYSTEM.replace(" Antworte ausschließlich mit JSON.", "")
    return basis + " " + PRIVAT_REGEL + (lehren_text() if mit_lehren else "") + (" Antworte ausschließlich mit JSON." if json_antwort else "")


SCHEMA_TEXT = _obj({"text": _S})


# Ben (16.12.2026): Die lokale KI lieferte bei Feststellungen ein Formulargerüst („Einstufung: NCB / Kurzbezeichnung: … /
# Norm / Regelwerk: … / Normkapitel: … / Feststellung: …“) statt des Fließtexts nach dem Prompt. Der Sachverhalt ist nur
# der Text für das Feld „Sachverhalt“; Einstufung, Normbezug und Bereich stehen in eigenen Feldern.
SACHVERHALT_REGEL = ("AUSGABE: Nur der Text für das Feld „Sachverhalt“ als zusammenhängender Fließtext in ganzen Sätzen. "
                     "Einstufung, Kurzbezeichnung, Norm/Regelwerk, Normkapitel und Bereich stehen in eigenen Feldern: nicht "
                     "als Zeilen oder Felder wiederholen, keine Feldbezeichnungen wie „Einstufung:“, „Kurzbezeichnung:“, "
                     "„Norm:“ oder „Feststellung:“, keine Überschriften, keine Aufzählungszeichen, kein Markdown. "
                     "Keine Normverweise im Text (Ben, 18.12.2026): Norm und Kapitel stehen in eigenen Feldern.")
_FELD = re.compile(r"^\s*(?:[-*•]\s*)?\**\s*(einstufung|kurzbezeichnung|kurztitel|titel|norm\s*/\s*regelwerk|regelwerk|norm(?:kapitel|bezug|punkt)?|"
                   r"kapitel|standard|bereich(?:\s*/\s*prozess)?|prozess|klassifizierung|kategorie|art der feststellung|"
                   r"feststellung|sachverhalt|beschreibung|objektive[rn]? nachweis(?:e)?|nachweis(?:e)?|anforderung|bewertung|"
                   r"abweichung|begründung)\s*\**\s*[:：]\s*\**", re.I)
_TEXTFELD = {"feststellung", "sachverhalt", "beschreibung"}
_META = {"einstufung", "kurzbezeichnung", "kurztitel", "titel", "regelwerk", "norm", "normkapitel", "normbezug", "normpunkt", "kapitel",
         "standard", "bereich", "prozess", "klassifizierung", "kategorie", "art der feststellung"}


def _feldname(m) -> str:
    return re.sub(r"\s*/\s*", "/", m.group(1).lower()).split("/")[0].strip() if m else ""


_JSON_TEXTFELDER = ("sachverhalt", "feststellung", "text", "beschreibung", "feststellungstext")


def json_auspacken(text) -> str:
    """Ben (18.12.2026): Die KI lieferte den Sachverhalt als JSON-Objekt ({"Einstufung": "NCB", "Kurzbezeichnung": …,
    "Sachverhalt": "…"}). Dann zählt nur das Textfeld daraus."""
    t = str(text or "").strip()
    t2 = re.sub(r"^```\w*\s*|\s*```$", "", t).strip()
    if not (t2.startswith("{") and t2.endswith("}")):
        return str(text or "")
    try:
        obj = json.loads(t2)
    except ValueError:
        m = re.search(r'"(?:sachverhalt|feststellung|text|beschreibung)"\s*:\s*"((?:[^"\\]|\\.)*)"', t2, re.I)
        if not m:
            return str(text or "")
        try:
            return json.loads('"' + m.group(1) + '"').strip()
        except ValueError:
            return m.group(1).strip()
    if isinstance(obj, dict):
        klein = {str(k).strip().lower(): v for k, v in obj.items()}
        for k in _JSON_TEXTFELDER:
            v = klein.get(k)
            if isinstance(v, str) and v.strip():
                return json_auspacken(v.strip())
    return str(text or "")


def ist_json_text(text) -> bool:
    return json_auspacken(text) != str(text or "")


def gerust(text: str) -> bool:
    """Sieht der Text wie ein Formulargerüst aus (mind. zwei Zeilen „Einstufung:“, „Norm:“ …)?"""
    if ist_json_text(text):
        return True
    n = sum(1 for z in str(text or "").splitlines() if _feldname(_FELD.match(z)) in _META)
    return n >= 2


def sachverhalt_bereinigen(text: str) -> str:
    """KI-Ausgabe auf den Sachverhalt zurückführen: Metadatenzeilen weg, Feldbezeichnungen weg, Markdown weg."""
    t = json_auspacken(str(text or "")).replace("\r", "").strip()
    war_gerust = gerust(t)
    t = re.sub(r"^```\w*\s*|\s*```$", "", t)
    zeilen, inhalt = t.split("\n"), []
    hat_textfeld = any(_feldname(_FELD.match(z)) in _TEXTFELD for z in zeilen)
    im_text = not hat_textfeld
    for z in zeilen:
        m = _FELD.match(z)
        name = _feldname(m)
        if m and name in _META:
            im_text = False if hat_textfeld else im_text
            continue                                   # Einstufung/Norm/… stehen in eigenen Feldern
        if m and name in _TEXTFELD:
            im_text = True
            z = z[m.end():]
        elif m:                                        # Anforderung:/Nachweis:/Abweichung: → als Satzteil behalten
            z = z[m.end():]
            im_text = True if hat_textfeld else im_text
        if im_text or not hat_textfeld:
            inhalt.append(z)
    t = "\n".join(inhalt)
    t = re.sub(r"^\s{0,3}#{1,6}\s*", "", t, flags=re.M)        # Überschriften
    t = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), t)
    t = re.sub(r"^\s*[-*•]\s+", "", t, flags=re.M)               # Aufzählungszeichen
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    if war_gerust:   # Zeilen des Gerüsts zu Fließtext verbinden
        t = "\n\n".join(re.sub(r"\s*\n\s*", " ", a).strip() for a in re.split(r"\n\s*\n", t) if a.strip())
    return t


def formulieren(art: str, text: str, kontext: dict | None = None, audit_id: str = "", normfrei: bool = True) -> str:
    """Freitext (Feststellung je Einstufung, Auditnotiz) mit dem passenden Prompt umformulieren.
    normfrei=False: Normverweise bei NC/VP/IS nicht entfernen (fs_ki übernimmt sie vorher in die Normfelder)."""
    from . import fs_normfrei
    kontext = kontext or {}
    einst = str(kontext.get("einstufung") or "").strip()
    if art == "feststellung":
        anweisung = prompt(f"feststellung_{einst}") or prompt("feststellung_Anmerkung") or "Formuliere die Feststellung auditfest."
        anweisung += "\n\n" + SACHVERHALT_REGEL
        if fs_normfrei.betroffen(einst):   # Ben (18.12.2026): keine Normverweise im Text (alle Einstufungen)
            anweisung += "\n\n" + fs_normfrei.NORMFREI_REGEL
        if fs_normfrei.ist_anmerkung(einst):
            anweisung += "\n\n" + fs_normfrei.ANMERKUNG_REGEL
    else:
        anweisung = prompt("notiz_formulieren") or "Formuliere die Stichpunkte als neutrale Auditnotiz."
    ktext = "\n".join(f"- {k}: {v}" for k, v in kontext.items() if str(v or "").strip())
    p = (f"{anweisung}\n\n" + (f"ANGABEN ZUR FESTSTELLUNG (nur zur Information, nicht als Felder ausgeben):\n{ktext}\n\n" if ktext else "")
         + f"TEXT:\n{text}\n\n"
         'Gib nur den fertigen Text zurück. JSON-Format: {"text": "..."}')
    zweck = (f"feststellung_{str(kontext.get('einstufung') or '').strip()}" if art == "feststellung" else "notiz_formulieren")
    r = frage(system(), p, zweck, SCHEMA_TEXT)
    out = str((r or {}).get("text") or "").strip()
    if art == "feststellung" and out:
        if gerust(out):   # noch einmal mit deutlichem Hinweis; danach jedenfalls bereinigen
            try:
                r2 = frage(system(), p + "\n\nDeine letzte Antwort war ein Formulargerüst mit Feldbezeichnungen. "
                           "Schreibe NUR den Sachverhalt als Fließtext.", zweck, SCHEMA_TEXT)
                out2 = str((r2 or {}).get("text") or "").strip()
                if out2:
                    out = out2
            except KiFehler:
                pass
        out = sachverhalt_bereinigen(out)
        if normfrei:
            out = fs_normfrei.bereinigen(out, einst)
    if not out:
        raise KiFehler("Die KI hat keinen Text geliefert.")
    return out


SCHEMA_NAME = _obj({"name": _S})
_UNERLAUBT = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
TAGESAKTUELL = "Tagesaktuelle Einsicht während des Audits"   # Ben, 15.12.2026: Nachweis ohne konkretes Datum

SCHEMA_SCREENSHOT = {"type": "object", "additionalProperties": False, "required": ["name", "sessions", "stichworte", "dokumente"],
                     "properties": {"name": {"type": "string"}, "sessions": {"type": "array", "items": {"type": "string"}},
                                    "stichworte": {"type": "array", "items": {"type": "string"}},
                                    "dokumente": {"type": "array", "items": {
                                        "type": "object", "additionalProperties": False, "required": ["name", "version", "datum"],
                                        "properties": {"name": {"type": "string"}, "version": {"type": "string"},
                                                       "datum": {"type": "string"}}}}}}


def screenshot_name(pfad, kontext: str = "") -> str:
    """Sprechender Name für einen Screenshot (Einsatzfall screenshot_benennen, Voreinstellung lokal)."""
    return screenshot_analyse(pfad, [], kontext)["name"]


def screenshot_analyse(pfad, sitzungen: list, kontext: str = "") -> dict:
    """Name + passende Sessions (Nummern aus `sitzungen` = [(nr, thema)]) für einen Screenshot – ein Bildaufruf.
    Ein Screenshot kann zu mehreren Sessions passen (Ben, 14.12.2026)."""
    anweisung = prompt("screenshot_benennen") or ("Sieh dir den Screenshot an und gib ihm einen kurzen, sprechenden Namen "
                                                  "(3–6 Wörter, Deutsch), der sagt, was zu sehen ist.")
    liste = "\n".join(f"- {nr}: {thema}" for nr, thema in sitzungen if nr)
    p = (f"{anweisung}\n\n" + (f"KONTEXT: {kontext}\n\n" if kontext else "")
         + (f"SESSIONS DES AUDITPLANS (Nummer: Thema):\n{liste}\n\nOrdne den Screenshot inhaltlich den Sessions zu, zu deren "
            "Thema er gehört (Nummern aus der Liste; mehrere möglich, wenn er zu mehreren Themen passt; leer, wenn keine passt). "
            "Maßgeblich ist, was zu sehen ist – nicht, wann er aufgenommen wurde.\n\n" if liste else "")
         + "stichworte: 5–15 Begriffe, die im Bild zu sehen sind (Überschriften, Dokument-, System- und Prozessnamen, "
           "Fachbegriffe) – damit wird das Bild an die passende Stelle der Auditnotizen gesetzt.\n"
         + "dokumente: Zeigt der Screenshot ein Dokument oder eine Datei, deren Titel bzw. Dateiname lesbar ist (z. B. "
           "Richtlinie, Verfahrensanweisung, Excel-Liste, Dateiname in der Titelleiste, Deckblatt, Kopf-/Fußzeile), dann je "
           "Dokument: name (Titel bzw. Dateiname genau wie im Bild, ohne Dateiendung), version (Versions-/Revisionsangabe "
           "wie im Bild, z. B. „1.3“, sonst leer), datum (konkretes Ausgabe-/Freigabe-/Stand-Datum des Dokuments als "
           "TT.MM.JJJJ, sonst leer – dann gilt es als tagesaktuelle Einsicht während des Audits). "
           "Keine Programmnamen (Excel, Teams …) und keine Dokumente, deren Namen nicht zu lesen sind; nichts erfinden. "
           "Sonst leere Liste.\n"
         + 'Name ohne Datum, ohne Dateiendung, ohne Anführungszeichen. JSON-Format: {"name": "...", "sessions": ["1.3"], '
           '"stichworte": ["..."], "dokumente": [{"name": "...", "version": "", "datum": ""}]}')
    r = frage(system(), p, "screenshot_benennen", SCHEMA_SCREENSHOT, [bild_vorbereiten(pfad)]) or {}
    name = _UNERLAUBT.sub(" ", ohne_transkript(str(r.get("name") or ""))).strip(" .-_")
    name = re.sub(r"\s+", " ", name)[:60].strip()
    if not name:
        raise KiFehler("Die KI hat keinen Namen geliefert.")
    gueltig = {str(nr) for nr, _ in sitzungen}
    nrn = []
    for x in r.get("sessions") or []:
        x = str(x).strip().split(" ")[0].rstrip(":.")
        if x in gueltig and x not in nrn:
            nrn.append(x)
    sw = [re.sub(r"\s+", " ", _UNERLAUBT.sub(" ", str(x))).strip()[:60] for x in (r.get("stichworte") or []) if str(x).strip()]
    doks = []
    for x in r.get("dokumente") or []:
        if not isinstance(x, dict):
            x = {"name": str(x)}
        n_ = re.sub(r"\s+", " ", ohne_transkript(str(x.get("name") or ""))).strip(" .-_\"'„“")
        n_ = re.sub(r"\.(docx?|xlsx?|xlsm|pptx?|pdf|vsdx?|txt|csv)$", "", n_, flags=re.I).strip()
        if len(n_) < 3:
            continue
        doks.append({"name": n_[:120], "version": str(x.get("version") or "").strip()[:30],
                     "datum": str(x.get("datum") or "").strip()[:30]})
    return {"name": name, "sessions": nrn, "stichworte": sw[:20], "dokumente": doks[:8]}


SCHEMA_STANDORTE = _obj({
    "einheit": _S,
    "standorte": {"type": "array", "items": _obj({
        "name": _S, "strasse": _S, "plz": _S, "ort": _S, "land": _S, "personen": _S, "dauer": _S, "zentrale": {"type": "boolean"},
        "zeiten": {"type": "array", "items": _obj({"standard": _S, "wert": _S})}})}})


def standorte_auslesen(text: str, bild: tuple | None, standards: list[str]) -> dict:
    """Standorte aus einem Screenshot der Kalkulation (Ben, 14.12.2026): erkannter Text (lokale Texterkennung) und/oder
    das Bild → je Standort Name, Anschrift, Personen, Auditzeit (gesamt und je Standard)."""
    anweisung = prompt("standorte_auslesen") or ("Lies aus dem Screenshot der Auditzeitkalkulation alle Standorte ab: je Standort "
                                                 "eine Zeile mit Firmierung, Anschrift, Personen und Auditzeit.")
    p = (f"{anweisung}\n\nAuditierte Standards (Reihenfolge): {', '.join(standards) or '–'}\n\n"
         + (f"ERKANNTER TEXT DES SCREENSHOTS (Zeile für Zeile, Tabellenzellen mit Leerzeichen getrennt):\n{text}\n\n" if text else "")
         + "Gib je Standort: name (Firmierung/Bezeichnung), strasse, plz, ort, land (leer, wenn nicht genannt), personen "
           "(Anzahl Mitarbeiter/Personen am Standort), dauer (Auditzeit vor Ort gesamt für diesen Standort), zentrale "
           "(true für Hauptsitz/Zentrale), zeiten (Auditzeit je Standard, falls die Tabelle sie getrennt ausweist; standard "
           "wie in der Liste oben). Zahlen wie in der Tabelle (Komma als Dezimaltrennzeichen). einheit: „Stunden“ oder "
           "„Tage“, je nachdem, worin die Tabelle die Auditzeit angibt. Summen- und Kopfzeilen sind keine Standorte. "
           "Nichts erfinden: was nicht zu sehen ist, bleibt leer.")
    return frage(system(), p, "standorte_auslesen", SCHEMA_STANDORTE, [bild] if bild else None) or {}


def abschnitt_groesse(zweck: str = "notizen_transkript") -> int:
    """Zeichen je Abschnitt bei langen Transkripten: lokal klein (Kontext + Dauer), Claude groß."""
    e = einstellungen()
    try:
        n = int(e.get("abschnitt_zeichen") or 0)
    except (TypeError, ValueError):
        n = 0
    return n if n >= 2000 else (50000 if wahl(zweck) == "claude" else 12000)


def abschnitte(text: str, groesse: int) -> list[str]:
    """Text an Zeilen- bzw. Satzgrenzen in Abschnitte von höchstens etwa `groesse` Zeichen teilen."""
    text = (text or "").strip()
    if len(text) <= groesse:
        return [text] if text else []
    out, akt = [], ""
    for zeile in text.splitlines(keepends=True):
        while len(zeile) > groesse:   # sehr lange Zeile (Transkript ohne Umbrüche): an Satzende teilen
            cut = max(zeile.rfind(". ", 0, groesse), zeile.rfind("? ", 0, groesse), zeile.rfind("! ", 0, groesse))
            cut = cut + 2 if cut > groesse // 2 else groesse
            if akt:
                out.append(akt); akt = ""
            out.append(zeile[:cut]); zeile = zeile[cut:]
        if len(akt) + len(zeile) > groesse and akt:
            out.append(akt); akt = ""
        akt += zeile
    if akt.strip():
        out.append(akt)
    return [x.strip() for x in out if x.strip()]


def transkript_auswerten(text: str, sessions: list[dict], standards: list[str], einstufungen: list[str], audit_id: str = "",
                         abschnitt: str = "") -> dict:
    prompt_ = (f"Auditierte Standards: {', '.join(standards) or '–'}\nMögliche Einstufungen: {', '.join(einstufungen)}\n\n"
              "Sessions des Auditplans (id, Session-Nr., Thema, Datum, Zeit, Auditoren, Gesprächspartner):\n"
              f"{json.dumps(sessions, ensure_ascii=False)}\n\n"
              "Das Transkript ist keiner bestimmten Session zugeordnet; es kann Inhalte mehrerer Sessions enthalten.\n"
              "Aufgabe: " + (prompt("notizen_transkript") or "Ordne die Inhalte den Sessions zu, schreibe neutrale Auditnotizen und liste mögliche Feststellungen.") + "\n"
              "Feld id = id aus der Sessionliste (ohne passende Session: „allgemein“).\n"
              + NEUTRAL + "\n" + POSITIV_REGEL + "\n" + PRIVAT_REGEL + " Feld privat_ausgelassen: je weggelassenem privaten Gesprächsteil nur ein "
              "allgemeines Stichwort (z. B. „Urlaub“, „Familie“), ohne Inhalte, Namen oder Details; sonst leere Liste.\n"
              "Feld nachweis: objektiver Nachweis, knapp und neutral, höchstens ein Satz und höchstens 4 Dokumente, keine "
              "Wiederholung des Sachverhalts (z. B. „Im Interview mit dem ISB erläutert; eingesehen: Organigramm, Stand 03/2026“). Feld beleg: kurze Textstelle aus dem Transkript nur zur internen Kontrolle.\n"
              "Feld normbezug: prüfe für JEDEN auditierten Standard, ob die Feststellung ihn betrifft, und nenne je betroffenem "
              "Standard Standard und Kapitel/Control, getrennt durch „; “ (z. B. „ISO 27001 A.5.15; ITSiKat 1b ENR 5.15“).\n"
              "Feld dokumente: je eingesehenem Dokument eine Angabe „Dokumentname in der Version xy vom TT.MM.JJJJ“; jeder "
              "Nachweis braucht ein konkretes Datum (Ausgabe-/Freigabe-/Stand-Datum). Ist keins genannt, „Dateiname "
              f"({TAGESAKTUELL})“. Version nur, wenn genannt.\n"
              'JSON-Format: {"sessions": [{"id": "...", "notiz": "...", "dokumente": ["..."]}], "privat_ausgelassen": ["..."], "feststellungen": [{"sachverhalt": "...", '
              '"einstufung": "...", "normbezug": "...", "nachweis": "...", "beleg": "...", "session": "..."}]}\n\n'
              + (f"Dies ist {abschnitt} eines längeren Transkripts. Werte nur diesen Abschnitt aus; Notizen kurz und "
                 "eigenständig, sie werden mit den anderen Abschnitten zusammengeführt.\n" if abschnitt else "")
              + f"\nTRANSKRIPT:\n{text if wahl('notizen_transkript') == 'claude' else text[:60000]}")
    return frage(system(), prompt_, "notizen_transkript", SCHEMA_TRANSKRIPT)


SCHEMA_CO = _obj({
    "zuordnung": {"type": "array", "items": _obj({"absatz": {"type": "integer"}, "session": _S})},
    "feststellungen": {"type": "array", "items": _obj({"absaetze": {"type": "array", "items": {"type": "integer"}}, "zitat": _S,
                                                        "einstufung": _S, "normbezug": _S, "session": _S})}})
SCHEMA_ABGLEICH = _obj({"ergebnisse": {"type": "array", "items": _obj({"id": {"type": "integer"}, "gleich": _S})}})


# ------------------------------------------------------------------ Übernahme aus einem verbundenen Audit (Ben, 15.12.2026)
SCHEMA_UEBERNAHME = _obj({"sessions": {"type": "array", "items": _obj({"id": _S, "notiz": _S,
                                                                        "dokumente": {"type": "array", "items": _S}})}})
SCHEMA_UMFORM = _obj({"text": _S})
UMFORM_REGEL = ("Inhalt, Aussage und Wesen bleiben exakt erhalten: nichts weglassen, nichts hinzufügen, keine Bewertung ändern; "
                "Fakten, Zahlen, Daten, Dokument-, System- und Rollenbezeichnungen unverändert übernehmen. Nur Satzbau, "
                "Reihenfolge innerhalb der Sätze und Wortwahl ändern, damit der Text wie eine eigenständige, neue Notiz wirkt.")


def notizen_uebernehmen(text: str, sessions: list[dict], abschnitt: str = "") -> dict:
    """Notizen aus dem Audit eines verbundenen Unternehmens: Inhalte den Sessions dieses Audits zuordnen und
    inhaltsgleich umformulieren."""
    p = ("Sessions des aktuellen Audits (id, Session-Nr., Thema, Datum, Zeit, Auditoren):\n"
         f"{json.dumps(sessions, ensure_ascii=False)}\n\n"
         "Aufgabe: " + (prompt("notizen_uebernahme") or "Ordne die Notizen den Sessions zu und formuliere sie inhaltsgleich um.") + "\n"
         + UMFORM_REGEL + " Audit- und Einsichtsdaten des anderen Audits werden zu den Daten der Sessions dieses Audits; "
         "Versions- und Standdaten von Dokumenten bleiben.\n"
         "Feld id = id aus der Sessionliste (ohne passende Session: „allgemein“). Feld dokumente: eingesehene Dokumente, je "
         f"Dokument „Name in der Version xy vom TT.MM.JJJJ“; ohne konkretes Datum „Name ({TAGESAKTUELL})“.\n"
         'JSON-Format: {"sessions": [{"id": "...", "notiz": "...", "dokumente": ["..."]}]}\n'
         + (f"Dies ist {abschnitt} der Notizen.\n" if abschnitt else "")
         + f"\nNOTIZEN AUS DEM VERBUNDENEN AUDIT:\n{text}")
    return frage(system(), p, "notizen_uebernahme", SCHEMA_UEBERNAHME)


SCHEMA_UEBERSETZEN = _obj({"uebersetzungen": {"type": "array", "items": _obj({"nr": {"type": "integer"}, "en": _S})}})


def uebersetzen(texte: list[str], ziel: str = "Englisch") -> dict[int, str]:
    """Deutsche Texte ins Englische (zweisprachige Dokumente) bzw. in die Zielsprache (Geltungsbereich in weiteren
    Sprachen, Ben 17.12.2026). Rückgabe: {Index: übersetzter Text}."""
    liste = "\n\n".join(f"[{i}]\n{t}" for i, t in enumerate(texte))
    zs = "" if ziel == "Englisch" else (f"ZIELSPRACHE: {ziel}. Übersetze in diese Sprache (nicht ins Englische); "
                                       f"Fachbegriffe der Zertifizierung in der üblichen {ziel}-Fachsprache.\n")
    p = (zs + "Aufgabe: " + (prompt("uebersetzen") or "Übersetze die Texte ins Englische, Inhalt unverändert.") + "\n"
         f"Feld nr = Nummer in eckigen Klammern, Feld en = Übersetzung ({ziel}) des ganzen Textes.\n"
         'JSON-Format: {"uebersetzungen": [{"nr": 0, "en": "..."}]}\n\nTEXTE:\n' + liste)
    r = frage(system(), p, "uebersetzen", SCHEMA_UEBERSETZEN) or {}
    out = {}
    for x in r.get("uebersetzungen") or []:
        try:
            i = int(x.get("nr"))
        except (TypeError, ValueError):
            continue
        en = str(x.get("en") or "").strip()
        if 0 <= i < len(texte) and en:
            out[i] = en
    return out


def notiz_umformulieren(text: str) -> str:
    """Eine Notiz inhaltsgleich umformulieren (Co-Auditoren-Notizen aus einem verbundenen Audit)."""
    p = ("Formuliere die folgende Auditnotiz neu. " + UMFORM_REGEL + " Absätze beibehalten.\n"
         'JSON-Format: {"text": "..."}\n\nNOTIZ:\n' + text)
    r = frage(system(), p, "notizen_uebernahme", SCHEMA_UMFORM) or {}
    neu = str(r.get("text") or "").strip()
    if not neu:
        raise KiFehler("Die KI hat keinen umformulierten Text geliefert.")
    return neu


def co_auswerten(absaetze: list[tuple[int, str]], sessions: list[dict], standards: list[str], einstufungen: list[str],
                 abschnitt: str = "") -> dict:
    """Notizen eines Co-Auditors: Absätze (Nummer, Text) den Sessions zuordnen und mögliche Feststellungen nennen.
    Die KI liefert nur Nummern bzw. wörtliche Zitate – der Wortlaut des Co-Auditors bleibt unverändert."""
    text = "\n".join(f"[{n}] {t}" for n, t in absaetze)
    p = (f"Auditierte Standards: {', '.join(standards) or '–'}\nMögliche Einstufungen: {', '.join(einstufungen)}\n\n"
         "Sessions des Co-Auditors laut Auditplan (id, Session-Nr., Thema, Datum, Zeit):\n"
         f"{json.dumps(sessions, ensure_ascii=False)}\n\n"
         "Aufgabe: " + (prompt("conotizen_auswerten") or "Ordne die Absätze den Sessions zu und nenne mögliche Feststellungen.") + "\n"
         "Feld session = id aus der Sessionliste (ohne passende Session: „allgemein“). Feld absatz/absaetze = Nummern in eckigen Klammern. "
         "Feld zitat = die Textstelle wörtlich aus den Notizen (nicht umformulieren). Absätze nicht verändern oder zusammenfassen. " + POSITIV_REGEL + "\n"
         'JSON-Format: {"zuordnung": [{"absatz": 1, "session": "..."}], "feststellungen": [{"absaetze": [1], "zitat": "...", '
         '"einstufung": "...", "normbezug": "...", "session": "..."}]}\n'
         + (f"Dies ist {abschnitt} der Notizen.\n" if abschnitt else "")
         + f"\nNOTIZEN DES CO-AUDITORS:\n{text}")
    return frage(system(), p, "conotizen_auswerten", SCHEMA_CO)


def co_abgleich(neue: list[dict], eigene: list[dict]) -> dict:
    """Mögliche Feststellungen eines Co-Auditors gegen die eigenen Feststellungen abgleichen (gleicher Sachverhalt?)."""
    p = ("Vergleiche die möglichen Feststellungen eines Co-Auditors (NEU) mit den Feststellungen des Auditleiters (VORHANDEN). "
         "Gib für jede neue Feststellung an, ob derselbe Sachverhalt bereits vorhanden ist (Feld gleich = Schlüssel der vorhandenen "
         "Feststellung, z. B. „F3“), sonst leer. Nur bei inhaltlich gleichem Sachverhalt, nicht bei bloß gleichem Thema.\n"
         'JSON-Format: {"ergebnisse": [{"id": 1, "gleich": ""}]}\n\n'
         f"NEU:\n{json.dumps(neue, ensure_ascii=False)[:30000]}\n\nVORHANDEN:\n{json.dumps(eigene, ensure_ascii=False)[:30000]}")
    return frage(system(), p, "conotizen_auswerten", SCHEMA_ABGLEICH)


def konsolidieren(sessions: list[dict], vorschlaege: list[dict], einstufungen: list[str], audit_id: str = "") -> dict:
    prompt_ = ((prompt("notizen_konsolidieren") or "Konsolidiere die Auditnotizen und möglichen Feststellungen eines Audits.") + "\n"
              "Bei zusammengefassten Feststellungen die Liste der zusammengefassten IDs angeben. " + POSITIV_REGEL + " Eine Zusammenfassung macht aus Abweichungen, Verbesserungspotenzialen oder Hinweisen nie eine positive Feststellung.\n"
              f"Mögliche Einstufungen: {', '.join(einstufungen)}\n"
              'JSON-Format: {"sessions": [{"id": "...", "notiz": "..."}], "feststellungen": [{"ids": [1, 2], "sachverhalt": "...", '
              '"einstufung": "...", "normbezug": "...", "session": "..."}]}\n\n'
              f"SESSIONS:\n{json.dumps(sessions, ensure_ascii=False)[:50000]}\n\n"
              f"FESTSTELLUNGEN:\n{json.dumps(vorschlaege, ensure_ascii=False)[:20000]}")
    return frage(system(), prompt_, "notizen_konsolidieren", SCHEMA_KONSOLIDIEREN)


SCHEMA_VORSCHLAEGE = _obj({
    "feststellungen": {"type": "array", "items": _obj({"ids": {"type": "array", "items": {"type": "integer"}}, "sachverhalt": _S,
                                                        "einstufung": _S, "normbezug": _S, "session": _S})}})


def vorschlaege_konsolidieren(vorschlaege: list[dict], einstufungen: list[str], audit_id: str = "") -> dict:
    """Ben, 14.12.2026: nur die noch nicht validierten möglichen Feststellungen aus „Meine Notizen“ zusammenführen
    (eigener Prompt „vorschlaege_konsolidieren“ auf der Seite Prompts)."""
    p = ((prompt("vorschlaege_konsolidieren") or "Konsolidiere die möglichen Feststellungen eines Audits und führe gleiche "
          "oder überlappende zusammen.") + "\n"
         "Gib jede Feststellung des Ergebnisses mit der Liste der IDs an, aus denen sie entsteht (eine ID allein = "
         "unverändert oder nur neu formuliert). Jede ID höchstens einmal. " + POSITIV_REGEL + " Eine Zusammenführung macht aus Abweichungen, Verbesserungspotenzialen oder Hinweisen nie eine positive Feststellung.\n"
         f"Mögliche Einstufungen: {', '.join(einstufungen)}\n"
         'JSON-Format: {"feststellungen": [{"ids": [1, 2], "sachverhalt": "...", "einstufung": "...", "normbezug": "...", '
         '"session": "..."}]}\n\n'
         f"FESTSTELLUNGEN:\n{json.dumps(vorschlaege, ensure_ascii=False)[:60000]}")
    return frage(system(), p, "vorschlaege_konsolidieren", SCHEMA_VORSCHLAEGE)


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
        out.append({"sachverhalt": sv[:1].upper() + sv[1:], "einstufung": "Anmerkung", "normbezug": "", "beleg": s})
    return out[:25]
