"""Tests Startmaske: Unternehmen je Zertifizierungsstelle und Jahresreiter (Ben, 18.12.2026).
Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, unternehmen  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class UnternehmenTest(unittest.TestCase):

    def test_gruppierung_und_jahre(self):
        jahr = dt.date.today().year
        a1 = audits.create_draft("TNC")["id"]
        audits.update_stammdaten(a1, {"Organisation": "Startmaske GmbH", "Strasse": "Weg 1", "Ort": "Kiel",
                                      "Von": f"{jahr - 2}-05-04", "Bis": f"{jahr - 2}-05-05"})
        a2 = audits.create_draft("TNC")["id"]
        audits.update_stammdaten(a2, {"Organisation": "startmaske  gmbh", "Von": f"{jahr - 1}-05-04", "Bis": f"{jahr - 1}-05-05"})
        a3 = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(a3, {"Organisation": "Startmaske GmbH"})
        u = unternehmen.uebersicht()
        tnc = [f for f in u["stellen"]["TNC"] if f["key"] == "startmaske gmbh"]
        dqs = [f for f in u["stellen"]["DQS"] if f["key"] == "startmaske gmbh"]
        self.assertEqual(len(tnc), 1)
        self.assertEqual(len(dqs), 1)
        self.assertEqual({x["id"] for x in tnc[0]["audits"]}, {a1, a2})
        # aktuelles Jahr ganz links, auch ohne Audit; dann absteigend
        self.assertEqual(tnc[0]["jahre"], [str(jahr), str(jahr - 1), str(jahr - 2)])
        self.assertEqual(tnc[0]["aktuell"], [])
        # DQS-Entwurf ohne Datum zählt zum Anlagejahr
        self.assertEqual(dqs[0]["aktuell"][0]["id"], a3)

        # neues Audit aus der Startmaske: Organisation + Stammdaten der Organisation aus dem letzten Audit, Jahr gemerkt
        n = audits.create_draft("TNC", "Startmaske GmbH", str(jahr + 1), a1)
        self.assertEqual(n["stammdaten"]["Organisation"], "Startmaske GmbH")
        self.assertEqual(n["stammdaten"]["Strasse"], "Weg 1")
        self.assertEqual(n["stammdaten"]["Auditname"], "Startmaske GmbH")
        self.assertFalse(n["stammdaten"].get("Von"))
        f = unternehmen.firma_zu_audit(n["id"])
        self.assertEqual(f["audit_jahr"], str(jahr + 1))
        self.assertEqual(f["jahre"], [str(jahr), str(jahr - 1), str(jahr - 2), str(jahr + 1)])


if __name__ == "__main__":
    unittest.main()
