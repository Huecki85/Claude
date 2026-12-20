"""Tests DQS-Bestellung: Co-Auditoren mit Stunden und Standortliste (Ben, 19.12.2026).
Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, dqs_bestellung as best, dqs_zeitplan, planung, standorte  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


TEXT = """DQS GmbH | Musterweg 1 | 60433 Frankfurt am Main
Herrn Max Prüfer No
Am Weg 1
12345 Irgendwo
Unsere Zeichen ABC, Tel.: +49 69 1234-5678 Frankfurt a.M,
E-Mail kontakt@example.org 01.09.2026
Unternehmen: Beispiel AG, Hauptstraße 5 12345 Musterstadt
Bestellung B100002DQS-1
Auftrag zur Begutachtung
Regelwerk(e) ISO / IEC 27001:2022
Auftragsnummer: A100002DQS Kreditorennummer: 11112222 AZ Standort: 99887766
Pos. Beschreibung Regelwerk Menge Einheit Betrag EUR 110
1,00 Systemanalyse ISMS22 2,00 PT 1.800,00
Erstzertifizierung
AZ/Standort: 99887766
Beispiel AG
Hauptstraße 5
12345 Musterstadt
Regelwerk: ISO / IEC 27001:2022
Termin: 05.10.2026-06.10.2026
Auditleiter: Max Prüfer
2,00 Audit ISMS22 4,00 PT 3.600,00
Erstzertifizierung
AZ/Standort: 99887766
Beispiel AG
Hauptstraße 5
12345 Musterstadt
Regelwerk: ISO / IEC 27001:2022
Termin: 07.12.2026-10.12.2026
Auditleiter: Max Prüfer
3,00 Audit ISMS22 2,00 PT 1.800,00
Erstzertifizierung
AZ/Standort: 99887766
Beispiel AG
Hauptstraße 5
12345 Musterstadt
Regelwerk: ISO / IEC 27001:2022
Termin: 07.12.2026-08.12.2026
Auditleiter: Max Prüfer
Co-Auditor: Erika Zweit
4,00 Audit ISMS22 1,50 PT 1.350,00
Erstzertifizierung
AZ/Standort: 55443322
Beispiel AG Rechenzentrum
Industriestraße 9
80331 München
Regelwerk: ISO / IEC 27001:2022
Termin: 09.12.2026
Auditleiter: Max Prüfer
Co-Auditor: Erika Zweit
5,00 Bericht Erst- und Rezertifizierung ISMS22 1,00 PT 900,00
Erstzertifizierung
AZ/Standort: 99887766
Regelwerk: ISO / IEC 27001:2022
Lieferdatum: 7 Tage nach letztem Audittag
Auditleiter: Max Prüfer
Positionssumme 9.450,00 EUR
Auditleiter/Auditoren-Nr.: Max Prüfer, 12345678
Telefon, E-Mail: +49 170 1111111, max@example.org
Co-Auditor/Auditoren-Nr.: Erika Zweit, 87654321
Telefon, E-Mail: +49 170 2222222, erika@example.org
Stand Basisdaten: 40 Mitarbeiter gesamt, 01.07.2026
Kenntnisse des Audit-Teams
Name Regelwerk Codegruppe Akkred.: Branchenkennung
Max Prüfer ISMS22 EAC DAkkS: 33
Erika Zweit ISMS22 EAC DAkkS: 33
Ansprechpartner beim Kunden: Frau Erika Muster, Email: erika.muster@example.org, Tel.: +49 30 123456
Auditsprache: Deutsch
"""


class DqsBestellungTeamTest(unittest.TestCase):

    def test_auditoren_stunden(self):
        d = best.auswerten(TEXT)
        st = {e["name"]: e for e in d["auditoren_stunden"]}
        self.assertEqual(st["Max Prüfer"]["rolle"], "auditleiter")
        self.assertEqual((st["Max Prüfer"]["stufe1_pt"], st["Max Prüfer"]["audit_pt"], st["Max Prüfer"]["stunden"]), (2.0, 4.0, 48.0))
        self.assertEqual(st["Max Prüfer"]["bericht_pt"], 1.0)
        self.assertEqual((st["Erika Zweit"]["rolle"], st["Erika Zweit"]["audit_pt"], st["Erika Zweit"]["stunden"]), ("coauditor", 3.5, 28.0))
        self.assertEqual(st["Erika Zweit"]["email"], "erika@example.org")
        c, _ = best.kandidaten(d, "B.pdf")
        w = {x["feld"]: x["wert"] for x in c}
        self.assertEqual((w["Auditor1"], w["EMailAuditor1"]), ("Erika Zweit", "erika@example.org"))
        self.assertNotIn("Auditor2", w)

    def test_standorte(self):
        d = best.auswerten(TEXT)
        orte = {s["az"]: s for s in d["standorte"]}
        self.assertEqual(set(orte), {"99887766", "55443322"})
        self.assertTrue(orte["99887766"]["sitz"])
        self.assertEqual((orte["99887766"]["stufe1_pt"], orte["99887766"]["audit_pt"]), (2.0, 6.0))
        m = orte["55443322"]
        self.assertEqual((m["name"], m["strasse"], m["plz"], m["ort"], m["audit_pt"], m["von"]),
                         ("Beispiel AG Rechenzentrum", "Industriestraße 9", "80331", "München", 1.5, "2026-12-09"))

    def test_standortliste_und_team_uebernehmen(self):
        aid = audits.create_draft("DQS")["id"]
        d = best.auswerten(TEXT)
        c, recs = best.kandidaten(d, "B100002DQS-1.pdf")
        best.speichern(aid, "B100002DQS-1.pdf", b"%PDF-1.4 t", d)
        audits.apply_candidates(aid, audits.standards_zuordnen(aid, c + [
            {"feld": "@standard", "wert": r, "datei": "B100002DQS-1.pdf", "fundstelle": ""} for r in recs]), [])
        r = best.standorte_uebernehmen(aid, d)
        self.assertEqual(r["neu"], 1)
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual(sd["Auditor1"], "Erika Zweit")
        liste = standorte.liste(sd)
        self.assertEqual(len(liste), 2)
        self.assertTrue(liste[0]["zentrale"])
        self.assertEqual((liste[0]["az"], liste[0]["dauer1"], liste[0]["von"]), ("99887766", "48", "2026-12-07"))
        self.assertEqual((liste[1]["name"], liste[1]["az"], liste[1]["dauer1"], liste[1]["auditiert"]),
                         ("Beispiel AG Rechenzentrum", "55443322", "12", True))
        # eigene Angaben bleiben, erneutes Übernehmen legt nichts doppelt an
        liste[1]["dauer1"] = "10"
        audits.update_stammdaten(aid, {"Standorte": liste})
        self.assertEqual(best.standorte_uebernehmen(aid, d), {"neu": 0, "ergaenzt": 0})
        self.assertEqual(standorte.liste(audits.get_audit(aid)["stammdaten"])[1]["dauer1"], "10")
        # Auditplanung: Standorte als „AZ-Ort“, Soll je Auditor
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertIn("55443322-München", dqs_zeitplan.standorte(aid, sd))
        je = {x["name"]: x["h"] for x in planung.dqs_soll(aid)["je_auditor"]}
        self.assertEqual(je, {"Max Prüfer": 48.0, "Erika Zweit": 28.0})
        self.assertEqual(planung.dqs_soll(aid)["audit"], 48.0 + 28.0)

    def test_soll_aus_aufstellung_wenn_positionen_unvollstaendig(self):
        """Ben (20.12.2026, METZ: „warum 30 h zu viel?“): Die Positionen oben nennen nur die eigenen Personentage, die
        Aufstellung unten das ganze Team – Soll = Aufstellung, passend zu den Standortzeiten."""
        from unittest import mock
        aid = audits.create_draft("DQS")["id"]
        eintrag = {"positionen": [{"phase": "stufe1", "menge": 2, "einheit": "PT"}, {"phase": "audit", "menge": 8.5, "einheit": "PT"}],
                   "zuordnungen": [{"az": "1"}],
                   "auditoren_stunden": [{"name": "Benjamin Hücker", "stufe1_pt": 2, "audit_pt": 8.5, "stunden": 84},
                                         {"name": "Günter Holzhauser", "stufe1_pt": 0, "audit_pt": 4, "stunden": 32}]}
        with mock.patch.object(best, "liste", return_value=[eintrag]):
            soll = planung.dqs_soll(aid)
        self.assertEqual((soll["s1"], soll["audit"] - soll["s1"]), (16, 100))
        self.assertEqual(soll["positionen_pt"], {"s1": 2, "audit": 8.5})

    def test_lector_format_unveraendert(self):
        """Bisheriges Format (nur Auditleiter, ein Standort): alles beim Auditleiter."""
        t = TEXT.split("3,00 Audit")[0] + "Positionssumme 5.400,00 EUR\n"
        d = best.auswerten(t)
        self.assertEqual([(e["name"], e["stunden"]) for e in d["auditoren_stunden"]], [("Max Prüfer", 48.0)])
        self.assertEqual(len(d["standorte"]), 1)


METZ = """DQS GmbH | Musterweg 1 | 60433 Frankfurt am Main
Herrn Max Prüfer No
Unternehmen: METZ Beispiel GmbH, Im Tal 2 78176 Blumberg
Bestellung B200001DQS-1
Auftrag zur Begutachtung
Regelwerk(e) ISO / IEC 27001:2022
Pos. Beschreibung Regelwerk Menge Einheit Betrag EUR 110
1,00 Systemanalyse ISMS22 2,00 PT 1.800,00
Re-Zertifizierung
AZ/Standort: 285793
METZ Beispiel GmbH
Im Tal 2
78176 Blumberg
Regelwerk: ISO / IEC 27001:2022
Termin: 02.12.2026-03.12.2026
Auditleiter: Max Prüfer
2,00 Audit ISMS22 0,50 PT 450,00
Re-Zertifizierung
AZ/Standort: 285793
METZ Beispiel GmbH
Im Tal 2
78176 Blumberg
Regelwerk: ISO / IEC 27001:2022
Termin: 01.03.2027-12.03.2027
Auditleiter: Max Prüfer
Positionssumme 2.250,00 EUR
Auditleiter/Auditoren-Nr.: Max Prüfer, 39834297
Telefon, E-Mail: +49 160 1111111, max@example.org
AZ/Standort: 285793, METZ Beispiel GmbH, Blumberg, EAC 19.1
Regelwerk: ISO / IEC 27001:2022
Termin/Anzahl Tage: 02.12.2026-03.12.2026, 2,00 PT
Stand Basisdaten: 605 Mitarbeiter gesamt, 06.05.2026
Auditleiter/Auditoren-Nr.: Max Prüfer, 39834297
Telefon, E-Mail: +49 160 1111111, max@example.org
AZ/Standort: 285793, METZ Beispiel GmbH, Blumberg, EAC 19.1
Regelwerk: ISO / IEC 27001:2022
Termin/Anzahl Tage: 01.03.2027-12.03.2027, 0,50 PT
Stand Basisdaten: 605 Mitarbeiter gesamt, 06.05.2026
Seite 3 von 6
Bestellung Nr. B200001DQS-1
Co-Auditor/Auditoren-Nr.: Günter Zweit, 809809
Telefon, E-Mail: +49 170 4700025, guenter@example.org
AZ/Standort: 285793, METZ Beispiel GmbH, Blumberg, EAC 19.1
Regelwerk: ISO / IEC 27001:2022
Termin/Anzahl Tage: 08.03.2027-11.03.2027, 4,00 PT
Stand Basisdaten: 605 Mitarbeiter gesamt, 06.05.2026
Co-Auditor/Auditoren-Nr.: Günter Zweit, 809809
Telefon, E-Mail: +49 170 4700025, guenter@example.org
AZ/Standort: 285800, METZ Beispiel Werk Hüfingen GmbH, Hüfingen, EAC 19.1
Regelwerk: ISO / IEC 27001:2022
Termin/Anzahl Tage: 12.03.2027, 1,00 PT
Stand Basisdaten: 605 Mitarbeiter gesamt, 06.05.2026
"""


class DqsAufstellungTest(unittest.TestCase):
    """Ben (19.12.2026): Aufstellung unten in der Bestellung – Tage je Auditor und Auditzeit je Standort."""

    def test_tage_je_auditor(self):
        d = best.auswerten(METZ)
        self.assertEqual(len(d["zuordnungen"]), 4)
        st = {e["name"]: e for e in d["auditoren_stunden"]}
        self.assertEqual((st["Max Prüfer"]["stufe1_pt"], st["Max Prüfer"]["audit_pt"]), (2.0, 0.5))
        self.assertEqual((st["Günter Zweit"]["rolle"], st["Günter Zweit"]["audit_pt"], st["Günter Zweit"]["stunden"]),
                         ("coauditor", 5.0, 40.0))
        self.assertEqual(st["Günter Zweit"]["email"], "guenter@example.org")
        w = {x["feld"]: x["wert"] for x in best.kandidaten(d, "B.pdf")[0]}
        self.assertEqual((w["Auditor1"], w["EMailAuditor1"]), ("Günter Zweit", "guenter@example.org"))

    def test_auditzeit_je_standort(self):
        d = best.auswerten(METZ)
        orte = {s["az"]: s for s in d["standorte"]}
        self.assertEqual((orte["285793"]["stufe1_pt"], orte["285793"]["audit_pt"], orte["285793"]["sitz"]), (2.0, 4.5, True))
        h = orte["285800"]
        self.assertEqual((h["name"], h["ort"], h["audit_pt"], h["von"], h["auditoren"]),
                         ("METZ Beispiel Werk Hüfingen GmbH", "Hüfingen", 1.0, "2027-03-12", ["Günter Zweit"]))
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "METZ Beispiel GmbH", "Strasse": "Im Tal 2", "PLZ": "78176",
                                       "Ort": "Blumberg", "Standard1": "ISO 27001"})
        self.assertEqual(best.standorte_uebernehmen(aid, d)["neu"], 1)
        liste = standorte.liste(audits.get_audit(aid)["stammdaten"])
        self.assertEqual([(x["az"], x["dauer1"]) for x in liste], [("285793", "36"), ("285800", "8")])
        self.assertEqual([x["personen"] for x in liste], ["", "605"])
        # frühere Auswertung (nur Positionen) hatte 4 h eingetragen: wird beim erneuten Auswerten ersetzt, eigene Werte nicht
        liste[0]["dauer1"], liste[1]["dauer1"] = "4", "7"
        audits.update_stammdaten(aid, {"Standorte": liste})
        alt = {"standorte": [{"az": "285793", "regelwerke": {"ISO 27001": 0.5}}, {"az": "285800", "regelwerke": {"ISO 27001": 0.5}}]}
        best.standorte_uebernehmen(aid, d, alt)
        liste = standorte.liste(audits.get_audit(aid)["stammdaten"])
        self.assertEqual([x["dauer1"] for x in liste], ["36", "7"])

    def test_kopfangaben(self):
        t = METZ.replace("Stand Basisdaten: 605 Mitarbeiter gesamt, 06.05.2026\nSeite 3",
                         "Stand Basisdaten: 605 Mitarbeiter gesamt, 06.05.2026\nAnsprechpartner beim Kunden: Herr Carl Muster, "
                         "Email: carl@example.org, Tel.: +49\n7702 8593900\nAuditsprache:\nSeite 3")
        d = best.auswerten(t)
        self.assertEqual(d["ansprechpartner"]["telefon"], "+49 7702 8593900")
        self.assertEqual(d["eac"], "19.1")
        self.assertNotIn("auditsprache", d)

    def test_alte_auswertung_nachziehen(self):
        """Vor dem Update eingelesene Bestellung: Auditteam und Standorte werden nachgezogen."""
        import tempfile
        import fixtures_import as fi
        pdf = Path(tempfile.mkdtemp()) / "B.pdf"
        z = METZ.splitlines()
        fi.text_pdf(pdf, [z[i:i + 45] for i in range(0, len(z), 45)])
        aid = audits.create_draft("DQS")["id"]
        alt = best.auswerten(best.text_aus_pdf(pdf.read_bytes()))
        for k in ("version", "zuordnungen", "auditoren_stunden", "standorte"):
            alt.pop(k)
        best.speichern(aid, "B.pdf", pdf.read_bytes(), alt)
        audits.update_stammdaten(aid, {"Organisation": "METZ Beispiel GmbH", "Strasse": "Im Tal 2", "PLZ": "78176",
                                       "Ort": "Blumberg", "Standard1": "ISO 27001", "Auditleiter": "Max Prüfer"})
        r = best.neu_auswerten(aid)
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual(sd["Auditor1"], "Günter Zweit")
        self.assertEqual(r["standorte"]["neu"], 1)
        self.assertEqual(best.liste(aid)[0]["version"], best.AUSWERTUNG_VERSION)


if __name__ == "__main__":
    unittest.main()
