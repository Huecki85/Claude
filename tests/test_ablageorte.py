"""Tests Ablageorte in den Einstellungen und zusätzliche Ablage der Belege (Ben, 19.12.2026).
Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations

import base64
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
import shutil  # noqa: E402

from app import ablageorte, abrechnung, audits, config, db, ki  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class AblageorteTest(unittest.TestCase):

    def tearDown(self):
        config.save({"belege_zusatzordner": "", "ich": ""})

    def _aufraeumen(self, aid: str, org: Path) -> None:
        shutil.rmtree(org, ignore_errors=True)   # andere Tests erwarten eine Ablage ohne Word-Dateien
        with db.tx() as con:
            for t in ("items", "documents"):
                con.execute(f"DELETE FROM {t} WHERE audit_id=?", (aid,))
            con.execute("DELETE FROM audits WHERE id=?", (aid,))

    def test_setzen_und_liste(self):
        ziel = tw.TMP / "icloud" / "Belege"
        with self.assertRaises(audits.Fehler):           # übergeordneter Ordner fehlt → nichts still anlegen
            ablageorte.setzen("belege_zusatzordner", str(ziel))
        with self.assertRaises(audits.Fehler):
            ablageorte.setzen("belege_zusatzordner", "relativ/belege")
        with self.assertRaises(audits.Fehler):
            ablageorte.setzen("datenordner", "/tmp")
        ziel.parent.mkdir(parents=True)
        d = ablageorte.setzen("belege_zusatzordner", str(ziel))
        self.assertTrue(ziel.is_dir())
        o = {x["key"]: x for x in d["orte"]}
        self.assertTrue(o["belege_zusatzordner"]["vorhanden"])
        self.assertTrue(o["datenordner"]["fest"])
        self.assertEqual(set(o), {"audit_ablage", "vorlagen_ordner", "belege_zusatzordner", "screenshot_ordner", "datenordner"})
        # leer: Zusatzablage aus; Audit-Ablage zurück auf die Voreinstellung
        self.assertEqual(ablageorte.setzen("belege_zusatzordner", "")["orte"][2]["wert"], "")
        alt = config.load()["audit_ablage"]
        try:
            ablageorte.setzen("audit_ablage", "")
            self.assertEqual(config.load()["audit_ablage"], config.load_defaults()["audit_ablage"])
        finally:
            config.save({"audit_ablage": alt})

    def test_belege_zusaetzlich_ablegen(self):
        vals = {**tw.VALS, "Organisation": "Beleg GmbH", "Auditleiter": "Anna Leit", "Auditor1": "Bernd Zwei"}
        aid = tw.new_confirmed(("A00F200 - Stammdatenblatt.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        self.addCleanup(self._aufraeumen, aid, folder.parent)
        config.save({"ich": "Anna Leit"})
        texte = {"Hotel.pdf": "Hotel Alster\nNetto 200,00\nGesamt 214,00", "Taxi.pdf": "Taxi\nNetto 20,00 Brutto 21,40",
                 "Taxi Zwei.pdf": "Taxi\nNetto 10,00 Brutto 10,70"}
        b64 = base64.b64encode(b"%PDF-1").decode()
        with mock.patch.object(abrechnung, "text_von", lambda p: texte[p.name]), mock.patch.object(ki, "wahl", return_value="aus"):
            u = abrechnung.ablegen(aid, [{"name": "Hotel.pdf", "daten": b64}])   # noch keine Zusatzablage
            self.assertEqual((u["zusatzordner"], u["zusatz_offen"]), ("", 0))
            basis = tw.TMP / "zusatz"
            basis.mkdir()
            ablageorte.setzen("belege_zusatzordner", str(basis))
            u = abrechnung.ablegen(aid, [{"name": "Taxi.pdf", "daten": b64}])
            u = abrechnung.ablegen(aid, [{"name": "Taxi Zwei.pdf", "daten": b64}], auditor="Bernd Zwei", co=True)
        ziel = basis / folder.parent.name / folder.name
        self.assertEqual(u["zusatz_ziel"], str(ziel))
        self.assertTrue((ziel / "Taxi.pdf").is_file())
        self.assertFalse((ziel / "Taxi Zwei.pdf").exists())          # Co-Belege werden nicht kopiert
        self.assertTrue((folder / "Abrechnung" / "Anna Leit" / "Taxi.pdf").is_file())   # Original bleibt in der Auditdoku
        self.assertEqual(u["zusatz_offen"], 1)                         # Hotel von vorher
        # Nachholen: Hotel kopieren; eine gleichnamige fremde Datei wird nicht überschrieben
        (ziel / "Hotel.pdf").write_bytes(b"anderer Inhalt")
        u = abrechnung.zusatz_nachholen(aid)
        self.assertEqual((u["kopiert"], u["zusatz_offen"]), (1, 0))
        self.assertEqual((ziel / "Hotel.pdf").read_bytes(), b"anderer Inhalt")
        self.assertEqual((ziel / "Hotel (2).pdf").read_bytes(), b"%PDF-1")
        # gleiche Datei liegt schon dort → keine zweite Kopie
        hotel = next(b for b in u["belege"] if b["name"] == "Hotel.pdf")
        d = dict(hotel); d.pop("zusatz_pfad")
        abrechnung._zusatz_kopieren(aid, Path(hotel["pfad"]), d)
        self.assertEqual(d["zusatz_pfad"], str(ziel / "Hotel (2).pdf"))
        self.assertFalse((ziel / "Hotel (3).pdf").exists())
        # Zusatzordner nicht erreichbar → Beleg wird trotzdem abgelegt, Hinweis am Beleg
        config.save({"belege_zusatzordner": str(tw.TMP / "weg")})
        with mock.patch.object(abrechnung, "text_von", lambda p: "Parken Netto 5,00 Brutto 5,95"), mock.patch.object(ki, "wahl", return_value="aus"):
            u = abrechnung.ablegen(aid, [{"name": "Parken.pdf", "daten": b64}])
        p = next(b for b in u["belege"] if b["name"] == "Parken.pdf")
        self.assertIn("Nicht in die zusätzliche Ablage kopiert", p["zusatz_fehler"])
        self.assertTrue(Path(p["pfad"]).is_file())


if __name__ == "__main__":
    unittest.main()
