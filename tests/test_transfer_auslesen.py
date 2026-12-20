"""Tests Transferunterlagen → A00F500 automatisch ausfüllen, Konflikte bestätigen (Ben, 20.12.2026).
Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import base64
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, ki, transfer, transfer_auslesen as ta  # noqa: E402

ZERTIFIKAT = """ZERTIFIKAT
Die Zertifizierungsstelle Beispiel Cert GmbH bescheinigt, dass das Unternehmen
Wechsel AG
Hauptstraße 5, 12345 Musterstadt
ein Informationssicherheits-Managementsystem nach ISO/IEC 27001:2022 eingeführt hat und anwendet.
Geltungsbereich:
Entwicklung und Betrieb von Software für Energieversorger

Zertifikat-Registrier-Nr. 12 345 6789
gültig bis: 31.05.2027
"""
BERICHT = """Auditbericht
Auditart: Überwachungsaudit 1
Auditdatum: 14.03.2025 - 15.03.2025
Alle Nichtkonformitäten aus dem Vorjahr wurden geschlossen.
"""


def _datei(name, text):
    return {"name": name, "daten": base64.b64encode(text.encode()).decode()}


def _ki(antworten):
    """KI-Ersatz: gibt je Aufruf die nächste Antwort zurück."""
    it = iter(antworten)
    return mock.patch.object(ki, "frage", side_effect=lambda *a, **k: next(it))


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class TransferAuslesenTest(unittest.TestCase):

    def setUp(self):
        self.aid = transfer.anlegen()["id"]
        transfer.werte_speichern(self.aid, {"firma": "Wechsel AG"})
        self.wahl = mock.patch.object(ki, "wahl", return_value="lokal")
        self.wahl.start()

    def tearDown(self):
        self.wahl.stop()
        audits.loeschen(self.aid)

    def test_belegt(self):
        self.assertTrue(ta.belegt("gueltig_bis", "2027-05-31", "gültig bis: 31.05.2027", ZERTIFIKAT))
        self.assertFalse(ta.belegt("gueltig_bis", "2027-06-30", "gültig bis: 31.05.2027", ZERTIFIKAT))
        self.assertFalse(ta.belegt("ausgestellt_von", "TÜV Irgendwo", "ausgestellt von TÜV Irgendwo", ZERTIFIKAT))
        self.assertTrue(ta.belegt("ausgestellt_von", "Beispiel Cert GmbH", "Die Zertifizierungsstelle Beispiel Cert GmbH", ZERTIFIKAT))
        self.assertEqual(ta.daten_in("valid until May 31, 2027 / 1. Juni 2026"), ["2027-05-31", "2026-06-01"])

    def test_zertifikat_fuellt_leere_felder_und_verwirft_erfundenes(self):
        antwort = {"angaben": [
            {"feld": "ausgestellt_von", "wert": "Beispiel Cert GmbH", "beleg": "Die Zertifizierungsstelle Beispiel Cert GmbH"},
            {"feld": "gueltig_bis", "wert": "2027-05-31", "beleg": "gültig bis: 31.05.2027"},
            {"feld": "standards", "wert": "ISO/IEC 27001:2022", "beleg": "nach ISO/IEC 27001:2022"},
            {"feld": "iaf", "wert": "33", "beleg": "EAC 33"},                                   # steht nicht im Dokument
            {"feld": "standorte", "wert": "Nebenstraße 9, 54321 Anderswo", "beleg": "Hauptstraße 5"},  # Wert nicht belegt
        ]}
        with _ki([antwort]):
            r = transfer.dateien_ablegen(self.aid, [_datei("Zertifikat alt.txt", ZERTIFIKAT)])
        w = r["werte"]
        self.assertEqual((w["ausgestellt_von"], w["gueltig_bis"], w["standards"]),
                         ("Beispiel Cert GmbH", "2027-05-31", "ISO/IEC 27001:2022"))
        self.assertEqual(w["iaf"], "")
        self.assertNotIn("Anderswo", w["standorte"])
        self.assertEqual(w["zert_gueltig_ref"], "Zertifikat alt")             # Referenz = Dateiname
        self.assertIn("Entwicklung und Betrieb von Software", w["geltungsbereich"])   # lokales Muster ergänzt
        self.assertEqual(r["konflikte"], [])
        self.assertTrue(any("verworfen" in h for h in r["auslesen"]["hinweise"]))
        self.assertEqual(r["herkunft"]["gueltig_bis"]["quelle"], "Zertifikat alt.txt")

    def test_abweichung_wird_konflikt_und_erst_nach_bestaetigung_uebernommen(self):
        transfer.werte_speichern(self.aid, {"gueltig_bis": "2026-12-31"})   # eigene Eingabe
        antwort = {"angaben": [{"feld": "gueltig_bis", "wert": "2027-05-31", "beleg": "gültig bis: 31.05.2027"},
                               {"feld": "firma", "wert": "Wechsel AG", "beleg": "Wechsel AG"}]}
        with _ki([antwort]):
            r = transfer.dateien_ablegen(self.aid, [_datei("Zertifikat.txt", ZERTIFIKAT)])
        self.assertEqual(r["werte"]["gueltig_bis"], "2026-12-31")                # nichts überschrieben
        self.assertEqual(len(r["konflikte"]), 1)
        c = r["konflikte"][0]
        self.assertEqual((c["feld"], c["alt"], c["neu"], c["alt_quelle"]), ("gueltig_bis", "2026-12-31", "2027-05-31", "eigene Eingabe"))
        # erneutes Auslesen erzeugt keinen doppelten Konflikt
        with _ki([antwort]):
            r = transfer.neu_auslesen(self.aid)
        self.assertEqual(len(r["konflikte"]), 1)
        r = transfer.konflikt_entscheiden(self.aid, c["id"], "uebernehmen")
        self.assertEqual((r["werte"]["gueltig_bis"], r["konflikte"]), ("2027-05-31", []))

    def test_behalten_und_auditbericht(self):
        transfer.werte_speichern(self.aid, {"nk": "nein"})
        antwort = {"angaben": [{"feld": "ue1_datum", "wert": "2025-03-15", "beleg": "Auditdatum: 14.03.2025 - 15.03.2025"},
                               {"feld": "nk", "wert": "ja", "beleg": "Alle Nichtkonformitäten aus dem Vorjahr wurden geschlossen."}]}
        with _ki([antwort]):
            r = transfer.dateien_ablegen(self.aid, [_datei("Auditbericht Überwachungsaudit 1.txt", BERICHT)])
        w = r["werte"]
        self.assertEqual((w["ue1_datum"], w["ue1"], w["ue1_bericht"]), ("2025-03-15", True, "Auditbericht Überwachungsaudit 1"))
        self.assertEqual([c["feld"] for c in r["konflikte"]], ["nk"])
        r = transfer.konflikt_entscheiden(self.aid, r["konflikte"][0]["id"], "behalten")
        self.assertEqual((r["werte"]["nk"], r["konflikte"]), ("nein", []))

    def test_ohne_ki_nur_sichere_muster(self):
        with mock.patch.object(ki, "wahl", return_value="aus"), mock.patch.object(ki, "frage") as f:
            r = transfer.dateien_ablegen(self.aid, [_datei("Zertifikat.txt", ZERTIFIKAT)])
        f.assert_not_called()
        self.assertEqual((r["werte"]["gueltig_bis"], r["werte"]["standards"]), ("2027-05-31", "ISO/IEC 27001:2022"))
        self.assertEqual(r["werte"]["ausgestellt_von"], "")

    def test_ki_fehler_verhindert_ablegen_nicht(self):
        with mock.patch.object(ki, "frage", side_effect=ki.KiFehler("Ollama läuft nicht")):
            r = transfer.dateien_ablegen(self.aid, [_datei("Zertifikat.txt", ZERTIFIKAT)])
        self.assertEqual(len(r["dateien"]), 1)
        self.assertEqual(r["werte"]["gueltig_bis"], "2027-05-31")
        self.assertTrue(any("nicht möglich" in h for h in r["auslesen"]["hinweise"]))


if __name__ == "__main__":
    unittest.main()
