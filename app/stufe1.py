"""Stufe-1-Audit im Auditplan Creator (Ben, 20.12.2026).

Ben: „Schau in die ISO 17021, was in einem Stufe 1 gemacht werden muss. Diese Punkte sollten dann im Stufe-1-Audit auch
auditiert werden. Für alles andere schlage sinnvolle Ergänzungen vor. Die Recherche zum Unternehmen im Audittrail soll
automatisch gestartet werden. Nutze das Unternehmensprofil für die ergänzenden Vorschläge.“

- PFLICHT: die Ziele des Stufe-1-Audits nach ISO/IEC 17021-1:2015, Abschnitt 9.3.1.2.2 a)–g), ergänzt um die
  ISMS-spezifischen Vorgaben der ISO/IEC 27006-1 (Dokumentation zum Entwurf des ISMS: Anwendungsbereich, Politik und
  Ziele, Risikobeurteilung und -behandlung, Erklärung zur Anwendbarkeit). Wortlaut sinngemäß, nicht als Normzitat.
  Je Punkt eine Session mit Normbezug; sie werden immer eingeplant.
- Ergänzungen: KI-Einsatzfall „planung_stufe1“ (Seite Prompts) mit Stammdaten, Standorten und dem Unternehmensprofil aus
  der Recherche im Audittrail (atrecherche). Ohne KI: Regeln aus den Stammdaten. Vorschläge werden je Audit gespeichert
  (item stufe1vorschlag); Ben wählt im Creator per Haken aus.
"""
from __future__ import annotations

import re

from . import audits, audittrail, db, eigennotizen, ki, planung, standorte

Z_STUFE1 = "planung_stufe1"
KIND = "stufe1vorschlag"
QUELLE = "ISO/IEC 17021-1:2015, 9.3.1.2.2"

# (Thema, Normbezug, Inhalte) – Reihenfolge = sinnvoller Ablauf im Stufe-1-Audit
PFLICHT = [
    ("Dokumentierte Informationen des ISMS",
     f"{QUELLE} a); ISO/IEC 27006-1; ISO 27001 4.3, 5.2, 6.1.2, 6.1.3, 6.2, 7.5",
     ["Dokumentierte Informationen des Managementsystems sichten",
      "Anwendungsbereich, Informationssicherheitspolitik und -ziele",
      "Methode und Ergebnisse der Risikobeurteilung und Risikobehandlung",
      "Erklärung zur Anwendbarkeit (SoA) mit Begründung der Ausschlüsse"]),
    ("Status und Verständnis der Normanforderungen",
     f"{QUELLE} c); ISO 27001 4.1, 4.2, 6.2, 8.1",
     ["Stand der Umsetzung und Verständnis der Normanforderungen",
      "Wesentliche Leistungen bzw. bedeutende Aspekte, Prozesse, Ziele und Betrieb des Managementsystems"]),
    ("Anwendungsbereich, Standorte, Prozesse und rechtliche Anforderungen",
     f"{QUELLE} d); ISO 27001 4.3, A.5.31",
     ["Angaben zum Anwendungsbereich: Standorte, Prozesse, eingesetzte Einrichtungen und Technik",
      "Umfang der Lenkung, besonders bei mehreren Standorten",
      "Zutreffende gesetzliche, behördliche und vertragliche Anforderungen"]),
    ("Standortgegebenheiten und Bereitschaft für Stufe 2",
     f"{QUELLE} b)",
     ["Standortspezifische Gegebenheiten bewerten (Begehung)",
      "Gespräche mit Mitarbeitenden, um die Bereitschaft für Stufe 2 festzustellen"]),
    ("Internes Audit und Managementbewertung",
     f"{QUELLE} g); ISO 27001 9.2, 9.3",
     ["Sind interne Audits und Managementbewertungen geplant und durchgeführt?",
      "Belegt der Umsetzungsgrad die Bereitschaft für Stufe 2?"]),
    ("Planung von Stufe 2 und Ressourcen abstimmen",
     f"{QUELLE} e), f)",
     ["Zuteilung der Ressourcen für Stufe 2 prüfen und Einzelheiten von Stufe 2 mit der Organisation vereinbaren",
      "Schwerpunkte für Stufe 2 aus dem Verständnis des Managementsystems und des Betriebs am Standort ableiten"]),
]

SCHEMA = ki._obj({"vorschlaege": {"type": "array", "items": ki._obj({
    "thema": ki._S, "begruendung": ki._S, "norm": ki._S})}})

PROMPT_STANDARD = (
    "Schlage für das Stufe-1-Audit dieser Organisation 3 bis 6 ergänzende Prüfthemen vor, die über die Pflichtpunkte nach "
    "ISO/IEC 17021-1 (9.3.1.2.2) und ISO/IEC 27006-1 hinausgehen und genau zu diesem Unternehmen passen: Branche, "
    "Tätigkeit, Größe, Standorte, Konzernstruktur, kritische Dienstleistungen bzw. KRITIS, Outsourcing und Cloud, "
    "regulatorische Pflichten und Anlässe aus der Recherche (z. B. Vorfälle, Übernahmen, neue Dienstleistungen). "
    "Je Thema eine kurze Begründung mit Bezug auf das Unternehmen und der passende Normbezug (ISO 27001 Kapitel bzw. "
    "Anhang-A-Control, ggf. ISO 27019 oder IT-Sicherheitskatalog). Keine Wiederholung der Pflichtpunkte, keine Vermutungen "
    "als Tatsachen.")


def pflicht() -> list[dict]:
    return [{"prozess": t, "norm": n, "inhalt": i, "pflicht": True} for t, n, i in PFLICHT]


def _gespeichert(audit_id: str) -> dict | None:
    l = planung._items(audit_id, KIND)
    return l[0] if l else None


def _recherche(audit_id: str) -> dict | None:
    l = planung._items(audit_id, "atrecherche")
    return l[0] if l else None


def lokal(sd: dict) -> list[dict]:
    """Ergänzungen ohne KI, aus den Stammdaten."""
    out = []
    std = " ".join(str(sd.get(f"Standard{i}") or "") for i in range(1, 5)).lower()
    text = " ".join(str(sd.get(k) or "") for k in ("Geltungsbereich", "Geltungsbereich1", "Besonderheiten", "Organisation")).lower()
    st = standorte.fuer_dokumente(sd)
    if len(st) > 1:
        out.append({"thema": "Lenkung der weiteren Standorte (Multi-Site)", "norm": "ISO 27001 4.3, 5.3; IAF MD 1",
                    "begruendung": f"{len(st)} Standorte im Anwendungsbereich: zentrale Lenkung, Stichprobe und Einbindung der Standorte."})
    if re.search(r"itsikat|sicherheitskatalog|27019|enwg", std + " " + text):
        out.append({"thema": "Netzstrukturplan und Schutzbedarf der Anlagen (IT-Sicherheitskatalog)",
                    "norm": "IT-Sicherheitskatalog § 11 EnWG; ISO 27019",
                    "begruendung": "Energieversorger: Netzstrukturplan, Zonen und Abgrenzung des Geltungsbereichs nach IT-Sicherheitskatalog."})
    if re.search(r"kritis|bsig|8a", std + " " + text):
        out.append({"thema": "Kritische Dienstleistungen und Anlagen nach BSI-KritisV", "norm": "§ 8a BSIG",
                    "begruendung": "KRITIS-Betreiber: kritische Dienstleistung, Anlagen und Schwellenwerte im Geltungsbereich."})
    if re.search(r"cloud|rechenzentrum|hosting|saas|dienstleist|outsourc", text):
        out.append({"thema": "Ausgelagerte Prozesse und Cloud-Dienste", "norm": "ISO 27001 8.1, A.5.19–A.5.23",
                    "begruendung": "Laut Geltungsbereich werden Dienste ausgelagert bzw. als Cloud betrieben: Abgrenzung und Steuerung."})
    if str(sd.get("Konzern") or "").strip() not in ("", "---", "-") or re.search(r"konzern|gruppe|holding|tochter", text):
        out.append({"thema": "Schnittstellen zum Konzern und gemeinsam genutzte Dienste", "norm": "ISO 27001 4.3, 5.3",
                    "begruendung": "Konzernzugehörigkeit: zentral erbrachte Leistungen, Richtlinien und Verantwortlichkeiten."})
    return out


def ansicht(audit_id: str) -> dict:
    g = _gespeichert(audit_id)
    r = _recherche(audit_id)
    return {"pflicht": pflicht(), "quelle": QUELLE,
            "vorschlaege": (g or {}).get("vorschlaege") or [], "vorschlaege_am": (g or {}).get("am") or "",
            "vorschlaege_modus": (g or {}).get("modus") or "", "mit_profil": bool((g or {}).get("mit_profil")),
            "recherche": {"vorhanden": bool(r), "am": (r or {}).get("am") or "", "profil": (r or {}).get("profil") or ""},
            "ki": {"recherche": ki.status(audittrail.Z_RECHERCHE).get("bereit", False),
                   "stufe1": ki.status(Z_STUFE1).get("bereit", False)}}


def vorschlagen(audit_id: str) -> dict:
    """Ergänzende Stufe-1-Themen aus Stammdaten und Unternehmensprofil (KI, sonst Regeln) und speichern."""
    sd = audits.get_audit(audit_id)["stammdaten"]
    st = ki.status(Z_STUFE1)
    profil = audittrail._recherche_text(audit_id)
    vs, modus = [], "regeln"
    if st.get("bereit"):
        orte = "; ".join(f"{s.get('name')} ({' '.join(filter(None, [s.get('plz'), s.get('ort')]))})"
                         for s in standorte.fuer_dokumente(sd))
        p = ("STAMMDATEN DES AUDITS\n" + audittrail._kontext(sd) + (f"\nStandorte: {orte}" if orte else "")
             + "\n\nUNTERNEHMENSPROFIL UND ANLÄSSE AUS DER RECHERCHE\n" + (profil or "(keine Recherche vorhanden)")
             + "\n\nPFLICHTPUNKTE DES STUFE-1-AUDITS (schon eingeplant, nicht wiederholen):\n"
             + "\n".join(f"- {t}" for t, _, _ in PFLICHT)
             + "\n\nAufgabe: " + (ki.prompt(Z_STUFE1) or PROMPT_STANDARD)
             + '\nJSON-Format: {"vorschlaege": [{"thema": "...", "begruendung": "...", "norm": "..."}]}')
        try:
            r = ki.frage(ki.system(), p, Z_STUFE1, SCHEMA) or {}
            vs = [{k: str(x.get(k) or "").strip() for k in ("thema", "begruendung", "norm")}
                  for x in r.get("vorschlaege") or [] if isinstance(x, dict) and str(x.get("thema") or "").strip()]
            modus = st.get("anbieter") or "ki"
        except ki.KiFehler as e:
            vs = lokal(sd)
            modus = f"regeln (KI-Fehler: {e})"
    else:
        vs = lokal(sd)
    pf = {t.lower() for t, _, _ in PFLICHT}
    gesehen, out = set(), []
    for v in vs:
        k = v["thema"].lower()
        if k in pf or k in gesehen:
            continue
        gesehen.add(k)
        out.append(v)
    daten = {"vorschlaege": out[:8], "am": db.now(), "modus": modus, "mit_profil": bool(profil)}
    g = _gespeichert(audit_id)
    if g:
        eigennotizen._speichern(audit_id, g["_id"], daten)
    else:
        eigennotizen._neu(audit_id, KIND, daten)
    return ansicht(audit_id)


def sessions(themen: list) -> list[dict]:
    """Sessions für Stufe 1: Pflichtpunkte (immer) + gewählte Ergänzungen [{thema|prozess, norm}]."""
    out = [{"prozess": p["prozess"], "norm": p["norm"]} for p in pflicht()]
    namen = {x["prozess"].lower() for x in out}
    for t in themen or []:
        if not isinstance(t, dict):
            continue
        name = str(t.get("prozess") or t.get("thema") or "").strip()
        if name and name.lower() not in namen:
            namen.add(name.lower())
            out.append({"prozess": name, "norm": str(t.get("norm") or "").strip()})
    return out
