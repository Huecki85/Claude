# Hinweise für Coding-Agenten

- Sprache der Oberfläche, Meldungen und Dokumentation: Deutsch. Datumsanzeige TT.MM.JJJJ, intern ISO.
- Python ≥ 3.9 (macOS-Systempython). Keine Syntax neuer als 3.9 zur Laufzeit; nur Abhängigkeiten aus `requirements.txt`.
- Frontend ohne Build und ohne externe Bibliotheken (`app/static`).
- Sicherheitsregeln, die nicht aufgeweicht werden dürfen:
  - Server bindet nur an 127.0.0.1; schreibende Anfragen brauchen den Header `X-Auditmanager: 1`.
  - Vorlagen/Originale nie verändern; im Auditordner nie still überschreiben (Kopie mit `open(..., "xb")`).
  - Vor jedem Schreiben in ein bestehendes Word-Dokument `wordsync.backup_file` aufrufen.
  - Word-Änderungen nie still übernehmen – immer über die `pending`-Tabelle zur Entscheidung anbieten.
  - Jede Abfrage/Änderung filtert nach `audit_id`.
  - Auditordner erst nach Bestätigung (`phase == "bestaetigt"`, unveränderter `confirmed_hash`) anlegen.
- Word-Zuordnung ausschließlich über Formularfeld-Namen, Dokumentvariablen, Inhaltssteuerelement-Tags
  oder `{{Platzhalter}}` – keine Ersetzung beliebiger Textstellen. Ausnahmen, jeweils an ihrer Kopfzeile erkannt:
  die Tabellen VP/PA/Anm/IS im Auditbericht (`app/bericht.py`, `config` → `bericht_tabellen`) sowie die
  Plan-Tabellen „Audittag (Datum)“, die Teilnehmerliste und die Session-Tabelle der Notizen (`app/planung.py`). Außerdem die Übertragung von
  Vorjahresdokumenten im Reiter „BNetzA-Dokumente“ (`app/bnetza.py`): nur auf ausdrücklichen Knopfdruck, nach Vorschau
  („Prüfen“), mit Sicherung vorher; Texte der neuen Vorlage werden nie überschrieben (nur leere Zellen/Platzhalter). Außerdem die Freitextstellen im Reiter „Auditzusammenfassung“ (`app/zusammenfassung.py`): nur nicht
  geschützte Formularabschnitte (`w:formProt` = 0) mit ausgeblendeten Ausfüllhinweisen oder Platzhalter
  „<Beliebig bearbeitbarer Text>“, automatisch nach Eingabe bzw. aus den Notizen (`app/zf_wachsen.py`, Wunsch Ben 14.12.2026; Bens eigene Änderungen werden nie automatisch überschrieben, sondern nur als Vorschlag angeboten), mit Sicherung, nur wenn der Text seit dem Laden unverändert ist
  (sonst Meldung mit aktuellem Stand), nie bei Tabellen/Bildern im Bereich. Außerdem die Transfer-Checkliste A00F500 im
  Transferaudit (`app/transfer.py`): sie hat keine Formularfelder; Zellen und Kontrollkästchen werden über die
  Beschriftung ihrer Tabelle/Zeile gefunden. Das Dokument wird bei jeder Ausgabe aus einer Kopie der Vorlage neu erzeugt
  (vorhandene Fassung vorher gesichert; in Word geänderte Fassung nur nach Rückfrage ersetzt). Außerdem die Anlage Zusatzaufwand (`app/zusatzaufwand.py`, Wunsch Ben 15.12.2026): die Vorlage hat fast keine
  Formularfelder; in die Kopie im Auditordner werden an den leeren Eingabestellen (erkannt an der Beschriftung der
  Zeile) einmalig benannte Formularfelder eingefügt, „□“ bzw. „-“ weichen dem Feld; sonstiger Text bleibt unverändert.
  Außerdem DQS-Formulare (`app/dqs.py`, Wunsch Ben 15.12.2026, zuerst CF33 Bewertung Remote-Audit): die Vorlage hat
  unbenannte Formularfelder und Kontrollkästchen ohne Kennung; in der Kopie im Auditordner bekommen sie der Reihe nach
  feste Namen/Tags (nur bei genau passender Anzahl, Erkennung am Formulartext), danach normale Zuordnung über die Namen.
  Außerdem die DQS-Auditnotizen im Geschäftspapier (`app/dqs.py` → `notizen_vorbereiten`, Wunsch Ben 15.12.2026): in der
  Kopie „Auditnotizen_<Organisation>.docx“ bekommen die Inhaltssteuerelemente des Briefkopfs einmalig die Feldnamen der
  App, Anrede/Grußformel/Unterschrift/Anlagen entfallen und der Brieftext wird durch die Session-Tabelle der Notizen
  ersetzt (nur solange das Steuerelement „BRIEFTEXT“ noch da ist).
  Außerdem die DQS-Teilnehmerliste CF151 (`app/dqs_teilnehmer.py`, Wunsch Ben 16.12.2026): die Vorlage ist ein PDF ohne
  Formularfelder; die unveränderte Vorlage wird mit Text überlagert (Kopf, Teilnehmerzeilen, Kästchen Eröffnung/Abschluss,
  Bestätigungsteil, erkannt an den Beschriftungen) und in den Auditordner geschrieben – zuerst per Knopf im Arbeitsblatt
  Teilnehmer, danach (Wunsch Ben 20.12.2026) nach jeder Änderung im Dokumentreiter bzw. Arbeitsblatt; vorhandene Fassung
  vorher gesichert, außerhalb der App geänderte Fassung nur nach Rückfrage ersetzt.
  Außerdem die DQS-Checkliste ISO 27001 „ISMS_F003 …xlsx“ (`app/dqs_checkliste.py`, Wunsch Ben 18.12.2026): Excel ohne
  Formularfelder; geschrieben werden nur die Zellen D/E/F–I/J der Control-Zeilen (erkannt an der Sortierung „P01-01“ in
  Spalte K) und der Kopf (C1–C5, F1, D7), direkt im XML (Auswahllisten bleiben), mit Sicherung. Rücksync (ausdrücklicher Wunsch Ben 18.12.2026): In Excel geänderte
  Zellen werden automatisch als eigene Werte übernommen, wenn die App dasselbe Feld seit dem letzten Schreiben nicht
  geändert hat; wurde ein Feld in beiden geändert, wird nichts geschrieben, bis Ben entscheidet (Excel-Werte übernehmen
  oder App-Stand schreiben). Die Bewertungen NC1/nc2/OFI/str der Hauptspalte kommen nur aus der validierten
  Feststellungsliste, je Feststellung genau ein Control (Ben 18.12.2026: „führend ist meine validierte Liste“, 1:1,
  „alles andere überbügeln“): andere Werte dort – auch aus Excel – werden ohne Rückfrage ersetzt.
  Die übrigen Ausnahmen nur schreiben, wenn
  die Tabelle in Word seit dem letzten Schreiben unverändert ist; sonst über `pending` anbieten.
- Löschen eines Audits/Transferaudits (✕ in den Übersichtslisten, Wunsch Ben 14.12.2026) nur nach Rückfrage in der
  Oberfläche (`audits.loeschen`): der Ordner wird nur entfernt, wenn seine Kennung `.auditmanager/audit-id` zu genau diesem
  Audit passt, und dann wiederherstellbar in den Papierkorb verschoben (nie `rmtree`); offene Word-Dateien blockieren.
- Spalte „Standort“ in Auditplänen (TNC und DQS, App und Word): immer die Anschrift (nicht die Firmierung), umbrochen auf
  höchstens 20 Zeichen je Zeile – `standorte.adresse_umbrochen` verwenden (Ben, 20.12.2026; README „Regel: Spalte Standort“).
  Beim DQS-Excel-Export wird daraus „AZ-Ort“ (`dqs_zeitplan.az_ort`).
- Prozessnummern (z. B. „P13“, „K03“) nie anzeigen – nicht im Auditplan, in Notizen, Dokumenten oder Exporten; nur im
  Reiter „Managementsystem und Prozesse“, wo sie gepflegt werden. Intern in `prozess_nr` halten, Anzeige über
  `planung.ohne_prozessnummer` (Ben, 20.12.2026).
- Tests: `python3 -m unittest discover -s tests` (nutzen erzeugte Testvorlagen, keine echten Kundendaten).
- Echte Vorlagen und Auditdaten gehören nicht ins Repository.
