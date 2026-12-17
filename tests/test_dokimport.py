"""Tests „Bestehende Auditdokumente einlesen“ (Ben, 17.12.2026) – anonymisierte Daten, TNC und DQS.
Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import base64
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402  (gleicher Datenordner und Testvorlagen)
import fixtures_import as fi  # noqa: E402
from app import audits, db, dokimport, imp_excelplan, imp_lesen, planung  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="am-import-"))

BEAUFTRAGUNG = ["Beauftragung TÜV", "Auftrags-Nr. 8003100001 Datum Blatt", "Anschrift Kunde: Beispiel AG", "Teststr. 5",
                "12345 Musterstadt", "Frau Erika Muster", "Tel: 0123/456789", "Mitarbeiter: 50", "Zertifikat-Nr:",
                "44100000001 35400001 ISO 9001 Beispiel, Musterstadt", "- Gültig bis: 29.01.2029", "800 1. ÜA gemäß DIN EN ISO 9001",
                "Auditteamleiter/Prüfer: Ben Beispiel", "Audit spätestens am: 19.08.2027"]
BESTELLUNG = ["DQS GmbH | Musterweg 1 | 60433 Frankfurt am Main", "Unternehmen: Beispiel AG, Hauptstraße 5 12345 Musterstadt",
              "Bestellung B100001DQS-1", "Auftrag zur Begutachtung", "Regelwerk(e) ISO / IEC 27001:2022",
              "Auftragsnummer: A100001DQS Kreditorennummer: 11112222 AZ Standort: 99887766",
              "Pos. Beschreibung Regelwerk Menge Einheit Betrag EUR 110", "2,00 Audit ISMS22 3,00 PT 2.700,00", "Erstzertifizierung",
              "AZ/Standort: 99887766", "Regelwerk: ISO / IEC 27001:2022", "Termin: 07.12.2026-09.12.2026", "Auditleiter: Max Prüfer",
              "Positionssumme 2.700,00 EUR", "Auditsprache: Deutsch"]


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


def datei(p: Path, name: str | None = None) -> dict:
    return {"name": name or p.name, "daten": base64.b64encode(p.read_bytes()).decode()}


KI = [("Branchenschlüssel (EA)", "")]   # macht eine Tabelle zur TNC-Kundeninfo


def neu_tnc(org="Beispiel AG"):
    aid = audits.create_draft()["id"]
    if org:
        audits.update_stammdaten(aid, {"Organisation": org})
    return aid


def lauf(aid):
    return dokimport.ansicht(aid)["lauf"]


class DokImportTest(unittest.TestCase):

    def test_01_gemischter_stapel(self):
        """Fall 1: korrekt benannt, umbenannt, Scan/Bild, geschützt, unlesbar – die übrigen werden verarbeitet."""
        aid = neu_tnc()
        fi.text_pdf(TMP / "b.pdf", [BEAUFTRAGUNG])
        fi.docx_tabelle(TMP / "kontakt.docx", "Ansprechpartner", [("Telefon", "0123 456789"), ("E-Mail", "info@beispiel.example")])
        (TMP / "geschuetzt.docx").write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + "EncryptedPackage".encode("utf-16-le") + b"\0" * 100)
        (TMP / "kaputt.xlsx").write_bytes(b"PK\x03\x04kaputt")
        (TMP / "scan.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 20)
        r = dokimport.analysieren(aid, [datei(TMP / "b.pdf", "Scan_0001.pdf"), datei(TMP / "kontakt.docx"), datei(TMP / "geschuetzt.docx"),
                                        datei(TMP / "kaputt.xlsx"), datei(TMP / "scan.png")])
        ds = {d["name"]: d for d in r["lauf"]["dateien"]}
        self.assertEqual(ds["Scan_0001.pdf"]["familie"], "tnc_beauftragung")   # umbenannt: am Inhalt erkannt
        self.assertEqual(ds["Scan_0001.pdf"]["profil"], "TNC")
        self.assertIn("Kennwort", ds["geschuetzt.docx"]["probleme"][0])
        self.assertTrue(ds["geschuetzt.docx"]["naechster_schritt"])
        self.assertEqual(ds["kaputt.xlsx"]["status"], "fehler")
        self.assertEqual(ds["scan.png"]["status"], "fehler")          # hier ohne Texterkennung: Ursache statt Abbruch
        felder = {z["feld"]: z for z in r["lauf"]["felder"]}
        self.assertEqual(felder["Telefon"]["status"], "neu")
        self.assertEqual(felder["Organisation"]["status"], "identisch")
        self.assertEqual(r["lauf"]["uebersicht"]["fehler"], 3)
        self.assertTrue(any(k["art"] == "technisch" for k in r["lauf"]["klaerungen"]))
        # erneutes Ablegen derselben Datei: keine Dublette
        r2 = dokimport.analysieren(aid, [datei(TMP / "kontakt.docx")])
        self.assertEqual(len(r2["lauf"]["dateien"]), 5)

    def test_02_fremder_kunde_und_einmaliger_konflikt(self):
        """Fall 2: fremder Kunde verändert das Audit nicht; ein Stammdatenkonflikt zählt einmal, auch bei vielen Dokumenten."""
        aid = neu_tnc()
        audits.update_stammdaten(aid, {"Telefon": "0111"})
        # Ben (17.12.2026): Stammdaten nur aus Beauftragung, Kalkulation, Kundeninfo → Kundeninfo-Aufbau
        for i in range(3):
            fi.docx_tabelle(TMP / f"k{i}.docx", f"Kontakt {i}", KI + [("Name der Organisation", "Beispiel AG"), ("Telefonnr.", "0999")])
        fi.docx_tabelle(TMP / "fremd.docx", "Kontakt", KI + [("Name der Organisation", "Ganz Andere Holding SE"), ("Telefonnr.", "0777")])
        r = dokimport.analysieren(aid, [datei(TMP / f"k{i}.docx") for i in range(3)] + [datei(TMP / "fremd.docx")])
        l_ = r["lauf"]
        self.assertEqual(l_["uebersicht"]["konflikte"], 1)
        tel = next(z for z in l_["felder"] if z["feld"] == "Telefon")
        self.assertEqual(len(tel["werte"]), 1)                 # 0777 (fremder Kunde) zählt nicht
        self.assertEqual(len(tel["werte"][0]["quellen"]), 3)   # alle Fundstellen
        fremd = next(d for d in l_["dateien"] if d["name"] == "fremd.docx")
        self.assertFalse(fremd["auditbezug"]["passt"])
        self.assertTrue(any(k["art"] == "unklare_zuordnung" and k.get("sha") == fremd["sha"] for k in l_["klaerungen"]))
        res = dokimport.uebernehmen(aid, l_["id"])
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Telefon"], "0111")   # nie still überschrieben
        self.assertNotIn("Telefon", res["ergebnis"]["felder"])
        # Klärung: Quellwert übernehmen, dann Rückgängig
        k = next(x for x in res["fruehere_klaerungen"] if x.get("feld") == "Telefon")
        dokimport.entscheiden(aid, k["lauf"], k["id"], "quelle", "0999")
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Telefon"], "0999")
        r3 = dokimport.ansicht(aid)
        self.assertFalse(any(x.get("feld") == "Telefon" for x in r3["fruehere_klaerungen"]))
        dokimport.entscheiden(aid, k["lauf"], k["id"], "rueckgaengig")
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Telefon"], "0111")

    def test_03_platzhalter_und_leere_vorlage(self):
        aid = neu_tnc()
        fi.docx_tabelle(TMP / "leer.docx", "Formular", [("Telefon", "Klicken oder tippen Sie hier, um Text einzugeben."),
                                                         ("E-Mail", "---"), ("Land", "Deutschland"), ("Sprache", "Deutsch"), ("Ort", "Leer")])
        r = dokimport.analysieren(aid, [datei(TMP / "leer.docx")])
        d = r["lauf"]["dateien"][0]
        self.assertEqual(d["werte"], [])
        self.assertTrue(d.get("leere_vorlage"))
        self.assertEqual(r["lauf"]["uebersicht"]["neu"], 0)

    def test_04_eindeutige_daten_mit_ziel_und_vorschau_staleness(self):
        """Fall 3/9: Übernahme schreibt nur Unstrittiges; seit der Vorschau geänderte Felder werden nicht überschrieben."""
        aid = neu_tnc()
        audits.set_selection(aid, "A00F200 - Stammdatenblatt.docx", True)
        fi.docx_tabelle(TMP / "k.docx", "Kontakt", KI + [("Telefonnr.", "0123"), ("PLZ / Ort / Land", "12345 Musterstadt")])
        r = dokimport.analysieren(aid, [datei(TMP / "k.docx")])
        erwartet = {z["feld"]: z["aktuell"] for z in r["lauf"]["felder"]}
        audits.update_stammdaten(aid, {"Ort": "Andere Stadt"})        # in der Zwischenzeit geändert
        res = dokimport.uebernehmen(aid, r["lauf"]["id"], erwartet=erwartet)
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual((sd["Telefon"], sd["Ort"]), ("0123", "Andere Stadt"))
        self.assertIn("Ort", res["ergebnis"]["veraendert"])
        self.assertEqual(audits.get_audit(aid)["quellen"]["Telefon"]["datei"], "k.docx")

    def test_05_klassischer_excelplan(self):
        """Fall 4: mehrere Auditorenkürzel, Normspalten, Berechnungen, wiederholte laufende Nummer, Zeilen ohne Datum."""
        aid = neu_tnc()
        audits.update_stammdaten(aid, {"Auditleiter": "Ben Beispiel", "Auditor1": "Paula Test", "Von": "2027-03-01", "Bis": "2027-03-02"})
        d1 = dt.date(2027, 3, 1)
        fi.excel_klassisch(TMP / "plan.xlsx", [
            {"nr": 1, "datum": d1, "beginn": dt.time(9, 0), "dauer_min": 30, "prozess": "Eröffnungsgespräch", "auditor": "BB, PT",
             "norm": {0: "ISO 27001 Kap 4.1", 7: "ISO 9001 Kap 8.6"}},
            {"nr": 1, "datum": d1, "beginn": dt.time(9, 30), "dauer_min": 90, "prozess": "Kontext und ISMS", "auditor": "BB", "ort": "Zentrale"},
            {"nr": 2, "datum": d1, "beginn": dt.time(9, 30), "dauer_min": 90, "prozess": "Risikomanagement", "auditor": "PT"},
            {"nr": 3, "datum": None, "beginn": dt.time(9, 0), "dauer_min": 1, "prozess": "Abstimmung des Audittages", "auditor": "BB, PT"}])
        p = imp_excelplan.lesen((TMP / "plan.xlsx").read_bytes(), "plan.xlsx")
        self.assertEqual(p["art"], "klassisch")
        self.assertEqual(len(p["sessions"]), 3)
        self.assertEqual(p["sessions"][0]["auditoren"], ["BB", "PT"])
        self.assertEqual(p["sessions"][0]["norm"], {"ISO 27001": "ISO 27001 Kap 4.1", "ISO 9001": "ISO 9001 Kap 8.6"})
        self.assertEqual(p["sessions"][1]["ende"], "11:00")                      # Ende = Beginn + Dauer (Formel nachgerechnet)
        self.assertEqual(len(p["ohne_datum"]), 1)                                 # nicht eigenmächtig terminiert
        self.assertEqual([t["kuerzel"] for t in p["team"]], ["BB", "PT"])
        r = dokimport.analysieren(aid, [datei(TMP / "plan.xlsx", "irgendwas.xlsx")])
        d = r["lauf"]["dateien"][0]
        self.assertEqual((d["familie"], d["profil"]), ("excel_plan_klassisch", "neutral"))
        # Ben (17.12.2026): aus dem Plan nur der Auditzeitraum (erster/letzter Tag), sonst keine Stammdaten
        self.assertEqual({w["feld"]: w["wert"] for w in d["werte"]}, {"Von": "2027-03-01", "Bis": "2027-03-01"})
        dokimport.uebernehmen(aid, r["lauf"]["id"])
        tage = planung.tage(aid)
        self.assertEqual(len(tage), 1)
        self.assertEqual([z["auditor"] for z in tage[0]["zeilen"]], ["BB, PT", "BB", "PT"])
        self.assertTrue(tage[0]["zeilen"][2].get("parallel"))                   # parallele Session verschiedener Auditoren
        self.assertEqual(planung.dauer(tage[0]["zeilen"][1]), 90)

    def test_05b_plan_nur_in_die_auditplanung(self):
        """Ben (17.12.2026): Auditplan aus der Excel vollständig in den Reiter Auditplanung, im Format des Reiters:
        Thema der Themenleiste (auch bei Tippfehlern), Normbezüge der Themenleiste bleiben automatisch, abweichende
        Einträge und Bemerkungen bleiben erhalten, „remote“ in der Standortspalte = remote."""
        aid = neu_tnc()
        d1 = dt.date(2027, 3, 1)
        fi.excel_klassisch(TMP / "plan5b.xlsx", [
            {"nr": 1, "datum": d1, "beginn": dt.time(9, 0), "dauer_min": 90, "prozess": "Kontext   und ISMS", "auditor": "BB",
             "norm": {0: "ISO27001:2022; \n• Kap 4.1\n• Kap 4.2"}, "ort": "remote"},
            {"nr": 2, "datum": d1, "beginn": dt.time(10, 30), "dauer_min": 90, "prozess": "Physische Sicherheiit", "auditor": "PT",
             "norm": {0: "ISO 27001 Kap 9.9"}, "bemerkung": "Muster mitbringen"}])
        self.assertEqual(imp_excelplan._tokens("ISO27019:2024\n• A 5.31"), {"A.5.31"})
        r = dokimport.analysieren(aid, [datei(TMP / "plan5b.xlsx", "plan.xlsx")])
        lid = r["lauf"]["id"]
        dokimport.plan_uebernehmen(aid, lid)
        z = planung.tage(aid)[0]["zeilen"]
        self.assertEqual([x["prozess"] for x in z], ["Kontext und ISMS", "Physische Sicherheit"])
        self.assertNotIn("norm_sp", z[0])                     # entspricht der Themenleiste → automatisch
        self.assertTrue(z[0]["remote"])
        self.assertEqual(z[1]["norm_sp"], {"ISO 27001": "ISO 27001 Kap 9.9"})
        self.assertEqual(z[1]["bemerkung"], "Muster mitbringen")
        # danach „Eindeutige Daten übernehmen“: Plan nicht doppelt
        # Ben (17.12.2026): erneut übernehmen mit „Plan ersetzen“ über den OK-Knopf, danach „Import abschließen“
        dokimport.plan_uebernehmen(aid, lid, "ersetzen")
        self.assertEqual(sum(len(t["zeilen"]) for t in planung.tage(aid)), 2)
        dokimport.uebernehmen(aid, lid)
        self.assertEqual(sum(len(t["zeilen"]) for t in planung.tage(aid)), 2)
        self.assertIsNone(dokimport.offener_lauf(aid))        # Kasten verschwindet

    def test_06_optimierte_vorlage_leer_und_befuellt(self):
        """Fall 5/6: leere Vorlage → nichts; 90-min-Session mit 30+60 Control-Minuten → eine Session, zwei Zuordnungen;
        Hybrid 40 % → 36 min remote; Überschneidung derselben Person wird markiert, Pause zählt nicht."""
        fi.excel_optimiert(TMP / "leer.xlsx")
        p = imp_excelplan.lesen((TMP / "leer.xlsx").read_bytes(), "leer.xlsx")
        self.assertEqual((p["art"], len(p["sessions"]), len(p["mappings"]), p["vorlage_leer"]), ("optimiert", 0, 0, True))
        d = dt.date(2027, 3, 1)
        fi.excel_optimiert(TMP / "voll.xlsx", sessions=[
            {"id": "S001", "phase": "Stufe 2", "datum": d, "beginn": dt.time(9, 0), "dauer_h": 1.5, "format": "Hybrid", "remote": 0.4,
             "thema": "Zugriffssteuerung", "auditoren": ["BB", "PT", "BB"]},
            {"id": "S002", "phase": "Stufe 2", "datum": d, "beginn": dt.time(10, 30), "dauer_h": 0.5, "kategorie": "Pause", "thema": "Pause",
             "auditoren": ["BB"]},
            {"id": "S003", "phase": "Stufe 2", "datum": d, "beginn": dt.time(10, 0), "dauer_h": 1.0, "thema": "Lieferanten", "auditoren": ["PT"]}],
            mappings=[{"id": "S001", "thema": "AD", "prozess": "IAM", "minuten": 30, "status": "Auditiert", "norm": "A.5.15"},
                      {"id": "S001", "thema": "VPN", "prozess": "Netz", "minuten": 60, "status": "Teilweise auditiert"},
                      {"id": "S999", "thema": "Waise", "minuten": 10}])
        p = imp_excelplan.lesen((TMP / "voll.xlsx").read_bytes(), "voll.xlsx")
        self.assertEqual(len(p["sessions"]), 3)
        s1 = p["sessions"][0]
        self.assertEqual((s1["dauer"], s1["ende"], s1["auditoren"], s1["remote_anteil"]), (90, "10:30", ["BB", "PT"], 40.0))
        su = imp_excelplan.summen(p)["gesamt"]
        self.assertEqual((su["remote_min"], su["nicht_auditzeit_min"]), (36, 30))
        self.assertEqual(su["personen_min"], 90 * 2 + 60)
        pr = imp_excelplan.pruefen(p, {}, [("Ben Beispiel", "BB"), ("Paula Test", "PT")])
        texte = " ".join(x["text"] for x in pr)
        self.assertIn("PT: Zeitüberschneidung", texte)          # S001 (9–10:30) und S003 (10–11) teilen PT
        self.assertNotIn("BB: Zeitüberschneidung", texte)       # BB: S001 und Pause 10:30 grenzen nur an
        self.assertIn("S999 ohne passende Session", texte)
        self.assertNotIn("Control-Minuten", texte)              # 30 + 60 = 90
        aid = neu_tnc()
        r = dokimport.analysieren(aid, [datei(TMP / "voll.xlsx")])
        dokimport.uebernehmen(aid, r["lauf"]["id"])
        zeilen = [z for t in planung.tage(aid) for z in t["zeilen"]]
        self.assertEqual(len(zeilen), 3)
        s = next(z for z in zeilen if z["import"]["session_id"] == "S001")
        self.assertEqual([x["status"] for x in s["pruefobjekte"]], ["Auditiert", "Teilweise auditiert"])
        self.assertFalse(next(z for z in zeilen if z["prozess"] == "Pause")["anrechenbar"])

    def test_07_wiederimport_verschobene_zeile_und_abgleich(self):
        """Fall 8: verschobene Excel-Zeile → keine doppelte Session, uid/Notizen bleiben; entfallene Termine nur als Vorschlag."""
        aid = neu_tnc()
        d = dt.date(2027, 3, 1)
        a = {"nr": 1, "datum": d, "beginn": dt.time(9, 0), "dauer_min": 60, "prozess": "Kontext und ISMS", "auditor": "BB"}
        b = {"nr": 2, "datum": d, "beginn": dt.time(10, 0), "dauer_min": 60, "prozess": "Risikomanagement", "auditor": "BB"}
        c = {"nr": 3, "datum": d, "beginn": dt.time(11, 0), "dauer_min": 60, "prozess": "Lieferanten", "auditor": "BB"}
        fi.excel_klassisch(TMP / "p1.xlsx", [a, b, c])
        r = dokimport.analysieren(aid, [datei(TMP / "p1.xlsx")])
        dokimport.uebernehmen(aid, r["lauf"]["id"])
        uid = next(z["uid"] for z in planung.tage(aid)[0]["zeilen"] if z["prozess"] == "Risikomanagement")
        fi.excel_klassisch(TMP / "p2.xlsx", [b, {**a, "beginn": dt.time(9, 15)}])   # vertauscht, verschoben, „Lieferanten“ entfallen
        r = dokimport.analysieren(aid, [datei(TMP / "p2.xlsx")])
        res = dokimport.uebernehmen(aid, r["lauf"]["id"])                # ohne Modus: bestehende Planung bleibt
        self.assertEqual(len(planung.tage(aid)[0]["zeilen"]), 3)
        self.assertIn("Ergänzen", " ".join(res["ergebnis"]["plan"]["hinweise"]))
        lid = r["lauf"]["id"]
        res = dokimport.uebernehmen(aid, lid, plan_modus="abgleichen")   # Planung nachträglich mit Modus übernehmen
        zeilen = planung.tage(aid)[0]["zeilen"]
        self.assertEqual(len(zeilen), 3)                                  # keine Dublette, nichts gelöscht
        self.assertEqual(next(z["uid"] for z in zeilen if z["prozess"] == "Risikomanagement"), uid)
        ex = res["ergebnis"]["plan"]["excel"][0]
        self.assertEqual(len(ex["entfallen"]), 1)                         # „Lieferanten“ nur als Vorschlag gemeldet

    def test_08_navigation_quelle(self):
        """Fall 7: Fundstellen aus Excel-Zelle, Word-Tabelle und PDF-Seite lassen sich in der Vorschau markieren."""
        aid = neu_tnc()
        fi.docx_tabelle(TMP / "w.docx", "Kontakt", KI + [("Telefonnr.", "0123")])
        fi.text_pdf(TMP / "b.pdf", [["Deckblatt"], BEAUFTRAGUNG])
        fi.excel_klassisch(TMP / "x.xlsx", [{"nr": 1, "datum": dt.date(2027, 3, 1), "beginn": dt.time(9, 0), "dauer_min": 60,
                                             "prozess": "Kontext", "auditor": "XY"}])
        r = dokimport.analysieren(aid, [datei(TMP / "w.docx"), datei(TMP / "b.pdf"), datei(TMP / "x.xlsx")])
        ds = {d["name"]: d for d in r["lauf"]["dateien"]}
        tel = next(w for w in ds["w.docx"]["werte"] if w["feld"] == "Telefon")
        v = dokimport.vorschau(aid, ds["w.docx"]["sha"], tel["fundstelle"])
        self.assertIn("0123", v["abschnitte"][v["ziel"]]["text"])
        v = dokimport.vorschau(aid, ds["b.pdf"]["sha"], "Seite 2, Zeile 3")
        self.assertTrue(v["abschnitte"][v["ziel"]]["ort"].startswith("Seite 2"))
        k = next(x for x in r["lauf"]["klaerungen"] if "XY" in x["erklaerung"])   # unbekanntes Kürzel mit Zellbezug
        fs = k["fundstelle"]
        v = dokimport.vorschau(aid, ds["x.xlsx"]["sha"], f"Blatt „{fs['blatt']}“, Zelle {fs['zelle']}")
        self.assertEqual(v["excel"]["zelle"], fs["zelle"])
        self.assertTrue(any(c["treffer"] and c["wert"] == "XY" for z in v["excel"]["zeilen"] for c in z["zellen"]))

    def test_09_sollwerte_fiktiver_prueffall(self):
        """Beauftragung 16 h, Auditaufteilung 14 h, Planung 13,5 h: Sollkonflikt getrennt von der Planabweichung."""
        d = dt.date(2027, 3, 1)
        fi.excel_klassisch(TMP / "s.xlsx", [{"nr": 1, "datum": d, "beginn": dt.time(8, 0), "dauer_min": 810, "prozess": "Audit", "auditor": "BB"}],
                           team=(("Ben", "Beispiel", "BB"),), soll_h=14)
        p = imp_excelplan.lesen((TMP / "s.xlsx").read_bytes(), "s.xlsx")
        sw = imp_excelplan.sollwerte(p, {"Beauftragt_Auditzeit": "16"})
        self.assertEqual(sw[0]["art"], "zielkonflikt")
        self.assertIn("16 h", sw[0]["text"])
        self.assertIn("14 h", sw[0]["text"])
        self.assertIn("es fehlen 2,5 h", sw[1]["text"])

    def test_10_dqs_bestellung_und_profil(self):
        """DQS: Bestellung im DQS-Audit erkannt und zugeordnet; TNC-Dokument im DQS-Audit → Zweck wählen."""
        aid = audits.create_draft("DQS")["id"]
        fi.text_pdf(TMP / "best.pdf", [BESTELLUNG])
        fi.text_pdf(TMP / "b.pdf", [BEAUFTRAGUNG])
        r = dokimport.analysieren(aid, [datei(TMP / "best.pdf", "Unterlagen.pdf"), datei(TMP / "b.pdf")])
        ds = {d["name"]: d for d in r["lauf"]["dateien"]}
        self.assertEqual((ds["Unterlagen.pdf"]["familie"], ds["Unterlagen.pdf"]["profil"]), ("dqs_bestellung", "DQS"))
        self.assertTrue(any(k["art"] == "unklare_zuordnung" and k.get("sha") == ds["b.pdf"]["sha"] and "zertifiziererwechsel" in k.get("optionen", [])
                            for k in r["lauf"]["klaerungen"]))
        res = dokimport.uebernehmen(aid, r["lauf"]["id"])
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual((sd["DQSAZ"], sd["Von"]), ("99887766", "2026-12-07"))
        self.assertNotEqual(sd.get("Auftragsnummer"), "8003100001")      # TNC-Beauftragung blieb zurückgestellt
        self.assertEqual(res["ergebnis"]["dqs"], ["Unterlagen.pdf"])

    def test_11_formate(self):
        self.assertEqual(imp_lesen.dateityp("a.txt", b"%PDF-1.4")[0], "pdf")
        self.assertEqual(imp_lesen.dateityp("a.csv", "Feld;Wert\nTelefon;0123\n".encode())[0], "csv")
        self.assertEqual(imp_lesen.dateityp("a.heic", b"\0\0\0\x18ftypheic" + b"\0" * 20)[0], "heic")
        self.assertEqual(imp_excelplan.minuten_dauer(dt.time(1, 30)), 90)
        self.assertEqual(imp_excelplan.minuten_dauer(1.5, "h"), 90)
        self.assertEqual(imp_excelplan.minuten_dauer("1,5", "h"), 90)
        self.assertEqual(imp_excelplan.minuten_dauer(dt.timedelta(hours=26)), 1560)   # Dauer über 24 h
        aid = neu_tnc()
        (TMP / "k.csv").write_text("Bezeichnung;Wert\nTelefon;0555\n", encoding="utf-8")
        r = dokimport.analysieren(aid, [datei(TMP / "k.csv")])
        # Ben (17.12.2026): Stammdaten nur aus Beauftragung, Kalkulation und Kundeninfo – andere Dateien liefern keine
        self.assertFalse(any(z["feld"] == "Telefon" for z in r["lauf"]["felder"]))
        self.assertEqual(r["lauf"]["dateien"][0].get("kopf_ignoriert"), 1)


if __name__ == "__main__":
    unittest.main()


class LueckenTest(unittest.TestCase):
    """Ben (17.12.2026): Lücken nach dem ersten Import mit echten Unterlagen (hier anonymisiert nachgebaut)."""

    def test_englische_beauftragung_servicemeldung_und_kurzformen(self):
        from app import quellen_tuevnord as tn
        text = ("Beauftragung TÜV\nAuftrags-Nr. 8003100009 Datum Blatt\nServicemeldung 30012345 04.08.2026 1/3\n"
                "Anschrift Kunde: Beispiel AG\nTeststr. 5\n12345 Musterstadt\nFrau Erika Muster\nTel: 0123 4567\nMitarbeiter: 76\n"
                "Zertifikat-Nr:\n44100000009 35400009 ISMS Beispiel, Musterstadt\n- Gültig bis: 02.06.2028\n"
                "44100000010 35400010 BNetzA1b Beispiel, Musterstadt\n- Gültig bis: 02.06.2028\n"
                "900 2. Surveillance ISO 27001:2022\n910 On-site audit in 2026 34,000 H\n920 Preparation and follow-up 10,000 H\n"
                "930 Process package (inclusive) 1,000 ST\n1000 2. Surveilla. BNetzA EnWG §11 Para. 1b\n1010 On-site audit in 2026 16,000 H\n"
                "1020 Preparation and follow-up 4,000 H\n1040 Travel expenses (inclusive)\n1440 Assessment regarding BSI-KritisV\n"
                "1450 Preparation 0,500 H\n1470 Audit on site 3,000 H\n1480 post-processing 0,500 H\n")
        einfach, recs = tn.beauftragung(text, "b.pdf")
        e = {c["feld"]: c["wert"] for c in einfach}
        self.assertEqual((e["ZE"], e["Beauftragt_Auditzeit"], e["Beauftragt_VN"]), ("30012345", "53", "15"))
        r = {x["std"]: x for x in recs}
        self.assertEqual((r["ISO 27001"]["auditart"], r["ISO 27001"]["h_audit"], r["ISO 27001"]["tp"]), ("2. Überwachungsaudit", "34", "44100000009"))
        self.assertEqual((r["ITSiKat 1b"]["auditart"], r["ITSiKat 1b"]["h_audit"]), ("2. Überwachungsaudit", "16"))
        c = {x["feld"]: x["wert"] for x in tn.zuordnen(recs, {}, ["ISO 27001", "ITSiKat 1b"])}
        self.assertEqual((c["Standard1"], c["Auditart1"], c["Standard2"], c["Auditart2"]),
                         ("ISO 27001", "2. Überwachungsaudit", "ITSiKat 1b", "2. Überwachungsaudit"))
        self.assertNotIn("ZE", c)

    def test_ueberschriften_sind_keine_werte(self):
        werte = [{"feld": "Standard1", "wert": "Norm"}, {"feld": "Standort", "wert": "Strasse"},
                 {"feld": "Standort", "wert": "Hauptstraße 5, Musterstadt"}, {"feld": "Standard1", "wert": "ISO 27001"}]
        rest, weg = dokimport._platzhalter_filtern(werte)
        self.assertEqual([w["wert"] for w in rest], ["Hauptstraße 5, Musterstadt", "ISO 27001"])
        self.assertEqual(weg, 2)

    def test_vorhandenes_audit_nachziehen(self):
        """Überschrift „Norm“ aus einer Kalkulation entfernen, ZE/Auditart aus der abgelegten Beauftragung, Zeitraum aus dem Plan."""
        from app import db as _db
        aid = neu_tnc()
        fi.text_pdf(TMP / "bf2.pdf", [BEAUFTRAGUNG[:1] + ["Auftrags-Nr. 8003100002 Datum Blatt", "Servicemeldung 30054321 01.08.2026 1/3"]
                                       + BEAUFTRAGUNG[2:]])
        r = dokimport.analysieren(aid, [datei(TMP / "bf2.pdf")])
        dokimport.uebernehmen(aid, r["lauf"]["id"])
        # Altzustand simulieren: ZE fehlt (alte Regel), Standort = Überschrift aus einer Kalkulation
        with _db.tx() as con:
            row = con.execute("SELECT stammdaten, quellen FROM audits WHERE id=?", (aid,)).fetchone()
            sd, qu = _db.pj(row["stammdaten"], {}), _db.pj(row["quellen"], {})
            sd.update(ZE="", Standort="Strasse")
            qu.pop("ZE", None)
            qu["Standort"] = {"datei": "A00F100.xlsx", "fundstelle": "Blatt „Standorte“, Zelle D6", "wert": "Strasse"}
            con.execute("UPDATE audits SET stammdaten=?, quellen=? WHERE id=?", (_db.j(sd), _db.j(qu), aid))
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", _db.j({"datum": "2027-05-04", "zeilen": [{"prozess": "Eröffnung", "dauer": 30}]}), 1, _db.now(), _db.now()))
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", _db.j({"datum": "2027-05-06", "zeilen": [{"prozess": "Abschluss", "dauer": 30}]}), 2, _db.now(), _db.now()))
        e = dokimport.luecken_nachziehen(aid)
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual([x["feld"] for x in e["entfernt"]], ["Standort"])
        self.assertEqual((sd["Standort"], sd["ZE"], sd["Auditart1"]), ("", "30054321", "1. Überwachungsaudit"))
        self.assertEqual((sd["Von"], sd["Bis"]), ("2027-05-04", "2027-05-06"))

    def test_ze_immer_aus_der_beauftragung(self):
        """Ben (17.12.2026): „Nimm die ZE aus der Beauftragung.“ Ein anderer Wert (älteres Stammdatenblatt) wird ersetzt."""
        from app import db as _db
        aid = neu_tnc()
        audits.update_stammdaten(aid, {"ZE": "30084054"})
        fi.text_pdf(TMP / "bf_ze.pdf", [BEAUFTRAGUNG[:1] + ["Auftrags-Nr. 8003100003 Datum Blatt", "Servicemeldung 30099188 01.08.2026 1/3"]
                                         + BEAUFTRAGUNG[2:]])
        r = dokimport.analysieren(aid, [datei(TMP / "bf_ze.pdf")])
        z = next(x for x in r["lauf"]["felder"] if x["feld"] == "ZE")
        self.assertEqual((z["status"], z.get("ersetzt")), ("neu", "Beauftragung"))
        self.assertFalse(any(k.get("feld") == "ZE" for k in r["lauf"]["klaerungen"]))
        dokimport.uebernehmen(aid, r["lauf"]["id"])
        a = audits.get_audit(aid)
        self.assertEqual(a["stammdaten"]["ZE"], "30099188")
        self.assertEqual(a["quellen"]["ZE"]["korrigiert"]["vorher"], "30084054")
        # Altzustand wie bei Iberdrola: ZE aus A00F200, Beauftragung nur als Alternative → Korrektur beim Start
        with _db.tx() as con:
            row = con.execute("SELECT stammdaten, quellen FROM audits WHERE id=?", (aid,)).fetchone()
            sd, qu = _db.pj(row["stammdaten"], {}), _db.pj(row["quellen"], {})
            sd["ZE"] = "30084054"
            qu["ZE"] = {"wert": "30084054", "datei": "A00F200_Beispiel.pdf", "fundstelle": "Seite 1", "bestaetigt": True,
                        "alternativen": [{"feld": "ZE", "wert": "30099188", "datei": "BEAUFTRAGUNG_1.PDF", "fundstelle": "Kopf"}]}
            con.execute("UPDATE audits SET stammdaten=?, quellen=? WHERE id=?", (_db.j(sd), _db.j(qu), aid))
        self.assertEqual(dokimport.vorrang_korrigieren(aid), ["ZE"])
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["ZE"], "30099188")
        self.assertEqual(dokimport.vorrang_korrigieren(aid), [])

    def test_alte_klaerung_schon_erledigt(self):
        """Ben (17.12.2026): Eine Klärung aus einem früheren Import, die die neue Auswertung nicht mehr erzeugt, lässt sich
        als „Schon erledigt“ abhaken; die „seit der Vorschau geändert“-Klärung überlebt eine neue Auswertung."""
        aid = neu_tnc()
        fi.docx_tabelle(TMP / "k3.docx", "Ansprechpartner", [("Telefon", "0555 1234")])
        r = dokimport.analysieren(aid, [datei(TMP / "k3.docx")])
        lid = r["lauf"]["id"]
        audits.update_stammdaten(aid, {"Telefon": "0666 99"})
        dokimport.uebernehmen(aid, lid, "", {"Telefon": ""})
        k = [x for x in dokimport.ansicht(aid)["fruehere_klaerungen"] if x.get("feld") == "Telefon"]
        self.assertEqual(len(k), 1)
        dokimport.entscheiden(aid, lid, k[0]["id"], "erledigt")
        self.assertFalse([x for x in dokimport.ansicht(aid)["fruehere_klaerungen"] if x.get("feld") == "Telefon"])
        # unbekannte ID: abhaken geht trotzdem
        dokimport.entscheiden(aid, lid, "abc123", "erledigt")

    def test_datum_und_weitere_ueberschriften(self):
        rest, _ = dokimport._platzhalter_filtern([{"feld": "Bis", "wert": "Dauer Stuf"}, {"feld": "Land", "wert": "Geltungsbereich"},
                                                  {"feld": "Bis", "wert": "2027-01-05"}])
        self.assertEqual([w["wert"] for w in rest], ["2027-01-05"])


class KalkulationTest(unittest.TestCase):
    """Ben (17.12.2026): TNC-Kalkulation im eigenen Reiter; nur auditrelevante Angaben."""

    def test_kalkulation_lesen_und_abgleichen(self):
        from app import tnc_kalkulation as tk
        fi.kalkulation(TMP / "kalk.xlsx")
        roh = (TMP / "kalk.xlsx").read_bytes()
        self.assertTrue(tk.ist_kalkulation(roh))
        d = tk.lesen(roh)
        self.assertEqual((d["kunde"]["organisation"], d["kunde"]["land"], d["kunde"]["schicht"]), ("Beispiel AG", "Deutschland", True))
        self.assertEqual([(z["standard"], z["tp"], z["ze"]) for z in d["zertifikate"]],
                         [("ISO 27001", "44100000001", "30012345"), ("ITSiKat 1b", "44100000002", "30012345"), ("", "", "")])
        self.assertEqual([s["name"] for s in d["standorte"]], ["Beispiel AG", "Beispiel Werk", "Beispiel AG"])
        self.assertEqual(d["standorte"][2]["land"], "Spanien")
        self.assertEqual([(j["jahr"], j["gesamt"]["vor_ort_h"], j["gesamt"]["off_h"]) for j in d["jahre"]], [(2026, 50, 14), (2027, 61, 26)])
        self.assertEqual(d["bnetza"], [{"typ": "A", "anzahl": "1", "stichprobe": "1", "name": "Umspannwerk", "kritikalitaet": "", "adresse": ""}])
        self.assertEqual(d["jahre"][0]["standorte"][0]["je_standard"]["BNetzA 1b"]["vor_ort_tage"], 1)
        self.assertNotIn("preise", d)
        aid = neu_tnc()
        audits.update_stammdaten(aid, {"Vorgabe_RelevDat": "2026-11-22", "Telefon": "0999"})
        r = tk.speichern(aid, "kalk.xlsm", roh)
        self.assertEqual(r["jahr"], 2026)
        v = {x["feld"]: x for x in r["vergleich"]}
        self.assertEqual((v["ZE"]["wert"], v["Beauftragt_Auditzeit"]["wert"], v["Beauftragt_VN"]["wert"]), ("30012345", "50", "14"))
        self.assertEqual(v["Telefon"]["status"], "abweichend")
        self.assertEqual(v["Organisation"]["status"], "identisch")
        self.assertEqual((v["Auditart1"]["wert"], v["Standard2"]["wert"]), ("2. Überwachungsaudit", "ITSiKat 1b"))
        self.assertNotIn("Geltungsbereich1", v)   # von Ben nicht gewählt
        self.assertEqual(v["ZNR1"]["wert"], "44100000001")   # Zertifikatsnummer
        self.assertNotIn("komplexitaet", r["kalkulation"]["daten"])
        sa = r["standorte_abgleich"]
        self.assertEqual([x["status"] for x in sa], ["neu", "neu", "neu"])
        e = tk.stammdaten_uebernehmen(aid)
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual((sd["ZE"], sd["Telefon"], sd["Standard1"]), ("30012345", "0999", "ISO 27001"))   # Telefon nicht still überschrieben
        self.assertIn("Telefon", [k["feld"] if isinstance(k, dict) else k for k in e["konflikte"]])
        st = tk.standort_vorschlag(d, sd)["standorte"]
        self.assertEqual((st[0]["zentrale"], st[0]["dauer"], st[0]["dauer2"]), (True, "24", "8"))
        # Standortliste mit abweichenden Personen → Konflikt beim Sitz, Werk unverändert gleich
        werk = dict(st[1])
        audits.update_stammdaten(aid, {"Standorte": [dict(st[0], personen="1"), werk]})
        sa = {x["name"] + x["nr"]: x for x in tk.ansicht(aid)["standorte_abgleich"]}
        sitz = next(x for x in sa.values() if x["nr"] == "0")
        self.assertEqual((sitz["status"], [a["feld"] for a in sitz["abweichungen"]]), ("abweichend", ["personen"]))
        self.assertEqual(sa["Beispiel Werk" + next(x["nr"] for x in sa.values() if x["name"] == "Beispiel Werk")]["status"], "identisch")
        self.assertGreater(sitz["off_h"] + sitz["vor_ort_h"], 0)

    def test_kalkulation_standorte_uebernehmen(self):
        """Ben (17.12.2026): Standorte mit Haken „dieses Jahr auditiert“ (vorbelegt aus), Stunden änderbar;
        Hauptstandort gegen die Unternehmensanschrift, bei Konflikt anpassen oder als Standort anlegen."""
        from app import tnc_kalkulation as tk
        fi.kalkulation(TMP / "kalk3.xlsx")
        roh = (TMP / "kalk3.xlsx").read_bytes()
        aid = neu_tnc()
        audits.update_stammdaten(aid, {"Organisation": "Beispiel AG", "Strasse": "Alter Weg 1", "PLZ": "12345", "Ort": "Musterstadt",
                                       "Vorgabe_RelevDat": "2026-11-22"})
        r = tk.speichern(aid, "kalk.xlsm", roh)
        self.assertTrue(r["hauptstandort"]["konflikt"])
        self.assertEqual([x["feld"] for x in r["hauptstandort"]["abweichungen"]], ["Strasse"])
        sa = r["standorte_abgleich"]
        self.assertEqual([x["auditiert"] for x in sa], [False, False, False])
        self.assertEqual([y["jahr"] for y in sa[0]["jahre"]], [2026, 2027])
        self.assertTrue(sa[0]["hauptstandort"])
        zeilen = [{"nr": x["nr"], "auditiert": x["nr"] != "2", **x["vorschlag"]} for x in sa]
        zeilen[1]["dauer"] = "7,5"
        r0 = tk.standorte_uebernehmen(aid, zeilen, "")   # ohne Wahl: übrige Standorte ja, Hauptstandort wartet
        self.assertTrue(r0["haupt_offen"])
        self.assertNotIn("Teststraße 5", [x["strasse"] for x in audits.standorte.liste(audits.get_audit(aid)["stammdaten"])])
        # als Standort anlegen: Unternehmensanschrift bleibt, Hauptstandort der Kalkulation wird zusätzlicher Standort
        tk.standorte_uebernehmen(aid, zeilen, "standort")
        sd = audits.get_audit(aid)["stammdaten"]
        st = audits.standorte.liste(sd)
        self.assertEqual(sd["Strasse"], "Alter Weg 1")
        self.assertEqual(st[0]["strasse"], "Alter Weg 1")
        self.assertIn("Teststraße 5", [x["strasse"] for x in st[1:]])
        werk = next(x for x in st if x["name"] == "Beispiel Werk")
        self.assertEqual((werk["auditiert"], werk["dauer"]), (True, "7,5"))
        bilbao = next(x for x in st if x["ort"] == "Bilbao")
        self.assertEqual((bilbao["auditiert"], bilbao["dauer"]), (False, ""))
        # anderes Audit: Anschrift anpassen → Hauptstandort ist der Sitz
        aid2 = neu_tnc()
        audits.update_stammdaten(aid2, {"Organisation": "Beispiel AG", "Strasse": "Alter Weg 1", "PLZ": "12345", "Ort": "Musterstadt"})
        tk.speichern(aid2, "kalk.xlsm", roh)
        tk.standorte_uebernehmen(aid2, zeilen, "anpassen")
        sd2 = audits.get_audit(aid2)["stammdaten"]
        st2 = audits.standorte.liste(sd2)
        self.assertEqual((sd2["Strasse"], st2[0]["strasse"], st2[0]["auditiert"]), ("Teststraße 5", "Teststraße 5", True))
        self.assertEqual(len(st2), 3)
        self.assertFalse(tk.ansicht(aid2)["hauptstandort"]["konflikt"])

    def test_kalkulation_land_ueberschrift_und_standard_lesefehler(self):
        """Ben (17.12.2026): Land „Geltungsbereich“ (auch nach Klärung) und „ISO 21001“ statt ISO 27001."""
        from app import tnc_kalkulation as tk
        fi.kalkulation(TMP / "kalk5.xlsx")
        aid = neu_tnc()
        audits.update_stammdaten(aid, {"Organisation": "Beispiel AG", "Strasse": "Teststr. 5", "PLZ": "12345", "Ort": "Musterstadt",
                                       "Land": "Geltungsbereich", "Standard1": "ISO 21001", "Vorgabe_RelevDat": "2026-11-22"})
        tk.speichern(aid, "kalk.xlsm", (TMP / "kalk5.xlsx").read_bytes())
        self.assertFalse(tk.hauptstandort(tk.gespeichert(aid)["daten"], audits.get_audit(aid)["stammdaten"])["konflikt"])
        e = dokimport.luecken_nachziehen(aid)
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual((sd["Land"], sd["Standard1"]), ("Deutschland", "ISO 27001"))
        self.assertEqual(e["standards"], [{"feld": "Standard1", "alt": "ISO 21001", "neu": "ISO 27001"}])
        # Überschriften kommen über Kandidaten nicht mehr hinein
        audits.update_stammdaten(aid, {"Land": ""})
        audits.apply_candidates(aid, [{"feld": "Land", "wert": "Geltungsbereich", "datei": "x.pdf", "fundstelle": ""}], [])
        self.assertNotEqual(audits.get_audit(aid)["stammdaten"]["Land"], "Geltungsbereich")
        # Standorte kommen alle in die Liste
        r = tk.standorte_uebernehmen(aid, None, kundendaten=True)
        self.assertEqual(len(audits.standorte.liste(audits.get_audit(aid)["stammdaten"])), 3)
        self.assertFalse(r["haupt_offen"])

    def test_kalkulation_gegenueberstellung_und_beauftragung_korrigieren(self):
        """Ben (17.12.2026, Iberdrola): Beauftragt_Audit1 stand auf der Gesamtzeit (53 h statt 34 h). Gegenüberstellung
        Beauftragung ↔ Kalkulation ↔ Auditplanung zeigt das; die Korrektur nimmt ohne Arbeitskopie die Kalkulation."""
        from app import tnc_kalkulation as tk
        fi.kalkulation(TMP / "kalk_gg.xlsx")
        aid = neu_tnc()
        audits.update_stammdaten(aid, {"Vorgabe_RelevDat": "2026-11-22"})
        tk.speichern(aid, "kalk.xlsm", (TMP / "kalk_gg.xlsx").read_bytes())
        j = tk.jahr_waehlen(tk.gespeichert(aid)["daten"], audits.get_audit(aid)["stammdaten"])
        audits.update_stammdaten(aid, {"Standard1": next(x["standard"] for x in j["standards"] if x["standard"])})
        sd = audits.get_audit(aid)["stammdaten"]
        g = tk.gegenueberstellung(aid, tk.gespeichert(aid)["daten"], sd)
        mit = [z for z in g["zeilen"] if z["feld"]]
        self.assertTrue(mit)
        z1 = mit[0]
        ges = g["summe"]["k_audit"]
        falsch = {f"Beauftragt_Audit{z1['feld']}": tk._h(ges + 5), "Beauftragt_Auditzeit": tk._h(ges)}
        audits.update_stammdaten(aid, falsch)
        with db.tx() as con:
            q = {f"Beauftragt_Audit{z1['feld']}": {"wert": tk._h(ges + 5), "datei": "BEAUFTRAGUNG_x.PDF", "fundstelle": "x"}}
            con.execute("UPDATE audits SET quellen=? WHERE id=?", (db.j(q), aid))
        g = tk.gegenueberstellung(aid, tk.gespeichert(aid)["daten"], audits.get_audit(aid)["stammdaten"])
        self.assertTrue(g["hinweise"])
        self.assertFalse(g["zeilen"][0]["ok"])
        r = dokimport.beauftragung_korrigieren(aid)
        self.assertEqual([x["feld"] for x in r], [f"Beauftragt_Audit{z1['feld']}"])
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual(tk._num(sd[f"Beauftragt_Audit{z1['feld']}"]), z1["k_audit"])
        self.assertEqual(dokimport.beauftragung_korrigieren(aid), [])
        # von Hand geänderte Werte bleiben
        audits.update_stammdaten(aid, {f"Beauftragt_Audit{z1['feld']}": "99"})
        self.assertEqual(dokimport.beauftragung_korrigieren(aid), [])

    def test_kalkulation_unternehmensname_pruefen(self):
        """Ben (17.12.2026): „Baltic Eagle“ in der Kalkulation, korrekt ist „Baltic Eagle GmbH & Co. KG“."""
        from app import tnc_kalkulation as tk
        np = tk.name_pruefen("Baltic Eagle", {"Organisation": "Beispiel AG"})
        self.assertEqual(np["name"], "Baltic Eagle")
        self.assertTrue(np["hinweis"])
        np = tk.name_pruefen("Baltic Eagle", {}, "Baltic Eagle GmbH & Co. KG")
        self.assertEqual((np["name"], np["hinweis"]), ("Baltic Eagle GmbH & Co. KG", ""))
        self.assertTrue(tk.hat_rechtsform("Iberdrola Renovables S.A.U."))
        # Übernahme: im Reiter Kalkulation eingetragener Name gilt, vorhandener vollständiger Name bleibt
        fi.kalkulation(TMP / "kalk_nm.xlsx")
        aid = neu_tnc()
        audits.update_stammdaten(aid, {"Vorgabe_RelevDat": "2026-11-22"})
        tk.speichern(aid, "kalk.xlsm", (TMP / "kalk_nm.xlsx").read_bytes())
        sa = tk.ansicht(aid)["standorte_abgleich"]
        weitere = [x for x in sa if not x["hauptstandort"]]
        z = weitere[0]
        tk.standorte_uebernehmen(aid, [{"nr": z["nr"], "auditiert": False, "name": z["name"] + " GmbH & Co. KG"}], "standort")
        st = audits.standorte.liste(audits.get_audit(aid)["stammdaten"])
        self.assertIn(z["name"] + " GmbH & Co. KG", [x["name"] for x in st])
        # erneuter Abgleich ordnet den vollständigen Namen dem Kurznamen zu (kein neuer Standort)
        sa2 = {x["nr"]: x for x in tk.ansicht(aid)["standorte_abgleich"]}
        self.assertNotEqual(sa2[z["nr"]]["status"], "neu")
        self.assertEqual(sa2[z["nr"]]["name_pruefung"]["name"], z["name"] + " GmbH & Co. KG")
        n = len(st)
        tk.standorte_uebernehmen(aid, None, nur_neue=True)
        self.assertEqual(len([x for x in audits.standorte.liste(audits.get_audit(aid)["stammdaten"]) if z["name"] in x["name"]]), 1)

    def test_kalkulation_im_import(self):
        fi.kalkulation(TMP / "kalk2.xlsx")
        aid = neu_tnc()
        r = dokimport.analysieren(aid, [datei(TMP / "kalk2.xlsx", "2026-07-27_Beispiel.xlsm")])
        d = r["lauf"]["dateien"][0]
        self.assertEqual(d["familie"], "tnc_kalkulation")
        felder = {w["feld"] for w in d["werte"]}
        self.assertIn("ZE", felder)
        self.assertFalse([w for w in d["werte"] if w["wert"] in ("Norm", "Strasse")])
        dokimport.uebernehmen(aid, r["lauf"]["id"])
        from app import tnc_kalkulation as tk
        self.assertIsNotNone(tk.gespeichert(aid))
        # Ben (17.12.2026): Standorte kommen beim Import in die Standortliste (nicht angehakt)
        st = audits.standorte.liste(audits.get_audit(aid)["stammdaten"])
        self.assertEqual(len(st), 3)
        self.assertFalse(any(x["auditiert"] for x in st))
        # Ben (17.12.2026, 13:31): Stunden des Auditjahres und Zeiten aller Jahre auch ohne Haken
        self.assertTrue(all(x.get("kalk_jahre") for x in st))
        self.assertTrue(any(x["dauer"] for x in st))
        geplant = [x for x in st if any(y["jahr"] == st[0]["kalk_jahre"][0]["jahr"] and y["audit_h"] for y in x["kalk_jahre"])]
        self.assertTrue(geplant)
        # einmaliges Nachziehen für früher übernommene Standorte (ohne Stunden und ohne kalk_jahre)
        alt = [{k: v for k, v in x.items() if k != "kalk_jahre"} for x in st]
        for x in alt:
            for f in ("dauer", "dauer1", "dauer2", "dauer3", "dauer4"):
                x[f] = ""
        audits.update_stammdaten(aid, {"Standorte": alt})
        self.assertEqual(tk.zeiten_nachziehen(aid), 3)
        st2 = audits.standorte.liste(audits.get_audit(aid)["stammdaten"])
        self.assertEqual([x["dauer"] for x in st2], [x["dauer"] for x in st])
        self.assertEqual([x["kalk_jahre"] for x in st2], [x["kalk_jahre"] for x in st])

    def test_kalkulation_ein_knopf_und_schreibweise(self):
        from app import tnc_kalkulation as tk
        fi.kalkulation(TMP / "kalk4.xlsx")
        aid = neu_tnc()
        audits.update_stammdaten(aid, {"Standard1": "ISO/IEC 27001", "Standard2": "IT-SiKat 1b", "Vorgabe_RelevDat": "2026-11-22"})
        tk.speichern(aid, "kalk.xlsm", (TMP / "kalk4.xlsx").read_bytes())
        r = tk.standorte_uebernehmen(aid, [{"nr": "0", "auditiert": True}], kundendaten=True)
        self.assertTrue(r["uebernommen"])
        sd = audits.get_audit(aid)["stammdaten"]
        sitz = audits.standorte.liste(sd)[0]
        self.assertEqual((sitz["auditiert"], sitz["dauer1"], sitz["dauer2"]), (True, "16", "8"))
