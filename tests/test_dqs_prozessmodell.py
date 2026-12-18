"""DQS-Prozessmodell K01–K04, P01–P14 (Ben, 18.12.2026). Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, dqs_prozesse, dqs_prozessmodell as m  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class ProzessmodellTest(unittest.TestCase):
    def test_modell_deckt_iso27001_ab(self):
        alle = {c for _, _, cs in m.MODELL for c in cs}
        self.assertEqual(alle, set(dqs_prozesse.iso27001_alle()))
        self.assertEqual(sum(len(cs) for _, _, cs in m.MODELL), len(alle))   # jedes Kapitel/Control genau einmal
        self.assertEqual(m.nr_norm("K1"), "K01")
        self.assertEqual(m.nr_norm("P.14"), "P14")
        self.assertEqual(m.prozess_fuer("7.5.3"), "K01")
        self.assertEqual(m.prozess_fuer("A.8.8"), "P10")

    def test_ohne_tabelle_nach_modell(self):
        aid = audits.create_draft("DQS")["id"]
        for haken in ({"iso27001": True}, {"iso27001": True, "1b": True}):
            D = dqs_prozesse.aendern(aid, {"haken": haken})
            self.assertEqual([p["nr"] for p in D["prozesse"]], [nr for nr, _, _ in m.MODELL])
            self.assertEqual(D["prozesse"][0]["prozess"], "Kontext und ISMS")
            self.assertFalse(any(D["fehlend"].values()), D["fehlend"])

    def test_angaben_frueherer_themen_bleiben(self):
        """Eigner/Dokumente, die zu den früheren Themen-Prozessen (E.xx) eingetragen wurden, gehen nicht verloren."""
        aid = audits.create_draft("DQS")["id"]
        dqs_prozesse.aendern(aid, {"prozess": {"prozess": "Recht und Einhaltung", "eigner": "Jonas (ISB)",
                                               "refdok": "Rechtskataster (Version 2)"}})
        dqs_prozesse.aendern(aid, {"prozess": {"prozess": "Risikomanagement", "eigner": "CEO"}})
        ps = {p["nr"]: p for p in dqs_prozesse.aufbauen(aid)["prozesse"]}
        self.assertEqual(ps["P13"]["prozess"], "Recht und Einhaltung (Compliance)")
        self.assertEqual(ps["P13"]["eigner"], "Jonas (ISB)")
        self.assertEqual(ps["P13"]["refdok"], "Rechtskataster (Version 2)")
        self.assertEqual(ps["K03"]["eigner"], "CEO")
        # Ändert Ben den neuen Prozess, gilt seine neue Angabe
        dqs_prozesse.aendern(aid, {"prozess": {"prozess": "Recht und Einhaltung (Compliance)", "refdok": ""}})
        ps = {p["nr"]: p for p in dqs_prozesse.aufbauen(aid)["prozesse"]}
        self.assertEqual(ps["P13"]["refdok"], "")
        self.assertEqual(ps["P13"]["eigner"], "Jonas (ISB)")


if __name__ == "__main__":
    unittest.main()
