"""Tests KRITIS-Audit (Ben, 18.12.2026). Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import base64
import sys
import unicodedata
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import abrechnung, audits, kritis  # noqa: E402

VORLAGEN = ["A501-F-202_Vorlage.xlsm", "A501-F-203.xlsx", "A501-F-300.docx", "A501-VA-02.docx",
            "Eigenbewertung KRITIS_SzA.xlsx", "maengelliste-vorlage-1.4.xlsx", "Nachweisdokument_KI.pdf",
            "nachweisdokument-p-enwg.pdf", "nachweisdokument-p-neu.pdf", "PD-B_Prüfplan_SzA.xlsx", "PD.B_Prüfplan.xlsx",
            "S5_F050_Reisekosten-Aufstellung externe Auditoren.xlsx",
            "Selbsterklaerung_zur_allgemeinen_Eignung_der_pruefenden_Stelle.pdf",
            "Selbsterklaerung_zur_zusaetzlichen_Pruefverfahrenskompetenz_einer_Person.pdf", "Stundenaufteilung.xlsx"]
VALS = {"Organisation": "Stadtwerke Muster GmbH", "Strasse": "Weg 1", "PLZ": "12345", "Ort": "Musterstadt",
        "Auditbeauftragter": "Frau Kontakt", "Auditleiter": "Max Prüfer", "Von": "2027-03-01", "Bis": "2027-03-02"}


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass
    root = kritis.vorlagen_root()
    root.mkdir(parents=True, exist_ok=True)
    for n in VORLAGEN:   # macOS liefert Namen zerlegt (NFD)
        (root / unicodedata.normalize("NFD", n)).write_bytes(("Vorlage " + n).encode())


def _sel(aid):
    v = audits.templates_for_audit(aid)
    return {unicodedata.normalize("NFC", t["name"]): t for t in v["vorlagen"]}


class KritisTest(unittest.TestCase):

    def test_normales_tnc_audit_sieht_kritis_vorlagen_nicht(self):
        aid = audits.create_draft()["id"]
        namen = [t["rel_path"] for t in audits.templates_for_audit(aid)["vorlagen"]]
        self.assertFalse(any(n.upper().startswith("KRITIS/") for n in namen))

    def test_vorauswahl_je_umfang(self):
        a = audits.create_draft("TNC", art="kritis", variante="kritis")
        self.assertEqual((a["art"], a["variante"], a["zertstelle"]), ("kritis", "kritis", "TNC"))
        t = _sel(a["id"])
        self.assertNotIn("Stundenaufteilung.xlsx", t)
        self.assertFalse(any(n.startswith("S5_F050") for n in t))
        gewaehlt = {n for n, x in t.items() if x["ausgewaehlt"]}
        self.assertIn("Nachweisdokument_KI.pdf", gewaehlt)
        self.assertIn("PD.B_Prüfplan.xlsx", gewaehlt)
        self.assertNotIn("PD-B_Prüfplan_SzA.xlsx", gewaehlt)
        self.assertNotIn("A501-VA-02.docx", gewaehlt)
        self.assertEqual(t["PD-B_Prüfplan_SzA.xlsx"]["kritis_ordner"], "Dokumente BSI")
        self.assertEqual(t["A501-F-202_Vorlage.xlsm"]["kritis_ordner"], "Dokumente TNC")
        kritis.umfang_setzen(a["id"], "sza")
        gewaehlt = {n for n, x in _sel(a["id"]).items() if x["ausgewaehlt"]}
        self.assertIn("PD-B_Prüfplan_SzA.xlsx", gewaehlt)
        self.assertIn("nachweisdokument-p-enwg.pdf", gewaehlt)
        self.assertNotIn("Nachweisdokument_KI.pdf", gewaehlt)
        with self.assertRaises(audits.Fehler):
            audits.set_zertstelle(a["id"], "DQS")

    def test_anlegen_ordner_zuordnung_dashboard(self):
        aid = audits.create_draft("TNC", art="kritis", variante="kritis_sza")["id"]
        audits.update_stammdaten(aid, VALS)
        self.assertTrue(audits.validate(aid)["vollstaendig"])   # ohne Standard/Auditart/ZA
        audits.confirm(aid)
        r = audits.create_audit_folder(aid)
        folder = Path(r["ordner"])
        self.assertTrue(folder.name.endswith("_KRITIS"))
        bsi, tnc = folder / "Dokumente BSI", folder / "Dokumente TNC"
        self.assertTrue(bsi.is_dir() and tnc.is_dir())
        bsi_namen = {unicodedata.normalize("NFC", p.name) for p in bsi.iterdir()}
        self.assertIn("Nachweisdokument_KI.pdf", bsi_namen)
        self.assertIn("maengelliste-vorlage-1.4.xlsx", bsi_namen)
        self.assertIn("A501-F-202_Vorlage.xlsm", {p.name for p in tnc.iterdir()})
        self.assertFalse(any(p.is_file() for p in folder.iterdir()))   # nichts direkt im Auditordner

        F = kritis.freigabe(aid)
        st = {e["titel"]: e["status"] for g in F["gruppen"].values() for e in g}
        self.assertEqual(st["Nachweisdokument KI/KI* (vom Betreiber unterschrieben)"], "vorlage")   # nur leere Vorlage
        self.assertEqual(st["Prüfbericht (PDF)"], "fehlt")
        self.assertEqual(st["Kombi ISO 27001 (PDF, signiert – nur bei Kombination mit ISO 27001)"], "optional")

        daten = base64.b64encode(b"%PDF-1.4 Bericht").decode()
        r1 = kritis.ablegen(aid, "BSI", {"name": "Prüfbericht.pdf", "daten": daten})
        r2 = kritis.ablegen(aid, "BSI", {"name": "Prüfbericht.pdf", "daten": daten})
        self.assertEqual(r1["datei"], "Dokumente BSI/Prüfbericht.pdf")
        self.assertEqual(r2["datei"], "Dokumente BSI/Prüfbericht (2).pdf")   # nie überschreiben
        st = {e["titel"]: e["status"] for g in kritis.freigabe(aid)["gruppen"].values() for e in g}
        self.assertEqual(st["Prüfbericht (PDF)"], "ok")
        self.assertEqual(kritis.ablegen(aid, "BSI", {"name": "../x.pdf", "daten": daten})["datei"], "Dokumente BSI/x.pdf")
        with self.assertRaises(audits.Fehler):
            kritis.ablegen(aid, "XYZ", {"name": "x.pdf", "daten": daten})
        # Auditabrechnung gehört zu den TNC-Unterlagen
        self.assertEqual(abrechnung._ablage(aid), tnc / "Abrechnung")


if __name__ == "__main__":
    unittest.main()
