"""Tests Reiter „Veto-Prozess“ (Ben, 20.12.2026). Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations

import base64
import io
import sys
import unittest
from email.message import EmailMessage
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, config, dokfelder, ki, veto  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


AUS = {"bereit": False, "anbieter": "", "text": "aus"}
AN = {"bereit": True, "anbieter": "lokal", "text": ""}

MAIL = """Hallo Ben,

die Vetoprüfung ist erfolgt. Bitte folgende Punkte korrigieren:

1. Im Auditbericht fehlt im Geltungsbereich der Standort Hamburg.
2. Die Teilnehmerliste ist nicht unterschrieben.
- Zertifikatsbestellung: die Zertifikatsnummer ist falsch,
  bitte mit der Kalkulation abgleichen.

Viele Grüße
Erika Veto
"""


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def eml(text: str, anhang: tuple | None = None) -> bytes:
    m = EmailMessage()
    m["From"] = "Erika Veto <veto@example.org>"
    m["To"] = "auditor@example.org"
    m["Subject"] = "Vetoprüfung Muster GmbH"
    m.set_content(text)
    if anhang:
        m.add_attachment(anhang[1], maintype="text", subtype="plain", filename=anhang[0])
    return m.as_bytes()


def kommentierte_docx() -> bytes:
    import docx
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    d = docx.Document()
    p = d.add_paragraph()
    r = p.add_run("Der Geltungsbereich umfasst die Entwicklung von Software.")
    d.add_comment([r], text="Geltungsbereich weicht vom Zertifikat ab.", author="Erika Veto")
    p2 = d.add_paragraph("Das Audit fand am ")
    de = OxmlElement("w:del"); de.set(qn("w:id"), "91"); de.set(qn("w:author"), "Erika Veto")
    rr = OxmlElement("w:r"); dt = OxmlElement("w:delText"); dt.text = "10.02."; rr.append(dt); de.append(rr)
    ins = OxmlElement("w:ins"); ins.set(qn("w:id"), "92"); ins.set(qn("w:author"), "Erika Veto")
    rr2 = OxmlElement("w:r"); t = OxmlElement("w:t"); t.text = "11.02."; rr2.append(t); ins.append(rr2)
    p2._p.append(de); p2._p.append(ins)
    p2.add_run(" statt.")
    # eigener Kommentar des Auditleiters wird nicht als Veto-Punkt gelesen
    r3 = d.add_paragraph().add_run("Notiz")
    d.add_comment([r3], text="Eigene Erinnerung", author="Max Prüfer")
    bio = io.BytesIO()
    d.save(bio)
    return bio.getvalue()


def pdf_mit_kommentar() -> bytes:
    from pypdf import PdfWriter
    from pypdf.annotations import FreeText, Text
    w = PdfWriter()
    w.add_blank_page(595, 842)
    w.add_annotation(0, Text(text="Unterschrift des Auditleiters fehlt.", rect=(50, 700, 70, 720)))
    w.add_annotation(0, FreeText(text="Auditplan: Remote-Anteil prüfen", rect=(100, 500, 300, 540)))
    bio = io.BytesIO()
    w.write(bio)
    return bio.getvalue()


class LesenTest(unittest.TestCase):

    def test_lokal_aufzaehlung_ohne_anrede_und_gruss(self):
        ps = veto.lokal_punkte(MAIL)
        self.assertEqual(len(ps), 3)
        self.assertIn("Standort Hamburg", ps[0]["beanstandung"])
        self.assertIn("bitte mit der Kalkulation abgleichen", ps[2]["beanstandung"])
        self.assertFalse(any("Grüße" in p["beanstandung"] or "Erika" in p["beanstandung"] for p in ps))

    def test_lokal_absaetze(self):
        ps = veto.lokal_punkte("Sehr geehrter Herr Prüfer,\n\nder Auditplan nennt den falschen Auditleiter.\n\n"
                               "Die NC 2 hat kein Datum der Korrektur.\n\nMit freundlichen Grüßen\nVeto")
        self.assertEqual([p["beanstandung"][:12] for p in ps], ["der Auditpla", "Die NC 2 hat"])

    def test_docx_kommentare_und_ueberarbeitung(self):
        an = veto.docx_anmerkungen(kommentierte_docx())
        k = [x for x in an if x["herkunft"] == "kommentar"]
        self.assertEqual(len(k), 2)
        self.assertEqual(k[0]["zitat"], "Der Geltungsbereich umfasst die Entwicklung von Software.")
        self.assertEqual(k[0]["pruefer"], "Erika Veto")
        ae = [x for x in an if x["herkunft"] == "aenderung"]
        self.assertEqual(len(ae), 1)
        self.assertIn("„10.02.“ → „11.02.“", ae[0]["korrektur"])
        self.assertIn("10.02.", ae[0]["zitat"])
        self.assertNotIn("11.02.", ae[0]["zitat"])

    def test_pdf_kommentare(self):
        an = veto.pdf_anmerkungen(pdf_mit_kommentar())
        self.assertEqual(sorted(x["beanstandung"] for x in an), ["Auditplan: Remote-Anteil prüfen", "Unterschrift des Auditleiters fehlt."])
        self.assertTrue(all(x["stelle"] == "S. 1" for x in an))

    def test_eml_text_und_anhaenge(self):
        roh = eml(MAIL, ("Nachtrag.txt", b"4. Die Auditabrechnung fehlt."))
        t, von = veto.eml_text(roh)
        self.assertIn("Standort Hamburg", t)
        self.assertIn("Erika Veto", von)
        self.assertEqual([a["name"] for a in veto._eml_anhaenge(roh)], ["Nachtrag.txt"])

    def test_ziel(self):
        self.assertEqual(veto.ziel_finden("Die NC 2 hat kein Datum"), "feststellung")
        self.assertEqual(veto.ziel_finden("Im Auditplan fehlt die Pause"), "planung")
        self.assertEqual(veto.ziel_finden("Geltungsbereich unvollständig"), "stammdaten")
        self.assertEqual(veto.ziel_finden("Bitte nochmal ansehen"), "allgemein")


class AblaufTest(unittest.TestCase):
    # eigene Ablage, damit test_workflow (erwartet eine leere Ablage) unberührt bleibt
    @classmethod
    def setUpClass(cls):
        from app import config
        cls._alt = config.load().get("audit_ablage")
        config.save({"audit_ablage": str(tw.TMP / "ablage_veto")})

    @classmethod
    def tearDownClass(cls):
        from app import config
        config.save({"audit_ablage": cls._alt})

    def _audit(self):
        aid = tw.new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F207 - Auditbericht-2.docx", "A00F203 - Teilnehmerliste.docx"),
                               {**tw.VALS, "Organisation": "Veto Prüfling GmbH", "Auditleiter": "Max Prüfer"})
        audits.create_audit_folder(aid)
        return aid

    def test_ablegen_auswerten_zuordnen_anzeigen(self):
        aid = self._audit()
        with mock.patch.object(ki, "status", return_value=AUS):
            roh = eml(MAIL, ("Nachtrag.txt", b"Die Auditabrechnung fehlt noch komplett."))
            r = veto.ablegen(aid, [{"name": "Vetoprüfung.eml", "daten": b64(roh)}])
            self.assertEqual(len(r["neu"]), 2)   # Mail + Anhang
            self.assertEqual(veto.ablegen(aid, [{"name": "x.eml", "daten": b64(roh)}])["neu"], [])   # bytegleich
            e = veto.alle_auswerten(aid)
        self.assertEqual(e["fehler"], [])
        self.assertEqual(e["punkte"], 4)
        ord_ = Path(audits.get_audit(aid)["folder"]) / veto.ORDNER
        self.assertTrue((ord_ / "Vetoprüfung.eml").is_file())
        self.assertTrue((ord_ / "Nachtrag.txt").is_file())
        ps = veto.punkte(aid)
        doks = {d["datei"]: d["id"] for d in dokfelder.fuellstaende(aid)}
        bericht = next(p for p in ps if "Hamburg" in p["beanstandung"])
        self.assertEqual(bericht["doc_id"], doks["A00F207 - Auditbericht-2.docx"])
        self.assertEqual(bericht["pruefer"], "Erika Veto")
        tl = next(p for p in ps if "Teilnehmerliste" in p["beanstandung"])
        self.assertEqual(tl["doc_id"], doks["A00F203 - Teilnehmerliste.docx"])
        ab = next(p for p in ps if "Auditabrechnung" in p["beanstandung"])
        self.assertEqual(ab["ziel"], "abrechnung")
        # Anzeige im Dokument
        v = dokfelder.ansicht(aid, bericht["doc_id"])
        self.assertEqual([p["id"] for p in v["veto"]], [bericht["id"]])
        z = veto.zaehler(aid)
        self.assertEqual(z["offen"], 4)
        self.assertEqual(z["dok"][str(bericht["doc_id"])], 1)
        # abhaken; erneutes Auswerten lässt Bearbeitetes stehen
        veto.punkt_aendern(aid, bericht["id"], {"status": "korrigiert"})
        self.assertEqual(dokfelder.ansicht(aid, bericht["doc_id"])["veto"], [])
        mail_id = next(d["id"] for d in veto.uebersicht(aid)["dateien"] if d["name"] == "Vetoprüfung.eml")
        with mock.patch.object(ki, "status", return_value=AUS):
            r = veto.auswerten(aid, mail_id)
        self.assertEqual((r["punkte"], r["behalten"]), (2, 1))
        self.assertEqual(len(veto.punkte(aid)), 4)
        self.assertEqual(veto.zaehler(aid)["offen"], 3)
        # Zuordnung von Hand, Ablehnen mit Stellungnahme, Antwortliste
        veto.punkt_aendern(aid, tl["id"], {"status": "abgelehnt", "stellungnahme": "Liste ist unterschrieben (S. 2)."})
        self.assertIn("nicht geändert: Liste ist unterschrieben", veto.antwortliste(aid))
        with self.assertRaises(audits.Fehler):
            veto.punkt_aendern(aid, ab["id"], {"status": "egal"})
        # andere Audits sehen nichts
        aid2 = self._audit()
        self.assertEqual(veto.punkte(aid2), [])
        with self.assertRaises(audits.Fehler):
            veto.punkt_aendern(aid2, ab["id"], {"status": "korrigiert"})

    def test_kommentierte_auditdoku_und_ki(self):
        aid = self._audit()
        with mock.patch.object(ki, "status", return_value=AUS):
            veto.ablegen(aid, [{"name": "A00F207 - Auditbericht-2 (Veto).docx", "daten": b64(kommentierte_docx())}])
            e = veto.alle_auswerten(aid)
        self.assertEqual(e["punkte"], 2)   # Kommentar des Veto-Prüfers + Überarbeitung; eigener Kommentar fehlt
        doks = {d["datei"]: d["id"] for d in dokfelder.fuellstaende(aid)}
        self.assertTrue(all(p["doc_id"] == doks["A00F207 - Auditbericht-2.docx"] for p in veto.punkte(aid)))
        # Text mit KI: Dokument aus der Antwort
        antwort = {"punkte": [{"beanstandung": "Teilnehmer fehlen", "korrektur": "", "dokument": "A00F203 - Teilnehmerliste.docx",
                               "stelle": "", "zitat": "", "pruefer": ""}]}
        with mock.patch.object(ki, "status", return_value=AN), mock.patch.object(ki, "frage", return_value=antwort) as fr:
            r = veto.ablegen(aid, [{"name": "Mail.txt", "daten": b64("Bitte die Teilnehmer ergänzen.".encode())}])
            x = veto.auswerten(aid, r["neu"][0])
        self.assertEqual(x["punkte"], 1)
        self.assertIn("A00F207 - Auditbericht-2.docx", fr.call_args[0][1])   # Dokumentliste geht an die KI
        p = next(p for p in veto.punkte(aid) if p["beanstandung"] == "Teilnehmer fehlen")
        self.assertEqual(p["doc_id"], doks["A00F203 - Teilnehmerliste.docx"])

    def test_muendliche_rueckmeldung(self):
        aid = self._audit()
        with self.assertRaises(audits.Fehler):
            veto.muendlich(aid, "   ")
        r = veto.muendlich(aid, "- Die Teilnehmerliste ist nicht unterschrieben.\n- Im Auditbericht fehlt der Standort Hamburg.",
                           "Erika Veto", "2026-12-21")
        self.assertEqual(len(r["neu"]), 1)
        d = next(x for x in veto.uebersicht(aid)["dateien"] if x["id"] == r["neu"][0])
        self.assertEqual(d["name"], "Mündliche Rückmeldung 2026-12-21 (Erika Veto).txt")
        self.assertTrue(d["muendlich"])
        self.assertTrue((Path(audits.get_audit(aid)["folder"]) / veto.ORDNER / d["name"]).is_file())
        with mock.patch.object(ki, "status", return_value=AUS):
            e = veto.alle_auswerten(aid)
        self.assertEqual(e["punkte"], 2)
        ps = veto.punkte(aid)
        self.assertTrue(all(p["pruefer"] == "Erika Veto" and p["herkunft"] == "muendlich" for p in ps))
        doks = {x["datei"]: x["id"] for x in dokfelder.fuellstaende(aid)}
        self.assertEqual(next(p for p in ps if "Teilnehmerliste" in p["beanstandung"])["doc_id"], doks["A00F203 - Teilnehmerliste.docx"])
        with self.assertRaises(audits.Fehler):   # bytegleich schon abgelegt
            veto.muendlich(aid, "- Die Teilnehmerliste ist nicht unterschrieben.\n- Im Auditbericht fehlt der Standort Hamburg.", "Erika Veto", "2026-12-21")
        # Transkript mit KI: Hinweis auf mündliche Rückmeldung geht mit
        r = veto.muendlich(aid, "Prüfer: Bei der NC 2 fehlt das Datum. Auditor: Okay, mache ich.")
        antwort = {"punkte": [{"beanstandung": "Bei der NC 2 fehlt das Datum.", "korrektur": "", "dokument": "", "stelle": "", "zitat": "", "pruefer": ""}]}
        with mock.patch.object(ki, "status", return_value=AN), mock.patch.object(ki, "frage", return_value=antwort) as fr:
            x = veto.auswerten(aid, r["neu"][0])
        self.assertEqual(x["punkte"], 1)
        self.assertIn("mündlich", fr.call_args[0][1])

    def test_lehren_aus_korrigierten_punkten(self):
        from app import veto_lehren
        config.save({"veto_lehren": []})
        try:
            aid, aid2 = self._audit(), self._audit()
            text = "1. Im Auditbericht fehlt bei Veto Prüfling GmbH der Hinweis auf die Remote-Anteile."
            ids = []
            for a in (aid, aid2):
                r = veto.muendlich(a, text)
                with mock.patch.object(ki, "status", return_value=AUS):
                    veto.auswerten(a, r["neu"][0])
                ids.append(veto.punkte(a)[0]["id"])
            with mock.patch.object(ki, "status", return_value=AUS):
                veto.punkt_aendern(aid, ids[0], {"status": "korrigiert"})
                veto.punkt_aendern(aid2, ids[1], {"status": "korrigiert"})
            ls = veto_lehren.alle()
            self.assertEqual(len(ls), 1)                       # gleiche Lehre wird gezählt, nicht verdoppelt
            self.assertEqual(ls[0]["anzahl"], 2)
            self.assertNotIn("Veto Prüfling", ls[0]["regel"])  # ohne Kundennamen
            self.assertEqual(ls[0]["kennung"], "A00F207")
            self.assertTrue(veto.punkte(aid)[0]["lehre_id"])
            # wirkt in jeder KI-Anfrage und im passenden Dokument anderer Audits
            self.assertIn("Remote-Anteile", ki.system())
            self.assertNotIn("Remote-Anteile", ki.system(mit_lehren=False))
            aid3 = self._audit()
            doks = {d["datei"]: d["id"] for d in dokfelder.fuellstaende(aid3)}
            self.assertEqual(len(dokfelder.ansicht(aid3, doks["A00F207 - Auditbericht-2.docx"])["veto_lehren"]), 1)
            self.assertEqual(dokfelder.ansicht(aid3, doks["A00F203 - Teilnehmerliste.docx"])["veto_lehren"], [])
            # ausschalten: nicht mehr in der KI
            veto_lehren.aendern(ls[0]["id"], {"aktiv": False})
            self.assertNotIn("Remote-Anteile", ki.system())
            veto_lehren.aendern(ls[0]["id"], {"aktiv": True})
            # wieder offen: Quelle fällt weg; ohne Quelle verschwindet die Lehre
            veto.punkt_aendern(aid, ids[0], {"status": "offen"})
            self.assertEqual(veto_lehren.alle()[0]["anzahl"], 1)
            self.assertFalse(veto.punkte(aid)[0].get("lehre_id"))
            veto.punkt_aendern(aid2, ids[1], {"status": "abgelehnt", "stellungnahme": "passt doch"})
            self.assertEqual(veto_lehren.alle(), [])
            # KI formuliert die Regel; Arbeitsblatt-Lehren
            with mock.patch.object(ki, "status", return_value=AN), \
                    mock.patch.object(ki, "frage", return_value={"regel": "Teilnehmerliste vor Abgabe unterschreiben lassen.", "bereich": "Teilnehmer"}):
                p = veto.punkt_neu(aid, {"beanstandung": "Teilnehmer haben nicht unterschrieben"})
                veto.punkt_aendern(aid, p["id"], {"status": "korrigiert"})
            self.assertEqual(veto_lehren.alle()[0]["regel"], "Teilnehmerliste vor Abgabe unterschreiben lassen.")
            self.assertEqual(len(veto_lehren.fuer_ziel("teilnehmer")), 1)
            x = veto_lehren.neu({"regel": "Geltungsbereich wortgleich zum Zertifikat.", "bereich": "Zertifikatsbestellung"})
            self.assertTrue(x["von_hand"])
            with self.assertRaises(audits.Fehler):
                veto_lehren.aendern(x["id"], {"regel": " "})
            veto_lehren.loeschen(x["id"])
            self.assertEqual(len(veto_lehren.alle()), 1)
        finally:
            config.save({"veto_lehren": []})

    def test_msg_und_pfad(self):
        aid = self._audit()
        r = veto.ablegen(aid, [{"name": "../../Mail.msg", "daten": b64(b"x")}, {"name": "../../böse.txt", "daten": b64(b"Text der Rueckmeldung ist da.")}])
        self.assertEqual(len(r["neu"]), 1)
        self.assertIn(".msg", r["fehler"][0])
        p, name = veto.datei_pfad(aid, r["neu"][0])
        self.assertEqual(p.parent.resolve(), veto.datenordner(aid).resolve())
        self.assertEqual(name, "böse.txt")


if __name__ == "__main__":
    unittest.main()
