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
  oder `{{Platzhalter}}` – keine Ersetzung beliebiger Textstellen. Ausnahme: die Tabellen VP/PA/Anm/IS im
  Auditbericht, erkannt an ihrer Kopfzeile (`app/bericht.py`, `config` → `bericht_tabellen`).
- Tests: `python3 -m unittest discover -s tests` (nutzen erzeugte Testvorlagen, keine echten Kundendaten).
- Echte Vorlagen und Auditdaten gehören nicht ins Repository.
