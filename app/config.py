"""Konfiguration: Voreinstellungen + benutzerspezifische Überschreibungen.

Datenordner (Datenbank, Einstellungen, Sicherungen) liegt standardmäßig unter
~/Library/Application Support/Auditmanager (macOS) bzw. ~/.auditmanager.
Kann mit der Umgebungsvariable AUDITMANAGER_DATA überschrieben werden.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import threading
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
DEFAULT_CONFIG_FILE = ROOT_DIR / "config" / "default_config.json"

_lock = threading.Lock()


def data_dir() -> Path:
    env = os.environ.get("AUDITMANAGER_DATA")
    if env:
        p = Path(env).expanduser()
    elif sys.platform == "darwin":
        p = Path.home() / "Library" / "Application Support" / "Auditmanager"
    else:
        p = Path.home() / ".auditmanager"
    p.mkdir(parents=True, exist_ok=True)
    return p


def user_config_file() -> Path:
    return data_dir() / "config.json"


def load_defaults() -> dict:
    with open(DEFAULT_CONFIG_FILE, encoding="utf-8") as f:
        return json.load(f)


# Schlüssel, die der Benutzer über die Einstellungen ändern darf
EDITABLE_KEYS = {
    "vorlagen_ordner", "vorlagen_unterordner_durchsuchen", "audit_ablage",
    "nachweis_unterordner", "word_app", "sync_intervall_sekunden",
    "pflichtfelder", "listen", "stammdaten_felder", "abgeleitete_felder",
    "dokumentvariablen", "kopfzeile_ergaenzen", "vorausfuellen", "bericht_tabellen", "ergebnis_kapitel", "standard_ausgaben", "nummern_zuordnung", "je_standard_vorlagen", "je_auditor_vorlagen", "auditplan_zuordnung", "normkatalog_ergaenzung", "planung_themen", "planung_pflicht_ueberwachung", "dokument_standardwerte", "ki_prompts", "ki_auswahl", "ki_internet", "ki", "ich", "planung_themen_entfernt", "pruefgrundlagen", "screenshots_uebernehmen", "screenshot_ordner", "auto_na_dokumente", "routendienst", "reiter_reihenfolge", "zf_bausteine", "notiz_vorlagen", "dqs_reisekosten", "dqs_cf33_vorgaben", "finder_tags", "belege_zusatzordner", "veto_lehren",
}


# Frühere Standardtexte von Prompts: wurden sie unverändert mitgespeichert, gilt der neue Standard
VERALTETE_PROMPTS = {"zusammenfassung_audit": ["Schreibe die Zusammenfassung des Audits für den Auditbericht: Gesamteindruck des Managementsystems, hervorzuhebende Aspekte (Stärken, wesentliche Feststellungen inkl. Nichtkonformitäten für die Geschäftsführung), Umsetzung der Normanforderungen in den auditierten Themen. Sachlich, neutral, in der dritten Person, im Präteritum für Auditbeobachtungen. Keine Beratung, keine Namen von Personen (nur Funktionen)."], "belege_auslesen": ["Lies den Beleg (Rechnung, Quittung, Ticket) einer Dienstreise aus: Kategorie (Hotel, Taxi, Bahn, Flug, Mietwagen, Kraftstoff, Parken, ÖPNV, Verpflegung oder Sonstiges), Belegdatum, Nettobetrag, Mehrwertsteuer und Bruttobetrag in Euro sowie eine kurze Beschreibung (Anbieter, Ort). Übernimm nur Beträge, die auf dem Beleg stehen; ist der Nettobetrag nicht ausgewiesen, berechne ihn aus Brutto und ausgewiesenem Steuersatz. Nichts erfinden."]}


# Ben (18.12.2026): keine Normverweise im Text von NC/VP/IS – die bisherigen Standard-Prompts verlangten sie
for _k, _v in {"feststellung_Positive Feststellung": "Formuliere eine positive Feststellung: konkret, sachlich, was gut umgesetzt ist und woran es erkennbar war.",
               "feststellung_Anmerkung": "Formuliere eine Anmerkung: kurz und sachlich."}.items():
    VERALTETE_PROMPTS.setdefault(_k, []).append(_v)
for _k, _v in {'feststellung_NC A (major)': 'Formuliere eine Hauptabweichung (NC A, major) auditfest: 1) Anforderung (Norm + Kapitel/Annex), 2) Sachverhalt mit objektivem Nachweis, 3) warum die Anforderung nicht erfüllt ist und warum die Wirksamkeit des Managementsystems grundsätzlich in Frage steht. Keine Lösungsvorschläge.', 'feststellung_NC B (minor)': 'Formuliere eine Nebenabweichung (NC B, minor) auditfest: 1) Anforderung (Norm + Kapitel/Annex), 2) Sachverhalt mit objektivem Nachweis, 3) worin die Abweichung besteht. Einzelfall, Wirksamkeit des Systems insgesamt nicht in Frage gestellt. Keine Lösungsvorschläge.', 'feststellung_Verbesserungspotenzial (VP)': 'Formuliere ein Verbesserungspotenzial: kurz, konstruktiv, ohne Abweichung zu unterstellen, mit Bezug auf Norm/Kapitel, wo sinnvoll. Keine Beratung (keine konkrete Lösung vorgeben).', 'feststellung_Identifizierte Schwachstelle (IS)': 'Formuliere eine identifizierte Schwachstelle: beschreibe das Risiko bzw. die Schwäche sachlich, ohne Abweichung festzustellen, mit Bezug auf Norm/Kapitel, wo sinnvoll.'}.items():
    VERALTETE_PROMPTS.setdefault(_k, []).append(_v)

_ZUSAMMENFUEHREN = {"ki_prompts", "ki_auswahl", "ki_internet", "dokument_standardwerte", "ergebnis_kapitel", "standard_ausgaben", "bericht_tabellen", "vorausfuellen", "abgeleitete_felder"}


def load() -> dict:
    cfg = load_defaults()
    uf = user_config_file()
    if uf.exists():
        try:
            with open(uf, encoding="utf-8") as f:
                user = json.load(f)
            for k, v in user.items():
                if k in EDITABLE_KEYS:
                    if k == "stammdaten_felder" and isinstance(v, list):
                        # neue Felder späterer Versionen ergänzen, eigene Anpassungen behalten
                        # (neue Felder hinter ihrem Vorgänger aus den Voreinstellungen einsortieren)
                        eigene = {f.get("key") for f in v if isinstance(f, dict)}
                        liste = list(v)
                        vorher = None
                        for f in cfg[k]:
                            if f["key"] not in eigene:
                                pos = next((i for i, x in enumerate(liste) if isinstance(x, dict) and x.get("key") == vorher), None)
                                liste.insert(pos + 1 if pos is not None else len(liste), f)
                            vorher = f["key"]
                        # neue Auswahlmöglichkeiten der Voreinstellungen ergänzen (z. B. IT-Sicherheitskatalog, Ben 15.12.2026)
                        std = {f["key"]: f for f in cfg[k]}
                        for i, x in enumerate(liste):
                            d = std.get(x.get("key")) if isinstance(x, dict) else None
                            if d and isinstance(d.get("optionen"), list) and isinstance(x.get("optionen"), list):
                                neu = [o for o in d["optionen"] if o not in x["optionen"]]
                                if neu:
                                    liste[i] = {**x, "optionen": list(x["optionen"]) + neu}
                        cfg[k] = liste
                    elif k == "planung_themen" and isinstance(v, list):
                        # neue Themen späterer Versionen ergänzen (Ablauf nach dem Vorgänger einsortieren)
                        out = list(v)
                        # vom Benutzer gelöschte Voreinstellungen nicht wieder ergänzen
                        namen = {x.get("thema") for x in v if isinstance(x, dict)} | set(user.get("planung_themen_entfernt") or [])
                        for i, x in enumerate(cfg[k]):
                            if x.get("thema") in namen:
                                continue
                            vor = cfg[k][i - 1].get("thema") if i else None
                            pos = next((n + 1 for n, y in enumerate(out) if isinstance(y, dict) and y.get("thema") == vor), len(out))
                            out.insert(pos, x)
                            namen.add(x.get("thema"))
                        cfg[k] = out
                    elif k == "listen" and isinstance(v, dict):
                        cfg[k] = {**cfg[k], **v}
                        e = list(cfg[k].get("einstufung") or [])
                        if e and "Anmerkung" not in e:  # neue Einstufung (Ben, 14.12.2026) in ältere Listen einsortieren
                            pos = next((i + 1 for i, x in enumerate(e) if str(x).lower().startswith("positiv")), len(e))
                            e.insert(pos, "Anmerkung")
                            cfg[k]["einstufung"] = e
                    elif k == "je_standard_vorlagen" and isinstance(v, list):
                        cfg[k] = list(v) + [x for x in cfg[k] if x not in v]  # neue Voreinstellungen ergänzen
                    elif k == "ki_prompts" and isinstance(v, dict):
                        cfg[k] = {**cfg.get(k, {}), **{a: b for a, b in v.items() if str(b or "").strip()
                                                       and str(b).strip() not in VERALTETE_PROMPTS.get(a, ())}}  # leer/alter Standard = Voreinstellung
                    elif k in _ZUSAMMENFUEHREN and isinstance(v, dict) and isinstance(cfg.get(k), dict):
                        cfg[k] = {**cfg[k], **v}  # neue Voreinstellungen (z. B. weitere Standards) bleiben erhalten
                    else:
                        cfg[k] = v
        except (OSError, json.JSONDecodeError):
            pass
    _ohne_hinweis(cfg)
    return cfg


ALTER_HINWEIS_PROMPT = "Formuliere einen Hinweis bzw. eine Anmerkung: kurz und sachlich."


def _ohne_hinweis(cfg: dict) -> None:
    """Ben (16.12.2026): keine Einstufung „Hinweis“ mehr – nur noch „Anmerkung“ (auch in gespeicherten Einstellungen)."""
    listen = cfg.get("listen") or {}
    e = [x for x in listen.get("einstufung") or [] if str(x).strip().lower() != "hinweis"]
    if e and "Anmerkung" not in e:
        pos = next((i + 1 for i, x in enumerate(e) if str(x).lower().startswith("positiv")), len(e))
        e.insert(pos, "Anmerkung")
    if "einstufung" in listen:
        listen["einstufung"] = e
    for k in ("ki_prompts", "ki_auswahl", "ki_internet"):
        d = cfg.get(k)
        if isinstance(d, dict) and "feststellung_Hinweis" in d:
            alt = d.pop("feststellung_Hinweis")
            if k != "ki_prompts":
                d.setdefault("feststellung_Anmerkung", alt)   # KI-Wahl für Hinweise gilt für Anmerkungen
            elif str(alt or "").strip() not in ("", ALTER_HINWEIS_PROMPT) and                     (d.get("feststellung_Anmerkung") in (None, "", "Formuliere eine Anmerkung: kurz und sachlich.")
                            or d.get("feststellung_Anmerkung") == load_defaults().get("ki_prompts", {}).get("feststellung_Anmerkung")):
                d["feststellung_Anmerkung"] = alt   # eigener Hinweis-Prompt wird der Anmerkungs-Prompt
    bt = cfg.get("bericht_tabellen") or {}
    if isinstance(bt.get("Anm"), list):
        bt["Anm"] = [x for x in bt["Anm"] if str(x).strip().lower() != "hinweis"] or ["Anmerkung"]


def save(changes: dict) -> dict:
    with _lock:
        uf = user_config_file()
        current = {}
        if uf.exists():
            try:
                current = json.loads(uf.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                current = {}
        for k, v in changes.items():
            if k in EDITABLE_KEYS:
                current[k] = copy.deepcopy(v)
        tmp = uf.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, uf)
    return load()


def expand(p: str) -> Path:
    return Path(os.path.expandvars(str(p))).expanduser()


def field_defs(cfg: dict | None = None) -> list[dict]:
    """Alle Stammdatenfelder: App-Felder + Dokumentfelder (Schlüssel = Name des Formularfelds)."""
    cfg = cfg or load()
    return list(cfg.get("app_felder", [])) + list(cfg["stammdaten_felder"])


def field_map(cfg: dict | None = None) -> dict[str, dict]:
    return {f["key"]: f for f in field_defs(cfg)}
