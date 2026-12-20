"""Tests: „Transfer“ ist die Art des Audits, kein Status (Ben, 20.12.2026). Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, db, transfer, unternehmen  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class TransferStatusTest(unittest.TestCase):

    def setUp(self):
        self.aid = transfer.anlegen()["id"]
        transfer.werte_speichern(self.aid, {"firma": "Status Transfer AG"})

    def tearDown(self):
        audits.loeschen(self.aid)

    def test_neues_transferaudit_hat_normalen_status(self):
        a = audits.get_audit(self.aid)
        self.assertEqual((a["art"], a["status"]), ("transfer", "Entwurf"))

    def test_status_frei_setzbar_wie_bei_audits(self):
        self.assertEqual(audits.set_status(self.aid, "In Durchführung")["status"], "In Durchführung")
        with self.assertRaises(audits.Fehler):
            audits.set_status(self.aid, "Transfer")
        e = next(x for x in transfer.liste() if x["id"] == self.aid)
        self.assertEqual(e["status"], "In Durchführung")
        f = [x for s in unternehmen.uebersicht()["stellen"].values() for x in s if x["name"] == "Status Transfer AG"][0]
        self.assertEqual((f["aktuell"][0]["art"], f["aktuell"][0]["status"]), ("transfer", "In Durchführung"))

    def test_alter_status_transfer_wird_umgestellt(self):
        with db.tx() as con:
            con.execute("UPDATE audits SET status='Transfer' WHERE id=?", (self.aid,))
        db.init()
        self.assertEqual(audits.get_audit(self.aid)["status"], "Entwurf")


if __name__ == "__main__":
    unittest.main()
