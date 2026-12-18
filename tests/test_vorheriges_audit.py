"""Tests Ablage „Vorherige Audits“ im Audittrail (Ben, 18.12.2026). Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import base64
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, audittrail, eigennotizen, ki, vorheriges_audit as va  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


def b64(t: str) -> str:
    return base64.b64encode(t.encode("utf-8")).decode()


AUS = {"bereit": False, "anbieter": "", "text": "aus"}
AN = {"bereit": True, "anbieter": "lokal", "text": ""}


class VorherigesAuditTest(unittest.TestCase):

    def _audit(self):
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Vorjahr GmbH", "Standard1": "ISO 27001", "Auditart1": "Überwachungsaudit",
                                       "Auditleiter": "Max Prüfer", "Von": "2027-05-03", "Bis": "2027-05-03"})
        eigennotizen._neu(aid, "audittag", {"datum": "2027-05-03", "stufe1": False, "beginn": "09:00", "zeilen": [
            {"prozess": "Kontext und ISMS", "dauer": 90, "auditor": "MP"},
            {"prozess": "Führungs- und Steuerungsprozess", "dauer": 60, "auditor": "MP"}]})
        return aid

    def _ablegen(self, aid, jahr="2025"):
        return va.ablegen(aid, jahr, [
            {"rel": "Audit 2025/Bericht/Auditbericht.txt", "daten": b64(
                "Auditbericht 2025\n\nEs wurde eine Nichtkonformität zur Risikobewertung festgestellt: die Risikobehandlung "
                "war nicht dokumentiert.\n\nVerbesserungspotenzial: Die Lieferantenbewertung sollte jährlich erfolgen.\n\n"
                "Seite 3")},
            {"rel": "Audit 2025/Fotos/bild.heic", "daten": b64("kein Text")},
            {"rel": "Audit 2025/.DS_Store", "daten": b64("x")},
            {"rel": "../../boese.txt", "daten": b64("Nichtkonformität beim Zugriffsschutz ist offen geblieben.")},
        ], "Audit 2025")

    def test_ablegen_ohne_ueberschreiben_und_ohne_pfadausbruch(self):
        aid = self._audit()
        r = self._ablegen(aid)
        self.assertEqual(sorted(r["neu"]), ["Audit 2025/Bericht/Auditbericht.txt", "Audit 2025/Fotos/bild.heic", "boese.txt"])
        self.assertEqual(r["uebersprungen"], ["Audit 2025/.DS_Store"])
        self.assertIsNone(r["im_auditordner"])   # Auditordner noch nicht angelegt
        r2 = self._ablegen(aid)
        self.assertEqual(r2["neu"], [])          # bytegleich → nicht doppelt
        self.assertEqual(len(r2["doppelt"]), 3)
        doks = [d for d in audittrail._items(aid, "atdokument") if d.get("phase") == "vorheriges"]
        self.assertEqual(len(doks), 2)           # .heic nur abgelegt, nicht analysierbar
        for d in doks:
            self.assertTrue((audittrail.ordner(aid) / d["datei"]).resolve().is_relative_to(audittrail.ordner(aid).resolve())
                            if hasattr(Path, "is_relative_to") else True)
        with self.assertRaises(audits.Fehler):
            va.ablegen(aid, "24", [])
        # Dokumente früherer Audits gehören nicht zu den Dokumenten der Organisation
        self.assertEqual(audittrail._hashes(aid), set())

    def test_analyse_ohne_ki_und_auditordner(self):
        aid = self._audit()
        self._ablegen(aid)
        with mock.patch.object(ki, "status", return_value=AUS), mock.patch.object(ki, "wahl", return_value="aus"):
            r = va.analysieren(aid, "2025")
        self.assertEqual(r["dokumente"], 2)
        self.assertGreaterEqual(r["befunde"], 2)
        D = audittrail.uebersicht(aid)
        bs = [b for b in D["befunde"] if b.get("quelle") == "vorheriges"]
        self.assertTrue(any("Nichtkonformität" in b["titel"] for b in bs))
        self.assertTrue(all(b["art"] == "offen" and b["jahr"] == "2025" for b in bs))
        nc = next(b for b in bs if "Risikobewertung" in b["zitat"])
        self.assertTrue(nc["zitat_belegt"])
        # Änderungen seit 2025 aus dem Katalog (NIS2-Umsetzungsgesetz 06.12.2025, Ende Übergangsfrist 27001:2013)
        fr = [f for f in D["fragen"] if f.get("quelle") == "aenderung"]
        self.assertTrue(any("NIS2" in f["hinweis"] for f in fr))
        self.assertFalse(any("Klimawandel" in f["hinweis"] for f in fr))   # 2024 → vor dem Audit 2025
        v = D["vorherige"][0]
        self.assertEqual((v["jahr"], v["dateien"], v["lesbar"], v["status"]), ("2025", 3, 2, "analysiert"))
        # erneut analysieren: unbearbeitete werden ersetzt, abgehakte bleiben
        audittrail.aendern(aid, "befund", nc["_id"], {"status": "besprochen"})
        with mock.patch.object(ki, "status", return_value=AUS), mock.patch.object(ki, "wahl", return_value="aus"):
            va.analysieren(aid, "2025")
        bs2 = [b for b in audittrail.uebersicht(aid)["befunde"] if b.get("quelle") == "vorheriges"]
        self.assertEqual(len(bs2), len(bs))
        self.assertTrue(any(b["_id"] == nc["_id"] and b["status"] == "besprochen" for b in bs2))
        # Auditordner später angelegt → Kopie unter „Vorherige Audits/2025“, nichts überschrieben
        ordner = tw.TMP / f"auditordner_{aid}"
        ordner.mkdir()
        (ordner / "Vorherige Audits" / "2025" / "Audit 2025" / "Bericht").mkdir(parents=True)
        (ordner / "Vorherige Audits" / "2025" / "Audit 2025" / "Bericht" / "Auditbericht.txt").write_text("anders")
        with tw.db.tx() as c:
            c.execute("UPDATE audits SET folder=? WHERE id=?", (str(ordner), aid))
        v = audittrail.uebersicht(aid)["vorherige"][0]
        self.assertEqual(v["im_auditordner"], 3)
        self.assertEqual((ordner / "Vorherige Audits/2025/Audit 2025/Bericht/Auditbericht.txt").read_text(), "anders")
        self.assertTrue((ordner / "Vorherige Audits/2025/Audit 2025/Bericht/Auditbericht (2).txt").is_file())
        self.assertTrue((ordner / "Vorherige Audits/2025/boese.txt").is_file())
        # Auditordner-Scan: Unterlagen früherer Audits sind keine Dokumente dieses Audits
        self.assertFalse(any("Vorherige Audits" in d["rel_path"] for d in audits.scan_audit_folder(aid)))
        # Entfernen: Trail bereinigt, Kopie im Auditordner bleibt
        va.entfernen(aid, "2025")
        D = audittrail.uebersicht(aid)
        self.assertEqual(D["vorherige"], [])
        self.assertFalse(any(b.get("quelle") == "vorheriges" and b["status"] == "offen" for b in D["befunde"]))
        self.assertFalse(any(f.get("quelle") == "aenderung" for f in D["fragen"]))
        self.assertTrue((ordner / "Vorherige Audits/2025/boese.txt").is_file())

    def test_analyse_mit_ki(self):
        aid = self._audit()
        self._ablegen(aid, "2024")
        gesehen = {}

        def frage(system, prompt, zweck="", schema=None, bilder=None):
            gesehen.setdefault(zweck, []).append(prompt)
            if zweck == "audittrail_vorherige":
                if "Risikobewertung" not in prompt:
                    return {"befunde": []}
                return {"befunde": [
                    {"art": "feststellung", "titel": "NC Risikobehandlung verifizieren", "beschreibung": "NC aus 2024",
                     "stellen": [2], "zitat": "die Risikobehandlung war nicht dokumentiert", "einstufung": "", "normbezug": "ISO 27001 6.1.3",
                     "session": "", "frage": "Wie wurde die NC behoben?"}]}
            if zweck == "audittrail_aenderungen":
                return {"aenderungen": [{"titel": "Amd 1:2024", "art": "norm", "datum": "2024-02-23", "sachverhalt": "Klimawandel",
                                         "quelle": "ISO", "frage": "Wie wurde der Klimawandel bewertet?", "normbezug": "ISO 27001 4.1",
                                         "session": "allgemein"}]}
            return {}
        with mock.patch.object(ki, "frage", frage), mock.patch.object(ki, "status", return_value=AN), mock.patch.object(ki, "wahl", return_value="lokal"):
            r = va.analysieren(aid, "2024")
        self.assertEqual(r["befunde"], 1)
        self.assertIn("Audits 2024", gesehen["audittrail_vorherige"][0])
        self.assertIn("NC Risikobehandlung verifizieren", gesehen["audittrail_aenderungen"][0])
        D = audittrail.uebersicht(aid)
        b = next(x for x in D["befunde"] if x.get("quelle") == "vorheriges")
        self.assertEqual(b["art"], "offen")   # keine neuen Feststellungen aus Altunterlagen
        self.assertTrue(b["zitat_belegt"])
        self.assertEqual(b["dokument_name"], "2024: Audit 2025/Bericht/Auditbericht.txt")
        f = next(x for x in D["fragen"] if x.get("quelle") == "aenderung")
        self.assertIn("Norm: Amd 1:2024 (23.02.2024)", f["hinweis"])
        # Unterlagen früherer Audits laufen nicht bei „Alle Dokumente prüfen“ mit
        with self.assertRaises(audits.Fehler):
            audittrail.alle_pruefen(aid)


if __name__ == "__main__":
    unittest.main()
