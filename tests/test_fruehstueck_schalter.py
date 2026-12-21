"""Tests: Schalter „Frühstück abziehen Ja/Nein“ je Hotelbeleg und Steuersätze aus der MwSt-Aufstellung (Ben, 21.12.2026).
Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import base64
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import abrechnung, audits, ki  # noqa: E402

# Moxy Bremen: Positionen ohne Steuersatz, die KI setzt „Breakfast Food“ fälschlich mit 19 % an
MOXY = ("Moxy Bremen\nZimmer Nr. : 127\nRechnungsdatum : 18.12.2026 Rechnung\n17.12.26 Breakfast Food 9.10\n17.12.26 Breakfast Beverage 3.90\n"
        "17.12.26 Accommodation 109.00\n17.12.26 City Tax 6.00\n18.12.26 Mastercard 128.00\nGesamt EUR 128.00\n"
        "Gesamt Netto EUR 119.26\nGesamt inkl. MwSt. EUR 128.00\nMwSt. Detail Netto EUR MwSt. EUR Brutto EUR\n"
        "VAT 7% 115.98 8.12 124.10\nVAT 19% 3.28 0.62 3.90\n")
KI = {"kategorie": "Hotel", "datum": "2026-12-18", "aussteller": "Moxy Bremen", "rechnungsnummer": "F 99930",
      "leistungszeitraum": "17.12.–18.12.2026", "waehrung": "EUR", "netto": 119.26, "mwst": 8.74, "brutto": 128.0,
      "positionen": [{"bezeichnung": "Breakfast Food", "anzahl": 1, "steuersatz": 19, "brutto": 9.1, "fruehstueck": True},
                     {"bezeichnung": "Breakfast Beverage", "anzahl": 1, "steuersatz": 19, "brutto": 3.9, "fruehstueck": True},
                     {"bezeichnung": "Accommodation", "anzahl": 1, "steuersatz": 7, "brutto": 109.0, "fruehstueck": False},
                     {"bezeichnung": "City Tax", "anzahl": 1, "steuersatz": 7, "brutto": 6.0, "fruehstueck": False}],
      "abrechenbar_netto": None, "abrechenbar_mwst": None, "abrechenbar_brutto": None, "status": "ok", "hinweis": "",
      "beschreibung": "Moxy Bremen"}


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class FruehstueckSchalterTest(unittest.TestCase):

    def setUp(self):
        self.aid = tw.new_confirmed()
        with mock.patch.object(abrechnung, "text_von", lambda p: MOXY), \
                mock.patch.object(ki, "wahl", return_value="lokal"), \
                mock.patch.object(ki, "status", return_value={"bereit": True}), \
                mock.patch.object(ki, "frage", return_value=dict(KI)):
            u = abrechnung.ablegen(self.aid, [{"name": "moxy.pdf", "daten": base64.b64encode(b"%PDF").decode()}])
        self.b = next(x for x in u["belege"] if x["name"] == "moxy.pdf")

    def tearDown(self):
        audits.loeschen(self.aid)

    def test_steuersatz_aus_mwst_aufstellung(self):
        b = self.b
        self.assertEqual({x["bezeichnung"]: x["satz"] for x in b["abzug"]}, {"Breakfast Food": 7, "Breakfast Beverage": 19})
        self.assertEqual((b["netto"], b["mwst"], b["brutto"]), (107.48, 7.52, 115.0))
        self.assertEqual(b["original_netto"], 119.26)

    def test_schalter_nein_rechnet_original_ab_und_ja_wieder_ohne(self):
        u = abrechnung.aendern(self.aid, self.b["id"], {"fruehstueck_abziehen": False})
        b = next(x for x in u["belege"] if x["id"] == self.b["id"])
        self.assertEqual((b["netto"], b["mwst"], b["brutto"], b["status"]), (119.26, 8.74, 128.0, "Frühstück nicht abgezogen"))
        self.assertEqual(b["abzug_brutto"], 13.0)   # erkannter Anteil bleibt gespeichert
        u = abrechnung.aendern(self.aid, self.b["id"], {"fruehstueck_abziehen": True})
        b = next(x for x in u["belege"] if x["id"] == self.b["id"])
        self.assertEqual((b["netto"], b["brutto"], b["status"]), (107.48, 115.0, "Frühstück herausgerechnet"))

    def test_hand_anteil_bei_nein_nicht_abgezogen(self):
        abrechnung.aendern(self.aid, self.b["id"], {"fruehstueck_abziehen": False})
        u = abrechnung.aendern(self.aid, self.b["id"], {"fruehstueck_brutto": "10,00", "fruehstueck_satz": "7"})
        b = next(x for x in u["belege"] if x["id"] == self.b["id"])
        self.assertEqual(b["brutto"], 128.0)

    def test_abgleich_laesst_passende_saetze(self):
        pos = [{"bezeichnung": "a", "satz": 7, "brutto": 10.0}, {"bezeichnung": "b", "satz": 19, "brutto": 5.0}]
        det = [{"satz": 7, "brutto": 10.0}, {"satz": 19, "brutto": 5.0}]
        self.assertEqual(abrechnung.saetze_abgleichen(pos, det), pos)


if __name__ == "__main__":
    unittest.main()
