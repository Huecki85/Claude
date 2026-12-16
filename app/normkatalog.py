"""Vorschläge für Bereich und Normbezug einer Feststellung – rein lokal, ohne KI-Dienst.

Aus dem Text der Feststellung (Sachverhalt, Nachweis, Bereich) werden Stichworte gesucht und den Kapiteln bzw.
Anhang-A-Maßnahmen der im Audit eingetragenen Standards zugeordnet. Ergebnis je Standard: bestes Kapitel und
Alternativen, z. B. „ISO 9001 8.4.1; ISO 27001 A.5.19“. Es bleibt ein Vorschlag, der übernommen oder geändert wird.

Eigene Stichworte: config → normkatalog_ergaenzung {"ISO 9001": {"8.5.1": ["stichwort", …]}, "Bereiche": {…}}.
"""
from __future__ import annotations

import re

from . import config

# ------------------------------------------------------------------ Kapitel der Harmonized Structure (HS)
# Code: (Titel, Stichworte). Stichworte sind Wortanfänge (klein, ae/oe/ue/ss werden angeglichen).
HS = {
    "4.1": ("Verstehen der Organisation und ihres Kontextes", ["kontext", "interne und externe themen", "swot", "externe themen", "interne themen"]),
    "4.2": ("Erfordernisse und Erwartungen interessierter Parteien", ["interessierte partei", "interessierten partei", "stakeholder", "anspruchsgruppe"]),
    "4.3": ("Festlegen des Anwendungsbereichs", ["anwendungsbereich", "geltungsbereich", "ausschluss", "nicht anwendbar", "scope"]),
    "4.4": ("Managementsystem und seine Prozesse", ["prozesslandkarte", "prozessbeschreibung", "wechselwirkung", "prozessuebersicht", "prozessverantwortlich", "prozesskennzahl", "prozessmodell"]),
    "5.1": ("Führung und Verpflichtung", ["oberste leitung", "geschaeftsfuehrung", "geschaeftsleitung", "verpflichtung der leitung", "fuehrung"]),
    "5.2": ("Politik", ["politik", "leitbild", "leitlinie", "policy"]),
    "5.3": ("Rollen, Verantwortlichkeiten und Befugnisse", ["verantwortlichkeit", "befugnis", "organigramm", "stellenbeschreibung", "rollen", "beauftragte", "zustaendigkeit", "vertretung"]),
    "6.1": ("Maßnahmen zum Umgang mit Risiken und Chancen", ["risiko", "risiken", "chance", "risikobewertung", "risikobeurteilung", "risikoanalyse", "risikobehandlung"]),
    "6.2": ("Ziele und Planung zu deren Erreichung", ["ziel", "zielvorgabe", "zielerreichung", "zielplanung", "kennzahlenziel"]),
    "6.3": ("Planung von Änderungen", ["geplante aenderung", "aenderungsplanung", "planung von aenderung", "umstrukturierung"]),
    "7.1": ("Ressourcen", ["ressource", "infrastruktur", "arbeitsumgebung", "personalbedarf", "ausstattung"]),
    "7.2": ("Kompetenz", ["kompetenz", "schulung", "qualifikation", "unterweisung", "weiterbildung", "schulungsnachweis", "qualifikationsmatrix", "einarbeitung", "fortbildung", "zertifikat des mitarbeit"]),
    "7.3": ("Bewusstsein", ["bewusstsein", "sensibilisierung", "awareness"]),
    "7.4": ("Kommunikation", ["kommunikation", "kommuniziert", "informationsfluss", "aushang", "besprechung"]),
    "7.5": ("Dokumentierte Information", ["dokumentiert", "dokumentenlenkung", "lenkung", "versionsstand", "revisionsstand", "aufzeichnung", "archiv", "formblatt", "formular", "vorgabedokument", "freigabevermerk", "aufbewahrung", "handbuch", "verfahrensanweisung", "arbeitsanweisung", "nicht freigegeben", "veraltet", "ungelenkt", "dokumentation"]),
    "8.1": ("Betriebliche Planung und Steuerung", ["betriebliche planung", "betriebliche steuerung", "ausgegliedert", "outsourc", "fremdvergabe"]),
    "9.1": ("Überwachung, Messung, Analyse und Bewertung", ["ueberwachung", "messung", "auswertung", "kennzahl", "kpi", "analyse", "monitoring", "bewertung der leistung"]),
    "9.2": ("Internes Audit", ["internes audit", "interne audit", "interner audits", "interner audit", "auditprogramm", "auditplanung intern", "auditbericht intern", "interne auditor"]),
    "9.3": ("Managementbewertung", ["managementbewertung", "management review", "managementreview", "review der leitung"]),
    "10.NC": ("Nichtkonformität und Korrekturmaßnahmen", ["korrekturmassnahme", "ursachenanalyse", "ursache", "wirksamkeit", "nichtkonformitaet", "fehlerbehebung", "abweichung", "8d", "wiederholung"]),
    "10.KVP": ("Fortlaufende Verbesserung", ["verbesserung", "kvp", "verbesserungsvorschlag", "optimierung"]),
}

# Standard-spezifische Kapitel (ergänzen HS)
SPEZIFISCH = {
    "ISO 9001": {
        "7.1.5": ("Ressourcen zur Überwachung und Messung", ["pruefmittel", "messmittel", "kalibrier", "eich", "messgeraet", "pruefmittelueberwachung", "rueckfuehrbar"]),
        "7.1.6": ("Wissen der Organisation", ["wissen der organisation", "wissensmanagement", "know-how", "erfahrungswissen"]),
        "8.2": ("Anforderungen an Produkte und Dienstleistungen", ["kundenanforderung", "auftragspruefung", "vertragspruefung", "angebot", "anfrage", "auftragsbestaetigung", "kundenkommunikation"]),
        "8.3": ("Entwicklung von Produkten und Dienstleistungen", ["entwicklung", "konstruktion", "design", "entwicklungsplanung", "verifizierung", "validierung", "lastenheft", "pflichtenheft"]),
        "8.4": ("Steuerung extern bereitgestellter Prozesse, Produkte und Dienstleistungen", ["lieferant", "einkauf", "beschaffung", "bestellung", "lieferantenbewertung", "zulieferer", "dienstleister", "wareneingang", "eingangspruefung", "unterauftrag"]),
        "8.5.1": ("Steuerung der Produktion und der Dienstleistungserbringung", ["produktion", "fertigung", "montage", "arbeitsplan", "fertigungsauftrag", "dienstleistungserbringung", "pruefplan", "werkerselbstpruefung"]),
        "8.5.2": ("Kennzeichnung und Rückverfolgbarkeit", ["kennzeichnung", "rueckverfolgbar", "chargen", "etikett", "beschriftung", "seriennummer"]),
        "8.5.3": ("Eigentum der Kunden oder externer Anbieter", ["kundeneigentum", "beigestellt", "eigentum des kunden"]),
        "8.5.4": ("Erhaltung", ["lagerung", "verpackung", "konservierung", "haltbarkeit", "mindesthaltbar", "lagerbedingung"]),
        "8.5.5": ("Tätigkeiten nach der Lieferung", ["nach der lieferung", "gewaehrleistung", "kundendienst", "service nach"]),
        "8.5.6": ("Überwachung von Änderungen", ["produktionsaenderung", "prozessaenderung", "aenderungsmanagement"]),
        "8.6": ("Freigabe von Produkten und Dienstleistungen", ["freigabe", "endpruefung", "warenausgang", "pruefbericht", "abnahme"]),
        "8.7": ("Steuerung nichtkonformer Ergebnisse", ["nichtkonforme ergebnisse", "fehlerhafte teile", "sperrlager", "sperrung", "ausschuss", "nacharbeit", "sonderfreigabe", "fehlteil"]),
        "9.1.2": ("Kundenzufriedenheit", ["kundenzufriedenheit", "kundenbefragung", "kundenfeedback", "reklamationsquote"]),
        "10.2": ("Nichtkonformität und Korrekturmaßnahmen", ["reklamation", "beschwerde"]),
    },
    "ISO 14001": {
        "6.1.2": ("Umweltaspekte", ["umweltaspekt", "umweltauswirkung", "bedeutende aspekte", "lebenswegbetrachtung", "lebenszyklus"]),
        "6.1.3": ("Bindende Verpflichtungen", ["rechtskataster", "bindende verpflichtung", "rechtliche anforderung", "genehmigung", "auflage", "gesetz", "verordnung"]),
        "8.1": ("Betriebliche Planung und Steuerung", ["abfall", "gefahrstoff", "emission", "abwasser", "entsorgung", "lagerung von gefahrstoff"]),
        "8.2": ("Notfallvorsorge und Gefahrenabwehr", ["notfall", "brandschutz", "alarmplan", "havarie", "leckage", "notfallübung", "notfalluebung"]),
        "9.1.2": ("Bewertung der Einhaltung von Verpflichtungen", ["bewertung der einhaltung", "compliance-bewertung", "rechtskonformitaet"]),
    },
    "ISO 45001": {
        "5.4": ("Konsultation und Beteiligung der Beschäftigten", ["konsultation", "beteiligung der beschaeftigten", "arbeitsschutzausschuss", "asa", "betriebsrat", "sicherheitsbeauftragte"]),
        "6.1.2": ("Gefährdungsermittlung und Bewertung von Risiken", ["gefaehrdungsbeurteilung", "gefaehrdung", "gefaehrdungsermittlung", "psychische belastung"]),
        "6.1.3": ("Bestimmung rechtlicher und anderer Anforderungen", ["rechtskataster", "rechtliche anforderung", "arbschg", "dguv", "betrsichv", "gefstoffv", "arbstaettv"]),
        "8.1": ("Betriebliche Planung und Steuerung", ["psa", "schutzausruestung", "betriebsanweisung", "pruefung elektrischer", "leiter", "maschinensicherheit", "fremdfirm", "arbeitsmedizin", "vorsorge"]),
        "8.2": ("Notfallvorsorge und Gefahrenabwehr", ["notfall", "erste hilfe", "ersthelfer", "brandschutz", "evakuierung", "fluchtweg", "rettungsweg", "feuerloescher", "raeumungsuebung"]),
        "10.2": ("Vorfälle, Nichtkonformitäten und Korrekturmaßnahmen", ["unfall", "beinahe", "vorfall", "unfallanalyse", "verbandbuch"]),
    },
    "ISO 50001": {
        "6.3": ("Energetische Bewertung", ["energetische bewertung", "wesentlicher energieeinsatz", "set", "energieverbrauch", "energieeinsatz", "verbraucher"]),
        "6.4": ("Energieleistungskennzahlen", ["enpi", "energieleistungskennzahl", "kennzahl energie"]),
        "6.5": ("Energetische Ausgangsbasis", ["ausgangsbasis", "baseline", "enb", "bereinigung", "relevante variable"]),
        "6.6": ("Planung der Erfassung von Energiedaten", ["messkonzept", "energiedaten", "zaehler", "messplan", "datenerfassung"]),
        "8.2": ("Auslegung", ["auslegung", "planung neuer anlagen", "modernisierung"]),
        "8.3": ("Beschaffung", ["beschaffung", "einkauf", "energieeffizienz bei beschaffung", "lieferant"]),
    },
    "ISO 27001": {
        "6.1.2": ("Informationssicherheitsrisikobeurteilung", ["risikobeurteilung", "risikoanalyse", "risikoidentifikation", "risikoeigentuemer", "risikokriterien"]),
        "6.1.3": ("Informationssicherheitsrisikobehandlung", ["risikobehandlung", "erklaerung zur anwendbarkeit", "soa", "statement of applicability", "behandlungsplan", "restrisiko"]),
        "8.2": ("Informationssicherheitsrisikobeurteilung (Durchführung)", ["regelmaessige risikobeurteilung", "risikobeurteilung durchgefuehrt", "risikobeurteilung aktualisiert"]),
        "8.3": ("Informationssicherheitsrisikobehandlung (Umsetzung)", ["umsetzung des behandlungsplan", "risikobehandlungsplan umgesetzt"]),
    },
}

# Anhang A der ISO/IEC 27001:2022 (auch für 27017, 27018, 27019 und IT-Sicherheitskatalog)
ANHANG_A = {
    "A.5.1": ("Informationssicherheitspolitik und -richtlinien", ["informationssicherheitsleitlinie", "is-leitlinie", "sicherheitsrichtlinie", "richtlinie", "themenspezifische richtlinie"]),
    "A.5.2": ("Informationssicherheitsrollen und -verantwortlichkeiten", ["isb", "informationssicherheitsbeauftragt", "ciso", "sicherheitsrolle"]),
    "A.5.3": ("Aufgabentrennung", ["aufgabentrennung", "funktionstrennung", "vier-augen", "vieraugen"]),
    "A.5.4": ("Verantwortlichkeiten der Leitung", ["leitung fordert", "verantwortung der leitung"]),
    "A.5.5": ("Kontakt mit Behörden", ["behoerde", "bsi", "bundesnetzagentur", "meldestelle", "polizei"]),
    "A.5.6": ("Kontakt mit speziellen Interessengruppen", ["interessengruppe", "fachverband", "cert", "arbeitskreis"]),
    "A.5.7": ("Informationen über die Bedrohungslage", ["threat intelligence", "bedrohungslage", "bedrohungsinformation", "warnmeldung"]),
    "A.5.8": ("Informationssicherheit im Projektmanagement", ["projektmanagement", "projekt"]),
    "A.5.9": ("Inventar der Informationen und anderen damit verbundenen Werten", ["inventar", "asset", "assetliste", "werteverzeichnis", "assetmanagement", "cmdb", "bestandsverzeichnis", "eigentuemer der werte"]),
    "A.5.10": ("Zulässiger Gebrauch von Informationen und anderen Werten", ["zulaessiger gebrauch", "nutzungsrichtlinie", "acceptable use", "privatnutzung"]),
    "A.5.11": ("Rückgabe von Werten", ["rueckgabe", "austrittsprozess", "laptop zurueck"]),
    "A.5.12": ("Klassifizierung von Information", ["klassifizierung", "klassifikation", "schutzbedarf", "vertraulichkeitsstufe"]),
    "A.5.13": ("Kennzeichnung von Information", ["kennzeichnung von information", "kennzeichnung der dokumente", "vertraulich gekennzeichnet", "labeling"]),
    "A.5.14": ("Informationsübermittlung", ["informationsuebertragung", "datenaustausch", "e-mail-verschluesselung", "dateiuebertragung", "versand von daten"]),
    "A.5.15": ("Zugangssteuerung", ["zugangssteuerung", "zugriffskonzept", "berechtigungskonzept", "zugriffssteuerung", "need-to-know"]),
    "A.5.16": ("Identitätsmanagement", ["identitaetsmanagement", "benutzerkonto", "sammelkonto", "gruppenkonto", "account", "benutzerverwaltung"]),
    "A.5.17": ("Authentisierungsinformationen", ["passwort", "kennwort", "passwortrichtlinie", "initialpasswort", "authentisierungsinformation"]),
    "A.5.18": ("Zugangsrechte", ["zugangsrecht", "berechtigung", "rezertifizierung", "berechtigungsueberpruefung", "rechtevergabe", "rechteentzug"]),
    "A.5.19": ("Informationssicherheit in Lieferantenbeziehungen", ["lieferant", "dienstleister", "lieferantenbeziehung", "lieferantenbewertung"]),
    "A.5.20": ("Behandlung der Informationssicherheit in Lieferantenvereinbarungen", ["lieferantenvereinbarung", "vertrag mit dienstleister", "avv", "auftragsverarbeitung", "sla"]),
    "A.5.21": ("Umgang mit der Informationssicherheit in der IKT-Lieferkette", ["lieferkette", "supply chain", "ikt-lieferkette"]),
    "A.5.22": ("Überwachung, Überprüfung und Änderungsmanagement von Lieferantendienstleistungen", ["lieferantenueberwachung", "dienstleisteraudit", "lieferantenaudit", "ueberpruefung der dienstleister"]),
    "A.5.23": ("Informationssicherheit für die Nutzung von Cloud-Diensten", ["cloud", "saas", "microsoft 365", "m365", "azure", "aws", "cloud-dienst"]),
    "A.5.24": ("Planung und Vorbereitung der Handhabung von Informationssicherheitsvorfällen", ["vorfallmanagement", "incident-management", "incident management", "notfallteam", "csirt"]),
    "A.5.25": ("Beurteilung und Entscheidung über Informationssicherheitsereignisse", ["ereignisbewertung", "einstufung des vorfalls", "triage"]),
    "A.5.26": ("Reaktion auf Informationssicherheitsvorfälle", ["sicherheitsvorfall", "vorfall", "incident", "reaktion auf"]),
    "A.5.27": ("Erkenntnisse aus Informationssicherheitsvorfällen", ["lessons learned", "erkenntnisse aus vorfaellen", "nachbereitung"]),
    "A.5.28": ("Sammeln von Beweismaterial", ["beweismaterial", "beweissicherung", "forensik"]),
    "A.5.29": ("Informationssicherheit bei Störungen", ["stoerung", "krise", "krisenmanagement"]),
    "A.5.30": ("IKT-Bereitschaft für Business Continuity", ["business continuity", "notfallplan", "wiederanlauf", "notfallhandbuch", "bcm", "wiederherstellungszeit", "rto", "notfalltest"]),
    "A.5.31": ("Juristische, gesetzliche, regulatorische und vertragliche Anforderungen", ["rechtskataster", "gesetzliche anforderung", "vertragliche anforderung", "nis2", "kritis", "energiewirtschaftsgesetz", "enwg", "it-sicherheitsgesetz"]),
    "A.5.32": ("Geistige Eigentumsrechte", ["lizenz", "urheberrecht", "lizenzmanagement", "geistiges eigentum"]),
    "A.5.33": ("Schutz von Aufzeichnungen", ["schutz von aufzeichnung", "aufbewahrungsfrist", "revisionssicher"]),
    "A.5.34": ("Datenschutz und Schutz personenbezogener Daten", ["datenschutz", "personenbezogen", "dsgvo", "pii", "verarbeitungsverzeichnis", "datenschutzbeauftragt"]),
    "A.5.35": ("Unabhängige Überprüfung der Informationssicherheit", ["unabhaengige ueberpruefung", "externe pruefung", "penetrationstest durch extern"]),
    "A.5.36": ("Einhaltung von Richtlinien, Vorschriften und Normen", ["einhaltung der richtlinie", "compliance-pruefung", "richtlinie nicht eingehalten", "nicht beachtet"]),
    "A.5.37": ("Dokumentierte Betriebsabläufe", ["betriebshandbuch", "betriebsablauf", "betriebsdokumentation", "administrationshandbuch", "runbook"]),
    "A.6.1": ("Sicherheitsüberprüfung", ["sicherheitsueberpruefung", "fuehrungszeugnis", "hintergrundpruefung", "screening"]),
    "A.6.2": ("Beschäftigungs- und Vertragsbedingungen", ["arbeitsvertrag", "beschaeftigungsbedingung", "verpflichtungserklaerung"]),
    "A.6.3": ("Informationssicherheitsbewusstsein, -ausbildung und -schulung", ["sensibilisierung", "awareness", "schulung informationssicherheit", "phishing-simulation", "security-schulung"]),
    "A.6.4": ("Maßregelungsprozess", ["massregelung", "disziplinar", "sanktion"]),
    "A.6.5": ("Verantwortlichkeiten bei Beendigung oder Änderung der Beschäftigung", ["austritt", "beendigung", "offboarding", "ausgeschiedene", "wechsel der abteilung"]),
    "A.6.6": ("Vertraulichkeits- oder Geheimhaltungsvereinbarungen", ["vertraulichkeitsvereinbarung", "geheimhaltung", "nda", "verschwiegenheit"]),
    "A.6.7": ("Remote-Arbeit", ["homeoffice", "home-office", "mobiles arbeiten", "telearbeit", "remote-arbeit", "vpn"]),
    "A.6.8": ("Meldung von Informationssicherheitsereignissen", ["meldung von", "meldeweg", "meldeprozess", "melden"]),
    "A.7.1": ("Physische Sicherheitsperimeter", ["perimeter", "zaun", "umzaeunung", "sicherheitszone", "gelaende"]),
    "A.7.2": ("Physischer Zutritt", ["zutritt", "zutrittskontrolle", "besucher", "schluessel", "transponder", "empfang", "schliessanlage"]),
    "A.7.3": ("Sichern von Büros, Räumen und Einrichtungen", ["buero", "raeume", "verschlossen", "abgeschlossen"]),
    "A.7.4": ("Physische Sicherheitsüberwachung", ["videoueberwachung", "einbruchmelde", "alarmanlage", "kamera"]),
    "A.7.5": ("Schutz vor physischen und umweltbedingten Bedrohungen", ["brandschutz", "wasserschaden", "hochwasser", "brandmelde", "loeschanlage", "klimatisierung"]),
    "A.7.6": ("Arbeiten in Sicherheitsbereichen", ["sicherheitsbereich", "rechenzentrum", "serverraum"]),
    "A.7.7": ("Aufgeräumte Arbeitsumgebung und Bildschirmsperren", ["clean desk", "bildschirmsperre", "aufgeraeumt", "unbeaufsichtigt", "clear screen", "nicht gesperrt"]),
    "A.7.8": ("Platzierung und Schutz von Geräten und Betriebsmitteln", ["platzierung", "aufstellung", "drucker"]),
    "A.7.9": ("Sicherheit von Werten außerhalb der Räumlichkeiten", ["ausserhalb der raeumlichkeiten", "unterwegs", "dienstreise", "mobile geraete"]),
    "A.7.10": ("Speichermedien", ["speichermedi", "usb", "usb-stick", "datentraeger", "wechseldatentraeger", "festplatte"]),
    "A.7.11": ("Versorgungseinrichtungen", ["usv", "stromversorgung", "notstrom", "versorgungseinrichtung"]),
    "A.7.12": ("Sicherheit der Verkabelung", ["verkabelung", "kabel"]),
    "A.7.13": ("Instandhaltung von Geräten und Betriebsmitteln", ["wartung", "instandhaltung", "wartungsvertrag"]),
    "A.7.14": ("Sichere Entsorgung oder Wiederverwendung von Geräten und Betriebsmitteln", ["entsorgung", "aktenvernichtung", "datentraegervernichtung", "wiederverwendung", "schredder"]),
    "A.8.1": ("Endpunktgeräte des Benutzers", ["endgeraet", "endpunkt", "smartphone", "notebook", "laptop", "mdm", "mobile device"]),
    "A.8.2": ("Privilegierte Zugangsrechte", ["privilegiert", "administrator", "admin-konto", "adminrechte", "domain-admin", "root"]),
    "A.8.3": ("Informationszugangsbeschränkung", ["zugriffsbeschraenkung", "freigabe von ordnern", "ordnerberechtigung", "jeder hat zugriff", "laufwerk"]),
    "A.8.4": ("Zugriff auf den Quellcode", ["quellcode", "source code", "repository", "git"]),
    "A.8.5": ("Sichere Authentisierung", ["mehrfaktor", "zwei-faktor", "2fa", "mfa", "anmeldeverfahren", "single sign-on"]),
    "A.8.6": ("Kapazitätssteuerung", ["kapazitaet", "speicherplatz", "auslastung"]),
    "A.8.7": ("Schutz gegen Schadsoftware", ["virenschutz", "antivirus", "schadsoftware", "malware", "virenscanner", "edr", "ransomware"]),
    "A.8.8": ("Handhabung von technischen Schwachstellen", ["schwachstelle", "patch", "update", "schwachstellenscan", "veraltete software", "sicherheitsupdate", "end of life", "nicht mehr unterstuetzt"]),
    "A.8.9": ("Konfigurationsmanagement", ["konfiguration", "haertung", "standardkonfiguration", "baseline"]),
    "A.8.10": ("Löschung von Informationen", ["loeschung", "loeschkonzept", "loeschfrist", "loeschen"]),
    "A.8.11": ("Datenmaskierung", ["maskierung", "pseudonymisierung", "anonymisierung", "testdaten"]),
    "A.8.12": ("Verhinderung von Datenlecks", ["datenleck", "data leakage", "dlp", "datenabfluss"]),
    "A.8.13": ("Sicherung von Informationen", ["datensicherung", "backup", "sicherungskonzept", "wiederherstellungstest", "ruecksicherung", "restore"]),
    "A.8.14": ("Redundanz von informationsverarbeitenden Einrichtungen", ["redundanz", "redundant", "hochverfuegbar", "cluster", "ausfallsicher"]),
    "A.8.15": ("Protokollierung", ["protokollierung", "logging", "logdatei", "log-dateien", "protokolldatei", "ereignisprotokoll"]),
    "A.8.16": ("Überwachung von Aktivitäten", ["siem", "ueberwachung von aktivitaeten", "anomalie", "monitoring des netz", "ids", "intrusion"]),
    "A.8.17": ("Uhrensynchronisation", ["uhrzeit", "zeitsynchron", "ntp", "zeitquelle"]),
    "A.8.18": ("Gebrauch von Hilfsprogrammen mit privilegierten Rechten", ["hilfsprogramm", "tools mit adminrechten", "powershell"]),
    "A.8.19": ("Installation von Software auf Systemen im Betrieb", ["softwareinstallation", "installation von software", "whitelist", "applikationskontrolle"]),
    "A.8.20": ("Netzwerksicherheit", ["netzwerk", "firewall", "netzsicherheit", "wlan", "switch", "router"]),
    "A.8.21": ("Sicherheit von Netzwerkdiensten", ["netzwerkdienst", "provider", "internetanbindung", "mpls"]),
    "A.8.22": ("Trennung von Netzwerken", ["netzsegment", "segmentierung", "vlan", "netztrennung", "gaeste-wlan", "dmz", "ot-netz", "prozessnetz"]),
    "A.8.23": ("Webfilterung", ["webfilter", "proxy", "url-filter", "content-filter"]),
    "A.8.24": ("Verwendung von Kryptographie", ["verschluesselung", "kryptograph", "zertifikat", "schluesselmanagement", "tls", "bitlocker", "unverschluesselt"]),
    "A.8.25": ("Lebenszyklus einer sicheren Entwicklung", ["sichere entwicklung", "softwareentwicklung", "entwicklungsprozess", "sdlc"]),
    "A.8.26": ("Anforderungen an die Anwendungssicherheit", ["anwendungssicherheit", "sicherheitsanforderung an anwendung"]),
    "A.8.27": ("Sichere Systemarchitektur und Entwicklungsgrundsätze", ["systemarchitektur", "security by design", "architektur"]),
    "A.8.28": ("Sichere Codierung", ["codierung", "programmierrichtlinie", "code review", "secure coding"]),
    "A.8.29": ("Sicherheitsprüfung bei Entwicklung und Abnahme", ["sicherheitstest", "abnahmetest", "penetrationstest", "pentest"]),
    "A.8.30": ("Ausgegliederte Entwicklung", ["ausgegliederte entwicklung", "externe entwicklung", "softwaredienstleister"]),
    "A.8.31": ("Trennung von Entwicklungs-, Test- und Produktionsumgebungen", ["testumgebung", "entwicklungsumgebung", "produktivsystem", "trennung der umgebung", "staging"]),
    "A.8.32": ("Änderungssteuerung", ["change management", "change-management", "aenderungsverfahren", "aenderungsantrag", "change", "aenderungssteuerung"]),
    "A.8.33": ("Testdaten", ["testdaten", "echtdaten im test", "produktivdaten im test"]),
    "A.8.34": ("Schutz der Informationssysteme während Audittests", ["audittest", "pruefung im produktivbetrieb"]),
}

# Zusätzliche Maßnahmen der ISO/IEC 27019:2024 (ENR) – auch für den IT-Sicherheitskatalog (Nummer + Kurztitel)
ENR_27019 = {
    "A.5.38": ("ENR – Risiken in Zusammenhang mit externen Geschäftspartnern", ["externe geschaeftspartner", "geschaeftspartner", "fernwartung durch", "zugriff externer", "netzbetreiber"]),
    "A.5.39": ("ENR – Sicherheit im Umgang mit Kunden", ["sicherheit im umgang mit kunden", "kundenanlage", "beim kunden", "kundenstation", "kundenliegenschaft"]),
    "A.7.15": ("ENR – Sicherung von Leitstellen", ["leitstelle", "leitwarte", "netzleitstelle", "warte", "leitsystem"]),
    "A.7.16": ("ENR – Sicherung von Technikräumen", ["technikraum", "technikraeume", "schaltraum", "fernwirkraum", "relaisraum", "kommunikationsraum"]),
    "A.7.17": ("ENR – Sicherung von Außenstandorten", ["aussenstandort", "umspannwerk", "ortsnetzstation", "unbemannt", "schaltanlage", "station"]),
    "A.7.18": ("ENR – Gekoppelte Steuerungs- und Kommunikationssysteme", ["gekoppelte", "kopplung", "verbundene steuerungs", "anderer energieversorger", "gemeinsam genutzte"]),
    "A.8.35": ("ENR – Behandlung von Altsystemen (Legacy-Systemen)", ["altsystem", "legacy", "nicht mehr unterstuetzt", "end of life", "end-of-life"]),
    "A.8.36": ("ENR – Integrität und Verfügbarkeit von Safety-Funktionen", ["safety", "schutzfunktion", "schutztechnik", "sicherheitsfunktion", "notabschaltung", "schutzeinrichtung"]),
    "A.8.37": ("ENR – Sicherung der Prozessdatenkommunikation", ["prozessdaten", "fernwirk", "iec 60870", "iec 61850", "modbus", "prozessdatenkommunikation"]),
    "A.8.38": ("ENR – Logische Anbindung externer Prozesssteuerungssysteme", ["externe prozesssteuerung", "direktvermarkter", "anbindung externer", "fremdleitstelle", "externe leitstelle"]),
    "A.8.39": ("ENR – Least Functionality", ["least functionality", "nicht benoetigte dienste", "unnoetige dienste", "nicht benoetigte funktion", "minimalprinzip"]),
    "A.8.40": ("ENR – Notfallkommunikation", ["notfallkommunikation", "satellitentelefon", "notfunk", "kommunikation im notfall", "bos-funk"]),
}

# Zusätzliche Maßnahmen der ISO/IEC 27017:2026 (CLD)
CLD_27017 = {
    "A.5.38": ("CLD – Geteilte Rollen und Verantwortlichkeiten in der Cloud", ["geteilte verantwortung", "shared responsibility", "verantwortlichkeitsmatrix", "cloud-anbieter", "cloud-kunde", "cloud-dienstanbieter"]),
    "A.5.39": ("CLD – Vereinbarung der Rollen des Cloud-Dienstleistungspartners", ["cloud-dienstleistungspartner", "cloud service partner", "cloud-partner", "partner des cloud"]),
    "A.8.35": ("CLD – Trennung in virtuellen Umgebungen", ["virtualisierung", "virtuelle maschine", "mandantentrennung", "hypervisor", "virtuelle umgebung", "mandantenfaehig"]),
    "A.8.36": ("CLD – Erkennung und Verhinderung unberechtigter Nutzung von Cloud-Diensten", ["schatten-it", "shadow it", "unautorisierte cloud", "nicht genehmigte cloud", "unberechtigte nutzung von cloud"]),
}

# Bereiche / Prozesse mit Stichworten (Vorschlag für „Bereich / Prozess“)
BEREICHE = {
    "Geschäftsführung": ["geschaeftsfuehrung", "geschaeftsleitung", "oberste leitung", "managementbewertung", "politik", "unternehmensziel"],
    "Qualitätsmanagement": ["qualitaetsmanagement", "qm-handbuch", "qmb", "internes audit", "interne audit", "managementbewertung", "korrekturmassnahme", "dokumentenlenkung"],
    "Einkauf": ["einkauf", "beschaffung", "bestellung", "lieferant", "zulieferer"],
    "Wareneingang": ["wareneingang", "eingangspruefung", "anlieferung"],
    "Vertrieb": ["vertrieb", "angebot", "auftragsbestaetigung", "kundenanfrage", "vertragspruefung", "verkauf"],
    "Entwicklung": ["entwicklung", "konstruktion", "design", "lastenheft", "pflichtenheft"],
    "Produktion": ["produktion", "fertigung", "montage", "maschine", "fertigungsauftrag", "werkerselbstpruefung"],
    "Qualitätsprüfung / Prüfmittel": ["pruefmittel", "messmittel", "kalibrier", "endpruefung", "pruefplan", "messgeraet"],
    "Lager / Logistik": ["lager", "versand", "logistik", "kommissionier", "transport", "verpackung", "warenausgang"],
    "Instandhaltung": ["instandhaltung", "wartung", "reparatur", "wartungsplan"],
    "Personal": ["personal", "schulung", "qualifikation", "einarbeitung", "unterweisung", "weiterbildung", "arbeitsvertrag", "austritt", "onboarding"],
    "Kundendienst / Reklamation": ["reklamation", "beschwerde", "kundendienst", "service", "kundenzufriedenheit"],
    "IT / Informationssicherheit": ["it-", "server", "backup", "datensicherung", "passwort", "firewall", "netzwerk", "patch", "administrator", "virenschutz", "benutzerkonto", "berechtigung", "verschluesselung", "laptop", "notebook", "cloud"],
    "Datenschutz": ["datenschutz", "personenbezogen", "dsgvo", "verarbeitungsverzeichnis"],
    "Gebäude / Objektschutz": ["zutritt", "besucher", "schluessel", "gebaeude", "serverraum", "rechenzentrum", "videoueberwachung"],
    "Arbeitsschutz": ["arbeitsschutz", "gefaehrdungsbeurteilung", "psa", "unfall", "erste hilfe", "betriebsanweisung", "fluchtweg"],
    "Umweltschutz": ["umwelt", "abfall", "gefahrstoff", "emission", "abwasser", "entsorgung"],
    "Energiemanagement": ["energie", "energieverbrauch", "zaehler", "enpi", "energetische bewertung"],
    "Leitstelle / Netzbetrieb": ["leitstelle", "leitwarte", "netzleit", "scada", "fernwirk", "ot-", "prozessnetz", "umspannwerk", "stationen"],
}


def _n(s: str) -> str:
    s = str(s or "").lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("–", "-"), ("—", "-")):
        s = s.replace(a, b)
    return re.sub(r"\s+", " ", s)


def _treffer(text: str, stichworte) -> tuple[float, list[str]]:
    """Punkte: Wortanfang-Treffer; längere/mehrteilige Stichworte zählen mehr."""
    pkt, gef = 0.0, []
    for kw in stichworte:
        k = _n(kw).strip()
        if not k:
            continue
        if re.search(r"(?<![a-z0-9])" + re.escape(k), text):
            pkt += 1.0 + min(len(k), 24) / 12 + (1.0 if " " in k else 0.0)
            gef.append(kw)
    return pkt, gef


def _art(standard: str) -> tuple[str, bool, bool]:
    """(Schlüssel für SPEZIFISCH, hat HS-Kapitel, hat Anhang A) eines Standards."""
    n = _n(standard).replace("/iec", "").replace("din en ", "").replace("iso ", "iso ")
    n = re.sub(r"\s*:\s*\d{4}.*$", "", n).strip()
    m = re.search(r"(\d{4,5}(?:-\d)?)", n)
    num = m.group(1) if m else ""
    isms = num in ("27001", "27017", "27018", "27019", "27701") or "itsikat" in n.replace("-", "").replace(" ", "") \
        or "sicherheitskatalog" in n
    key = next((k for k in SPEZIFISCH if k.split()[-1] == num), "")
    if num in ("27017", "27018", "27019") or "itsikat" in n.replace("-", "").replace(" ", ""):
        key = "ISO 27001"
    return key, True, isms


def _code_fuer(standard: str, code: str) -> str:
    """HS-Platzhalter 10.NC/10.KVP in die Nummer des Standards übersetzen."""
    neu = _n(standard)
    nc_102 = any(x in neu for x in ("27001", "27701", "itsikat", "27019", "27017", "27018", "50001"))
    if code == "10.NC":
        return "10.2"
    if code == "10.KVP":
        return "10.1" if nc_102 else "10.3"
    return code


def _katalog(standard: str, c: dict) -> dict:
    key, hs, anhang = _art(standard)
    kat = {}
    if hs:
        for code, (titel, kws) in HS.items():
            kat[_code_fuer(standard, code)] = (titel, list(kws))
    for code, (titel, kws) in SPEZIFISCH.get(key, {}).items():
        if code in kat:
            kat[code] = (titel, kat[code][1] + list(kws))
        else:
            kat[code] = (titel, list(kws))
    if anhang:
        for code, (titel, kws) in ANHANG_A.items():
            kat[code] = (titel, list(kws))
        kn = _n(standard).replace("-", "").replace(" ", "")
        if "27019" in kn or "itsikat" in kn or "sicherheitskatalog" in kn:
            for code, (titel, kws) in ENR_27019.items():
                kat[code] = (titel, list(kws))
        elif "27017" in kn:
            for code, (titel, kws) in CLD_27017.items():
                kat[code] = (titel, list(kws))
    erg = (c.get("normkatalog_ergaenzung") or {})
    for skey, eintraege in erg.items():
        if skey.startswith("_") or skey == "Bereiche" or not isinstance(eintraege, dict):
            continue
        if _n(skey) in _n(standard) or _n(standard) in _n(skey):
            for code, kws in eintraege.items():
                t, alt = kat.get(code, (code, []))
                kat[code] = (t, alt + list(kws or []))
    return kat


def vorschlag(text: str, standards: dict[int, str], c: dict | None = None, plan_bereiche=None) -> dict:
    """Vorschläge für Bereich und Normbezug.
    standards: Spalte -> Standardname (wie im Stammdatenblatt bzw. bei „Sonstiges“ der Stand)."""
    from . import bericht
    c = c or config.load()
    # Ben (16.12.2026): Dateinamen/Zitate/Versionen zählen nicht; technische Sachverhalte bevorzugen A.8
    roh = re.sub(r"„[^“”\"]*[“”\"]|\S+\.(?:pdf|docx?|xlsx?|pptx?|md|txt)\b", " ", str(text or ""), flags=re.I)
    t = _n(roh)
    technisch = len(set(m.group(0) for m in re.finditer(r"patch|update|version|software|firmware|endger|server|client|konfigur|"
                                                        r"firewall|netzwerk|backup|mdm|jamf|intune|macos|windows|linux|"
                                                        r"schwachstelle|cve|verschluessel|antivir|malware", t))) >= 2
    je_standard = []
    for spalte, std in sorted(standards.items()):
        kaps = bericht.kapitelliste(std, c)
        punkte = []
        for code, (titel, kws) in _katalog(std, c).items():
            if kaps is not None and not any(k in kaps for k in bericht.kapitel_kandidaten(code)):
                continue  # Kapitel kommt in diesem Standard (Ergebnistabelle) nicht vor
            p, gef = _treffer(t, kws)
            if p > 0 and titel.startswith(("ENR", "CLD")):
                p *= 1.6  # sektorspezifische Maßnahme geht vor, wenn ihr Stichwort vorkommt
            if p > 0 and technisch:
                p *= 1.6 if code.startswith("A.8.") else (0.6 if not code.startswith("A.") else 1.0)
            if p > 0:
                punkte.append((p, len(code), code, titel, gef))
        punkte.sort(key=lambda x: (-x[0], -x[1]))
        if not punkte:
            continue
        name = _kurzname(std)
        je_standard.append({
            "spalte": spalte, "standard": name,
            "kapitel": punkte[0][2], "titel": punkte[0][3], "stichworte": punkte[0][4],
            "alternativen": [{"kapitel": p[2], "titel": p[3], "stichworte": p[4]} for p in punkte[1:4]],
        })
    normbezug = "; ".join(f"{x['standard']} {x['kapitel']}" for x in je_standard)
    # Bereich: zuerst geplante Bereiche (Auditplanung), dann Stichwortliste
    bereiche = []
    for b in plan_bereiche or []:
        bn = _n(b).strip()
        if len(bn) >= 3 and re.search(r"(?<![a-z0-9])" + re.escape(bn), t) and b not in bereiche:
            bereiche.append(b)
    kat_b = dict(BEREICHE)
    for b, kws in ((c.get("normkatalog_ergaenzung") or {}).get("Bereiche") or {}).items():
        kat_b[b] = list(kat_b.get(b, [])) + list(kws or [])
    pb = sorted(((p, b) for b, kws in kat_b.items() for p, _ in [_treffer(t, kws)] if p > 0), key=lambda x: -x[0])
    for _, b in pb:
        if b not in bereiche:
            bereiche.append(b)
    return {"normbezug": normbezug, "je_standard": je_standard, "bereich": bereiche[:4]}


def _kurzname(std: str) -> str:
    s = str(std or "").strip()
    s = re.sub(r"^(DIN\s+)?(EN\s+)?", "", s, flags=re.I)
    s = re.sub(r"\s*:\s*\d{4}\s*$", "", s)
    return s.replace("ISO/IEC", "ISO").strip()


# ------------------------------------------------------------------ Normbezug mit mehreren Standards zerlegen

def normbezug_teile(text: str, standards: dict[int, str]) -> dict[int, str]:
    """„ISO 9001 8.4; ISO 27001 A.5.19“ -> {1: "8.4", 2: "A.5.19"} (nur Standards dieses Audits)."""
    out: dict[int, str] = {}
    if not text:
        return out
    namen = {i: _n(_kurzname(s)).strip() for i, s in standards.items()}
    for teil in re.split(r"[;\n]+", str(text)):
        tn = _n(_kurzname(teil)).strip()
        best = None
        for i, nm in namen.items():
            if nm and tn.startswith(nm) and (best is None or len(nm) > len(namen[best])):
                best = i
        if best is None:
            # „ISO/IEC 27001:2022 A.8.12“ oder „DIN EN ISO 9001 …“
            for i, nm in namen.items():
                if nm and nm in tn[:len(nm) + 12]:
                    best = i
                    break
        if best is not None and best not in out:
            kurz = _kurzname(teil).strip()
            muster = r"\s*".join(re.escape(w) for w in _kurzname(standards[best]).split())
            rest = re.sub(r"^\s*" + muster + r"\s*(:\s*\d{4})?", "", kurz, flags=re.I).strip(" ,:-")
            out[best] = rest or teil
    return out
