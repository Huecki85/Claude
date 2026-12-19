"""Tests Finder-Tags je Zertifizierungsstelle (Ben, 19.12.2026). Lesen/Schreiben des Attributs wird simuliert.
Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, config, db, finder_tags  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class FinderTagsTest(unittest.TestCase):

    def setUp(self):
        self.tags = {}
        self._alt = (finder_tags.lesen, finder_tags.schreiben)
        finder_tags.lesen = lambda p: list(self.tags.get(str(p), []))
        finder_tags.schreiben = lambda p, e: self.tags.__setitem__(str(p), list(e))

    def tearDown(self):
        finder_tags.lesen, finder_tags.schreiben = self._alt
        org = config.expand(config.load()["audit_ablage"]) / "Tag GmbH"
        if org.exists():   # andere Tests erwarten eine Ablage ohne Word-Dateien
            shutil.rmtree(org)
        with db.tx() as con:
            con.execute("UPDATE audits SET folder=NULL WHERE folder LIKE ?", ("%/Tag GmbH/%",))

    def _audit_mit_ordner(self, stelle: str, org: str, name: str) -> tuple[str, Path]:
        aid = audits.create_draft(stelle)["id"]
        root = config.expand(config.load()["audit_ablage"])
        ordner = root / org / name
        (ordner / ".auditmanager").mkdir(parents=True)
        (ordner / "Screenshots").mkdir()
        (ordner / "A00F212 - Notizen.docx").write_bytes(b"x")
        (ordner / "Screenshots" / "2026_12_19_Bild.png").write_bytes(b"x")
        (ordner / ".auditmanager" / "audit.json").write_text("{}")
        with db.tx() as con:
            con.execute("UPDATE audits SET folder=? WHERE id=?", (str(ordner), aid))
        return aid, ordner

    def test_tags_je_stelle(self):
        aid, ordner = self._audit_mit_ordner("TNC", "Tag GmbH", "2026_Tag GmbH")
        doc = ordner / "A00F212 - Notizen.docx"
        self.tags[str(doc)] = ["Wichtig\n6"]       # Bens eigener Tag bleibt
        finder_tags.audit_taggen(aid)
        for p in (ordner, ordner / "Screenshots", ordner / "Screenshots" / "2026_12_19_Bild.png"):
            self.assertEqual(self.tags[str(p)], ["TNC\n4"], p)
        self.assertEqual(self.tags[str(doc)], ["Wichtig\n6", "TNC\n4"])
        self.assertNotIn(str(ordner / ".auditmanager" / "audit.json"), self.tags)
        self.assertEqual(self.tags[str(ordner.parent)], ["TNC\n4"])

        # zweites Audit derselben Organisation bei DQS: Organisationsordner trägt beide Tags
        aid2, ordner2 = self._audit_mit_ordner("DQS", "Tag GmbH", "2026_Tag GmbH_DQS")
        finder_tags.audit_taggen(aid2)
        self.assertEqual(self.tags[str(ordner2 / "A00F212 - Notizen.docx")], ["DQS\n3"])
        self.assertEqual(self.tags[str(ordner.parent)], ["TNC\n4", "DQS\n3"])

        # Wechsel der Zertifizierungsstelle: alter Tag weg, eigener bleibt
        audits.set_zertstelle(aid, "DQS")
        self.assertEqual(self.tags[str(doc)], ["Wichtig\n6", "DQS\n3"])
        self.assertEqual(self.tags[str(ordner)], ["DQS\n3"])
        self.assertEqual(self.tags[str(ordner.parent)], ["DQS\n3"])

        # alle nachträglich: nichts mehr zu tun
        self.assertEqual(finder_tags.alle_taggen(), 0)


if __name__ == "__main__":
    unittest.main()
