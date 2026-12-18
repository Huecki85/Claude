"""DQS-Prozessmodell K01–K04, P01–P14 (Ben, 18.12.2026). Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, dqs_prozesse, dqs_prozessmodell as m  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


class ProzessmodellTest(unittest.TestCase):
    def test_modell_deckt_iso27001_ab(self):
        alle = {c for _, _, cs in m.MODELL for c in cs}
        self.assertEqual(alle, set(dqs_prozesse.iso27001_alle()))
        self.assertEqual(sum(len(cs) for _, _, cs in m.MODELL), len(alle))   # jedes Kapitel/Control genau einmal
        self.assertEqual(m.nr_norm("K1"), "K01")
        self.assertEqual(m.nr_norm("P.14"), "P14")
        self.assertEqual(m.prozess_fuer("7.5.3"), "K01")
        self.assertEqual(m.prozess_fuer("A.8.8"), "P10")

    def test_ohne_tabelle_nach_modell(self):
        aid = audits.create_draft("DQS")["id"]
        for haken in ({"iso27001": True}, {"iso27001": True, "1b": True}):
            D = dqs_prozesse.aendern(aid, {"haken": haken})
            self.assertEqual([p["nr"] for p in D["prozesse"]], [nr for nr, _, _ in m.MODELL])
            self.assertEqual(D["prozesse"][0]["prozess"], "Kontext und ISMS")
            self.assertFalse(any(D["fehlend"].values()), D["fehlend"])

    def test_angaben_frueherer_themen_bleiben(self):
        """Eigner/Dokumente, die zu den früheren Themen-Prozessen (E.xx) eingetragen wurden, gehen nicht verloren."""
        aid = audits.create_draft("DQS")["id"]
        dqs_prozesse.aendern(aid, {"prozess": {"prozess": "Recht und Einhaltung", "eigner": "Jonas (ISB)",
                                               "refdok": "Rechtskataster (Version 2)"}})
        dqs_prozesse.aendern(aid, {"prozess": {"prozess": "Risikomanagement", "eigner": "CEO"}})
        ps = {p["nr"]: p for p in dqs_prozesse.aufbauen(aid)["prozesse"]}
        self.assertEqual(ps["P13"]["prozess"], "Recht und Einhaltung (Compliance)")
        self.assertEqual(ps["P13"]["eigner"], "Jonas (ISB)")
        self.assertEqual(ps["P13"]["refdok"], "Rechtskataster (Version 2)")
        self.assertEqual(ps["K03"]["eigner"], "CEO")
        # Ändert Ben den neuen Prozess, gilt seine neue Angabe
        dqs_prozesse.aendern(aid, {"prozess": {"prozess": "Recht und Einhaltung (Compliance)", "refdok": ""}})
        ps = {p["nr"]: p for p in dqs_prozesse.aufbauen(aid)["prozesse"]}
        self.assertEqual(ps["P13"]["refdok"], "")
        self.assertEqual(ps["P13"]["eigner"], "Jonas (ISB)")


if __name__ == "__main__":
    unittest.main()


class ProzessExportTest(unittest.TestCase):
    """Ben (18.12.2026): Die exportierte Tabelle ließ sich im DQS Audit-Manager nicht einlesen."""
    ZEILEN = [["K01", "Kontext und ISMS", "Ja", "ISO 27001:2022", "4.1;4.2", "GF", "Handbuch (Version 1)", ""],
              ["P04", "Personalsicherheit", "Ja", "ISO 27001:2022", "A.6.01", "HR", "", ""],
              ["P11", "Aufrechterhaltung der Informationssicherheit", "Ja", "ISO 27001:2022", "A.5.29", "CTO", "", ""]]

    def test_neue_datei_wie_dqs(self):
        import io, zipfile
        roh = dqs_prozesse._neu(self.ZEILEN, dqs_prozesse.DQS_STANDARD)
        z = zipfile.ZipFile(io.BytesIO(roh))
        self.assertIn("<cp:keywords>AM3(de)</cp:keywords>", z.read("docProps/core.xml").decode())
        self.assertNotIn("openpyxl", z.read("docProps/core.xml").decode())
        self.assertEqual(dqs_prozesse.lesen(roh)["standards"], ["ISO 27001:2022"])
        s = z.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn('showErrorMessage="1"', s)
        self.assertNotIn("ISO/IEC", s)
        k = z.read("xl/worksheets/sheet2.xml").decode()
        self.assertIn("Prozesse!$B$2:$B50", k)
        self.assertEqual(dqs_prozesse.standard_name({"iso27001": True, "1b": True}, []), "ISO 27001:2022")

    def test_vorlage_reparieren_und_kpis(self):
        """Originaldatei mit hineinkopierter Auswahlliste „ISO/IEC 27001:2022“ und KPIs mit alten Prozessnamen."""
        import io, re, zipfile
        from openpyxl import Workbook
        from openpyxl.worksheet.datavalidation import DataValidation
        wb = Workbook(); ws = wb.active; ws.title = "Prozesse"; ws.append(dqs_prozesse.KOPF)
        ws.append(["K01", "Alt", "Ja", "ISO 27001:2022", "4.1", "", "", ""])
        for werte, bereich, dqs in (('"ISO 27001:2022"', "D20:D150", True), ('"ISO/IEC 27001:2022"', "D2:D19", False),
                                    ('"Ja,Nein"', "C20:C150", True)):
            dv = DataValidation(type="list", formula1=werte, showErrorMessage=dqs)
            dv.add(bereich); ws.add_data_validation(dv)
        k = wb.create_sheet("Prozess KPIs"); k.append(["Prozess", "KPI", "Aktuelles Ziel", "Ziele erreicht", "Trend"])
        k.append(["Sicherheit im Personalwesen", "Z1", "100 %", "Ja", "Positiv"]); k.append(["Kontinuität", "Z3", "99 %", "Ja", "Stabil"])
        b = io.BytesIO(); wb.save(b)
        self.assertEqual(dqs_prozesse.lesen(b.getvalue())["standards"], ["ISO 27001:2022"])
        hinweise = []
        roh = dqs_prozesse._xml_ausfuellen(b.getvalue(), self.ZEILEN, hinweise)
        z = zipfile.ZipFile(io.BytesIO(roh))
        s = z.read("xl/worksheets/sheet1.xml").decode()
        self.assertNotIn("ISO/IEC", s)
        self.assertNotIn("inlineStr", s)   # gemeinsame Zeichenketten wie Excel
        self.assertTrue(re.search(r'sqref="D2:D150"', s))
        from app import dqs_zeitplan
        b2 = dqs_zeitplan._blaetter(z)
        kpi = [r[0] for r in dqs_zeitplan._zeilen(z, b2["Prozess KPIs"])[1:]]
        self.assertEqual(kpi, ["Personalsicherheit", "Aufrechterhaltung der Informationssicherheit"])
        self.assertEqual(len(hinweise), 2)
        self.assertEqual([r[1] for r in dqs_zeitplan._zeilen(z, b2["Prozesse"])[1:4]],
                         ["Kontext und ISMS", "Personalsicherheit", "Aufrechterhaltung der Informationssicherheit"])


class DqsNamenTest(unittest.TestCase):
    """Ben (18.12.2026): Bezeichnungen wie in der Auswahlliste des DQS Audit-Managers, sonst klappt der Import nicht."""

    def test_namen(self):
        self.assertEqual(m.NAMEN[12], "Identitäts- und Zugangsverwaltung")
        self.assertEqual(m.dqs_name("Recht und Einhaltung"), "Recht und Einhaltung (Compliance)")
        self.assertEqual(m.dqs_name("Sicherheit im Personalwesen"), "Personalsicherheit")
        self.assertEqual(m.dqs_name("irgendwas", "P.09"), "Identitäts- und Zugangsverwaltung")
        self.assertIsNone(m.dqs_name("Netzstrukturplan und Prozesse der Netzsteuerung"))
        self.assertEqual(m.mit_bisher("Personalsicherheit", "Sicherheit im Personalwesen"),
                         "Personalsicherheit – Sicherheit im Personalwesen")

    def test_tabelle_mit_anderen_namen(self):
        import base64, io
        from openpyxl import Workbook
        wb = Workbook(); ws = wb.active; ws.title = "Prozesse"; ws.append(dqs_prozesse.KOPF)
        ws.append(["K02", "Führung", "Nein", "ISO 27001:2022", "5.1;5.2", "GF", "", ""])
        ws.append(["P13", "Recht und Einhaltung", "Nein", "ISO 27001:2022", "A.5.31", "", "", ""])
        b = io.BytesIO(); wb.save(b)
        aid = audits.create_draft("DQS")["id"]
        dqs_prozesse.ablegen(aid, [{"name": "Prozesse_x.xlsx", "daten": base64.b64encode(b.getvalue()).decode()}])
        dqs_prozesse.aendern(aid, {"prozess": {"prozess": "Führung", "refdok": "Leitlinie (Version 1)"}})
        ps = {p["nr"]: p for p in dqs_prozesse.aufbauen(aid)["prozesse"]}
        self.assertEqual(ps["K02"]["prozess"], "Führungs- und Steuerungsprozess")
        self.assertEqual(ps["K02"]["bezeichnung_alt"], "Führung")
        self.assertEqual(ps["K02"]["eigner"], "GF")
        self.assertEqual(ps["K02"]["refdok"], "Leitlinie (Version 1)")   # Angabe zur alten Bezeichnung bleibt
        self.assertEqual(ps["P13"]["prozess"], "Recht und Einhaltung (Compliance)")
        self.assertTrue(all(p["prozess"] in m.NAMEN for p in ps.values() if p["nr"] in m.NR))
        # neue Angabe unter dem DQS-Namen hat Vorrang
        dqs_prozesse.aendern(aid, {"prozess": {"prozess": "Führungs- und Steuerungsprozess", "refdok": "Neu (Version 2)"}})
        ps = {p["nr"]: p for p in dqs_prozesse.aufbauen(aid)["prozesse"]}
        self.assertEqual(ps["K02"]["refdok"], "Neu (Version 2)")

    def test_feststellung_thema(self):
        from app import db, dqs_feststellungen
        aid = audits.create_draft("DQS")["id"]
        with db.tx() as c:
            for daten in ({"einstufung": "NCB", "kriterium": "A.5.31", "sachverhalt": "x", "bereich": "Recht und Einhaltung",
                           "bereich_manuell": True},
                          {"einstufung": "NCB", "kriterium": "A.8.8", "sachverhalt": "y", "bereich": "Patchmanagement",
                           "bereich_manuell": True}):
                c.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                          (aid, "feststellung", db.j(daten), 1, db.now(), db.now()))
        f = dqs_feststellungen.felder(aid)["feststellungen"]
        thema = [next(x["wert"] for x in e["felder"] if x["key"] == "thema") for e in f]
        self.assertEqual(sorted(thema), ["Bedrohungs- und Schwachstellenmanagement", "Recht und Einhaltung (Compliance)"])
        self.assertIn("Patchmanagement", " ".join(e["thema_bisher"] for e in f))
