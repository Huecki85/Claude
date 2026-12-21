# Auditmanager

Lokale App für die Auditdokumentation auf dem Mac. Audits werden in der App bearbeitet,
die Word-Dokumente im jeweiligen Auditordner werden im Hintergrund mit den Stammdaten
aktualisiert und können jederzeit direkt in Word geöffnet und bearbeitet werden.
Alle Daten bleiben auf dem Mac – es gibt keine Cloud-Übertragung.

## Starten auf dem Mac

1. Ordner an einen festen Ort legen, z. B. `~/Programme/Auditmanager` oder `~/Documents/Auditmanager`.
2. **Einmalig** im Terminal: `bash scripts/mac_app_installieren.sh`
   → kopiert das Programm nach `~/Library/Application Support/Auditmanager/programm`, richtet die
   Python-Umgebung ein (ca. 1 Minute, lädt python-docx, lxml, openpyxl, pdfplumber) und legt
   **Auditmanager.app** in `~/Programme` an (per Spotlight, Launchpad oder Dock startbar).
   Hintergrund: macOS verbietet Apps ohne Freigabe, Skripte aus „Dokumente“/„Schreibtisch“/„Downloads“
   auszuführen. Nach einer Code-Aktualisierung das Skript erneut ausführen.
3. App-Symbol anklicken → der Browser öffnet `http://127.0.0.1:8765/`. Fragt macOS, ob „Auditmanager“
   auf „Dokumente“ zugreifen darf: erlauben. Startprotokoll: `~/Library/Logs/Auditmanager.log`.
4. Optional: In Safari „Ablage → Zum Dock hinzufügen“ bzw. in Chrome „Installieren“ – dann läuft die
   Oberfläche in einem eigenen Fenster.

Alternativ: Doppelklick auf `Auditmanager starten.command` (öffnet ein Terminalfenster mit dem Server).
Beenden: `scripts/server_beenden.sh` oder Terminalfenster schließen.
Voraussetzung: `python3` (bei Bedarf einmalig `xcode-select --install`).
macOS fragt beim ersten Zugriff auf „Dokumente“ evtl. nach einer Berechtigung – bitte erlauben.

Beim ersten Start unter **Einstellungen** festlegen:
- **Vorlagenordner** (Standard `~/Documents/Audit-Vorlagen`) – hier liegen z. B. die Rev-15-Formulare.
- **Audit-Ablage** (Standard `~/Documents/Audits`).

## Warum eine lokale Web-App?

Ein kleiner Python-Server auf dem Mac (nur über `127.0.0.1` erreichbar) plus Browser-Oberfläche:
- zuverlässiger Zugriff auf lokale Ordner und Word-Dateien (eine reine Browser-/PWA-App darf das nicht dauerhaft),
- Word-Dateien werden mit python-docx/lxml strukturiert bearbeitet, ohne Word fernzusteuern,
- kein Build-Prozess, keine Cloud, keine Installation von Electron & Co.

## Ablauf

1. **Auditübersicht** – „Neues Audit anlegen“ oder ein bestehendes Audit in der Liste öffnen
   (Suche über Organisation, Auditname, Standard, Auditnummer; Filter nach Status; Archiv).
   Das aktive Audit steht immer oben in der blauen Leiste; über die Auswahl rechts wird gewechselt.
2. **Stammdatenblatt** (Felder wie A00F200 – Auditstammdatenblatt). Optional Quelldokumente
   (Kalkulation, Beauftragung, Kundeninformation, Vorjahres-Stammdatenblatt; .docx/.xlsx/.pdf/.txt)
   einlesen: Jeder übernommene Wert zeigt Datei und Fundstelle. Widersprüchliche Werte werden nicht
   übernommen, sondern zur Auswahl angezeigt. Quelldateien werden nur gelesen, nie kopiert.
3. **Dokumente auswählen** – Ankreuzliste aller Dateien im Vorlagenordner (inkl. Unterordner mit
   Speicherort, Typ, Befüllbarkeit und Übernahmestatus). Kein Standard, keine Sammelauswahl.
   „Liste aktualisieren“ zeigt neu hinzugekommene Vorlagen.
4. **Vollständigkeit prüfen und bestätigen** – fehlende Pflichtfelder und Widersprüche sind rot markiert;
   „Bestätigen“ ist erst möglich, wenn alles vollständig ist. Jede spätere Änderung hebt die Bestätigung auf.
5. **Audit anlegen** – erst jetzt entsteht `<Audit-Ablage>/<Organisation>/<Jahr>_<Auditname>/`
   (bei Namensgleichheit mit eindeutigem Zusatz „(2)“) und nur die angekreuzten Dokumente werden kopiert
   und befüllt. Die Vorlagen bleiben unverändert; vorhandene Dateien werden nie überschrieben.
6. **Reiterleiste** – oben stehen nur Dinge, die in die Auditdokumentation gehören:
   *Stammdatenblatt*, je Dokument des Auditordners ein Reiter (mit Füllstand), *Feststellungen* und rechts
   *⚙ Dokumente verwalten* (Synchronisierung, Abweichungen, weitere Dokumente, Link zum Änderungsprotokoll).
   Die früheren Reiter Ansprechpartner, Notizen, Prüfbereiche, Nachweise, Maßnahmen und Ergebnis & Bericht
   sind ausgeblendet; vorhandene Einträge bleiben gespeichert. Feststellungen (Einstufung, Kriterium,
   Sachverhalt, Nachweis) fließen **sofort** in die Dokumente des Auditordners
   (siehe „Feststellungen im Auditbericht“).
7. **Dokument-Reiter** – Nach dem Anlegen hat jedes Word-Dokument des Auditordners einen eigenen Reiter
   mit **allen ausfüllbaren Feldern** dieses Dokuments, gegliedert nach den Abschnitten
   des Formulars, und einem Füllstand in Prozent. „nur leere Felder“ und „zum nächsten leeren Feld“ helfen,
   am Ende alles vollständig zu haben. Herkunft je Feld: *Stammdatenblatt* (Änderung gilt für alle
   Dokumente), *vorausgefüllt* (aus dem Stammdatenblatt, Änderung gilt nur für dieses Dokument),
   *aus Feststellungen* (berechnet, nur lesbar), ohne Kennzeichnung = nur dieses Dokument. Jede Eingabe wird
   sofort ins Dokument geschrieben (mit Sicherung; ist es in Word geöffnet, danach). Felder nicht gewählter
   Standards (z. B. Standard 3/4) sind ausgeblendet und zählen nicht mit; Kontrollkästchen zählen nicht
   zum Füllstand. Die Beschriftung kommt aus dem Text neben dem Feld im Formular.
   **Im Dokument bearbeiten** (Standardansicht): Das Dokument wird in der App angezeigt, alle Felder sind
   direkt darin ausfüllbar (Tab springt zum nächsten Feld). Unter „Ansicht“ gibt es zusätzlich
   „Feldliste + Dokument“ und „Nur Feldliste“.
   In der Ansicht „Feldliste + Dokument“ zeigt rechts eine **Vorschau** das Dokument mit allen Feldern (leere gelb). Klick auf ein Feld in
   der Vorschau springt zur Eingabe, ein Klick in eine Eingabe markiert die Stelle in der Vorschau. Nach jeder
   Eingabe wird die Vorschau neu aus der Word-Datei erzeugt. Sie ist vereinfacht (keine Bilder, Seitenumbrüche
   und exakten Abstände) – das Original zeigt „In Word öffnen“.
8. **Standorte** – Im Stammdatenblatt (Gruppe „Standorte“) Standorte hinzufügen und entfernen
   (Bezeichnung, Anschrift, Datum, Personen, Dauer, Zentrale). Daraus entstehen automatisch:
   - A00F200: je Standort eine Zeile in „Auditdaten an den festgelegten Standorten“ (Kopie der Musterzeile,
     Felder `Standort_2`, `TextDate1_2` …); beim Entfernen verschwindet die Zeile wieder.
   - „Anzahl auditierte Standorte“ (`nSites`), „Standortliste“ (Auditplan, Auditbericht), „Auditierte(r)
     Standort(e)“ und die Anzahl Standorte je Standard (vorausgefüllt).
   - A00F261: je weiterem Standort (nicht Zentrale) eine Karteikarte; fehlende Karten werden angehängt,
     Karten entfernter Standorte geleert.
   Datum, Personen und Dauer eines Standorts lassen sich auch direkt im Dokument ändern.
9. **Weitere Dokumente** – Reiter „⚙ Dokumente verwalten“ → Liste unten. Bereits übernommene
   Dokumente sind gesperrt und markiert. Bei gleichnamiger Datei im Auditordner: Konflikt anzeigen,
   wählen zwischen „Vorhandene behalten“ und „Zusätzlich als neue Fassung“. Ist die Vorlage nach der
   Übernahme geändert worden, wird „neuere Vorlagenfassung“ angezeigt.

## Veto-Prozess (Ben, 20.12.2026)

Arbeitsblatt „Veto-Prozess“ in jedem Audit (TNC, KRITIS, DQS; sichtbar nach dem Anlegen des Auditordners), im
Transferaudit als Abschnitt „Veto-Prozess“ unten. Umsetzung: `app/veto.py`, `app/static/veto.js`.

- Rückmeldungen der Veto-Prüfer ablegen: E-Mail (.eml; Anhänge werden als eigene Rückmeldung mit abgelegt), PDF, Word,
  Text. Outlook-.msg kann die App nicht lesen (Hinweis: als .eml oder PDF speichern). Die Datei landet im Datenordner
  und – nie überschreibend – im Auditordner unter „Veto-Prozess/“. Jede neue Ablage ist eine neue „Runde“.
- Mündliche Rückmeldungen (Ben, 21.12.2026): Feld „🗣 Mündliche Rückmeldung“ unter dem Ablagefeld – Stichpunkte
  eintippen oder ein Transkript einfügen, optional Veto-Prüfer und Datum. Wird als „Mündliche Rückmeldung <Datum>
  (<Prüfer>).txt“ abgelegt und wie jede andere Rückmeldung ausgewertet; die KI bekommt den Hinweis, bei Gesprächen nur
  die Beanstandungen des Prüfers zu nehmen.
- Auswerten zerlegt jede Rückmeldung in Punkte:
  - Word-Kommentare (mit markierter Stelle) und Änderungen im Überarbeitungsmodus (je Absatz „alt → neu“),
    PDF-Kommentare (Notiz, Textfeld, Markierung, Durchstreichung … mit dem markierten Text) – ohne KI.
    Kommentare des Auditleiters selbst zählen nicht.
  - sonst der Text mit der gewählten KI (Einsatzfall `veto_auswerten`, Seite „Prompts“; die Dateinamen der
    Auditdokumente gehen mit), ohne KI Aufzählungspunkte bzw. Absätze ohne Anrede, Grußformel und Signatur.
- Zuordnung je Punkt (änderbar, „↻ Zuordnung neu“): Dokument (kommentierte Datei mit gleichem Namen, Kennung wie
  A00F207/CF151, „NC 2“, Wörter des Dateinamens), Feld darin (Zitat im Feldwert, genannte Feldbezeichnung, Feldwert im
  Text) und Arbeitsblatt (erstgenannter Begriff: Feststellung/NC, Auditplan, Teilnehmer, Stammdaten …).
- Anzeige: Im Dokumentreiter oben eine rote Liste der offenen Punkte; im Dokument sind Feld bzw. Absatz (über das Zitat)
  rot markiert (⚑). Arbeitsblätter zeigen oben einen Hinweis. Reiter tragen „⚑n“ für offene Punkte.
- Erledigen: „✓ korrigiert“ oder „✗ nicht ändern“ (mit Stellungnahme). „📋 Antwortliste“ kopiert alle Punkte mit Status
  und Stellungnahme zum Zurückschicken. Erneutes Auswerten ersetzt nur unbearbeitete Punkte.
- Die App ändert die Auditdoku nicht selbst – korrigiert wird im Dokument.
- Lehren für alle Audits (Ben, 21.12.2026: „aus den Fehlern lernen für die Zukunft“, `app/veto_lehren.py`): Jeder als
  „✓ korrigiert“ abgehakte Punkt wird im Hintergrund zu einer allgemeinen Regel ohne Kundennamen (KI-Einsatzfall
  `veto_lehre`, ohne KI die Beanstandung selbst); gleiche Regeln werden gezählt statt verdoppelt. Gespeichert in der
  Einstellung `veto_lehren` (gilt für alle Audits). Aktive Lehren hängen an jedem KI-Systemprompt (`ki.lehren_text`) und
  stehen als „💡 Hinweise aus früheren Veto-Prüfungen“ oben im passenden Dokument (Kennung bzw. Bereich im Dateinamen)
  bzw. Arbeitsblatt. Verwaltung (Text, Bereich, aktiv, löschen, eigene) im Reiter „Veto-Prozess“ unten. Wird ein Punkt
  wieder geöffnet, verliert die Lehre diese Quelle (ohne Quelle und unbearbeitet verschwindet sie).

## Startmaske: Dashboard und Unternehmen (Ben, 18.12.2026)

- Die Startseite (Reiter „Start“) zeigt Kennzahlen (Unternehmen, Audits im laufenden Jahr, in Vorbereitung,
  in Durchführung, Bericht in Arbeit, offene Prüfungen), die nächsten Audittermine und die Unternehmen
  getrennt nach Zertifizierungsstelle (TNC | DQS). Die bisherige Auditliste steht darunter unter „Alle Audits als Liste“.
- Ein Unternehmen sind alle Audits mit gleichem Organisationsnamen (Groß-/Kleinschreibung egal) bei derselben
  Stelle; Transferaudits zählen zu TNC (`app/unternehmen.py`).
- Unternehmen anklicken: oben die Jahresreiter, ganz links das aktuelle Jahr (vorausgewählt), dann frühere Jahre.
  Für das gewählte Jahr: bestehendes Audit öffnen oder „Neues Audit für <Jahr> anlegen“. Das neue Audit übernimmt nur
  die „Stammdaten der Organisation“ aus dem neuesten Audit des Unternehmens; das Jahr wird gemerkt (Spalte `audits.jahr`),
  bis Von/Bis eingetragen sind.
- Im Audit steht dieselbe Jahresleiste über der ersten Reiterreihe. Ein Jahr mit genau einem Audit öffnet dieses
  (gleicher Reiter), sonst die Unternehmensseite dieses Jahres.

## Transferaudit: Vorlage A00F500 (Ben, 20.12.2026)

- Die leere Checkliste A00F500 liegt unter den Auditvorlagen in `TNC/Transferaudit/A00F500.docx`. Jedes neue
  Transferaudit zieht sie automatisch an (Vorschau „Im Dokument bearbeiten“ und „PDF erzeugen“).
- Liegt neben dem Programm eine leere Fassung `app/vorlagen/A00F500.docx` (nicht im Repository – echte Vorlagen gehören
  nicht hinein), legt die App sie beim Anlegen/Öffnen eines Transferaudits nach `TNC/Transferaudit`, wenn dort noch
  keine A00F500 liegt. Eine vorhandene Vorlage wird nie überschrieben; eine neue Fassung im Transferaudit ablegen (die
  alte wird unter `.sicherungen` gesichert) oder die Datei im Ordner ersetzen.
- Reihenfolge der Suche: `TNC/Transferaudit`, übriger TNC-Vorlagenordner, Datenordner/vorlagen-transfer, neben dem Programm.
- Normale TNC-Audits bieten den Unterordner `Transferaudit` nicht zur Dokumentauswahl an.

## Transferaudit: Unterlagen füllen die A00F500 (Ben, 20.12.2026)

„Wenn ich die Unterlagen hochlade, dann sollen die Daten im A00F500 automatisch ausgefüllt werden. Konflikte sollen
angezeigt und bestätigt werden. Halte dich an die Fakten, erfinde nichts hinzu.“ (`app/transfer_auslesen.py`)

- Beim Ablegen unter „2. Transferunterlagen“ wird jede Unterlage gelesen (PDF, Word, Excel, Text; ohne Text per
  Texterkennung). Zertifikate, Auditberichte und NC-Berichte liefern Angaben (ausstellende Stelle, gültig bis, Standards,
  Geltungsbereich, IAF/EAC, Standorte, Ausschlüsse, Datum/Bericht der (Re-)Zertifizierung und der Überwachungsaudits,
  Nichtkonformitäten geschlossen, (Q)M-Dokument/Rev.).
- KI-Einsatzfall `transfer_auslesen` (Seite „Prompts“): je Angabe Wert + wörtliches Zitat. Die App prüft jede Angabe
  gegen den Dokumenttext; steht das Zitat nicht im Dokument oder der Wert nicht im Zitat, wird sie verworfen. Ohne KI nur
  sichere Muster („gültig bis“, Normbezeichnungen, Geltungsbereich, Audittyp + Datum).
- „Dokumente – Referenzen“ = Dateiname der Unterlage (Zertifikat → Gültigkeit, NC-Bericht → Nichtkonformitäten,
  Auditbericht → Überwachungsaudits); weitere Dateien werden angehängt. Haken (Re)-Zert./Ü1/Ü2 folgen ihrem Datum.
- Leeres Feld → Wert wird übernommen (Herkunft gemerkt). Abweichender Wert (eigene Eingabe, Beauftragung oder andere
  Unterlage) → Konflikt unter der Dateiliste mit „Übernehmen“/„Behalten“; nichts wird ohne Bestätigung überschrieben.
- Geänderte Zuordnung einer Datei liest sie neu aus; „↻ Alle Unterlagen erneut auslesen“ für alle.

## KRITIS-Audit (Ben, 18.12.2026)

Dritte TNC-Auditart neben Audit und Transferaudit (Prüfung nach § 8a BSIG). „+ Neues Unternehmen / Audit“ → TNC →
**KRITIS-Audit** → Prüfumfang **KRITIS**, **SzA** oder **KRITIS + SzA** (im Stammdatenblatt änderbar).

- Vorlagen kommen aus dem Unterordner **KRITIS** des TNC-Vorlagenordners (normale TNC-Audits sehen ihn nicht).
  S5_F050 und die Stundenaufteilung stehen nicht zur Auswahl.
- Die Vorauswahl richtet sich nach dem Prüfumfang; die Spalte „Ziel“ zeigt den Ordner.
- Beim Anlegen entstehen im Auditordner „<Jahr>_<Organisation>_KRITIS“ die Ordner **Dokumente BSI** (Paket für den
  Betreiber/das BSI) und **Dokumente TNC** (Workflow), wie in den Makros der A501-F-202. Jede Vorlage landet im passenden
  Ordner (Regeln: `app/kritis.py`, überschreibbar über config „kritis“). Die Auditabrechnung liegt unter
  „Dokumente TNC/Abrechnung“.
- Pflichtfelder ohne Standard/Auditart/ZA (config `pflichtfelder_kritis`).
- Reiter **KRITIS-Freigabe**: Checkliste aus dem Freigabeprotokoll der F202 je Ordner mit Lampen (🟢 vorhanden,
  🟡 nur leere Vorlage, 🔴 fehlt, ⚪ optional/entfällt) und je Ordner ein Ablagefeld (nie überschreiben).
- Folgen: Stammdaten → F202 und PDF-Formulare (Stufe 2); Planung/Feststellungen → PD.B/PE.A, BSI-Paket als doppeltes ZIP (Stufe 3).

## Quelldokumente einlesen und abgleichen (auch bei bestehenden Audits)

Im Stammdatenblatt „Aus Quelldokumenten vorbefüllen“ bzw. nach dem Anlegen „Mit Quelldokumenten
abgleichen“. Leere Felder werden gefüllt (und in die Dokumente geschrieben, mit Sicherung); weicht eine
Angabe vom bisherigen Eintrag ab, erscheint sie beim Feld zur Auswahl – nichts wird still überschrieben.
Gezielt erkannt (`app/quellen_tuevnord.py`):
- **Beauftragung (PDF):** Auftragsnummer, Kundenanschrift, Ansprechpartner, Telefon, Mitarbeiter,
  Zertifikatszeilen (Standard, 44…-Nummer, 354…-Nummer, gültig bis), Auditart je Position („1. ÜA …“),
  Auditteamleiter und Auditoren, „Audit spätestens am“ → Planungsrelevantes Datum (alle Standards).
- **Kundeninformation (docx):** Anschrift, Ansprechpartner, E-Mail, Telefon, Mitarbeiter, Auditteam,
  Auftragsnummer, Branchenschlüssel (EA) → Industrie/Branche (mehrere mit Komma), je Zertifikat
  Ausgabe des Standards und „Gültig bis“.
Standards außerhalb der Auswahlliste (z. B. ISO 27017/27018) werden als „Sonstiges“ mit „ISO 27017:2015“ im
Feld Stand eingetragen. Bereits gewählte Standards behalten ihre Position. Zuordnung der Nummern:
Einstellung `nummern_zuordnung` („ze“: ZE = 354…-Nummern, ZA und TP = 44…; „za“: ZA = 354…, TP = 44…).

## n.A. (nicht anwendbar)

Neben jedem Feld (Stammdatenblatt, Feldliste und direkt im Dokument – dort beim Darüberfahren) gibt es
„n.A.“. Das Feld bleibt im Word-Dokument **leer**, gilt aber als bearbeitet: Es zählt im Füllstand als
ausgefüllt und erfüllt auch ein Pflichtfeld. Ein Stammdatenfeld auf n.A. gilt für alle Dokumente, ein
Dokumentfeld nur für dieses Dokument. Sobald ein Wert eingetragen wird, ist n.A. wieder aufgehoben.
Kontrollkästchen und berechnete Felder haben kein n.A.

## Mehrere Standorte per Komma

Steht im Feld „Standort“ eine durch Komma (oder Semikolon) getrennte Aufzählung, z. B. „Hamburg, Norden,
Rendsburg“, wird daraus die Standortliste – mit allen Folgen (Zeilen in A00F200, Anzahl, Standortliste in
Auditplan/-bericht, Karteikarten in A00F261). Eine Anschrift mit Postleitzahl („…, 12345 Ort“) wird nicht
aufgeteilt. Bereits so eingetragene Audits werden beim nächsten Synchronisieren umgestellt.

## Berechnete Felder (Standards in Tabellenköpfen, Summen)

Die Vorlagen enthalten verschachtelte Word-Felder (`REF`, `IF`, `=Formel`), z. B. „{IF {REF Standard1}=
"Sonstiges" … "{REF Standard1} : {REF Stand1}"}“ in den Tabellen „Nichtkonformitäten aus dem vorherigen
Audit“, „Auditdaten an den festgelegten Standorten“ oder im Auditergebnis. Früher hat ein Makro sie
aktualisiert; jetzt rechnet die App sie bei jeder Synchronisierung selbst aus (`app/feldberechnung.py`) und
setzt das angezeigte Ergebnis – also „ISO 9001 : 2015“ statt „--- : ---“. Nicht gewählte Standards bleiben
„---“ wie in der Vorlage. Seitenzahlen, Dateiname und Makroschaltflächen bleiben unverändert.
Der Ausgabestand („Stand“) wird bei Wahl eines Standards vorgeschlagen (Einstellung `standard_ausgaben`,
änderbar) und überschreibt nie einen selbst eingetragenen Wert.
Der rote Hinweis „ACHTUNG! Fehler bei Von/Bis …“ (A00F200, Textmarke `DateWarning`) wird ausgeblendet,
sobald Von/Bis (und die Daten je Standort) gültig sind, und bei Fehlern wieder eingeblendet.

## Tabelle Auditergebnis (A00F207)

Je gewähltem Standard werden links die Kapitel (Einstellung `ergebnis_kapitel`) und rechts das Ergebnis
eingetragen: 1 = erfüllt, 2 bei VP/Schwachstelle, 3 bei NC. ISO 27001: Kapitel 4.1–10.2 und Anhang A5–A8.
ITSiKat 1a/1b: ISO/IEC 27019:2024 – A5, A6, A7, A8 mit den ENR-Maßnahmen einzeln darunter (A5.38, A5.39,
A7.15–A7.18, A8.35–A8.40); ISO 27019 ebenso. ISO 27017:2026 mit den CLD-Maßnahmen (A5.38, A5.39, A8.35,
A8.36), ISO 27018 vorerst A5–A8 (Liste des Anhangs A fehlt noch). ISO 27701:2025: 4.1–10.2 und A1 (Verantwortliche),
A2 (Auftragsverarbeiter), A3 (gemeinsame Maßnahmen) – 78 Einzelmaßnahmen passen nicht in 28 Zeilen.
ISO 20000-1:2018 (Kapitel 10 als „10“ zusammengefasst, sonst 29 Zeilen), ISO 21001, 29001, 19443 (wie ISO 9001),
ISO 29993:2017 (Kapitel 4–14, 10.1–10.3). Kapitellisten stammen aus den öffentlichen Inhaltsverzeichnissen. Bei
„Sonstiges“ zählt der Eintrag im Feld „Stand“ (z. B. „ISO 27017“). Die Kapitelfelder der Vorlage fassen
höchstens 5 Zeichen, daher ohne Zusatz „ENR“. Feststellungen mit Kriterium „A.8.12“, „Anhang A 8.12“ oder
„8.36 ENR“ werden der Anhang-Zeile zugeordnet.

## Wie die Word-Anbindung funktioniert

Die vorhandenen Vorlagen (Rev 15) verwenden **Formularfelder mit Textmarkennamen** (z. B. `Organisation`,
`Strasse`, `ZA1`, `Standard1`, `Auditart1`, `Von`, `Bis`) und **Dokumentvariablen** in der Kopfzeile
(`Organisation`, `ZAListe`, `Auditjahr`). Genau diese Anker nutzt die App – keine freie Textersetzung:

| Anker | Verhalten |
|---|---|
| Formularfeld (Text, Auswahl, Kontrollkästchen) mit Namen eines Stammdatenfelds | wird geschrieben und wieder gelesen |
| Formularfeld aus `abgeleitete_felder` (z. B. `VerAuditor` ← Auditleiter, `ZA` ← ZA1) | wird befüllt, Änderungen in Word bleiben erhalten |
| `DOCVARIABLE Organisation / ZAListe / Auditjahr` | Kopfzeile, wird gesetzt und sofort angezeigt |
| Inhaltssteuerelement mit Tag = Feldname (oder `AM:Feldname`) | für neue Vorlagen |
| Platzhalter `{{Feldname}}` | wird beim Übernehmen in ein Inhaltssteuerelement umgewandelt |

Kopfzeile: Fehlt sie, wird sie ergänzt – entweder in eine vorhandene Kopfzeilentabelle mit leeren
Zellen „Organisation“ / „Audits (ZA)“ (wie bei A50-01F208/F209) oder als kleine Standardtabelle.
Doppelte Kopfzeilen entstehen nicht.

**Neue Vorlagen einbauen:** Datei in den Vorlagenordner legen → „Liste aktualisieren“. Felder werden
automatisch befüllt, wenn sie wie im Stammdatenblatt heißen (Word: Entwicklertools → Vorversion-Formulare →
Textfeld → Optionen → Textmarke, z. B. `Organisation`), oder `{{Organisation}}` als Platzhalter schreiben.
Die Liste erkannter Felder steht in der Spalte „Befüllung“.

### Feststellungen im Auditbericht und NC-Dokumente
Beim Speichern, Ändern oder Löschen einer Feststellung (oder Maßnahme) aktualisiert die App sofort alle
Dokumente des Audits – mit Sicherung, Sperrdatei-Prüfung und Anzeige im Auswirkungsfenster:

| Wo | Was die App einträgt |
|---|---|
| Auditbericht, Tabelle „Auditergebnis“ (`clause_<Zeile>_<Spalte>`, `result_…`) | je Standard die Kapitel 4.1 … 10.x und „1“; bei VP im Kapitel „2“, bei NC „3“ (höchste Stufe zählt) |
| Auditbericht, NC-Zusammenfassung (`nNCA1…4`, `nNCB1…4`, `nIssNCReports`) | Anzahl NC A / NC B je Standard, Anzahl NK-Berichte |
| Auditbericht, Tabellen VP / PA / Anm (A00F207) und IS / Anm (A00F204) | Sachverhalt, Bereich, Norm: Forderung – nach Einstufung (VP, Positive Feststellung, Hinweis, Identifizierte Schwachstelle) |
| NK-Formular | Für jede neue NC sofort eine Kopie von A00F241: „… NC1.docx“, „… NC2.docx“ … (fortlaufend, nie überschrieben), danach laufend nachgeführt |

- Das Kapitel wird aus „Kriterium / Normbezug“ gelesen (z. B. „8.5.1“ → Zeile 8.5). Ist kein Standard
  gewählt, gilt die Feststellung für alle Standards des Audits, die dieses Kapitel haben.
- Kapitellisten sind für ISO 9001, 14001, 45001, 50001, 27001 und 22301 hinterlegt
  (`config` → `ergebnis_kapitel`, erweiterbar). Für andere Standards bleibt die Spalte leer.
- Von Hand in Word geänderte Ergebnisse (z. B. „0“ für nicht auditiert) bleiben erhalten.
- Was beim ersten Abgleich schon in einer VP/PA/Anm-Tabelle steht (z. B. Vorlagentext), bleibt oben stehen;
  die Einträge der App folgen darunter. Wird die Tabelle danach in Word geändert, erscheint das unter
  „Abweichungen prüfen“ – überschrieben wird erst nach „App-Wert in Word schreiben“.
- Wird eine NC gelöscht oder umgestuft, bleibt ihr NC-Dokument im Ordner (es wird nie gelöscht).

### Synchronisierung und Konflikte
- Bei jeder Stammdatenänderung und alle 30 Sekunden (einstellbar) prüft die App die Dokumente des aktiven Audits.
- Vor jedem Schreiben wird die Datei nach `.auditmanager/sicherungen/<Zeitpunkt>/` gesichert.
- Ist ein Dokument in Word geöffnet (Sperrdatei `~$…`), schreibt die App nicht, sondern wartet.
- Ein in Word geänderter Feldwert wird **nicht still übernommen**: Er erscheint unter „Abweichungen prüfen“
  mit „Word-Wert übernehmen“ (geht dann in alle anderen Dokumente) oder „App-Wert behalten“.
- Wurde ein Feld in App **und** Word geändert, ist das ein Konflikt; nichts wird überschrieben, bis du entscheidest.
- Selbst abgelegte Word-Dateien erscheinen automatisch, werden aber erst nach „Kopfzeile/Stammdaten ergänzen“
  verändert (Original wird nach `.auditmanager/originale/` gesichert). Dateien im Unterordner `Nachweise`
  bleiben immer unverändert – es entsteht eine gekennzeichnete „(Arbeitsfassung)“.

### Grenzen
- Rückübernahme aus Word gibt es nur für **verwaltete Felder** (Formularfelder/Inhaltssteuerelemente mit
  bekanntem Namen). Freier Text, Tabellen und Bilder in Word werden nicht in die App übertragen – sie
  bleiben aber bei jeder Aktualisierung unverändert erhalten.
- Feststellungen und Maßnahmen fließen laufend in Auditbericht und NC-Dokumente (siehe oben). Notizen,
  Kontakte, Prüfbereiche und Nachweise erscheinen nur in der erzeugten Auditdokumentation.
- Berechnete Felder und Makro-Schaltflächen der Vorlagen (Summen, „Gesamt“, „Formulare erzeugen“) werden
  nicht ausgeführt. Feldergebnisse (REF/IF) aktualisiert Word beim Drucken oder mit ⌘A, dann fn+F9.
  Einfache Verweise (`REF Standard1`) aktualisiert die App selbst.
- `.doc` (altes Format) und `.docm` werden nur kopiert. In Word als `.docx` speichern, dann befüllbar.
- `ZAListe` wird als „ZA1, ZA2, …“ gebildet (Format in `config` → `dokumentvariablen` änderbar).

## Ablage der Daten

| Was | Wo |
|---|---|
| App-Datenbank (alle Audits, Einträge, Protokoll) | `~/Library/Application Support/Auditmanager/auditmanager.db` |
| Tägliche Datenbanksicherung (30 Tage) | `…/Auditmanager/sicherungen/datenbank/` |
| Eigene Einstellungen | `…/Auditmanager/config.json` |
| Auditdokumente | `<Audit-Ablage>/<Organisation>/<Jahr>_<Auditname>/` |
| Sicherungen vor jeder Word-Aktualisierung | `<Auditordner>/.auditmanager/sicherungen/` |
| Originale vor dem Ergänzen fremder Dokumente | `<Auditordner>/.auditmanager/originale/` |
| Kopie der App-Daten je Audit | `<Auditordner>/.auditmanager/audit.json` |
| Kopie eigener Abrechnungsbelege (optional) | `<Zusätzliche Ablage für Belege>/<Organisation>/<Jahr>_<Auditname>/` |

Alle Ordner stehen unter Einstellungen → **Ablageorte** (Ben, 19.12.2026): Audit-Ablage, Vorlagenordner,
zusätzliche Ablage für Belege (z. B. ein iCloud-Ordner) und Screenshot-Ordner. „Ordner wählen …“ öffnet den
Finder-Dialog, der Pfad ist auch direkt änderbar; beim Ändern werden keine Dateien verschoben. Eigene Belege der
Auditabrechnung werden beim Ablegen zusätzlich dorthin kopiert (nie überschrieben, gleiche Datei nicht doppelt;
Belege der Co-Auditoren nicht). Ältere Belege eines Audits kopiert „Jetzt kopieren“ im Reiter Auditabrechnung.

Hotelbelege (Ben, 21.12.2026): Je Hotelbeleg schaltet **Frühstück abziehen Ja/Nein** zwischen „abrechenbar ohne
Frühstück“ (Standard) und der vollen Originalrechnung um; der erkannte Frühstücksanteil bleibt gespeichert, die Wahl
bleibt auch bei „neu auslesen“ erhalten (`abrechnung.fruehstueck_anwenden`). Hat die Rechnung eine MwSt-Aufstellung,
werden die Steuersätze der Positionen daran angeglichen (`abrechnung.saetze_abgleichen`), z. B. Frühstücksessen 7 %
und Getränk 19 %, auch wenn die KI beides mit 19 % gelesen hat.

Daten verschiedener Audits werden nie vermischt: Jeder Datensatz trägt die Audit-ID, jede Anfrage
läuft über `/api/audits/<id>/…`, jeder Auditordner enthält `.auditmanager/audit-id`, und Einträge eines
anderen Audits werden abgewiesen.

## Entwicklung

```bash
pip install -r requirements.txt
python3 -m app.server            # http://127.0.0.1:8765
python3 -m unittest discover -s tests
```

Aufbau: `app/server.py` (HTTP/API), `app/audits.py` (Ablauf, Ordner, Synchronisierung),
`app/wordsync.py` (Word-Felder), `app/extract.py` (Quelldokumente), `app/report.py` (Bericht, NK-Formulare),
`app/static/` (Oberfläche), `config/default_config.json` (Felder, Pflichtfelder, Listen, Zuordnungen).

## Dokumente abwählen und Dokumente je Standard

- Nach dem Anlegen des Audits wirkt der Haken unter „⚙ Dokumente verwalten“ sofort: Haken setzen übernimmt die Vorlage in den Auditordner, Haken entfernen nimmt das Dokument nach Rückfrage wieder heraus. Die Datei wird **nicht endgültig gelöscht**, sondern nach `.auditmanager/entfernt/<Zeitpunkt>/` im Auditordner verschoben und kann von dort zurückgeholt werden. Ist das Dokument in Word geöffnet, passiert nichts.
- Einzelne Dateien lassen sich in der Dokumentliste über „Entfernen“ genauso herausnehmen.
- Vorlagen, deren Name einen Begriff aus `je_auditor_vorlagen` enthält (Standard: „Notizen“, „Notes“), werden je Auditor (Auditteamleiter, Auditteam 1–6) einmal angelegt, mit den Initialen am Ende: `A00F212 - Notizen_el_BH.docx`; das Feld „Auditor“ bekommt den Namen. Kommt ein Auditor hinzu, wird sein Exemplar beim nächsten Abgleich angelegt. Enthält die Vorlage die Tabelle „Kurze Zusammenfassung der Audit-Sessions“ (Audit Session ID | Beschreibung | Zusätzlich auditierte Anforderungen), füllt die App je Session des Auditplans (Zeilen mit Auditor) eine Zeile: ID „Tag.Nr“ (Stufe 1: „S1-Tag.Nr“), Datum/Uhrzeit/Thema/Ort/Kürzel und die Normforderungen; Sessions ohne den Auditor dieses Exemplars erhalten „Siehe Notizen <Kürzel>“.
- Vorlagen, deren Name einen Begriff aus `je_standard_vorlagen` enthält (Standard: „Freigabeprotokoll“), werden je eingetragenem Standard einmal angelegt: `A00F251 - Freigabeprotokoll_ISO 9001.docx`, `…_ISO 27001.docx`. Bei „Sonstiges“ wird der Name aus dem Ausgabestand genommen (z. B. „ISO 27017“).
- In jedem Exemplar erhalten Felder ohne Nummer (Standard, Stand, ZA, ZNR, VerAuditor, EMailVerAuditor, nNCA, nNCB …) die Werte des jeweiligen Standards.
- Wird später ein Standard ergänzt, legt die nächste Synchronisierung das fehlende Exemplar an. Wird ein Standard entfernt, bleibt dessen Exemplar unverändert liegen (Status „Standard nicht mehr im Audit“) und kann über „Entfernen“ herausgenommen werden.
- Eine ältere einzelne Kopie ohne Standard im Namen wird dem ersten Standard zugeordnet und entsprechend umbenannt.

## Reiterleiste in zwei Reihen, Arbeitsblätter

- Obere Reihe **Arbeitsblätter**: Stammdatenblatt, Auditplanung, Teilnehmer, Feststellungen (rechts: ⚙ Dokumente verwalten). Hier wird geplant und aufgezeichnet; die App trägt alles in die Dokumente ein.
- Untere Reihe **Dokumente**: je Word-Dokument ein Reiter mit Füllstand.
- **Auditplanung** (Logik wie die Excel-Planung): Ist laut Stammdatenblatt ein Stufe-1-Audit nötig („Stufe 1“ = Vor-Ort-Besuch, oder Zertifizierungsaudit ohne Auswahl), gibt es die Unterreiter **Stufe 1** (Termin Stufe 1 von/bis → „Auditplan-1“) und **Stufe 2** (Audit von/bis → „Auditplan-2“, `auditplan_zuordnung`). Normspalten je Standard (ISO 27001, IT-SiKat, ISO 27017 … per Haken wählbar, vorausgewählt nach den auditierten Standards; im Auditplan zu einer Spalte zusammengefasst), Auditoren je Zeile per Klick auf die Kürzel. Themen aus der rechten Leiste (`planung_themen`, aus der Excel übernommen) per Drag & Drop in die Audittage ziehen, Zeilen über ⠿ verschieben (auch zwischen Tagen). Beginn = Ende der Vorzeile, Ende = Beginn + Dauer; Normforderungen kommen aus der Themenliste für die auditierten Standards und lassen sich überschreiben. Tage außerhalb des Auditzeitraums, ohne Datum oder doppelt werden rot markiert und auch im Stammdatenblatt gemeldet. Zeilen lassen sich als **remote** markieren (im Auditplan „Ort (remote)“). Unterreiter **Übersicht** (Dashboard, Stufe 1 und 2 gemeinsam): Auditzeit, Vor-/Nachbereitung und Gesamtzeit geplant gegen beauftragt (Felder `Beauftragt_Audit{i}/S1{i}/VN{i}/Gruppe{i}` je Standard, beim Einlesen der Beauftragung aus den Positionen übernommen; in einer Position zusammengefasste Standards teilen sich die Stunden; Summe und max. Remote-Stunden je Standard), Remote-Anteil gegen Maximum (`RemoteAnteilMax`, Standard 30 %), Zeiten je Auditor mit V/N-Verteilung (manuell, nach Anteil oder gleichmäßig; Stundenaufteilung = Plan + V/N) und eine Matrix, wie viel Prozent jeder Auditor ohne den jeweils anderen bzw. allein auditiert. Jeder Tag wird eine eigene Plan-Tabelle „Audittag (Datum)“ im Auditplan. **Prüfung Auditplan** (Gesamtübersicht, TNC und DQS, je Stufe): grüne/rote Lampe für die sieben Kriterien des DQS-Prüfprotokolls „Auditplan“ – Gesamtzeit = beauftragte PT, max. 10 h je Auditor und Tag, bei mehreren Auditoren max. 50 % gemeinsam (Auditorenstunden), erster/letzter Audittag = Zeitraum im Stammdatenblatt, „Auditorenabstimmung“ max. 10 % des Tages, „Vorbereitung der Abschlussbesprechung“ max. 10 % der Auditzeit, Pausen/Reisen nicht anrechenbar (bei TNC: ohne Auditor). Grau = nicht prüfbar (z. B. keine Beauftragung). Die Lampe steht auch am Reiter Gesamtübersicht; „✓ Auditplanung abgeschlossen“ fragt bei roter Lampe nach.
- **Teilnehmer**: Name und Funktion → Teilnehmerliste (Unterschriftsspalten bleiben leer); stehen in der Planung als Gesprächspartner zur Auswahl.
- Wurde eine dieser Tabellen in Word geändert, wird nichts überschrieben, sondern unter „Dokumente verwalten“ zur Prüfung angeboten.

## Feststellungen: Vorschlag für Bereich und Normbezug

- Beim Schreiben einer Feststellung sucht die App im Text (Sachverhalt, Nachweis) nach Stichworten und schlägt für **jeden auditierten Standard** das betroffene Kapitel bzw. die Anhang-A-Maßnahme vor, z. B. „ISO 9001 8.4; ISO 27001 A.5.19“, sowie den Bereich (zuerst aus der Auditplanung, sonst aus einer Bereichsliste).
- Leere Felder werden automatisch vorbelegt; je Standard kann eine Alternative oder „nicht betroffen“ gewählt werden. Von Hand Eingetragenes wird nicht überschrieben.
- Rein lokal (`app/normkatalog.py`, Stichwortkatalog für die Harmonized Structure, standardspezifische Kapitel von ISO 9001/14001/45001/50001/27001 und Anhang A der ISO/IEC 27001:2022) – kein KI-Dienst, keine Daten verlassen den Mac.
- Eigene Stichworte: `normkatalog_ergaenzung` in der Konfiguration, z. B. `{"ISO 9001": {"8.5.1": ["spritzguss"]}, "Bereiche": {"Werkzeugbau": ["werkzeug"]}}`.
- Ein Normbezug mit mehreren Standards wird in der Ergebnistabelle je Standardspalte dem jeweiligen Kapitel zugeordnet.

## Feststellung löschen

- Wird eine Nichtkonformität gelöscht oder auf eine andere Einstufung geändert, entfernt die App das zugehörige NC-Dokument aus dem Auditordner (wiederherstellbar in `.auditmanager/entfernt/<Zeitpunkt>/`), der Reiter verschwindet, und Bericht, Ergebnistabelle, NC-Anzahl und die übrigen NC-Dokumente werden aktualisiert. Mit der Feststellung verknüpfte Maßnahmen werden mitgelöscht.
- Ist das NC-Dokument in Word geöffnet, wird nichts gelöscht.
- NC-Dokumente ohne zugehörige Feststellung (Altbestand) werden beim nächsten Abgleich ebenso entfernt.
- Die Nummern der übrigen NC-Dokumente bleiben unverändert.

## Arbeitsblatt „Meine Notizen“

Eigene Aufzeichnungen je Session des Auditplans (links die Sessions, „nur meine Sessions“ filtert nach dem Kürzel bei „Ich bin“):

- **Auditnotizen** (Freitext) und **eingesehene Dokumente** je Session, automatisch gespeichert.
- **Screenshots** per Drag & Drop, Klick oder ⌘V; je Screenshot ein Thema und die Session (änderbar).
- **Transkripte**: allgemeine Ablage oben (.txt, .md, .docx, .pdf, .vtt, .srt, .json; mehrere Dateien), keiner Session fest zugeordnet.
- **Auswerten**: mit KI werden die Inhalte thematisch den Sessions zugeordnet; je Session entsteht eine neutrale Notiz (eigener Block unter den Auditnotizen, einzeln entfernbar; erneutes Auswerten ersetzt sie), eingesehene Dokumente werden ergänzt, mögliche Feststellungen bekommen ihre Session. Ohne KI nur mögliche Feststellungen per Stichwortsuche („nicht“, „fehlt“, „veraltet“ …).
- **Ins Word-Dokument**: Auditnotizen, Transkript-Auswertungen und eingesehene Dokumente einer Session stehen in der Session-Tabelle des eigenen Notizen-Exemplars (Spalte Beschreibung, unter der Zeile aus dem Auditplan); nur im Exemplar von „Ich bin“.
- **Mögliche Feststellungen** rechts: Einstufung ändern, Text/Normbezug bearbeiten, ✕ löschen, **✓ Validieren** = als echte Feststellung übernehmen (fließt sofort in Auditbericht/NC-Dokument).
- **Audittrail dieser Session** (gelber Kasten über den Auditnotizen): offene Prüfpunkte und Fragen der Session zum Abhaken; der Haken „erledigte ausblenden“ (standardmäßig an) blendet Abgehaktes aus.
- **🧭 Audittrail** (Knopf oben): zeigt den ganzen Audittrail mit allen Bearbeitungsmöglichkeiten als Leiste rechts neben den Notizen (Breite am linken Rand ziehbar, springt zur gewählten Session, bleibt offen bis ✕). Änderungen dort wirken sofort im Reiter „Audittrail“ und im gelben Kasten.
- **Konsolidieren**: Vorschlag zum Zusammenfassen ähnlicher Feststellungen und (nur mit KI) zum Umsortieren der Notizen; übernommen wird erst nach Bestätigung, frühere Fassungen bleiben gespeichert.

Alles bleibt lokal unter `<Datenordner>/eigene/<Audit-ID>/`; Löschen verschiebt Dateien nach `…/entfernt/`.
KI: je Einsatzfall (Prompt) auf der Seite „Prompts“ wählbar (`ki_auswahl`: `lokal` = Ollama, Voreinstellung `gemma4:26b`; `claude` = Anthropic-API, Modell `claude-opus-5-5`; `aus`). Voreinstellung überall lokal; bei „Claude“ gehen nur die Inhalte dieses Einsatzfalls an Anthropic. Anmeldung: `ant auth login` oder API-Schlüssel (wird nur im Datenordner gespeichert, Datei `anthropic_api_key`, Rechte 600).


### Screenshots im Auditordner

- Jeder Screenshot in „Meine Notizen“ wird zusätzlich im Auditordner unter `Screenshots/` abgelegt (Ordner wird angelegt),
  Name `JJJJ_MM_TT_<Thema>.png` (ohne Thema: Thema der Session, sonst `Screenshot HH.MM`). Thema ändern = Kopie umbenennen,
  Löschen = Kopie nach `.auditmanager/entfernt/`.
- Mit macOS (⌘⇧3/4/5) gespeicherte Screenshots übernimmt die App automatisch in das gerade geöffnete Audit
  (Session: die in „Meine Notizen“ gewählte, sonst die laut Auditplan gerade laufende). Das Original bleibt liegen.
  Ordner = macOS-Einstellung (`defaults read com.apple.screencapture location`, sonst Schreibtisch);
  `screenshot_ordner` / `screenshots_uebernehmen` in der Konfiguration.

## Prompts für die KI (Startseite → „Prompts“)
Gelten für alle Audits: Grundhaltung, je Einstufung ein Prompt für „✨ Mit KI formulieren“ bei Feststellungen
(„Mein Text“ → KI-angepasster Sachverhalt, der in die Dokumente geht), „✨ Neutral formulieren“ für eigene Auditnotizen,
Transkript-Auswertung und Konsolidieren. Ein leeres Feld setzt die Voreinstellung wieder ein. Je Prompt wird gewählt,
welche KI ihn ausführt (lokal, Claude oder keine); dort stehen auch Ollama-Modell und Claude-Schlüssel.


## BNetzA-Dokumente (Vorjahresdokumente übernehmen)

Arbeitsblatt „BNetzA-Dokumente“ (erscheint nach dem Anlegen des Auditordners). Erkannt werden Dokumente im Auditordner,
deren Name „Assets“, „Betriebsst…“ oder „27019“ enthält (anpassbar über `bnetza_dokumente` in der Konfiguration).

- Je Dokument ein Ablagefeld für alte Dokumente (.docx; .doc/.rtf/.odt werden mit LibreOffice oder macOS-`textutil`
  in eine Lesekopie umgewandelt; **PDF**: Tabellen und Bilder werden mit pdfplumber ausgelesen – seitenübergreifende
  Tabellen, wiederholte Kopfzeilen und Vorlagentext werden erkannt, nur ausgefüllte Inhalte werden übertragen.
  Gescannte PDFs ohne Text brauchen vorher eine Texterkennung). Die alten Dateien liegen unter `<Datenordner>/bnetza/<Audit>/` und bleiben unverändert.
- **Prüfen** spielt die Übertragung durch, ohne zu schreiben, und zeigt Hinweise (z. B. „Stand“ älter als 12 Monate,
  geänderte Jahreszahlen, Spalte des aktuellen Audits, nicht zuordenbare Zeilen).
- **In neues Dokument übertragen** sichert das neue Dokument (`.auditmanager/sicherungen/…`) und überträgt:
  Tabellen über ihre Kopfzeilen; beschriftete Zeilen (Abschnitte, Kapitel) als Anker; alte Datenzeilen in die leeren
  Zeilen des passenden Abschnitts (fehlende Zeilen werden ergänzt); Bilder; Platzhalter „… hier einfügen“ werden ersetzt.
  Texte der neuen Vorlage bleiben immer erhalten (Abweichungen stehen im Bericht). Bearbeitung: Datum = heute,
  Bearbeiter = Auditleiter. Bewertungen (Spalte „B*“ der 27019-Liste) nur auf Wunsch.

KI-Zuordnung: Was die feste Zuordnung (Tabellen, Abschnitte, Spaltenköpfe, Beschriftungen) nicht unterbringt, ordnet die
für „BNetzA: Zuordnung alt → neu“ gewählte KI zu. Ein 27019-Fragebogen nach älterer Fassung (dreistufige Nummern wie
A.9.2.1) wird per KI („BNetzA: 27019 ältere Fassung“) auf die 2024er Liste abgebildet. Die KI schreibt nur in leere Zellen
bzw. unter wiederholte Beschriftungen („Remark/Anm“), nie in Vorlagentext oder Kopfzeilen; KI-Einträge sind im Bericht
markiert. Die KI-Antwort aus „Prüfen“ wird für „Übertragen“ wiederverwendet. Falsch abgelegte Dokumente (andere
Formularnummer A50-…, anderer Dokumenttyp) werden gemeldet und können per Knopf verschoben werden.

## PDF erzeugen
Jede Dokumentseite hat den Knopf „PDF erzeugen“ (`app/pdfexport.py`). Die PDF landet neben dem Word-Dokument im
Auditordner. Liegt dort schon eine PDF gleichen Namens, fragt die App immer: „Überschreiben“ (alte PDF wird vorher unter
`.auditmanager/sicherungen` gesichert) oder „Beide behalten“ (`Name (2).pdf`). Umwandlung mit Microsoft Word per
AppleScript (beim ersten Mal fragt macOS nach der Erlaubnis, Word zu steuern), sonst mit LibreOffice.

## Auditplan Creator (Ben, 19.12.2026)

Auf den Seiten **Stufe 1** und **Stufe 2** (bzw. „Auditplan“) der Auditplanung öffnet **🧭 Auditplan Creator** ein Fenster
für diese Stufe (`app/plancreator.py`, `app/static/plancreator.js`; Ben 19.12.2026: nicht in der Gesamtübersicht):

- **Audittage anhaken** (alle Tage des Zeitraums der Stufe; die Auswahl gilt auch in der Gesamtübersicht).
- **Verfügbarkeit je Auditor und Tag** (Haken je Kürzel, Vorgabe alle): an einem Tag planen nur die verfügbaren Auditoren
  (parallele Sessions, gemeinsame Rahmensessions, Auditorenzeit nur bei mehr als einem).
- **Tagesbeginn und Tagesende je Audittag** (Vorgabe 09:00–17:30, „Für alle Tage übernehmen“), Fahrzeit zwischen Standorten (Vorgabe 30 min).
- **Auditzeit je Standort, aufgeteilt nach Standard** – vorbelegt aus der Standortliste (Kalkulation) und auf halbe Stunden
  gerundet. Die Summe je Standard bleibt bei der beauftragten Auditzeit: wird ein Standort aufgerundet (16,88 h → 17 h),
  wird dort abgerundet, wo das Aufrunden am wenigsten begründet war. Was übrig bleibt (bzw. zu viel ist), steht als
  **Restsumme** da und wird per Drag & Drop auf einen oder mehrere Standorte gezogen; ein Fenster fragt die Stunden ab.
  Positionen ohne Standard (z. B. BSI-KritisV) bilden eine eigene Spalte, deren Zeit komplett als Rest erscheint.
- Der Plan beginnt **immer am Hauptstandort**; die weiteren Standorte folgen nach Nähe der Postleitzahl (mit ↑/↓ änderbar).
  Rahmen wie beim Auditplanvorschlag, Rahmensessions zählen zum Standort, an dem sie stattfinden; am ersten Termin eines
  weiteren Standorts eine „Begehung Standort …“; Fahrten (nicht anrechenbar) bei Standortwechsel am selben Tag.
  Reicht die Auditzeit nicht für die eingestellten Zeitfenster, enden alle Tage gleichmäßig früher; reicht sie nicht
  aus, wird das Tagesende des letzten Tages überschritten (Hinweis). Auf der Seite Stufe 1 wird nur Stufe 1 geplant, komplett am Hauptstandort.
- **Stufe 1** (Ben, 20.12.2026, `app/stufe1.py`): Immer eingeplant werden die Ziele des Stufe-1-Audits nach ISO/IEC 17021-1:2015,
  9.3.1.2.2 a)–g) mit den ISMS-Vorgaben der ISO/IEC 27006-1 (Dokumentation, Status/Verständnis, Anwendungsbereich/Standorte/
  rechtliche Anforderungen, Standortgegebenheiten und Bereitschaft, internes Audit und Managementbewertung, Planung von
  Stufe 2), je als Session mit Normbezug. Dazu ergänzende Themen für genau dieses Unternehmen (KI-Einsatzfall
  `planung_stufe1` mit Stammdaten, Standorten und dem Unternehmensprofil aus der Recherche im Audittrail; ohne KI Regeln aus
  den Stammdaten), per Haken wählbar. Fehlt die Recherche zum Unternehmen, startet sie beim Öffnen automatisch.
- **„Klärung offener Punkte“ höchstens einmal im ganzen Plan** (Ben, 20.12.2026). Die Sessionlänge wird so gewählt, dass
  die Themen bis zum Ende reichen; gehen sie vorher aus, plant der Creator mit längeren Sessions neu (bis 4 h), solange kein
  Thema herausfällt. Bleibt dann noch Zeit, verlängert sie die Themen davor (auch über die Pause hinweg); eine weitere
  Zeile heißt „Vertiefung: <Thema>“. Gilt auch für „Auditplanung erstellen“ (`plancreator.einmal_klaerung`).
- Hat ein als verfügbar angehakter Auditor in einer Stufe keine Auditzeit, nennt der Creator das im Hinweis (nicht angehakt = nicht dabei, kein Hinweis).
- **Remote und Dokumentenprüfung je Audittag** (Ben, 20.12.2026). Remote: alle Sessions des Tages remote, keine Fahrten
  und Begehungen. Dokumentenprüfung (`app/dokpruefung.py`): der Kunde schickt Dokumente, die geprüft werden. An diesen Tagen
  stehen nur Prüfsessions „Dokumentenprüfung: <Thema>“ (remote, ohne Abstimmung/Eröffnung/Abschluss) – zuerst Risiko- und
  Asset-Management, dann die Themen, für die ISO 27001 dokumentierte Information fordert (4.3, 5.2, 6.1.2/6.1.3, 6.2, 7.2,
  7.5, 8.1–8.3, 9.1–9.3, 10.2 sowie Leitlinien, Inventar, Verfahren, Lieferantenverträge, Notfall- und Rechtsnachweise aus
  Anhang A). Fehlen solche Themen in der Themen-/Prozessliste (z. B. DQS-Prozesse ohne Normbezug), werden weitere
  Prüfthemen ergänzt (SoA, Rollen, Klassifizierung, Krypto, Datensicherung, Schwachstellen …), aber nur, wenn kein Thema
  der Liste dieselben Normstellen abdeckt. Diese Themen kommen an den Tagen vor Ort nicht noch einmal vor; die Zeit wird
  vom Hauptstandort abgezogen. Ben: „Es soll nichts frei bleiben“ – die Dokumentenprüfungstage werden voll geplant
  (vor Ort bleiben mindestens rund 3 h je Auditor und Tag), was an die Tage vor Ort nicht passt, nimmt die
  Dokumentenprüfung zusätzlich auf; nur wenn die beauftragte Zeit kleiner ist als alle Fenster, enden Tage früher (Hinweis). Allgemein gilt: kein fachliches Thema steht zweimal im Plan (`plancreator.einmal_klaerung`).
- **Managementrahmen zuerst und gemeinsam** (Ben, 20.12.2026): Themen aus ISO 27001 Kapitel 4–10 (Normbezug der
  Themenliste, sonst Name: Kontext, Führung, Leitlinie, Ziele, Risiko, Kompetenz, Lenkung, Überwachung, internes Audit,
  Managementbewertung, Verbesserung …) stehen am Anfang und werden vom ganzen Team in einer Session auditiert
  (`plancreator.ist_managementrahmen`). Getrennt (parallel je Auditor) wird nur bei den übrigen Themen (Technik,
  Personal, Einkauf …). Die Zeit der Dokumentenprüfung wird anteilig von allen Standorten abgezogen.
- **Prüfung Auditplan im Creator** (Ben, 20.12.2026): Der Creator hält die 7 Kriterien der Lampen in der Gesamtübersicht
  ein – Zeitfenster über 10 h Auditzeit werden auf 10 h begrenzt, bei mehr als 50 % gemeinsamer Zeit werden weniger
  Themen des Managementrahmens gemeinsam geplant, die „Auditorenzeit“ wird an kurzen Tagen auf 10 % des Tages gekürzt
  (Rest an die Session davor), Pause/Fahrt sind nicht anrechenbar. Im Fenster zeigt „Prüfung Auditplan“ vorab, ob die
  angehakten Tage zum Auditzeitraum passen; nach dem Erstellen meldet `plancreator.pruefung` jedes rote Kriterium.
- **Nur Prozesse der Liste, Themen zusammenfassen** (Ben, 20.12.2026): Jede fachliche Session enthält Prozesse/Themen
  der Liste – keine Lückenfüller („Vertiefung“, „Stichproben“, „Klärung offener Punkte“), stattdessen werden Sessions
  verlängert oder der Auditor kommt zur parallelen Session dazu (`plancreator.nur_prozesse`). Eine Zeile kann eine
  Zusammenfassung vorn haben (`oberthema`, z. B. „Begehung Standort …“, „Dokumentenprüfung“) und darunter einen oder
  mehrere Prozesse (einer je Zeile in `prozess`); Dokumente, DQS-Export und Notizen zeigen das über
  `planung.thema_text`. Im DQS-Plan: Knopf „＋ Zusammenfassung“ in der Spalte Thema/Prozess. Jede Begehung bekommt einen
  passenden Prozess (vorab zurückgelegt), die Dokumentenprüfung nur Prozesse der Liste (anteilig, mind. einer je Tag).
- **DQS-Excel-Export** (Ben, 21.12.2026): mehrere Auditoren einer Zeile in der Auditorenspalte durch „;“ getrennt (wie in DQS-Beispielplänen),
  mehrere Themen durch „;“; bei einer Zusammenfassung zuerst das Hauptthema, dann die Unterthemen – eine Zeile, keine
  eigenen Zeilen je Unterthema. Die Prüfregeln der Vorlage für Thema und Auditor melden dabei keinen Fehler.
- **Audittag-Reiter nach Kalenderwoche** (Ben, 20.12.2026): „KW 9“ und dahinter die Tage dieser Woche.
- **Prozessnummern** (z. B. „P13“) stehen nie im Auditplan, in Notizen oder Exporten – nur im Reiter „Managementsystem
  und Prozesse“, wo sie gepflegt werden. Beim Erstellen und beim Lesen älterer Pläne werden sie aus dem Thema genommen
  und intern in `prozess_nr` gehalten (`planung.ohne_prozessnummer`).
- Einstellungen bleiben im Audit gespeichert (`planungsinfo.creator`). Eine vorhandene Planung wird nur nach Rückfrage ersetzt
  und aufbewahrt.

### Regel: Spalte „Standort“ = Anschrift, umbrochen auf 20 Zeichen (Ben, 20.12.2026)

Gilt im ganzen Auditmanager (TNC-Spalte „Ort/Standort“, DQS-Spalte „Standort“, Word-Auditplan):

- In die Spalte **Standort** kommt die **Anschrift** des Standorts, nicht die Firmierung – Straße, PLZ Ort (Land nur
  außerhalb Deutschlands), jede Angabe auf eigener Zeile und **je Zeile höchstens 20 Zeichen** (Zeilenumbruch nach Wörtern;
  `standorte.adresse_umbrochen`, Breite `standorte.SPALTENBREITE`). Beispiel: „Im Tal 2⏎78176 Blumberg“.
- Wer füllt sie: Auditplan Creator (je Standort), Auditplanvorschlag und jede neu eingefügte Zeile (Hauptstandort). In der
  Tabelle ist das Feld mehrzeilig und zeigt alle Zeilen (auch in Audittagen, die erst beim Wechsel des Reiters sichtbar werden); „▾ Standort“ setzt die Anschrift eines Standorts aus der Standortliste ein (★ = Hauptstandort).
- **DQS-Excel-Export:** Der DQS Audit-Manager erwartet „AZ-Ort“ aus seiner Auswahlliste. Die Anschrift wird beim Export auf den
  passenden Eintrag zurückgeführt (`dqs_zeitplan.az_ort`; Hauptstandort = DQS-AZ-Ort des Sitzes, weitere Standorte über ihr AZ).
- Wo der Standort in Fließtext steht (Notizen-Kopf, Remote-Anteil), wird die Anschrift einzeilig mit Komma geschrieben.

## Themenleiste der Auditplanung pflegen, neue Prüfgrundlagen

- **Umsortieren:** Themen rechts in der Leiste per Drag & Drop auf ein anderes Thema ziehen (Markierung oben/unten zeigt die
  Einfügestelle). Zwischen „Ablauf“ und „Fachliche Themen“ verschieben fragt nach. Ziehen in einen Audittag plant das Thema wie bisher ein.
- **„+“** legt ein neues Thema an, **✎** (beim Überfahren) bearbeitet oder löscht eines: Name, Art, Dauer, Unterpunkte, allgemeiner
  Normbezug und die Normverknüpfungen je Normspalte. Die Liste gilt für alle Audits (config `planung_themen`); gelöschte
  Voreinstellungen merkt sich die App (`planung_themen_entfernt`), damit sie nach einem Update nicht zurückkommen.
- **Neue Prüfgrundlage** (Norm, B3S, BSI-Dokument … als PDF, Word, Excel oder Text) ins Ablagefeld unten ziehen. Die KI
  (Einsatzfall „Neue Prüfgrundlage den ISO-27001-Controls zuordnen“, Auswahl auf der Seite „Prompts“) liest die Anforderungen und
  ordnet sie den Kapiteln/Controls der ISO/IEC 27001:2022 und den Themen zu. In der Vorschau lässt sich alles korrigieren; erst
  „Übernehmen“ speichert. Danach ist das Kürzel eine weitere Normspalte; die Themen erhalten die Anforderungen über gemeinsame
  ISO-27001-Controls. Anforderungen ohne Entsprechung werden eigene Controls – im gewählten Thema oder in einem neuen Thema
  „Kürzel – weitere Anforderungen“. Gespeichert werden nur Kennung, Kurztitel und Zuordnung (config `pruefgrundlagen`), nicht der Normtext.

## Arbeitsblatt „Auditzusammenfassung“

- Zeigt alle Freitextstellen der Auditdokumente, an denen eine Zusammenfassung geschrieben wird – z. B. im Auditbericht
  „Firmenprofil“ und „Zusammenfassung“. Erkannt werden sie allgemein: nicht geschützte Formularabschnitte mit
  ausgeblendeten Ausfüllhinweisen oder dem Platzhalter „<Beliebig bearbeitbarer Text>“ (neue Vorlagen mit diesem Aufbau
  erscheinen automatisch). Die Ausfüllhinweise der Vorlage sind aufklappbar.
- „✨ Mit KI formulieren“: Entwurf aus Stammdaten, Feststellungen, Notizen je Session und deinen Stichpunkten.
  Prompt und KI je Stelle auf der Seite „Prompts“ (Gruppe „Auditzusammenfassung“). Erst „Ins Dokument übernehmen“
  schreibt (Sicherung vorher; wurde der Text inzwischen in Word geändert, wird nichts überschrieben).
- Rechts: offene Stellen – leere Texte, leere Felder je Dokument (mit Link zum Dokument) und offene Word-Abweichungen.
- „Workflow-Doku erzeugen“: alle Dokumente außer den Freigabeprotokollen als PDF in den Ordner „<Jahr>_<Organisation>“
  im Auditordner. Liegen dort schon PDFs gleichen Namens, fragt die App: überschreiben (alte gesichert) oder beide behalten.


## DQS: Bewertung des Managementsystems und ISO-27001-Checkliste (Ben, 18.12.2026)

- Reiter **„Bewertung des Managementsystems“** (nur DQS): ein Feld je Normenpunkt bzw. Thema (4.1 … 10.2, Allgemeine Bemerkungen, Klimawandel …) mit 📋 Kopieren; „Alle kopieren“ mit Normenpunkt als Überschrift. Themen = deine Standardtexte
  (Textbausteine unter Einstellungen, dieselben wie in der TNC-Auditzusammenfassung; Bedingungen über 8 h, IT-SiKat,
  Remote, Multisite, Schicht). Ändern sich Notizen/Transkripte/Feststellungen, wird der Text nach 90 s neu erzeugt:
  ohne Spezifisches bleibt der Standardtext, sonst individualisiert die KI ihn (Einsatzfall `dqs_bewertung`). Selbst
  geänderte Felder bleiben, eine neue Fassung erscheint darunter als Vorschlag. Je Feld Status und n.A./einbeziehen.
- Reiter **„ISO 27001-Checkliste“** in der Dokumentenreihe (nur DQS): Die Excel-Vorlage „ISMS_F003 … ISO 27001.xlsx“ im
  DQS-Vorlagenordner wird für jedes DQS-Audit angelegt. Gefüllt werden Kopf (AZ, Unternehmen, Auditor, Monat, Jahr,
  Sprache) und je Control Referenz Dokumente (eingesehene Dokumente), Audit Nachweise (Notizen der Sessions mit dem Control
  im Normbezug; mit KI `dqs_checkliste` als kurze Aussage), Bewertung in der Spalte der Auditart (checked; Feststellungen
  NC A → NC1, NC B → nc2, VP/IS → OFI, positiv → str; Stufe-1-Sessions in „Stufe 1“) und Verbesserungen/Maßnahmen.
  Rechts Grün/Rot-Lampe mit allen offenen Pflichtfeldern (Pflicht laut Prüfplan der Vorlage), Klick springt zum Feld.
  Eigene Eingaben gehen vor; in Excel geänderte Werte werden nie still überschrieben.


## DQS: Auditierte Themen (Ben, 18.12.2026)

- Reiter **„Auditierte Themen“** (nur DQS, rechts neben „Bewertung des Managementsystems“): je Prozess aus „Managementsystem und seine Prozesse“ (K01–K04, P01–P14, Sonderprozesse) ein Kasten mit eigenem Text – nur aus Sessions der Stufe 2 (Ben, 18.12.2026). Sessions gehören über ihren Normbezug zu den Prozessen; Sätze und Dokumente einer Session werden auf ihre Prozesse verteilt (nichts kopiert), Prozesse ohne eigene Session bekommen eindeutig passende Sätze aus den übrigen Stufe-2-Notizen. Gruppe: Managementprozesse (K) bzw. Betriebsprozesse (P). Alle Felder des DQS-Formulars „Eintrag bearbeiten“, jedes mit 📋, dazu „📋 Alle Felder“.
- Felder: Thema/Prozess · Gruppe · Auditiert (Ja, sobald Notizen da sind) · Auditdetails (ein neutraler, auf das Audit bezogener Absatz; KI-Einsatzfall `dqs_themen`, ohne KI aus den Notizen) · Eigentümer (Eigner des Prozesses, sonst Gesprächspartner) · Referenzdokumente (**nur mit Versionsstand und Datum**) · Anforderungen (aus dem Prozess, IT-SiKat bei 1a/1b, in den Notizen genannte Gesetze/Verträge; sonst Normbezug).
- Aktualisiert sich mit den Notizen (gleicher Hintergrundlauf wie Bewertung/Checkliste). Selbst geänderte Felder bleiben; eine neue automatische Fassung erscheint als Vorschlag. Fehlende Felder sind rot markiert („nur unvollständige“ filtert).
## Audittrail: Vorherige Audits (Ben, 18.12.2026)

Im Dashboard des Reiters „Audittrail“ gibt es die Ablage **Vorherige Audits**. Dort wird ein ganzer Ordner mit den
Unterlagen eines früheren Audits abgelegt (hineinziehen oder klicken und Ordner wählen). Die App fragt nach dem
Auditjahr (Vorschlag aus dem Ordnernamen), denn auch ältere Jahre können abgelegt werden.

- Ablage: Die Dateien kommen in den Datenordner und – sobald es ihn gibt – in den Auditordner unter
  `Vorherige Audits/<Jahr>/…` (Unterordner bleiben erhalten, nichts wird überschrieben, bytegleiche Dateien entfallen).
  Dieser Ordner gehört nicht zu den Dokumenten des aktuellen Audits (kein Abgleich, keine Abrechnungsvorlage daraus).
- Analyse (Einsatzfall `audittrail_vorherige`): Jede lesbare Unterlage (PDF, Word, Excel, Text …) wird mit nummerierten
  Absätzen ausgewertet. Ergebnis sind offene Prüfpunkte (NC verifizieren, VP/Empfehlungen nachfragen, angekündigte
  Maßnahmen, Veränderungen) und Inkonsistenzen zu den aktuellen Stammdaten, mit Fundstelle, Normbezug und Frage, in der
  passenden Session (Kennzeichen „📁 Audit <Jahr>“). Ohne KI: Textstellen zu Nichtkonformitäten, Verbesserungspotenzialen
  und Empfehlungen.
- Änderungen seit dem Audit (Einsatzfall `audittrail_aenderungen`, mit Claude und 🌐 auch per Internetrecherche):
  gesetzliche, normative und sonstige Änderungen werden Fragen in der passenden Session (Kennzeichen „§ Änderung seit
  <Jahr>“). Ohne KI gilt ein kleiner Katalog der App (ergänzbar in der Konfiguration unter `regelwerk_aenderungen`).
- „Erneut analysieren“ ersetzt nur unbearbeitete Punkte; abgehakte, umgewandelte und bearbeitete bleiben. 🗑 nimmt
  das Jahr aus dem Audittrail, die Kopie im Auditordner bleibt.

## Claude über das Claude-Abo

Auf der Seite „Prompts“ wählst du je Einsatzfall „Lokale KI“, „Claude“ oder „Keine KI“. „Claude“ läuft standardmäßig über
die lokal installierte Claude-Code-CLI (`claude -p`) mit deinem Claude-Abo (Pro/Max) – keine separaten API-Kosten:

1. Claude Code installieren: `curl -fsSL https://claude.ai/install.sh | bash`
2. Einmal `claude` im Terminal starten und mit dem Claude-Konto anmelden.

Die App ruft die CLI ohne Werkzeuge, ohne Sitzungsspeicherung und in einem leeren Ordner auf und entfernt einen evtl.
gesetzten `ANTHROPIC_API_KEY`, damit sicher das Abo genutzt wird. Rückfall: „API-Schlüssel“ (separat abgerechnet).

## Chat zum Audit (Knopf „💬 Chat“)

In jedem geöffneten Audit öffnet „💬 Chat“ oben rechts ein Fenster unten rechts. Dort lassen sich Fragen zum Audit
stellen, z. B. „Prüfe die Auditdaten auf Inkonsistenzen“. Die KI (Seite „Prompts“ → „Chat zum Audit“: lokale KI,
Claude oder keine) bekommt Stammdaten, Prüfergebnis, Kalkulation, Auditplanung, Teilnehmer, Feststellungen, offene
Klärungen aus dem Dokumentenimport und gekürzte Notizen dieses Audits (`app/chat.py`). Private Kommunikation bleibt wie
überall außen vor. Der Chat ändert nichts: Korrekturen an Stammdatenfeldern erscheinen nur als Vorschlag und werden erst
mit „Übernehmen“ gespeichert (mit „↶ Rückgängig“). Der Verlauf bleibt lokal im Browser, je Audit; „Leeren“ löscht ihn.

### Befehle im Chat (Ben, 18.12.2026)

Der Chat führt auch Befehle aus. Die KI erkennt den Befehl, die App zeigt eine Vorschau („⚡ …“), geändert wird erst mit
„Ausführen“ (mit „↶ Rückgängig“; was sich seit der Vorschau geändert hat, bleibt unberührt). `app/chat_befehle.py`:
- **Auditplanung befüllen**, z. B. „Trage in jede Session Bereich/Abteilung … und Teilnehmer … ein, außer Mittagspause
  und Auditorenzeit“ (Felder Bereich/Abteilung, Teilnehmer/Gesprächspartner, Standort; ersetzen oder ergänzen).
- **Dokumente den DQS-Prozessen zuordnen**, z. B. „Übernimm die Dokumente in Managementsystem und Prozesse“: Jedes
  Audittrail-Dokument, jeder Screenshot (Texterkennung) und die Notizen gehen einzeln an die KI (Einsatzfall
  „chat_prozessdokumente“). Eingetragen werden nur Dokumente mit Version und/oder Freigabedatum, als
  „Name (Version …, Freigabe TT.MM.JJJJ)“ in „Referenzdokumente“; bei mehreren Fassungen gilt die neueste. Der Eigner der
  Dokumente wird Eigner des Prozesses, wenn dort noch nichts steht.
  Danach folgt ein Abgleich über alle Prozesse (Einsatzfall „chat_prozesse_abgleich“, Ben 18.12.2026): Jeder Prozess
  ohne Eigner bekommt einen Verantwortlichen (KI anhand Teilnehmer mit Funktion, Audit-Sessions und Dokument-Eignern;
  ohne Treffer Teilnehmer der Session zum Thema, dann Funktion nach Fachgebiet, dann ISB bzw. Geschäftsführung), und
  jedes Dokument wird geprüft, zu welchen Prozessen es noch passt. Die Begründung steht in der Vorschau; vorhandene
  Eigner bleiben.
- **Stammdaten setzen**.

