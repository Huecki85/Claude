"""Tests leere A00F500 als Transfer-Vorlage unter Auditvorlagen/TNC/Transferaudit (Ben, 20.12.2026).
Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import base64
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, transfer  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class TransferVorlageTest(unittest.TestCase):

    def setUp(self):
        self.ordner = transfer.vorlagen_ordner()
        shutil.rmtree(self.ordner, ignore_errors=True)
        audits.template_root("TNC").mkdir(parents=True, exist_ok=True)
        self.angelegt = []

    def tearDown(self):   # Ablauf-Tests in test_workflow erwarten eine leere Transferliste
        for aid in self.angelegt:
            audits.loeschen(aid)
        shutil.rmtree(self.ordner, ignore_errors=True)

    def _anlegen(self):
        a = transfer.anlegen()
        self.angelegt.append(a["id"])
        return a

    def test_mitgelieferte_vorlage_ist_leer_und_passt(self):
        with zipfile.ZipFile(transfer.MITGELIEFERT) as z:
            xml = z.read("word/document.xml").decode()
            fuss = z.read("word/footer1.xml").decode()
        self.assertNotIn('w14:checked w14:val="1"', xml)
        for t in ("TWL", "Hücker", "Scherr", "DEKRA", "Saarland", "8003079609", "Share Point", "tagesaktuell"):
            self.assertNotIn(t, xml + fuss)
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(transfer.ausfuellen(transfer.MITGELIEFERT, Path(td) / "p.docx", {}), [])

    def test_neues_transferaudit_legt_vorlage_ab_und_nutzt_sie(self):
        self.assertFalse(self.ordner.exists())
        self._anlegen()
        p = self.ordner / "A00F500.docx"
        self.assertTrue(p.is_file())
        self.assertEqual(p.read_bytes(), transfer.MITGELIEFERT.read_bytes())
        self.assertEqual(transfer.vorlage_pfad(), p)
        # normale TNC-Audits bieten die Transfer-Vorlage nicht zur Auswahl an
        aid = audits.create_draft()["id"]
        self.angelegt.append(aid)
        namen = [t["rel_path"] for t in audits.templates_for_audit(aid)["vorlagen"]]
        self.assertFalse(any(n.lower().startswith("transferaudit/") for n in namen))

    def test_vorhandene_vorlage_bleibt_unveraendert(self):
        self.ordner.mkdir(parents=True)
        eigene = self.ordner / "A00F500 - eigene.docx"
        shutil.copyfile(transfer.MITGELIEFERT, eigene)
        with open(eigene, "ab") as fh:
            fh.write(b"\0")
        roh = eigene.read_bytes()
        self._anlegen()
        self.assertEqual(sorted(x.name for x in self.ordner.iterdir()), [eigene.name])
        self.assertEqual(eigene.read_bytes(), roh)
        self.assertEqual(transfer.vorlage_pfad(), eigene)

    def test_vorlage_aus_der_app_geht_in_die_auditvorlagen(self):
        self._anlegen()
        roh = transfer.MITGELIEFERT.read_bytes()
        r = transfer.vorlage_ablegen({"name": "A00F500 neu.docx", "daten": base64.b64encode(roh).decode()})
        self.assertEqual(Path(r["vorlage"]).parent, self.ordner)
        self.assertEqual([x.name for x in transfer._kandidaten(self.ordner)], ["A00F500.docx"])
        self.assertTrue(any((self.ordner / ".sicherungen").rglob("A00F500.docx")))


if __name__ == "__main__":
    unittest.main()
