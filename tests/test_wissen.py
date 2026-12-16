"""Tests der Wissensablage (Ablage, Abschnitte, Suche, KI-Kontext). Ausführen: python3 -m unittest discover -s tests"""
import base64
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import wissen  # noqa: E402

NORM = """ISO/IEC 27002:2022 Informationssicherheitsmaßnahmen (Testauszug, frei formuliert)
Inhaltsverzeichnis
8.8 Handhabung von technischen Schwachstellen ........ 115
8.9 Konfigurationsmanagement ........ 117
5.9 Inventar der Informationen und anderen damit verbundenen Werte
Ein Inventar der Werte einschließlich der Eigentümer sollte erstellt und gepflegt werden.
8.1 Endpunktgeräte des Benutzers
Informationen, die auf Endpunktgeräten gespeichert oder verarbeitet werden, sollten geschützt werden.
Die Geräte sollten zentral verwaltet werden.
8.8 Handhabung von technischen Schwachstellen
Informationen über technische Schwachstellen verwendeter Informationssysteme sollten eingeholt werden.
Sicherheitsupdates und Patches sollten zeitnah installiert werden; der Patchstand der Endgeräte ist zu überwachen.
Werkzeuge zur Softwareverteilung sollten auf korrekte Meldungen geprüft werden.
8.9 Konfigurationsmanagement
Konfigurationen einschließlich Sicherheitskonfigurationen sollten festgelegt und überwacht werden.
"""

GESETZ = """BSI-Gesetz (Testauszug)
§ 8a Sicherheit in der Informationstechnik Kritischer Infrastrukturen
Betreiber Kritischer Infrastrukturen sind verpflichtet, angemessene organisatorische und technische Vorkehrungen zu treffen.
"""


class WissenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="am-wissen-"))
        (self.tmp / "ablage").mkdir()
        self.p = [mock.patch.object(wissen, "ordner", lambda: self.tmp / "ablage"),
                  mock.patch.object(wissen, "_index_datei", lambda: self.tmp / "wissen.sqlite"),
                  mock.patch.object(wissen.config, "load", lambda: {})]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _ablegen(self, name, text, **angaben):
        return wissen.hochladen([{"name": name, "daten": base64.b64encode(text.encode()).decode()}], angaben)

    def test_ablage_und_suche(self):
        r = self._ablegen("ISO 27002 Auszug.txt", NORM)
        self.assertEqual(len(r["abgelegt"]), 1)
        self._ablegen("BSIG.txt", GESETZ)
        doks = wissen.liste()["dokumente"]
        self.assertEqual(len(doks), 2)
        self.assertTrue(all(d["status"] == "bereit" for d in doks))
        norm = next(d for d in doks if "27002" in d["titel"])
        self.assertEqual(norm["kategorie"], "Norm")
        self.assertEqual(next(d for d in doks if d["id"] != norm["id"])["kategorie"], "Gesetz / Verordnung")

        fest = ("Der Patchstand der macOS-Endgeräte ist unzureichend; nur 9 von 17 Geräten befinden sich auf dem "
                "aktuellen Stand. Zudem meldet Jamf fälschlicherweise keine verfügbaren Updates.")
        treffer = wissen.suchen(fest, limit=5)
        self.assertTrue(treffer)
        self.assertEqual(treffer[0]["kennung"], "8.8")
        # Inhaltsverzeichniszeile ist keine Überschrift
        self.assertFalse(any("....." in t["ueberschrift"] for t in treffer))

        kap = wissen.kapitel(fest, filter="27002")
        self.assertEqual(kap[0]["kennung"], "8.8")
        self.assertIn("Schwachstellen", kap[0]["titel"])
        self.assertIn("8.1", [k["kennung"] for k in kap])

        # Kennung direkt
        self.assertEqual(wissen.suchen("§ 8a")[0]["kennung"], "§ 8a")

        k = wissen.ki_kontext(fest)
        self.assertIn("8.8 Handhabung", k)
        # Haken „KI“ aus → nicht im Kontext
        wissen.aendern(norm["id"], {"ki": False})
        self.assertNotIn("8.8 Handhabung", wissen.ki_kontext(fest))

    def test_doppelt_und_entfernen(self):
        self._ablegen("a.txt", NORM)
        r = self._ablegen("b.txt", NORM)
        self.assertEqual(r["abgelegt"], [])
        self.assertEqual(len(r["doppelt"]), 1)
        # gleicher Name, anderer Inhalt → nicht überschreiben
        r = self._ablegen("a.txt", GESETZ)
        self.assertEqual(r["abgelegt"], ["a (2).txt"])
        did = wissen.liste()["dokumente"][0]["id"]
        wissen.entfernen(did)
        self.assertEqual(len(wissen.liste()["dokumente"]), 1)
        self.assertTrue(list((self.tmp / "ablage" / ".entfernt").rglob("*.txt")))

    def test_finder_ablage_und_titel(self):
        (self.tmp / "ablage" / "Whitepaper Cloud.md").write_text("Cloud-Sicherheit und Mandantentrennung " * 10, encoding="utf-8")
        r = wissen.abgleichen()
        self.assertEqual(r["neu"], 1)
        d = wissen.liste()["dokumente"][0]
        wissen.aendern(d["id"], {"titel": "Mein Whitepaper", "schlagworte": "Cloud"})
        t = wissen.suchen("Mandantentrennung")
        self.assertEqual(t[0]["titel"], "Mein Whitepaper")
        self.assertEqual(wissen.abgleichen()["geaendert"], 0)

    def test_ohne_fts(self):
        with mock.patch.object(wissen, "_fts", False):
            self._ablegen("ISO 27002.txt", NORM)
            t = wissen.suchen("Patchstand Endgeräte Updates")
            self.assertEqual(t[0]["kennung"], "8.8")


if __name__ == "__main__":
    unittest.main()
