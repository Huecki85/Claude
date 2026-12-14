"""Passendes Material je Textbaustein der Auditzusammenfassung heraussuchen (Ben, 14.12.2026).

Bisher bekam die KI alle Notizen und die Transkripte als einen Block, der nach 30.000 bzw. 60.000 Zeichen abgeschnitten
wurde; zu den meisten Normkapiteln kam dadurch nichts an und es blieb beim Standardtext. Jetzt werden Notizen,
Transkript-Auswertungen, Feststellungen und die vollständigen Transkripte in Stücke zerlegt und je Baustein die
Stücke mit den meisten passenden Begriffen (gewichtet nach Seltenheit) mitgegeben.
"""
from __future__ import annotations

import math
import re

# Suchbegriffe je Baustein (zusätzlich zu Überschrift und Vorgabetext); eigene Stichwortlisten
BEGRIFFE = {
    "begr_8h": "Auditzeit Auditdauer Verlängerung Zeitbedarf Stunden Pausen Auditplan",
    "begr_itsikat": "IT-Sicherheitskatalog EnWG 27019 Netzbetreiber Energieanlagen Katalog",
    "bem_ablauf": "Ablauf Auditablauf remote Fernaudit Teams Videokonferenz Begehung vor-Ort Eröffnungsgespräch Abschlussgespräch",
    "bem_multisite": "Standort Standorte Niederlassung Stichprobe Standortauswahl",
    "bem_vorkommnisse": "Vorkommnis Vorkommnisse Unterbrechung Störung Zusammenarbeit Ansprechpartner Verschiebung",
    "bem_gesamt": "Gesamteindruck Fazit Stärken Stärke Verbesserungspotenzial Verbesserungspotenziale Reifegrad",
    "klima_1": "Klima Klimawandel klimabezogen Kontextanalyse",
    "klima_2": "Klima Klimarisiken Hitze Unwetter Starkregen Sturm Hochwasser Extremwetter Risikobewertung",
    "klima_3": "Klima Nachhaltigkeit ESG CO2 Emissionen Ressourcenschonung",
    "klima_4": "Klima Klimaschutz Klimastrategie Nachhaltigkeitsbericht Nachhaltigkeitsstrategie",
    "schicht": "Schichtwechsel Schicht Schichtübergabe Schichtbuch Leitwarte Bereitschaft Rufbereitschaft",
    "k4.1": "Kontext Kontextanalyse Umfeldanalyse SWOT PESTEL Einflussfaktoren",
    "k4.2": "interessierte Parteien Stakeholder Anforderungen gesetzlich Gesetze Vertrag Verträge Kunden Behörden BNetzA KRITIS BSI",
    "k4.3": "Anwendungsbereich Geltungsbereich Scope Schnittstellen Abgrenzung",
    "k4.4": "Prozesslandkarte Prozessmodell Managementsystem ISMS-Handbuch Handbuch",
    "k5.1": "Führung Geschäftsführung Geschäftsleitung Vorstand Verpflichtung Commitment",
    "k5.2": "Leitlinie Politik Policy Informationssicherheitsleitlinie Sicherheitsleitlinie veröffentlicht",
    "k5.3": "Rollen Verantwortlichkeiten Befugnisse ISB Informationssicherheitsbeauftragter CISO Organigramm Matrixorganisation Berichtslinien",
    "k6.1.1": "Chancen Risikomanagement Chancenmanagement Risikomanagementprozess",
    "k6.1.2": "Risikobeurteilung Risikoanalyse Risikomethode Methodik Bedrohung Bedrohungen Schwachstelle Eintrittswahrscheinlichkeit "
              "Schadenshöhe Risikoeigner Risikoakzeptanz Kriterien Risikotool",
    "k6.1.3": "Risikobehandlung SoA Anwendbarkeit Erklärung Controls Anhang Annex Restrisiko Behandlungsplan",
    "k6.2": "Ziele Informationssicherheitsziele Zielerreichung Zielvorgaben messbar",
    "k6.3": "Änderungen Change Changemanagement Änderungsmanagement Reorganisation Umstrukturierung Veränderungsprozess",
    "k7.1": "Ressourcen Personalausstattung Personal Budget Kapazität Stellen",
    "k7.2": "Kompetenz Kompetenzen Schulung Schulungen Awareness Sensibilisierung Qualifikation Phishing Unterweisung Bewusstsein E-Learning",
    "k7.4": "Kommunikation Intranet Kommunikationsmatrix Kommunikationsplan Meldewege Newsletter",
    "k7.5": "Dokumentation dokumentierte Information Lenkung Versionierung Versionsstände Freigabe SharePoint Dokumentenlenkung Vorgabedokumente",
    "k8.1": "ausgelagerte Dienstleister Lieferanten Outsourcing Betriebsführung Lieferantenbewertung Lieferantenmanagement",
    "k8.2": "Risikobeurteilung Risikoreview Risikoregister Risikoanalyse Risikoinventur",
    "k8.3": "Risikobehandlung Maßnahmenplan Maßnahmenumsetzung Maßnahmenverfolgung Maßnahmenliste",
    "k9.1": "Überwachung Messung Kennzahlen Kennzahl Monitoring KPI Wirksamkeitsprüfung Messgrößen",
    "k9.2": "internes interne Audits Auditprogramm Auditplanung Auditberichte",
    "k9.3": "Managementbewertung Management-Review Managementreview Managementbericht",
    "k10.1": "Verbesserung kontinuierliche KVP Verbesserungsvorschläge Lessons-Learned Verbesserungsmanagement",
    "k10.2": "Nichtkonformität Nichtkonformitäten Abweichung Abweichungen Korrekturmaßnahme Korrekturmaßnahmen Ursachenanalyse "
             "Sicherheitsvorfall Sicherheitsvorfälle Incident Vorfallmanagement",
}

_STOP = {"diese", "dieser", "dieses", "werden", "wurde", "wurden", "sowie", "durch", "einer", "eines", "einem", "einen",
         "nicht", "keine", "auch", "dabei", "darüber", "hinaus", "insbesondere", "entsprechend", "angemessen", "beziehungsweise",
         "welche", "welcher", "sodass", "zudem", "bereits", "jeweils", "hierbei", "darauf", "dafür", "deren", "dessen",
         "sind", "haben", "hatte", "wird", "kann", "können", "soll", "sollen", "muss", "müssen", "unternehmen",
         "organisation", "informationssicherheit", "regelmäßig", "relevanten", "relevante", "festgelegt", "vorhanden"}

STUECK = 1400          # Zeichen je Transkript-Stück
JE_BAUSTEIN = 6000     # Zeichen Material je Baustein


def _woerter(text: str) -> list:
    return [w for w in re.findall(r"[a-zäöüß0-9][a-zäöüß0-9-]{3,}", str(text or "").lower()) if w not in _STOP]


def _stamm(w: str) -> str:
    """Suchstamm: Endung abschneiden (Schulungen → schulung), mindestens 6 Zeichen bzw. das ganze kurze Wort."""
    return w if len(w) <= 6 else w[:max(6, len(w) - 2)]


def _staemme(text: str) -> set:
    return {_stamm(w) for w in _woerter(text)}


def _praefixe(text: str) -> set:
    """Alle Anfänge (ab 4 Zeichen) aller Wörter – ein Suchstamm passt, wenn ein Wort mit ihm beginnt."""
    out = set()
    for w in _woerter(text):
        out.update(w[:i] for i in range(4, len(w) + 1))
        for teil in w.split("-"):
            out.update(teil[:i] for i in range(4, len(teil) + 1))
    return out


def _kapitel(p: dict) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)+", str(p.get("ueberschrift") or ""))


def _zerlegen(text: str, laenge: int = STUECK) -> list[str]:
    """Text an Absatz- bzw. Zeilengrenzen in Stücke von etwa `laenge` Zeichen teilen."""
    out, akt = [], ""
    for z in re.split(r"\n+", str(text or "")):
        z = z.strip()
        if not z:
            continue
        while len(z) > laenge * 1.5:          # sehr lange Zeilen (Transkript ohne Umbrüche) an Satzgrenzen teilen
            cut = z.rfind(". ", 0, laenge)
            cut = cut + 1 if cut > laenge // 3 else laenge
            if akt:
                out.append(akt)
                akt = ""
            out.append(z[:cut].strip())
            z = z[cut:].strip()
        if akt and len(akt) + len(z) > laenge:
            out.append(akt)
            akt = ""
        akt = (akt + "\n" + z).strip()
    if akt:
        out.append(akt)
    return out


def stuecke(audit_id: str, a: dict) -> list[dict]:
    """Alles Material des Audits als Stücke: {art, kopf, text}. art: notiz | auswertung | feststellung | transkript."""
    from . import bericht, eigennotizen
    try:
        ses = {s["id"]: s for s in eigennotizen.sessions(audit_id, a["stammdaten"])}
    except Exception:
        ses = {}
    out = []
    for n in bericht._items(audit_id, "eigennotiz"):
        s = ses.get(n.get("session")) or {}
        kopf = str(s.get("thema") or s.get("label") or "").strip()
        for t in _zerlegen(n.get("notiz") or "", 1200):
            out.append({"art": "notiz", "kopf": kopf, "text": t})
        for t in n.get("aus_transkripten") or []:
            if isinstance(t, dict) and str(t.get("text") or "").strip() and not t.get("in_notiz"):
                for x in _zerlegen(t["text"], 1200):
                    out.append({"art": "auswertung", "kopf": kopf, "text": x})
    for f in bericht._items(audit_id, "feststellung"):
        txt = f"[{f.get('einstufung', '')}] {f.get('kriterium', '')} {f.get('bereich', '')}: {f.get('sachverhalt') or f.get('rohtext') or ''}".strip()
        out.append({"art": "feststellung", "kopf": str(f.get("kriterium") or ""), "text": txt})
    for d in bericht._items(audit_id, "eigendatei"):
        if d.get("art") == "transkript" and str(d.get("text") or "").strip():
            from . import ki
            for x in _zerlegen(ki.ohne_transkript(d["text"])):
                out.append({"art": "transkript", "kopf": str(d.get("name") or ""), "text": x})
    for x in out:
        x["staemme"] = _praefixe(x["kopf"] + " " + x["text"])
    return out


GEWICHT = {"feststellung": 1.6, "notiz": 1.4, "auswertung": 1.3, "transkript": 1.0}


def auswahl(pkt: list[dict], st: list[dict]) -> dict:
    """Je Baustein (nr) die passendsten Stücke: {nr: [stück, ...]} (höchstens JE_BAUSTEIN Zeichen)."""
    n = len(st) or 1
    df: dict = {}

    def haeufigkeit(w: str) -> int:
        if w not in df:
            df[w] = sum(1 for x in st if w in x["staemme"])
        return df[w]

    out = {}
    for p in pkt:
        kap = _kapitel(p)
        kap0 = (kap or [""])[0]
        begriffe = BEGRIFFE.get(p.get("id") or "") or BEGRIFFE.get("k" + kap0, "")
        # eigene Stichworte; nur ohne solche (selbst angelegte Bausteine) die Wörter aus Überschrift und Vorgabetext
        terme = _staemme(begriffe) if begriffe else _staemme((p.get("ueberschrift") or "") + " " + (p.get("vorgabe") or ""))
        wertung = []
        for i, x in enumerate(st):
            s = 0.0
            for w in terme:
                if w in x["staemme"]:
                    s += math.log(1 + n / haeufigkeit(w))
            for k in kap:   # Kapitelnummer im Text oder im Sessionthema
                if re.search(rf"(?<![\d.]){re.escape(k)}(?![\d])", x["kopf"] + " " + x["text"]):
                    s += 4
            if s > 0:
                wertung.append((s * GEWICHT.get(x["art"], 1.0), i))
        wertung.sort(reverse=True)
        if not wertung:
            out[p["nr"]] = []
            continue
        schwelle = max(1.0, wertung[0][0] * 0.35)
        gew, summe = [], 0
        for s, i in wertung:
            if s < schwelle or summe + len(st[i]["text"]) > JE_BAUSTEIN:
                continue
            gew.append({**st[i], "wert": round(s, 2)})
            summe += len(st[i]["text"])
        out[p["nr"]] = gew
    return out


def als_text(gew: list[dict]) -> str:
    namen = {"notiz": "Notiz", "auswertung": "Auswertung", "feststellung": "Feststellung", "transkript": "Gesprächsausschnitt"}
    return "\n".join(f"- ({namen.get(x['art'], x['art'])}{' · ' + x['kopf'] if x['kopf'] and x['art'] != 'transkript' else ''}) "
                     + re.sub(r"\s+", " ", x["text"]).strip() for x in gew)


def grundlage(audit_id: str, a: dict) -> str:
    """Kurzer allgemeiner Teil für jede Anfrage: Stammdaten und auditierte Themen."""
    from . import planung
    sd = a["stammdaten"]
    felder = ["Organisation", "Konzern", "Ort", "Mitarbeiter", "Schichtbetrieb", "Besonderheiten"]
    for i in range(1, 5):
        if str(sd.get(f"Standard{i}") or "").strip() not in ("", "---"):
            felder += [f"Standard{i}", f"Auditart{i}", f"Geltungsbereich{i}"]
    zeilen = [f"{k}: {sd.get(k)}" for k in felder if str(sd.get(k) or "").strip() not in ("", "---")]
    themen = []
    try:
        for t in planung.tage(audit_id):
            themen += [str(z.get("prozess") or "").strip() for z in t.get("zeilen") or [] if str(z.get("prozess") or "").strip()]
    except Exception:
        pass
    if themen:
        zeilen.append("Auditierte Themen: " + ", ".join(dict.fromkeys(themen)))
    return "\n".join(zeilen)
