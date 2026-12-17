"""Tests Chatfenster zum Audit (Ben, 17.12.2026). Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, chat, db, ki  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class ChatTest(unittest.TestCase):

    def _audit(self):
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Beispiel AG", "Von": "2027-03-10", "Bis": "2027-03-08"})
        with db.tx() as c:
            c.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                      (aid, "feststellung", db.j({"einstufung": "NCB", "sachverhalt": "Keine Risikobewertung.", "_x": 1}), 1, db.now(), db.now()))
        return aid

    def test_kontext_enthaelt_auditdaten(self):
        aid = self._audit()
        text, gekuerzt = chat.kontext(aid, 50000)
        self.assertIn("Beispiel AG", text)
        self.assertIn("[Organisation]", text)
        self.assertIn("Keine Risikobewertung", text)
        self.assertIn("Audit bis liegt vor Audit von", text)   # Prüfung der App geht mit
        self.assertEqual(gekuerzt, [])
        kurz, gekuerzt = chat.kontext(aid, 500)
        self.assertLessEqual(len(kurz), 700)
        self.assertTrue(gekuerzt)

    def test_antwort_und_vorschlaege_nur_gueltige_felder(self):
        aid = self._audit()
        antwort = {"antwort": "Bis liegt vor Von.", "aenderungen": [
            {"feld": "Bis", "wert": "2027-03-12", "begruendung": "Plan endet am 12.03."},
            {"feld": "GibtEsNicht", "wert": "x", "begruendung": ""},
            {"feld": "Organisation", "wert": "Beispiel AG", "begruendung": "unverändert"}]}
        with mock.patch.object(ki, "wahl", return_value="lokal"), mock.patch.object(ki, "frage", return_value=antwort) as f:
            r = chat.antworten(aid, "Passen die Termine?", [{"rolle": "ich", "text": "Hallo"}])
        self.assertEqual(r["antwort"], "Bis liegt vor Von.")
        self.assertEqual([x["feld"] for x in r["aenderungen"]], ["Bis"])
        system, prompt = f.call_args[0][:2]
        self.assertIn("Private Kommunikation", system)     # PRIVAT_REGEL hängt immer an
        self.assertIn("Passen die Termine?", prompt)
        self.assertIn("Auditor: Hallo", prompt)
        # der Chat selbst ändert nichts
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Bis"], "2027-03-08")

    def test_ohne_ki(self):
        aid = self._audit()
        with mock.patch.object(ki, "wahl", return_value="aus"):
            with self.assertRaises(audits.Fehler):
                chat.antworten(aid, "Frage")


if __name__ == "__main__":
    unittest.main()
