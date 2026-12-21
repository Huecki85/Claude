"""Ende-zu-Ende-Tests des Ablaufs. Ausführen: python3 -m unittest discover -s tests"""
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="am-test-"))
os.environ["AUDITMANAGER_DATA"] = str(TMP / "daten")
os.environ["AUDITMANAGER_KEIN_FS_HINTERGRUND"] = "1"   # Feststellungen: KI/Normbezug nur, wenn ein Test es anstößt

from app import audits, bericht, config, db, dokfelder, normkatalog, planung, server, standorte, wordsync  # noqa: E402

VALS = {"Organisation": "Muster GmbH", "Strasse": "Hauptstr. 1", "PLZ": "12345", "Ort": "Musterstadt",
        "Auditbeauftragter": "Frau Beispiel", "ZE": "ZE-1", "Standard1": "ISO 9001", "Auditart1": "1. Überwachungsaudit",
        "Auditleiter": "Ben", "Von": "2027-02-10", "Bis": "2027-02-11", "ZA1": "ZA-100", "Geltungsbereich1": "Alles",
        "Auditname": "ÜA1 ISO 9001", "StichprobeAnw": "Ja", "Mitarbeiter": "85"}


def setUpModule():
    tpl = TMP / "vorlagen"
    (tpl / "Anlagen").mkdir(parents=True, exist_ok=True)
    fixtures.stammdatenblatt(tpl / "A00F200 - Stammdatenblatt.docx")
    fixtures.notizen_englisch(tpl / "A00F211 - Notes 1a.docx")
    fixtures.ohne_kopfzeile(tpl / "Anlagen" / "Anlage 1b.docx")
    fixtures.anlage_mit_leerer_kopftabelle(tpl / "Anlagen" / "Betriebsstaetten.docx")
    fixtures.auditbericht(tpl / "A00F207 - Auditbericht-2.docx")
    fixtures.nk_formular(tpl / "A00F241 - NK Management.docx")
    fixtures.standortdokument(tpl / "Standorte.docx")
    fixtures.berechnete_felder(tpl / "Berechnet.docx")
    fixtures.freigabeprotokoll(tpl / "A00F251 - Freigabeprotokoll.docx")
    fixtures.auditplan(tpl / "A00F206 - Auditplan-2.docx")
    fixtures.teilnehmerliste(tpl / "A00F203 - Teilnehmerliste.docx")
    (tpl / "Altes Format.doc").write_bytes(b"\xd0\xcf\x11\xe0 alt")
    fixtures.notizen_englisch(tpl / "A00F212 - Notizen_el.docx")
    fixtures.notizen_mit_sessions(tpl / "A00F213 - Notizen Sessions.docx")
    # „Notes 1a“ dient in den übrigen Tests als gewöhnliches Dokument; je Auditor nur „Notizen“
    config.save({"vorlagen_ordner": str(tpl), "audit_ablage": str(TMP / "ablage"), "je_auditor_vorlagen": ["Notizen"]})
    db.init()


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def _remote_tag(aid, remote, iid=None):
    daten = {"datum": "2027-02-10", "stufe": "audit", "zeilen": [{"zeit": "09:00-10:00", "prozess": "Eröffnung", "remote": remote}]}
    with db.tx() as con:
        if iid:
            con.execute("UPDATE items SET data=? WHERE id=? AND audit_id=?", (db.j(daten), iid, aid))
            return iid
        return con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                           (aid, "audittag", db.j(daten), 1, db.now(), db.now())).lastrowid


def new_confirmed(selected=("A00F200 - Stammdatenblatt.docx",), vals=VALS):
    a = audits.create_draft()
    aid = a["id"]
    for rel in selected:
        audits.set_selection(aid, rel, True)
    audits.update_stammdaten(aid, vals)
    audits.confirm(aid)
    return aid


def docpath(aid, name):
    return Path(audits.get_audit(aid)["folder"]) / name


def dqs_bestellung_liste(aid):
    from app import dqs_bestellung
    return dqs_bestellung.liste(aid, "dqsplan")


class Ablauf(unittest.TestCase):

    def test_01_reihenfolge_erzwungen(self):
        a = audits.create_draft()
        aid = a["id"]
        audits.set_selection(aid, "A00F200 - Stammdatenblatt.docx", True)
        v = audits.validate(aid)
        self.assertFalse(v["vollstaendig"])
        self.assertTrue(any(f["feld"] == "Organisation" for f in v["fehlend"]))
        with self.assertRaises(audits.Fehler):
            audits.confirm(aid)
        with self.assertRaises(audits.Fehler):
            audits.create_audit_folder(aid)
        self.assertFalse((TMP / "ablage").exists() and any((TMP / "ablage").rglob("*.docx")))
        # Auswahl kopiert nichts
        self.assertIsNone(audits.get_audit(aid)["folder"])

    def test_02_aenderung_nach_bestaetigung_hebt_auf(self):
        aid = new_confirmed()
        audits.update_stammdaten(aid, {"Ort": "Andere Stadt"})
        self.assertEqual(audits.get_audit(aid)["phase"], "entwurf")
        with self.assertRaises(audits.Fehler):
            audits.create_audit_folder(aid)

    def test_03_anlegen_kopiert_nur_auswahl_und_befuellt(self):
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F211 - Notes 1a.docx"))
        r = audits.create_audit_folder(aid)
        folder = Path(r["ordner"])
        self.assertEqual(folder.parent.name, "Muster GmbH")
        self.assertEqual(folder.name, "2027_Muster GmbH")
        files = sorted(p.name for p in folder.glob("*.docx"))
        self.assertEqual(files, ["A00F200 - Stammdatenblatt.docx", "A00F211 - Notes 1a.docx"])
        wd = wordsync.WordDoc(folder / "A00F200 - Stammdatenblatt.docx")
        fm = audits.fields()
        vals = wordsync.read_values(wd, fm, {})
        self.assertEqual(vals["Organisation"]["wert"], "Muster GmbH")
        self.assertEqual(vals["Von"]["wert"], "2027-02-10")
        self.assertEqual(vals["Standard1"]["wert"], "ISO 9001")
        self.assertEqual(vals["StichprobeAnw"]["wert"], "Ja")
        self.assertEqual(vals["Land"]["wert"], "Deutschland")  # Vorbelegung
        self.assertEqual(wd.get_docvars()["Organisation"], "Muster GmbH")
        self.assertEqual(wd.get_docvars()["ZAListe"], "ZA-100")
        # Englische Vorlage: Auswahl per Position, keine neue Listenzeile
        en = wordsync.WordDoc(folder / "A00F211 - Notes 1a.docx")
        ff = en.formfields["Auditart1"][0]
        self.assertEqual(ff.get_raw()["text"], "1. Surveillance audit")
        self.assertEqual(len(ff.entries()), 14)
        # abgeleitetes Feld Auditor <- Auditleiter
        self.assertEqual(en.formfields["Auditor"][0].get_raw(), "Ben")
        # Vorlage unverändert
        src = wordsync.WordDoc(Path(config.load()["vorlagen_ordner"]) / "A00F200 - Stammdatenblatt.docx")
        self.assertEqual(src.formfields["Organisation"][0].get_raw(), "")
        # Kopfzeile wurde nicht doppelt eingefügt
        self.assertTrue(wd.header_has_docvars)

    def test_04_ordnerkollision(self):
        aid1 = new_confirmed()
        aid2 = new_confirmed()
        f1 = Path(audits.create_audit_folder(aid1)["ordner"])
        f2 = Path(audits.create_audit_folder(aid2)["ordner"])
        self.assertNotEqual(f1, f2)
        self.assertTrue(f2.name.endswith(")"))
        self.assertTrue(f1.exists() and f2.exists())

    def test_05_kopfzeile_ergaenzen_und_platzhalter(self):
        aid = new_confirmed(("Anlagen/Anlage 1b.docx", "Anlagen/Betriebsstaetten.docx", "Altes Format.doc"))
        audits.create_audit_folder(aid)
        a = wordsync.WordDoc(docpath(aid, "Anlage 1b.docx"))
        self.assertTrue(a.header_has_docvars)
        self.assertIn("Organisation", a.sdts)  # Platzhalter -> Inhaltssteuerelement
        self.assertEqual(wordsync._sdt_text(a.sdts["Organisation"][0]), "Muster GmbH")
        b = wordsync.WordDoc(docpath(aid, "Betriebsstaetten.docx"))
        self.assertTrue(b.header_has_docvars)
        hdr_tables = list(b.doc.sections[0].header.tables)
        self.assertEqual(len(hdr_tables), 1)  # vorhandene Tabelle ergänzt, keine zweite
        # erneute Synchronisierung fügt nichts doppelt ein
        audits.sync_all(aid)
        b2 = wordsync.WordDoc(docpath(aid, "Betriebsstaetten.docx"))
        self.assertEqual(len(b2.docvar_fields.get("Organisation", [])), 1)
        docs = {d["rel_path"]: d for d in audits.list_documents(aid)}
        self.assertEqual(docs["Altes Format.doc"]["sync_status"], "nicht unterstützt")

    def test_06_stammdatenaenderung_aktualisiert_mit_sicherung(self):
        aid = new_confirmed()
        audits.create_audit_folder(aid)
        audits.update_stammdaten(aid, {"Organisation": "Muster AG"})
        res = audits.sync_all(aid)
        p = docpath(aid, "A00F200 - Stammdatenblatt.docx")
        wd = wordsync.WordDoc(p)
        self.assertEqual(wd.formfields["Organisation"][0].get_raw(), "Muster AG")
        self.assertEqual(wd.get_docvars()["Organisation"], "Muster AG")
        backups = list((p.parent / ".auditmanager" / "sicherungen").rglob("*.docx"))
        self.assertTrue(backups)

    def test_07_word_aenderung_wird_zur_pruefung_angeboten(self):
        aid = new_confirmed()
        audits.create_audit_folder(aid)
        p = docpath(aid, "A00F200 - Stammdatenblatt.docx")
        wd = wordsync.WordDoc(p)
        wd.formfields["Strasse"][0].set_text("Nebenstr. 5")
        wd.save()
        audits.sync_all(aid)
        pend = audits.list_pending(aid)
        self.assertEqual([x["field"] for x in pend], ["Strasse"])
        self.assertEqual(pend[0]["kind"], "word_aenderung")
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Strasse"], "Hauptstr. 1")  # nicht still übernommen
        audits.resolve_pending(aid, pend[0]["id"], "word")
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Strasse"], "Nebenstr. 5")
        self.assertEqual(audits.list_pending(aid), [])

    def test_08_gleichzeitige_aenderung_ist_konflikt(self):
        aid = new_confirmed()
        audits.create_audit_folder(aid)
        p = docpath(aid, "A00F200 - Stammdatenblatt.docx")
        wd = wordsync.WordDoc(p)
        wd.formfields["Auditleiter"][0].set_text("Word-Wert")
        wd.save()
        audits.update_stammdaten(aid, {"Auditleiter": "App-Wert"})
        audits.sync_all(aid)
        pend = audits.list_pending(aid)
        self.assertEqual(pend[0]["kind"], "konflikt")
        self.assertEqual(wordsync.WordDoc(p).formfields["Auditleiter"][0].get_raw(), "Word-Wert")  # nicht überschrieben
        audits.resolve_pending(aid, pend[0]["id"], "app")
        self.assertEqual(wordsync.WordDoc(p).formfields["Auditleiter"][0].get_raw(), "App-Wert")

    def test_09_geoeffnet_in_word_wird_nicht_geschrieben(self):
        aid = new_confirmed()
        audits.create_audit_folder(aid)
        p = docpath(aid, "A00F200 - Stammdatenblatt.docx")
        lock = p.parent / ("~$" + p.name[2:])
        lock.write_text("x")
        audits.update_stammdaten(aid, {"Organisation": "Neu GmbH"})
        res = audits.sync_all(aid)
        self.assertTrue(res["dokumente"][0]["status"].startswith("wartet"))
        self.assertEqual(wordsync.WordDoc(p).formfields["Organisation"][0].get_raw(), "Muster GmbH")
        lock.unlink()
        audits.sync_all(aid)
        self.assertEqual(wordsync.WordDoc(p).formfields["Organisation"][0].get_raw(), "Neu GmbH")
        self.assertEqual(wordsync.WordDoc(p).get_docvars()["Organisation"], "Neu GmbH")

    def test_10_spaeter_hinzufuegen_ohne_doppelkopie(self):
        aid = new_confirmed()
        audits.create_audit_folder(aid)
        r = audits.copy_templates(aid, ["A00F211 - Notes 1a.docx", "A00F200 - Stammdatenblatt.docx"])
        self.assertEqual([k["rel_path"] for k in r["kopiert"]], ["A00F211 - Notes 1a.docx"])
        self.assertTrue(any("bereits übernommen" in u["grund"] for u in r["uebersprungen"]))
        # Namenskonflikt: gleichnamige Datei liegt schon im Ordner
        p = docpath(aid, "Betriebsstaetten.docx")
        p.write_bytes(b"eigene Datei")
        r = audits.copy_templates(aid, ["Anlagen/Betriebsstaetten.docx"])
        self.assertEqual(len(r["konflikte"]), 1)
        self.assertEqual(p.read_bytes(), b"eigene Datei")
        r = audits.copy_templates(aid, ["Anlagen/Betriebsstaetten.docx"], {"Anlagen/Betriebsstaetten.docx": "neue_fassung"})
        self.assertEqual(len(r["kopiert"]), 1)
        self.assertEqual(p.read_bytes(), b"eigene Datei")

    def test_11_audits_getrennt(self):
        aid1 = new_confirmed()
        aid2 = new_confirmed(vals={**VALS, "Organisation": "Andere KG"})
        audits.create_audit_folder(aid1)
        audits.create_audit_folder(aid2)
        audits.update_stammdaten(aid1, {"Auditleiter": "Nur Audit 1"})
        audits.sync_all(aid1)
        self.assertEqual(audits.get_audit(aid2)["stammdaten"]["Auditleiter"], "Ben")
        p2 = docpath(aid2, "A00F200 - Stammdatenblatt.docx")
        self.assertEqual(wordsync.WordDoc(p2).formfields["Auditleiter"][0].get_raw(), "Ben")
        self.assertNotEqual(audits.get_audit(aid1)["folder"], audits.get_audit(aid2)["folder"])

    def test_12_externe_datei_und_nachweis(self):
        aid = new_confirmed()
        audits.create_audit_folder(aid)
        folder = Path(audits.get_audit(aid)["folder"])
        fixtures.ohne_kopfzeile(folder / "Nachweise" / "Kundendokument.docx")
        original = (folder / "Nachweise" / "Kundendokument.docx").read_bytes()
        docs = audits.scan_audit_folder(aid)
        ext = [d for d in docs if d["rel_path"] == "Nachweise/Kundendokument.docx"][0]
        self.assertEqual(ext["managed"], 0)
        audits.manage_document(aid, ext["id"])
        self.assertEqual((folder / "Nachweise" / "Kundendokument.docx").read_bytes(), original)
        work = folder / "Nachweise" / "Kundendokument (Arbeitsfassung).docx"
        self.assertTrue(wordsync.WordDoc(work).header_has_docvars)

    def test_13_quellen_auslesen_mit_herkunft_und_konflikt(self):
        from app import extract
        a = audits.create_draft()
        aid = a["id"]
        f = config.field_defs()
        c1, _ = extract.extract("Beauftragung.txt", "Name der Organisation: Alpha GmbH\nPLZ: 11111\nAuditnummer: ZA-9".encode(), f)
        c2, _ = extract.extract("Kalkulation.txt", "Organisation: Alpha GmbH\nPLZ: 22222".encode(), f)
        res = audits.apply_candidates(aid, c1 + c2, [])
        sd = res["audit"]["stammdaten"]
        q = res["audit"]["quellen"]
        self.assertEqual(sd["Organisation"], "Alpha GmbH")
        self.assertEqual(q["Organisation"]["datei"], "Beauftragung.txt")
        self.assertTrue(q["PLZ"]["konflikt"])
        self.assertNotIn("PLZ", {k for k, v in sd.items() if v})
        v = audits.validate(aid)
        self.assertTrue(any(e["feld"] == "PLZ" for e in v["fehler"]))
        audits.choose_candidate(aid, "PLZ", "22222", "Kalkulation.txt", "Zeile 2")
        self.assertFalse(any(e["feld"] == "PLZ" for e in audits.validate(aid)["fehler"]))


    def test_14_auditname_und_vorausfuellen(self):
        a = audits.create_draft()
        aid = a["id"]
        audits.update_stammdaten(aid, {"Organisation": "Beta AG", "Standard1": "ISO 9001", "Standard2": "ISO 14001",
                                       "Auditleiter": "Ben", "Vorgabe_EAC": "EA 25", "Vorgabe_Geltungsbereich": "Netzbetrieb",
                                       "Mitarbeiter": "40", "Vorgabe_nStandorte": "2"})
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual(sd["Auditname"], "Beta AG")
        for i in (1, 2):
            self.assertEqual(sd[f"VerAuditor{i}"], "Ben")
            self.assertEqual(sd[f"EAC{i}"], "EA 25")
            self.assertEqual(sd[f"Geltungsbereich{i}"], "Netzbetrieb")
            self.assertEqual(sd[f"nMitarbeiter{i}"], "40")
            self.assertEqual(sd[f"nStandorte{i}"], "2")
        self.assertFalse(sd.get("EAC3"))  # Standard 3 nicht belegt
        # manuelle Änderung je Standard bleibt erhalten, andere folgen der gemeinsamen Angabe
        audits.update_stammdaten(aid, {"Geltungsbereich2": "Nur Standort Nord"})
        audits.update_stammdaten(aid, {"Vorgabe_Geltungsbereich": "Netz- und Messstellenbetrieb", "Organisation": "Beta AG & Co. KG"})
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual(sd["Geltungsbereich1"], "Netz- und Messstellenbetrieb")
        self.assertEqual(sd["Geltungsbereich2"], "Nur Standort Nord")
        self.assertEqual(sd["Auditname"], "Beta AG & Co. KG")
        # später ergänzter Standard wird vorausgefüllt
        audits.update_stammdaten(aid, {"Standard3": "ISO 45001"})
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["EAC3"], "EA 25")


    def test_15_auswirkung_zeigt_betroffene_dokumente(self):
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F211 - Notes 1a.docx", "Anlagen/Betriebsstaetten.docx"))
        w = audits.betroffene_dokumente(aid, ["Auditleiter"])
        self.assertEqual(w["modus"], "entwurf")
        self.assertEqual(sorted(d["datei"] for d in w["dokumente"]), ["A00F200 - Stammdatenblatt.docx", "A00F211 - Notes 1a.docx"])
        audits.create_audit_folder(aid)
        a = audits.update_stammdaten(aid, {"Organisation": "Muster Neu GmbH"})
        sync = audits.sync_all(aid)
        w = audits.betroffene_dokumente(aid, a["geaendert"], sync)
        by = {d["datei"]: d for d in w["dokumente"]}
        self.assertIn("Betriebsstaetten.docx", by)          # nur über die Kopfzeile
        self.assertTrue(by["Betriebsstaetten.docx"]["kopfzeile"])
        self.assertTrue(by["A00F200 - Stammdatenblatt.docx"]["aktualisiert"])
        w = audits.betroffene_dokumente(aid, ["Telefon"])
        self.assertEqual(w["dokumente"], [])


    def test_16_feststellungen_fliessen_live_in_bericht_und_nc_dokumente(self):
        aid = new_confirmed(("A00F207 - Auditbericht-2.docx",))
        audits.create_audit_folder(aid)
        rep = docpath(aid, "A00F207 - Auditbericht-2.docx")

        def werte(path, keys):
            wd = wordsync.WordDoc(path)
            return {k: v["wert"] for k, v in wordsync.read_values(wd, {}, {k: k for k in keys}).items()}

        def tab(path, key):
            wd = wordsync.WordDoc(path)
            t, s = bericht.finde_tabellen(wd)[key]
            return bericht.lies_tabelle(t, s)

        # Beim Anlegen: Kapitel der ISO 9001 und überall „1“
        w = werte(rep, ["clause_4_1", "result_4_1", "clause_14_1", "result_14_1", "clause_4_2"])
        self.assertEqual((w["clause_4_1"], w["result_4_1"], w["clause_14_1"]), ("4.1", "1", "7.1"))
        self.assertEqual(w["clause_4_2"], "")  # kein Standard 2
        # VP -> Tabelle VP und Ergebnis 7.1 = 2
        r = server.post_item(None, {"art": "feststellung", "daten": {
            "nr": "1", "einstufung": "Verbesserungspotenzial (VP)", "kriterium": "7.1.5", "bereich": "Messmittel",
            "sachverhalt": "Prüfmittel zentral führen"}}, {}, aid)
        self.assertTrue(any(d["datei"] == rep.name for d in r["auswirkung"]["dokumente"]))
        self.assertEqual(tab(rep, "VP"), [["Prüfmittel zentral führen", "Messmittel", "ISO 9001:2015 7.1.5"]])
        self.assertEqual(werte(rep, ["result_14_1"])["result_14_1"], "2")
        self.assertTrue(list((docpath(aid, ".auditmanager") / "sicherungen").rglob(rep.name)))
        # Zwei NCs -> NC1 und NC2, Ergebnis 8.5 = 3, Zählung
        server.post_item(None, {"art": "feststellung", "daten": {
            "nr": "2", "einstufung": "NC B (minor)", "kriterium": "8.5.1", "sachverhalt": "AA fehlt"}}, {}, aid)
        r = server.post_item(None, {"art": "feststellung", "daten": {
            "nr": "3", "einstufung": "NC A (major)", "kriterium": "8.5.2", "sachverhalt": "Keine Kennzeichnung"}}, {}, aid)
        nc1 = docpath(aid, "A00F241 - NK Management NC1.docx")
        nc2 = docpath(aid, "A00F241 - NK Management NC2.docx")
        self.assertEqual(r["auswirkung"]["neu"], [nc2.name])
        self.assertTrue(nc1.exists() and nc2.exists())
        w = werte(rep, ["result_23_1", "nNCA1", "nNCB1", "nIssNCReports"])
        self.assertEqual(w, {"result_23_1": "3", "nNCA1": "1", "nNCB1": "1", "nIssNCReports": "2"})
        w = werte(nc1, ["Sachverhalt", "nNC", "nNCtotal", "Organisation"])
        self.assertEqual(w, {"Sachverhalt": "AA fehlt", "nNC": "1", "nNCtotal": "2", "Organisation": "Muster GmbH"})
        wd = wordsync.WordDoc(nc2)
        self.assertEqual(wd.formfields["Einstufung"][0].get_raw()["text"], 'NC A  ("major")')
        # Änderung der Feststellung fließt in das bestehende NC-Dokument, keine neue Datei
        iid = [x for x in bericht._items(aid, "feststellung") if x["nr"] == "2"][0]["_id"]
        server.put_item(None, {"daten": {"nr": "2", "einstufung": "NC B (minor)", "kriterium": "8.5.1",
                                         "sachverhalt": "Arbeitsanweisung fehlt"}}, {}, aid, str(iid))
        self.assertEqual(werte(nc1, ["Sachverhalt"])["Sachverhalt"], "Arbeitsanweisung fehlt")
        self.assertFalse(docpath(aid, "A00F241 - NK Management NC3.docx").exists())
        # In Word geänderte Tabelle wird nicht überschrieben, sondern zur Prüfung vorgelegt
        wd = wordsync.WordDoc(rep)
        t, s = bericht.finde_tabellen(wd)["VP"]
        bericht.schreibe_tabelle(t, s, [["von Hand", "", ""]])
        wd.save()
        server.post_item(None, {"art": "feststellung", "daten": {
            "nr": "4", "einstufung": "Verbesserungspotenzial (VP)", "kriterium": "9.2", "sachverhalt": "Neu"}}, {}, aid)
        self.assertEqual(tab(rep, "VP"), [["von Hand", "", ""]])
        p = [x for x in audits.list_pending(aid) if x["field"] == "_tab:VP"]
        self.assertEqual(len(p), 1)
        audits.resolve_pending(aid, p[0]["id"], "app")
        self.assertEqual([row[0] for row in tab(rep, "VP")], ["Prüfmittel zentral führen", "Neu"])
        # Gelöschte NC: NC-Dokument wird (wiederherstellbar) entfernt, Reiter/Dokumentliste ebenso
        folder = Path(audits.get_audit(aid)["folder"])
        lock = folder / ("~$" + nc1.name[2:])
        lock.write_text("x")
        with self.assertRaises(audits.Fehler):  # in Word geöffnet -> nichts löschen
            server.delete_item(None, {}, {}, aid, str(iid))
        self.assertTrue(any(x["_id"] == iid for x in bericht._items(aid, "feststellung")))
        lock.unlink()
        r = server.delete_item(None, {}, {}, aid, str(iid))
        self.assertFalse(nc1.exists())
        self.assertTrue(list((folder / ".auditmanager" / "entfernt").rglob(nc1.name)))
        self.assertEqual(r["auswirkung"]["entfernt"], [nc1.name])
        self.assertNotIn(nc1.name, [d["rel_path"] for d in audits.list_documents(aid)])
        self.assertNotIn(nc1.name, [d["datei"] for d in dokfelder.fuellstaende(aid)])
        self.assertEqual(werte(rep, ["nNCB1", "nIssNCReports"]), {"nNCB1": "0", "nIssNCReports": "1"})
        self.assertEqual(werte(nc2, ["nNCtotal"])["nNCtotal"], "1")
        # Altbestand: verwaistes NC-Dokument (Feststellung früher gelöscht) wird beim Abgleich entfernt
        with db.tx() as con:
            con.execute("INSERT INTO documents(audit_id, rel_path, origin, managed, sync_status) VALUES (?,?,?,?,?)",
                        (aid, "A00F241 - NK Management NC9.docx", "nk-formular", 1, "neu"))
        shutil.copy(nc2, folder / "A00F241 - NK Management NC9.docx")
        self.assertEqual(audits.sync_all(aid)["entfernt"], ["A00F241 - NK Management NC9.docx"])
        self.assertFalse((folder / "A00F241 - NK Management NC9.docx").exists())
        self.assertTrue(nc2.exists())
        # Einstufung von NC auf VP geändert -> NC-Dokument ebenfalls entfernt
        iid3 = [x for x in bericht._items(aid, "feststellung") if x["nr"] == "3"][0]["_id"]
        r = server.put_item(None, {"daten": {"nr": "3", "einstufung": "Verbesserungspotenzial (VP)", "kriterium": "8.5.2",
                                             "sachverhalt": "Keine Kennzeichnung"}}, {}, aid, str(iid3))
        self.assertFalse(nc2.exists())
        self.assertNotIn("nk_datei", [x for x in bericht._items(aid, "feststellung") if x["nr"] == "3"][0])
        self.assertEqual(werte(rep, ["nNCA1", "nIssNCReports"]), {"nNCA1": "0", "nIssNCReports": "0"})


    def test_17_dokument_reiter_zeigt_und_schreibt_alle_felder(self):
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F241 - NK Management.docx"))
        audits.create_audit_folder(aid)
        docs = {Path(d["rel_path"]).name: d["id"] for d in audits.list_documents(aid)}
        did = docs["A00F241 - NK Management.docx"]
        v = dokfelder.ansicht(aid, did)
        by = {f["name"]: f for f in v["felder"]}
        self.assertEqual(by["Organisation"]["quelle"], "stammdaten")
        self.assertEqual(by["Organisation"]["wert"], "Muster GmbH")
        self.assertEqual(by["Sachverhalt"]["quelle"], "dokument")
        self.assertTrue(by["Sachverhalt"]["leer"])
        self.assertEqual(by["Sachverhalt"]["label"], "Sachverhalt")
        vorher = v["gefuellt"]
        # Dokumentbezogener Wert: nur in dieses Dokument, mit Sicherung
        r = dokfelder.speichern(aid, did, {"Sachverhalt": "Freitext aus dem Reiter"})
        self.assertEqual(r["ansicht"]["gefuellt"], vorher + 1)
        p = docpath(aid, "A00F241 - NK Management.docx")
        wd = wordsync.WordDoc(p)
        self.assertEqual(wordsync.read_values(wd, {}, {"Sachverhalt": "Sachverhalt"})["Sachverhalt"]["wert"],
                         "Freitext aus dem Reiter")
        self.assertTrue(list((docpath(aid, ".auditmanager") / "sicherungen").rglob(p.name)))
        # Stammdatenfeld aus dem Reiter: gilt für alle Dokumente
        r = dokfelder.speichern(aid, did, {"Organisation": "Muster Zwei GmbH"})
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Organisation"], "Muster Zwei GmbH")
        self.assertIn("auswirkung", r)
        wd = wordsync.WordDoc(docpath(aid, "A00F200 - Stammdatenblatt.docx"))
        self.assertEqual(wordsync.read_values(wd, audits.fields(), {})["Organisation"]["wert"], "Muster Zwei GmbH")
        # Word-Änderung am Dokumentfeld wird zur Prüfung vorgelegt und kann übernommen werden
        wd = wordsync.WordDoc(p)
        wordsync.write_values(wd, {}, {"Sachverhalt": "in Word geändert"})
        wd.save()
        audits.sync_all(aid)
        pend = [x for x in audits.list_pending(aid) if x["field"] == "Sachverhalt"]
        self.assertEqual(len(pend), 1)
        audits.resolve_pending(aid, pend[0]["id"], "word")
        v = dokfelder.ansicht(aid, did)
        self.assertEqual({f["name"]: f["wert"] for f in v["felder"]}["Sachverhalt"], "in Word geändert")
        self.assertEqual(db.pj(db.conn().execute("SELECT werte FROM documents WHERE id=?", (did,)).fetchone()[0])["Sachverhalt"],
                         "in Word geändert")
        fs = {d["datei"]: d for d in dokfelder.fuellstaende(aid)}
        self.assertNotIn("A00F241 - NK Management.docx", fs)  # leeres NK-Formular: kein Reiter (nur NC-Exemplare)
        self.assertFalse(any("A00F241" in t["rel_path"] for t in audits.templates_for_audit(aid)["vorlagen"]))
        # Füllstand der Reiterleiste folgt n.A.-Markierungen, auch wenn sich die Datei nicht ändert
        offen = next(d for d in dokfelder.fuellstaende(aid, mit_nk_vorlage=True) if d["gefuellt"] < d["gesamt"])
        leer = [f["name"] for f in dokfelder.ansicht(aid, offen["id"])["felder"] if f.get("leer") and f.get("relevant")
                and f.get("quelle") == "dokument"]
        if leer:
            with db.tx() as con:
                con.execute("UPDATE documents SET na=? WHERE id=?", (db.j(leer[:1]), offen["id"]))
            nachher = next(d for d in dokfelder.fuellstaende(aid, mit_nk_vorlage=True) if d["id"] == offen["id"])
            self.assertEqual(nachher["gefuellt"], dokfelder.ansicht(aid, offen["id"])["gefuellt"])
            self.assertEqual(nachher["gefuellt"], offen["gefuellt"] + 1)
        with self.assertRaises(audits.Fehler):
            dokfelder.ansicht("anderes-audit", did)
        # Vorschau zeigt die Felder mit ihren Namen und aktuellen Werten
        h = server.get_preview(None, {}, {}, aid, str(did))["html"]
        self.assertIn('data-n="Sachverhalt"', h)
        self.assertIn("in Word geändert", h)
        with self.assertRaises(audits.Fehler):
            server.get_preview(None, {}, {}, "anderes-audit", str(did))


    def test_18_standorte_erzeugen_zeilen_und_karteikarten(self):
        aid = new_confirmed(("Standorte.docx",))
        audits.create_audit_folder(aid)
        p = docpath(aid, "Standorte.docx")
        st = [{"name": "Zentrale", "ort": "Musterstadt", "plz": "12345", "personen": "80", "zentrale": True},
              {"name": "Werk Nord", "strasse": "Nordweg 2", "plz": "20000", "ort": "Hamburg", "land": "Deutschland",
               "von": "2027-02-11", "personen": "20"},
              {"name": "Lager Süd", "ort": "München", "land": "Deutschland"},
              {"name": "Büro West", "ort": "Köln", "land": "Deutschland"}]
        a = audits.update_stammdaten(aid, {"Standorte": st})
        # Sitz der Organisation: Firmierung/Anschrift aus „Stammdaten der Organisation“ (Ben, 14.12.2026)
        self.assertEqual(a["stammdaten"]["Standort"], "Muster GmbH, Hauptstr. 1, 12345 Musterstadt")
        self.assertEqual(a["stammdaten"]["Vorgabe_nStandorte"], "4")
        audits.sync_all(aid)

        def werte():
            wd = wordsync.WordDoc(p)
            names = [n for n in wd.formfields]
            return wd, {k: v["wert"] for k, v in wordsync.read_values(wd, {}, {n: n for n in names}).items()}
        wd, w = werte()
        self.assertEqual(w["Standort_2"], "Werk Nord, Nordweg 2, 20000 Hamburg")
        self.assertEqual(w["Standort_4"], "Büro West, Köln")
        self.assertEqual(w["StandortPersonen"], "80")
        self.assertEqual(w["StandortPersonen_2"], "20")
        self.assertEqual(w["TextDate1_2"], "2027-02-11")
        self.assertEqual(w["nSites"], "4")
        # drei weitere Standorte -> drei Karteikarten (eine angehängt)
        ks = standorte.karten(wd)
        self.assertEqual(len(ks), 3)
        self.assertEqual(standorte.karte_lesen(ks[2]), ["Büro West", "", "Köln", "Deutschland"])
        self.assertEqual(audits.list_pending(aid), [])
        # Standort entfernen -> Zeile weg, Karte geleert
        audits.update_stammdaten(aid, {"Standorte": st[:2]})
        audits.sync_all(aid)
        wd, w = werte()
        self.assertNotIn("Standort_3", w)
        self.assertNotIn("Standort_4", w)
        self.assertEqual(w["nSites"], "2")
        ks = standorte.karten(wd)
        self.assertEqual(standorte.karte_lesen(ks[1]), ["", "", "", ""])
        # Änderung im Dokument-Reiter geht in die Standortliste
        did = [d["id"] for d in audits.list_documents(aid) if d["rel_path"] == "Standorte.docx"][0]
        dokfelder.speichern(aid, did, {"StandortPersonen_2": "25"})
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Standorte"][1]["personen"], "25")
        with self.assertRaises(audits.Fehler):
            dokfelder.speichern(aid, did, {"Standort_2": "anders"})
        self.assertTrue(list((docpath(aid, ".auditmanager") / "sicherungen").rglob("Standorte.docx")))


    def test_19_berechnete_felder_und_datumshinweis(self):
        from app import feldberechnung
        aid = new_confirmed(("Berechnet.docx",))
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Stand1"], "2015")  # Ausgabestand vorgeschlagen
        audits.create_audit_folder(aid)
        p = docpath(aid, "Berechnet.docx")

        def lesen():
            wd = wordsync.WordDoc(p)
            out = []
            for _, root in wordsync._parts(wd.doc):
                out += [feldberechnung._anzeige(n) for n in feldberechnung._baum(root) if n.simple is None]
            runs = feldberechnung._bookmark_runs(wd.doc.element.body, "DateWarning")
            versteckt = all(r.find(wordsync.W("w:rPr")).find(wordsync.W("w:vanish")) is not None for r in runs)
            return out, versteckt
        anz, versteckt = lesen()
        self.assertIn("ISO 9001 : 2015", anz)
        self.assertIn("0", anz)
        self.assertTrue(versteckt)
        # Bis vor Von -> Hinweis wieder sichtbar; danach wieder korrigieren
        audits.update_stammdaten(aid, {"Bis": "2027-02-01"})
        audits.sync_all(aid)
        self.assertFalse(lesen()[1])
        audits.update_stammdaten(aid, {"Bis": "2027-02-11", "Standard1": "ISO 14001"})
        audits.sync_all(aid)
        anz, versteckt = lesen()
        self.assertIn("ISO 14001 : 2015", anz)
        self.assertTrue(versteckt)
        self.assertEqual(audits.list_pending(aid), [])
        # Ohne Änderung kein erneutes Schreiben
        did = [d["id"] for d in audits.list_documents(aid) if d["rel_path"] == "Berechnet.docx"][0]
        m = p.stat().st_mtime
        r = audits.sync_document(aid, did, force=True)
        self.assertEqual(r.get("aenderungen"), [])
        self.assertEqual(p.stat().st_mtime, m)


    def test_20_ergebnistabelle_iso27001_und_itsikat(self):
        v = dict(VALS, Standard1="ISO 27001", Stand1=":2022", Standard2="ITSiKat 1b", Auditart2="1. Überwachungsaudit")
        aid = new_confirmed(("A00F207 - Auditbericht-2.docx",), v)
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Stand1"], "2022")
        audits.create_audit_folder(aid)
        rep = docpath(aid, "A00F207 - Auditbericht-2.docx")
        server.post_item(None, {"art": "feststellung", "daten": {
            "nr": "1", "einstufung": "Verbesserungspotenzial (VP)", "kriterium": "A.8.12", "sachverhalt": "DLP"}}, {}, aid)
        server.post_item(None, {"art": "feststellung", "daten": {
            "nr": "2", "einstufung": "Verbesserungspotenzial (VP)", "kriterium": "7.16 ENR", "standard": "ITSiKat 1b",
            "sachverhalt": "Technikraum"}}, {}, aid)
        wd = wordsync.WordDoc(rep)
        keys = [f"{a}_{r}_{s}" for a in ("clause", "result") for r in range(4, 32) for s in (1, 2)]
        w = {k: x["wert"] for k, x in wordsync.read_values(wd, {}, {k: k for k in keys}).items()}
        sp1 = [(w[f"clause_{r}_1"], w[f"result_{r}_1"]) for r in range(4, 32)]
        sp2 = [(w[f"clause_{r}_2"], w[f"result_{r}_2"]) for r in range(4, 32)]
        self.assertEqual(sp1[22:27], [("10.2", "1"), ("A5", "1"), ("A6", "1"), ("A7", "1"), ("A8", "2")])
        self.assertEqual(sp2[:3], [("A5", "1"), ("A5.38", "1"), ("A5.39", "1")])
        self.assertIn(("A7.16", "2"), sp2)
        self.assertIn(("A8.40", "1"), sp2)
        self.assertEqual(sp2[16], ("", ""))
        # Kriterien -> Zeilen, auch bei zusammengefassten Kapiteln
        c = config.load()
        self.assertEqual(bericht.zeile_fuer({"kriterium": "10.2"}, bericht.kapitelliste("ISO 20000-1", c)), "10")
        self.assertEqual(bericht.zeile_fuer({"kriterium": "Kap. 11"}, bericht.kapitelliste("ISO 29993", c)), "11")
        self.assertEqual(bericht.zeile_fuer({"kriterium": "A.1.3.5"}, bericht.kapitelliste("ISO 27701", c)), "A1")
        self.assertTrue(all(len(v) <= 28 and all(len(k) <= 5 for k in v)
                            for k_, v in c["ergebnis_kapitel"].items() if isinstance(v, list)))


    def test_21_na_und_standorte_mit_komma(self):
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F241 - NK Management.docx", "Standorte.docx"))
        audits.create_audit_folder(aid)
        docs = {Path(d["rel_path"]).name: d["id"] for d in audits.list_documents(aid)}
        did = docs["A00F241 - NK Management.docx"]
        vorher = dokfelder.ansicht(aid, did)["gefuellt"]
        # Dokumentfeld n.A.: bleibt leer, zählt aber als bearbeitet
        r = dokfelder.speichern(aid, did, {}, {"Sachverhalt": True})
        by = {f["name"]: f for f in r["ansicht"]["felder"]}
        self.assertTrue(by["Sachverhalt"]["na"])
        self.assertFalse(by["Sachverhalt"]["leer"])
        self.assertEqual(by["Sachverhalt"]["wert"], "")
        self.assertEqual(r["ansicht"]["gefuellt"], vorher + 1)
        # Ben (17.12.2026): n.A. steht auch im Word-Feld
        lies = lambda rel, n: wordsync.read_values(wordsync.WordDoc(docpath(aid, rel)), {}, {n: n})[n]["wert"]
        self.assertEqual(lies("A00F241 - NK Management.docx", "Sachverhalt"), "n.A.")
        r = dokfelder.speichern(aid, did, {}, {"Sachverhalt": False})
        self.assertEqual(lies("A00F241 - NK Management.docx", "Sachverhalt"), "")
        r = dokfelder.speichern(aid, did, {}, {"Sachverhalt": True})
        # Wert eintragen hebt n.A. auf
        r = dokfelder.speichern(aid, did, {"Sachverhalt": "doch etwas"})
        self.assertEqual(lies("A00F241 - NK Management.docx", "Sachverhalt"), "doch etwas")
        self.assertNotIn("na", {f["name"]: f for f in r["ansicht"]["felder"]}["Sachverhalt"])
        # Stammdatenfeld n.A. (auch Pflichtfeld): leer in allen Dokumenten, Prüfung vollständig
        a = audits.update_stammdaten(aid, {}, na={"Auditleiter": True})
        self.assertEqual(a["stammdaten"]["Auditleiter"], "")
        self.assertIn("Auditleiter", a["na"])
        self.assertFalse(any(f["feld"] == "Auditleiter" for f in audits.validate(aid)["fehlend"]))
        audits.sync_all(aid)
        did0 = docs["A00F200 - Stammdatenblatt.docx"]
        f = {x["name"]: x for x in dokfelder.ansicht(aid, did0)["felder"]}["Auditleiter"]
        self.assertTrue(f["na"])
        self.assertFalse(f["leer"])
        self.assertEqual(f["wert"], "")
        self.assertEqual(lies("A00F200 - Stammdatenblatt.docx", "Auditleiter"), "n.A.")
        a = audits.update_stammdaten(aid, {"Auditleiter": "Ben"})
        self.assertNotIn("Auditleiter", a["na"])
        audits.sync_all(aid)
        self.assertEqual(lies("A00F200 - Stammdatenblatt.docx", "Auditleiter"), "Ben")
        # Standorte durch Komma getrennt -> Einträge der Standortliste und Zeilen im Dokument
        a = audits.update_stammdaten(aid, {"Standort": "Hamburg, Norden, Rendsburg"})
        # zusätzliche Standorte; vorn steht der Sitz der Organisation (Ben, 14.12.2026)
        self.assertEqual([x["name"] for x in standorte.liste(a["stammdaten"])], ["Muster GmbH", "Hamburg", "Norden", "Rendsburg"])
        self.assertEqual(a["stammdaten"]["Standort"], "Muster GmbH, Hauptstr. 1, 12345 Musterstadt")
        audits.sync_all(aid)
        wd = wordsync.WordDoc(docpath(aid, "Standorte.docx"))
        w = {k: v["wert"] for k, v in wordsync.read_values(wd, {}, {n: n for n in wd.formfields}).items()}
        self.assertEqual((w["Standort"], w["Standort_2"], w["Standort_3"], w["Standort_4"], w["nSites"]),
                         ("Muster GmbH, Hauptstr. 1, 12345 Musterstadt", "Hamburg", "Norden", "Rendsburg", "4"))
        # Eine Anschrift mit Komma bleibt ein Standort
        a = audits.update_stammdaten(aid, {"Standort": "Werk Süd, Hauptstr. 1, 12345 Musterstadt"})
        self.assertEqual(len(standorte.liste(a["stammdaten"])), 4)


    def test_23_haken_entfernen_und_freigabeprotokoll_je_standard(self):
        fp = "A00F251 - Freigabeprotokoll.docx"
        vals = {**VALS, "Standard2": "ISO 14001", "ZA2": "ZA-200", "Auditart2": "1. Überwachungsaudit"}
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F211 - Notes 1a.docx", fp), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        n9, n14 = "A00F251 - Freigabeprotokoll_ISO 9001.docx", "A00F251 - Freigabeprotokoll_ISO 14001.docx"
        self.assertTrue((folder / n9).exists() and (folder / n14).exists())
        self.assertFalse((folder / fp).exists())

        def werte(name):
            wd = wordsync.WordDoc(folder / name)
            return {k: v["wert"] for k, v in wordsync.read_values(wd, {}, {n: n for n in wd.formfields}).items()}
        w9, w14 = werte(n9), werte(n14)
        self.assertEqual((w9["Standard"], w9["ZA"], w9["Organisation"]), ("ISO 9001", "ZA-100", "Muster GmbH"))
        self.assertEqual((w14["Standard"], w14["ZA"], w14["Standard1"], w14["Standard2"]),
                         ("ISO 14001", "ZA-200", "ISO 9001", "ISO 14001"))
        docs = {d["rel_path"]: d for d in audits.list_documents(aid)}
        by = {f["name"]: f for f in dokfelder.ansicht(aid, docs[n14]["id"])["felder"]}
        self.assertEqual(by["Standard"]["stammfeld"], "Standard2")
        self.assertEqual(by["nNCA"]["quelle"], "feststellungen")
        # Auswahlfeld nur im Dokument: Platzhalter „--- Bitte auswählen ---“ gilt als leer -> Auswahl wird geschrieben
        dokfelder.speichern(aid, docs[n14]["id"], {"TeamEmpfehlung": "den Fortbestand"})
        by = {f["name"]: f for f in dokfelder.ansicht(aid, docs[n14]["id"])["felder"]}
        self.assertEqual(by["TeamEmpfehlung"]["wert"], "den Fortbestand")
        self.assertFalse([p for p in audits.list_pending(aid) if p["field"] == "TeamEmpfehlung"])
        # Neuer Standard -> beim nächsten Abgleich eigenes Freigabeprotokoll
        audits.update_stammdaten(aid, {"Standard3": "Sonstiges", "Stand3": "ISO 27017:2015", "ZA3": "ZA-300"})
        r = audits.sync_all(aid)
        n17 = "A00F251 - Freigabeprotokoll_ISO 27017.docx"
        self.assertEqual(r["neu_angelegt"], [n17])
        self.assertEqual(werte(n17)["ZA"], "ZA-300")
        docs = {d["rel_path"]: d for d in audits.list_documents(aid)}
        with self.assertRaises(audits.Fehler):  # wird noch gebraucht
            audits.dokument_entfernen(aid, docs[n17]["id"])
        # Standard wieder entfernt -> Datei bleibt unverändert, kann einzeln entfernt werden
        audits.update_stammdaten(aid, {"Standard3": "---", "Stand3": "", "ZA3": ""})
        r = audits.sync_all(aid)
        st = {d["datei"]: d["status"] for d in r["dokumente"]}
        self.assertEqual(st[n17], "Standard nicht mehr im Audit")
        res = audits.dokument_entfernen(aid, docs[n17]["id"])
        self.assertFalse((folder / n17).exists())
        self.assertTrue((folder / res["verschoben_nach"]).exists())
        self.assertIn("/entfernt/", res["verschoben_nach"])
        # Haken entfernen: Notizen werden verschoben (nicht gelöscht), in Word geöffnet -> nichts passiert
        notes = "A00F211 - Notes 1a.docx"
        lock = folder / ("~$" + notes[2:])
        lock.write_text("x")
        with self.assertRaises(audits.Fehler):
            audits.set_selection(aid, notes, False)
        self.assertTrue((folder / notes).exists())
        lock.unlink()
        r = audits.set_selection(aid, notes, False)
        self.assertFalse((folder / notes).exists())
        self.assertTrue((folder / r["entfernt"][0]["verschoben_nach"]).exists())
        self.assertNotIn(notes, [d["rel_path"] for d in audits.list_documents(aid)])
        self.assertNotIn(notes, [Path(d["rel_path"]).name for d in audits.scan_audit_folder(aid)])
        t = {x["rel_path"]: x for x in audits.templates_for_audit(aid)["vorlagen"]}
        self.assertFalse(t[notes]["ausgewaehlt"])
        # Haken wieder setzen -> sofort neu übernommen
        r = audits.set_selection(aid, notes, True)
        self.assertEqual(len(r["kopiert"]), 1)
        self.assertTrue((folder / notes).exists())
        # Freigabeprotokoll abwählen -> alle Exemplare entfernt
        r = audits.set_selection(aid, fp, False)
        self.assertEqual(sorted(x["datei"] for x in r["entfernt"]), sorted([n14, n9]))
        self.assertFalse(any("Freigabeprotokoll" in p.name for p in folder.glob("*.docx")))
        # Altbestand: eine einzelne Kopie ohne Standard wird dem ersten Standard zugeordnet
        r = audits.set_selection(aid, fp, True)
        d9 = next(d for d in audits.list_documents(aid) if d["rel_path"] == n9)
        (folder / n14).unlink()
        (folder / n9).rename(folder / fp)
        with db.tx() as con:
            con.execute("DELETE FROM documents WHERE audit_id=? AND rel_path=?", (aid, n14))
            con.execute("UPDATE documents SET rel_path=?, standard=NULL WHERE id=?", (fp, d9["id"]))
        audits.sync_all(aid)
        self.assertTrue((folder / n9).exists() and (folder / n14).exists())
        self.assertFalse((folder / fp).exists())

    def test_24_auditplanung_und_teilnehmer_fliessen_in_dokumente(self):
        aid = new_confirmed(("A00F206 - Auditplan-2.docx", "A00F203 - Teilnehmerliste.docx"))
        folder = Path(audits.create_audit_folder(aid)["ordner"])

        def add(kind, data):
            with db.tx() as con:
                con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (aid, kind, db.j(data), 1, db.now(), db.now()))
        add("audittag", {"datum": "2027-02-10", "zeilen": [
            {"von": "08:30", "bis": "09:00", "ort": "Eröffnungsbesprechung", "auditor": "Team"},
            {"von": "09:00", "bis": "12:00", "ort": "Produktion", "auditor": "BH", "partner": "Hans Meier", "norm": "8.5"},
            {"von": "13:00", "bis": "14:00", "ort": "Einkauf", "auditor": "BH"}]})
        add("audittag", {"datum": "2027-02-11", "zeilen": [{"von": "08:30", "bis": "10:00", "ort": "Vertrieb"}]})
        add("audittag", {"datum": "2027-01-20", "stufe1": True, "zeilen": [{"ort": "nur Stufe 1"}]})
        add("teilnehmer", {"name": "Hans Meier", "funktion": "Produktion"})
        audits.sync_all(aid)
        plan = folder / "A00F206 - Auditplan-2.docx"
        p = planung.lies_plan(wordsync.WordDoc(plan))
        self.assertEqual(p[0], ["## 1. Audittag: Mittwoch, 10.02.2027"])
        self.assertEqual(p[2], ["2.", "09:00 - 12:00", "Produktion", "", "BH", "Hans Meier", "8.5"])
        self.assertEqual(p[4], ["## 2. Audittag: Donnerstag, 11.02.2027"])
        self.assertEqual(len(p), 6)  # Stufe-1-Tag gehört nicht in Auditplan-2
        self.assertEqual(len(planung.finde_plaene(wordsync.WordDoc(plan))), 2)
        wd = wordsync.WordDoc(folder / "A00F203 - Teilnehmerliste.docx")
        self.assertEqual(planung.lies_teilnehmer(*planung.finde_teilnehmer(wd)), [["Ben", "Auditor"], ["Hans Meier", "Produktion"]])
        # In Word geänderte Plan-Tabelle wird nicht überschrieben, sondern zur Prüfung angeboten
        wd = wordsync.WordDoc(plan)
        tbl = planung.finde_plaene(wd)[0]
        bericht._set_cell(tbl.findall(bericht.W_TR)[2].findall(bericht.W_TC)[2], "Geändert in Word")
        wd.save()
        with db.tx() as con:
            con.execute("UPDATE items SET data=? WHERE audit_id=? AND kind='teilnehmer'",
                        (db.j({"name": "Hans Meier", "funktion": "Leitung Produktion"}), aid))
        audits.sync_all(aid)
        pend = [x for x in audits.list_pending(aid) if x["field"] == "_tab:Auditplan"]
        self.assertEqual(len(pend), 1)
        self.assertIn("Geändert in Word", pend[0]["doc_value"])
        wd = wordsync.WordDoc(folder / "A00F203 - Teilnehmerliste.docx")
        self.assertEqual(planung.lies_teilnehmer(*planung.finde_teilnehmer(wd)), [["Ben", "Auditor"], ["Hans Meier", "Leitung Produktion"]])
        audits.resolve_pending(aid, pend[0]["id"], "app")
        self.assertEqual(planung.lies_plan(wordsync.WordDoc(plan))[1][2], "Eröffnungsbesprechung")

    def test_25_normbezug_vorschlag_und_mehrere_standards(self):
        st = {1: "ISO 9001", 2: "ISO 27001", 3: "ITSiKat 1a"}
        c = config.load()
        v = normkatalog.vorschlag("Für die Lieferantenbewertung des IT-Dienstleisters lag kein Nachweis vor.", st, c, ["Einkauf"])
        self.assertEqual(v["normbezug"], "ISO 9001 8.4; ISO 27001 A.5.19; ITSiKat 1a A.5.19")
        self.assertEqual(v["bereich"][0], "Einkauf")
        v = normkatalog.vorschlag("Prüfmittel ohne gültige Kalibrierung", st, c)
        self.assertEqual(v["normbezug"], "ISO 9001 7.1.5")
        v = normkatalog.vorschlag("Wiederherstellungstests der Datensicherung fehlen", {1: "ISO 9001", 2: "ISO 27001"}, c)
        self.assertEqual(v["normbezug"], "ISO 27001 A.8.13")
        # HS-Kapitel nur, wenn der Standard sie in der Ergebnistabelle hat (ITSiKat: nur Anhang A)
        v = normkatalog.vorschlag("Das interne Audit wurde nicht durchgeführt", st, c)
        self.assertEqual(v["normbezug"], "ISO 9001 9.2; ISO 27001 9.2")
        self.assertEqual(normkatalog.normbezug_teile("ISO 9001 7.1.5; ISO/IEC 27001:2022 A.8.13", st), {1: "7.1.5", 2: "A.8.13"})
        # ENR-Maßnahmen (ISO 27019 / IT-Sicherheitskatalog) und CLD-Maßnahmen (ISO 27017)
        v = normkatalog.vorschlag("Die Tür zur Leitstelle war nicht verschlossen", {1: "ISO 27001", 2: "ITSiKat 1b"}, c)
        self.assertIn("ITSiKat 1b A.7.15", v["normbezug"])
        v = normkatalog.vorschlag("Mandantentrennung der virtuellen Maschinen ist nicht nachgewiesen", {1: "ISO 27017"}, c)
        self.assertEqual(v["normbezug"], "ISO 27017 A.8.35")

    def test_26_auditplanung_stufen_zeitraum_und_themen(self):
        vals = {**VALS, "Standard1": "ISO 27001", "Standard2": "ITSiKat 1b", "Auditart1": "Zertifizierungsaudit",
                "Auditart2": "Zertifizierungsaudit", "Stufe1Von": "2027-01-20", "Stufe1Bis": "2027-01-20",
                "Auditleiter": "Benjamin Hücker", "Auditor1": "Sandra Hof"}
        aid = new_confirmed(("A00F206 - Auditplan-2.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        sd = audits.get_audit(aid)["stammdaten"]
        # Zertifizierungsaudit ohne Auswahl bei „Stufe 1“ -> Stufe 1 nötig; „nicht erforderlich“ -> nicht nötig
        self.assertTrue(planung.stufe1_noetig(sd)[0])
        self.assertFalse(planung.stufe1_noetig({**sd, "ddAuditStufe1": "nicht erforderlich"})[0])
        self.assertTrue(planung.stufe1_noetig({"ddAuditStufe1": "Vor-Ort-Besuch"})[0])
        self.assertFalse(planung.stufe1_noetig({"Auditart1": "1. Überwachungsaudit"})[0])

        def add(data):
            with db.tx() as con:
                con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (aid, "audittag", db.j(data), 1, db.now(), db.now()))
        add({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
            {"prozess": "Eröffnungsgespräch", "dauer": 30, "auditor": "Team"},
            {"prozess": "Risikomanagement", "dauer": 90, "auditor": "BH", "ort": "IT"},
            {"prozess": "Pause", "dauer": 30},
            {"prozess": "Personalsicherheit", "dauer": 60, "auditor": "SH", "norm": "eigene Angabe"}]})
        add({"datum": "2027-02-12", "zeilen": []})                 # nach „Audit bis“ (11.02.)
        add({"datum": "2027-01-21", "stufe1": True, "zeilen": []})  # nach „Termin Stufe 1 bis“
        h = [x["text"] for x in planung.datum_hinweise(aid, sd)]
        self.assertEqual(len(h), 2)
        self.assertTrue(any("12.02.2027" in x and "außerhalb" in x and "Stufe 2" in x for x in h))
        self.assertTrue(any("21.01.2027" in x and "Stufe 1" in x for x in h))
        self.assertTrue(any("12.02.2027" in x for x in (w["text"] for w in audits.validate(aid)["warnungen"])))
        info = planung.info(aid, sd)
        self.assertEqual([p["kuerzel"] for p in info["team"]], ["BH", "SH"])
        self.assertEqual(info["zeitraum"]["stufe1"], ("2027-01-20", "2027-01-20"))
        # Zeiten verketten sich wie in der Excel; Normforderungen aus der Themenliste nur für die auditierten Standards
        audits.sync_all(aid)
        p = planung.lies_plan(wordsync.WordDoc(folder / "A00F206 - Auditplan-2.docx"))
        self.assertEqual(p[1][:2], ["1.", "09:00 - 09:30"])
        self.assertEqual(p[2], ["2.", "09:30 - 11:00", "IT", "Risikomanagement", "BH", "",
                                "ISO 27001 6.1, 8.2, 8.3; IT-SiKat E.V, E.VI; ISO 27019 A.5.38, A.5.39"])
        self.assertEqual(p[3][1], "11:00 - 11:30")
        self.assertEqual(p[4][1:], ["11:30 - 12:30", "", "Personalsicherheit", "SH", "", "eigene Angabe"])
        # Stammdaten: kein Stufe-1-Audit mehr -> Stufe-1-Tag wird gemeldet
        h = planung.datum_hinweise(aid, {**sd, "ddAuditStufe1": "nicht erforderlich"})
        self.assertTrue(any("kein Stufe-1-Audit" in x["text"] for x in h))

    def test_27_beauftragte_zeiten_und_remote_im_plan(self):
        from app import quellen_tuevnord
        text = ("700 1. ÜA ISO 27001:2022+ISO 27017\n710 Audit vor Ort in 2026 46,500 H\n720 Vor- und Nachbereitung 20,500 H\n"
                "730 Verfahrenspauschale (inklusive) 1,000 ST\n810 Audit Stufe 1 vor Ort 8,000 H\n820 Vor- und Nachbereitung 5,000 H\n1000 Reisezeit 3,000 H\n")
        z = quellen_tuevnord.beauftragte_zeiten("Stundenaufteilung\nMuster: 48,00h\nBeispiel: 20,75h\n" + text)
        self.assertEqual((z["audit"], z["stufe1"], z["vn"]), (54.5, 8.0, 25.5))
        self.assertEqual(z["aufteilung"], [("Muster", 48.0), ("Beispiel", 20.75)])
        aid = new_confirmed(("A00F206 - Auditplan-2.docx",))
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "zeilen": [
                            {"prozess": "Einkauf", "dauer": 60, "remote": True},
                            {"prozess": "Lager", "dauer": 60, "ort": "Halle 2", "remote": True}]}), 1, db.now(), db.now()))
        audits.sync_all(aid)
        p = planung.lies_plan(wordsync.WordDoc(folder / "A00F206 - Auditplan-2.docx"))
        self.assertEqual([p[1][2], p[2][2]], ["Remote", "Halle 2 (remote)"])
        # Positionen der Beauftragung je Standard; zusammengefasste Standards teilen sich die Stunden
        pos = quellen_tuevnord.positionen(text)
        self.assertEqual(pos[0]["standards"], ["ISO 27001", "ISO 27017"])
        self.assertEqual((pos[0]["audit"], pos[0]["stufe1"], pos[0]["vn"]), (54.5, 8.0, 25.5))
        cands = quellen_tuevnord.zuordnen(quellen_tuevnord.beauftragung(text, "b.pdf")[1], {"Standard1": "ISO 27001"}, ["ISO 27001", "ISO 27017"])
        werte = {c["feld"]: c["wert"] for c in cands}
        self.assertEqual((werte["Beauftragt_Audit1"], werte["Beauftragt_VN1"], werte["Beauftragt_Gruppe2"]), ("54,5", "25,5", "ISO 27001 + ISO 27017"))
        self.assertNotIn("Beauftragt_Audit2", werte)
        # Normspalten: Auswahl und eigene Einträge je Spalte
        sd = {"Standard1": "ISO 27001", "Standard2": "ITSiKat 1b"}
        th = {t["thema"]: t for t in planung.themen()}["Risikomanagement"]
        self.assertEqual(planung.spalten_standard(sd), ["ISO 27001", "ITSiKat", "ISO 27019"])
        self.assertEqual(planung.norm_text(th, sd, ["ISO 27001", "ISO 27019"], {"ISO 27019": "A.5.38"}), "ISO 27001 6.1, 8.2, 8.3; ISO 27019 A.5.38")
        # Ergebnistabelle: jede Spalte erhält ihr eigenes Kapitel
        vals = dict(VALS, Standard2="ISO 27001", Auditart2="1. Überwachungsaudit")
        aid = new_confirmed(("A00F207 - Auditbericht-2.docx",), vals)
        audits.create_audit_folder(aid)
        server.post_item(None, {"art": "feststellung", "daten": {
            "nr": "1", "einstufung": "Verbesserungspotenzial (VP)", "kriterium": "ISO 9001 8.4; ISO 27001 A.5.19",
            "sachverhalt": "Lieferantenbewertung"}}, {}, aid)
        w = bericht.ergebnis_werte(aid, audits.get_audit(aid)["stammdaten"])
        z1 = {w[f"clause_{r}_1"]: w[f"result_{r}_1"] for r in range(4, 32)}
        z2 = {w[f"clause_{r}_2"]: w[f"result_{r}_2"] for r in range(4, 32)}
        self.assertEqual((z1["8.4"], z1["7.5"]), ("2", "1"))
        self.assertEqual((z2["A5"], z2["8.1"]), ("2", "1"))
        self.assertEqual(bericht.normtext({"standard": "ISO 9001", "kriterium": "ISO 9001 8.4; ISO 27001 A.5.19"}),
                         "ISO 9001 8.4; ISO 27001 A.5.19")
        self.assertEqual(bericht.normtext({"standard": "ISO 9001", "kriterium": "8.4"}), "ISO 9001 8.4")

    def test_22_beauftragung_und_kundeninfo_auch_bei_bestehendem_audit(self):
        from app import quellen_tuevnord as tn
        text = """Beauftragung TÜV®
Auftrags-Nr. 8003100001 Datum Blatt
Anschrift Kunde: Beispiel AG
Teststr. 5
12345 Musterstadt
Frau Erika Muster
Tel: 0123/456789
Mitarbeiter: 50
Zertifikat-Nr:
44100000001 35400001 ISO 9001 Beispiel, Musterstadt
- Gültig bis: 29.01.2029
44835000001 35400002 ISO 27017 Beispiel, Musterstadt
- Gültig bis: 19.09.2028
700 1. ÜA ISO 27017
800 1. ÜA gemäß DIN EN ISO 9001
Auditteamleiter/Prüfer: Ben Beispiel
Auditor-2: Max Zwei
Audit spätestens am: 19.08.2027
"""
        self.assertTrue(tn.ist_beauftragung(text))
        einfach, recs = tn.beauftragung(text, "beauftragung.pdf")
        e = {c["feld"]: c["wert"] for c in einfach}
        self.assertEqual((e["Auftragsnummer"], e["Vorgabe_RelevDat"], e["Auditor1"], e["Organisation"]),
                         ("8003100001", "2027-08-19", "Max Zwei", "Beispiel AG"))
        zeilen = [["Branchenschlüssel (EA)", "31.2 / 33.0", "Nachrichten / Daten"], ["Audit", "35300001 - QM"],
                  ["Zertifikate / TP", "44100000001 - 44 100"], ["Zertifizierungs-Dienstleistung", "DIN EN ISO 9001:2015"],
                  ["Gültig bis", "29.01.2029"]]
        self.assertTrue(tn.ist_kundeninfo(zeilen))
        k_einfach, k_recs = tn.kundeninfo(zeilen, "kundeninfo.docx")
        self.assertEqual({c["feld"]: c["wert"] for c in k_einfach}["Vorgabe_EAC"], "31.2, 33.0")
        # bestehendes, angelegtes Audit mit ISO 9001 als Standard 1
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",))
        audits.create_audit_folder(aid)
        cands = audits.standards_zuordnen(aid, [*einfach, *k_einfach] + [
            {"feld": "@standard", "wert": r, "datei": "x", "fundstelle": ""} for r in recs + k_recs])
        c = {x["feld"]: x["wert"] for x in cands}
        self.assertEqual((c["Standard1"], c["ZNR1"], c["Gueltig1"]), ("ISO 9001", "44100000001", "2029-01-29"))
        self.assertEqual((c["Standard2"], c["Stand2"]), ("Sonstiges", "ISO 27017"))
        self.assertNotIn("ZE", c)   # Ben (17.12.2026): ZE ist die Servicemeldung (300…), nicht die 354…-Nummer
        r = audits.apply_candidates(aid, cands, [])
        a = audits.get_audit(aid)
        self.assertEqual(a["stammdaten"]["Auftragsnummer"], "8003100001")
        self.assertEqual(a["stammdaten"]["RelevDat1"], "2027-08-19")
        self.assertIn("Organisation", r["konflikte"])  # „Muster GmbH“ wird nicht still überschrieben
        self.assertEqual(a["stammdaten"]["Organisation"], "Muster GmbH")
        self.assertTrue(r.get("sync"))
        audits.choose_candidate(aid, "Organisation", "Beispiel AG", "beauftragung.pdf", "Anschrift Kunde")
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Organisation"], "Beispiel AG")


    def test_28_notizen_je_auditor(self):
        vals = {**VALS, "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid = new_confirmed(("A00F212 - Notizen_el.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        namen = sorted(p.name for p in folder.glob("*.docx"))
        self.assertEqual(namen, ["A00F212 - Notizen_el_BH.docx", "A00F212 - Notizen_el_SH.docx"])
        self.assertEqual(wordsync.WordDoc(folder / "A00F212 - Notizen_el_SH.docx").formfields["Auditor"][0].get_raw(), "Stefan Herz")
        # weiterer Auditor im Stammdatenblatt -> eigenes Exemplar
        audits.update_stammdaten(aid, {"Auditor2": "Anna Prüf"})
        audits.sync_all(aid)
        self.assertTrue((folder / "A00F212 - Notizen_el_AP.docx").exists())
        # Exemplar eines Auditors im Team kann nicht einzeln entfernt werden; Haken entfernen nimmt alle
        d = db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND auditor='Stefan Herz'", (aid,)).fetchone()
        with self.assertRaises(audits.Fehler):
            audits.dokument_entfernen(aid, d["id"])
        audits.set_selection(aid, "A00F212 - Notizen_el.docx", False)
        self.assertEqual(list(folder.glob("A00F212*.docx")), [])


    def test_29_session_tabelle_in_notizen_je_auditor(self):
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Eröffnungsgespräch", "dauer": 30, "auditor": "BH, SH"},
                            {"prozess": "Risikomanagement", "dauer": 90, "auditor": "BH", "ort": "IT"},
                            {"prozess": "Pause", "dauer": 30},
                            {"prozess": "Physische Sicherheit", "dauer": 60, "auditor": "SH", "remote": True}]}),
                         1, db.now(), db.now()))
        audits.sync_all(aid)
        bh = planung.lies_sessions(*planung.finde_sessions(wordsync.WordDoc(folder / "A00F213 - Notizen Sessions_BH.docx")))
        sh = planung.lies_sessions(*planung.finde_sessions(wordsync.WordDoc(folder / "A00F213 - Notizen Sessions_SH.docx")))
        self.assertEqual([r[0] for r in bh], ["1.1", "1.2", "1.4"])  # Pause ohne Auditor entfällt
        self.assertEqual(bh[1], ["1.2", "10.02.2027 09:30 - 11:00: Risikomanagement – IT (BH)", "ISO 27001 6.1, 8.2, 8.3"])
        self.assertEqual(bh[2], ["1.4", "Siehe Notizen SH", "Siehe Notizen SH"])
        self.assertEqual(sh[1], ["1.2", "Siehe Notizen BH", "Siehe Notizen BH"])
        self.assertIn("remote", sh[2][1])

    def test_30_meine_notizen_transkript_und_validieren(self):
        import base64
        from app import eigennotizen, server
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",), vals)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Eröffnungsgespräch", "dauer": 30, "auditor": "BH, SH"},
                            {"prozess": "Zugriffssteuerung", "dauer": 90, "auditor": "BH"},
                            {"prozess": "Pause", "dauer": 30}]}), 1, db.now(), db.now()))
        u = eigennotizen.uebersicht(aid)
        ids = [s["id"] for s in u["sessions"]]
        self.assertEqual(ids[0], "allgemein")
        self.assertEqual([s["nr"] for s in u["sessions"][1:]], ["1.1", "1.2"])  # Pause ohne Auditor entfällt
        self.assertEqual(eigennotizen.uebersicht(aid)["sessions"][2]["id"], ids[2])  # uid bleibt stabil
        sess = ids[2]
        eigennotizen.notiz_speichern(aid, sess, {"notiz": "Rollenkonzept besprochen", "dokumente": "Berechtigungskonzept v2"})
        self.assertEqual(eigennotizen.uebersicht(aid)["notizen"][0]["notiz"], "Rollenkonzept besprochen")
        # Transkript (VTT) in die allgemeine Ablage: Zeitstempel weg, keine Session
        vtt = ("WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nDie Berechtigungen werden quartalsweise überprüft.\n\n"
               "00:00:05.000 --> 00:00:09.000\nDie Rezertifizierung der Administratorkonten wurde 2026 nicht durchgeführt.\n")
        r = eigennotizen.dateien_ablegen(aid, "transkript", [{"name": "Zugriffssteuerung.vtt", "daten": base64.b64encode(vtt.encode()).decode()},
                                                             {"name": "virus.exe", "daten": ""}])
        self.assertEqual(r["abgelehnt"], ["virus.exe"])
        d = eigennotizen._eintrag(aid, r["neu"][0])
        self.assertEqual(d["session"], "")
        self.assertNotIn("-->", d["text"])
        res = eigennotizen.analysieren(aid, r["neu"][0])  # KI aus: Stichwortsuche
        self.assertEqual(res["modus"], "stichwort")
        v = eigennotizen.uebersicht(aid)["vorschlaege"]
        self.assertEqual(len(v), 1)
        self.assertIn("nicht durchgeführt", v[0]["sachverhalt"])
        # Einstufung ändern, validieren -> echte Feststellung
        eigennotizen.vorschlag_aendern(aid, v[0]["_id"], {"einstufung": "NC B (minor)", "normbezug": "ISO 27001 A.5.18", "session": sess})
        f = eigennotizen.validieren(None, aid, v[0]["_id"], server.post_item)
        fs = planung._items(aid, "feststellung")
        self.assertEqual(len(fs), 1)
        self.assertEqual((fs[0]["einstufung"], fs[0]["kriterium"], fs[0]["bereich"]), ("NC B (minor)", "ISO 27001 A.5.18", "Zugriffssteuerung"))
        self.assertEqual(fs[0]["_id"], f["id"])
        with self.assertRaises(audits.Fehler):
            eigennotizen.validieren(None, aid, v[0]["_id"], server.post_item)
        # Konsolidieren ohne KI: ähnliche Vorschläge zusammenfassen
        for txt, e in (("Das Schulungskonzept ist nicht aktuell und wurde nicht freigegeben.", "Hinweis"),
                       ("Das Schulungskonzept ist nicht aktuell, wurde nicht freigegeben.", "NC B (minor)")):
            eigennotizen._neu(aid, "vorschlag", {"sachverhalt": txt, "einstufung": e, "session": sess, "status": "offen"})
        k = eigennotizen.konsolidieren(aid)
        self.assertEqual(len(k["feststellungen"]), 1)
        self.assertEqual(k["feststellungen"][0]["einstufung"], "NC B (minor)")
        eigennotizen.konsolidierung_uebernehmen(aid, {"feststellungen": k["feststellungen"]})
        offen = [x for x in eigennotizen.uebersicht(aid)["vorschlaege"] if x["status"] == "offen"]
        self.assertEqual(len(offen), 1)
        # Löschen verschiebt die Datei in den Papierkorb
        p, _ = eigennotizen.datei_pfad(aid, r["neu"][0])
        weg = eigennotizen.loeschen(aid, r["neu"][0])
        self.assertFalse(p.exists())
        self.assertTrue(Path(weg["verschoben_nach"]).exists())
        with self.assertRaises(audits.Fehler):
            eigennotizen.loeschen(aid, fs[0]["_id"])  # echte Feststellungen nicht über diesen Weg

    def test_31_meine_notizen_transkript_auf_sessions_verteilt_und_im_word(self):
        import base64
        from unittest import mock
        from app import eigennotizen, ki
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Zugriffssteuerung", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Lieferantenmanagement", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Physische Sicherheit", "dauer": 60, "auditor": "SH"}]}), 1, db.now(), db.now()))
        ss = eigennotizen.uebersicht(aid)["sessions"]
        r = eigennotizen.dateien_ablegen(aid, "transkript", [{"name": "t.txt", "daten": base64.b64encode(b"Gespraech ueber Rollen.").decode()}])
        antwort = {"sessions": [{"id": ss[1]["id"], "notiz": "Die Organisation erläuterte das Rollenkonzept.", "dokumente": ["Rollenkonzept v2"]},
                                {"id": ss[2]["id"], "notiz": "Cloud-Dienstleister wurden kurz angesprochen.", "dokumente": []},
                                {"id": "gibtsnicht", "notiz": "Smalltalk.", "dokumente": []}],
                   "feststellungen": [{"sachverhalt": "Keine Rezertifizierung", "einstufung": "minor", "normbezug": "ISO 27001 A.5.18",
                                       "beleg": "…", "session": ss[1]["id"]}]}
        with mock.patch.object(ki, "status", return_value={"anbieter": "ollama", "bereit": True, "text": ""}), \
                mock.patch.object(ki, "transkript_auswerten", return_value=antwort):
            res = eigennotizen.analysieren(aid, r["neu"][0])
            eigennotizen.analysieren(aid, r["neu"][0])  # erneut auswerten ersetzt, verdoppelt nicht
        self.assertEqual((res["modus"], res["sessions"]), ("ollama", 2))
        u = eigennotizen.uebersicht(aid)
        n = {x["session"]: x for x in u["notizen"]}
        self.assertEqual([t["text"] for t in n[ss[1]["id"]]["aus_transkripten"]], ["Die Organisation erläuterte das Rollenkonzept."])
        # seit 14.12.: Auswertung steht direkt im Notizfeld (bearbeitbar), erneutes Auswerten verdoppelt nicht
        self.assertEqual(n[ss[1]["id"]]["notiz"], "Die Organisation erläuterte das Rollenkonzept.")
        self.assertEqual(n[ss[1]["id"]]["dokumente"], "Rollenkonzept v2 (Tagesaktuelle Einsicht während des Audits)")
        self.assertIn("Cloud-Dienstleister", n[ss[2]["id"]]["aus_transkripten"][0]["text"])
        self.assertIn("Smalltalk", n["allgemein"]["aus_transkripten"][0]["text"])
        self.assertEqual((u["vorschlaege"][0]["einstufung"], u["vorschlaege"][0]["session"]), ("NC B (minor)", ss[1]["id"]))
        self.assertEqual(len(u["vorschlaege"]), 1)
        # eigene Notiz dazu -> Session-Tabelle im eigenen Notizen-Dokument (BH), nicht bei SH
        eigennotizen.notiz_speichern(aid, ss[1]["id"], {"notiz": "Stichprobe 3 Neuanlagen geprüft.\n\nDie Organisation erläuterte das Rollenkonzept."})
        audits.sync_all(aid)
        bh = planung.lies_sessions(*planung.finde_sessions(wordsync.WordDoc(folder / "A00F213 - Notizen Sessions_BH.docx")))
        sh = planung.lies_sessions(*planung.finde_sessions(wordsync.WordDoc(folder / "A00F213 - Notizen Sessions_BH.docx".replace("_BH", "_SH"))))
        self.assertIn("Stichprobe 3 Neuanlagen geprüft.\n\nDie Organisation erläuterte das Rollenkonzept.\n\nEingesehene Dokumente: Rollenkonzept v2 (Tagesaktuelle Einsicht während des Audits)", bh[0][1])
        self.assertTrue(bh[0][1].startswith("10.02.2027 09:00 - 10:00: Zugriffssteuerung (BH)"))
        self.assertNotIn("Rollenkonzept", " ".join(x[1] for x in sh))
        # Transkript löschen entfernt seine Auswertungen
        eigennotizen.loeschen(aid, r["neu"][0])
        n = {x["session"]: x for x in eigennotizen.uebersicht(aid)["notizen"]}
        self.assertEqual(n[ss[1]["id"]]["aus_transkripten"], [])
        self.assertEqual(n[ss[1]["id"]]["notiz"], "Stichprobe 3 Neuanlagen geprüft.")   # unveränderte Auswertung raus, eigener Text bleibt
        self.assertEqual(n[ss[2]["id"]]["notiz"], "")

    def test_32_claude_nur_mit_zustimmung_je_audit(self):
        import json as _json
        import types
        from unittest import mock
        from app import ki
        aufrufe = []

        class Strom:
            def __init__(self, kw):
                self.kw = kw
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def get_final_message(self):
                txt = _json.dumps({"notiz": "N", "dokumente": [], "feststellungen": [], "andere_themen": []})
                return types.SimpleNamespace(stop_reason="end_turn", content=[types.SimpleNamespace(type="text", text=txt)])

        class Client:
            def __init__(self, **kw):
                self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=lambda **k: (aufrufe.append(k), Strom(k))[1]))

        fake = types.SimpleNamespace(Anthropic=Client, AuthenticationError=type("A", (Exception,), {}), PermissionDeniedError=type("P", (Exception,), {}),
                                     RateLimitError=type("R", (Exception,), {}), APIStatusError=type("S", (Exception,), {}),
                                     APIConnectionError=type("C", (Exception,), {}))
        a1 = new_confirmed()
        a2 = new_confirmed()
        with mock.patch.object(ki, "_sdk", return_value=fake):
            config.save({"ki": {"stand": 2, "anbieter": "ollama", "ollama_url": "http://127.0.0.1:9", "claude_weg": "api"}})
            self.assertFalse(ki.status("notizen_transkript")["claude"])
            with self.assertRaises(ki.KiFehler):  # ohne Auswahl „Claude“ und ohne lokale KI: nichts wird gesendet
                ki.transkript_auswerten("Text", "", [], [], a1)
            self.assertEqual(aufrufe, [])
            ki.schluessel_speichern("sk-test")
            self.assertEqual(oct((config.data_dir() / "anthropic_api_key").stat().st_mode & 0o777), "0o600")
            config.save({"ki_auswahl": {"notizen_transkript": "claude"}})
            self.assertTrue(ki.status("notizen_transkript")["bereit"])
            self.assertFalse(ki.status("notizen_konsolidieren")["claude"])  # gilt nur für diesen Einsatzfall
            r = ki.transkript_auswerten("Text", "", [], [], a1)
            self.assertEqual(r["notiz"], "N")
            self.assertEqual(aufrufe[0]["model"], "claude-opus-5-5")
            self.assertEqual(aufrufe[0]["output_config"]["format"]["type"], "json_schema")
            self.assertEqual(aufrufe[0]["fallbacks"], "default")
            config.save({"ki_auswahl": {"notizen_transkript": "aus"}})
            self.assertFalse(ki.status("notizen_transkript")["claude"])
            config.save({"ki_auswahl": {}, "ki": {"stand": 2, "anbieter": "aus"}})
            ki.schluessel_speichern("")

    def test_33_ollama_erkennt_installiertes_modell(self):
        import json as _json
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from app import ki
        gesendet = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _ok(self, obj):
                b = _json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                self._ok({"models": [{"name": "nomic-embed-text:latest"}, {"name": "gemma4:26b"}]})

            def do_POST(self):
                body = _json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/show":
                    return self._ok({"capabilities": ["completion"]})
                gesendet.append(body)
                self._ok({"message": {"content": _json.dumps({"sessions": [], "feststellungen": []})}})

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            config.save({"ki": {"anbieter": "ollama", "ollama_modell": "qwen2.5:14b", "ollama_url": f"http://127.0.0.1:{srv.server_port}"}})
            st = ki.status("notizen_transkript")
            self.assertTrue(st["bereit"])
            self.assertEqual(st["modell"], "gemma4:26b")  # alte Einstellung -> neue Voreinstellung bzw. installiertes Modell
            ki.transkript_auswerten("Text", [], [], [])
            self.assertEqual(gesendet[0]["model"], "gemma4:26b")
            self.assertEqual(gesendet[0]["format"]["type"], "object")  # JSON-Schema
            self.assertNotIn("think", gesendet[0])                     # Modell ohne Denkmodus: Feld weglassen
        finally:
            srv.shutdown()
            config.save({"ki": {"stand": 2, "anbieter": "aus"}})

    def test_34_zeiten_in_standorttabelle_a00f200(self):
        sd = {"Standard1": "ISO 27001", "Standard2": "ITSiKat 1b", "Mitarbeiter": "14", "Beauftragt_Audit1": "18,5",
              "Beauftragt_VN1": "6", "Beauftragt_Audit2": "4", "Beauftragt_VN2": "1,5"}
        z = standorte.zeitwerte(sd)
        self.assertEqual((z["StandortDauer"], z["StandortDauer1"], z["SumVNTage"], z["SumTage"], z["StandortPersonen"]),
                         ("22,50", "18,50", "7,50", "30,00", "14"))
        self.assertEqual(standorte.zeitwerte({**sd, "ZeitEinheit": "Tage"})["SumTage1"], "3,06")
        self.assertEqual(standorte.zeitwerte({"Standard1": "ISO 9001"}), {})
        zwei = standorte.zeitwerte({**sd, "Standorte": [{"name": "A", "ort": "X", "zentrale": True}, {"name": "B", "ort": "Y"}]})
        self.assertNotIn("StandortDauer1", zwei)  # noch nicht verteilt
        self.assertEqual(zwei["SumTage"], "30,00")
        zwei = standorte.zeitwerte({**sd, "Beauftragt_S11": "6", "Standorte": [
            {"name": "A", "ort": "X", "dauer1": "12", "dauer2": "4", "personen": "10", "zentrale": True}, {"name": "B", "ort": "Y", "dauer1": "6,5", "personen": "4"}]})
        self.assertEqual((zwei["StandortDauer"], zwei["StandortDauer1"], zwei["StandortDauer_2"], zwei["StandortDauer1_2"],
                          zwei["StandortDauer2_2"], zwei["StandortPersonen_2"]), ("16,00", "12,00", "6,50", "6,50", "0,00", "4"))
        self.assertEqual((zwei["SumTage1"], zwei["Dauer_Stufe1"], zwei["DauerVorOrt"], zwei["DauerGesamt"]), ("24,50", "6,00", "22,50", "36,00"))

    def test_35_unabhaengigkeit_namen_und_datumsfelder(self):
        src = Path(tempfile.mkdtemp()) / "a202.docx"
        # synthetische Vorlage: Tabelle mit unbenannten Datumsfeldern oben und Auditteam-Namensfeldern unten
        fixtures.unabhaengigkeit(src)
        wd = wordsync.WordDoc(src)
        from app import teamfelder
        self.assertTrue(teamfelder.datumsfelder_benennen(wd))
        self.assertIn("DatumAuditteam2", wd.formfields)
        self.assertIn("DatumAuditteam3", wd.formfields)
        self.assertEqual(config.load()["abgeleitete_felder"]["Auditteam2"], "Auditor1")
        # alle Teammitglieder lückenlos; freie Plätze leer
        sd = {"Auditleiter": "A L", "Auditor1": "", "Auditor2": "B C", "Experte3": "T R", "Experte5": "A L"}
        m = audits.team_ableitung(sd)
        self.assertEqual([m["Auditteam1"], m["Auditteam2"], m["Auditteam3"], m["Auditteam4"]],
                         ["Auditleiter", "Auditor2", "Experte3", audits.TEAM_FREI])
        vals, _ = audits.doc_values({"stammdaten": sd})
        self.assertEqual([vals["Auditteam2"], vals["Auditteam3"], vals["Auditteam4"], vals["Auditteam8"]],
                         ["B C", "T R", "", ""])
        self.assertEqual(planung.team_teilnehmer(sd), [["A L", "Auditor"], ["B C", "Auditor"],
                                                        ["T R", "Auditor"]])

    def test_36_parallelsession_gleiche_zeiten(self):
        tag = {"beginn": "08:00", "zeilen": [{"dauer": 30}, {"dauer": 90, "auditor": "BH"},
                                             {"dauer": 90, "auditor": "SH", "parallel": True}, {"dauer": 60}]}
        self.assertEqual(planung.zeiten(tag), [("08:00", "08:30"), ("08:30", "10:00"), ("08:30", "10:00"), ("10:00", "11:00")])

    def test_37_auditblock_mit_uebergeordnetem_thema(self):
        einz = []
        tag = {"beginn": "09:00", "zeilen": [
            {"prozess": "Eröffnung", "dauer": 30},
            {"prozess": "Kontext", "dauer": 60, "auditor": "BH", "oberthema": "Managementsystem", "block": True, "ort": "HH"},
            {"prozess": "Risiko", "dauer": 60, "auditor": "BH, SH", "oberthema": "Managementsystem", "block": True, "ort": "HH"},
            {"prozess": "Pause", "dauer": 30, "oberthema": "Sonstiges"}]}
        for i, (z, (v, b)) in enumerate(zip(tag["zeilen"], planung.zeiten(tag)), 1):
            pr = z["prozess"] if z.get("block") or not z.get("oberthema") else f"{z['oberthema']}\n• {z['prozess']}"
            einz.append(([f"{i}.", planung._zeit(v, b), z.get("ort", ""), pr, z.get("auditor", ""), "", ""], z, v, b))
        rows = planung._bloecke(einz)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][:5], ["2.–3.", "09:30 - 11:30", "HH", "Managementsystem\n• Kontext\n• Risiko", "BH, SH"])
        self.assertEqual(planung._controls_vereinigt(["ISO 27001 A.7.1, A.7.2; ISO 27019 A.7.1", "ISO 27001 A.7.2, A.5.15"]),
                         ["ISO 27001 A.7.1, A.7.2, A.5.15", "ISO 27019 A.7.1"])
        self.assertEqual(rows[2][3], "Sonstiges\n• Pause")

    def test_38_ergebnistabelle_leere_zeilen_na(self):
        self.assertEqual(config.load()["dokument_standardwerte"]["txt9321a"], "1")

    def test_40_bnetza_vorjahresdokument_uebertragen(self):
        import base64
        from app import bnetza
        aid = new_confirmed()
        audits.create_audit_folder(aid)
        folder = Path(audits.get_audit(aid)["folder"])
        neu = folder / "A50 - Assets 1b.docx"
        fixtures.assets_1b(neu)
        audits.scan_audit_folder(aid)
        doks = bnetza.dokumente(aid)
        d = next(x for x in doks if x["datei"] == "A50 - Assets 1b.docx")
        self.assertEqual(d["typ"], "assets")
        altp = Path(tempfile.mkdtemp()) / "Assets alt.docx"
        fixtures.assets_1b(altp, alt=True)
        r = bnetza.ablegen(aid, d["id"], [{"name": altp.name, "daten": base64.b64encode(altp.read_bytes()).decode()},
                                          {"name": "x.txt", "daten": ""}])
        self.assertEqual(len(r["neu"]), 1)
        self.assertEqual(r["abgelehnt"][0]["name"], "x.txt")
        iid = r["neu"][0]
        # früherer Lesefehler (z. B. falsche Bibliotheksarchitektur) → „Prüfen“ versucht es erneut
        e = bnetza._eintrag(aid, iid)
        e["fehler"] = "alt"
        bnetza._speichern(aid, iid, e)
        vorher = wordsync.file_hash(neu)
        b = bnetza.pruefen(aid, d["id"], iid)
        self.assertEqual(wordsync.file_hash(neu), vorher)  # Prüfen schreibt nichts
        self.assertNotIn("fehler", bnetza._eintrag(aid, iid))
        self.assertEqual(b["summe"]["zeilen_ergaenzt"], 1)
        self.assertTrue(any("älter als 12 Monate" in h for h in b["hinweise"]))
        self.assertTrue(any("2024" in x["alt"] for x in b["abweichungen"]))  # Jahreskopf: neue Vorlage bleibt
        # in Word geöffnet → nichts schreiben
        lock = folder / "~$0 - Assets 1b.docx"
        lock.write_text("x")
        with self.assertRaises(audits.Fehler):
            bnetza.uebernehmen(aid, d["id"], iid)
        lock.unlink()
        b = bnetza.uebernehmen(aid, d["id"], iid)
        self.assertTrue((folder / b["sicherung"]).exists())
        from docx import Document
        t = Document(str(neu)).tables
        self.assertEqual(t[0].cell(1, 1).text, "ANL-1")
        texte = [r.cells[0].text for r in t[1].rows]
        self.assertEqual(texte, ["1.3 Assets", "Informationssysteme", "SCADA", "Leitstelle", "Infrastruktur",
                                 "Router", "Firewall", "Switch"])
        self.assertEqual(t[1].cell(0, 2).text, "(Re-)Zert 2027")
        self.assertEqual(t[2].cell(2, 1).text, "Ben")
        self.assertEqual(t[2].cell(1, 1).text, __import__("datetime").date.today().strftime("%d.%m.%Y"))
        self.assertEqual(bnetza.bericht(aid, iid)["modus"], "uebernommen")
        # zweite Übertragung, dann auf Stand vor der ersten Übertragung zurücksetzen
        bnetza.uebernehmen(aid, d["id"], iid)
        self.assertTrue(next(x for x in bnetza.dokumente(aid) if x["id"] == d["id"])["zuruecksetzbar"])
        z = bnetza.zuruecksetzen(aid, d["id"])
        self.assertEqual(z["aus"], b["sicherung"])
        self.assertEqual(wordsync.file_hash(neu), vorher)
        self.assertTrue((folder / z["sicherung"]).exists())
        # Ablage entfernen: Datei wird verschoben, nicht gelöscht
        bnetza.entfernen(aid, iid)
        self.assertEqual(bnetza.uebersicht(aid)["dokumente"][0]["alte"], [])
        self.assertTrue(list((bnetza.ordner(aid) / "entfernt").rglob("Assets alt.docx")))

    @unittest.skipUnless(shutil.which("soffice"), "LibreOffice zum Erzeugen des Test-PDFs nötig")
    def test_41_bnetza_pdf_vorjahresdokument(self):
        import subprocess
        from docx import Document
        from app import bnetza
        tmp = Path(tempfile.mkdtemp())
        fixtures.assets_1b(tmp / "alt.docx", alt=True)
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(tmp), str(tmp / "alt.docx")],
                       capture_output=True, timeout=120)
        (tmp / "conv").mkdir()
        p, info = bnetza._pdf_zu_docx(tmp / "alt.pdf", tmp / "conv")
        self.assertEqual(info["tabellen"], 3)
        fixtures.assets_1b(tmp / "neu.docx")
        nd = Document(str(tmp / "neu.docx"))
        b = bnetza._uebertragen(nd, Document(str(p)), {"stammdaten": {"Auditleiter": "Ben"}}, False, pdf=True)
        t = nd.tables
        self.assertEqual(t[0].cell(1, 1).text, "ANL-1")
        self.assertEqual([r.cells[0].text for r in t[1].rows][5:], ["Router", "Firewall", "Switch"])
        self.assertEqual(t[1].cell(2, 1).text, "2")
        self.assertEqual(b["summe"]["abweichungen"], 1)  # nur der Jahreskopf

    def test_39_prompts_und_ki_formulieren(self):
        from app import ki
        c = config.load()
        self.assertIn("feststellung_NC B (minor)", c["ki_prompts"])
        config.save({"ki_prompts": {"feststellung_NC B (minor)": "MEIN PROMPT NC B"}})
        self.assertEqual(config.load()["ki_prompts"]["feststellung_NC B (minor)"], "MEIN PROMPT NC B")
        self.assertIn("allgemein", config.load()["ki_prompts"])  # übrige Voreinstellungen bleiben
        gesehen = {}
        alt = ki.frage
        ki.frage = lambda system, prompt, audit_id="", schema=None: (gesehen.update(s=system, p=prompt), {"text": "Formuliert."})[1]
        try:
            self.assertEqual(ki.formulieren("feststellung", "zugang nicht geprüft", {"einstufung": "NC B (minor)"}), "Formuliert.")
        finally:
            ki.frage = alt
            config.save({"ki_prompts": {}})
        self.assertIn("MEIN PROMPT NC B", gesehen["p"])
        self.assertIn("zugang nicht geprüft", gesehen["p"])
        self.assertIn("JSON", gesehen["s"])

    def test_42_bnetza_ki_und_falsch_abgelegt(self):
        from docx import Document
        from unittest import mock
        from app import bnetza, ki
        # neue 27019-Liste (synthetisch): Spalten Nr. | Anforderung | Remark | Covered by
        neu = Document()
        t = neu.add_table(rows=1, cols=4)
        for i, x in enumerate(["Nr.", "Requirement", "Remark", "Covered by"]):
            t.rows[0].cells[i].text = x
        for nr, txt in [("5.1", "Policies"), ("5.2", "Roles"), ("5.3", "Segregation of duties"), ("5.4", "Management")]:
            c = t.add_row().cells
            c[0].text, c[1].text, c[2].text, c[3].text = nr, txt, "Remark Anm", ""
        alt = Document()
        t = alt.add_table(rows=1, cols=3)
        t.rows[0].cells[0].text, t.rows[0].cells[1].text, t.rows[0].cells[2].text = "Nr.", "Anforderung", "Anmerkung"
        for nr, txt, anm in [("A.5.1.1", "Policies", "IS-01"), ("A.6.1.2", "Segregation of duties", "RK-2"), ("A.9.2.1", "User", ""),
                             ("A.12.1.2", "Change", "CAB"), ("A.18.1.1", "Legal", "Kataster")]:
            c = t.add_row().cells
            c[0].text, c[1].text, c[2].text = nr, txt, anm
        self.assertEqual(len(bnetza._alte_27019_tabellen(alt)), 1)
        import io
        puffer = io.BytesIO()
        alt.save(puffer)
        gesehen = {}

        def frage(system, prompt, zweck="", schema=None):
            gesehen["zweck"] = zweck
            return {"zellen": [{"tabelle": 0, "zeile": 1, "spalte": 2, "text": "IS-01", "quelle": "T1.1"},
                               {"tabelle": 0, "zeile": 3, "spalte": 2, "text": "RK-2", "quelle": "T1.2"},
                               {"tabelle": 0, "zeile": 1, "spalte": 1, "text": "überschreiben?", "quelle": "x"},  # Vorlagentext: nie
                               {"tabelle": 0, "zeile": 0, "spalte": 3, "text": "Kopf", "quelle": "x"}],  # Kopfzeile: nie
                    "zeilen": []}
        with mock.patch.object(ki, "frage", frage), \
                mock.patch.object(ki, "status", lambda z="", a="": {"bereit": True, "anbieter": "ollama", "modell": "m"}), \
                mock.patch.object(bnetza, "_verwaltete_felder", lambda a: set()):
            r = bnetza._uebertragen(neu, alt, {"stammdaten": {}}, False, False, "a27019")
        self.assertEqual(gesehen["zweck"], "bnetza_27019")
        self.assertEqual(r["ki"]["eintraege"], 2)
        zeilen = [[c.text for c in row.cells] for row in neu.tables[0].rows]
        self.assertEqual(zeilen[0], ["Nr.", "Requirement", "Remark", "Covered by"])
        self.assertEqual(zeilen[1][1], "Policies")
        self.assertIn("IS-01", zeilen[1][2])
        self.assertIn("RK-2", zeilen[3][2])
        self.assertTrue(r["_ki_cache"])
        # KI je Einsatzfall: „aus“ → keine Anfrage, nur Hinweis
        config.save({"ki_auswahl": {"bnetza_27019": "aus"}})
        try:
            puffer.seek(0)
            r = bnetza._uebertragen(Document(), Document(puffer), {"stammdaten": {}}, False, False, "a27019")
            self.assertTrue(any("Prompts" in h for h in r["hinweise"]))
        finally:
            config.save({"ki_auswahl": {}})
        # falsch abgelegt (Formularnummer)
        d = {"name": "Anlage 3 - A50-01F208 - Betriebsstätten 1b.pdf", "typ_vermutet": "betriebsstaetten"}
        self.assertIn("Betriebsstätten 1b", bnetza._falsch_abgelegt("x", d, {"datei": "A50-01F209 - Assets 1b.docx", "typ": "assets", "titel": "Assets 1b"}))
        self.assertEqual(bnetza._falsch_abgelegt("x", {"name": "Vorjahr.pdf", "typ_vermutet": ""}, {"datei": "A50-01F209 - Assets 1b.docx", "typ": "assets", "titel": "Assets 1b"}), "")

    def test_44_altes_word_format_mit_docx_endung(self):
        import subprocess
        from unittest import mock
        from app import pdfexport
        if not pdfexport._soffice():
            self.skipTest("LibreOffice fehlt")
        aid = new_confirmed()
        audits.create_audit_folder(aid)
        folder = Path(audits.get_audit(aid)["folder"])
        tmp = Path(tempfile.mkdtemp())
        fixtures.assets_1b(tmp / "x.docx")
        subprocess.run(["soffice", "--headless", "--convert-to", "doc", "--outdir", str(tmp), str(tmp / "x.docx")],
                       capture_output=True, timeout=120)
        ziel = folder / "A50-01F209 - Assets 1b.docx"
        ziel.write_bytes((tmp / "x.doc").read_bytes())  # .doc-Inhalt mit Endung .docx
        audits.scan_audit_folder(aid)
        d = next(x for x in audits.list_documents(aid) if x["rel_path"] == ziel.name)
        self.assertTrue(d["altes_format"])
        with self.assertRaises(wordsync.AltesFormat):
            wordsync.WordDoc(ziel)
        import base64
        from app import bnetza
        with mock.patch.object(pdfexport, "_word_tmp", lambda: None):  # Ablegen eines Altdokuments wandelt automatisch um
            r = bnetza.ablegen(aid, d["id"], [{"name": "alt.docx", "daten": base64.b64encode((tmp / "x.docx").read_bytes()).decode()}])
        self.assertIn("umgewandelt", r["umgewandelt"])
        self.assertFalse(wordsync.ist_altes_word(ziel))
        self.assertTrue(any(wordsync.ist_altes_word(p) for p in (folder / ".auditmanager" / "sicherungen").rglob("*.docx")))
        wordsync.WordDoc(ziel)

    def test_43_pdf_erzeugen(self):
        import shutil as _sh
        from unittest import mock
        from app import pdfexport
        if not pdfexport._soffice():
            self.skipTest("LibreOffice fehlt")
        aid = new_confirmed()
        tmp = Path(tempfile.mkdtemp())
        fixtures.assets_1b(tmp / "Assets.docx")
        with mock.patch.object(pdfexport, "_pfad", lambda a, d: (tmp, tmp / "Assets.docx", "Assets.docx")), \
                mock.patch.object(pdfexport, "_word_tmp", lambda: None):
            r = pdfexport.erzeugen(aid, 1)
            self.assertTrue((tmp / "Assets.pdf").is_file())
            self.assertEqual(r["name"], "Assets.pdf")
            alt = (tmp / "Assets.pdf").read_bytes()
            r = pdfexport.erzeugen(aid, 1)  # vorhanden: nur nachfragen, nichts schreiben
            self.assertTrue(r["existiert"])
            self.assertEqual(r["neuer_name"], "Assets (2).pdf")
            self.assertEqual((tmp / "Assets.pdf").read_bytes(), alt)
            r = pdfexport.erzeugen(aid, 1, "beide")
            self.assertEqual(r["name"], "Assets (2).pdf")
            r = pdfexport.erzeugen(aid, 1, "ueberschreiben")
            self.assertEqual(r["name"], "Assets.pdf")
            self.assertTrue(r["sicherung"])
            self.assertTrue((tmp / r["sicherung"]).is_file())
        _sh.rmtree(tmp, ignore_errors=True)


    def test_45_themen_und_pruefgrundlagen(self):
        import base64
        from unittest import mock
        from app import config, ki, planung, pruefgrundlagen as pg
        vorher = {k: config.load().get(k) for k in ("planung_themen", "planung_themen_entfernt", "pruefgrundlagen")}
        try:
            namen = [t["thema"] for t in pg.themen_roh()]
            # umsortieren
            pg.reihenfolge([namen[2], namen[0]] + namen[1:2] + namen[3:])
            self.assertEqual([t["thema"] for t in pg.themen_roh()][:3], [namen[2], namen[0], namen[1]])
            # neues Thema mit Normverknüpfungen, bearbeiten, Doppelname abgelehnt
            pg.thema_speichern("", {"thema": "Lieferkette OT", "art": "thema", "dauer": "45", "inhalt": "Lieferanten\nVerträge",
                                    "norm": {"ISO 27001": "A.5.19, A.5.20", "ISO 27019": ["A.5.19"]}, "norm_allgemein": ""})
            t = next(x for x in pg.themen_roh() if x["thema"] == "Lieferkette OT")
            self.assertEqual(t["norm"]["ISO 27001"], ["A.5.19", "A.5.20"])
            self.assertEqual(t["inhalt"], ["Lieferanten", "Verträge"])
            with self.assertRaises(pg.Fehler):
                pg.thema_speichern("", {"thema": namen[0]})
            pg.thema_speichern("Lieferkette OT", {"thema": "Lieferkette OT", "dauer": 60, "norm": {"ISO 27001": "A.5.19"}})
            self.assertEqual(next(x for x in pg.themen_roh() if x["thema"] == "Lieferkette OT")["dauer"], 60)
            # gelöschte Voreinstellung kommt nicht zurück
            pg.thema_loeschen(namen[1])
            self.assertNotIn(namen[1], [x["thema"] for x in pg.themen_roh()])
            # Prüfgrundlage: KI-Zuordnung (Mock), Vorschau schreibt nichts
            text = "B3S Musterbranche\n" + "\n".join(f"Anforderung {i}: Lieferanten und Zugang regeln" for i in range(1, 6))
            datei = {"name": "b3s.txt", "daten": base64.b64encode(text.encode()).decode()}
            gesehen = {}

            def frage(system, prompt, zweck="", schema=None):
                gesehen["zweck"] = zweck
                gesehen["prompt"] = prompt
                return {"kuerzel": "B3S MB", "name": "B3S Musterbranche", "anforderungen": [
                    {"id": "3.1", "titel": "Lieferantenmanagement", "iso27001": ["A5.19", "ISO 27001 A.5.20"], "thema": ""},
                    {"id": "3.2", "titel": "Zugangssteuerung", "iso27001": ["A.5.15", "X.9"], "thema": ""},
                    {"id": "4.1", "titel": "Branchenspezifische Meldung", "iso27001": [], "thema": "Lieferkette OT"},
                    {"id": "4.2", "titel": "Sonderanlage", "iso27001": [], "thema": ""}]}
            with mock.patch.object(ki, "frage", frage), \
                    mock.patch.object(ki, "status", lambda z="", a="": {"bereit": True, "anbieter": "ollama", "text": ""}):
                r = pg.analysieren([datei])
            self.assertEqual(gesehen["zweck"], "planung_pruefgrundlage")
            self.assertIn("A.5.19", gesehen["prompt"])
            self.assertIn("Lieferkette OT", gesehen["prompt"])
            self.assertEqual(r["kuerzel"], "B3S MB")
            a = {x["id"]: x for x in r["anforderungen"]}
            self.assertEqual(a["3.1"]["iso27001"], ["A.5.19", "A.5.20"])
            self.assertEqual(a["3.2"]["iso27001"], ["A.5.15"])  # unbekannte Kennung verworfen
            self.assertIsNone(config.load().get("pruefgrundlagen") or None)
            # ohne bereite KI: verständlicher Fehler
            with mock.patch.object(ki, "status", lambda z="", a="": {"bereit": False, "text": "keine KI"}):
                with self.assertRaises(pg.Fehler):
                    pg.analysieren([datei])
            # übernehmen
            e = pg.uebernehmen(r)
            self.assertEqual(e["eigene"], 2)
            self.assertEqual(e["neues_thema"], "B3S MB – weitere Anforderungen")
            th = {x["thema"]: x for x in pg.themen_roh()}
            self.assertIn("3.1", th["Lieferkette OT"]["norm"]["B3S MB"])
            self.assertIn("4.1", th["Lieferkette OT"]["norm"]["B3S MB"])
            self.assertEqual(th["B3S MB – weitere Anforderungen"]["norm"]["B3S MB"], ["4.2"])
            mit_a515 = [x for x in th.values() if "A.5.15" in (x.get("norm") or {}).get("ISO 27001", [])]
            self.assertTrue(mit_a515 and all("3.2" in x["norm"]["B3S MB"] for x in mit_a515))
            self.assertIn("B3S MB", planung.alle_spalten())
            self.assertIn("B3S MB", planung.themen_spalten("B3S MB"))
            with self.assertRaises(pg.Fehler):
                pg.uebernehmen({**r, "kuerzel": "ISO 27001"})
            # über die API: Infos der Auditplanung + Normtext
            aid = new_confirmed()
            info = planung.info(aid, {})
            self.assertTrue(any(x["kuerzel"] == "B3S MB" and x["eigene"] == 2 for x in info["pruefgrundlagen"]))
            self.assertIn("B3S MB", [x["key"] for x in info["spalten_alle"]])
            self.assertIn("B3S MB 3.1", planung.norm_text(th["Lieferkette OT"], {}, ["B3S MB"]))
            # entfernen
            pg.entfernen("B3S MB")
            self.assertNotIn("B3S MB", planung.alle_spalten())
            self.assertFalse(any("B3S MB" in (x.get("norm") or {}) for x in pg.themen_roh()))
        finally:
            config.save({k: v for k, v in vorher.items()})


    def test_46_unabhaengigkeit_freie_plaetze_na_und_umwandlung_robust(self):
        import subprocess as _sp
        from unittest import mock
        from app import pdfexport
        fixtures.unabhaengigkeit(TMP / "vorlagen" / "A00F202 - Unabhaengigkeit.docx")
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F202 - Unabhaengigkeit.docx"),
                            {**VALS, "Auditor1": "Bea Zwei"})
        audits.create_audit_folder(aid)
        did = next(d["id"] for d in audits.list_documents(aid) if "A00F202" in d["rel_path"])
        by = {f["name"]: f for f in dokfelder.ansicht(aid, did)["felder"]}
        self.assertFalse(by["Auditteam2"].get("na"))  # besetzt (Auditor1)
        self.assertFalse(by["DatumAuditteam2"].get("na"))
        self.assertTrue(by["DatumAuditteam2"]["leer"])  # Datum der Unterschrift bleibt offen
        self.assertTrue(by["Auditteam3"].get("na") and by["Auditteam3"].get("auto_na"))  # frei → n.A.
        self.assertTrue(by["DatumAuditteam3"].get("na"))
        self.assertFalse(by["DatumAuditteam3"]["leer"])
        # Umwandlung: hängt Word, kommt der nächste Weg; scheitern alle, gibt es eine klare Meldung
        src = Path(tempfile.mkdtemp()) / "x.doc"
        src.write_bytes(b"\xd0\xcf\x11\xe0 kaputt")
        with mock.patch.object(pdfexport, "_word_tmp", lambda: Path(tempfile.mkdtemp())), \
                mock.patch.object(pdfexport, "_mit_word", mock.Mock(side_effect=_sp.TimeoutExpired("osascript", 10))), \
                mock.patch.object(pdfexport, "_soffice", lambda: None), mock.patch.object(pdfexport.sys, "platform", "darwin"), \
                mock.patch.object(pdfexport, "_mit_textutil", mock.Mock(side_effect=pdfexport.Fehler("textutil kaputt"))):
            with self.assertRaises(pdfexport.Fehler) as cm:
                pdfexport._konvertieren(src, "y.docx", "format document", "docx")
        self.assertIn("Microsoft Word", str(cm.exception))
        self.assertIn("textutil", str(cm.exception))

        def textutil_ok(quelle, ziel):
            from docx import Document
            Document().save(str(ziel))
        with mock.patch.object(pdfexport, "_word_tmp", lambda: Path(tempfile.mkdtemp())), \
                mock.patch.object(pdfexport, "_mit_word", mock.Mock(side_effect=pdfexport.Fehler("Dialog"))), \
                mock.patch.object(pdfexport, "_soffice", lambda: None), mock.patch.object(pdfexport.sys, "platform", "darwin"), \
                mock.patch.object(pdfexport, "_mit_textutil", textutil_ok):
            tmp, weg = pdfexport._konvertieren(src, "y.docx", "format document", "docx")
        self.assertTrue(weg.startswith("textutil") and tmp.is_file())
        # zweite gleichzeitige Umwandlung wird abgewiesen statt Word doppelt zu starten
        self.assertTrue(pdfexport._umwandlung.acquire(blocking=False))
        try:
            p = docpath(aid, "A00F202 - Unabhaengigkeit.docx")
            orig = p.read_bytes()
            p.write_bytes(wordsync.OLE_MAGIC + b"\0" * 100)
            with self.assertRaises(pdfexport.Fehler):
                pdfexport.in_docx_umwandeln(aid, did)
            p.write_bytes(orig)
        finally:
            pdfexport._umwandlung.release()


    def test_47_auditzusammenfassung_und_workflow_doku(self):
        import time as _t
        from unittest import mock
        from docx import Document
        from app import ki, pdfexport, zusammenfassung as zf
        config.save({"zf_bausteine": []})                       # ohne Textbausteine: Punkte aus den Ausfüllhinweisen
        self.addCleanup(lambda: config.save({"zf_bausteine": config.load_defaults()["zf_bausteine"]}))
        fixtures.bericht_mit_freitext(TMP / "vorlagen" / "A00F208 - Bericht Freitext.docx")
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F208 - Bericht Freitext.docx", "A00F251 - Freigabeprotokoll.docx"))
        audits.create_audit_folder(aid)
        st = zf.stellen(aid)
        self.assertEqual([(x["titel"], x["art"], x["leer"]) for x in st],
                         [("Firmenprofil", "firmenprofil", True), ("Zusammenfassung", "audit", True)])
        p = docpath(aid, "A00F208 - Bericht Freitext.docx")
        r = zf.speichern(aid, st[0]["dok"], 1, "Die Muster GmbH stellt Teile her.\n\nZweiter Absatz.", st[0]["stand"])
        self.assertTrue(r["sicherung"])
        texte = [x.text for x in Document(str(p)).paragraphs]
        self.assertIn("Die Muster GmbH stellt Teile her.", texte)
        self.assertIn("Firmenprofil", texte)  # Überschrift bleibt
        self.assertEqual(sum(1 for x in texte if "Beliebig" in x), 1)  # Platzhalter nur noch in der Zusammenfassung
        self.assertIn("Organisation: Muster GmbH", "\n".join(texte))  # Formularfelder unberührt
        st2 = zf.stellen(aid)
        self.assertEqual(st2[0]["text"], "Die Muster GmbH stellt Teile her.\n\nZweiter Absatz.")
        # alter Stand (inzwischen geändert) -> nichts überschreiben
        with self.assertRaises(zf.Fehler) as cm:
            zf.speichern(aid, st[0]["dok"], 1, "Anders", st[0]["stand"])
        self.assertEqual(cm.exception.status, 409)
        # KI-Entwurf: Einsatzfall je Stelle, schreibt nichts
        gesehen = {}

        def frage(system, prompt, zweck="", schema=None):
            gesehen["zweck"], gesehen["prompt"] = zweck, prompt
            return {"text": "Das Audit verlief planmäßig."}
        vorher = p.read_bytes()
        with mock.patch.object(ki, "frage", frage), \
                mock.patch.object(ki, "status", lambda z="", a="": {"bereit": True, "anbieter": "ollama"}):
            r = zf.ki_entwurf(aid, st[1]["dok"], 2, "Stichpunkt: gut")
        self.assertEqual((gesehen["zweck"], r["text"]), ("zusammenfassung_audit", "Das Audit verlief planmäßig."))
        self.assertIn("Stichpunkt: gut", gesehen["prompt"])
        self.assertIn("Hervorzuhebende Aspekte", gesehen["prompt"])
        self.assertEqual(p.read_bytes(), vorher)
        # KI-Entwurf ist sofort in der App gesichert und erscheint beim nächsten Öffnen wieder
        self.assertEqual(zf.stellen(aid)[1].get("entwurf"), "Das Audit verlief planmäßig.")
        zf.entwurf_speichern(aid, st[1]["dok"], 2, "Eigener Text")
        self.assertEqual(zf.stellen(aid)[1].get("entwurf"), "Eigener Text")
        st3 = zf.stellen(aid)
        zf.speichern(aid, st3[1]["dok"], 2, "Eigener Text", st3[1]["stand"])
        self.assertNotIn("entwurf", zf.stellen(aid)[1])   # steht jetzt im Dokument
        zf.speichern(aid, st3[1]["dok"], 2, "", zf.stellen(aid)[1]["stand"])
        zf.entwurf_speichern(aid, st[1]["dok"], 2, "")
        # offene Stellen
        o = zf.offene(aid)
        self.assertEqual([x["titel"] for x in o["texte"]], ["Zusammenfassung"])
        # Workflow-Doku: ohne Freigabeprotokoll, Ordner Jahr_Organisation, vorhandene PDFs -> nachfragen
        plan = zf.workflow_plan(aid)
        self.assertEqual(plan["ordner"], "2027_Muster GmbH")
        self.assertFalse(any("Freigabe" in d["datei"] for d in plan["dokumente"]))
        self.assertTrue(plan["ausgelassen"])

        def konv(src, name, fmt, ext):
            tmp = Path(tempfile.mkdtemp()) / name
            tmp.write_bytes(b"%PDF-1.4 " + Path(src).name.encode())
            return tmp, "Test"

        def warten(j):
            for _ in range(100):
                s = zf.workflow_status(aid, j)
                if s["fertig"]:
                    return s
                _t.sleep(0.05)
            self.fail("Workflow nicht fertig")
        with mock.patch.object(pdfexport, "_konvertieren", konv):
            s = warten(zf.workflow_starten(aid)["job"])
            self.assertEqual((len(s["ergebnisse"]), s["fehler"]), (len(plan["dokumente"]), []))
            ordner = Path(audits.get_audit(aid)["folder"]) / "2027_Muster GmbH"
            self.assertTrue((ordner / "A00F208 - Bericht Freitext.pdf").is_file())
            self.assertFalse(any("Freigabe" in x.name for x in ordner.iterdir()))
            r = zf.workflow_starten(aid)
            self.assertTrue(r["nachfragen"])
            s = warten(zf.workflow_starten(aid, "beide")["job"])
            self.assertTrue((ordner / "A00F208 - Bericht Freitext (2).pdf").is_file())
            s = warten(zf.workflow_starten(aid, "ueberschreiben")["job"])
            self.assertFalse(s["fehler"])

    def test_48_screenshots_im_auditordner(self):
        import base64, os, time as _t
        from app import eigennotizen, screenshots
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",))
        png = base64.b64encode(b"\x89PNG\r\n\x1a\nTEST").decode()
        # vor dem Anlegen des Auditordners: nur in der App
        r = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "Screenshot 2026-12-14-08-00-00.png", "daten": png}])
        audits.create_audit_folder(aid)
        folder = audits.audit_folder(audits.get_audit(aid))
        self.assertFalse((folder / "Screenshots").exists())
        eigennotizen.uebersicht(aid)   # legt Ordner + Kopie nach
        heute = _t.strftime("%Y_%m_%d")
        dateien = sorted(x.name for x in (folder / "Screenshots").iterdir())
        self.assertEqual(len(dateien), 1)
        self.assertRegex(dateien[0], rf"^{heute}_Screenshot \d\d\.\d\d\.png$")
        # Thema setzen -> Kopie wird umbenannt
        eigennotizen.datei_aendern(aid, r["neu"][0], {"thema": "Firewallregeln"})
        self.assertEqual(sorted(x.name for x in (folder / "Screenshots").iterdir()), [f"{heute}_Firewallregeln.png"])
        # zweiter mit gleichem Thema -> (2)
        # derselbe Screenshot noch einmal: nicht doppelt (Ben, 15.12.2026)
        self.assertEqual(eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "y.png", "daten": png}])["doppelt"], ["y.png"])
        png2 = base64.b64encode(b"\x89PNG\r\n\x1a\nTEST2").decode()
        r2 = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "x.png", "daten": png2}])
        eigennotizen.datei_aendern(aid, r2["neu"][0], {"thema": "Firewallregeln"})
        self.assertEqual(sorted(x.name for x in (folder / "Screenshots").iterdir()),
                         [f"{heute}_Firewallregeln (2).png", f"{heute}_Firewallregeln.png"])
        # Löschen -> Kopie nach .auditmanager/entfernt
        eigennotizen.loeschen(aid, r2["neu"][0])
        self.assertEqual(sorted(x.name for x in (folder / "Screenshots").iterdir()), [f"{heute}_Firewallregeln.png"])
        self.assertTrue(list((folder / ".auditmanager" / "entfernt").rglob(f"{heute}_Firewallregeln (2).png")))
        # macOS-Screenshot im Beobachtungsordner -> ins aktive Audit
        quelle = TMP / "schreibtisch"
        quelle.mkdir(exist_ok=True)
        self.assertEqual(screenshots.pruefen(quelle), [])            # kein Audit aktiv
        screenshots.aktiv_melden(aid)
        bild = quelle / "Bildschirmfoto 2026-12-14 um 09.15.02.png"
        bild.write_bytes(b"\x89PNG\r\n\x1a\nMAC")
        (quelle / "Urlaub.png").write_bytes(b"\x89PNG")             # kein Screenshot-Name -> ignoriert
        alt = quelle / "Bildschirmfoto alt.png"
        alt.write_bytes(b"\x89PNG")
        os.utime(alt, (screenshots._start - 100, screenshots._start - 100))  # vor App-Start -> ignoriert
        self.assertEqual(screenshots.pruefen(quelle), [])            # erst beim zweiten Durchlauf (Datei fertig)
        ids = screenshots.pruefen(quelle)
        self.assertEqual(len(ids), 1)
        self.assertEqual(screenshots.pruefen(quelle), [])            # nicht doppelt
        self.assertTrue(bild.exists())                               # Original bleibt
        self.assertEqual(screenshots.aktiv_melden(aid)["uebernommen"], 1)
        self.assertEqual(len(list((folder / "Screenshots").iterdir())), 2)
        # abgeschaltet
        config.save({"screenshots_uebernehmen": False})
        (quelle / "Screenshot 2.png").write_bytes(b"\x89PNG2")
        screenshots.pruefen(quelle); self.assertEqual(screenshots.pruefen(quelle), [])
        config.save({"screenshots_uebernehmen": True})
        # inaktiv nach Ablauf
        self.assertEqual(screenshots.pruefen(quelle, jetzt=_t.time() + 10000), [])

    def test_49_claude_ueber_abo_cli(self):
        import json as _j, stat
        from app import ki
        fake = TMP / "fake_claude"
        log = TMP / "fake_claude.log"
        fake.write_text("""#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[:2] == ["auth", "status"]:
    m = open(os.environ["FAKE_AUTH"]).read().strip()
    print(json.dumps({"loggedIn": m != "none", "authMethod": m})); sys.exit(0 if m != "none" else 1)
eingabe = sys.stdin.read()
open(os.environ["FAKE_LOG"], "w").write(json.dumps({"args": a, "key": "ANTHROPIC_API_KEY" in os.environ, "cwd": os.getcwd(), "eingabe": eingabe}))
print(json.dumps({"type": "result", "is_error": False, "result": 'Hier: {"text": "Neutral formuliert."}'}))
""")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        auth = TMP / "fake_auth"
        auth.write_text("none")
        os.environ.update({"FAKE_AUTH": str(auth), "FAKE_LOG": str(log), "ANTHROPIC_API_KEY": "sk-test"})
        try:
            config.save({"ki": {**(config.load().get("ki") or {}), "stand": 2, "claude_cli": str(fake)},
                         "ki_auswahl": {"notiz_formulieren": "claude"}})
            ki._cli_cache.clear()
            st = ki.status("notiz_formulieren")
            self.assertFalse(st["bereit"]); self.assertIn("nicht angemeldet", st["text"])
            auth.write_text("claude.ai"); ki._cli_cache.clear()
            self.assertTrue(ki.status("notiz_formulieren")["bereit"])
            self.assertEqual(ki.formulieren("notiz", "stichpunkte"), "Neutral formuliert.")
            aufruf = _j.loads(log.read_text())
            self.assertFalse(aufruf["key"])                       # Abo, nicht API-Abrechnung
            i = aufruf["args"].index("--tools"); self.assertEqual(aufruf["args"][i + 1], "")
            self.assertIn("--no-session-persistence", aufruf["args"])
            self.assertIn("auditmanager-ki-", aufruf["cwd"])
            self.assertIn("stichpunkte", aufruf["eingabe"])
            i = aufruf["args"].index("--system-prompt"); self.assertIn("keinen Internetzugriff", aufruf["args"][i + 1])
            # Firmenprofil: Internetrecherche erlaubt (nur WebSearch/WebFetch)
            config.save({"ki_auswahl": {"zusammenfassung_firmenprofil": "claude"}})
            ki.frage(ki.system(), "Profil", "zusammenfassung_firmenprofil", ki.SCHEMA_TEXT)
            aufruf = _j.loads(log.read_text())
            i = aufruf["args"].index("--tools"); self.assertEqual(aufruf["args"][i + 1], "WebSearch,WebFetch")
            i = aufruf["args"].index("--allowedTools"); self.assertEqual(aufruf["args"][i + 1], "WebSearch,WebFetch")
            self.assertTrue(ki.internet("zusammenfassung_firmenprofil")); self.assertFalse(ki.internet("notiz_formulieren"))
            config.save({"ki_internet": {"zusammenfassung_firmenprofil": False}})
            ki.frage(ki.system(), "Profil", "zusammenfassung_firmenprofil", ki.SCHEMA_TEXT)
            aufruf = _j.loads(log.read_text())
            i = aufruf["args"].index("--tools"); self.assertEqual(aufruf["args"][i + 1], "")
            config.save({"ki_internet": {}, "ki_auswahl": {"notiz_formulieren": "claude"}})
            # nicht installiert
            config.save({"ki": {**config.load()["ki"], "claude_cli": str(TMP / "gibtsnicht")}})
            with mock.patch.object(ki, "claude_cli", return_value=""):
                ki._cli_cache.clear()
                self.assertIn("nicht installiert", ki.status("notiz_formulieren")["text"])
                with self.assertRaises(ki.KiFehler):
                    ki.formulieren("notiz", "x")
            # API-Weg weiterhin wählbar
            config.save({"ki": {**config.load()["ki"], "claude_weg": "api"}})
            self.assertEqual(ki.status("notiz_formulieren").get("weg"), "api")
        finally:
            for k in ("FAKE_AUTH", "FAKE_LOG", "ANTHROPIC_API_KEY"):
                os.environ.pop(k, None)
            config.save({"ki": {**config.load()["ki"], "claude_weg": "abo", "claude_cli": ""}, "ki_auswahl": {}})
            ki._cli_cache.clear()

    def test_50_screenshots_zuordnen_und_im_notizen_dokument(self):
        import base64, io, zipfile
        from unittest import mock
        from PIL import Image
        from app import eigennotizen, ki
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Zugriffssteuerung", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Lieferantenmanagement", "dauer": 60, "auditor": "BH"}]}), 1, db.now(), db.now()))
        ss = eigennotizen.uebersicht(aid)["sessions"]
        def bild(farbe):
            buf = io.BytesIO(); Image.new("RGB", (40, 20), farbe).save(buf, "PNG")
            return base64.b64encode(buf.getvalue()).decode()
        png = bild("red")
        # macOS-Name mit Uhrzeit 10:15 -> Session 2; manuell zugeordneter bleibt; Ablage ohne Zeit -> bleibt allgemein
        r1 = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "Bildschirmfoto 2027-02-10 um 10.15.02.png", "daten": png}],
                                          session=ss[1]["id"], automatisch=True)
        r2 = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "Screenshot 2027-02-10-09-05-00.png", "daten": bild("blue")}], session=ss[2]["id"])
        r3 = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "x.png", "daten": bild("green")}])
        # Ben (14.12.): nicht die gerade gewählte Session, sondern vorläufig nach Aufnahmezeit (danach KI nach Inhalt)
        sc0 = {d["_id"]: d for d in eigennotizen.uebersicht(aid)["dateien"] if d["art"] == "screenshot"}
        self.assertEqual(sc0[r1["neu"][0]]["session"], ss[2]["id"])
        self.assertEqual(sc0[r2["neu"][0]]["session"], ss[1]["id"])
        eigennotizen.datei_aendern(aid, r2["neu"][0], {"session": ss[2]["id"]})   # bewusst gewählt
        tr = eigennotizen.dateien_ablegen(aid, "transkript", [{"name": "t.txt", "daten": base64.b64encode(b"Rollen.").decode()}])
        # lokale KI liefert Session-Nummer statt id
        antwort = {"sessions": [{"id": "1.1", "notiz": "Rollenkonzept erläutert.", "dokumente": []}], "feststellungen": []}
        eigennotizen.notiz_speichern(aid, ss[1]["id"], {"notiz": "Eigene Stichpunkte."})
        with mock.patch.object(ki, "status", return_value={"anbieter": "ollama", "bereit": True, "text": ""}), \
                mock.patch.object(ki, "transkript_auswerten", return_value=antwort):
            res = eigennotizen.analysieren(aid, tr["neu"][0])
        self.assertEqual(res["sessions"], 1)
        self.assertEqual(res["screenshots"], 0)
        u = eigennotizen.uebersicht(aid)
        n = {x["session"]: x for x in u["notizen"]}
        self.assertEqual(n[ss[1]["id"]]["notiz"], "Eigene Stichpunkte.\n\nRollenkonzept erläutert.")
        sc = {d["_id"]: d for d in u["dateien"] if d["art"] == "screenshot"}
        self.assertEqual(sc[r1["neu"][0]]["session"], ss[2]["id"])   # nach Zeit
        self.assertEqual(sc[r2["neu"][0]]["session"], ss[2]["id"])   # bewusst gewählt, bleibt
        self.assertEqual(sc[r3["neu"][0]]["session"], "")
        # Notizen-Dokument (BH): Bilder eingebettet, Text stabil
        audits.sync_all(aid)
        p = folder / "A00F213 - Notizen Sessions_BH.docx"
        zeilen = planung.lies_sessions(*planung.finde_sessions(wordsync.WordDoc(p)))
        self.assertEqual(zeilen[1][1].count(planung.BILD_MARKE), 2)
        with zipfile.ZipFile(p) as z:
            xml = z.read("word/document.xml").decode()
            self.assertNotIn(">Bild: ", xml)          # nur das Bild, keine Bildunterschrift (Ben, 14.12.2026)
            self.assertNotIn(">Screenshot: ", xml)
        # Stelle im Fließtext: hinter der Zeile mit den meisten gleichen Begriffen, sonst am Ende
        t = planung.bilder_im_text("Lieferantenbewertung erläutert.\nFirewall-Regelwerk wurde eingesehen.\nSchulungen geplant.",
                                   [("Bild: a.png", "Firewall Regelwerk Übersicht"), ("Bild: b.png", "Organigramm")])
        self.assertEqual(t.split("\n"), ["Lieferantenbewertung erläutert.", "Firewall-Regelwerk wurde eingesehen.", "Bild: a.png",
                                         "Schulungen geplant.", "Bild: b.png"])
        with zipfile.ZipFile(p) as z:
            self.assertEqual(len([x for x in z.namelist() if x.startswith("word/media/")]), 2)
            self.assertEqual(z.read("word/document.xml").decode().count("<w:drawing>"), 2)
        audits.sync_all(aid)
        self.assertEqual(audits.list_pending(aid), [])
        with zipfile.ZipFile(p) as z:
            self.assertEqual(z.read("word/document.xml").decode().count("<w:drawing>"), 2)

    def test_51_auditplan_leere_felder_automatisch_na(self):
        shutil.copy(TMP / "vorlagen" / "A00F200 - Stammdatenblatt.docx", TMP / "vorlagen" / "A00F299 - Auditplan Felder.docx")
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F299 - Auditplan Felder.docx"), {**VALS, "Land": "", "Mitarbeiter": ""})
        audits.create_audit_folder(aid)
        docs = {d["rel_path"]: d["id"] for d in audits.list_documents(aid)}
        plan = dokfelder.ansicht(aid, docs["A00F299 - Auditplan Felder.docx"])
        stamm = dokfelder.ansicht(aid, docs["A00F200 - Stammdatenblatt.docx"])
        pf = set(config.load()["pflichtfelder"])
        leer_plan = [f for f in plan["felder"] if f.get("auto_na")]
        self.assertTrue(leer_plan)
        self.assertFalse([f for f in plan["felder"] if f["leer"] and f.get("relevant") and f.get("stammfeld") not in pf])
        self.assertFalse([f for f in stamm["felder"] if f.get("auto_na") and not f["name"].startswith(("clause_", "result_"))])
        # Eingabe hat Vorrang: gefülltes Feld ist nicht n.A.
        self.assertEqual({f["name"] for f in leer_plan}, {"Mitarbeiter"})
        self.assertEqual(plan["gefuellt"], plan["gesamt"])
        self.assertLess(stamm["gefuellt"], stamm["gesamt"])   # im Stammdatenblatt bleiben sie offen

    def test_52_screenshot_aufnehmen_ohne_schreibtisch(self):
        import stat
        from app import eigennotizen, screenshots
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",))
        audits.create_audit_folder(aid)
        fake = TMP / "fake_screencapture"
        fake.write_text("#!/bin/sh\nfor a; do z=$a; done\nprintf 'PNGDATA' > \"$z\"\n")
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        r = screenshots.aufnehmen(aid, "", programm=str(fake))
        self.assertFalse(r["abgebrochen"])
        d = [x for x in eigennotizen.uebersicht(aid)["dateien"] if x["art"] == "screenshot"]
        self.assertEqual(len(d), 1)
        self.assertTrue(d[0]["name"].startswith("Screenshot "))
        folder = audits.audit_folder(audits.get_audit(aid))
        self.assertEqual(len(list((folder / "Screenshots").iterdir())), 1)
        abbr = TMP / "fake_abbruch"
        abbr.write_text("#!/bin/sh\nexit 1\n"); abbr.chmod(abbr.stat().st_mode | stat.S_IEXEC)
        self.assertTrue(screenshots.aufnehmen(aid, "", programm=str(abbr))["abgebrochen"])
        with self.assertRaises(audits.Fehler):
            screenshots.aufnehmen(aid, "", programm=str(TMP / "gibtsnicht"))

    def test_53_feststellungen_ohne_transkript_spuren_und_einstufungen(self):
        from app import eigennotizen, ki
        vals = {**VALS, "Standard1": "ISO 27001", "Standard2": "ISO 9001", "Auditart2": "1. Überwachungsaudit",
                "Auditleiter": "Benjamin Hücker"}
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",), vals)
        sd = audits.get_audit(aid)["stammdaten"]
        e = bericht.einstufungen(sd)
        self.assertIn("Anmerkung", e)
        self.assertNotIn("Hinweis", e)
        self.assertNotIn("Identifizierte Schwachstelle (IS)", e)
        # Ben (16.12.2026): „Hinweis“ gibt es nicht mehr, auch nicht im Stufe-1-Verfahren
        self.assertNotIn("Hinweis", bericht.einstufungen({**sd, "Auditart1": "Zertifizierungsaudit"}))
        self.assertIn("Identifizierte Schwachstelle (IS)", bericht.einstufungen({**sd, "Auditart1": "Zertifizierungsaudit"}))
        self.assertEqual(eigennotizen._einstufung("Hinweis", e), "Anmerkung")
        self.assertEqual(eigennotizen._einstufung("Identifizierte Schwachstelle", e), "Verbesserungspotenzial (VP)")
        self.assertEqual(server._detail(aid)["einstufungen"], e)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Führungs- und Steuerungsprozess", "dauer": 60, "auditor": "BH"}]}), 1, db.now(), db.now()))
        ss = eigennotizen.uebersicht(aid)["sessions"]
        eigennotizen.notiz_speichern(aid, ss[1]["id"], {"dokumente": "Organigramm 2026"})
        zitat = "Und dann muss man sich selber durchfinden. (00:44:33)"
        vid = eigennotizen._neu(aid, "vorschlag", {"sachverhalt": "Die Berichtslinien sind laut Transkript schwer erkennbar.",
                                                   "einstufung": "Hinweis", "normbezug": "ISO 27001 5.3", "beleg": zitat,
                                                   "session": ss[1]["id"], "status": "offen", "quelle_name": "transkript.txt"})
        r = eigennotizen.validieren(None, aid, vid, server.post_item)
        f = next(x for x in bericht._items(aid, "feststellung") if x["_id"] == r["id"])
        self.assertEqual(f["einstufung"], "Anmerkung")
        self.assertNotIn("durchfinden", f["nachweis"])
        self.assertNotIn("00:44", f["nachweis"])
        self.assertIn("Session 1.1", f["nachweis"])
        self.assertIn("Organigramm 2026", f["nachweis"])
        self.assertNotIn("Transkript", f["sachverhalt"])
        self.assertIn(["Die Berichtslinien sind schwer erkennbar.", "Führungs- und Steuerungsprozess", "ISO 27001:2022 5.3"],
                      bericht.tabellen_zeilen(aid)["Anm"])
        # alte, schon übernommene Feststellung mit Zitat wird bereinigt
        d = {k: v for k, v in f.items() if not k.startswith("_")}
        d["nachweis"] = zitat + "\nSession 1.1 (Führungs- und Steuerungsprozess, BH)"
        with db.tx() as con:
            con.execute("UPDATE items SET data=? WHERE id=?", (db.j(d), f["_id"]))
        self.assertEqual(eigennotizen.spuren_bereinigen(aid), 1)
        f2 = next(x for x in bericht._items(aid, "feststellung") if x["_id"] == r["id"])
        self.assertNotIn("durchfinden", f2["nachweis"])
        self.assertEqual(eigennotizen.spuren_bereinigen(aid), 0)
        self.assertEqual(ki.ohne_transkript("Sprecher 1: Laut Transkript (00:12:01) gilt 12:30 Uhr."), "Gilt 12:30 Uhr.")

    def test_54_normspalte_mit_ausgabe_und_screenshot_benennen(self):
        import base64, io, json as _json, threading, time
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from PIL import Image
        from app import eigennotizen, ki
        vals = {**VALS, "Standard1": "ISO 27001", "Stand1": "2022", "Standard2": "ISO 9001", "Stand2": "",
                "Auditart2": "1. Überwachungsaudit", "Auditleiter": "Benjamin Hücker"}
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",), vals)
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual(bericht.standard_mit_ausgabe(sd, 1), "ISO 27001:2022")
        self.assertEqual(bericht.standard_mit_ausgabe(sd, 2), "ISO 9001:2015")
        self.assertEqual(bericht.normtext({"kriterium": "ISO 27001 A.5.19; ISO 9001 8.4"}, sd), "ISO 27001:2022 A.5.19\nISO 9001:2015 8.4")
        self.assertEqual(bericht.normtext({"standard": "ISO 27001", "kriterium": ""}, sd), "ISO 27001:2022")
        self.assertEqual(bericht.normtext({"standard": "ISO 27001", "kriterium": "5.3"}, sd), "ISO 27001:2022 5.3")
        self.assertEqual(bericht.normtext({"kriterium": "ISO 27001"}, sd), "ISO 27001:2022")
        # Screenshot benennen: lokales Bildmodell über (gefälschtes) Ollama
        anfragen = []

        class Fake(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _antwort(self, d):
                b = _json.dumps(d).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_GET(self):
                self._antwort({"models": [{"name": "gemma4:26b"}, {"name": "nomic-embed-text"}]})

            def do_POST(self):
                body = _json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                if self.path == "/api/show":
                    return self._antwort({"capabilities": ["completion", "vision"] if body["model"] == "gemma4:26b" else ["embedding"]})
                anfragen.append(body)
                self._antwort({"message": {"content": _json.dumps({"name": "Firewall-Regelwerk: Übersicht (00:12:01)"})}})

        srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = config.load()
            config.save({"ki": {**(c.get("ki") or {}), "stand": 2, "anbieter": "ollama",
                                "ollama_url": f"http://127.0.0.1:{srv.server_port}"}})
            ki._bildmodell_cache.clear()
            folder = Path(audits.create_audit_folder(aid)["ordner"])
            buf = io.BytesIO(); Image.new("RGB", (3000, 1500), "blue").save(buf, "PNG")
            png = base64.b64encode(buf.getvalue()).decode()
            r = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "x.png", "daten": png}])
            for _ in range(100):
                if not eigennotizen.benennung_status(aid)["laeuft"]:
                    break
                time.sleep(0.05)
            d = next(x for x in eigennotizen._items(aid, "eigendatei") if x["_id"] == r["neu"][0])
            self.assertEqual(d["thema"], "Firewall-Regelwerk Übersicht")
            self.assertTrue(d["thema_ki"])
            self.assertEqual(anfragen[0]["model"], "gemma4:26b")
            bild = base64.b64decode(anfragen[0]["messages"][1]["images"][0])
            self.assertLessEqual(max(Image.open(io.BytesIO(bild)).size), 1568)
            self.assertTrue(any("Firewall-Regelwerk Übersicht" in p.name for p in (folder / "Screenshots").iterdir()))
            # eigenes Thema: keine automatische Umbenennung mehr; ✨ benennt auf Wunsch neu
            eigennotizen.datei_aendern(aid, r["neu"][0], {"thema": "Mein Name"})
            self.assertEqual(eigennotizen.benennen_im_hintergrund(aid), 0)
            self.assertEqual(eigennotizen.screenshot_benennen(aid, r["neu"][0])["name"], "Firewall-Regelwerk Übersicht")
            # Claude-Abo kann keine Bilder: verständlicher Fehler
            config.save({"ki_auswahl": {"screenshot_benennen": "claude"}})
            with self.assertRaises(ki.KiFehler):
                eigennotizen.screenshot_benennen(aid, r["neu"][0])
            config.save({"ki_auswahl": {"screenshot_benennen": "aus"}})
            self.assertEqual(eigennotizen.benennen_im_hintergrund(aid, [r["neu"][0]]), 0)
        finally:
            srv.shutdown()
    def test_55_auditzusammenfassung_waechst_mit_den_notizen(self):
        from unittest import mock
        from app import eigennotizen, ki, zf_wachsen, zusammenfassung as zf
        config.save({"zf_bausteine": []})
        self.addCleanup(lambda: config.save({"zf_bausteine": config.load_defaults()["zf_bausteine"]}))
        hinweis = ("Zusammenfassung:\nHervorzuhebende Aspekte, z.B. Nichtkonformitäten für die Geschäftsführung.\n"
                   "ISO 9001/ISO 14001 - Aussage zur Umsetzung der Normanforderungen\nRisikobasierter Ansatz\n"
                   "Erfüllung bindender Verpflichtungen\nMessung der Umweltleistung\nu. a.\nFür SCC/SCP-Verfahren\n"
                   "Angaben zu Baustellenbesuchen\nBei Bedarf: Erläuterungen von Einzelbefunden")
        pk = zf_wachsen.punkte(hinweis, ["ISO 27001"])
        self.assertEqual([p["punkt"] for p in pk if p["gilt"]],
                         ["Hervorzuhebende Aspekte, z.B. Nichtkonformitäten für die Geschäftsführung.",
                          "Aussage zur Umsetzung der Normanforderungen", "Risikobasierter Ansatz",
                          "Bei Bedarf: Erläuterungen von Einzelbefunden"])
        self.assertEqual([p["punkt"] for p in pk if not p["gilt"]],
                         ["Erfüllung bindender Verpflichtungen", "Messung der Umweltleistung", "Angaben zu Baustellenbesuchen"])
        self.assertTrue(all(p["gilt"] for p in zf_wachsen.punkte(hinweis, ["ISO 14001", "SCC"])))
        # Wachsen: Notizen -> KI -> Dokument (solange Ben den Text nicht selbst geändert hat)
        fixtures.bericht_mit_freitext(TMP / "vorlagen" / "A00F208 - Bericht Freitext.docx")
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F208 - Bericht Freitext.docx"))
        audits.create_audit_folder(aid)
        eigennotizen.notiz_speichern(aid, eigennotizen.ALLGEMEIN, {"notiz": "Managementbewertung vollständig."})
        antworten = [{"abschnitte": [{"nr": 1, "text": "Die Managementbewertung lag vollständig vor."}]},
                     {"abschnitte": [{"nr": 1, "text": "Die Managementbewertung lag vollständig vor. Interne Audits waren geplant."}]}]
        gesehen = []

        def frage(system, prompt, zweck="", schema=None, bilder=None):
            gesehen.append(prompt)
            return antworten[min(len(gesehen), len(antworten)) - 1]
        with mock.patch.object(ki, "frage", frage):
            erg = zf_wachsen.aktualisieren(aid)
            self.assertEqual(erg, [{"stelle": "Zusammenfassung", "geschrieben": True}])
            self.assertIn("Hervorzuhebende Aspekte des Audits", gesehen[0])
            self.assertIn("Managementbewertung vollständig", gesehen[0])
            st = [x for x in zf.stellen(aid) if x["art"] == "audit"][0]
            self.assertEqual(st["text"], "Die Managementbewertung lag vollständig vor.")
            d = [x for x in zf_wachsen.dashboard(aid) if x["titel"] == "Zusammenfassung"][0]
            self.assertEqual([p["status"] for p in d["punkte"]], ["ok"])
            self.assertTrue(d["aktuell"])
            self.assertEqual(zf_wachsen.aktualisieren(aid), [])   # nichts geändert -> keine neue Anfrage
            self.assertEqual(len(gesehen), 1)
            # Ben ändert den Text selbst -> neue Fassung nur als Vorschlag
            zf.speichern(aid, st["dok"], st["nr"], "Mein eigener Text.", st["stand"])
            eigennotizen.notiz_speichern(aid, eigennotizen.ALLGEMEIN, {"notiz": "Managementbewertung vollständig. Interne Audits geplant."})
            self.assertEqual(zf_wachsen.aktualisieren(aid), [{"stelle": "Zusammenfassung", "vorschlag": True}])
            self.assertIn("Mein eigener Text.", gesehen[1])          # baut auf Bens Text auf
            st = [x for x in zf.stellen(aid) if x["art"] == "audit"][0]
            self.assertEqual(st["text"], "Mein eigener Text.")      # nicht still überschrieben
            self.assertEqual([p["status"] for p in zf_wachsen.dashboard(aid)[1]["punkte"]], ["fehlt"])
            zf_wachsen.vorschlag_uebernehmen(aid, st["dok"], st["nr"], True)
            self.assertIn("Interne Audits waren geplant.", [x for x in zf.stellen(aid) if x["art"] == "audit"][0]["text"])
            zf_wachsen.na_setzen(aid, st["dok"], st["nr"], 1, True)
            self.assertEqual([p["status"] for p in zf_wachsen.dashboard(aid)[1]["punkte"]], ["na"])

    def test_56_hintergrundaufgaben(self):
        import time
        def warte(jid):
            for _ in range(200):
                j = server.get_job(None, {}, {}, jid)
                if j["status"] != "laeuft":
                    return j
                time.sleep(0.02)
            self.fail("Aufgabe endet nicht")
        q = {"job": ["Test"], "ziel": ["#/audit/x/meinenotizen"], "schluessel": ["k1"]}
        r = server._job_starten(lambda h, b, q, aid: {"wert": b["x"] * 2, "aid": aid}, None, {"x": 21}, q, {"aid": "a1"})
        j = warte(r["job"])
        self.assertEqual((j["status"], j["ergebnis"]), ("fertig", {"wert": 42, "aid": "a1"}))
        liste = server.get_jobs(None, {}, {})
        e = [x for x in liste if x["id"] == r["job"]][0]
        self.assertNotIn("ergebnis", e)
        self.assertEqual((e["titel"], e["schluessel"], e["audit_id"]), ("Test", "k1", "a1"))
        def kaputt(h, b, q):
            raise server.audits.Fehler("geht nicht", 409, {"existiert": True})
        j = warte(server._job_starten(kaputt, None, {}, {"job": ["X"]}, {})["job"])
        self.assertEqual((j["status"], j["fehler"], j["code"], j["details"]), ("fehler", "geht nicht", 409, {"existiert": True}))
        server.post_job_gesehen(None, {}, {}, r["job"])
        self.assertFalse(any(x["id"] == r["job"] for x in server.get_jobs(None, {}, {})))
        # alle Transkripte auswerten: eine Aufgabe, Fehler einzelner Transkripte gesammelt
        tr = [{"_id": 1, "art": "transkript", "name": "a.txt"}, {"_id": 2, "art": "transkript", "name": "b.txt"},
              {"_id": 3, "art": "screenshot", "name": "c.png"}]
        def ana(aid, iid):
            if iid == 2:
                raise RuntimeError("kaputt")
            return {"vorschlaege": 2, "screenshots": 1, "modus": "lokal", "hinweise": ["Session 1.2: x", "anderes"]}
        with mock.patch.object(server.eigennotizen, "_items", lambda aid, kind: tr), \
             mock.patch.object(server.eigennotizen, "analysieren", ana):
            r = server.post_eigene_alle_auswerten(None, {}, {}, "a1")
        self.assertEqual((r["gesamt"], r["ok"], r["vorschlaege"], r["screenshots"]), (2, 1, 2, 1))
        self.assertEqual(r["hinweise"], ["Session 1.2: x"])
        self.assertEqual(r["fehler"], ["b.txt: kaputt"])
    def test_57_lange_transkripte_in_abschnitten_mit_wiederaufnahme(self):
        import base64, json as _json, threading, time
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from app import eigennotizen, fortschritt, ki
        # Aufteilen an Zeilen-/Satzgrenzen, nichts geht verloren
        text = "\n".join(f"Zeile {i}: Die Organisation erläuterte den Prozess Nummer {i} ausführlich." for i in range(120))
        teile = ki.abschnitte(text, 2000)
        self.assertGreater(len(teile), 3)
        self.assertTrue(all(len(x) <= 2000 for x in teile))
        self.assertEqual("\n".join(teile).split(), text.split())
        lang = "Satz ohne Umbruch. " * 400
        self.assertTrue(all(len(x) <= 2000 for x in ki.abschnitte(lang, 2000)))
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        audits.create_audit_folder(aid)
        r = eigennotizen.dateien_ablegen(aid, "transkript", [{"name": "lang.txt", "daten": base64.b64encode(text.encode()).decode()}])
        iid = r["neu"][0]
        aufrufe, kaputt = [], {"an": True}
        def auswerten(teil, liste, standards, einst, audit_id="", abschnitt=""):
            aufrufe.append(abschnitt)
            if abschnitt.startswith("Abschnitt 3 ") and kaputt["an"]:
                raise ki.KiFehler("Ollama hat 900 s lang nichts geliefert")
            return {"sessions": [{"id": "allgemein", "notiz": f"Notiz {abschnitt}.", "dokumente": []}],
                    "feststellungen": [{"sachverhalt": f"Befund {abschnitt}", "einstufung": "VP"}] if abschnitt.startswith("Abschnitt 1 ") else []}
        job = {}
        fortschritt.setzen(job)
        try:
            with mock.patch.object(ki, "status", return_value={"anbieter": "ollama", "bereit": True, "text": ""}), \
                    mock.patch.object(ki, "abschnitt_groesse", return_value=2000), \
                    mock.patch.object(ki, "transkript_auswerten", auswerten):
                with self.assertRaises(audits.Fehler) as cm:
                    eigennotizen.analysieren(aid, iid)
                self.assertIn("Abschnitt 3 von", str(cm.exception))
                self.assertIn("setzt hier fort", str(cm.exception))
                self.assertEqual([a.split()[1] for a in aufrufe], ["1", "2", "3", "3"])   # Abschnitt 3: zweiter Versuch
                self.assertEqual(job["anteil"], round(2 / len(teile), 3))
                kaputt["an"] = False; aufrufe.clear()
                res = eigennotizen.analysieren(aid, iid)
        finally:
            fortschritt.setzen(None)
        self.assertEqual(aufrufe[0].split()[1], "3")               # fortgesetzt, nicht von vorn
        self.assertEqual(len(aufrufe), len(teile) - 2)
        self.assertEqual(res["vorschlaege"], 1)
        self.assertEqual(job["anteil"], 1.0)
        d = eigennotizen._eintrag(aid, iid, "eigendatei")
        self.assertNotIn("teilergebnisse", d)
        allg = {x["session"]: x for x in eigennotizen.uebersicht(aid)["notizen"]}["allgemein"]
        alles = " ".join(t["text"] for t in allg["aus_transkripten"])
        self.assertIn(f"Notiz Abschnitt {len(teile)} von {len(teile)}.", alles)
        self.assertIn("Notiz Abschnitt 1 von", alles)
        # Ollama gestreamt: Zeitlimit gilt je Lesevorgang; Stillstand -> verständlicher Fehler
        class Fake(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_POST(self):
                body = _json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(200); self.send_header("Content-Type", "application/x-ndjson"); self.end_headers()
                if body["messages"][1]["content"] == "haengt":
                    time.sleep(2.5); return
                for i, stueck in enumerate(['{"a": ', '1}']):
                    time.sleep(0.6)
                    self.wfile.write((_json.dumps({"message": {"content": stueck}, "done": False}) + "\n").encode()); self.wfile.flush()
                self.wfile.write(b'{"done": true}\n')
        srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = config.load()
            config.save({"ki": {**(c.get("ki") or {}), "stand": 2, "zeitlimit": 1, "ollama_url": f"http://127.0.0.1:{srv.server_port}"}})
            self.assertEqual(ki._ollama("s", "x"), '{"a": 1}')     # insgesamt > 1 s, aber nie 1 s Stillstand
            with self.assertRaises(ki.KiFehler) as cm:
                ki._ollama("s", "haengt")
            self.assertIn("nichts geliefert", str(cm.exception))
        finally:
            config.save({"ki": c.get("ki") or {}})
            srv.shutdown()
    def test_58_co_auditoren_notizen_im_wortlaut(self):
        import base64, io
        import docx as _docx
        from app import coauditoren, eigennotizen, ki, server
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz",
                "EMailAuditor1": "sh@example.org"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Zugriffssteuerung", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Lieferantenmanagement", "dauer": 60, "auditor": "SH"},
                            {"prozess": "Physische Sicherheit", "dauer": 60, "auditor": "SH"},
                            {"prozess": "Personalsicherheit", "dauer": 60, "auditor": "SH"}]}), 1, db.now(), db.now()))
        u = coauditoren.uebersicht(aid)
        self.assertEqual([(c["name"], c["kuerzel"], c["email"]) for c in u["coauditoren"]], [("Stefan Herz", "SH", "sh@example.org")])
        self.assertEqual([s["nr"] for s in u["coauditoren"][0]["sessions"]], ["1.2", "1.3", "1.4"])
        self.assertFalse(any(s["notizen"] for s in u["coauditoren"][0]["sessions"]))
        # eigene Feststellung, die der Co-Auditor ebenfalls notiert
        server.post_item(None, {"art": "feststellung", "daten": {"nr": "1", "einstufung": "Verbesserungspotenzial (VP)",
                         "sachverhalt": "Die Lieferantenbewertung für Cloud-Dienstleister ist nicht dokumentiert."}}, {}, aid)
        # Notizen des Co-Auditors in eigenem Format: Überschrift mit Session-Nr., Tabelle mit Session-Nr., freier Text
        d = _docx.Document()
        d.add_paragraph("Notizen Stefan")
        d.add_paragraph("1.2 Lieferantenmanagement")
        d.add_paragraph("Lieferantenliste vom 03/2026 eingesehen, 14 Lieferanten.")
        d.add_paragraph("Lieferantenbewertung für Cloud-Dienstleister ist nicht dokumentiert.")
        tb = d.add_table(rows=1, cols=3)
        tb.rows[0].cells[0].text = "1.3"
        tb.rows[0].cells[1].text = "Zutrittskontrolle per Karte, Besucherbuch fehlt am Empfang."
        tb.rows[0].cells[2].text = "A.7.2"
        buf = io.BytesIO(); d.save(buf)
        r = coauditoren.ablegen(aid, "Stefan Herz", [{"name": "Notizen SH.docx", "daten": base64.b64encode(buf.getvalue()).decode()},
                                                      {"name": "foto.png", "daten": ""}])
        self.assertEqual(r["abgelehnt"], ["foto.png"])
        with mock.patch.object(ki, "status", return_value={"anbieter": "aus", "bereit": False, "text": ""}):
            res = coauditoren.auswerten(aid, r["neu"][0])
        self.assertEqual((res["sessions"], res["ohne_notizen"]), (2, 1))
        ss = {s["nr"]: s["id"] for s in eigennotizen.sessions(aid, audits.get_audit(aid)["stammdaten"])[1:]}
        tx = coauditoren.texte(aid, "Stefan Herz")
        self.assertEqual(tx[ss["1.2"]], "Lieferantenliste vom 03/2026 eingesehen, 14 Lieferanten.\n"
                                         "Lieferantenbewertung für Cloud-Dienstleister ist nicht dokumentiert.")   # Wortlaut
        self.assertEqual(tx[ss["1.3"]], "Zutrittskontrolle per Karte, Besucherbuch fehlt am Empfang.")
        allg = [n for n in coauditoren.uebersicht(aid)["coauditoren"][0]["notizen"] if n["session"] == "allgemein"]
        self.assertEqual(allg[0]["text"], "Notizen Stefan")
        ampel = {s["nr"]: s["notizen"] for s in coauditoren.uebersicht(aid)["coauditoren"][0]["sessions"]}
        self.assertEqual(ampel, {"1.2": True, "1.3": True, "1.4": False})
        # Abgleich: Lieferantenbewertung ist schon eigene Feststellung, Besucherbuch ist neu
        v = {x["rohtext"]: x for x in coauditoren.vorschlaege(aid)["coauditoren"][0]["vorschlaege"]}
        self.assertEqual(v["Lieferantenbewertung für Cloud-Dienstleister ist nicht dokumentiert."]["status"], "doppelt")
        self.assertIn("Feststellung 1", v["Lieferantenbewertung für Cloud-Dienstleister ist nicht dokumentiert."]["gleich"])
        neu = v["Zutrittskontrolle per Karte, Besucherbuch fehlt am Empfang."]
        self.assertEqual((neu["status"], neu["session"]), ("offen", ss["1.3"]))
        # ins Notizen-Exemplar des Co-Auditors (nicht in meins)
        audits.sync_all(aid)
        sh = planung.lies_sessions(*planung.finde_sessions(wordsync.WordDoc(folder / "A00F213 - Notizen Sessions_SH.docx")))
        bh = planung.lies_sessions(*planung.finde_sessions(wordsync.WordDoc(folder / "A00F213 - Notizen Sessions_BH.docx")))
        z = {x[0]: x[1] for x in sh}
        self.assertTrue(z["1.2"].startswith("10.02.2027 10:00 - 11:00: Lieferantenmanagement (SH)"))
        self.assertTrue(z["1.2"].endswith("Lieferantenbewertung für Cloud-Dienstleister ist nicht dokumentiert."))
        self.assertNotIn("Besucherbuch", " ".join(x[1] for x in bh))
        # Co-Auditor schickt das ausgefüllte App-Exemplar zurück: Sessionkopf wird nicht doppelt übernommen
        rueck = coauditoren.bloecke("x.docx", (folder / "A00F213 - Notizen Sessions_SH.docx").read_bytes())
        alle = eigennotizen.sessions(aid, audits.get_audit(aid)["stammdaten"])[1:]
        bl = coauditoren.absaetze(rueck)
        zu = coauditoren.fest_zuordnen(bl, [s for s in alle if "SH" in s["kuerzel"]], alle, coauditoren._koepfe(aid, audits.get_audit(aid)["stammdaten"], "Stefan Herz"))
        t12 = [b["text"] for b, s in zip(bl, zu) if s == ss["1.2"]]
        self.assertEqual(t12, [tx[ss["1.2"]]])
        # Übernahme in Feststellungen
        with mock.patch.object(ki, "status", return_value={"anbieter": "aus", "bereit": False, "text": ""}):
            coauditoren.vorschlag_aendern(aid, neu["_id"], {"sachverhalt": "Ein Besucherbuch wurde am Empfang nicht geführt.",
                                                            "einstufung": "Verbesserungspotenzial (VP)"})
            f = coauditoren.uebernehmen(None, aid, neu["_id"], server.post_item)
        fs = [x for x in planung._items(aid, "feststellung") if x["_id"] == f["id"]][0]
        self.assertEqual((fs["sachverhalt"], fs["rohtext"], fs["bereich"]), ("Ein Besucherbuch wurde am Empfang nicht geführt.",
                         "Zutrittskontrolle per Karte, Besucherbuch fehlt am Empfang.", "Physische Sicherheit"))
        with self.assertRaises(audits.Fehler):
            coauditoren.uebernehmen(None, aid, neu["_id"], server.post_item)
        # erneutes Auswerten verdoppelt nichts und lässt Übernommenes stehen
        with mock.patch.object(ki, "status", return_value={"anbieter": "aus", "bereit": False, "text": ""}):
            coauditoren.auswerten(aid, r["neu"][0])
        st = [x["status"] for x in coauditoren.vorschlaege(aid)["coauditoren"][0]["vorschlaege"]]
        self.assertEqual(sorted(st), ["doppelt", "uebernommen"])
        self.assertEqual(len(coauditoren.texte(aid, "Stefan Herz")), 2)
        # Datei entfernen: Notizen raus, Übernommenes bleibt
        coauditoren.datei_loeschen(aid, r["neu"][0])
        self.assertEqual(coauditoren.texte(aid, "Stefan Herz"), {})
        self.assertEqual([x["status"] for x in coauditoren.vorschlaege(aid)["coauditoren"][0]["vorschlaege"]], ["uebernommen"])
        # mit KI: freie Notizen ohne Nummern, KI liefert nur Absatznummern und wörtliche Zitate
        frei = "Personal\nNDA wird bei Einstellung unterschrieben, Schulungsnachweise lagen nur teilweise vor.\nSonstiges zum Wetter."
        r2 = coauditoren.ablegen(aid, "Stefan Herz", [{"name": "frei.txt", "daten": base64.b64encode(frei.encode()).decode()}])
        gesehen = {}
        def co_auswerten(teil, liste, standards, einst, abschnitt=""):
            gesehen["teil"] = teil
            return {"zuordnung": [{"absatz": 2, "session": "1.4"}],
                    "feststellungen": [{"absaetze": [2], "zitat": "Schulungsnachweise lagen nur teilweise vor.", "einstufung": "Verbesserungspotenzial (VP)",
                                        "normbezug": "ISO 27001 A.6.3", "session": "1.4"}]}
        bereit = {"anbieter": "ollama", "bereit": True, "text": ""}
        with mock.patch.object(ki, "status", return_value=bereit), mock.patch.object(ki, "co_auswerten", co_auswerten), \
                mock.patch.object(ki, "co_abgleich", return_value={"ergebnisse": []}), \
                mock.patch.object(ki, "formulieren", return_value="Schulungsnachweise lagen nicht vollständig vor."):
            res = coauditoren.auswerten(aid, r2["neu"][0])
        self.assertEqual(gesehen["teil"][1], (2, "NDA wird bei Einstellung unterschrieben, Schulungsnachweise lagen nur teilweise vor."))
        self.assertEqual(coauditoren.texte(aid, "Stefan Herz")[ss["1.4"]], "NDA wird bei Einstellung unterschrieben, Schulungsnachweise lagen nur teilweise vor.")
        v = [x for x in coauditoren.vorschlaege(aid)["coauditoren"][0]["vorschlaege"] if x["status"] == "offen"][0]
        self.assertEqual((v["rohtext"], v["sachverhalt"], v["normbezug"]), ("Schulungsnachweise lagen nur teilweise vor.",
                         "Schulungsnachweise lagen nicht vollständig vor.", "ISO 27001 A.6.3"))
        self.assertEqual(res["ohne_notizen"], 2)   # 1.2/1.3-Datei wurde entfernt
    def test_59_vorjahresfeststellungen_nc_abschnitt3(self):
        import base64, io
        from PIL import Image
        from pypdf import PdfReader, PdfWriter
        from app import vorjahr

        def pdf(zeilen, kaestchen=()):
            w = PdfWriter()
            seite = w.add_blank_page(width=595, height=842)
            o = vorjahr._Ueberlagerung()
            for x, y, text in zeilen:
                o.text(x, y, text, 10)
            for x, y in kaestchen:
                o.ops.append(b"0 0 0 RG 0.5 w %.1f %.1f 8 8 re S" % (x, y))
            vorjahr._seite_anwenden(w, seite, o, None)
            b = io.BytesIO(); w.write(b)
            return b.getvalue()

        nc = pdf([(50, 800, "Abschnitt 1: Festgestellte Nichtkonformität"),
                  (50, 780, "Nichtkonformitätsbericht Nr.: 2 von 3 Einstufung der Nichtkonformität: NC B (\"minor\")"),
                  (50, 760, "Sachverhalt: Was wurde festgestellt?"),
                  (50, 745, "Lieferanten wurden nicht bewertet."),
                  (50, 730, "Bereich/Ort/Prozess: Einkauf"),
                  (50, 715, "Normative Anforderungen: Welche Anforderungen müssen in der Situation angewendet werden?"),
                  (50, 700, "Lieferantenbewertung jährlich"),
                  (50, 685, "Objektive Nachweise: Wie ist die Nichtkonformität festgestellt worden?"),
                  (50, 670, "Lieferantenliste ohne Bewertung"),
                  (50, 655, "Hinweise für den Kunden"),
                  (50, 400, "Abschnitt 3: Verifizierung der Umsetzung"),
                  (50, 380, "Art Verifizierung: Nachaudit vor Ort"), (330, 380, "Datum Verifizierung:"),
                  (50, 360, "Es gibt Konsens über das Ergebnis der Verifizierung:"), (360, 360, "ja"), (420, 360, "n.z."),
                  (66, 340, "Die wirksame Umsetzung der vereinbarten Maßnahmen ist abschließend verifiziert."),
                  (66, 325, "Die Behandlung der Nichtkonformität wird endgültig zurückgewiesen."),
                  (50, 300, "Kommentare/Hinweise/Bemerkungen/Auflagen zum Ergebnis der Verifizierung"),
                  (50, 250, "Datum:"), (200, 250, "Zuständiger Auditleiter:")],
                 kaestchen=[(347, 359), (407, 359), (52, 339), (52, 324)])
        bericht = pdf([(50, 800, "4. Feststellungen"),
                       (50, 780, "Nr. VP (Verbesserungspotenzial) Bereich / Prozess Norm: Forderung"),
                       (50, 765, "1 Die Lieferantenbewertung sollte jährlich erfolgen."),
                       (50, 750, "2 Rollen im Berechtigungskonzept klarer beschreiben."),
                       (50, 730, "Nr. PA (Positive Aspekte / Good Practice) Bereich / Prozess Norm: Forderung"),
                       (50, 715, "1 Gute Awareness-Kampagne."),
                       (50, 695, "Nr. Anm (Anmerkung) Bereich / Prozess Norm: Forderung"),
                       (50, 680, "1 Hinweis zur Dokumentenlenkung."),
                       (50, 660, "Anmerkungen zum nächsten Audit")])
        aid = new_confirmed()
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        r = vorjahr.ablegen(aid, [{"name": "Auditbericht 2025.pdf", "daten": base64.b64encode(bericht).decode()},
                                  {"name": "NC2.pdf", "daten": base64.b64encode(nc).decode()},
                                  {"name": "notiz.docx", "daten": ""}])
        self.assertEqual(r["abgelehnt"], ["notiz.docx"])
        self.assertTrue((folder / vorjahr.ORDNER / "NC2.pdf").is_file())          # NC im Auditordner
        self.assertEqual(len(list((folder / vorjahr.ORDNER).iterdir())), 1)      # Bericht nicht
        for i in r["neu"]:
            vorjahr.auswerten(aid, i)
        u = vorjahr.uebersicht(aid)
        typen = [(p["typ"], p["text"]) for p in u["punkte"]]
        self.assertIn(("VP", "Die Lieferantenbewertung sollte jährlich erfolgen."), typen)
        self.assertIn(("VP", "Rollen im Berechtigungskonzept klarer beschreiben."), typen)
        self.assertIn(("Anm", "Hinweis zur Dokumentenlenkung."), typen)
        self.assertFalse(any(t == "PA" for t, _ in typen))
        n = [p for p in u["punkte"] if p["typ"] == "NC"][0]
        self.assertEqual((n["nr"], n["nc"]["einstufung"], n["text"], n["bereich"]), ("2", "NC B", "Lieferanten wurden nicht bewertet.", "Einkauf"))
        self.assertEqual(n["nc"]["anforderungen"], "Lieferantenbewertung jährlich")
        self.assertEqual(n["abschnitt3"]["art"], vorjahr.ARTEN_VERIF[2])       # NC B: im folgenden Audit
        self.assertEqual(n["abschnitt3"]["auditleiter"], "Ben")
        # abhaken bleibt beim erneuten Auswerten erhalten
        v = [p for p in u["punkte"] if p["typ"] == "VP"][0]
        vorjahr.punkt_aendern(aid, v["_id"], {"besprochen": True})
        vorjahr.auswerten(aid, r["neu"][0])
        self.assertTrue([p for p in vorjahr.uebersicht(aid)["punkte"] if p["text"] == v["text"]][0]["besprochen"])
        # NC-Formular, das den Auditbericht erwähnt, bleibt NC; Bericht bleibt Bericht
        self.assertTrue(vorjahr.ist_nc_dokument("Formblatt Management einer Nichtkonformität\nAuditbericht vom 12.05.2025\n"
                                                "Abschnitt 1: Festgestellte Nichtkonformität", "NC2.pdf"))
        self.assertFalse(vorjahr.ist_nc_dokument(vorjahr._pdf_text(bericht), "Auditbericht 2025.pdf"))
        # Typ von Hand ändern: Bericht -> NC kopiert ins NC-Ordner, nichts wird gelöscht
        vorjahr.art_aendern(aid, r["neu"][0], "nc")
        self.assertTrue((folder / vorjahr.ORDNER / "Auditbericht 2025.pdf").is_file())
        self.assertFalse(any(p.get("quelle") == r["neu"][0] for p in vorjahr.uebersicht(aid)["punkte"]))
        vorjahr.art_aendern(aid, r["neu"][0], "bericht")
        self.assertTrue((folder / vorjahr.ORDNER / "Auditbericht 2025.pdf").is_file())
        vorjahr.auswerten(aid, r["neu"][0])
        self.assertTrue(any(p["typ"] == "VP" for p in vorjahr.uebersicht(aid)["punkte"]))
        # Unterschrift: Weiß wird transparent
        im = Image.new("RGB", (300, 80), "white")
        for x in range(20, 280):
            im.putpixel((x, 40), (0, 0, 0))
        b = io.BytesIO(); im.save(b, "PNG")
        self.assertTrue(vorjahr.unterschrift_speichern(base64.b64encode(b.getvalue()).decode())["vorhanden"])
        with Image.open(vorjahr._unterschrift_pfad()) as gespeichert:
            self.assertEqual((gespeichert.mode, gespeichert.size[1]), ("RGBA", 1))
        # Abschnitt 3 schreiben
        res = vorjahr.nc_uebernehmen(aid, n["_id"], {"datum_verif": "2026-12-10", "konsens": "n.z.", "ergebnis": "verifiziert",
                                                     "kommentar": "Bewertung aller Lieferanten liegt vor.", "schlussdatum": "2026-12-14"})
        self.assertEqual((res["weg"], res["unterschrift"]), ("Abschnitt 3", True))
        aus = folder / vorjahr.ORDNER / "NC2 – verifiziert.pdf"
        self.assertTrue(aus.is_file())
        self.assertFalse((folder / vorjahr.ORDNER / "NC2.pdf").exists())          # Original nicht doppelt im Ordner …
        gesichert = list((folder / audits.MANAGED_DIR / "entfernt").rglob("NC2.pdf"))
        self.assertEqual([g.read_bytes() for g in gesichert], [nc])                # … sondern unverändert gesichert
        text = PdfReader(str(aus)).pages[0].extract_text()
        self.assertNotIn("Ben", text)                                              # Unterschrift statt Name
        for x in ("Im folgenden regulären Audit (nur für NC B)", "10.12.2026", "Bewertung aller Lieferanten liegt vor.", "14.12.2026"):
            self.assertIn(x, text)
        import pdfplumber
        with pdfplumber.open(str(aus)) as p:
            kreuze = [w for w in p.pages[0].extract_words() if w["text"] == "X"]
            self.assertEqual(sorted(round(w["x0"]) for w in kreuze), [53, 408])           # n.z. und „verifiziert“
            self.assertEqual(len(p.pages[0].images), 1)                                  # Unterschrift
        # erneut schreiben: frühere Ausgabe wird gesichert
        res = vorjahr.nc_uebernehmen(aid, n["_id"], {"kommentar": "Text " * 200})
        self.assertTrue(res["sicherung"])
        self.assertEqual(res["weg"], "Abschnitt 3 + Nachtragsseite")
        self.assertEqual(len(PdfReader(str(aus)).pages), 2)
        # Formular nicht erkennbar -> Fehler, keine Ersatzseite
        with self.assertRaises(audits.Fehler) as cm:
            vorjahr.abschnitt3_schreiben(pdf([(50, 800, "Irgendein Dokument mit genug Text, damit keine Texterkennung nötig ist. " * 3)]),
                                         {"art": "Nachaudit vor Ort", "kommentar": "ok"}, None)
        self.assertIn("nicht gefunden", str(cm.exception))

    def test_60_lokale_ki_nacheinander_mit_vorrang(self):
        import json as _json, threading, time
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from app import fortschritt, ki
        stand = {"gleichzeitig": 0, "max": 0, "reihe": [], "bodies": []}
        sperre = threading.Lock()
        class Fake(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass
            def do_POST(self):
                body = _json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/show":
                    out = _json.dumps({"capabilities": ["completion", "thinking"]}).encode()
                    self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers()
                    self.wfile.write(out); return
                with sperre:
                    stand["gleichzeitig"] += 1; stand["max"] = max(stand["max"], stand["gleichzeitig"])
                    stand["bodies"].append(body); stand["reihe"].append(body["messages"][1]["content"])
                self.send_response(200); self.end_headers()
                self.wfile.write(b'{"message": {"thinking": "hm"}, "done": false}\n'); self.wfile.flush()
                time.sleep(0.4)
                self.wfile.write(b'{"message": {"content": "{\\"a\\": 1}"}, "done": true}\n')
                with sperre:
                    stand["gleichzeitig"] -= 1
        srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        c = config.load()
        try:
            config.save({"ki": {**(c.get("ki") or {}), "stand": 2, "zeitlimit": 5, "ollama_url": f"http://127.0.0.1:{srv.server_port}"}})
            job = {}
            def hoch(name):
                fortschritt.setzen(job); fortschritt.melden("Abschnitt 1 von 2 wird ausgewertet …")
                ki._ollama("s", name)
            def niedrig(name):
                with ki.nachrangig():
                    ki._ollama("s", name)
            t0 = threading.Thread(target=hoch, args=("erst",)); t0.start(); time.sleep(0.1)
            tn = threading.Thread(target=niedrig, args=("bild",)); tn.start(); time.sleep(0.1)
            th = threading.Thread(target=hoch, args=("transkript",)); th.start()
            time.sleep(0.2)
            self.assertIn("wartet auf die lokale KI", job.get("fortschritt", ""))
            for t in (t0, tn, th):
                t.join(10)
            self.assertEqual(stand["max"], 1)                           # nie zwei Anfragen gleichzeitig
            self.assertEqual(stand["reihe"], ["erst", "transkript", "bild"])  # Hintergrund-Bild wartet
            b = stand["bodies"][0]
            self.assertIs(b["think"], False)
            self.assertEqual(b["keep_alive"], "30m")
            self.assertEqual(b["options"]["num_ctx"], 32768)
            self.assertTrue(job["fortschritt"].startswith("Abschnitt 1 von 2 wird ausgewertet – "))
        finally:
            config.save({"ki": c.get("ki") or {}})
            srv.shutdown()

    def test_61_vorjahr_pdf_ohne_textebene_per_texterkennung(self):
        import base64
        from unittest import mock
        from pypdf import PdfWriter
        from app import eigennotizen, ocr, vorjahr
        import io as _io
        w = PdfWriter(); w.add_blank_page(width=595, height=842)
        b = _io.BytesIO(); w.write(b)
        leer = b.getvalue()
        def wort(t, x, y):
            return {"text": t, "x0": x, "x1": x + 6 * len(t), "top": y, "bottom": y + 9}
        zeilen = [("Management einer Nichtkonformitat", 60), ("Abschnitt 1: Festgestellte Nichtkonformitat", 100),
                  ("Nichtkonformitatsbericht Nr.: 2 von 2 Einstufung der Nichtkonformitat: NC B", 120),
                  ("Sachverhalt: Was wurde festgestellt?", 140), ("Lieferanten werden nicht bewertet.", 155),
                  ("Bereich/Ort/Prozess: Sicherheit in der Lieferkette", 170),
                  ("Normative Anforderungen: Welche Anforderungen müssen in der Situation angewendet werden?", 185),
                  ("Es gibt Konsens Uber das Ergebnis der Verifizierung:", 400)]
        woerter = []
        for satz, y in zeilen:
            x = 50
            for t in satz.split():
                woerter.append(wort(t, x, y)); x += 6 * len(t) + 4
        seiten = [{"breite": 595, "hoehe": 842, "woerter": woerter}]
        # Suche wie bei pdfplumber, Umlaute tolerant („Uber“ = „über“)
        import pdfplumber
        with pdfplumber.open(_io.BytesIO(leer)) as pdf:
            d = ocr.Dokument(pdf, seiten)
            self.assertTrue(vorjahr._suchen(d, "Konsens über das Ergebnis der Verifizierung"))
        aid = new_confirmed()
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        r = vorjahr.ablegen(aid, [{"name": "Scan 2.pdf", "daten": base64.b64encode(leer).decode()}])
        iid = r["neu"][0]
        self.assertEqual(eigennotizen._eintrag(aid, iid, "vj_datei")["art"], "bericht")   # Name verrät nichts
        with mock.patch.object(ocr, "erkennen", return_value=seiten):
            vorjahr.auswerten(aid, iid)
        dd = eigennotizen._eintrag(aid, iid, "vj_datei")
        self.assertEqual(dd["art"], "nc")                                                  # nach Texterkennung als NC erkannt
        self.assertTrue((folder / vorjahr.ORDNER / "Scan 2.pdf").is_file())
        n = [p for p in vorjahr.uebersicht(aid)["punkte"] if p["typ"] == "NC"][0]
        self.assertEqual((n["nr"], n["bereich"]), ("2", "Sicherheit in der Lieferkette"))
        with mock.patch.object(ocr, "erkennen", side_effect=ocr.OcrFehler("keine Texterkennung")):
            r2 = vorjahr.ablegen(aid, [{"name": "x.pdf", "daten": base64.b64encode(leer).decode()}])
            with self.assertRaises(audits.Fehler):
                vorjahr.auswerten(aid, r2["neu"][0])
        self.assertIn("keine Texterkennung", eigennotizen._eintrag(aid, r2["neu"][0], "vj_datei")["fehler"])

    def test_62_screenshot_nach_inhalt_mehreren_sessions_und_bild_in_vorschau(self):
        import base64, io
        from unittest import mock
        from PIL import Image
        from app import eigennotizen, ki, vorschau
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Zugriffssteuerung", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Lieferantenmanagement", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Risikomanagement", "dauer": 60, "auditor": "BH"}]}), 1, db.now(), db.now()))
        ss = eigennotizen.uebersicht(aid)["sessions"]
        buf = io.BytesIO(); Image.new("RGB", (40, 20), "red").save(buf, "PNG")
        png = base64.b64encode(buf.getvalue()).decode()
        gesehen = []
        def analyse(pfad, sitzungen, kontext=""):
            gesehen.append(sitzungen)
            return {"name": "Lieferantenliste mit Risikobewertung", "sessions": [ss[2]["nr"], ss[3]["nr"]]}
        with mock.patch.object(ki, "wahl", return_value="aus"):   # kein Hintergrundlauf
            r = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "x.png", "daten": png}], session=ss[1]["id"])
        iid = r["neu"][0]
        d = eigennotizen._eintrag(aid, iid, "eigendatei")
        self.assertNotEqual(d.get("session_quelle"), "hand")             # gerade gewählte Session ist nicht „von Hand“
        self.assertTrue(eigennotizen._benennbar(d))
        with mock.patch.object(ki, "screenshot_analyse", analyse):
            eigennotizen.screenshot_benennen(aid, iid, nur_wenn_leer=True)
        self.assertEqual([n for n, _ in gesehen[0]], [ss[1]["nr"], ss[2]["nr"], ss[3]["nr"]])
        d = eigennotizen._eintrag(aid, iid, "eigendatei")
        self.assertEqual((d["thema"], d["session"], d["sessionen"]), ("Lieferantenliste mit Risikobewertung", ss[2]["id"], [ss[2]["id"], ss[3]["id"]]))
        self.assertFalse(eigennotizen._benennbar(d))
        zeilen = planung.screenshot_zeilen(aid)
        self.assertEqual(set(zeilen), {ss[2]["id"], ss[3]["id"]})              # Bild in beiden Sessions
        # Notizen-Dokument: Bild eingebettet und in der Vorschau sichtbar
        audits.sync_all(aid)
        p = folder / "A00F213 - Notizen Sessions_BH.docx"
        self.assertEqual(vorschau.html(p).count('<img class="vs-bild"'), 2)
        # von Hand: weitere Session dazu / Haupt-Session ändern – KI ändert das danach nicht mehr
        eigennotizen.datei_aendern(aid, iid, {"sessionen": [ss[3]["id"], ss[1]["id"], "unsinn"]})
        d = eigennotizen._eintrag(aid, iid, "eigendatei")
        self.assertEqual((d["session"], d["sessionen"], d["session_quelle"]), (ss[3]["id"], [ss[3]["id"], ss[1]["id"]], "hand"))
        with mock.patch.object(ki, "screenshot_analyse", analyse):
            eigennotizen.screenshot_benennen(aid, iid)
        self.assertEqual(eigennotizen._eintrag(aid, iid, "eigendatei")["sessionen"], [ss[3]["id"], ss[1]["id"]])

    def test_63_standorte_aus_screenshot_und_zertifikatsangaben_je_karte(self):
        import base64, io
        from unittest import mock
        from PIL import Image
        from app import ki, ocr, screenshots
        aid = new_confirmed(("Standorte.docx",))
        audits.create_audit_folder(aid)
        p = docpath(aid, "Standorte.docx")
        audits.update_stammdaten(aid, {"Standard2": "ISO 14001"})
        std = ["ISO 9001", "ISO 14001"]
        # Screenshot der Kalkulation → Vorschlag (Texterkennung + KI, Tage → Stunden, Zeiten je Standard)
        b = io.BytesIO(); Image.new("RGB", (400, 120), "white").save(b, "PNG")
        ki_antwort = {"einheit": "Tage", "standorte": [
            {"name": "Zentrale GmbH", "strasse": "Hauptstr. 1", "plz": "12345", "ort": "Musterstadt", "land": "", "personen": "80",
             "dauer": "3", "zentrale": True, "zeiten": [{"standard": "STD1", "wert": "2"}, {"standard": "STD2", "wert": "1"}]},
            {"name": "Werk Nord", "strasse": "Nordweg 2", "plz": "20000", "ort": "Hamburg", "land": "Deutschland", "personen": "1.200",
             "dauer": "0,5", "zentrale": False, "zeiten": []},
            {"name": "", "strasse": "", "plz": "", "ort": "", "land": "", "personen": "", "dauer": "", "zentrale": False, "zeiten": []}]}
        gesehen = {}
        def frage(sys_, prompt_, zweck, schema, bilder=None):
            gesehen.update(zweck=zweck, prompt=prompt_, bilder=bilder)
            return ki_antwort
        ki_antwort["standorte"][0]["zeiten"] = [{"standard": std[0] or "", "wert": "2"}, {"standard": std[1] or "", "wert": "1"}]
        with mock.patch.object(ocr, "erkennen", return_value=[{"woerter": [], "text": "Standort Personen Tage\nZentrale GmbH Hauptstr. 1 12345 Musterstadt 80 3"}]), \
                mock.patch.object(ki, "frage", side_effect=frage), mock.patch.object(ki, "wahl", return_value="lokal"):
            r = screenshots.standorte_lesen(aid, base64.b64encode(b.getvalue()).decode())
        self.assertEqual(gesehen["zweck"], "standorte_auslesen")
        self.assertIn("Zentrale GmbH Hauptstr. 1", gesehen["prompt"])
        self.assertIsNone(gesehen["bilder"])   # Text erkannt -> kein Bild an die KI
        self.assertEqual(len(r["standorte"]), 2)
        z, n = r["standorte"]
        self.assertEqual((z["dauer"], z["dauer1"], z["dauer2"], z["personen"], z["zentrale"]), ("24", "16", "8", "80", True))
        self.assertEqual((n["dauer"], n["personen"], n["zentrale"]), ("4", "1200", False))
        # gespeichert wird erst nach „Übernehmen“ (Browser) – hier direkt, mit Angaben für die Zertifikatsbestellung
        self.assertFalse(audits.get_audit(aid)["stammdaten"].get("Standorte"))
        n.update(zertnr="44 100 2701", scope1="Entwicklung von Software", pdf1="Ja", a4_1="2", sprache3="Französisch")
        audits.update_stammdaten(aid, {"Standorte": [z, n]})
        audits.sync_all(aid)
        wd = wordsync.WordDoc(p)
        k1 = standorte.karten(wd)[0]
        self.assertEqual(standorte.karte_lesen(k1), ["Werk Nord", "Nordweg 2", "20000 Hamburg", "Deutschland"])
        x = dict(zip(standorte.KARTE_X, standorte.karte_x_lesen(k1)))
        self.assertEqual((x["zertnr"], x["sprache1"], x["pdf1"], x["a4_1"], x["scope1"], x["sprache2"], x["sprache3"]),
                         ("44 100 2701", "Deutsch", "Ja", "2", "Entwicklung von Software", "Englisch", "Französisch"))
        self.assertEqual(audits.list_pending(aid), [])
        # in Word nachgetragen (Feld in der App leer) -> bleibt stehen, kein Prüfpunkt
        from app.bericht import _set_cell
        KARTE = standorte.KARTE_X.index("a3_1")
        _set_cell(standorte._x_zellen(k1)[KARTE], "1")
        wd.save()
        audits.sync_all(aid)
        self.assertEqual(standorte.karte_x_lesen(standorte.karten(wordsync.WordDoc(p))[0])[KARTE], "1")
        self.assertEqual(audits.list_pending(aid), [])
        # Ohne erkannten Text geht das Bild an die KI; ohne KI-Wahl klare Meldung
        with mock.patch.object(ocr, "erkennen", side_effect=ocr.OcrFehler("nichts")), \
                mock.patch.object(ki, "frage", side_effect=frage), mock.patch.object(ki, "wahl", return_value="lokal"):
            screenshots.standorte_lesen(aid, base64.b64encode(b.getvalue()).decode())
        self.assertTrue(gesehen["bilder"])
        with mock.patch.object(ki, "wahl", return_value="aus"), self.assertRaises(audits.Fehler):
            screenshots.standorte_lesen(aid, base64.b64encode(b.getvalue()).decode())


    def test_64_standorte_sitz_vorn_reihenfolge_und_auditiert(self):
        aid = new_confirmed(("Standorte.docx",))
        audits.create_audit_folder(aid)
        # nur zusätzliche Standorte eingegeben -> Sitz der Organisation wird vorn ergänzt (Anschrift aus den Stammdaten)
        a = audits.update_stammdaten(aid, {"Standorte": [{"name": "Werk Nord", "ort": "Hamburg", "auditiert": True},
                                                         {"name": "Lager Süd", "ort": "München"}]})
        st = a["stammdaten"]["Standorte"]
        self.assertEqual([(x["name"], x["zentrale"], x["auditiert"]) for x in st],
                         [("Muster GmbH", True, False), ("Werk Nord", False, True), ("Lager Süd", False, False)])
        self.assertEqual(st[0]["strasse"], "Hauptstr. 1")
        # umsortiert (wie per Ziehen) -> Karteikarten folgen der Reihenfolge
        audits.update_stammdaten(aid, {"Standorte": [st[0], st[2], st[1]]})
        audits.sync_all(aid)
        ks = standorte.karten(wordsync.WordDoc(docpath(aid, "Standorte.docx")))
        self.assertEqual([standorte.karte_lesen(k)[0] for k in ks[:2]], ["Lager Süd", "Werk Nord"])
        self.assertEqual(audits.list_pending(aid), [])
        # Organisation geändert -> Sitz folgt; ein Eintrag mit der Anschrift des Sitzes wird zum Sitz
        a = audits.update_stammdaten(aid, {"Organisation": "Neu AG"})
        self.assertEqual(standorte.liste(a["stammdaten"])[0]["name"], "Neu AG")
        x = standorte.ordnen(standorte.bereinigen([{"name": "B", "ort": "Y"}, {"name": "HQ", "strasse": "Hauptstraße 1", "plz": "12345"}]),
                             {"Organisation": "Neu AG", "Strasse": "Hauptstr. 1", "PLZ": "12345"})
        self.assertEqual([(s["name"], s["zentrale"]) for s in x], [("Neu AG", True), ("B", False)])


    def test_67_standorttabelle_a00f200_sitz_leere_zeilen_datum(self):
        # Ben, 14.12.2026: Zeile 1 zeigte alten Freitext „Hamburg“, Zeile 2 war leer, Zeile 3 ohne Datum/Zeiten
        aid = new_confirmed(("Standorte.docx",))
        audits.create_audit_folder(aid)
        audits.update_stammdaten(aid, {"Standort": "Hamburg", "Beauftragt_Audit1": "23"})
        roh = [{"name": "Muster GmbH", "strasse": "Elbweg 5", "plz": "20457", "ort": "Hamburg", "personen": "37",
                "dauer1": "23", "zentrale": True},
               {"land": "Deutschland"},  # per „+“ angelegt, nie ausgefüllt
               {"name": "Partner Europe GmbH", "strasse": "Kai 2", "plz": "20457", "ort": "Hamburg", "personen": "16"}]
        a = audits.update_stammdaten(aid, {"Standorte": roh})
        sd = a["stammdaten"]
        st = standorte.liste(sd)
        # früher als Zentrale markierter Standort mit anderer Anschrift bleibt erhalten, der Sitz kommt aus den Stammdaten
        self.assertEqual([(x["ort"], x["zentrale"]) for x in st][:2], [("Musterstadt", True), ("Hamburg", False)])
        self.assertEqual(st[1]["strasse"], "Elbweg 5")
        doc = standorte.fuer_dokumente(sd)
        self.assertEqual(len(doc), 3)  # leere Zeile erzeugt keine Zeile im Dokument
        self.assertEqual(sd["Vorgabe_nStandorte"], "3")
        sitz = standorte.anzeige(doc[0])
        self.assertEqual(sd["Standort"], sitz)
        self.assertEqual(audits.doc_values(a)[0]["Standort"], sitz)
        fw = standorte.feldwerte(sd, config.load())
        self.assertEqual(fw["Standort_2"], "Muster GmbH, Elbweg 5, 20457 Hamburg")
        self.assertEqual(fw["Standort_3"], "Partner Europe GmbH, Kai 2, 20457 Hamburg")
        self.assertEqual(fw["TextDate1_3"], sd["Von"])
        self.assertEqual(fw["TextDate2_3"], sd["Bis"])
        self.assertEqual(fw["StandortPersonen_3"], "16")
        self.assertEqual(fw["StandortDauer1_3"], "0,00")  # keine Zeit verteilt -> 0 statt leer
        # alter Freitext im Feld „Standort“ wird beim Speichern durch den Sitz ersetzt
        a = audits.update_stammdaten(aid, {"Standort": "Hamburg"})
        self.assertEqual(a["stammdaten"]["Standort"], sitz)
        audits.sync_all(aid)
        wd = wordsync.WordDoc(docpath(aid, "Standorte.docx"))
        names = list(wd.formfields)
        self.assertIn("Standort_3", names)
        self.assertNotIn("Standort_4", names)
        vals = {k: v["wert"] for k, v in wordsync.read_values(wd, {}, {n: n for n in names}).items()}
        self.assertEqual(vals["Standort_2"], "Muster GmbH, Elbweg 5, 20457 Hamburg")
        self.assertEqual(vals["TextDate1_3"], sd["Von"])
        # Zeile in Word geleert (bzw. neu eingefügt) und Liste geändert: leere Felder werden gefüllt, kein Prüfpunkt
        wordsync.write_values(wd, {}, {"Standort_2": "", "StandortPersonen_2": "", "TextDate1_2": ""})
        wd.save()
        st = standorte.liste(audits.get_audit(aid)["stammdaten"])
        st[1]["personen"] = "40"
        audits.update_stammdaten(aid, {"Standorte": st})
        audits.sync_all(aid)
        self.assertEqual([x["field"] for x in audits.list_pending(aid) if "_2" in x["field"]], [])
        wd = wordsync.WordDoc(docpath(aid, "Standorte.docx"))
        vals = {k: v["wert"] for k, v in wordsync.read_values(wd, {}, {n: n for n in wd.formfields}).items()}
        self.assertEqual((vals["Standort_2"], vals["StandortPersonen_2"]), ("Muster GmbH, Elbweg 5, 20457 Hamburg", "40"))


    def test_68_adobe_sign_versand_status_ablage(self):
        import json as _j, os, stat
        from unittest import mock
        from app import adobe_sign, pdfexport, unterschriften as us
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F211 - Notes 1a.docx"))
        audits.create_audit_folder(aid)
        folder = Path(audits.get_audit(aid)["folder"])
        anfragen, zustand = [], {"status": "OUT_FOR_SIGNATURE"}
        signiert = b"%PDF-1.7 SIGNIERT /ByteRange [0 1 2 3]"

        def http(methode, url, schluessel, daten=None, typ="", roh=False):
            anfragen.append((methode, url, daten, typ))
            if schluessel != "geheim-123":
                raise adobe_sign.Fehler("abgelehnt", 401)
            if url == adobe_sign.START_URL:
                return {"apiAccessPoint": "https://api.eu1.adobesign.com/", "webAccessPoint": "https://secure.eu1.adobesign.com/"}
            pfad = url.split("/api/rest/v6", 1)[1]
            if pfad == "/users/me":
                return {"email": "pruefer@example.org", "firstName": "Test", "lastName": "Prüfer"}
            if pfad == "/transientDocuments":
                return {"transientDocumentId": "T1"}
            if pfad == "/agreements" and methode == "POST":
                return {"id": "AG1"}
            if pfad == "/agreements/AG1":
                return {"status": zustand["status"]}
            if pfad == "/agreements/AG1/members":
                st = "COMPLETED" if zustand["status"] == "SIGNED" else "WAITING_FOR_MY_SIGNATURE"
                return {"participantSets": [{"status": st, "order": 1, "memberInfos": [{"id": "P1", "email": "kunde@example.org"}]}]}
            if pfad == "/agreements/AG1/reminders":
                return {"id": "R1"}
            if pfad == "/agreements/AG1/combinedDocument":
                return signiert
            if pfad == "/agreements/AG1/auditTrail":
                return b"%PDF-1.4 Protokoll"
            if pfad == "/agreements/AG1/state":
                return {}
            raise AssertionError(pfad)

        def konv(src, name, fmt, ext):
            tmp = Path(tempfile.mkdtemp()) / name
            tmp.write_bytes(b"%PDF-1.4 neu")
            return tmp, "Test"
        with mock.patch.object(adobe_sign, "_http", http), mock.patch.object(pdfexport, "_konvertieren", konv):
            self.assertFalse(adobe_sign.info()["verbunden"])
            with self.assertRaises(audits.Fehler):
                adobe_sign.verbinden("falsch")
            self.assertFalse(adobe_sign.info()["verbunden"])      # ungültiger Schlüssel wird nicht gespeichert
            i = adobe_sign.verbinden("geheim-123")
            self.assertEqual((i["verbunden"], i["konto"]), (True, "pruefer@example.org"))
            self.assertNotIn("geheim-123", _j.dumps(i) + _j.dumps(us.adobe_info(aid)))
            kd = config.data_dir() / "adobe_sign_key"
            self.assertEqual(stat.S_IMODE(os.stat(kd).st_mode), 0o600)
            docs = {Path(d["datei"]).name: d for d in us.status(aid)["dokumente"]}
            stamm = docs["A00F200 - Stammdatenblatt.docx"]["datei"]
            with self.assertRaises(audits.Fehler):
                us.senden(aid, [stamm], [{"name": "X", "email": "kein-mail"}])
            r = us.senden(aid, [stamm], [{"name": "Kunde", "email": "kunde@example.org"}, {"name": "", "email": ""}], "Bitte unterschreiben")
            self.assertEqual(len(r["gesendet"]), 1)
            self.assertEqual(len(r["erzeugt"]), 1)               # fehlende PDF wurde vorher erzeugt
            body = _j.loads([a for a in anfragen if a[1].endswith("/agreements") and a[0] == "POST"][0][2])
            self.assertEqual(body["participantSetsInfo"], [{"memberInfos": [{"email": "kunde@example.org"}], "order": 1, "role": "SIGNER"}])
            self.assertEqual((body["state"], body["message"]), ("IN_PROCESS", "Bitte unterschreiben"))
            up = [a for a in anfragen if a[1].endswith("/transientDocuments")][0]
            self.assertIn(b'name="File"', up[2])
            self.assertTrue(up[1].startswith("https://api.eu1.adobesign.com/api/rest/v6"))
            # erneut senden: läuft bereits -> übersprungen
            self.assertEqual(len(us.senden(aid, [stamm], [{"email": "kunde@example.org"}])["uebersprungen"]), 1)
            # Erinnern an die Wartenden
            self.assertEqual(us.erinnern(aid, stamm), {"erinnert": 1})
            # Status: noch offen -> nichts geladen
            self.assertEqual(us.aktualisieren(aid)["geladen"], [])
            pdf = folder / us.ORDNER / "A00F200 - Stammdatenblatt.pdf"
            vorher = pdf.read_bytes()
            # unterschrieben -> signierte PDF ersetzt die gesendete (vorher gesichert), Prüfprotokoll abgelegt
            zustand["status"] = "SIGNED"
            self.assertEqual(us.offene_audits(), [aid])
            r = us.aktualisieren(aid)
            self.assertEqual([x["pdf"] for x in r["geladen"]], ["A00F200 - Stammdatenblatt.pdf"])
            self.assertEqual(pdf.read_bytes(), signiert)
            sich = list((folder / audits.MANAGED_DIR / "sicherungen").rglob("*Stammdatenblatt*.pdf"))
            self.assertTrue(any(x.read_bytes() == vorher for x in sich))
            self.assertTrue((folder / us.ORDNER / us.PROTOKOLL_ORDNER / "A00F200 - Stammdatenblatt - Prüfprotokoll.pdf").is_file())
            z = {Path(d["datei"]).name: d for d in us.status(aid)["dokumente"]}["A00F200 - Stammdatenblatt.docx"]
            self.assertEqual((z["status_text"], z["signatur"], z["adobe"]["unterschrieben"]), ("Unterschrieben (Adobe Sign)", True, True))
            self.assertEqual(us.offene_audits(), [])
            self.assertEqual(us.aktualisieren(aid)["aktualisiert"], 0)  # abgeschlossen: keine weiteren Abfragen
            with self.assertRaises(audits.Fehler):
                us.abbrechen(aid, stamm)
            # Empfänger aus den Stammdaten
            e = us.empfaenger({"Auditbeauftragter": "Frau A", "EMail": "a@example.org", "Auditleiter": "Herr L", "EMailAuditleiter": "l@example.org"})
            self.assertEqual([x["email"] for x in e], ["a@example.org", "l@example.org"])
            adobe_sign.trennen()
            self.assertFalse(adobe_sign.info()["verbunden"])


    def test_70_screenshots_email_format_96ppi(self):
        import base64, io, zipfile
        from unittest import mock
        from PIL import Image
        from app import bild96, eigennotizen, ki, screenshots
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Zugriffssteuerung", "dauer": 60, "auditor": "BH"}]}), 1, db.now(), db.now()))
        ss = eigennotizen.uebersicht(aid)["sessions"]

        def png(w, h, dpi):
            b = io.BytesIO(); Image.new("RGB", (w, h), "red").save(b, "PNG", dpi=(dpi, dpi)); return b.getvalue()

        def masse(daten):
            with Image.open(io.BytesIO(daten)) as im:
                return im.size, round(im.info["dpi"][0])
        # Umrechnung: Retina (144 ppi) → 96 ppi, gleiche Darstellungsgröße; 96 ppi bleibt unverändert
        self.assertEqual(masse(bild96.umrechnen(png(1200, 600, 144), ".png")), ((800, 400), 96))
        self.assertIsNone(bild96.umrechnen(png(800, 400, 96), ".png"))
        self.assertIsNone(bild96.umrechnen(b"keinbild", ".heic"))
        # neue Ablage wird im E-Mail-Format gespeichert
        with mock.patch.object(ki, "wahl", return_value="aus"):
            r = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "x.png", "daten": base64.b64encode(png(1200, 600, 144)).decode()}],
                                             session=ss[1]["id"])
        d = eigennotizen._eintrag(aid, r["neu"][0], "eigendatei")
        self.assertEqual(masse((eigennotizen.ordner(aid) / d["datei"]).read_bytes()), ((800, 400), 96))
        # Einfügen in Word: 8 cm bei 96 ppi = 302 px
        audits.sync_all(aid)
        doc = folder / "A00F213 - Notizen Sessions_BH.docx"
        with zipfile.ZipFile(doc) as z:
            media = [n for n in z.namelist() if n.startswith("word/media/")]
            self.assertEqual(masse(z.read(media[-1]))[0][0], 302)
        # Bestand: alte Screenshots (Ablage, Kopie im Auditordner, Bild im Word-Dokument) werden umgerechnet, Originale gesichert
        alt = png(1600, 800, 144)
        p = eigennotizen.ordner(aid) / d["datei"]
        p.write_bytes(alt)
        kopie = folder / d["auditkopie"]
        kopie.write_bytes(alt)
        with zipfile.ZipFile(doc) as z:
            teile = {n: z.read(n) for n in z.namelist()}
        teile[media[-1]] = alt
        with zipfile.ZipFile(doc, "w") as z:
            for n, b in teile.items():
                z.writestr(n, b)
        e = bild96.bestand_audit(aid)
        self.assertEqual((e["screenshots"], e["kopien"], e["dokumente"], e["fehler"]), (1, 1, 1, []))
        self.assertEqual(masse(p.read_bytes()), ((1067, 533), 96))
        self.assertEqual((eigennotizen.ordner(aid) / "original" / p.name).read_bytes(), alt)
        self.assertEqual(masse(kopie.read_bytes()), ((1067, 533), 96))
        with zipfile.ZipFile(doc) as z:
            self.assertEqual(masse(z.read(media[-1])), ((302, 151), 96))
        gesichert = list((folder / audits.MANAGED_DIR / "sicherungen").rglob("*"))
        self.assertTrue(any(x.name == doc.name for x in gesichert))
        self.assertTrue(any(x.name == kopie.name and x.read_bytes() == alt for x in gesichert))
        # zweiter Lauf ändert nichts mehr
        self.assertEqual(bild96.bestand_audit(aid), {"screenshots": 0, "kopien": 0, "dokumente": 0, "fehler": []})
        audits.sync_all(aid)   # das umgerechnete Dokument löst keine Prüfpunkte aus
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM pending WHERE audit_id=? AND resolved_at IS NULL", (aid,)).fetchone()[0], 0)

    def test_71_transferaudit_und_auditabrechnung(self):
        import base64, io, zipfile
        from unittest import mock
        from app import abrechnung, ki, pdfexport, transfer
        # Vorlage: nicht im Vorlagenordner → in der App ablegen (wird geprüft, nie verändert)
        tmp = TMP / "a00f500-syn.docx"
        fixtures.transfercheckliste(tmp)
        roh = tmp.read_bytes()
        with self.assertRaises(audits.Fehler):
            transfer.vorlage_ablegen({"name": "irgendwas.docx", "daten": base64.b64encode(roh).decode()})
        transfer.vorlage_ablegen({"name": "A00F500 (1).docx", "daten": base64.b64encode(roh).decode()})
        self.assertTrue(transfer.vorlage_pfad())
        a = transfer.anlegen()
        aid = a["id"]
        self.assertNotIn(aid, [x["id"] for x in audits.list_audits()])            # eigene Kategorie
        self.assertEqual([x["id"] for x in transfer.liste()], [aid])
        # Beauftragung (hier als Text) → Stammdaten → Vorbelegung der Checkliste
        beauf = "Name der Organisation: Wechsel AG\nAuftragsnummer: 4711\nAnsprechpartner: Frau Muster\n"
        r = transfer.beauftragung(aid, {"name": "Beauftragung.txt", "daten": base64.b64encode(beauf.encode()).decode()})
        self.assertEqual((r["werte"]["firma"], r["werte"]["auftragsnummer"], r["werte"]["auditbeauftragter"]), ("Wechsel AG", "4711", "Frau Muster"))
        ordner = Path(r["audit"]["folder"])
        self.assertTrue((ordner / transfer.UNTERORDNER / "Beauftragung.txt").is_file())
        # Unterlagen → Zuordnung zu den Pflichtdokumenten
        r = transfer.dateien_ablegen(aid, [{"name": n, "daten": base64.b64encode(b"x").decode()} for n in
                                           ("Zertifikat ISO 9001 alt.pdf", "Auditbericht RZ 2024.pdf", "NC-Bericht 2025.pdf", "A00F030 Kalkulation.xlsx")])
        dash = {x["kategorie"]: x for x in r["dashboard"]}
        self.assertTrue(all(dash[k]["ok"] for k in ("zertifikat", "auditbericht", "nc", "kalkulation", "beauftragung")))
        self.assertFalse(dash["a00f500"]["ok"])
        self.assertTrue(dash["abrechnung"]["entfaellt"])                          # ohne Besuch beim Kunden
        r = transfer.werte_speichern(aid, {"akkr": "ja", "rz": True, "rz_bericht": "RZ-Bericht", "rz_datum": "2024-03-01",
                                            "berichte": "ja", "empfohlen": "nein", "vo": True, "begruendung": "Ein Zertifizierer"})
        self.assertFalse({x["kategorie"]: x for x in r["dashboard"]}["abrechnung"]["entfaellt"])
        # PDF erzeugen (Umwandlung simuliert)
        def konv(src, name, fmt, ext):
            p = TMP / name
            p.write_bytes(b"%PDF-1.4 test")
            return p, "Test"
        with mock.patch.object(pdfexport, "_konvertieren", konv):
            e = transfer.erzeugen(aid)
        self.assertEqual((e["ok"], e["nicht_gefunden"]), (True, []))
        docx = ordner / e["docx"]
        self.assertTrue((ordner / e["pdf"]).is_file())
        with zipfile.ZipFile(docx) as z:
            xml = z.read("word/document.xml").decode()
        for t in ("Wechsel AG", "4711", "Ein Zertifizierer", "Bericht: RZ-Bericht", "01.03.2024"):
            self.assertIn(t, xml)
        self.assertEqual(xml.count('w14:val="1"'), 5)   # akkr ja, rz, berichte ja, empfohlen nein, vor Ort
        self.assertEqual(tmp.read_bytes(), roh)
        self.assertTrue({x["kategorie"]: x for x in e["dashboard"]}["a00f500"]["ok"])
        # in Word geändert → Rückfrage, danach mit Sicherung ersetzt
        with open(docx, "ab") as fh:
            fh.write(b"\0")
        with mock.patch.object(pdfexport, "_konvertieren", konv):
            self.assertTrue(transfer.erzeugen(aid).get("geaendert"))
            self.assertTrue(transfer.erzeugen(aid, "ersetzen")["ok"])
        self.assertTrue(any(p.name == docx.name for p in (ordner / audits.MANAGED_DIR / "sicherungen").rglob("*")))
        # Auditabrechnung: Belege auslesen, Summen je Kategorie
        d = abrechnung.auslesen_text("Hotel Seeblick\nRechnung 12.02.2027\nÜbernachtung 2 Nächte\nNetto 186,92 EUR\nMwSt 7 % 13,08\nGesamt 200,00 EUR")
        self.assertEqual((d["kategorie"], d["datum"], d["netto"], d["mwst"], d["brutto"]), ("Hotel", "2027-02-12", 186.92, 13.08, 200.0))
        d = abrechnung.auslesen_text("Taxi Müller\n14.02.2027\nFahrpreis 23,54\nMwSt 7%\nGesamtbetrag 23,54 EUR")
        self.assertEqual((d["kategorie"], d["netto"]), ("Taxi", 22.0))
        texte = {"hotel.pdf": "Hotel Seeblick\nNetto 100,00\nGesamt 107,00", "taxi.pdf": "TAXI\nSumme 21,40 EUR\nMwSt 7%",
                 "beleg.pdf": "Kassenbon unleserlich"}
        with mock.patch.object(abrechnung, "text_von", lambda p: texte[p.name]), \
                mock.patch.object(ki, "wahl", return_value="aus"):
            u = abrechnung.ablegen(aid, [{"name": n, "daten": base64.b64encode(b"%PDF").decode()} for n in texte])
        self.assertEqual({x["kategorie"]: x["netto"] for x in u["dashboard"]}, {"Hotel": 100.0, "Taxi": 20.0, "Sonstiges": 0.0})
        self.assertEqual((u["gesamt_netto"], u["ohne_betrag"]), (120.0, 1))
        offen = next(b for b in u["belege"] if b["name"] == "beleg.pdf")
        u = abrechnung.aendern(aid, offen["id"], {"netto": "12,50", "kategorie": "Parken"})
        self.assertEqual((u["gesamt_netto"], u["ohne_betrag"]), (132.5, 0))
        self.assertTrue({x["kategorie"]: x for x in transfer.dashboard(aid)}["abrechnung"]["ok"])
        u = abrechnung.entfernen(aid, offen["id"])
        self.assertEqual(u["gesamt_netto"], 120.0)
        self.assertTrue(list((ordner / audits.MANAGED_DIR / "entfernt").rglob("beleg.pdf")))

    def test_72_auditabrechnung_reisen_coauditoren_excel(self):
        import base64, io
        from unittest import mock
        import openpyxl
        from app import abrechnung, ki
        vals = {**VALS, "Auditleiter": "Anna Leit", "Auditor1": "Bernd Zwei", "Beauftragt_Audit1": "24", "Beauftragt_VN1": "4"}
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        config.save({"ich": "Anna Leit"})
        self.addCleanup(config.save, {"ich": ""})
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "A", "dauer": 240, "auditor": "AL"}, {"prozess": "B", "dauer": 120, "auditor": "BZ"}]}), 1, db.now(), db.now()))
        # synthetische Vorlage im Aufbau der Auditabrechnung (A00F208)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = abrechnung.BLATT
        ws["B10"], ws["J6"], ws["E29"] = "Auditteamleiter/-in", "=B10", "=SUM(J7:O10)"
        wb.create_sheet(abrechnung.BLATT_KM)
        buf = io.BytesIO(); wb.save(buf)
        abrechnung.vorlage_ablegen({"name": "Auditabrechnung.xlsx", "daten": base64.b64encode(buf.getvalue()).decode()})
        # Reise: KI-Vorschlag (simuliert) mit Aufschlag, dann gespeichert
        with mock.patch.object(ki, "wahl", return_value="lokal"), mock.patch.object(ki, "status", return_value={"bereit": True}), \
                mock.patch.object(ki, "frage", return_value={"km": 120, "fahrzeit_min": 80, "verkehr": "Berufsverkehr A1", "aufschlag_prozent": 20, "begruendung": "A1"}):
            v = abrechnung.reise_berechnen("Bremen", "Hamburg", dienst="ki")
        self.assertEqual((v["km"], v["reisezeit_h"], v["strecke_km"]), (120.0, 2.0, 120.0))   # 80 min + 20 % = 96 min → auf halbe Stunden aufgerundet 2,0 h
        # ohne gewählten Routendienst: erst fragen (nichts geht ohne Bens Wahl an einen Dienst)
        self.assertTrue(abrechnung.reise_berechnen("Bremen", "Hamburg").get("waehlen"))
        # Routendienst liefert Strecke/Zeit, die KI nur die Aufschläge; Ergebnis inkl. Aufschlag
        from app import route
        abrechnung.routendienst_setzen("osm")
        gesehen = {}
        def frage(system, prompt, zweck="", schema=None, bilder=None):
            gesehen["prompt"], gesehen["schema"] = prompt, schema
            return {"verkehr": "Elbtunnel", "aufschlag_prozent": 25, "aufschlag_km_prozent": 10, "begruendung": "A1"}
        with mock.patch.object(route, "osm", return_value={"km": 284.3, "fahrzeit_min": 170, "dienst": "osm",
                                                           "start_gefunden": "Leopoldshöhe", "ziel_gefunden": "Hamburg"}), \
                mock.patch.object(ki, "wahl", return_value="lokal"), mock.patch.object(ki, "status", return_value={"bereit": True}), \
                mock.patch.object(ki, "frage", frage):
            w = abrechnung.reise_berechnen("Leopoldshöhe, Am Anger 12a", "Novotel Hamburg Hbf")
        self.assertIn("284.3 km", gesehen["prompt"])
        self.assertIs(gesehen["schema"], abrechnung.SCHEMA_VERKEHR)
        self.assertEqual((w["km"], w["fahrzeit_min"], w["strecke_km"], w["reisezeit_h"], w["quelle"]),
                         (284.3, 170, 313.0, 4.0, "OpenStreetMap"))                 # 312,73 km → 313; 212,5 min → 4,0 h (aufgerundet)
        x = abrechnung.reise_speichern(aid, {**w, "datum": "2027-02-11"})
        self.assertEqual((x["reise_km"], x["reise_h"]), (626.0, 8.0))               # hin/rück, jeweils inkl. Aufschlag
        self.assertEqual(sorted(r.get("richtung") for r in x["reisen"] if "Novotel" in r["ziel"] + r["start"]), ["hin", "rueck"])
        for r in x["reisen"]:   # Ben (16.12.2026): Hin- und Rückweg stehen als zwei Fahrten da
            if "Novotel" in r["ziel"] + r["start"]:
                abrechnung.entfernen(aid, r["id"], "reise")
        config.save({"routendienst": ""})
        abrechnung.reise_speichern(aid, {**v, "datum": "2027-02-10"})
        u = abrechnung.reise_speichern(aid, {"datum": "2027-02-10", "start": "Kiel", "ziel": "Hamburg", "km": "95", "reisezeit_h": "1,25",
                                             "auditor": "Bernd Zwei", "hin_rueck": False})
        self.assertEqual((u["reise_km"], u["reise_h"]), (335.0, 5.5))   # 1,25 h → 1,5 h
        # Belege: eigene → Anna; Co-Belege per Name oder Nachfrage
        texte = {"Hotel.pdf": "Hotel Alster\n10.02.2027\n2 Nächte\nNetto 200,00\nGesamt 214,00",
                 "Taxi Zwei.pdf": "Taxi\n10.02.2027\nSumme 21,40 EUR\nMwSt 7%", "Parken.pdf": "Parkhaus\nNetto 10,00 Brutto 11,90"}
        b64 = base64.b64encode(b"%PDF").decode()
        with mock.patch.object(abrechnung, "text_von", lambda p: texte[p.name]), mock.patch.object(ki, "wahl", return_value="aus"):
            abrechnung.ablegen(aid, [{"name": "Hotel.pdf", "daten": b64}])
            u = abrechnung.ablegen(aid, [{"name": n, "daten": b64} for n in ("Taxi Zwei.pdf", "Parken.pdf")], co=True)
        self.assertEqual([x["name"] for x in u["offen_zuordnen"]], ["Parken.pdf"])
        self.assertEqual(({x["kategorie"]: x["anzahl"] for x in u["dashboard"]}, u["naechte"]), ({"Hotel": 1, "Taxi": 1, "Parken": 1}, 2))
        ablage = folder / "Abrechnung"
        self.assertTrue((ablage / "Anna Leit" / "Hotel.pdf").is_file() and (ablage / "Bernd Zwei" / "Taxi Zwei.pdf").is_file())
        u = abrechnung.aendern(aid, u["offen_zuordnen"][0]["id"], {"auditor": "Bernd Zwei"})
        self.assertTrue((ablage / "Bernd Zwei" / "Parken.pdf").is_file())
        self.assertEqual((u["je_auditor"]["Bernd Zwei"]["sonstige"], u["je_auditor"]["Anna Leit"]["uebernachtung"]), (30.0, 200.0))
        self.assertIn("Anna Leit 18,7 h; Bernd Zwei 9,3 h (gesamt 28,0 h)", u["bemerkung"])
        # Abrechnung eines Co-Auditors (Excel im selben Format): seine Kosten gelten, Belege bleiben abgelegt
        co = openpyxl.Workbook(); w = co.active; w.title = abrechnung.BLATT
        w["C10"], w["C11"], w["K17"], w["K18"], w["K21"], w["K25"] = "Anna Leit", "Bernd Zwei", 90, 85, 40, 12.5
        cb = io.BytesIO(); co.save(cb)
        u = abrechnung.co_abrechnung_ablegen(aid, [{"name": "Abrechnung BZ.xlsx", "daten": base64.b64encode(cb.getvalue()).decode()}])
        self.assertEqual(u["coabrechnungen"][0]["auditor"], "Bernd Zwei")
        bz = u["je_auditor"]["Bernd Zwei"]
        self.assertEqual((bz["uebernachtung"], bz["naechte"], bz["ticket"], bz["sonstige"], bz["strecke"]), (175.0, 2, 40.0, 12.5, 95.0))
        # Excel ausfüllen
        r = abrechnung.excel_erzeugen(aid)
        x = openpyxl.load_workbook(r["datei"])[abrechnung.BLATT]
        self.assertEqual((x["C10"].value, x["C11"].value, x["J7"].value, x["K7"].value, x["J11"].value, x["J17"].value, x["K18"].value, x["K25"].value),
                         ("Anna Leit", "Bernd Zwei", 120, 95, 2, 200, 175, 12.5))   # Hinweg; Rückweg eigene Zeile
        self.assertEqual((x["J8"].value, x["J12"].value), (120, 2))
        self.assertIn("Aufteilung der Auditzeit", x["I29"].value)
        self.assertEqual(x["E29"].value, "=SUM(J7:O10)")                              # Formeln bleiben
        km = openpyxl.load_workbook(r["datei"])[abrechnung.BLATT_KM]
        self.assertEqual((km["D4"].value, km["F4"].value), ("Bremen", 120))
        self.assertEqual(sorted(str(km[f"D{i}"].value) for i in range(4, 8) if km[f"D{i}"].value), sorted(["Bremen", "Kiel", "Hamburg"]))
        abrechnung.excel_erzeugen(aid)                                                  # zweites Mal: alte Fassung gesichert
        self.assertTrue(list((ablage / ".sicherungen").rglob("Auditabrechnung*.xlsx")))

    def test_69_moegliche_feststellungen_zusammenfuehren_eigener_prompt(self):
        from unittest import mock
        from app import eigennotizen, ki
        aid = new_confirmed()
        ids = [eigennotizen._neu(aid, "vorschlag", {"sachverhalt": t, "einstufung": e, "normbezug": n, "session": "", "status": st})
               for t, e, n, st in [("Lieferantenbewertung fehlt.", "Hinweis", "ISO 27001 A.5.19", "offen"),
                                   ("Lieferanten werden nicht bewertet.", "NC B (minor)", "ISO 27001 A.5.22", "offen"),
                                   ("Gute Schulungsplanung.", "Positive Feststellung", "", "offen"),
                                   ("Bereits übernommen.", "Hinweis", "", "validiert")]]
        gesehen = {}

        def frage(sys_, p, zweck, schema, bilder=None):
            gesehen["zweck"], gesehen["p"] = zweck, p
            return {"feststellungen": [{"ids": [ids[0], ids[1], ids[3]], "sachverhalt": "Lieferanten werden nicht bewertet (A.5.19/A.5.22).",
                                        "einstufung": "NC B (minor)", "normbezug": "ISO 27001 A.5.19; A.5.22", "session": ""},
                                       {"ids": [ids[2]], "sachverhalt": "Gute Schulungsplanung.", "einstufung": "Positive Feststellung"}]}
        alt = dict(config.load().get("ki_prompts") or {})
        config.save({"ki_prompts": {**alt, "vorschlaege_konsolidieren": "MEIN PROMPT ZUM ZUSAMMENFÜHREN"}})
        self.addCleanup(config.save, {"ki_prompts": alt})
        with mock.patch.object(ki, "frage", side_effect=frage), \
                mock.patch.object(ki, "status", return_value={"bereit": True, "anbieter": "ollama"}):
            k = server.post_eigene_konsolidieren(None, {"nur_feststellungen": True}, {}, aid)
        self.assertEqual(gesehen["zweck"], "vorschlaege_konsolidieren")
        self.assertIn("MEIN PROMPT ZUM ZUSAMMENFÜHREN", gesehen["p"])
        self.assertNotIn("Bereits übernommen", gesehen["p"])           # validierte gehen nicht an die KI
        self.assertEqual(k["sessions"], [])
        self.assertEqual(len(k["feststellungen"]), 1)                  # unveränderte Einzel-Feststellung entfällt
        self.assertEqual(k["feststellungen"][0]["ids"], [ids[0], ids[1]])  # validierte ID ignoriert
        eigennotizen.konsolidierung_uebernehmen(aid, {"feststellungen": k["feststellungen"]})
        offen = [x for x in eigennotizen.uebersicht(aid)["vorschlaege"] if x["status"] == "offen"]
        self.assertEqual(sorted(x["sachverhalt"] for x in offen), ["Gute Schulungsplanung.", "Lieferanten werden nicht bewertet (A.5.19/A.5.22)."])
        u = eigennotizen.uebersicht(aid)
        self.assertEqual(len([x for x in u["vorschlaege"] if x["status"] == "offen"]), 2)   # Zahl „offen“ angepasst
        self.assertEqual(sorted(z["_id"] for z in u["zusammengefuehrt"]), [ids[0], ids[1]])
        self.assertIn("vorschlaege_konsolidieren", ki.EINSATZFAELLE_FEST)


    def test_65_feststellungen_validieren_und_zusammenfuehren(self):
        from unittest import mock
        from app import fs_validieren, ki, report
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",))
        ids = []
        for nr, e, t, k in [("1", "Verbesserungspotenzial (VP)", "Die Lieferantenbewertung wird nicht jährlich durchgeführt.", "ISO 9001 8.4"),
                            ("2", "Hinweis", "Lieferantenbewertung wird nicht jährlich durchgeführt", "ISO 9001 8.4.1"),
                            ("3", "Positive Feststellung", "Sehr gute Schulungsplanung.", "ISO 9001 7.2")]:
            ids.append(server.post_item(None, {"art": "feststellung", "daten": {"nr": nr, "einstufung": e, "sachverhalt": t, "kriterium": k,
                                                                                 "nachweis": f"Nachweis {nr}"}}, {}, aid)["id"])
        def frage(sys_, p, zweck, schema, bilder=None):
            if zweck == "feststellungen_abgleich":
                return {"gruppen": [{"nrn": ["1", "2"], "sachverhalt": "Zusammengeführt.", "einstufung": "Verbesserungspotenzial (VP)"}]}
            if "Schulungsplanung" in p:
                return {"passt": False, "grund": "zu knapp", "text": "Die Schulungsplanung war vollständig und nachvollziehbar."}
            return {"passt": True, "grund": "", "text": ""}
        with mock.patch.object(ki, "frage", side_effect=frage), mock.patch.object(ki, "wahl", return_value="lokal"):
            r = fs_validieren.pruefen(aid)
        self.assertEqual(r["geprueft"], 3)
        self.assertEqual([x["nr"] for x in r["neu_formuliert"]], ["3"])
        f3 = [x for x in report.items(aid, "feststellung") if x["nr"] == "3"][0]
        self.assertEqual(f3["sachverhalt"], "Die Schulungsplanung war vollständig und nachvollziehbar.")
        self.assertEqual((f3["sachverhalt_vorher"], f3["kriterium"]), ("Sehr gute Schulungsplanung.", "ISO 9001 7.2"))  # Normbezug bleibt
        self.assertEqual(len(r["gruppen"]), 1)
        g = r["gruppen"][0]
        self.assertEqual((sorted(g["ids"]), g["behalten"]), (sorted(ids[:2]), ids[0]))   # VP ist schwerer als Hinweis
        self.assertEqual(g["daten"]["kriterium"], "ISO 9001 8.4; ISO 9001 8.4.1")
        self.assertEqual(g["daten"]["nachweis"], "Nachweis 1\nNachweis 2")
        # ohne KI: lokaler Textvergleich findet die Dublette auch
        with mock.patch.object(ki, "wahl", return_value="aus"):
            r2 = fs_validieren.pruefen(aid)
        self.assertEqual(len(r2["gruppen"]), 1)
        self.assertEqual(r2["neu_formuliert"], [])
        server.post_fs_zusammenfuehren(None, {"ids": g["ids"], "behalten": g["behalten"], "daten": g["daten"]}, {}, aid)
        fs = report.items(aid, "feststellung")
        self.assertEqual(sorted(x["_id"] for x in fs), sorted([ids[0], ids[2]]))
        f1 = [x for x in fs if x["_id"] == ids[0]][0]
        self.assertEqual((f1["sachverhalt"], f1["zusammengefuehrt_aus"]), ("Zusammengeführt.", [ids[1]]))
        with self.assertRaises(audits.Fehler):
            server.post_fs_zusammenfuehren(None, {"ids": [ids[0]], "behalten": ids[0], "daten": {}}, {}, aid)


    def test_66_digitale_unterschriften_und_workflow_uebernahme(self):
        import hashlib, os, time as _t
        from unittest import mock
        from app import pdfexport, unterschriften as us, zusammenfassung as zf
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F211 - Notes 1a.docx", "A00F251 - Freigabeprotokoll.docx"))
        audits.create_audit_folder(aid)
        folder = Path(audits.get_audit(aid)["folder"])
        aufrufe = []

        def konv(src, name, fmt, ext):
            aufrufe.append(Path(src).name)
            tmp = Path(tempfile.mkdtemp()) / name
            tmp.write_bytes(b"%PDF-1.4 neu " + Path(src).name.encode())
            return tmp, "Test"
        st = us.status(aid)
        docs = {Path(d["datei"]).name: d for d in st["dokumente"]}
        self.assertNotIn("A00F251 - Freigabeprotokoll.docx", docs)          # gleiche Auswahl wie die Workflow-Doku
        stamm, notes = "A00F200 - Stammdatenblatt.docx", "A00F211 - Notes 1a.docx"
        self.assertEqual({d["status"] for d in st["dokumente"]}, {"grau"})
        self.assertFalse(st["ordner_vorhanden"])
        # Auswahl bleibt gespeichert
        us.auswahl_setzen(aid, [docs[stamm]["datei"]])
        self.assertEqual(us.status(aid)["uebersicht"]["ausgewaehlt"], 1)
        # erzeugen: Ordner entsteht, je Dokument eine eigene PDF mit gleichem Namen
        with mock.patch.object(pdfexport, "_konvertieren", konv):
            r = us.erzeugen(aid, [docs[stamm]["datei"], docs[notes]["datei"]])
        ordner = folder / us.ORDNER
        self.assertEqual(sorted(x.name for x in ordner.iterdir()), ["A00F200 - Stammdatenblatt.pdf", "A00F211 - Notes 1a.pdf"])
        self.assertEqual(len(r["erzeugt"]), 2)
        # extern unterschrieben (Datei ersetzt, mit Signaturfeld) -> nie ungefragt überschrieben
        signiert = b"%PDF-1.7 SIGNIERT /Type /Sig /ByteRange [0 10 20 30] " + os.urandom(64)
        (ordner / "A00F200 - Stammdatenblatt.pdf").write_bytes(signiert)
        with mock.patch.object(pdfexport, "_konvertieren", konv):
            r = us.erzeugen(aid, [docs[stamm]["datei"]])
        self.assertEqual((len(r["beibehalten"]), (ordner / "A00F200 - Stammdatenblatt.pdf").read_bytes()), (1, signiert))
        self.assertEqual(us.pruefen(aid, [docs[stamm]["datei"]])["vorhanden"][0]["signatur"], True)
        z = {Path(d["datei"]).name: d for d in us.status(aid)["dokumente"]}
        self.assertEqual((z[stamm]["status"], z[stamm]["signatur"]), ("gruen", True))
        self.assertEqual(z[notes]["signatur"], False)
        # Original danach geändert -> orange
        t_alt = (ordner / "A00F211 - Notes 1a.pdf").stat().st_mtime
        os.utime(folder / docs[notes]["datei"], (t_alt + 100, t_alt + 100))
        self.assertEqual({Path(d["datei"]).name: d for d in us.status(aid)["dokumente"]}[notes]["status"], "orange")
        # ausdrücklich ersetzen: alte Fassung gesichert
        with mock.patch.object(pdfexport, "_konvertieren", konv):
            r = us.erzeugen(aid, [docs[notes]["datei"]], ersetzen=[docs[notes]["datei"]])
        self.assertEqual(len(r["ersetzt"]), 1)
        self.assertTrue(any(p.name == "A00F211 - Notes 1a.pdf" for p in (folder / audits.MANAGED_DIR / "sicherungen").rglob("*.pdf")))
        # Workflow-Doku: vorhandene PDF byte-identisch übernehmen (SHA-256), fehlende wie bisher erzeugen
        (ordner / "A00F211 - Notes 1a.pdf").rename(ordner / "A00F211 - Notes 1a - signed.pdf")   # außerhalb der App umbenannt
        t_pdf = (ordner / "A00F211 - Notes 1a - signed.pdf").stat().st_mtime
        os.utime(folder / docs[notes]["datei"], (t_pdf + 100, t_pdf + 100))    # Original danach geändert (Fall C)
        plan = zf.workflow_plan(aid)
        self.assertEqual(plan["uebernahme"], 2)

        def warten(j):
            for _ in range(200):
                s_ = zf.workflow_status(aid, j)
                if s_["fertig"]:
                    return s_
                _t.sleep(0.05)
            self.fail("Workflow nicht fertig")
        aufrufe.clear()
        with mock.patch.object(pdfexport, "_konvertieren", konv):
            s_ = warten(zf.workflow_starten(aid)["job"])
        wf = folder / plan["ordner"]
        h = lambda p_: hashlib.sha256(p_.read_bytes()).hexdigest()
        self.assertEqual(h(wf / "A00F200 - Stammdatenblatt.pdf"), h(ordner / "A00F200 - Stammdatenblatt.pdf"))
        self.assertEqual(h(wf / "A00F211 - Notes 1a.pdf"), h(ordner / "A00F211 - Notes 1a - signed.pdf"))
        self.assertEqual((wf / "A00F200 - Stammdatenblatt.pdf").read_bytes(), signiert)
        self.assertEqual(s_["uebernommen"], 2)
        self.assertEqual(s_["neu"], len(plan["dokumente"]) - 2)
        self.assertNotIn(stamm, aufrufe)
        self.assertNotIn(notes, aufrufe)
        self.assertEqual(len(s_["warnungen"]), 1)            # Notes: Original neuer als die PDF
        self.assertEqual((ordner / "A00F200 - Stammdatenblatt.pdf").read_bytes(), signiert)   # Quelle unverändert
        self.assertFalse([x for x in wf.iterdir() if x.name.startswith(".")])                 # keine Reste
        # Kopie schlägt fehl -> Fehler, und KEINE neu erzeugte PDF an ihrer Stelle
        aufrufe.clear()
        with mock.patch.object(pdfexport, "_konvertieren", konv), \
                mock.patch.object(us, "uebernehmen", side_effect=OSError("kein Zugriff")):
            s_ = warten(zf.workflow_starten(aid, "ueberschreiben")["job"])
        self.assertEqual(len(s_["fehler"]), 2)
        self.assertIn("KEINE neue PDF", s_["fehler"][0]["fehler"])
        self.assertNotIn(stamm, aufrufe)
        self.assertEqual((wf / "A00F200 - Stammdatenblatt.pdf").read_bytes(), signiert)
        # Pfade nur aus der Liste
        r = us.erzeugen(aid, ["../ausserhalb.docx"])
        self.assertEqual(len(r["fehler"]), 1)
        self.assertFalse((folder.parent / "ausserhalb.pdf").exists())

    def test_73_transfer_vorschau_ki_begruendung_und_loeschen(self):
        import base64
        from unittest import mock
        from app import ki, transfer
        tmp = TMP / "a00f500-syn73.docx"
        fixtures.transfercheckliste(tmp)
        transfer.vorlage_ablegen({"name": "A00F500.docx", "daten": base64.b64encode(tmp.read_bytes()).decode()})
        aid = transfer.anlegen()["id"]
        transfer.werte_speichern(aid, {"firma": "Vorschau AG", "akkr": "ja", "rz": True, "begruendung": "alt"})
        # Vorschau: jede Textstelle wird zum Eingabefeld, Kästchen tragen ihren Schlüssel
        v = transfer.vorschau(aid)
        h = v["html"]
        for k in ("firma", "auftragsnummer", "begruendung", "rz_bericht", "rz_datum", "qm_dok", "name_auditor", "nicht_akzeptiert_grund"):
            self.assertIn(f'data-trf="{k}"', h)
        for k in ("TR:akkr=ja", "TR:akkr=nein", "TR:rz", "TR:berichte=ja", "TR:vo", "TR:erteilung2=nein"):
            self.assertIn(f'data-n="{k}"', h)
        self.assertNotIn("⟦", h)
        self.assertEqual(v["werte"]["firma"], "Vorschau AG")
        # KI-Feld Begründung: Eingabe → neutraler Text, Eingabe bleibt gespeichert
        gesehen = {}
        def frage(system, prompt, zweck="", schema=None, bilder=None):
            gesehen["zweck"], gesehen["prompt"] = zweck, prompt
            return {"text": "Die Organisation beantragt den Transfer aus organisatorischen Gründen."}
        with mock.patch.object(ki, "frage", frage):
            r = transfer.begruendung_formulieren(aid, "will wechseln, alter zertifizierer zu teuer")
        self.assertEqual(gesehen["zweck"], "transfer_begruendung")
        self.assertIn("zu teuer", gesehen["prompt"])
        self.assertIn("Vorschau AG", gesehen["prompt"])
        self.assertEqual(r["werte"]["begruendung"], "Die Organisation beantragt den Transfer aus organisatorischen Gründen.")
        self.assertEqual(transfer.uebersicht(aid)["begruendung_eingabe"], "will wechseln, alter zertifizierer zu teuer")
        self.assertIn("transfer_begruendung", ki.EINSATZFAELLE_FEST)
        with self.assertRaises(audits.Fehler):
            transfer.begruendung_formulieren(aid, "  ")
        # Löschen: Transferaudit samt eigenem Ordner (wiederherstellbar im Papierkorb des Datenordners)
        ordner = transfer.ordner(aid)
        (ordner / "Notiz.txt").write_text("x", encoding="utf-8")
        r = audits.loeschen(aid)
        self.assertFalse(ordner.exists())
        self.assertTrue(Path(r["ordner"]).is_dir() and (Path(r["ordner"]) / "Notiz.txt").is_file())
        self.assertTrue((Path(r["ordner"]) / audits.MANAGED_DIR / "audit.json").is_file())
        self.assertNotIn(aid, [x["id"] for x in transfer.liste()])
        with self.assertRaises(audits.Fehler):
            audits.get_audit(aid)
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM items WHERE audit_id=?", (aid,)).fetchone()[0], 0)
        # Angelegtes Audit: Word-Datei offen → abgelehnt; danach gelöscht
        aid2 = new_confirmed()
        f2 = Path(audits.create_audit_folder(aid2)["ordner"])
        sperre = f2 / "~$0F200 - Stammdatenblatt.docx"
        sperre.write_bytes(b"x")
        with self.assertRaises(audits.Fehler):
            audits.loeschen(aid2)
        self.assertTrue(f2.exists())
        sperre.unlink()
        self.assertTrue(audits.loeschen(aid2)["ordner"])
        self.assertFalse(f2.exists())
        self.assertNotIn(aid2, [x["id"] for x in audits.list_audits()])
        # Fremder Ordner (Kennung passt nicht) bleibt unberührt
        aid3 = new_confirmed()
        f3 = Path(audits.create_audit_folder(aid3)["ordner"])
        (f3 / audits.MANAGED_DIR / "audit-id").write_text("anderes", encoding="utf-8")
        r = audits.loeschen(aid3)
        self.assertEqual((r["ordner"], r["behalten"]), ("", str(f3)))
        self.assertTrue(f3.is_dir())
        # Entwurf ohne Ordner
        aid4 = audits.create_draft()["id"]
        self.assertEqual(audits.loeschen(aid4)["ordner"], "")

    def test_74_hotelbeleg_fruehstueck_und_remote_anteil(self):
        import base64
        from unittest import mock
        from app import abrechnung, bericht, ki
        # Leerzeichen sind kein Tausendertrenner („Mastercard 1 131,00“ ist nicht 1131,00)
        self.assertEqual([m.group(1) for m in __import__("re").finditer(abrechnung._ZAHL, "Mastercard 1 131,00")], ["131,00"])
        text = ("Hotel Testhaus\nRechnung 13.12.2026\n12.12.26 7% Übernachtung 1 102,00\n13.12.26 19% Frühstück 1 8,70\n"
                "13.12.26 7% Breakfast Buffet 1 20,30\nMastercard 1 131,00\nGesamt 131,00\n"
                "MwSt 7% 114,30 8,00 122,30\nMwSt 19% 7,31 1,39 8,70\n")
        d = abrechnung.auslesen_text(text, "hotel.pdf")
        h = abrechnung.hotel_lokal(text, d)
        self.assertEqual((h["original_netto"], h["original_brutto"]), (121.61, 131.0))
        self.assertEqual((h["abzug_brutto"], h["abzug_netto"]), (29.0, 26.28))
        self.assertEqual((h["netto"], h["mwst"], h["brutto"], h["status"], h["pruefen"]), (95.33, 6.67, 102.0, "Frühstück herausgerechnet", False))
        # Pauschale mit Frühstück ohne eigene Position → manuelle Prüfung, Anteil von Hand
        paket = "Hotel Testhaus\n12.12.26 7% Übernachtung inkl. Frühstück 1 120,00\nGesamt 120,00\nMwSt 7% 112,15 7,85 120,00\n"
        h2 = abrechnung.hotel_lokal(paket, abrechnung.auslesen_text(paket))
        self.assertTrue(h2["pruefen"])
        self.assertEqual(h2["abzug_brutto"], 0)
        aid = new_confirmed()
        texte = {"hotel.pdf": text, "paket.pdf": paket}
        with mock.patch.object(abrechnung, "text_von", lambda p: texte[p.name]), mock.patch.object(ki, "wahl", return_value="aus"):
            u = abrechnung.ablegen(aid, [{"name": n, "daten": base64.b64encode(b"%PDF").decode()} for n in texte])
        b = {x["name"]: x for x in u["belege"]}
        self.assertEqual((b["hotel.pdf"]["netto"], b["hotel.pdf"]["brutto"]), (95.33, 102.0))
        self.assertTrue(b["paket.pdf"]["pruefen"])
        u = abrechnung.aendern(aid, b["paket.pdf"]["id"], {"fruehstueck_brutto": "15,00", "fruehstueck_satz": "19"})
        p = next(x for x in u["belege"] if x["name"] == "paket.pdf")
        self.assertEqual((p["brutto"], p["netto"], p["status"], p["pruefen"]), (105.0, 99.54, "Frühstück von Hand geprüft", False))
        self.assertEqual(p["original_brutto"], 120.0)
        # Alter Standard-Prompt gilt als nicht angepasst → Bens Prompt ist Voreinstellung
        from app import config as cfgmod
        alt = cfgmod.VERALTETE_PROMPTS["belege_auslesen"][0]
        self.assertNotEqual(cfgmod.load()["ki_prompts"]["belege_auslesen"].strip(), alt)
        # Remote-Anteil aus der Auditplanung → Auditbericht; > 0 % hakt die Eignungspunkte an
        vals = {**VALS, "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid2 = new_confirmed(vals=vals)
        sd = audits.get_audit(aid2)["stammdaten"]
        self.assertEqual(bericht.remote_werte(aid2, sd), {})
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid2, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Eröffnung", "dauer": 30, "auditor": "BH, SH"},
                            {"prozess": "Risiko", "dauer": 90, "auditor": "BH"},
                            {"prozess": "Pause", "dauer": 30},
                            {"prozess": "Physische Sicherheit", "dauer": 60, "auditor": "SH", "remote": True}]}), 1, db.now(), db.now()))
        w = bericht.remote_werte(aid2, sd)
        self.assertEqual(w["RemotePercentage"], "29")       # 60 von 210 Auditorminuten
        self.assertTrue(all(w[k] for k in bericht.REMOTE_PUNKTE))
        vals_, fdefs = bericht.extra_felder(aid2, sd, "A00F207 - Auditbericht.docx")
        self.assertEqual((vals_["RemotePercentage"], vals_["RemotePoint07"]), ("29", True))
        # Routenplaner: HTTPS mit eigenen Stammzertifikaten (python.org-Python hat keine), Apple ohne Übersetzen
        from app import route
        import io, ssl
        gesehen = {}
        def urlopen(req, timeout=0, context=None):
            gesehen["ctx"] = context
            return io.BytesIO(b'[]')
        with mock.patch("urllib.request.urlopen", urlopen):
            self.assertEqual(route._json("https://example.invalid/x"), [])
        self.assertIsInstance(gesehen["ctx"], ssl.SSLContext)
        compile(route.PY_MAPKIT, "mapkit", "exec")
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout='{"km": 284.3, "fahrzeit_min": 170.2}', stderr="")):
            self.assertEqual(route._apple_pyobjc("a", "b")["km"], 284.3)

    def test_75_abrechnung_vorlage_im_auditordner_und_ohne_reisekosten(self):
        import base64, io
        import openpyxl
        from app import abrechnung
        vals = {**VALS, "Auditleiter": "Anna Leit", "Auditor1": "Bernd Zwei"}
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",), vals)
        wb = openpyxl.Workbook()
        wb.active.title = abrechnung.BLATT
        wb.create_sheet(abrechnung.BLATT_KM)
        buf = io.BytesIO(); wb.save(buf)
        datei = {"name": "meine Vorlage.xlsx", "daten": base64.b64encode(buf.getvalue()).decode()}
        with self.assertRaises(audits.Fehler):                       # ohne Auditordner: nicht ablegen
            abrechnung.vorlage_ablegen_audit(aid, datei)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        u = abrechnung.vorlage_ablegen_audit(aid, datei)
        self.assertEqual(Path(u["vorlage"]), folder / "A00F208 - Auditabrechnung.xlsx")
        # erneut mit anderem Inhalt: alte Fassung gesichert, nicht still überschrieben
        wb.active["A1"] = "neu"; buf2 = io.BytesIO(); wb.save(buf2)
        abrechnung.vorlage_ablegen_audit(aid, {**datei, "daten": base64.b64encode(buf2.getvalue()).decode()})
        self.assertTrue(list((folder / audits.MANAGED_DIR / "sicherungen").rglob("A00F208 - Auditabrechnung*")))
        # Reise für Bernd, dann „keine Reisekosten“ mit Kommentar
        abrechnung.reise_speichern(aid, {"datum": "2027-02-10", "start": "Kiel", "ziel": "Hamburg", "strecke_km": "95", "reisezeit_h": "1",
                                         "auditor": "Bernd Zwei", "hin_rueck": False})
        self.assertEqual(abrechnung.uebersicht(aid)["je_auditor"]["Bernd Zwei"]["strecke"], 95.0)
        u = abrechnung.ohne_kosten_setzen(aid, "Bernd Zwei", True, "rechnet direkt ab")
        self.assertEqual(u["je_auditor"]["Bernd Zwei"]["strecke"], 0.0)
        kz = u["kuerzel"]["Bernd Zwei"]
        self.assertEqual(u["ohne_kosten_bemerkung"], f"{kz}: rechnet direkt ab")
        w = abrechnung.excel_werte(aid)
        self.assertIn(f"{kz}: rechnet direkt ab", w["werte"]["I29"])
        self.assertFalse([x for x in w["km"] if x[1] == "Kiel"])
        self.assertFalse(any(k.startswith("K") and k[1:].isdigit() and int(k[1:]) < 29 for k in w["werte"] if w["werte"][k]))
        u = abrechnung.ohne_kosten_setzen(aid, "Bernd Zwei", False)
        self.assertEqual((u["je_auditor"]["Bernd Zwei"]["strecke"], u["ohne_kosten_bemerkung"]), (95.0, ""))

    def test_76_zusammenfassung_aus_textbausteinen(self):
        from unittest import mock
        from app import eigennotizen, ki, zf_wachsen, zusammenfassung as zf
        bs = [{"id": "a", "gruppe": "Allgemeine Begründungen", "ueberschrift": "Überschreitung 8h", "bedingung": "ueber8h", "text": "Lange Tage."},
              {"id": "b", "gruppe": "Bewertung", "ueberschrift": "Allgemeine Bemerkungen", "bedingung": "immer", "text": "Das Audit verlief planmäßig.",
               "zusatz_bedingung": "remote", "zusatz": "Teile remote."},
              {"id": "c", "gruppe": "Bewertung", "ueberschrift": "Klimawandel", "bedingung": "immer", "text": "Klima wurde betrachtet."},
              {"id": "d", "gruppe": "Normen", "ueberschrift": "4.1", "bedingung": "isms", "text": "Kontext dokumentiert."}]
        config.save({"zf_bausteine": bs})
        self.addCleanup(lambda: config.save({"zf_bausteine": config.load_defaults()["zf_bausteine"]}))
        self.assertTrue(len(config.load_defaults()["zf_bausteine"]) >= 30)    # Bens Vorgabetexte als Voreinstellung
        fixtures.bericht_mit_freitext(TMP / "vorlagen" / "A00F208 - Bericht Freitext.docx")
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F208 - Bericht Freitext.docx"), {**VALS, "Standard1": "ISO 27001"})
        audits.create_audit_folder(aid)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "08:00", "zeilen": [
                            {"prozess": "Kontext", "dauer": 300}, {"prozess": "Pause", "dauer": 60}, {"prozess": "Risiko", "dauer": 120}]}), 1, db.now(), db.now()))
        b = zf_wachsen.bedingungen(aid)
        self.assertEqual((b["ueber8h"], b["isms"], b["remote"], b["itsikat"]), (False, True, False, False))   # 7 h ohne Pause
        eigennotizen.notiz_speichern(aid, eigennotizen.ALLGEMEIN, {"notiz": "Kontextanalyse im Tool XY, jährlich überprüft."})
        # alter Text (vor den Textbausteinen) im Dokument und als gesicherter Entwurf: wird ersetzt, nicht wiederhergestellt
        st0 = [x for x in zf.stellen(aid) if x["art"] == "audit"][0]
        zf.speichern(aid, st0["dok"], st0["nr"], "Alter freier Text ohne Bausteine.", st0["stand"])
        zf.entwurf_speichern(aid, st0["dok"], st0["nr"], "Noch älterer Entwurf.", "ki")
        self.assertNotIn("entwurf", [x for x in zf.stellen(aid) if x["art"] == "audit"][0])
        gesehen = []
        def frage(system, prompt, zweck="", schema=None, bilder=None):
            gesehen.append(prompt)
            return {"abschnitte": [{"nr": 3, "text": "4.1 Kontext der Organisation\nKontext im Tool XY dokumentiert und jährlich überprüft."},
                                   {"nr": 1, "text": "Klima wurde betrachtet, Klima Risiken bewertet."}]}   # verrutscht → verworfen
        with mock.patch.object(ki, "frage", frage), mock.patch.object(ki, "wahl", return_value="lokal"), \
                mock.patch.object(ki, "status", return_value={"bereit": True}):
            erg = zf_wachsen.aktualisieren(aid)
        self.assertEqual(erg, [{"stelle": "Zusammenfassung", "geschrieben": True}])
        self.assertNotIn("Alter freier Text", gesehen[0])                   # alter Text wird nicht als „bisheriger Text“ weitergereicht
        self.assertIn("VORGABETEXT: Kontext dokumentiert.", gesehen[0])
        self.assertNotIn("Lange Tage", gesehen[0])                          # Bedingung nicht erfüllt
        self.assertNotIn("Teile remote", gesehen[0])                        # Zusatz nur bei Remote
        self.assertIn("Kontextanalyse im Tool XY", gesehen[0])
        st = [x for x in zf.stellen(aid) if x["art"] == "audit"][0]
        self.assertEqual(st["text"].split("\n\n") if "\n\n" in st["text"] else [z for z in st["text"].split("\n") if z],
                         ["Das Audit verlief planmäßig.", "Klima wurde betrachtet, Klima Risiken bewertet.",
                          "Kontext im Tool XY dokumentiert und jährlich überprüft."])
        # verworfener/fehlender Absatz einzeln nachgefragt; 4.1 hat Material, kam fast wörtlich → einmal mit Nachdruck
        self.assertEqual(len(gesehen), 4)
        self.assertIn("MATERIAL ZU BAUSTEIN 1 (", gesehen[3])
        self.assertIn("Kontextanalyse im Tool XY", gesehen[3])
        self.assertIn("darf nicht nur der Vorgabetext sein", gesehen[3])
        self.assertNotIn("entwurf", st)                                     # Entwurf = neuer Dokumentstand
        d = [x for x in zf_wachsen.dashboard(aid) if x["titel"] == "Zusammenfassung"][0]
        self.assertEqual([p["status"] for p in d["punkte"]], ["entfaellt", "vorgabe", "ok", "ok"])
        # entfallenden Baustein einbeziehen, anderen auf n.A.
        zf_wachsen.na_setzen(aid, st["dok"], st["nr"], 1, False, erzwingen=True)
        zf_wachsen.na_setzen(aid, st["dok"], st["nr"], 3, True)
        d = [x for x in zf_wachsen.dashboard(aid) if x["titel"] == "Zusammenfassung"][0]
        self.assertEqual([p["status"] for p in d["punkte"]][0::2], ["fehlt", "na"])
        with mock.patch.object(ki, "wahl", return_value="aus"):              # ohne KI: Vorgabetexte
            r = zf_wachsen.schreiben_lassen(aid, st)
        self.assertEqual(r["text"].split("\n\n"), ["Lange Tage.", "Das Audit verlief planmäßig.", "Kontext dokumentiert."])
        self.assertFalse(zf_wachsen.passt_zu("Klima wurde betrachtet und bewertet.", bs_p := {"vorgabe": "Das Audit verlief planmäßig."},
                                             [bs_p, {"vorgabe": "Klima wurde betrachtet."}]))

    def test_77_karteikarten_in_der_dokumentansicht_ausfuellbar(self):
        from app import dokfelder, vorschau
        aid = new_confirmed(("Standorte.docx",))
        audits.create_audit_folder(aid)
        p = docpath(aid, "Standorte.docx")
        audits.update_stammdaten(aid, {"Standorte": [{"name": "Werk Nord", "strasse": "Nordweg 2", "plz": "224768", "ort": "Rendsburg"}]})
        audits.sync_all(aid)
        did = db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND rel_path LIKE '%Standorte%'", (aid,)).fetchone()["id"]
        v = {f["name"]: f for f in dokfelder.ansicht(aid, did)["felder"] if f.get("karte")}
        self.assertEqual(v["Karte1_plzort"]["wert"], "224768 Rendsburg")
        self.assertFalse(v["Karte1_zertnr"]["nur_lesen"])
        self.assertTrue(v["Karte2_zertnr"]["nur_lesen"])          # leere Karte: erst Anschrift
        self.assertFalse(v["Karte2_name"]["nur_lesen"])
        self.assertIn('data-n="Karte1_scope1"', vorschau.html(p))
        dokfelder.speichern(aid, did, {"Karte1_plzort": "24768 Rendsburg", "Karte1_zertnr": "44 100 1", "Karte1_scope1": "Betrieb von Windparks",
                                       "Karte1_pdf1": "Ja", "Karte2_name": "Lager Süd"})
        st = standorte.liste(audits.get_audit(aid)["stammdaten"])
        nord = next(x for x in st if x["name"] == "Werk Nord")
        self.assertEqual((nord["plz"], nord["ort"], nord["zertnr"], nord["scope1"], nord["pdf1"]),
                         ("24768", "Rendsburg", "44 100 1", "Betrieb von Windparks", "Ja"))
        self.assertTrue(any(x["name"] == "Lager Süd" for x in st))
        k = standorte.karten(wordsync.WordDoc(p))
        self.assertEqual(standorte.karte_lesen(k[0])[2], "24768 Rendsburg")
        x = dict(zip(standorte.KARTE_X, standorte.karte_x_lesen(k[0])))
        self.assertEqual((x["zertnr"], x["scope1"], x["pdf1"]), ("44 100 1", "Betrieb von Windparks", "Ja"))
        self.assertEqual(standorte.karte_lesen(k[1])[0], "Lager Süd")
        with self.assertRaises(audits.Fehler):
            dokfelder.speichern(aid, did, {"Karte4_zertnr": "1"})

    def test_78_zusammenfassung_sofort_mit_standardtexten_und_fortschritt(self):
        import time
        from unittest import mock
        from app import fortschritt, ki, zf_wachsen, zusammenfassung as zf
        bs = [{"id": "x", "gruppe": "G", "ueberschrift": "Ü", "bedingung": "immer", "text": "Standardtext eins."},
              {"id": "y", "gruppe": "G", "ueberschrift": "", "bedingung": "immer", "text": "Standardtext zwei."}]
        config.save({"zf_bausteine": bs})
        self.addCleanup(lambda: config.save({"zf_bausteine": config.load_defaults()["zf_bausteine"]}))
        fixtures.bericht_mit_freitext(TMP / "vorlagen" / "A00F208 - Bericht Freitext.docx")
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F208 - Bericht Freitext.docx"))
        audits.create_audit_folder(aid)
        self.assertTrue(zf_wachsen._noetig(aid))
        jobs = []
        def starter(titel, audit_id, ziel, schluessel):
            j = {"titel": titel, "status": "laeuft", "t0": time.time() - 10}
            jobs.append(j)
            return j
        with mock.patch.object(fortschritt, "starter", starter), mock.patch.object(ki, "wahl", return_value="aus"):
            fortschritt.als_job("Test", aid, "", "", lambda: (fortschritt.melden("halb", 1, 2), zf_wachsen.aktualisieren(aid)))
        self.assertEqual(jobs[0]["status"], "fertig")
        self.assertEqual(jobs[0]["anteil"], 0.5)
        self.assertTrue(8 <= jobs[0]["rest_s"] <= 12)
        st = [x for x in zf.stellen(aid) if x["art"] == "audit"][0]
        self.assertEqual(st["text"].split("\n\n") if "\n\n" in st["text"] else [z for z in st["text"].split("\n") if z],
                         ["Standardtext eins.", "Standardtext zwei."])   # ohne Notizen: Standardtexte, keine Überschriften
        with mock.patch.object(ki, "wahl", return_value="aus"):
            self.assertFalse(zf_wachsen._noetig(aid))

    def test_79_abrechnung_vorlage_dauerhaft_und_im_dokument(self):
        import base64, io
        import openpyxl
        from openpyxl.styles import Protection
        from app import abrechnung, dokfelder
        vals = {**VALS, "Auditleiter": "Anna Leit"}
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx",), vals)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = abrechnung.BLATT
        ws["B6"] = "Unternehmen"
        ws["F2"] = ""
        ws["F2"].protection = Protection(locked=False)
        ws["E29"] = "=SUM(J7:N10)"
        wb.create_sheet(abrechnung.BLATT_KM)
        buf = io.BytesIO(); wb.save(buf)
        abrechnung.vorlage_ablegen_audit(aid, {"name": "Vorlage.xlsx", "daten": base64.b64encode(buf.getvalue()).decode()})
        # Vorlage verschwindet aus dem Auditordner → aus der App-Kopie wiederhergestellt
        (folder / "A00F208 - Auditabrechnung.xlsx").unlink()
        self.assertTrue(abrechnung.uebersicht(aid)["vorlage_dauerhaft"])
        self.assertEqual(abrechnung.vorlage_pfad(aid), folder / "A00F208 - Auditabrechnung.xlsx")
        self.assertTrue((folder / "A00F208 - Auditabrechnung.xlsx").exists())
        # Ansicht: Eingabefelder = nicht gesperrte Zellen und App-Zellen; Formeln nur zur Ansicht
        v = abrechnung.excel_ansicht(aid)
        zellen = {c["ref"]: c for z in v["zeilen"] for c in z["zellen"]}
        self.assertTrue(zellen["F2"]["edit"])
        self.assertTrue(zellen["C6"]["edit"] and zellen["C6"]["quelle"] == "app")
        self.assertFalse(zellen["B6"]["edit"])
        self.assertTrue(zellen["E29"]["formel"] and not zellen["E29"]["edit"])
        with self.assertRaises(audits.Fehler):
            abrechnung.zelle_aendern(aid, "B6", "x")
        abrechnung.excel_erzeugen(aid)
        r = abrechnung.zelle_aendern(aid, "F2", "1.234,50")
        self.assertEqual(r["hinweis"], "")
        aus = Path(r["ausgabe"]["datei"])
        self.assertEqual(openpyxl.load_workbook(aus)[abrechnung.BLATT]["F2"].value, 1234.5)
        self.assertEqual(len(list((aus.parent / ".sicherungen").rglob("*.xlsx"))), 0)   # eigene Änderung: keine Sicherung je Eingabe
        abrechnung.zelle_aendern(aid, "C6", "Andere GmbH")
        self.assertEqual(openpyxl.load_workbook(aus)[abrechnung.BLATT]["C6"].value, "Andere GmbH")
        abrechnung.zelle_aendern(aid, "C6", None, zuruecksetzen=True)
        self.assertNotEqual(openpyxl.load_workbook(aus)[abrechnung.BLATT]["C6"].value, "Andere GmbH")
        # Freigabeprotokoll-Muster: Felder ab „Veto-Vorprüfung“ gehören dem Veto-Prüfer
        self.assertIn("^Veto-Vorprüfung", config.load()["fremde_abschnitte"])

    def test_80_anlage_zusatzaufwand_felder_und_kopfzeile(self):
        from app import dokfelder
        fixtures.anlage_zusatzaufwand(TMP / "vorlagen" / "Anlage_Zusatzaufwand.docx")
        aid = new_confirmed(("Anlage_Zusatzaufwand.docx",))
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        pfad = folder / "Anlage_Zusatzaufwand.docx"
        wd = wordsync.WordDoc(pfad)
        fm = audits.fields()
        abl = config.load()["abgeleitete_felder"]
        v = wordsync.read_values(wd, fm, abl)
        self.assertEqual(v["Organisation"]["wert"], "Muster GmbH")
        self.assertEqual(v["Strasse"]["wert"], "Hauptstr. 1")
        self.assertEqual(v["PLZ"]["wert"], "12345")
        self.assertEqual(v["Ort"]["wert"], "Musterstadt")
        self.assertEqual(v["Auditbeauftragter"]["wert"], "Frau Beispiel")
        self.assertEqual(v["ZA_DatumVorOrt"]["wert"], "2027-02-10")
        self.assertEqual(v["ZA_NameAuditleiter"]["wert"], "Ben")
        for n in ("ZA_NCBearbeitung", "ZA_Nachaudit", "ZA_Allgemein", "ZA_Einweisung", "ZA_AnzahlNC", "ZA_StundenNC",
                  "ZA_StundenNachaudit", "ZA_StundenAllgemein", "ZA_DatumOrganisation", "ZA_NameOrganisation"):
            self.assertIn(n, wd.formfields)
        text = wordsync._runs_text(wd.doc.element.body)
        self.assertNotIn("□", text)
        self.assertIn("Im Audit vor Ort am 10.02.2027 wurden", text)
        # Kopfzeile: Organisation, Audits (ZA) und Stand
        dv = wd.get_docvars()
        self.assertEqual(dv["ZAListe"], "ZA-100")
        self.assertEqual(dv["Stand"], "11.02.2027")
        self.assertEqual(set(wd.docvar_fields) & {"Organisation", "ZAListe", "Stand"}, {"Organisation", "ZAListe", "Stand"})
        self.assertEqual(wd.kopfzeile_luecken(), [])
        # im Reiter sichtbar, mit sprechenden Beschriftungen
        f = {x["name"]: x for x in dokfelder.felder(pfad)}
        self.assertEqual(f["ZA_NCBearbeitung"]["label"], "Zusatzaufwand: eine NC-Bearbeitung")
        self.assertEqual(f["ZA_StundenNC"]["abschnitt"], "Notwendiger Zusatzaufwand")
        # erneuter Abgleich legt nichts doppelt an
        doc_id = [d for d in audits.list_documents(aid) if d["rel_path"].endswith("Anlage_Zusatzaufwand.docx")][0]["id"]
        audits.sync_document(aid, doc_id)
        wd2 = wordsync.WordDoc(pfad)
        self.assertEqual(len(wd2.formfields["ZA_AnzahlNC"]), 1)
        self.assertEqual(len(wd2.docvar_fields["ZAListe"]), 1)
        # bestehendes Dokument ohne Felder (Stand vor dieser Version): Felder kommen beim Abgleich dazu und werden gefüllt
        pfad.unlink()
        fixtures.anlage_zusatzaufwand(pfad)
        with db.tx() as con:
            con.execute("UPDATE documents SET last_written=? WHERE id=?", (db.j({"Land": "Deutschland"}), doc_id))
        audits.sync_document(aid, doc_id)
        wd3 = wordsync.WordDoc(pfad)
        v3 = wordsync.read_values(wd3, fm, abl)
        self.assertEqual(v3["Organisation"]["wert"], "Muster GmbH")
        self.assertEqual(v3["ZA_DatumAuditleiter"]["wert"], "2027-02-11")
        self.assertEqual(wd3.get_docvars().get("ZAListe"), "ZA-100")

    def test_81_screenshots_zeitstempel_und_ki_je_session_einmal(self):
        import base64, io
        from unittest import mock
        from PIL import Image
        from app import eigennotizen, ki
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        audits.create_audit_folder(aid)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Zugriffssteuerung", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Lieferantenmanagement", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Kryptografie", "dauer": 60, "auditor": "BH"}]}), 1, db.now(), db.now()))
        ss = eigennotizen.uebersicht(aid)["sessions"]
        nr = {s["nr"]: s["id"] for s in ss[1:]}

        def bild(farbe):
            buf = io.BytesIO(); Image.new("RGB", (30, 20), farbe).save(buf, "PNG")
            return base64.b64encode(buf.getvalue()).decode()
        with mock.patch.object(eigennotizen, "benennen_im_hintergrund"):
            r = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "Screenshot 2027-02-10-10-15-00.png", "daten": bild("red")}])
        iid = r["neu"][0]
        # KI: inhaltlich 1.1 und 1.3 (1.3 doppelt) – Zeitstempel sagt 1.2: alle drei, 1.2 zuerst, jede nur einmal
        with mock.patch.object(ki, "screenshot_analyse", return_value={"name": "Firewall", "sessions": ["1.1", "1.3", "1.3"],
                                                                        "stichworte": []}):
            eigennotizen.screenshot_benennen(aid, iid)
        d = {x["_id"]: x for x in eigennotizen.uebersicht(aid)["dateien"]}[iid]
        self.assertEqual(eigennotizen.screenshot_sessions(d), [nr["1.2"], nr["1.1"], nr["1.3"]])
        self.assertEqual(d["session_quelle"], "ki")
        # Bestand: nur von der KI zugeordnet → Zeit-Session wird beim Öffnen vorn ergänzt, KI-Session bleibt
        with mock.patch.object(eigennotizen, "benennen_im_hintergrund"):
            r2 = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "Screenshot 2027-02-10-09-10-00.png", "daten": bild("blue")}])
        alt = eigennotizen._eintrag(aid, r2["neu"][0], "eigendatei")
        alt.update({"session": nr["1.3"], "sessionen": [nr["1.3"], nr["1.3"]], "session_quelle": "ki"})
        eigennotizen._speichern(aid, r2["neu"][0], eigennotizen._ohne_id(alt))
        d2 = {x["_id"]: x for x in eigennotizen.uebersicht(aid)["dateien"]}[r2["neu"][0]]
        self.assertEqual(d2["sessionen"], [nr["1.1"], nr["1.3"]])
        # von Hand gewählt: bleibt unangetastet
        eigennotizen.datei_aendern(aid, r2["neu"][0], {"sessionen": [nr["1.3"]]})
        eigennotizen.uebersicht(aid)
        self.assertEqual(eigennotizen.screenshot_sessions(eigennotizen._eintrag(aid, r2["neu"][0], "eigendatei")), [nr["1.3"]])
        # derselbe Screenshot erneut abgelegt (z. B. per Ziehen und über macOS): nur einmal
        r3 = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "Kopie.png", "daten": bild("red")}])
        self.assertEqual((r3["neu"], r3["doppelt"]), ([], ["Kopie.png"]))
        # Notizen-Dokument: je Session jedes Bild nur einmal, auch bei inhaltsgleichen Dateien aus älteren Versionen
        a = eigennotizen._eintrag(aid, iid, "eigendatei")
        kopie = {**eigennotizen._ohne_id(a), "datei": "screenshot/kopie.png", "hash": ""}
        (eigennotizen.ordner(aid) / "screenshot" / "kopie.png").write_bytes((eigennotizen.ordner(aid) / a["datei"]).read_bytes())
        eigennotizen._neu(aid, "eigendatei", kopie)
        z = planung.screenshot_zeilen(aid)
        self.assertEqual(len(z[nr["1.2"]]), 1)
        self.assertEqual(len(z[nr["1.3"]]), 2)   # rotes (KI) und blaues (von Hand) Bild

    def test_82_status_automatisch(self):
        from datetime import date
        from app import zusammenfassung
        aid = new_confirmed()
        self.assertEqual(audits.get_audit(aid)["status"], "Stammdaten bestätigt")
        audits.create_audit_folder(aid)
        self.assertEqual(audits.get_audit(aid)["status"], "Stammdaten bestätigt")   # „Angelegt“ erst per Knopf
        with mock.patch.object(audits, "date") as d_:
            d_.today.return_value = date(2027, 1, 5)
            self.assertEqual(audits.planung_abgeschlossen(aid)["status"], "Angelegt")
        # erster Audittag (Von 10.02.2027) → In Durchführung, nach Bis (11.02.) → Bericht in Arbeit
        self.assertTrue(audits.status_automatik(aid, date(2027, 2, 10)))
        self.assertEqual(audits.get_audit(aid)["status"], "In Durchführung")
        audits.set_status(aid, "Angelegt")   # Handauswahl bleibt: derselbe Schritt kommt nicht noch einmal
        self.assertFalse(audits.status_automatik(aid, date(2027, 2, 11)))
        self.assertEqual(audits.get_audit(aid)["status"], "Angelegt")
        self.assertTrue(audits.status_automatik(aid, date(2027, 2, 12)))
        self.assertEqual(audits.get_audit(aid)["status"], "Bericht in Arbeit")
        self.assertFalse(audits.status_automatik(aid, date(2027, 3, 1)))
        # Workflow-Doku erzeugt → Abgeschlossen
        audits.workflow_abgeschlossen(aid)
        self.assertEqual(audits.get_audit(aid)["status"], "Abgeschlossen")
        self.assertTrue(hasattr(zusammenfassung, "_workflow_lauf"))
        # vor dem Anlegen: keine Automatik
        aid2 = new_confirmed()
        self.assertFalse(audits.status_automatik(aid2, date(2027, 2, 10)))
        with self.assertRaises(audits.Fehler):
            audits.planung_abgeschlossen(aid2)

    def test_83_screenshot_dokumente_in_eingesehene_dokumente(self):
        import base64, io
        from unittest import mock
        from PIL import Image
        from app import eigennotizen, ki
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), {**VALS, "Auditleiter": "Benjamin Hücker"})
        audits.create_audit_folder(aid)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Kontext", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Richtlinien", "dauer": 60, "auditor": "BH"}]}), 1, db.now(), db.now()))
        ss = eigennotizen.uebersicht(aid)["sessions"]
        nr = {s["nr"]: s["id"] for s in ss[1:]}
        # KI-Antwort wird bereinigt: Dateiendung weg, unlesbare Kurznamen weg
        roh = {"name": "Richtlinie", "sessions": ["1.2"], "stichworte": [],
               "dokumente": [{"name": "ISMS-Richtlinie.docx", "version": "V 1.3", "datum": "2026-03-01"},
                             {"name": "ab", "version": "", "datum": ""}, {"name": "Asset Register", "version": "", "datum": ""}]}
        with mock.patch.object(ki, "frage", return_value=roh), mock.patch.object(ki, "bild_vorbereiten", return_value=None):
            r = ki.screenshot_analyse("x.png", [("1.1", "Kontext"), ("1.2", "Richtlinien")])
        self.assertEqual([x["name"] for x in r["dokumente"]], ["ISMS-Richtlinie", "Asset Register"])
        self.assertEqual(eigennotizen.dokument_zeile(r["dokumente"][0]), "ISMS-Richtlinie in der Version 1.3 vom 01.03.2026")
        self.assertEqual(eigennotizen.dokument_zeile(r["dokumente"][1]), "Asset Register (Tagesaktuelle Einsicht während des Audits)")
        # jeder Nachweis mit konkretem Datum (Ben, 15.12.2026)
        self.assertEqual(eigennotizen.nachweis_normieren("Organigramm Stand 03/2026"), "Organigramm Stand 03/2026")
        self.assertEqual(eigennotizen.nachweis_normieren("Leitlinie vom 2026-02-12"), "Leitlinie vom 12.02.2026")
        self.assertEqual(eigennotizen.nachweis_normieren("Leitlinie, März 2026"), "Leitlinie, März 2026")
        self.assertEqual(eigennotizen.nachweis_normieren("Risikoliste.xlsx"), "Risikoliste.xlsx (Tagesaktuelle Einsicht während des Audits)")
        self.assertEqual(eigennotizen.nachweis_normieren("Risikoliste.xlsx (Tagesaktuelle Einsicht während des Audits)"), "Risikoliste.xlsx (Tagesaktuelle Einsicht während des Audits)")
        buf = io.BytesIO(); Image.new("RGB", (30, 20), "red").save(buf, "PNG")
        eigennotizen.notiz_speichern(aid, nr["1.2"], {"dokumente": "ISMS-Richtlinie\nOrganigramm"})
        with mock.patch.object(eigennotizen, "benennen_im_hintergrund"):
            iid = eigennotizen.dateien_ablegen(aid, "screenshot", [{"name": "Screenshot 2027-02-10-09-20-00.png",
                                                                    "daten": base64.b64encode(buf.getvalue()).decode()}])["neu"][0]
        with mock.patch.object(ki, "screenshot_analyse", return_value=r):
            eigennotizen.screenshot_benennen(aid, iid)
        doks = {n["session"]: n["dokumente"] for n in eigennotizen.uebersicht(aid)["notizen"]}
        # Zeit 09:20 → 1.1, KI → 1.2: in beiden Sessions, je Dokument einmal; bloßer Name wird ausführlicher
        self.assertEqual(doks[nr["1.1"]].splitlines(), ["ISMS-Richtlinie in der Version 1.3 vom 01.03.2026", "Asset Register (Tagesaktuelle Einsicht während des Audits)"])
        self.assertEqual(doks[nr["1.2"]].splitlines(), ["ISMS-Richtlinie in der Version 1.3 vom 01.03.2026",
                                                        "Organigramm (Tagesaktuelle Einsicht während des Audits)", "Asset Register (Tagesaktuelle Einsicht während des Audits)"])
        # beim Verlassen des Felds: Zeilen ohne Datum bekommen den Zusatz
        eigennotizen.notiz_speichern(aid, nr["1.2"], {"dokumente": "Neue Liste\nPolicy vom 01.02.2026", "normieren": True})
        self.assertEqual({n["session"]: n["dokumente"] for n in eigennotizen.uebersicht(aid)["notizen"]}[nr["1.2"]],
                         "Neue Liste (Tagesaktuelle Einsicht während des Audits)\nPolicy vom 01.02.2026")
        # Ben löscht eine Zeile; erneute Auswertung bringt sie nicht zurück
        eigennotizen.notiz_speichern(aid, nr["1.1"], {"dokumente": "Asset Register"})
        with mock.patch.object(ki, "screenshot_analyse", return_value=r):
            eigennotizen.screenshot_benennen(aid, iid)
        doks = {n["session"]: n["dokumente"] for n in eigennotizen.uebersicht(aid)["notizen"]}
        self.assertEqual(doks[nr["1.1"]], "Asset Register")


    def test_84_uebernahme_aus_verbundenem_audit(self):
        import base64, io
        import docx as _docx
        from app import coauditoren, eigennotizen, ki, uebernahme
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        audits.create_audit_folder(aid)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Kontext", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Lieferanten", "dauer": 60, "auditor": "SH"}]}), 1, db.now(), db.now()))
        b64 = lambda d: (lambda buf: (d.save(buf), base64.b64encode(buf.getvalue()).decode())[1])(io.BytesIO())
        # Teilnehmerliste 1:1, ohne Auditteam und ohne Doppelte
        server.post_item(None, {"art": "teilnehmer", "daten": {"name": "Anna Alt", "funktion": "ISB"}}, {}, aid)
        d = _docx.Document()
        k = d.add_table(rows=5, cols=4)
        k.rows[0].cells[0].text = "Teilnehmerliste"
        for i, (n, f) in enumerate([("Name", "Funktion"), ("Benjamin Hücker", "Auditor"), ("Anna Alt", "ISB"),
                                    ("Max Muster", "Geschäftsführer")], 1):
            k.rows[i].cells[0].text, k.rows[i].cells[1].text = n, f
        r = uebernahme.teilnehmer_uebernehmen(aid, [{"name": "TL verbunden.docx", "daten": b64(d)}])
        self.assertEqual(r["neu"], 1)
        self.assertEqual([(t["name"], t["funktion"]) for t in planung._items(aid, "teilnehmer")],
                         [("Anna Alt", "ISB"), ("Max Muster", "Geschäftsführer")])
        with self.assertRaises(audits.Fehler):
            uebernahme.teilnehmer_uebernehmen(aid, [{"name": "leer.docx", "daten": b64(_docx.Document())}])
        # Meine Notizen: KI ordnet zu und formuliert um; Ergebnis landet in der Notiz der Session
        ss = {s["nr"]: s["id"] for s in eigennotizen.sessions(aid, audits.get_audit(aid)["stammdaten"])[1:]}
        d = _docx.Document()
        d.add_paragraph("1.1 Kontext (05.02.2027): Interessierte Parteien sind in Liste v2 erfasst.")
        iid = eigennotizen.dateien_ablegen(aid, "uebernahme", [{"name": "Notizen Schwester.docx", "daten": b64(d)}])["neu"][0]
        self.assertIn("Interessierte Parteien", eigennotizen._eintrag(aid, iid, "eigendatei")["text"])
        bereit = lambda z="", *a, **kw: {"anbieter": "ollama", "bereit": z == "notizen_uebernahme", "text": ""}
        antwort = {"sessions": [{"id": "1.1", "notiz": "Am 05.02.2027 wurde gezeigt: In Liste v2 (Version 2 vom 01.02.2027) sind die interessierten Parteien erfasst.",
                                 "dokumente": ["Liste interessierte Parteien"]}]}
        with mock.patch.object(ki, "status", side_effect=bereit), mock.patch.object(ki, "notizen_uebernehmen", return_value=antwort):
            r = uebernahme.notizen_auswerten(aid, iid)
            uebernahme.notizen_auswerten(aid, iid)   # erneut: ersetzt, nicht doppelt
        self.assertEqual(r["sessions"], 1)
        n = next(x for x in eigennotizen.uebersicht(aid)["notizen"] if x["session"] == ss["1.1"])
        # Audittag des anderen Audits (05.02.) → Audittag dieses Audits (10.02.), Versionsdatum bleibt (Ben, 15.12.2026)
        self.assertEqual(n["notiz"], "Am 10.02.2027 wurde gezeigt: In Liste v2 (Version 2 vom 01.02.2027) sind die interessierten Parteien erfasst.")
        self.assertIn("05.02. → 10.02.2027", " ".join(r["hinweise"]))
        self.assertEqual(n["dokumente"], "Liste interessierte Parteien (Tagesaktuelle Einsicht während des Audits)")
        with mock.patch.object(ki, "status", return_value={"anbieter": "aus", "bereit": False, "text": ""}):
            with self.assertRaises(audits.Fehler):
                uebernahme.notizen_auswerten(aid, iid)
        eigennotizen.loeschen(aid, iid)
        n = next(x for x in eigennotizen.uebersicht(aid)["notizen"] if x["session"] == ss["1.1"])
        self.assertEqual(n["notiz"], "")
        # Co-Auditor: Datei aus verbundenem Audit wird je Session umformuliert
        d = _docx.Document()
        d.add_paragraph("1.2 Lieferanten")
        d.add_paragraph("Lieferantenliste mit 14 Einträgen am 05.02. eingesehen.")
        r = coauditoren.ablegen(aid, "Stefan Herz", [{"name": "SH verbunden.docx", "daten": b64(d)}], verbunden=True)
        with mock.patch.object(ki, "status", side_effect=bereit), \
                mock.patch.object(ki, "notiz_umformulieren", return_value="Eingesehen wurde am 05.02. die Lieferantenliste mit 14 Einträgen."):
            coauditoren.auswerten(aid, r["neu"][0])
        self.assertEqual(coauditoren.texte(aid, "Stefan Herz")[ss["1.2"]], "Eingesehen wurde am 10.02. die Lieferantenliste mit 14 Einträgen.")

    def test_85_abrechnung_text_bleibt_in_der_zelle(self):
        import io, zipfile
        import openpyxl
        from lxml import etree
        from app import abrechnung as ab
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.merge_cells("I29:O32")
        ws.merge_cells("C6:F6")
        for c in "IJKLMNO":
            ws.column_dimensions[c].width = 13
        buf = io.BytesIO(); wb.save(buf)
        z = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
        w = etree.fromstring(z.read("xl/worksheets/sheet1.xml")); st = etree.fromstring(z.read("xl/styles.xml"))
        kurz = "Muster GmbH"
        ab._zelle_setzen(w, "C6", kurz)
        self.assertIsNone(ab.text_einpassen(w, st, "C6", kurz))   # passt: Format bleibt
        txt = "Aufteilung der Auditzeit: Benjamin Hücker 15,6 h; Dr. Stefan Herz 10,4 h (gesamt 26,0 h)\nBH: Reisekosten separat"
        ab._zelle_setzen(w, "I29", txt)
        r = ab.text_einpassen(w, st, "I29", txt)
        self.assertEqual((r["schrift"], r["hoehe"]), (11.0, None))
        c = w.find(f".//{ab.NS}c[@r='I29']")
        al = st.find(ab.NS + "cellXfs").findall(ab.NS + "xf")[int(c.get("s"))].find(ab.NS + "alignment")
        self.assertEqual((al.get("wrapText"), al.get("vertical")), ("1", "top"))
        viel = "\n".join(f"Zeile {i}: keine Reisekosten angefallen, Beleg liegt bei" for i in range(6))
        r = ab.text_einpassen(w, st, "I29", viel)
        self.assertLess(r["schrift"], 11.0)   # kleinere Schrift statt Überlauf
        r = ab.text_einpassen(w, st, "I29", "\n".join(["x"] * 40))
        self.assertTrue(r["hoehe"])   # auch 7 pt reichen nicht: Zeilen werden höher
        self.assertEqual(w.find(f".//{ab.NS}row[@r='30']").get("customHeight"), "1")

    def test_86_auditplan_aus_verbundenem_audit(self):
        import base64
        from app import uebernahme
        quelle = new_confirmed(("A00F206 - Auditplan-2.docx",), {**VALS, "Von": "2027-02-01", "Bis": "2027-02-02"})
        qordner = Path(audits.create_audit_folder(quelle)["ordner"])
        with db.tx() as con:
            for d, zl in (("2027-02-01", [{"von": "08:30", "bis": "09:00", "ort": "Eröffnung", "auditor": "Team"},
                                           {"von": "09:00", "bis": "12:00", "ort": "Produktion", "prozess": "Fertigung",
                                            "auditor": "BH", "partner": "Hans Meier", "norm": "8.5"},
                                           {"von": "13:00", "bis": "14:00", "ort": "Einkauf (remote)", "auditor": "BH"}]),
                          ("2027-02-02", [{"von": "08:30", "bis": "10:00", "ort": "Vertrieb", "auditor": "BH"}])):
                con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (quelle, "audittag", db.j({"datum": d, "zeilen": zl}), 1, db.now(), db.now()))
        audits.sync_all(quelle)
        roh = (qordner / "A00F206 - Auditplan-2.docx").read_bytes()
        q_plan = planung.lies_plan(wordsync.WordDoc(qordner / "A00F206 - Auditplan-2.docx"))
        ziel = new_confirmed(("A00F206 - Auditplan-2.docx",), VALS)   # 10.–11.02.2027
        zordner = Path(audits.create_audit_folder(ziel)["ordner"])
        datei = [{"name": "A00F206 - Auditplan-2.docx", "daten": base64.b64encode(roh).decode()}]
        r = uebernahme.plan_uebernehmen(ziel, datei)
        self.assertEqual((r["tage"], r["sitzungen"], r["umsetzung"]), (2, 4, ["01.02. → 10.02.2027", "02.02. → 11.02.2027"]))
        ts = planung.tage(ziel)
        self.assertEqual([t["datum"] for t in ts], ["2027-02-10", "2027-02-11"])
        self.assertTrue(ts[0]["zeilen"][2]["remote"])
        audits.sync_all(ziel)
        z_plan = planung.lies_plan(wordsync.WordDoc(zordner / "A00F206 - Auditplan-2.docx"))
        # 1:1 bis auf das Datum im Tageskopf
        self.assertEqual([x for x in z_plan if len(x) > 1], [x for x in q_plan if len(x) > 1])
        self.assertEqual(z_plan[0], ["## 1. Audittag: Mittwoch, 10.02.2027"])
        # vorhandene Planung: erst Rückfrage, dann ersetzen und aufbewahren
        r = uebernahme.plan_uebernehmen(ziel, datei)
        self.assertIn("rueckfrage", r)
        self.assertEqual(len(planung.tage(ziel)), 2)
        r = uebernahme.plan_uebernehmen(ziel, datei, ersetzen=True)
        self.assertEqual((r["ersetzt"], len(planung.tage(ziel))), (2, 2))
        self.assertEqual(len(planung._items(ziel, "plansicherung")[0]["tage"]), 2)

    def test_87_auditplan_ist_keine_stammdatenquelle(self):
        import base64, io
        from app import uebernahme
        aid = new_confirmed(("A00F206 - Auditplan-2.docx",), VALS)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "zeilen": [{"von": "09:00", "bis": "10:00", "ort": "Eröffnung"}]}),
                         1, db.now(), db.now()))
        audits.sync_all(aid)
        roh = (folder / "A00F206 - Auditplan-2.docx").read_bytes()
        self.assertTrue(uebernahme.ist_auditplan("A00F206 - Auditplan-2.docx", roh))
        # früher: Auditplan eines anderen Unternehmens als Quelle eingelesen → Widersprüche, entschiedene Werte wieder offen
        a = audits.get_audit(aid)
        alt_quellen = dict(a["quellen"])
        audits.apply_candidates(aid, [{"feld": "Organisation", "wert": "Andere GmbH", "datei": "Plan anders.docx", "fundstelle": "Formularfeld"},
                                      {"feld": "Sprache", "wert": "Deutsch", "datei": "Plan anders.docx", "fundstelle": "Formularfeld"}], [])
        q = audits.get_audit(aid)["quellen"]
        self.assertTrue(q["Organisation"]["konflikt"])
        self.assertEqual(sorted(audits.quelle_entfernen(aid, "Plan anders.docx")), ["Organisation", "Sprache"])
        a = audits.get_audit(aid)
        self.assertEqual(a["stammdaten"]["Organisation"], "Muster GmbH")   # Werte bleiben
        self.assertFalse(a["quellen"]["Organisation"].get("konflikt"))
        self.assertNotIn("Plan anders.docx", {k["datei"] for k in a["kandidaten"]})
        self.assertEqual(set(a["quellen"]), set(alt_quellen) | {"Organisation"})
        # jetzt: Auditplan in der Stammdaten-Ablage → nur Sessions, Stammdaten unberührt
        vorher = audits.get_audit(aid)
        r = server.post_sources(None, {"dateien": [{"name": "A00F206 - Auditplan-2.docx", "daten": base64.b64encode(roh).decode()}]}, {}, aid)
        self.assertIn("rueckfrage", r["plan"])
        self.assertEqual(r["uebernommen"] + r["konflikte"], [])
        nachher = audits.get_audit(aid)
        self.assertEqual((nachher["stammdaten"], nachher["quellen"], nachher["kandidaten"]),
                         (vorher["stammdaten"], vorher["quellen"], vorher["kandidaten"]))
        # einmalige Bereinigung beim Start
        audits.apply_candidates(aid, [{"feld": "Sprache", "wert": "Englisch", "datei": "A00F206 - Auditplan-2.docx", "fundstelle": "Formularfeld"}], [])
        self.assertEqual(audits.get_audit(aid)["stammdaten"]["Sprache"], "Englisch")
        self.assertTrue(uebernahme.auditplan_quellen_bereinigen() >= 1)
        a = audits.get_audit(aid)
        self.assertEqual(a["stammdaten"].get("Sprache"), "Deutsch")   # Wert kam nur aus dem Plan: Vorbelegung wiederhergestellt
        self.assertNotIn("Sprache", a["quellen"])
        self.assertEqual(uebernahme.auditplan_quellen_bereinigen(), 0)

    def test_88_transkript_ergebnis_und_private_kommunikation(self):
        import base64
        from app import eigennotizen, ki
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), {**VALS, "Auditleiter": "Benjamin Hücker"})
        audits.create_audit_folder(aid)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Personal", "dauer": 60, "auditor": "BH"}]}), 1, db.now(), db.now()))
        # Regel hängt an jedem Systemprompt, auch an einem eigenen „allgemein“
        with mock.patch.object(ki, "prompt", return_value="Eigener Prompt."):
            self.assertIn(ki.PRIVAT_REGEL, ki.system())
        self.assertEqual(eigennotizen.privat_entfernen("Er war im Urlaub. Die Urlaubsvertretung ist geregelt.", ["Urlaub"]),
                         ("Die Urlaubsvertretung ist geregelt.", 1))
        tr = eigennotizen.dateien_ablegen(aid, "transkript", [{"name": "t.txt", "daten": base64.b64encode(b"Text").decode()}])["neu"][0]
        antwort = {"sessions": [{"id": "1.1", "notiz": "Der ISB war zwei Wochen im Urlaub. Die Urlaubsvertretung ist im Rollenkonzept geregelt.",
                                 "dokumente": ["Rollenkonzept vom 01.02.2027"]}],
                   "privat_ausgelassen": ["Urlaub", "Familie"],
                   "feststellungen": [{"sachverhalt": "Die Urlaubsvertretung des ISB ist nicht dokumentiert.", "einstufung": "Hinweis",
                                       "normbezug": "", "nachweis": "", "beleg": "", "session": "1.1"},
                                      {"sachverhalt": "Familie des ISB im Urlaub.", "einstufung": "Hinweis", "normbezug": "",
                                       "nachweis": "", "beleg": "", "session": "1.1"}]}
        with mock.patch.object(ki, "status", return_value={"anbieter": "ollama", "bereit": True, "text": ""}), \
                mock.patch.object(ki, "transkript_auswerten", return_value=antwort):
            res = eigennotizen.analysieren(aid, tr)
        self.assertIn("Private Gesprächsteile", " ".join(res["hinweise"]))
        u = eigennotizen.uebersicht(aid)
        sid = u["sessions"][1]["id"]
        n = {x["session"]: x for x in u["notizen"]}
        self.assertEqual(n[sid]["notiz"], "Die Urlaubsvertretung ist im Rollenkonzept geregelt.")
        self.assertEqual([v["sachverhalt"] for v in u["vorschlaege"]], ["Die Urlaubsvertretung des ISB ist nicht dokumentiert."])
        e = next(d for d in u["dateien"] if d["_id"] == tr)["auswertung"]
        self.assertEqual((e["sessions"][0]["nr"], e["sessions"][0]["notiz"]), ("1.1", "Die Urlaubsvertretung ist im Rollenkonzept geregelt."))
        self.assertEqual(e["privat_ausgelassen"], ["Urlaub", "Familie"])
        self.assertEqual(len(e["feststellungen"]), 1)

    def test_89_zweisprachige_dokumente(self):
        from unittest import mock
        from docx import Document
        from app import ki, zweisprachig, zusammenfassung as zf
        config.save({"zf_bausteine": []})
        self.addCleanup(lambda: config.save({"zf_bausteine": config.load_defaults()["zf_bausteine"]}))
        fixtures.bericht_mit_freitext(TMP / "vorlagen" / "A00F207 - Auditbericht Freitext.docx")
        stopp = mock.patch.object(zweisprachig, "anstossen")
        stopp.start()
        self.addCleanup(stopp.stop)
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F207 - Auditbericht Freitext.docx"))
        audits.create_audit_folder(aid)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "feststellung", db.j({"sachverhalt": "Die Sicherungen werden nicht getestet.",
                                                    "einstufung": "Verbesserungspotenzial", "bereich": "IT"}), 1, db.now(), db.now()))
        # ohne Haken: nur Deutsch, nichts vorgemerkt
        self.assertEqual(bericht.tabellen_zeilen(aid)["VP"][0][0], "Die Sicherungen werden nicht getestet.")
        self.assertEqual(zweisprachig.offen(aid), [])
        audits.update_stammdaten(aid, {"Zweisprachig": True})
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertTrue(zweisprachig.aktiv(sd))
        self.assertTrue(zweisprachig.dokument_passt("A00F241 - NK Management NC1.docx"))
        self.assertFalse(zweisprachig.dokument_passt("A00F200 - Stammdatenblatt.docx"))
        # Übersetzung fehlt: zunächst Deutsch, Text vorgemerkt
        self.assertEqual(bericht.tabellen_zeilen(aid)["VP"][0][0], "Die Sicherungen werden nicht getestet.")
        st = zf.stellen(aid)
        zf.speichern(aid, st[0]["dok"], 1, "Die Muster GmbH stellt Teile her.", st[0]["stand"])
        self.assertEqual(set(zweisprachig.offen(aid)), {"Die Sicherungen werden nicht getestet.", "Die Muster GmbH stellt Teile her."})
        en = {"Die Sicherungen werden nicht getestet.": "Backups are not tested.",
              "Die Muster GmbH stellt Teile her.": "Muster GmbH manufactures parts."}
        with mock.patch.object(ki, "status", return_value={"bereit": True}), \
                mock.patch.object(ki, "uebersetzen", side_effect=lambda texte: {i: en[t] for i, t in enumerate(texte)}):
            self.assertEqual(zweisprachig.uebersetzen_jetzt(aid), 2)
        self.assertEqual(zweisprachig.offen(aid), [])
        self.assertEqual(bericht.tabellen_zeilen(aid)["VP"][0][0], "Die Sicherungen werden nicht getestet.\n\nBackups are not tested.")
        # Freitextstelle: Englisch nachziehen, in der App bleibt Deutsch
        p = docpath(aid, "A00F207 - Auditbericht Freitext.docx")
        self.assertEqual(zweisprachig.zf_nachziehen(aid), ["A00F207 - Auditbericht Freitext.docx"])
        texte = [x.text for x in Document(str(p)).paragraphs]
        i = texte.index("Die Muster GmbH stellt Teile her.")
        self.assertEqual(texte[i + 1:i + 3], ["", "Muster GmbH manufactures parts."])
        st = zf.stellen(aid)
        self.assertEqual(st[0]["text"], "Die Muster GmbH stellt Teile her.")
        # Bearbeiten in der App: neuer deutscher Text, Englisch fehlt wieder bis zur Übersetzung
        zf.speichern(aid, st[0]["dok"], 1, "Die Muster GmbH fertigt Teile.", st[0]["stand"])
        self.assertEqual(zweisprachig.offen(aid), ["Die Muster GmbH fertigt Teile."])
        self.assertNotIn("Muster GmbH manufactures parts.", [x.text for x in Document(str(p)).paragraphs])
        # Bens eigene Fassung in Word wird nicht angefasst
        zweisprachig._speichern({"Die Muster GmbH fertigt Teile.": "Muster GmbH makes parts."})
        self.assertEqual(zweisprachig.zf_nachziehen(aid), ["A00F207 - Auditbericht Freitext.docx"])
        self.assertEqual(zweisprachig.deutsch("Die Muster GmbH fertigt Teile.\n\nMuster GmbH makes parts."), "Die Muster GmbH fertigt Teile.")
        self.assertEqual(zweisprachig.deutsch("A\n\nB"), "A\n\nB")
        # Haken weg: englischer Teil wird wieder entfernt
        audits.update_stammdaten(aid, {"Zweisprachig": False})
        self.assertEqual(zweisprachig.zf_nachziehen(aid), ["A00F207 - Auditbericht Freitext.docx"])
        texte = [x.text for x in Document(str(p)).paragraphs]
        self.assertIn("Die Muster GmbH fertigt Teile.", texte)
        self.assertNotIn("Muster GmbH makes parts.", texte)
        self.assertEqual(bericht.tabellen_zeilen(aid)["VP"][0][0], "Die Sicherungen werden nicht getestet.")

    def test_90_zweisprachig_zertifikatsbestellung(self):
        from unittest import mock
        from app import ki, zweisprachig
        fixtures.zertifikatsbestellung(TMP / "vorlagen" / "A00F261 - Zertifikatsbestellung Test.docx")
        stopp = mock.patch.object(zweisprachig, "anstossen")
        stopp.start()
        self.addCleanup(stopp.stop)
        aid = new_confirmed(("A00F261 - Zertifikatsbestellung Test.docx",),
                            {**VALS, "Geltungsbereich1": "Betrieb von Windparks", "Zweisprachig": True})
        audits.create_audit_folder(aid)
        audits.sync_all(aid)
        name = next(d["rel_path"] for d in audits.list_documents(aid) if "A00F261" in d["rel_path"])
        self.assertEqual(zweisprachig.offen(aid), ["Betrieb von Windparks"])
        with mock.patch.object(ki, "status", return_value={"bereit": True}), \
                mock.patch.object(ki, "uebersetzen", return_value={0: "Operation of wind farms"}):
            zweisprachig.uebersetzen_jetzt(aid)
        audits.sync_all(aid)
        wd = wordsync.WordDoc(docpath(aid, name))
        v = wordsync.read_values(wd, {k: {"key": k, "typ": "text"} for k in ("ScopeE", "SpracheE", "Geltungsbereich")}, {})
        self.assertEqual(v["ScopeE"]["wert"], "Operation of wind farms")
        self.assertEqual(v["SpracheE"]["wert"], "Englisch")


    def test_91_zweisprachig_hintergrund_nach_haken(self):
        import time as _t
        from unittest import mock
        from docx import Document
        from app import ki, zweisprachig, zusammenfassung as zf
        config.save({"zf_bausteine": []})
        self.addCleanup(lambda: config.save({"zf_bausteine": config.load_defaults()["zf_bausteine"]}))
        fixtures.bericht_mit_freitext(TMP / "vorlagen" / "A00F207 - Auditbericht Freitext.docx")
        with mock.patch.object(zweisprachig, "anstossen"):
            aid = new_confirmed(("A00F207 - Auditbericht Freitext.docx",))
            audits.create_audit_folder(aid)
            st = zf.stellen(aid)
            zf.speichern(aid, st[0]["dok"], 1, "Die Beispiel AG betreibt Rechenzentren.", st[0]["stand"])
        en = {"Die Beispiel AG betreibt Rechenzentren.": "Beispiel AG operates data centres."}
        with mock.patch.object(ki, "status", return_value={"bereit": True}), \
                mock.patch.object(ki, "uebersetzen", side_effect=lambda texte: {i: en.get(t, "EN") for i, t in enumerate(texte)}):
            audits.update_stammdaten(aid, {"Zweisprachig": True})
            audits.sync_all(aid)      # wie beim Speichern des Hakens
            for _ in range(100):
                if aid not in zweisprachig._laeuft:
                    break
                _t.sleep(0.05)
        texte = [x.text for x in Document(str(docpath(aid, "A00F207 - Auditbericht Freitext.docx"))).paragraphs]
        self.assertIn("Beispiel AG operates data centres.", texte)
        # KI nicht bereit: Fehler wird gemeldet, kein erneuter Versuch bei jedem Abgleich
        zf.stellen(aid)
        with mock.patch.object(zweisprachig, "anstossen"):
            st = zf.stellen(aid)
            zf.speichern(aid, st[0]["dok"], 1, "Neuer Text.", st[0]["stand"])
        with mock.patch.object(ki, "status", return_value={"bereit": False, "text": "Ollama läuft nicht"}):
            with self.assertRaises(RuntimeError):
                zweisprachig.uebersetzen_jetzt(aid)

    def test_92_zertifizierungsstelle(self):
        aid = new_confirmed()
        self.assertEqual(audits.get_audit(aid)["zertstelle"], "TNC")
        self.assertEqual(next(a for a in audits.list_audits() if a["id"] == aid)["zertstelle"], "TNC")
        audits.set_zertstelle(aid, "DQS")
        self.assertEqual(next(a for a in audits.list_audits() if a["id"] == aid)["zertstelle"], "DQS")
        with self.assertRaises(audits.Fehler):
            audits.set_zertstelle(aid, "XYZ")
        self.assertEqual(audits.create_draft("DQS")["zertstelle"], "DQS")
        self.assertEqual(audits.create_draft("Quatsch")["zertstelle"], "TNC")

    def test_93_co_auditor_eigene_session_tabelle(self):
        import base64, io
        import docx as _docx
        from app import coauditoren, eigennotizen, ki
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        audits.create_audit_folder(aid)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "08:00", "zeilen": [
                            {"prozess": "Vorgespräch", "dauer": 30, "auditor": "BH, SH"},
                            {"prozess": "Kontext und ISMS", "dauer": 60, "auditor": "BH, SH"},
                            {"prozess": "Pause", "dauer": 30, "auditor": ""},
                            {"prozess": "Verwaltung der Werte", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Risikomanagement", "dauer": 60, "auditor": "SH"},
                            {"prozess": "Sichere Konfiguration", "dauer": 60, "auditor": "BH"},
                            {"prozess": "Auditorenzeit", "dauer": 30, "auditor": "BH, SH"}]}), 1, db.now(), db.now()))
        d = _docx.Document()
        kopf = d.add_table(rows=2, cols=2)
        kopf.rows[0].cells[0].text, kopf.rows[0].cells[1].text = "Name der Organisation:", "Muster GmbH"
        kopf.rows[1].cells[0].text, kopf.rows[1].cells[1].text = "Auditor:", "Stefan Herz"
        zeilen = [("1", "Abstimmung des Auditplans", ""), ("2", "Veränderungen:\n\n\n\nOFI2 from 2025 is improved.", "Kap 4.1"),
                  ("3", "Pause", ""), ("4", "BH", ""), ("5", "Risikomanagement\nOFI: The risk method could be more detailed.", "Kap 6.1"),
                  ("6", "BH\nSCADA replacement planned.", ""), ("7", "Auditorenzeit", ""), ("8", "Ende des Audittages", ""),
                  ("", "Feststellungen OFI", ""), ("5/1", "OFI: The risk method could be more detailed.", ""),
                  ("", "Positiv", ""), ("2/1", "Stakeholder list is complete.", "")]
        tb = d.add_table(rows=len(zeilen), cols=3)
        for r, (a, b, c) in zip(tb.rows, zeilen):
            r.cells[0].text, r.cells[1].text, r.cells[2].text = a, b, c
        from PIL import Image
        pb = io.BytesIO(); Image.new("RGB", (120, 60), "blue").save(pb, "PNG")
        tb.rows[4].cells[1].add_paragraph().add_run().add_picture(io.BytesIO(pb.getvalue()))   # Screenshot in Zeile 5
        buf = io.BytesIO(); d.save(buf)
        r = coauditoren.ablegen(aid, "Stefan Herz", [{"name": "Nord Zusammenfassung SH.docx", "daten": base64.b64encode(buf.getvalue()).decode()}])
        with mock.patch.object(ki, "status", return_value={"anbieter": "ollama", "bereit": True, "text": ""}), \
                mock.patch.object(ki, "co_auswerten") as kiaufruf:
            res = coauditoren.auswerten(aid, r["neu"][0])
        kiaufruf.assert_not_called()    # alles über die Session-Tabelle zugeordnet
        self.assertEqual(res["ohne_notizen"], 0)
        ss = {s["nr"]: s["id"] for s in eigennotizen.sessions(aid, audits.get_audit(aid)["stammdaten"])[1:]}
        tx = coauditoren.texte(aid, "Stefan Herz")
        self.assertEqual(tx[ss["1.1"]], "Abstimmung des Auditplans")
        self.assertEqual(tx[ss["1.2"]], "Veränderungen:\n\nOFI2 from 2025 is improved.")   # ohne Spalte 3, Wortlaut
        bildzeile = f"Bild: {r['neu'][0]}_Nord Zusammenfassung SH_Bild01.png"
        self.assertEqual(tx[ss["1.5"]], "Risikomanagement\nOFI: The risk method could be more detailed.\n" + bildzeile)
        # im Notizen-Exemplar des Co-Auditors steht das Bild selbst
        audits.sync_all(aid)
        import zipfile
        sh = Path(audits.get_audit(aid)["folder"]) / "A00F213 - Notizen Sessions_SH.docx"
        with zipfile.ZipFile(sh) as z:
            xml = z.read("word/document.xml").decode()
            self.assertTrue(any(n.startswith("word/media/") for n in z.namelist()))
        self.assertIn(f'descr="{bildzeile}"', xml)
        self.assertEqual(tx[ss["1.7"]], "Auditorenzeit")
        self.assertNotIn(ss["1.6"], tx)
        allg = [n["text"] for n in coauditoren.uebersicht(aid)["coauditoren"][0]["notizen"] if n["session"] == "allgemein"]
        self.assertEqual(allg, ["BH\nSCADA replacement planned."])
        v = {x["rohtext"]: x for x in coauditoren.vorschlaege(aid)["coauditoren"][0]["vorschlaege"]}
        self.assertEqual(set(v), {"OFI: The risk method could be more detailed.", "Stakeholder list is complete."})
        self.assertEqual(v["OFI: The risk method could be more detailed."]["session"], ss["1.5"])
        self.assertTrue(v["OFI: The risk method could be more detailed."]["einstufung"].startswith("Verbesserung"))
        self.assertEqual(v["Stakeholder list is complete."]["session"], ss["1.2"])
        self.assertTrue(v["Stakeholder list is complete."]["einstufung"].startswith("Positiv"))
        # Auswertung mit der alten Version: beim Öffnen des Reiters einmal neu zugeordnet
        dd = eigennotizen._eintrag(aid, r["neu"][0], "codatei")
        eigennotizen._speichern(aid, r["neu"][0], {**{k: x for k, x in dd.items() if not k.startswith("_")}, "version": 1})
        with db.tx() as con:
            con.execute("DELETE FROM items WHERE audit_id=? AND kind='conotiz'", (aid,))
        u = coauditoren.uebersicht(aid)
        self.assertEqual(u["neu_zugeordnet"], ["Nord Zusammenfassung SH.docx"])
        self.assertTrue(all(x["notizen"] for x in u["coauditoren"][0]["sessions"]))
        self.assertEqual(coauditoren.uebersicht(aid)["neu_zugeordnet"], [])

    def test_94_co_auditor_freier_aufbau_mit_bildern(self):
        import base64, io
        import docx as _docx
        from PIL import Image
        from app import coauditoren, eigennotizen, ki
        vals = {**VALS, "Standard1": "ISO 27001", "Auditleiter": "Benjamin Hücker", "Auditor1": "Stefan Herz"}
        aid = new_confirmed(("A00F213 - Notizen Sessions.docx",), vals)
        audits.create_audit_folder(aid)
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Lieferantenmanagement", "dauer": 60, "auditor": "SH"},
                            {"prozess": "Physische Sicherheit", "dauer": 60, "auditor": "SH"}]}), 1, db.now(), db.now()))
        pb = io.BytesIO(); Image.new("RGB", (80, 40), "green").save(pb, "PNG")
        d = _docx.Document()
        d.add_paragraph("Physische Sicherheit")
        d.add_paragraph("Besucherbuch am Empfang eingesehen.")
        d.add_paragraph().add_run().add_picture(io.BytesIO(pb.getvalue()))
        d.add_paragraph("Lieferantenmanagement")
        d.add_paragraph("Lieferantenliste vom 03/2026.")
        buf = io.BytesIO(); d.save(buf)
        r = coauditoren.ablegen(aid, "Stefan Herz", [{"name": "frei.docx", "daten": base64.b64encode(buf.getvalue()).decode()}])
        with mock.patch.object(ki, "status", return_value={"anbieter": "aus", "bereit": False, "text": ""}):
            coauditoren.auswerten(aid, r["neu"][0])
        ss = {s["nr"]: s["id"] for s in eigennotizen.sessions(aid, audits.get_audit(aid)["stammdaten"])[1:]}
        tx = coauditoren.texte(aid, "Stefan Herz")
        self.assertEqual(tx[ss["1.2"]], f"Besucherbuch am Empfang eingesehen.\nBild: {r['neu'][0]}_frei_Bild01.png")
        self.assertEqual(tx[ss["1.1"]], "Lieferantenliste vom 03/2026.")
        # laufende Nummern auch als „Nr. 1“
        self.assertEqual(coauditoren._LFD.fullmatch("Nr. 12")[1], "12")
        self.assertEqual(coauditoren._LFD.fullmatch("3.")[1], "3")
        self.assertIsNone(coauditoren._LFD.fullmatch("1.3"))

    def test_96_dqs_vorlagen_und_cf33(self):
        """DQS (Ben, 15.12.2026): Vorlagen unter <Vorlagenordner>/DQS, CF33 mit benannten Feldern und Kästchen."""
        from app import dokfelder, dqs
        tpl = Path(audits.cfg()["vorlagen_ordner"])
        (tpl / "DQS").mkdir(exist_ok=True)
        fixtures.dqs_remote_bewertung(tpl / "DQS" / "CF33_Risk assessment for remote audits.docx")
        # TNC sieht die DQS-Vorlage nicht (alte Ablage ohne Unterordner „TNC“), DQS nur seine eigene
        aid_tnc = audits.create_draft("TNC")["id"]
        self.assertNotIn("DQS/CF33_Risk assessment for remote audits.docx",
                         [t["rel_path"] for t in audits.templates_for_audit(aid_tnc)["vorlagen"]])
        a = audits.create_draft("DQS")
        aid = a["id"]
        rel = "CF33_Risk assessment for remote audits.docx"
        liste = audits.templates_for_audit(aid)["vorlagen"]
        self.assertEqual([t["rel_path"] for t in liste], [rel])
        self.assertEqual(liste[0]["felder"], 83)
        audits.set_selection(aid, rel, True)
        _remote_tag(aid, True)   # CF33 nur mit Remote-Zeit in der Auditplanung (Ben, 17.12.2026)
        audits.update_stammdaten(aid, {"Organisation": "Muster GmbH", "Standard1": "ISO 27001", "Stand1": "2022",
                                       "Auditart1": "1. Überwachungsaudit", "Auditleiter": "Ben", "Von": "2027-02-10",
                                       "Bis": "2027-02-11", "DQSAZ": "AZ-1"})
        self.assertEqual(audits.validate(aid)["fehlend"], [])  # TNC-Pflichtfelder (ZE, ZA …) gelten nicht
        audits.confirm(aid)
        r = audits.create_audit_folder(aid)
        self.assertTrue(r["ordner"].endswith("_DQS"))
        path = Path(r["ordner"]) / rel
        wd = wordsync.WordDoc(path)
        self.assertEqual(len(wd.formfields), 28)
        self.assertEqual(len(wd.sdts), 55)
        self.assertEqual(wd.formfields["Organisation"][0].result_text(), "Muster GmbH")
        self.assertEqual(wd.formfields["DQSAZ"][0].result_text(), "AZ-1")
        self.assertEqual(wd.formfields["CF33_Regelwerke"][0].result_text(), "ISO 27001:2022")
        self.assertTrue(wordsync._sdt_checkbox(wd.sdts["CF33_ArtUeberw"][0]))
        self.assertFalse(wordsync._sdt_checkbox(wd.sdts["CF33_ArtStufe2"][0]))
        self.assertEqual(wd.get_docvars().get("ZAListe"), None)  # keine TNC-Kopfzeile/Dokumentvariablen
        x = (path.read_bytes())
        import zipfile, io as _io
        xml = zipfile.ZipFile(_io.BytesIO(x)).read("word/document.xml").decode()
        self.assertNotIn('w:name="Text22"', xml)  # Textmarke im Feld umbenannt
        # Kästchen im Dokument-Reiter setzen: ☒ im Word-Dokument
        doc = db.conn().execute("SELECT * FROM documents WHERE audit_id=?", (aid,)).fetchone()
        fs = dokfelder.felder(path)
        self.assertEqual(fs[0]["name"], "Organisation")
        self.assertEqual(next(f for f in fs if f["name"] == "CF33_K1_2")["typ"], "checkbox")
        dokfelder.speichern(aid, doc["id"], {"CF33_K1_2": True, "CF33_K1_Kommentar": "ok"}, {})
        wd = wordsync.WordDoc(path)
        sdt = wd.sdts["CF33_K1_2"][0]
        self.assertTrue(wordsync._sdt_checkbox(sdt))
        self.assertEqual("".join(t.text for t in sdt.iter(wordsync.W("w:t"))), "☒")
        self.assertEqual(wd.formfields["CF33_K1_Kommentar"][0].result_text(), "ok")
        self.assertEqual(dqs.beschriftung("CF33_K1_2")[1].split(" ")[0], "Bewertung")
        # neue Ablage: <Vorlagen>/TNC und <Vorlagen>/DQS; Einstellung darf auch direkt auf …/TNC zeigen
        neu = TMP / "vorlagen_neu"
        (neu / "TNC").mkdir(parents=True, exist_ok=True)
        (neu / "DQS").mkdir(exist_ok=True)
        for ordner in (neu, neu / "TNC"):
            with mock.patch.object(audits, "cfg", return_value={**audits.cfg(), "vorlagen_ordner": str(ordner)}):
                self.assertEqual(audits.template_root("TNC"), neu / "TNC")
                self.assertEqual(audits.template_root("DQS"), neu / "DQS")
                self.assertEqual(audits.template_root(), neu / "TNC")

    def test_97_dqs_bestellung(self):
        """DQS-Bestellung (Ben, 15.12.2026): alles auswerten, speichern, Stammdaten vorbefüllen, PDF in den Auditordner."""
        from app import dqs_bestellung as db_
        text = """DQS GmbH | Musterweg 1 | 60433 Frankfurt am Main
Unsere Zeichen ABC, Tel.: +49 69 1234-5678 Frankfurt a.M,
E-Mail kontakt@example.org 01.09.2026
Unternehmen: Beispiel AG, Hauptstraße 5 12345 Musterstadt
Bestellung B100001DQS-1
Auftrag zur Begutachtung
Regelwerk(e) ISO / IEC 27001:2022
Auftragsnummer: A100001DQS Kreditorennummer: 11112222 AZ Standort: 99887766
Pos. Beschreibung Regelwerk Menge Einheit Betrag EUR 110
1,00 Systemanalyse ISMS22 2,00 PT 1.800,00
Erstzertifizierung
AZ/Standort: 99887766
Beispiel AG
Hauptstraße 5
12345 Musterstadt
Regelwerk: ISO / IEC 27001:2022
Termin: 05.10.2026-06.10.2026
Auditleiter: Max Prüfer
2,00 Audit ISMS22 3,00 PT 2.700,00
Erstzertifizierung
AZ/Standort: 99887766
Regelwerk: ISO / IEC 27001:2022
Termin: 07.12.2026-09.12.2026
Auditleiter: Max Prüfer
Positionssumme 4.500,00 EUR
Auditleiter/Auditoren-Nr.: Max Prüfer, 12345678
Telefon, E-Mail: +49 170 1111111, max@example.org
Stand Basisdaten: 40 Mitarbeiter gesamt, 01.07.2026
AZ/Standort: 99887766, Beispiel AG, Musterstadt, EAC 33
Kenntnisse des Audit-Teams
Name Regelwerk Codegruppe Akkred.: Branchenkennung
Max Prüfer ISMS22 EAC DAkkS: 33
Ansprechpartner beim Kunden: Frau Erika Muster, Email: erika@example.org, Tel.: +49 30 123456
Auditsprache: Deutsch
"""
        self.assertTrue(db_.ist_bestellung(text))
        d = db_.auswerten(text)
        self.assertEqual(d["bestellnummer"], "B100001DQS-1")
        self.assertEqual(d["kreditorennummer"], "11112222")
        self.assertEqual(d["dqs_telefon"], "+49 69 1234-5678")
        self.assertEqual([p["phase"] for p in d["positionen"]], ["stufe1", "audit"])
        self.assertEqual(d["positionen"][1]["menge"], 3.0)
        self.assertEqual(d["positionssumme_eur"], 4500.0)
        self.assertEqual(d["mitarbeiter"], 40)
        self.assertEqual(d["auditteam"][0]["branchen"], "33")
        self.assertEqual(d["ansprechpartner"]["name"], "Frau Erika Muster")
        c, recs = db_.kandidaten(d, "B100001DQS-1.pdf")
        w = {x["feld"]: x["wert"] for x in c}
        self.assertEqual((w["Organisation"], w["DQSAZ"], w["Von"], w["Bis"], w["Stufe1Von"]),
                         ("Beispiel AG", "99887766", "2026-12-07", "2026-12-09", "2026-10-05"))
        self.assertEqual(recs[0], {"std": "ISO 27001", "ausgabe": "2022", "auditart": "Zertifizierungsaudit",
                                   "datei": "B100001DQS-1.pdf", "quelle": "„Regelwerk(e)“"})
        # Speichern vor dem Anlegen: Wartekopie, beim Anlegen in den Auditordner
        aid = audits.create_draft("DQS")["id"]
        e = db_.speichern(aid, "B100001DQS-1.pdf", b"%PDF-1.4 test", d)
        self.assertEqual(e["abgelegt"], "wartet")
        audits.apply_candidates(aid, audits.standards_zuordnen(aid, c + [
            {"feld": "@standard", "wert": r, "datei": "B100001DQS-1.pdf", "fundstelle": ""} for r in recs]), [])
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual((sd["Standard1"], sd["Auditart1"], sd["Auditleiter"]), ("ISO 27001", "Zertifizierungsaudit", "Max Prüfer"))
        audits.confirm(aid)
        r = audits.create_audit_folder(aid)
        self.assertEqual((Path(r["ordner"]) / "B100001DQS-1.pdf").read_bytes(), b"%PDF-1.4 test")
        self.assertEqual(db_.liste(aid)[0]["abgelegt"], "auditordner")
        # erneut eingelesen: gleiche Datei wird nicht doppelt abgelegt, der Eintrag aktualisiert
        db_.speichern(aid, "B100001DQS-1.pdf", b"%PDF-1.4 test", d)
        self.assertEqual(len(db_.liste(aid)), 1)
        self.assertFalse((Path(r["ordner"]) / "B100001DQS-1 (2).pdf").exists())
        # Dokumentenübersicht (Ben, 15.12.2026): nicht „nicht unterstützt“, sondern als eingelesene Quelle
        (Path(r["ordner"]) / "Sonstiges.pdf").write_bytes(b"%PDF-1.4 x")
        with db.tx() as con:  # Altbestand aus der vorigen Version
            con.execute("INSERT INTO documents(audit_id, rel_path, origin, managed, sync_status, sync_message) VALUES (?,?,?,?,?,?)",
                        (aid, "Sonstiges.pdf", "extern", 0, "nicht unterstützt", "Neu im Auditordner erkannt"))
            con.execute("UPDATE documents SET origin='extern', sync_status='nicht unterstützt' WHERE audit_id=? AND rel_path=?",
                        (aid, "B100001DQS-1.pdf"))
        docs = {x["rel_path"]: x for x in audits.scan_audit_folder(aid)}
        self.assertEqual((docs["B100001DQS-1.pdf"]["origin"], docs["B100001DQS-1.pdf"]["sync_status"]), ("quelle", "eingelesen"))
        self.assertIn("B100001", docs["B100001DQS-1.pdf"]["sync_message"])
        self.assertEqual(docs["Sonstiges.pdf"]["sync_status"], "abgelegt")

    def test_98_dqs_jat_abgleich(self):
        """JAT (Ben, 15.12.2026): Auditzeit der JAT gegen die Gesamtauditzeit der Bestellung."""
        from app import dqs_bestellung as db_, dqs_jat
        self.assertEqual(dqs_jat._datum("07/02/2026"), "2026-07-02")
        self.assertEqual(dqs_jat._zyklus_aus_auditart("Erstzertifizierung"), "E")
        self.assertEqual(dqs_jat._zyklus_aus_auditart("2. Überwachungsaudit"), "F2")
        self.assertEqual(dqs_jat._zyklus_aus_auditart("Re-Zertifizierungsaudit"), "W")
        self.assertTrue(dqs_jat.ist_jat("Application review & Justification of audit time\nCalc-No. 1"))
        aid = audits.create_draft("DQS")["id"]
        self.assertEqual(dqs_jat.abgleich(aid, {})["status"], "unvollstaendig")
        best = {"bestellnummer": "B1DQS-1", "positionen": [
            {"phase": "stufe1", "menge": 2.0, "einheit": "PT", "von": "2026-10-05", "auftragsart": "Erstzertifizierung"},
            {"phase": "audit", "menge": 5.0, "einheit": "PT", "von": "2026-12-07", "auftragsart": "Erstzertifizierung"},
            {"phase": "bericht", "menge": 1.0, "einheit": "PT"}]}
        db_.speichern(aid, "B1DQS-1.pdf", b"%PDF best", best)
        jat = {"calc_nr": "0001_1", "zyklus": [
            {"standard": "ISMS22", "stufe1": True, "jahr": "2026", "zyklus": "E", "pt": 2.0, "offsite_prozent": -15.0},
            {"standard": "ISMS22", "stufe1": False, "jahr": "2026", "zyklus": "E", "pt": 5.0, "offsite_prozent": -20.0},
            {"standard": "ISMS22", "stufe1": False, "jahr": "2027", "zyklus": "F1", "pt": 2.5, "offsite_prozent": -20.0}]}
        e = dqs_jat.speichern(aid, "0001_1_JustificationOfAuditTime.pdf", b"%PDF jat", jat)
        self.assertEqual(e["abgelegt"], "wartet")
        r = dqs_jat.abgleich(aid, {})
        self.assertEqual(r["status"], "ok")
        self.assertEqual([(z["name"], z["jat"], z["bestellung"]) for z in r["zeilen"]],
                         [("Stufe 1 / Systemanalyse", 2.0, 2.0), ("Audit", 5.0, 5.0), ("Gesamtauditzeit", 7.0, 7.0)])
        self.assertTrue(any("1 PT" in h for h in r["hinweise"]))
        best["positionen"][1]["menge"] = 4.0
        db_.speichern(aid, "B1DQS-1.pdf", b"%PDF best", best)
        r = dqs_jat.abgleich(aid, {})
        self.assertEqual((r["status"], r["zeilen"][-1]["differenz"]), ("abweichung", -1.0))
        # beim Anlegen kommen Bestellung und JAT in den Auditordner
        audits.update_stammdaten(aid, {"Organisation": "Beispiel AG", "Standard1": "ISO 27001",
                                       "Auditart1": "Zertifizierungsaudit", "Auditleiter": "Max", "Von": "2026-12-07",
                                       "Bis": "2026-12-09"})
        audits.confirm(aid)
        o = Path(audits.create_audit_folder(aid)["ordner"])
        self.assertTrue((o / "0001_1_JustificationOfAuditTime.pdf").exists() and (o / "B1DQS-1.pdf").exists())
        self.assertEqual(dqs_jat.liste(aid)[0]["abgelegt"], "auditordner")

    @unittest.skipUnless(shutil.which("soffice"), "LibreOffice für die PDF-Erzeugung nicht installiert")
    def test_95_co_auditor_pdf_mit_tabelle_und_bildern(self):
        import io, subprocess
        import docx as _docx
        from PIL import Image
        from app import coauditoren
        d = _docx.Document()
        tb = d.add_table(rows=4, cols=3)
        tb.style = "Table Grid"
        for r, (a, b) in zip(tb.rows, [("1", "Vorgespräch"), ("2", "Kontext und ISMS"), ("3", "Risikomanagement"), ("4", "Auditorenzeit")]):
            r.cells[0].text, r.cells[1].text = a, b
        pb = io.BytesIO(); Image.new("RGB", (200, 100), "blue").save(pb, "PNG")
        tb.rows[1].cells[1].add_paragraph("Stakeholder-Liste eingesehen und die Methode zur Bewertung")
        tb.rows[1].cells[1].add_paragraph().add_run().add_picture(io.BytesIO(pb.getvalue()))
        ordner_ = TMP / "pdftest"; ordner_.mkdir(exist_ok=True)
        d.save(ordner_ / "co.docx")
        subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(ordner_), str(ordner_ / "co.docx")],
                       capture_output=True, timeout=180)
        bl = coauditoren.bloecke("co.pdf", (ordner_ / "co.pdf").read_bytes(), ordner_ / "bilder")
        zeilen = {b["zellen"][0]: b["zellen"][1] for b in bl if b.get("zellen")}
        self.assertEqual(zeilen["1"], "Vorgespräch")
        self.assertEqual(zeilen["2"].split("\n")[:2], ["Kontext und ISMS", "Stakeholder-Liste eingesehen und die Methode zur Bewertung"])
        self.assertEqual(zeilen["2"].split("\n")[2], "Bild: bilder_co_Bild01.png")
        self.assertTrue((ordner_ / "bilder" / "bilder_co_Bild01.png").is_file())

    def test_99_dqs_auditnotizen_im_geschaeftspapier(self):
        """DQS-Auditnotizen (Ben, 15.12.2026): Eingabe wie bei TNC (Meine Notizen), Ausgabe im Geschäftspapier."""
        from app import dqs, eigennotizen
        config.save({"ich": "Ben Prüfer"})
        self.addCleanup(config.save, {"ich": ""})
        tpl = Path(audits.cfg()["vorlagen_ordner"])
        (tpl / "DQS").mkdir(exist_ok=True)
        fixtures.geschaeftspapier(tpl / "DQS" / "BHBC_Geschaeftspapier.docx")
        aid = audits.create_draft("DQS")["id"]
        audits.set_selection(aid, "BHBC_Geschaeftspapier.docx", True)
        audits.update_stammdaten(aid, {"Organisation": "Muster GmbH", "Strasse": "Hauptstr. 1", "PLZ": "12345", "Ort": "Musterstadt",
                                       "Standard1": "ISO 27001", "Stand1": "2022", "Auditart1": "Zertifizierungsaudit",
                                       "Auditleiter": "Ben Prüfer", "Auditor1": "Stefan Herz", "Von": "2027-02-10",
                                       "Bis": "2027-02-11", "DQSAZ": "AZ-7"})
        audits.confirm(aid)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        path = folder / "Auditnotizen_Muster GmbH.docx"
        self.assertTrue(path.is_file())
        self.assertTrue((tpl / "DQS" / "BHBC_Geschaeftspapier.docx").is_file())   # Vorlage unverändert da
        wd = wordsync.WordDoc(path)
        txt = lambda k: wordsync._sdt_text(wd.sdts[k][0])
        self.assertEqual((txt("Organisation"), txt("Strasse"), txt("DQS_PLZOrt"), txt("DQSAZ"), txt("DQS_NotizDatum")),
                         ("Muster GmbH", "Hauptstr. 1", "12345 Musterstadt", "AZ-7", "11.02.2027"))
        self.assertEqual(txt("DQS_NotizBetreff"), "Auditnotizen ISO 27001:2022 · Zertifizierungsaudit · 10.02.–11.02.2027")
        self.assertNotIn("Land", wd.sdts)              # Inlandsanschrift: Zeile entfällt
        alles = "\n".join(p.text for p in wd.doc.paragraphs)
        for weg in ("Sehr geehrte", "Mit freundlichen Grüßen", "Max Muster", "Anlagen", "Brieftext"):
            self.assertNotIn(weg, alles)
        self.assertIsNotNone(planung.finde_sessions(wd))
        # Auditplan + Meine Notizen -> Session-Tabelle im Geschäftspapier
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j({"datum": "2027-02-10", "beginn": "09:00", "zeilen": [
                            {"prozess": "Eröffnungsgespräch", "dauer": 30, "auditor": "BP, SH"},
                            {"prozess": "Risikomanagement", "dauer": 90, "auditor": "BP", "ort": "IT"},
                            {"prozess": "Physische Sicherheit", "dauer": 60, "auditor": "SH"}]}), 1, db.now(), db.now()))
        ss = eigennotizen.sessions(aid, audits.get_audit(aid)["stammdaten"])
        eigennotizen.notiz_speichern(aid, ss[2]["id"], {"notiz": "Risikobewertung 2026 eingesehen."})
        audits.sync_all(aid)
        rows = planung.lies_sessions(*planung.finde_sessions(wordsync.WordDoc(path)))
        self.assertEqual([r[0] for r in rows], ["1.1", "1.2", "1.3"])
        self.assertIn("Risikobewertung 2026 eingesehen.", rows[1][1])
        self.assertEqual(rows[2][1], "Siehe Notizen SH")
        # zweiter Abgleich ändert die Struktur nicht noch einmal
        audits.sync_all(aid)
        wd2 = wordsync.WordDoc(path)
        self.assertEqual(len(list(wd2.doc.element.body.iter(wordsync.W("w:tbl")))), 1)
        self.assertEqual(dqs.notizen_vorbereiten(wd2, {}, path.name), None)

    def test_100_dqs_auditplan_einlesen(self):
        """DQS-Auditplan (Ben, 15.12.2026): Stufe 1 und Stufe 2 aus der PDF der DQS, eigene Daten, Datei im Auditordner."""
        import base64, subprocess
        from app import dqs_plan, uebernahme
        ordner_ = TMP / "dqsplan"; ordner_.mkdir(exist_ok=True)
        pdfs = {}
        for st, name in ((True, "auditplan-stage1"), (False, "auditplan-stage2")):
            fixtures.dqs_auditplan_docx(ordner_ / f"{name}.docx", st)
            subprocess.run(["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(ordner_), str(ordner_ / f"{name}.docx")],
                           capture_output=True, timeout=180)
            pdfs[name + ".pdf"] = (ordner_ / f"{name}.pdf").read_bytes()
        roh = pdfs["auditplan-stage1.pdf"]
        self.assertTrue(dqs_plan.ist_dqs_plan(roh))
        self.assertTrue(uebernahme.ist_auditplan("auditplan-stage1.pdf", roh))   # auch über die Stammdaten-Ablage nur Sessions
        p1 = dqs_plan.lesen(roh, "auditplan-stage1.pdf")
        self.assertTrue(p1["stufe1"])
        self.assertEqual(p1["zeitraum"], ["2027-02-10", "2027-02-10"])
        self.assertEqual(p1["zusammenfassung"], {"2027-02-10": 2.5})
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Plan GmbH", "Standard1": "ISO 27001", "Auditart1": "Zertifizierungsaudit",
                                       "Auditleiter": "Max Prüfer", "Von": "2027-03-15", "Bis": "2027-03-16",
                                       "Stufe1Von": "2027-02-10", "Stufe1Bis": "2027-02-10"})
        dat = [{"name": n, "daten": base64.b64encode(r).decode()} for n, r in pdfs.items()]
        r = uebernahme.plan_uebernehmen(aid, dat)
        self.assertEqual((r["tage"], r["dqs"], r["hinweise"]), (3, True, []))
        ts = planung.tage(aid)
        self.assertEqual([(t["datum"], t["stufe1"]) for t in ts],
                         [("2027-02-10", True), ("2027-03-15", False), ("2027-03-16", False)])
        z = ts[0]["zeilen"]
        self.assertEqual(z[0], {"von": "09:00", "bis": "10:00", "ort": "", "standort": "4711-Musterstadt", "prozess": "Kontext",
                                "auditor": "MP", "partner": "", "norm": "ISO 27001:2022 4.1; 4.2"})
        self.assertIs(z[1]["anrechenbar"], False)   # Mittagspause ist keine Auditzeit
        self.assertEqual((z[2]["ort"], z[2]["partner"], z[2].get("remote")), ("IT", "Frau Muster", True))
        self.assertEqual(len(dqs_bestellung_liste(aid)), 2)
        # gleicher Plan noch einmal: Rückfrage, dann ersetzt (alte Planung aufbewahrt), nicht doppelt
        self.assertIn("rueckfrage", uebernahme.plan_uebernehmen(aid, dat[:1]))
        uebernahme.plan_uebernehmen(aid, dat[:1], ersetzen=True)
        self.assertEqual(len(planung.tage(aid)), 3)
        self.assertEqual(len(dqs_bestellung_liste(aid)), 2)
        # nach dem Anlegen: Plan-PDFs im Auditordner, als eingelesene Quelldokumente
        audits.confirm(aid)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        self.assertTrue((folder / "auditplan-stage2.pdf").is_file())
        docs = {x["rel_path"]: x for x in audits.scan_audit_folder(aid)}
        self.assertEqual(docs["auditplan-stage1.pdf"]["sync_status"], "eingelesen")
    def test_101_dqs_auditzeitplan_excel(self):
        """DQS-Auditzeitplan (Ben, 15.12.2026): Excel des DQS Audit-Managers als Vorlage merken, einlesen, ausgefüllt exportieren."""
        import base64, zipfile, io
        from app import dqs_zeitplan, dqs_plan, uebernahme
        # leere „DQS-Exportdatei“ im selben Aufbau (synthetisch)
        leer = dqs_zeitplan._neu([], ["12345678-Musterstadt"], ["Max Prüfer"])
        self.assertTrue(dqs_zeitplan.ist_zeitplan("Auditzeitplan.xlsx", leer))
        self.assertTrue(uebernahme.ist_auditplan("Auditzeitplan.xlsx", leer))
        self.assertEqual(dqs_zeitplan.lesen(leer), {"standorte": ["12345678-Musterstadt"], "auditoren": ["Max Prüfer"], "zeilen": []})
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Zeitplan GmbH", "Standard1": "ISO 27001", "Auditart1": "Zertifizierungsaudit",
                                       "Auditleiter": "Max Prüfer", "Auditor1": "Erika Muster", "Von": "2027-03-15", "Bis": "2027-03-16",
                                       "Stufe1Von": "2027-02-10", "Stufe1Bis": "2027-02-10"})
        r = uebernahme.plan_uebernehmen(aid, [{"name": "Auditzeitplan.xlsx", "daten": base64.b64encode(leer).decode()}])
        self.assertTrue(r["vorlage"])
        self.assertEqual(planung.tage(aid), [])
        self.assertIn("12345678-Musterstadt", planung.info(aid, audits.get_audit(aid)["stammdaten"])["dqs_standorte"])
        # ausgefüllte Datei: Stufe nach Datum, Auditor als Kürzel, Anrechenbar/Remote
        rows = [["2027-02-10", "09:00", "10:00", "12345678-Musterstadt", "Kontext", "ISO 27001:2022 4.1", "IT", "Frau A", "Max Prüfer", "Ja", "Nein"],
                ["2027-02-10", "12:00", "12:45", "12345678-Musterstadt", "Mittagspause", "", "", "", "Max Prüfer", "Nein", "Nein"],
                ["2027-03-15", "09:00", "11:00", "12345678-Musterstadt", "Führung; Ziele", "", "GF", "Herr B", "Erika Muster", "Ja", "Ja"]]
        voll = dqs_zeitplan._xml_ausfuellen(leer, rows)
        r = uebernahme.plan_uebernehmen(aid, [{"name": "Auditzeitplan.xlsx", "daten": base64.b64encode(voll).decode()}])
        self.assertEqual((r["tage"], r["sitzungen"], r["dqs"]), (2, 3, True))
        ts = planung.tage(aid)
        self.assertEqual([(t["datum"], t["stufe1"]) for t in ts], [("2027-02-10", True), ("2027-03-15", False)])
        z = ts[0]["zeilen"]
        self.assertEqual((z[0]["auditor"], z[0]["ort"], z[0]["partner"], z[0]["standort"]), ("MP", "IT", "Frau A", "12345678-Musterstadt"))
        self.assertIs(z[1]["anrechenbar"], False)
        self.assertEqual(dqs_plan.stunden(z), 1.0)
        self.assertTrue(ts[1]["zeilen"][0]["remote"])
        # mehrere Auditoren in einer Zeile (Ben, 21.12.2026): alle in die Auditorenspalte, getrennt durch „; “, kein Hinweis
        ts[1]["zeilen"][0]["auditor"] = "EM, MP"
        from app import db
        with db.tx() as con:
            con.execute("UPDATE items SET data=? WHERE id=? AND audit_id=?", (db.j({k: v for k, v in ts[1].items() if k != "_id"}), ts[1]["_id"], aid))
        e = dqs_zeitplan.exportieren(aid)
        self.assertTrue(e["aus_vorlage"])
        self.assertEqual(e["zeilen"], 3)
        self.assertFalse(any("mehrere Auditoren" in h for h in e["hinweise"]))
        daten = dqs_zeitplan.lesen(Path(e["pfad"]).read_bytes())
        self.assertEqual(daten["standorte"], ["12345678-Musterstadt"])
        self.assertEqual([(x["datum"], x["von"], x["bis"], x["auditor"], x["anrechenbar"], x["regelwerke"]) for x in daten["zeilen"]],
                         [("2027-02-10", "09:00", "10:00", "Max Prüfer", True, "ISO 27001:2022 4.1"), ("2027-02-10", "12:00", "12:45", "Max Prüfer", False, ""),
                          ("2027-03-15", "09:00", "11:00", "Erika Muster; Max Prüfer", True, "")])
        with zipfile.ZipFile(io.BytesIO(Path(e["pfad"]).read_bytes())) as zf:
            self.assertIn("xl/worksheets/sheet2.xml", zf.namelist())
        # zweiter Export: vorherige Fassung wird gesichert, nicht still überschrieben
        ts[0]["zeilen"][0]["prozess"] = "Kontext neu"
        with db.tx() as con:
            con.execute("UPDATE items SET data=? WHERE id=? AND audit_id=?", (db.j({k: v for k, v in ts[0].items() if k != "_id"}), ts[0]["_id"], aid))
        e2 = dqs_zeitplan.exportieren(aid)
        self.assertEqual(dqs_zeitplan.lesen(Path(e2["pfad"]).read_bytes())["zeilen"][0]["thema"], "Kontext neu")
        self.assertTrue(list((Path(e2["pfad"]).parent / ".sicherungen").rglob("*.xlsx")))
        # früher eingelesener DQS-Plan (vor dem Fix): Pause ohne Angabe → nicht anrechenbar, Ort → Standort
        from app import eigennotizen
        audits.update_stammdaten(aid, {"DQSAZ": "12345678", "Ort": "Musterstadt"})
        eigennotizen._neu(aid, "audittag", {"datum": "2027-03-16", "stufe1": False, "aus_dqs_plan": "alt.pdf", "zeilen": [
            {"von": "12:00", "bis": "12:30", "prozess": "Mittagspause", "auditor": "", "ort": "Musterstadt"},
            {"von": "12:30", "bis": "13:30", "prozess": "Betriebsrundgang", "auditor": "MP", "ort": "Musterstadt"}]})
        self.assertEqual(dqs_plan.nachziehen(aid), 1)
        alt = [t for t in planung.tage(aid) if t["datum"] == "2027-03-16"][0]["zeilen"]
        self.assertIs(alt[0]["anrechenbar"], False)
        self.assertEqual((alt[1]["standort"], alt[1]["ort"]), ("12345678-Musterstadt", ""))
        self.assertNotIn("anrechenbar", alt[1])
        self.assertEqual(dqs_plan.nachziehen(aid), 0)

    def test_102_einstellungen_auditplanung(self):
        """Einstellungen → Auditplanung (Ben, 15.12.2026): Themen, Normspalten, Prüfgrundlagen, Pflichtthemen global."""
        from app import config as cfgmod
        e = planung.einstellungen()
        self.assertTrue(e["themen"])
        self.assertIn("ISO 27001", [x["key"] for x in e["spalten_alle"]])
        self.assertIsInstance(e["pflicht"], list)
        # Ben (15.12.2026): IT-Sicherheitskatalog auf Basis ISO 27001:2022 = Controls ISO 27001 + ISO 27019, einsortiert
        n = planung.norm_abgeleitet({"ISO 27001": ["A.7.1", "A.7.10", "4.1"], "ISO 27019": ["A.7.2", "A.7.15", "A.7.1"]})
        self.assertEqual(n["ITSiKat 1a"], ["4.1", "A.7.1", "A.7.2", "A.7.10", "A.7.15"])
        self.assertEqual(n["ITSiKat 1b"], n["ITSiKat 1a"])
        self.assertEqual(planung.norm_text({"norm": {"ISO 27001": ["A.5.1"], "ISO 27019": ["A.5.2"]}}, {}, ["ITSiKat 1b"]),
                         "IT-SiKat 1b A.5.1, A.5.2")
        lang = "IT-Sicherheitskatalog gem. § 11 Absatz 1a EnWG (08/2015) auf Basis ISO/IEC 27001:2022"
        self.assertEqual(planung.themen_spalten(lang), ["ITSiKat 1a"])
        self.assertEqual(planung.themen_spalten("ITSiKat 1b", "DQS"), ["ITSiKat 1b"])
        self.assertEqual(planung.themen_spalten("ITSiKat 1b"), ["ITSiKat", "ISO 27019"])   # TNC unverändert
        sp = {x["key"]: x for x in e["spalten_alle"]}
        self.assertEqual(sp["ITSiKat 1a"]["abgeleitet"], "ISO 27001 + ISO 27019")
        self.assertIn(lang, [f for f in cfgmod.field_defs() if f["key"] == "Standard1"][0]["optionen"])
        # DQS: alles in „Regelwerke und Referenzen“, je gewähltem Regelwerk ein Absatz (Ben, 15.12.2026)
        kat = {"Physisch": {"thema": "Physisch", "norm": {"ISO 27001": ["A.7.1", "A.7.2"], "ISO 27019": ["A.7.15"]}}}
        self.assertEqual(planung.dqs_regelwerke({"prozess": "Physisch"}, kat, ["ISO 27001", "ITSiKat 1a"]),
                         "ISO 27001:2022 A.7.1, A.7.2\nIT-Sicherheitskatalog § 11 Abs. 1a EnWG (08/2015) A.7.1, A.7.2, A.7.15")
        self.assertEqual(planung.dqs_regelwerke({"prozess": "Rundgang", "norm": "ISO 27001:2022 A.7.01; A.7.02"}, kat, ["ITSiKat 1b"]),
                         "IT-Sicherheitskatalog § 11 Abs. 1b EnWG (12/2018) A.7.1, A.7.2")
        self.assertEqual(planung.dqs_regelwerke({"prozess": "Eröffnung", "norm": "ISO 27001:2022"}, kat, ["ISO 27001", "ITSiKat 1a"]),
                         "ISO 27001:2022\nIT-Sicherheitskatalog § 11 Abs. 1a EnWG (08/2015)")
        self.assertEqual(planung.dqs_regelwerke({"prozess": "Pause"}, kat, ["ISO 27001"]), "")
        self.assertEqual(planung.dqs_regelwerke({"prozess": "Physisch", "norm_dqs": "eigen"}, kat, ["ISO 27001"]), "eigen")

    def test_103_notizvorlagen_ablauf(self):
        """Ben (15.12.2026): Ablauf-Themen ohne Notizen; Eröffnung/Abschluss mit fester Textvorlage nach ISO/IEC 17021-1."""
        from app import eigennotizen, notizvorlagen, config as cfgm
        self.assertEqual(notizvorlagen.art("Eröffnungsbesprechung"), "eroeffnung")
        self.assertEqual(notizvorlagen.art("Vorgespräch; Eröffnungsgespräch"), "eroeffnung")
        self.assertEqual(notizvorlagen.art("Vorbereitung der Abschlussbesprechung"), "")
        self.assertEqual(notizvorlagen.art("Tagesabschlussgespräch"), "")
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Vorlage GmbH", "Standard1": "ISO 27001", "Auditart1": "Überwachungsaudit",
                                       "Auditleiter": "Max Prüfer", "Sprache": "Deutsch", "Von": "2027-05-03", "Bis": "2027-05-03"})
        eigennotizen._neu(aid, "audittag", {"datum": "2027-05-03", "stufe1": False, "beginn": "09:00", "zeilen": [
            {"prozess": "Vorgespräch", "dauer": 15, "auditor": "MP"},
            {"prozess": "Eröffnungsgespräch", "dauer": 30, "auditor": "MP"},
            {"prozess": "Kontext und ISMS", "dauer": 60, "auditor": "MP"},
            {"prozess": "Abschlussgespräch", "dauer": 30, "auditor": "MP"}]})
        sd = audits.get_audit(aid)["stammdaten"]
        ss = {s["thema"]: s for s in eigennotizen.sessions(aid, sd)[1:]}
        self.assertTrue(ss["Vorgespräch"]["ablauf"])
        self.assertFalse(ss["Kontext und ISMS"]["ablauf"])
        self.assertEqual(ss["Abschlussgespräch"]["vorlage"], "abschluss")
        t = ss["Eröffnungsgespräch"]["vorlage_text"]
        self.assertIn("ISO/IEC 17021-1, Abschnitt 9.4.2", t)
        self.assertIn("Vorlage GmbH", t)
        self.assertIn("Zertifizierungsstelle DQS", t)
        self.assertIn("Die Organisation hatte Gelegenheit, Fragen zu stellen und ihre Erwartungen an das Audit zu äußern.", t)
        self.assertIn("Zertifizierungslogos", t)   # DQS-Checkliste K5_T001
        self.assertNotIn("[DQS", t)
        tnc = notizvorlagen.text("eroeffnung", sd, "TNC")
        self.assertNotIn("Zertifizierungslogos", tnc)
        self.assertIn("16. Die Organisation hatte Gelegenheit, Fragen zu stellen.", tnc)   # A00F281: 16 Punkte
        self.assertNotIn("{", t)
        rows = planung.session_zeilen(aid, "x.docx", sd, auditor=None)
        besch = {r[0]: r[1] for r in rows}
        self.assertIn("9.4.7", besch["1.4"])
        self.assertNotIn("17021", besch["1.3"])
        # eigene Vorlage aus den Einstellungen
        cfgm.save({"notiz_vorlagen": {"abschluss": "Abschluss bei {Organisation} ({Auditteamleiter})."}})
        try:
            self.assertEqual(notizvorlagen.text("abschluss", sd, "DQS"), "Abschluss bei Vorlage GmbH (Max Prüfer).")
            self.assertIn("notiz_vorlagen", planung.einstellungen())
        finally:
            cfgm.save({"notiz_vorlagen": {}})

    def test_104_positive_aspekte_nur_ausdruecklich(self):
        """Ben (15.12.2026): positive Aspekte nur bei ausdrücklicher Nennung oder klar Besonderem."""
        from app import eigennotizen, ki
        liste = [{"einstufung": "Positive Feststellung", "sachverhalt": "Die Backups laufen.", "beleg": "Die Sicherung läuft jede Nacht."},
                 {"einstufung": "Positive Feststellung", "sachverhalt": "Awareness", "beleg": "Das nehmen wir als positiven Aspekt auf."},
                 {"einstufung": "Hinweis", "sachverhalt": "x", "beleg": "y"}]
        r = ki.positiv_filtern(liste)
        self.assertEqual([x["sachverhalt"] for x in r], ["Awareness", "x"])
        self.assertIn("ausdrücklich", ki.POSITIV_REGEL)
        einst = ["NC A (major)", "Verbesserungspotenzial (VP)", "Positive Feststellung", "Hinweis"]
        self.assertEqual(eigennotizen._keine_neue_positive("Positive Feststellung", [{"einstufung": "Hinweis"}, {"einstufung": "Verbesserungspotenzial (VP)"}], einst),
                         "Verbesserungspotenzial (VP)")
        self.assertEqual(eigennotizen._keine_neue_positive("Positive Feststellung", [{"einstufung": "Positive Feststellung"}], einst), "Positive Feststellung")
        gesehen = {}
        with mock.patch.object(ki, "frage", lambda s, p, z="", sc=None, b=None: (gesehen.update(p=p), {})[1]):
            ki.transkript_auswerten("Text", [], ["ISO 27001"], einst)
        self.assertIn(ki.POSITIV_REGEL, gesehen["p"])

    def test_105_audittrail(self):
        """Ben (15.12.2026): Reiter Audittrail – Fragen je Session nach Dauer, Recherche, Dokumentprüfung mit Fundstelle,
        abhaken/löschen/in Feststellung umwandeln."""
        from app import eigennotizen, audittrail, ki
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Trail GmbH", "Standard1": "ISO 27001", "Auditart1": "Überwachungsaudit",
                                       "Auditleiter": "Max Prüfer", "Von": "2027-05-03", "Bis": "2027-05-03"})
        eigennotizen._neu(aid, "audittag", {"datum": "2027-05-03", "stufe1": False, "beginn": "09:00", "zeilen": [
            {"prozess": "Eröffnungsgespräch", "dauer": 30, "auditor": "MP"},
            {"prozess": "Kontext und ISMS", "dauer": 90, "auditor": "MP"},
            {"prozess": "Pause", "dauer": 30},
            {"prozess": "Führungs- und Steuerungsprozess", "dauer": 60, "auditor": "MP"}]})
        sd = audits.get_audit(aid)["stammdaten"]
        ss = audittrail.sessions(aid, sd)
        self.assertEqual([s["thema"] for s in ss], ["Kontext und ISMS", "Führungs- und Steuerungsprozess"])
        self.assertEqual([s["anzahl"] for s in ss], [15, 10])
        aus = {"bereit": False, "anbieter": "", "text": "aus"}
        with mock.patch.object(ki, "status", return_value=aus), mock.patch.object(ki, "wahl", return_value="aus"):
            r = audittrail.erstellen(aid)
        self.assertEqual(r["fragen"], 25)
        D = audittrail.uebersicht(aid)
        f0 = D["fragen"][0]
        self.assertIn("Verstehen der Organisation", f0["frage"])
        audittrail.aendern(aid, "frage", f0["_id"], {"status": "besprochen"})
        audittrail.aendern(aid, "frage", D["fragen"][1]["_id"], {"status": "geloescht"})
        audittrail.frage_neu(aid, ss[0]["id"], "Eigene Frage?")
        with mock.patch.object(ki, "status", return_value=aus), mock.patch.object(ki, "wahl", return_value="aus"):
            audittrail.erstellen(aid)   # besprochene, gelöschte und eigene bleiben
        D = audittrail.uebersicht(aid)
        self.assertEqual(sum(1 for f in D["fragen"] if f["status"] == "besprochen"), 1)
        self.assertTrue(any(f["frage"] == "Eigene Frage?" for f in D["fragen"]))
        self.assertFalse(any(f["_id"] == D["fragen"][0]["_id"] and f["status"] == "geloescht" for f in D["fragen"]))
        # KI-Fragen und Recherche (Mock)
        def frage(system, prompt, zweck="", schema=None, bilder=None):
            if zweck == "audittrail_recherche":
                return {"profil": "Netzbetreiber.", "anlaesse": [{"thema": "Vorfall", "sachverhalt": "Ransomware 2026", "quelle": "Presse",
                                                                   "frage": "Wie wurde der Vorfall aufgearbeitet?", "session": ss[0]["nr"]}]}
            if zweck == "audittrail_fragen":
                self.assertIn("Ransomware", prompt)
                return {"fragen": [{"session": ss[0]["id"], "frage": "KI-Frage 1?", "bezug": "ISO 27001 4.1"}]}
            if zweck == "audittrail_dokumente":
                self.assertIn("[2] (S. 1)", prompt)
                self.assertIn("Notfallübung", prompt)
                return {"befunde": [
                    {"art": "offen", "titel": "Notfallübung offen", "beschreibung": "Übung geplant", "stellen": [9], "zitat": "Die Notfallübung ist für 2027 geplant",
                     "einstufung": "", "normbezug": "ISO 27001 A.5.30", "session": ss[1]["id"], "frage": "Wann findet die Übung statt?"},
                    {"art": "feststellung", "titel": "Positiv", "beschreibung": "", "stellen": [1], "zitat": "", "einstufung": "Positive Feststellung",
                     "normbezug": "", "session": "", "frage": ""},
                    {"art": "inkonsistenz", "titel": "Version", "beschreibung": "1.0 vs 2.0", "stellen": [1], "zitat": "Version 2.0",
                     "einstufung": "", "normbezug": "", "session": "allgemein", "frage": ""}]}
            return {}
        an = {"bereit": True, "anbieter": "lokal", "text": ""}
        with mock.patch.object(ki, "frage", frage), mock.patch.object(ki, "status", return_value=an), mock.patch.object(ki, "wahl", return_value="lokal"):
            r = audittrail.erstellen(aid)
            D = audittrail.uebersicht(aid)
            self.assertTrue(any(f["quelle"] == "recherche" and "Ransomware" in f["hinweis"] for f in D["fragen"]))
            self.assertTrue(any(f["frage"] == "KI-Frage 1?" for f in D["fragen"]))
            # Session 2 hatte keine KI-Antwort: Fragen aus der Vorlage
            self.assertTrue(any(f["session"] == ss[1]["id"] for f in D["fragen"]))
            # Dokument (PDF, synthetisch)
            import io, base64
            from pypdf import PdfWriter
            from app import vorjahr
            w = PdfWriter(); seite = w.add_blank_page(width=595, height=842); o = vorjahr._Ueberlagerung()
            y = 800
            for zeile in ["Informationssicherheitsleitlinie Version 1.0", "Geltungsbereich: Netzbetrieb",
                          "Die Notfallübung ist für 2027 geplant und wird noch festgelegt.", "Version 2.0 freigegeben"]:
                o.text(50, y, zeile, 10); y -= 40
            vorjahr._seite_anwenden(w, seite, o, None)
            buf = io.BytesIO(); w.write(buf)
            neu = audittrail.ablegen(aid, [{"name": "Leitlinie.pdf", "daten": base64.b64encode(buf.getvalue()).decode()}])["neu"]
            r = audittrail.pruefen(aid, neu[0])
        self.assertEqual(r["befunde"], 2)   # positive Feststellung fällt weg
        bs = {b["art"]: b for b in audittrail.uebersicht(aid)["befunde"]}
        self.assertEqual(bs["offen"]["seite"], 1)
        self.assertTrue(bs["offen"]["zitat_belegt"])
        st = audittrail.stellen(aid, neu[0])
        self.assertIn("Notfallübung", next(s["text"] for s in st if s["nr"] == bs["offen"]["nr"]))
        self.assertTrue(audittrail.seite_bild(aid, neu[0], 1, bs["offen"]["nr"]).startswith(b"\x89PNG"))
        # ohne KI: Stichwortsuche
        with mock.patch.object(ki, "status", return_value=aus):
            audittrail.aendern(aid, "befund", bs["inkonsistenz"]["_id"], {"status": "besprochen"})
            r = audittrail.pruefen(aid, neu[0])
        arten = [b["art"] for b in audittrail.uebersicht(aid)["befunde"]]
        self.assertIn("inkonsistenz", arten)   # Versionen 1.0/2.0 (abgehakte bleibt, neue lokale kommt dazu)
        self.assertIn("offen", arten)
        # in Feststellung umwandeln
        b = next(x for x in audittrail.uebersicht(aid)["befunde"] if x["art"] == "offen")
        res = audittrail.in_feststellung(None, aid, "befund", b["_id"], {"einstufung": "Verbesserungspotenzial (VP)",
                                                                       "sachverhalt": "Notfallübung nicht durchgeführt."}, server.post_item)
        fs = [x for x in planung._items(aid, "feststellung") if x["_id"] == res["feststellung_id"]]
        self.assertEqual(fs[0]["sachverhalt"], "Notfallübung nicht durchgeführt.")
        self.assertIn("Leitlinie.pdf", fs[0]["nachweis"])
        with self.assertRaises(audits.Fehler):
            audittrail.in_feststellung(None, aid, "befund", b["_id"], {"sachverhalt": "x"}, server.post_item)
        # „Alle Dokumente prüfen“ und „Alle validieren“: dasselbe Dokument zweimal → doppelte Befunde werden ausgeblendet
        # bytegleiche Datei wird nicht noch einmal abgelegt (Ben, 16.12.2026); inhaltsgleiche Kopie schon
        self.assertEqual(audittrail.ablegen(aid, [{"name": "Leitlinie (1).pdf", "daten": base64.b64encode(buf.getvalue()).decode()}])["doppelt"],
                         ["Leitlinie (1).pdf"])
        zweit = audittrail.ablegen(aid, [{"name": "Leitlinie Kopie.pdf", "daten": base64.b64encode(buf.getvalue() + b"\n%Kopie\n").decode()}])["neu"]
        with mock.patch.object(ki, "status", return_value=aus):
            r = audittrail.alle_pruefen(aid)   # bereinigt Dubletten gleich mit
        self.assertEqual(r["dokumente"], 2)
        alle = [b for b in audittrail._items(aid, "atbefund")]
        self.assertGreaterEqual(sum(1 for b in alle if b.get("dublette_von")), 2)
        vorher = len(audittrail.uebersicht(aid)["befunde"])
        v = audittrail.alle_validieren(aid)
        bs = audittrail.uebersicht(aid)["befunde"]
        self.assertEqual(len(bs), vorher - v["doppelt"])
        # Ben (16.12.2026): eine Kopie derselben Datei ist keine weitere Fundstelle
        self.assertFalse(any("Leitlinie Kopie" in f for b in bs for f in (b.get("auch_in") or [])))
        self.assertTrue(any(b["status"] == "feststellung" for b in bs))   # umgewandelte bleiben
        audittrail.dokument_loeschen(aid, zweit[0])
        audittrail.dokument_loeschen(aid, neu[0])
        self.assertFalse(audittrail.uebersicht(aid)["dokumente"])

    def test_106_dqs_prozesse(self):
        """Ben (15.12.2026): DQS „Managementsystem und seine Prozesse“ – Prozess-Tabellen konsolidieren (jeder Prozess einmal),
        Referenz 27001 / Absatz / 27019 / Absatz / IT-SiKat, vollständig, Export in die DQS-Datei."""
        import base64, io, zipfile
        from app import dqs_prozesse, dqs_zeitplan
        sv = dqs_prozesse.STANDARD_NAME["1b"]
        # synthetische Datei im Aufbau des DQS Audit-Managers (Blatt „Prozesse“ und „Prozess KPIs“, Datenüberprüfung)
        def datei(zeilen, std):
            from openpyxl import Workbook
            wb = Workbook(); ws = wb.active; ws.title = "Prozesse"; ws.append(dqs_prozesse.KOPF)
            for z in zeilen:
                ws.append(z)
            wb.create_sheet("Prozess KPIs").append(["Prozess", "KPI"])
            b = io.BytesIO(); wb.save(b)
            # Datenüberprüfung für Spalte D wie bei der DQS einsetzen
            zin = zipfile.ZipFile(io.BytesIO(b.getvalue())); out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as zo:
                for i in zin.infolist():
                    d = zin.read(i.filename)
                    if i.filename == "xl/worksheets/sheet1.xml":
                        d = d.decode().replace("</sheetData>", "</sheetData><dataValidations count=\"1\"><dataValidation type=\"list\" sqref=\"D2:D150\"><formula1>&quot;" + std + "&quot;</formula1></dataValidation></dataValidations>", 1).encode()
                    zo.writestr(i, d)
            return out.getvalue()
        a = datei([["P.01", "Steuerung der Informationssicherheit (Governance)", "Nein", sv, "A.5.01;A.5.02", "", "", ""],
                   ["P.05", "Physische Sicherheit", "Nein", sv, "A.7.01;A.7.02", "", "", ""]], sv)
        b = datei([["P.01", "Steuerung der Informationssicherheit (Governance)", "Nein", "ISO/IEC 27001:2022", "A.5.03", "GF", "", ""]], "ISO/IEC 27001:2022")
        self.assertTrue(dqs_prozesse.ist_prozesse("Prozesse_1.xlsx", a))
        self.assertFalse(dqs_zeitplan.ist_zeitplan("Prozesse_1.xlsx", a))
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Prozess GmbH", "Standard1": sv})
        r = dqs_prozesse.ablegen(aid, [{"name": "Prozesse_1b.xlsx", "daten": base64.b64encode(a).decode()},
                                       {"name": "Prozesse_27001.xlsx", "daten": base64.b64encode(b).decode()},
                                       {"name": "x.xlsx", "daten": base64.b64encode(b"kein zip").decode()}])
        self.assertEqual(r["abgelehnt"], ["x.xlsx"])
        D = dqs_prozesse.aufbauen(aid)
        self.assertEqual(D["haken"], {"iso27001": True, "1a": False, "1b": True})
        namen = [p["prozess"] for p in D["prozesse"]]
        self.assertEqual(namen.count("Steuerung der Informationssicherheit (Governance)"), 1)   # jeder Prozess genau einmal
        f = next(p for p in D["prozesse"] if p["prozess"] == "Steuerung der Informationssicherheit (Governance)")
        self.assertEqual(f["eigner"], "GF")
        self.assertTrue(f["referenz"].startswith("A.5.01;A.5.02;A.5.03"))
        self.assertEqual(D["standard"], sv)
        self.assertFalse(any(D["fehlend"].values()), D["fehlend"])   # vollständig
        alle = {c for p in D["prozesse"] for c in p["iso27001"]}
        self.assertTrue({"4.1", "8.2", "10.2", "A.8.34"} <= alle)
        self.assertEqual(len(D["prozesse"]), len(set(namen)))
        nrn = [p["nr"] for p in D["prozesse"]]
        # Kennungen der DQS bleiben; Ergänztes kommt in den Prozess des DQS-Prozessmodells (Ben, 18.12.2026: K01…, P01…)
        self.assertIn("P.01", nrn)
        self.assertIn("P.05", nrn)
        self.assertEqual(nrn[:4], ["K01", "K02", "K03", "K04"])
        self.assertFalse([n for n in nrn if n.startswith("E.")], nrn)
        self.assertNotIn("P01", nrn)   # „P.01“ ist schon P01
        self.assertEqual(sorted([{"nr": "E.01"}, {"nr": "P10"}, {"nr": "K2"}, {"nr": "P2"}], key=dqs_prozesse._nr_schluessel),
                         [{"nr": "K2"}, {"nr": "P2"}, {"nr": "P10"}, {"nr": "E.01"}])
        zeilen = f["referenz"].split("\n")
        self.assertGreaterEqual(len(zeilen), 2)
        # nur 27001: eine Zeile, Standard ISO 27001
        D = dqs_prozesse.aendern(aid, {"haken": {"iso27001": True, "1a": False, "1b": False}})
        self.assertNotIn("\n", next(p for p in D["prozesse"] if p["prozess"] == "Steuerung der Informationssicherheit (Governance)")["referenz"])
        self.assertEqual(D["abdeckung"]["iso27019"], 0)
        dqs_prozesse.aendern(aid, {"haken": {"iso27001": True, "1b": True}})
        # Angaben, eigener Prozess, Entfernen
        dqs_prozesse.aendern(aid, {"prozess": {"prozess": "Physische Sicherheit", "refdok": "Zutrittsrichtlinie", "referenz_eigen": "A.7.01"}})
        dqs_prozesse.aendern(aid, {"neu": "OT-Sicherheit"})
        D = dqs_prozesse.aendern(aid, {"entfernen": "Steuerung der Informationssicherheit (Governance)"})
        ps = {p["prozess"]: p for p in D["prozesse"]}
        self.assertNotIn("Steuerung der Informationssicherheit (Governance)", ps)
        self.assertEqual(ps["Physische Sicherheit"]["referenz"], "A.7.01")
        self.assertIn("OT-Sicherheit", ps)
        self.assertFalse(D["fehlend"]["iso27001"])   # A.5.1 … kommen über die Themenliste in einen anderen Prozess
        D = dqs_prozesse.aendern(aid, {"wiederherstellen": True})
        self.assertIn("Steuerung der Informationssicherheit (Governance)", [p["prozess"] for p in D["prozesse"]])
        with mock.patch.object(audits, "open_path"):
            e = dqs_prozesse.exportieren(aid)
        self.assertTrue(e["aus_vorlage"])
        roh = Path(e["pfad"]).read_bytes()
        rueck = dqs_prozesse.lesen(roh)
        self.assertEqual(len(rueck["zeilen"]), e["prozesse"])
        self.assertEqual(rueck["standards"], [sv])
        with zipfile.ZipFile(io.BytesIO(roh)) as z:
            self.assertIn("Prozess KPIs", dqs_zeitplan._blaetter(z))

    def test_107_logo_zertifikatsbestellung(self):
        """Ben (15.12.2026): Logo der Organisation für die TNC-Zertifikatsbestellung im Auditordner ablegen."""
        import base64
        from app import logo
        aid = new_confirmed()
        with self.assertRaises(audits.Fehler):
            logo.ablegen(aid, [{"name": "logo.png", "daten": ""}])
        audits.create_audit_folder(aid)
        r = logo.ablegen(aid, [{"name": "firmenlogo.png", "daten": base64.b64encode(b"\x89PNG1").decode()},
                               {"name": "firmenlogo.png", "daten": base64.b64encode(b"\x89PNG2").decode()},
                               {"name": "notiz.docx", "daten": ""}])
        self.assertEqual(r["abgelehnt"], ["notiz.docx"])
        self.assertEqual(len(r["neu"]), 2)
        self.assertTrue(r["neu"][0].startswith("Logo_") and r["neu"][0] != r["neu"][1])   # nie überschrieben
        self.assertEqual([x["name"] for x in logo.liste(aid)], sorted(r["neu"]))
        res = server.get_logo(None, {}, {}, aid, r["neu"][0].replace(" ", "%20"))
        self.assertEqual(res[1], b"\x89PNG1")
        with self.assertRaises(audits.Fehler):
            logo.pfad(aid, "../audit.json")


    def test_108_dqs_prozesse_varianten_1a_1b(self):
        """Ben (15.12.2026): Prozess-Tabellen für § 11 Abs. 1a und 1b (K01…, P01…, Sonderzeilen) – Kennungen bleiben,
        Sonderzeilen nur bei ihrer Variante, Spalte „Anforderungen“ aus der gewählten Variante, Unterabschnitte wie 7.5.3 bleiben."""
        import base64, io
        from openpyxl import Workbook
        from app import dqs_prozesse

        def datei(zeilen):
            wb = Workbook(); ws = wb.active; ws.title = "Prozesse"; ws.append(dqs_prozesse.KOPF)
            for z in zeilen:
                ws.append(z)
            b = io.BytesIO(); wb.save(b)
            return b.getvalue()

        def zeilen(v, sonder):
            h = f"Katalog Abs. {v}"
            return [["K01", "Kontext und ISMS", "Nein", "ISO 27001:2022", "4.1;4.2", "", "", "Gesetz; " + h],
                    ["P01", "Steuerung (Test)", "Nein", "ISO 27001:2022", "A.5.01;A.5.02", "", "", h],
                    sonder + ["Nein", "ISO 27001:2022", "7.5.3;A.7.01", "", "", h]]
        a = datei(zeilen("1a", ["S1", "Betriebsstätten Test"]))
        b = datei(zeilen("1b", ["EA", "Erzeugungsanlage Test"]))
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Varianten GmbH"})
        dqs_prozesse.ablegen(aid, [{"name": "Prozesse_1a.xlsx", "daten": base64.b64encode(a).decode()},
                                   {"name": "Prozesse_1b.xlsx", "daten": base64.b64encode(b).decode()}])
        D = dqs_prozesse.aendern(aid, {"haken": {"iso27001": True, "1b": True}})
        ps = {p["nr"]: p for p in D["prozesse"]}
        self.assertIn("EA", ps)
        self.assertNotIn("S1", ps)   # Sonderzeile der nicht gewählten Variante entfällt
        self.assertEqual([p["nr"] for p in D["prozesse"]].count("K01"), 1)
        self.assertEqual(ps["K01"]["anforderungen"], "Gesetz; Katalog Abs. 1b")
        self.assertTrue(ps["EA"]["referenz"].startswith("7.5.3;A.7.01"), ps["EA"]["referenz"])
        self.assertFalse(any(D["fehlend"].values()), D["fehlend"])
        self.assertFalse([p for p in D["prozesse"] if p["prozess"] == "Kontext und ISMS" and p["nr"] != "K01"])
        D = dqs_prozesse.aendern(aid, {"haken": {"iso27001": True, "1a": True}})
        ps = {p["nr"]: p for p in D["prozesse"]}
        self.assertIn("S1", ps)
        self.assertNotIn("EA", ps)
        self.assertEqual(ps["K01"]["anforderungen"], "Gesetz; Katalog Abs. 1a")
        D = dqs_prozesse.aendern(aid, {"haken": {"iso27001": True}})
        nrn = [p["nr"] for p in D["prozesse"]]
        self.assertFalse({"S1", "EA"} & set(nrn))
        self.assertEqual(nrn[:2], ["K01", "K02"])   # ergänzt nach DQS-Prozessmodell
        self.assertEqual(nrn.count("P01"), 1)
        self.assertFalse([n for n in nrn if n.startswith("E.")], nrn)

    def test_109_dqs_teilnehmerliste_cf151(self):
        """Ben (16.12.2026): DQS-Teilnehmerliste CF151 (PDF ohne Formularfelder) aus Stammdaten und Teilnehmern ausfüllen."""
        import hashlib, io
        import pdfplumber
        from pypdf import PdfWriter
        from app import dqs_teilnehmer, eigennotizen, vorjahr
        # synthetische Vorlage im Aufbau der DQS-Liste: Beschriftungen, leere Felder als Leerzeichen
        w = PdfWriter(); seite = w.add_blank_page(width=595, height=842); o = vorjahr._Ueberlagerung()
        o.text(62, 740, "Company name / Unternehmensname"); o.text(253, 740, "\xa0\xa0\xa0\xa0\xa0")
        o.text(62, 720, "Ref. No. / AZ"); o.text(253, 720, "\xa0\xa0\xa0\xa0\xa0")
        o.text(62, 700, "Date / Datum"); o.text(253, 700, "\xa0\xa0\xa0\xa0\xa0")
        o.text(62, 660, "Name, Title /"); o.text(218, 660, "Position /"); o.text(353, 660, "Opening meeting")
        for i in range(4):   # Tabellenlinien: Kopf und 3 Zeilen
            o.ops.append(b"0 0 0 RG 0.5 w 60 %.1f m 540 %.1f l S" % (645 - 32 * i, 645 - 32 * i))
        o.text(62, 500, "or signature / oder Unterschrift")
        vorjahr._seite_anwenden(w, seite, o, None)
        b = io.BytesIO(); w.write(b)
        tpl = Path(audits.cfg()["vorlagen_ordner"]) / "DQS"
        tpl.mkdir(exist_ok=True)
        (tpl / "CF151_List of participants_Teilnehmerliste.pdf").write_bytes(b.getvalue())
        self.addCleanup((tpl / "CF151_List of participants_Teilnehmerliste.pdf").unlink)
        self.assertTrue(dqs_teilnehmer.ist_cf151("CF151_List of participants_Teilnehmerliste.pdf"))
        aid = audits.create_draft("DQS")["id"]
        self.assertIn("CF151_List of participants_Teilnehmerliste.pdf", [t["name"] for t in audits.templates_for_audit(aid)["vorlagen"]])
        audits.set_selection(aid, "CF151_List of participants_Teilnehmerliste.pdf", True)
        audits.update_stammdaten(aid, {"Organisation": "Liste GmbH", "Strasse": "Hauptstr. 1", "PLZ": "12345", "Ort": "Musterstadt",
                                       "Standard1": "ISO 27001", "Stand1": "2022", "Auditart1": "Zertifizierungsaudit",
                                       "Auditleiter": "Ben Prüfer", "Von": "2027-03-01", "Bis": "2027-03-02", "DQSAZ": "AZ-9"})
        audits.confirm(aid)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        for n in ("Anna A", "Bernd B", "Carla C"):
            eigennotizen._neu(aid, "teilnehmer", {"name": n, "funktion": "ISB"})
        r = dqs_teilnehmer.ausfuellen(aid)
        self.assertEqual(r["teilnehmer"], 3)
        self.assertIn("Carla C", r["hinweise"][0])          # 4 Teilnehmer, 3 Zeilen
        ziel = folder / "CF151_List of participants_Teilnehmerliste.pdf"
        with pdfplumber.open(ziel) as pdf:
            text = pdf.pages[0].extract_text()
        for t in ("Liste GmbH", "AZ-9", "01.03.2027 – 02.03.2027", "Ben Prüfer", "Auditor", "Anna A", "Bernd B"):
            self.assertIn(t, text)
        self.assertEqual((tpl / "CF151_List of participants_Teilnehmerliste.pdf").read_bytes(), b.getvalue())   # Vorlage unverändert
        self.assertTrue(dqs_teilnehmer.ausfuellen(aid).get("unveraendert"))
        ziel.write_bytes(ziel.read_bytes() + b"%unterschrieben")   # außerhalb der App geändert
        r = dqs_teilnehmer.ausfuellen(aid)
        self.assertTrue(r.get("geaendert"))
        self.assertTrue(ziel.read_bytes().endswith(b"%unterschrieben"))
        r = dqs_teilnehmer.ausfuellen(aid, ersetzen=True)
        self.assertFalse(ziel.read_bytes().endswith(b"%unterschrieben"))
        self.assertTrue(list((folder / audits.MANAGED_DIR / "sicherungen").rglob("CF151*.pdf")))

    def test_109b_dqs_teilnehmerliste_im_reiter(self):
        """Ben (20.12.2026): CF151 im Reiter Teilnehmer anzeigen und dort ausfüllen (Kopf, Kästchen, Bestätigung)."""
        import io
        import pdfplumber
        from pypdf import PdfWriter
        from app import dqs_teilnehmer, eigennotizen, vorjahr
        w = PdfWriter(); seite = w.add_blank_page(width=595, height=842); o = vorjahr._Ueberlagerung()
        o.text(62, 740, "Company name / Unternehmensname"); o.text(253, 740, "\xa0\xa0\xa0\xa0\xa0")
        o.text(62, 720, "Ref. No. / AZ"); o.text(253, 720, "\xa0\xa0\xa0\xa0\xa0")
        o.text(62, 700, "Date / Datum"); o.text(253, 700, "\xa0\xa0\xa0\xa0\xa0")
        o.text(62, 660, "Name, Title /"); o.text(218, 660, "Position /"); o.text(353, 660, "Opening meeting"); o.text(466, 660, "Closing meeting")
        for i in range(4):
            o.ops.append(b"0 0 0 RG 0.5 w 60 %.1f m 540 %.1f l S" % (645 - 32 * i, 645 - 32 * i))
        for i in range(3):   # Kästchen je Zeile
            for x in (354, 467):
                o.ops.append(b"0 0 0 RG 0.5 w %.1f %.1f 10 10 re S" % (x, 645 - 32 * i - 22))
        o.text(62, 500, "or signature / oder Unterschrift")
        o.text(62, 470, "Berechtigte Person:"); o.text(204, 470, "\xa0\xa0\xa0\xa0\xa0")
        o.text(317, 470, "Bemerkung:"); o.text(388, 470, "\xa0\xa0\xa0\xa0\xa0")
        vorjahr._seite_anwenden(w, seite, o, None)
        b = io.BytesIO(); w.write(b)
        tpl = Path(audits.cfg()["vorlagen_ordner"]) / "DQS"
        tpl.mkdir(exist_ok=True)
        (tpl / "CF151_List of participants_Teilnehmerliste.pdf").write_bytes(b.getvalue())
        self.addCleanup((tpl / "CF151_List of participants_Teilnehmerliste.pdf").unlink)
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Reiter GmbH", "Strasse": "Hauptstr. 1", "PLZ": "12345", "Ort": "Musterstadt",
                                       "Standard1": "ISO 27001", "Stand1": "2022", "Auditart1": "Zertifizierungsaudit",
                                       "Auditleiter": "Ben Prüfer", "Von": "2027-03-01", "Bis": "2027-03-01", "DQSAZ": "AZ-7"})
        v = dqs_teilnehmer.ansicht(aid)   # vor dem Anlegen: Anzeige ohne Auditordner, Vorschau aus der Vorlage
        self.assertEqual(v["plaetze"], 3)
        self.assertFalse(v["ordner"])
        self.assertEqual(v["kopf_auto"]["firma"], "Reiter GmbH")
        self.assertEqual([z["name"] for z in v["zeilen"]], ["Ben Prüfer"])
        with pdfplumber.open(io.BytesIO(dqs_teilnehmer.pdf(aid))) as pdf:
            self.assertIn("Reiter GmbH", pdf.pages[0].extract_text())
        audits.set_selection(aid, "CF151_List of participants_Teilnehmerliste.pdf", True)
        audits.confirm(aid)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        eigennotizen._neu(aid, "teilnehmer", {"name": "Anna A", "funktion": "ISB", "eroeffnung": True})
        dqs_teilnehmer.team_haken(aid, "Ben Prüfer", "abschluss", True)
        dqs_teilnehmer.kopf_setzen(aid, {"az": "AZ-8", "person": "Dr. Kunde", "bemerkung": "alles gut"})
        v = dqs_teilnehmer.ansicht(aid)
        self.assertTrue(v["ordner"])
        self.assertTrue(v["zeilen"][0]["abschluss"])
        self.assertTrue(v["zeilen"][1]["eroeffnung"])
        r = dqs_teilnehmer.ausfuellen(aid)
        self.assertEqual(r["teilnehmer"], 2)
        with pdfplumber.open(folder / "CF151_List of participants_Teilnehmerliste.pdf") as pdf:
            seite = pdf.pages[0]
            text = seite.extract_text()
            kreuze = [c for c in seite.chars if c["text"] == "X"]
        for t in ("AZ-8", "Dr. Kunde", "alles gut", "Anna A", "01.03.2027"):
            self.assertIn(t, text)
        self.assertNotIn("AZ-7", text)
        self.assertEqual(len(kreuze), 2)
        self.assertGreater(min(c["x0"] for c in kreuze), 350)
        self.assertFalse(dqs_teilnehmer.ansicht(aid)["geaendert"])
        dqs_teilnehmer.kopf_setzen(aid, {"az": ""})   # leer = wieder aus den Stammdaten
        self.assertFalse(dqs_teilnehmer.ausfuellen(aid).get("unveraendert"))
        with pdfplumber.open(folder / "CF151_List of participants_Teilnehmerliste.pdf") as pdf:
            self.assertIn("AZ-7", pdf.pages[0].extract_text())

    def test_109c_erzeugte_dokumente_als_reiter(self):
        """Ben (20.12.2026): Per Knopf erzeugte Dokumente erscheinen danach unten in der Reihe „Dokumente“."""
        import io
        import openpyxl
        from pypdf import PdfWriter
        from app import dqs_teilnehmer, erzeugt, vorjahr
        w = PdfWriter(); seite = w.add_blank_page(width=595, height=842); o = vorjahr._Ueberlagerung()
        o.text(62, 740, "Company name / Unternehmensname"); o.text(62, 720, "Ref. No. / AZ"); o.text(62, 700, "Date / Datum")
        o.text(62, 660, "Name, Title /"); o.text(218, 660, "Position /"); o.text(353, 660, "Opening meeting")
        for i in range(3):
            o.ops.append(b"0 0 0 RG 0.5 w 60 %.1f m 540 %.1f l S" % (645 - 32 * i, 645 - 32 * i))
        o.text(62, 500, "or signature / oder Unterschrift")
        vorjahr._seite_anwenden(w, seite, o, None)
        b = io.BytesIO(); w.write(b)
        tpl = Path(audits.cfg()["vorlagen_ordner"]) / "DQS"
        tpl.mkdir(exist_ok=True)
        (tpl / "CF151_List of participants_Teilnehmerliste.pdf").write_bytes(b.getvalue())
        self.addCleanup((tpl / "CF151_List of participants_Teilnehmerliste.pdf").unlink)
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Reihe GmbH", "Strasse": "Hauptstr. 1", "PLZ": "12345", "Ort": "Musterstadt",
                                       "Standard1": "ISO 27001", "Stand1": "2022", "Auditart1": "Zertifizierungsaudit",
                                       "Auditleiter": "Ben Prüfer", "Von": "2027-03-01", "Bis": "2027-03-01", "DQSAZ": "AZ-5"})
        audits.confirm(aid)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        vorher = erzeugt.liste(aid)   # DQS: Reiter immer da (zum Erzeugen), aber noch ohne Datei
        self.assertEqual([x["key"] for x in vorher], list(erzeugt.DQS_IMMER))
        self.assertEqual({x["anzahl"] for x in vorher}, {0})
        self.assertTrue(dqs_teilnehmer.ausfuellen(aid, nur_vorhanden=True).get("fehlt"))   # Nachziehen legt nichts an
        dqs_teilnehmer.ausfuellen(aid)
        wb = openpyxl.Workbook(); wb.active.append(["Datum", "Beginn"]); wb.active.append(["01.03.2027", "09:00"])
        wb.save(folder / "Auditzeitplan_DQS-Import_Reihe GmbH.xlsx")
        (folder / "unterschriebene Dokumente").mkdir()
        (folder / "unterschriebene Dokumente" / "A.pdf").write_bytes(b.getvalue())
        (folder / "unterschriebene Dokumente" / "B.pdf").write_bytes(b.getvalue())
        l = {x["key"]: x for x in erzeugt.liste(aid)}
        self.assertEqual(set(l), set(erzeugt.DQS_IMMER) | {"unterschriften"})
        self.assertEqual((l["cf151"]["anzahl"], l["dqszeitplan"]["anzahl"], l["dqsprozesse"]["anzahl"]), (1, 1, 0))
        self.assertEqual(l["cf151"]["blatt"], "teilnehmer")
        self.assertEqual(l["unterschriften"]["anzahl"], 2)
        ans = erzeugt.excel_ansicht(aid, "dqszeitplan")
        self.assertEqual(ans["blaetter"][0]["zeilen"][1], ["01.03.2027", "09:00"])
        daten, typ = erzeugt.datei(aid, "unterschriften", "B.pdf")
        self.assertEqual(typ, "application/pdf")
        with self.assertRaises(audits.Fehler):
            erzeugt.datei(aid, "unterschriften", "../A00F200.docx")
        with self.assertRaises(audits.Fehler):
            erzeugt.datei(aid, "dqsprozesse")

    def test_110_dqs_reisekostenaufstellung(self):
        """Ben (16.12.2026): Auditabrechnung auch bei DQS – Vorlage S5_F050 aus dem DQS-Vorlagenordner, ausgefüllt im Auditordner."""
        import io
        from unittest import mock
        import openpyxl
        from app import abrechnung, eigennotizen
        config.save({"ich": "Ben Prüfer", "dqs_reisekosten": {}})
        self.addCleanup(config.save, {"ich": "", "dqs_reisekosten": {}})
        wb = openpyxl.Workbook(); ws = wb.active; ws.title = "RK-Aufstellung"
        ws["A5"], ws["C5"], ws["C3"] = "Name of traveler / des Reisenden", "Max Mustermann", 123456
        ws["H12"], ws["A20"], ws["C20"], ws["H43"] = "=C12*0.55", 0, "Parken", "=SUM(H12:H42)"
        wb.create_sheet("Drop Down")
        b = io.BytesIO(); wb.save(b)
        tpl = Path(audits.cfg()["vorlagen_ordner"]) / "DQS"
        tpl.mkdir(exist_ok=True)
        vorlage = tpl / "S5_F050_Reisekosten-Aufstellung externe Auditoren.xlsx"
        vorlage.write_bytes(b.getvalue())
        self.addCleanup(vorlage.unlink)
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Reise GmbH", "Strasse": "Hauptstr. 1", "PLZ": "12345", "Ort": "Musterstadt",
                                       "Standard1": "ISO 27001", "Stand1": "2022", "Auditart1": "Zertifizierungsaudit",
                                       "Auditleiter": "Ben Prüfer", "Von": "2027-03-01", "Bis": "2027-03-02", "DQSAZ": "AZ-5"})
        audits.confirm(aid)
        folder = Path(audits.create_audit_folder(aid)["ordner"])
        self.assertEqual(abrechnung.vorlage_pfad(aid), vorlage)
        eigennotizen._neu(aid, "reise", {"auditor": "Ben Prüfer", "datum": "2027-03-01", "start": "Bielefeld", "ziel": "Musterstadt",
                                         "km": 100, "fahrzeit_min": 60, "strecke_km": 100, "reisezeit_h": 1.0, "hin_rueck": True})
        for d in ({"kategorie": "Hotel", "netto": 100.0, "mwst": 7.0, "name": "Hotel.pdf"},
                  {"kategorie": "Taxi", "netto": 20.0, "mwst": 3.8, "name": "Taxi.pdf"},
                  {"kategorie": "Bahn", "netto": 40.0, "mwst": 2.8, "name": "DB.pdf"},
                  {"kategorie": "Verpflegung", "netto": 9.0, "mwst": 1.71, "name": "Essen.pdf"}):
            eigennotizen._neu(aid, "beleg", {"auditor": "Ben Prüfer", "datum": "2027-03-01", "pfad": "/x", **d})
        with mock.patch.object(audits, "open_path"):
            r = abrechnung.excel_erzeugen(aid)
        ziel = Path(r["datei"])
        self.assertEqual(ziel.parent, folder)   # im Kunden-/Auditordner
        self.assertEqual(ziel.name, "Reisekostenaufstellung - Reise GmbH.xlsx")
        self.assertEqual(r["stelle"], "DQS")
        self.assertTrue(any("Auditoren-Nr." in h for h in r["hinweise"]))
        ws = openpyxl.load_workbook(ziel)["RK-Aufstellung"]
        self.assertEqual((ws["C2"].value, ws["C5"].value, ws["F6"].value, ws["C3"].value), ("AZ-5", "Ben Prüfer", "Reise GmbH", None))
        self.assertEqual((ws["C12"].value, ws["C15"].value, ws["C14"].value), (200, 2, 40))
        self.assertEqual((ws["A20"].value, ws["B20"].value, ws["C20"].value, ws["D20"].value), (107, 0.07, "Hotel (accomodation / Zimmer)", 1))
        self.assertEqual((ws["C21"].value, ws["A21"].value), ("Taxi 19% (>50km)", 23.8))
        self.assertIsNone(ws["C22"].value)   # Bahn oben, Verpflegung nicht
        self.assertEqual(ws["H43"].value, "=SUM(H12:H42)")   # Formeln bleiben
        # Auditoren-Nr. einmal eintragen → gilt für alle DQS-Audits
        abrechnung.zelle_aendern(aid, "C3", "4711")
        self.assertEqual(config.load()["dqs_reisekosten"]["C3"], "4711")
        self.assertEqual(abrechnung.excel_werte_dqs(aid)["werte"]["C3"], "4711")

    def test_111_audittrail_zuordnung_nach_normbezug(self):
        """Ben (16.12.2026): Befund mit Normbezug 9.1 gehört in die Session mit 9.1 (Leistungsbewertung), nicht in „Kontext und ISMS“;
        gleiche Datei wird nicht zweimal abgelegt."""
        import base64
        from unittest import mock
        from app import audittrail, eigennotizen
        ss = [{"id": "k", "nr": "1", "thema": "Kontext und ISMS", "norm": "ISO 27001 4.1, 4.2, 6.3, 7.5, 8.1", "stufe1": False},
              {"id": "l", "nr": "2", "thema": "Leistungsbewertung und Verbesserung", "norm": "ISO 27001 9.1, 9.2, 9.3, 10.1, 10.2", "stufe1": False},
              {"id": "z", "nr": "3", "thema": "Zugang", "norm_roh": {"ISO 27001": ["A.5.15", "A.8.5"]}, "norm": "", "stufe1": False}]
        self.assertEqual(audittrail.session_nach_norm({"normbezug": "ISO 27001, 9.1"}, ss, "k"), "l")
        self.assertEqual(audittrail.session_nach_norm({"normbezug": "ISO 27001 Kap. 10.2"}, ss, "k"), "l")
        self.assertEqual(audittrail.session_nach_norm({"normbezug": "ISO 27001 Kap. 7.5.3"}, ss, "k"), "k")   # passt schon
        self.assertEqual(audittrail.session_nach_norm({"normbezug": "A.5.15"}, ss, "allgemein"), "z")
        self.assertEqual(audittrail.session_nach_norm({"normbezug": "BSI-Gesetz"}, ss, "k"), "k")        # ohne Kapitel bleibt sie
        aid = new_confirmed()
        iid = eigennotizen._neu(aid, "atbefund", {"art": "offen", "titel": "Messgrößen", "normbezug": "ISO 27001 Kap. 9.1",
                                                  "session": "k", "status": "offen", "dokument": 1})
        with mock.patch.object(audittrail, "sessions", return_value=ss):
            audittrail.uebersicht(aid)
        b = eigennotizen._eintrag(aid, iid, "atbefund")
        self.assertEqual((b["session"], b["session_vorher"]), ("l", "k"))
        roh = base64.b64encode(b"Richtlinie Version 1").decode()
        r = audittrail.ablegen(aid, [{"name": "a.txt", "daten": roh}])
        r2 = audittrail.ablegen(aid, [{"name": "a (1).txt", "daten": roh}])
        self.assertEqual((len(r["neu"]), r2["neu"], r2["doppelt"]), (1, [], ["a (1).txt"]))

    def test_112_audittrail_zuordnung_streng_und_zeitslot(self):
        """Ben (16.12.2026): nur Sessions, deren Controls den Normbezug abdecken (6.1 ≠ 6.3, 6.1.3 → 6.1); offene Punkte aus
        vergangenen Sessions wandern in kommende passende Sessions, sonst in die Abschlussbesprechung."""
        from datetime import datetime
        from unittest import mock
        from app import audittrail, eigennotizen
        ss = [{"id": "k", "nr": "3.3", "thema": "Kontext und ISMS", "norm": "ISO 27001 4.1, 4.2, 4.3, 4.4, 6.3, 7.5, 8.1",
               "datum": "2026-12-16", "zeit": "09:30 - 11:00"},
              {"id": "r", "nr": "4.2", "thema": "Risikomanagement", "norm": "ISO 27001:2022 6.1; 8.2; 8.3; A.5.09",
               "datum": "2026-12-17", "zeit": "09:00 - 12:00"},
              {"id": "l1", "nr": "3.7", "thema": "Leistungsbewertung", "norm": "ISO 27001 9.1, 9.2",
               "datum": "2026-12-16", "zeit": "14:00 - 15:30"},
              {"id": "l2", "nr": "5.3", "thema": "Leistungsbewertung II", "norm": "ISO 27001 9.1",
               "datum": "2026-12-18", "zeit": "09:00 - 10:00"},
              {"id": "x", "nr": "3.4", "thema": "Nur SoA", "norm": "ISO 27001 6.1.3", "datum": "2026-12-16", "zeit": "11:00 - 12:00"}]
        ab = [{"id": "abs", "nr": "5.8", "thema": "Abschlussbesprechung", "datum": "2026-12-18", "zeit": "15:45 - 16:15", "vorlage": "abschluss"}]
        n = audittrail.session_nach_norm
        self.assertEqual(n({"normbezug": "ISO 27001 Kap. 6.1"}, ss, "k"), "r")            # 6.1 ≠ 6.3, nicht 6.1.3
        self.assertEqual(n({"normbezug": "ISO/IEC 27001 Kap. 6.1.3"}, ss, "k"), "x")      # 6.1.3 passt zu 6.1.3 und 6.1: frühere Session
        self.assertEqual(n({"normbezug": "ISO/IEC 27001 Kap. 6.1.3"}, ss[:4], "k"), "r")  # 6.1.3 gehört zu 6.1
        self.assertEqual(n({"normbezug": "ISO 27001 Kap. 8.1"}, ss, "k"), "k")
        self.assertEqual(n({"normbezug": "ISO 27001 Kap. 5.1"}, ss, "k"), "allgemein")    # keine Session deckt 5.1 ab
        frueh, spaet, ende = datetime(2026, 12, 16, 10, 0), datetime(2026, 12, 16, 16, 0), datetime(2026, 12, 19, 9, 0)
        self.assertEqual(n({"normbezug": "Kap. 8.1"}, ss, "k", frueh, ab), "k")           # Slot läuft noch
        self.assertEqual(n({"normbezug": "Kap. 8.1"}, ss, "k", spaet, ab), "abs")         # nichts Passendes mehr → Abschluss
        self.assertEqual(n({"normbezug": "Kap. 9.1"}, ss, "l1", spaet, ab), "l2")         # weiter in die nächste 9.1-Session
        self.assertEqual(n({"normbezug": "Kap. 9.1", "status": "besprochen"}, ss, "l1", spaet, ab), "l1")
        self.assertEqual(n({"normbezug": ""}, ss, "k", spaet, ab), "abs")                 # ohne Norm, Slot vorbei
        self.assertEqual(n({"normbezug": "Kap. 8.1"}, ss, "abs", ende, ab), "abs")        # bleibt am Ende in der Abschlussbesprechung
        aid = new_confirmed()
        i1 = eigennotizen._neu(aid, "atbefund", {"art": "offen", "titel": "Risikobehandlung", "normbezug": "ISO 27001 Kap. 6.1",
                                                 "session": "k", "status": "offen", "dokument": 1, "zuordnung_v": 1})
        i2 = eigennotizen._neu(aid, "atbefund", {"art": "offen", "titel": "Hotfixes", "normbezug": "ISO 27001 Kap. 8.1",
                                                 "session": "k", "status": "offen", "dokument": 1, "zuordnung_v": 1})

        class Uhr(datetime):
            jetzt = frueh
            @classmethod
            def now(cls, tz=None):
                return cls.jetzt
        with mock.patch.object(audittrail, "sessions", return_value=ss), \
                mock.patch.object(audittrail, "abschluss_sessions", return_value=ab), mock.patch.object(audittrail, "datetime", Uhr):
            d = audittrail.uebersicht(aid)
            self.assertEqual([eigennotizen._eintrag(aid, i, "atbefund")["session"] for i in (i1, i2)], ["r", "k"])
            self.assertTrue(any(s.get("abschluss") and s["id"] == "abs" for s in d["sessions"]))
            Uhr.jetzt = spaet
            audittrail.uebersicht(aid)
            self.assertEqual([eigennotizen._eintrag(aid, i, "atbefund")["session"] for i in (i1, i2)], ["r", "abs"])

    def test_113_audittrail_normpunkt_ermitteln(self):
        """Ben (16.12.2026): Prüfpunkte ohne Normbezug bekommen den am besten zutreffenden Normpunkt und damit die richtige Session."""
        from unittest import mock
        from app import audittrail, eigennotizen
        ss = [{"id": "k", "nr": "3.3", "thema": "Kontext und ISMS", "norm": "ISO 27001 4.1, 4.3, 6.3, 7.5, 8.1"},
              {"id": "r", "nr": "4.2", "thema": "Risikomanagement", "norm": "ISO 27001 6.1; 8.2; 8.3"},
              {"id": "l", "nr": "3.7", "thema": "Leistungsbewertung", "norm": "ISO 27001 9.1, 9.2"}]
        e = audittrail.norm_ermitteln
        self.assertEqual(e({"titel": "Unvollständige Risikobehandlung", "beschreibung": "Ein Plan zur Risikobehandlung fehlt.",
                            "dokument_name": "2026-07-23_a5.35_bericht.pdf"}, ss), "ISO 27001 6.1")
        self.assertEqual(e({"titel": "Offener Punkt", "beschreibung": "Stand offen.", "dokument_name": "2026-12-10_kap9.1_kennzahlen.pdf"}, ss),
                         "ISO 27001 9.1")
        self.assertEqual(e({"titel": "Kennzahl laut Kap. 9.1 fehlt"}, ss), "ISO 27001 9.1")
        aid = new_confirmed()
        i = eigennotizen._neu(aid, "atbefund", {"art": "offen", "titel": "Archivierung", "beschreibung": "Regel zur Archivierung unklar.",
                                                "normbezug": "", "session": "l", "status": "offen", "dokument": 1, "zuordnung_v": 2})
        with mock.patch.object(audittrail, "sessions", return_value=ss), mock.patch.object(audittrail, "abschluss_sessions", return_value=[]):
            audittrail.uebersicht(aid)
        b = eigennotizen._eintrag(aid, i, "atbefund")
        self.assertEqual((b["normbezug"], b["normbezug_auto"], b["session"]), ("ISO 27001 7.5", True, "k"))

    def test_114_reise_gleiche_strecke_gleiches_ergebnis_und_hin_rueck_getrennt(self):
        """Ben (16.12.2026): gleiche Strecke (auch umgekehrt) = gleiches Ergebnis; Hin/Rück als zwei getrennte Fahrten."""
        from unittest import mock
        from app import abrechnung, config, ki, route
        aid = new_confirmed()
        config.save({"routendienst": "osm"})
        werte = iter([{"km": 200.0, "fahrzeit_min": 150}, {"km": 150.0, "fahrzeit_min": 120}, {"km": 99.0, "fahrzeit_min": 60}])
        with mock.patch.object(route, "berechnen", lambda a, b, d: next(werte)), mock.patch.object(ki, "wahl", return_value="aus"):
            w = abrechnung.reise_berechnen("Am Anger 12a, 33818 Leopoldshöhe", "Konsul-Smidt-Straße 8p, 28217 Bremen")
            x = abrechnung.reise_speichern(aid, {**w, "datum": "2026-12-14", "hin_rueck": True})
            hin = [r for r in x["reisen"] if r.get("richtung") == "hin"]
            rueck = [r for r in x["reisen"] if r.get("richtung") == "rueck"]
            self.assertEqual((len(hin), len(rueck)), (1, 1))
            self.assertEqual((rueck[0]["start"], rueck[0]["ziel"], rueck[0]["strecke_km"]), (hin[0]["ziel"], hin[0]["start"], hin[0]["strecke_km"]))
            self.assertEqual(x["reise_km"], 2 * hin[0]["strecke_km"])
            w2 = abrechnung.reise_berechnen("Konsul-Smidt-Str. 8p, 28217 Bremen", "Am Anger 12a, 33818 Leopoldshöhe")   # umgekehrt
            self.assertTrue(w2.get("gemerkt"))
            self.assertEqual((w2["strecke_km"], w2["reisezeit_h"]), (hin[0]["strecke_km"], hin[0]["reisezeit_h"]))
            w3 = abrechnung.reise_berechnen("Bremen, Konsul-Smidt-Straße 8p", "Leopoldshöhe", neu=True)            # bewusst neu
            self.assertFalse(w3.get("gemerkt"))
            # Ben (18.12.2026): Reisen immer chronologisch, auch wenn eine frühere Reise später eingetragen wird
            x = abrechnung.reise_speichern(aid, {**w2, "datum": "2026-10-19", "hin_rueck": True})
            reihe = [(r["datum"], r.get("richtung")) for r in x["reisen"]]
            self.assertEqual(reihe, sorted(reihe, key=lambda t: (t[0], {"hin": 0, "rueck": 2}.get(t[1], 1))))
            self.assertEqual(reihe[0], ("2026-10-19", "hin"))
        config.save({"routendienst": ""})

    def test_115_auditordner_umbenannt_wird_wiedergefunden(self):
        """Ben (16.12.2026): Auditordner im Finder umbenannt → die App findet ihn über .auditmanager/audit-id wieder."""
        aid = new_confirmed()
        f = Path(audits.create_audit_folder(aid)["ordner"])
        neu = f.parent / "participants-123"
        f.rename(neu)
        a = audits.get_audit(aid)
        self.assertEqual(Path(a["folder"]), neu)
        self.assertEqual(Path(audits.get_audit(aid)["folder"]), neu)      # gemerkt
        self.assertTrue((neu / audits.MANAGED_DIR / "audit-id").is_file())

    def test_116_audittrail_screenshot_und_vermerk_in_notizen(self):
        """Ben (16./17.12.2026): Screenshot neben dem Vermerk; Vermerk und Screenshot kommen in die Notizen der Session, der Prüfpunkt selbst nicht."""
        import base64, io
        from unittest import mock
        from PIL import Image
        from app import audittrail, eigennotizen, planung
        aid = new_confirmed()
        iid = eigennotizen._neu(aid, "atbefund", {"art": "offen", "titel": "Backup-Konzept Wiederherstellung", "beschreibung": "Test fehlt.",
                                                  "normbezug": "ISO 27001 A.8.13", "session": "s1", "status": "offen", "dokument": 1,
                                                  "notiz": "Wiederherstellungstest vom 10.12. vorgelegt.", "zuordnung_v": audittrail.ZUORDNUNG_V})
        bild = io.BytesIO(); Image.new("RGB", (40, 30), (200, 10, 10)).save(bild, "PNG")
        with mock.patch.object(eigennotizen, "_auditkopien", lambda a: None):
            r = audittrail.screenshot_zum_befund(aid, iid, [{"name": "bild.png", "daten": base64.b64encode(bild.getvalue()).decode()}])
        self.assertEqual(len(r["neu"]), 1)
        d = eigennotizen._eintrag(aid, r["neu"][0], "eigendatei")
        self.assertEqual((d["befund"], d["session"], d["thema"], d["session_quelle"]), (iid, "s1", "Backup-Konzept Wiederherstellung", "hand"))
        txt = audittrail.notiz_texte(aid)["s1"]
        self.assertEqual(txt, "Wiederherstellungstest vom 10.12. vorgelegt.")   # Ben (17.12.): Prüfpunkt selbst nicht in die Notizen
        n = planung.notiz_texte(aid)["s1"]
        self.assertIn("Wiederherstellungstest vom 10.12. vorgelegt.", n)
        self.assertNotIn("Prüfpunkt", n); self.assertNotIn("Test fehlt.", n); self.assertNotIn("A.8.13", n)
        self.assertIn(planung.BILD_MARKE, n)
        b = eigennotizen._eintrag(aid, iid, "atbefund"); b["notiz"] = ""          # nur Screenshot, kein Vermerk
        eigennotizen._speichern(aid, iid, {k: v for k, v in b.items() if k != "_id"})
        self.assertNotIn("s1", audittrail.notiz_texte(aid))
        n = planung.notiz_texte(aid)["s1"]
        self.assertIn(planung.BILD_MARKE, n); self.assertNotIn("Test fehlt.", n)
        eigennotizen._neu(aid, "atfrage", {"session": "s1", "frage": "Gibt es ein Restore-Protokoll?", "status": "offen", "notiz": "Protokoll Q4 gesehen."})
        n = audittrail.notiz_texte(aid)["s1"]
        self.assertEqual(n, "Protokoll Q4 gesehen.")
        audittrail.aendern(aid, "befund", iid, {"session": "s2"})                     # Screenshot geht mit
        self.assertEqual(eigennotizen._eintrag(aid, r["neu"][0], "eigendatei")["session"], "s2")

    def test_117_audittrail_pruefpunkt_verknuepft_und_schliesst_mit(self):
        """Ben (16.12.2026): zugehörige Inkonsistenzen/mögliche Feststellungen werden mit dem offenen Prüfpunkt geschlossen;
        „ISO 27001 5.18“ / „Control 5.22“ sind Anhang-A-Controls."""
        from app import audittrail, eigennotizen
        self.assertEqual(audittrail.norm_tokens("ISO 27001 5.18"), {"A.5.18"})
        self.assertEqual(audittrail.norm_tokens("ISO/IEC 27001:2022 Control 5.22"), {"A.5.22"})
        self.assertEqual(audittrail.norm_tokens("ISO 27001 Kap. 6.1.3; 8.2"), {"6.1.3", "8.2"})
        aid = new_confirmed()
        neu = lambda **k: eigennotizen._neu(aid, "atbefund", {"status": "offen", "session": "s", "zuordnung_v": audittrail.ZUORDNUNG_V, **k})
        o = neu(art="offen", titel="Nachweis der Access Reviews", beschreibung="Der Nachweis der jährlichen Access Reviews fehlt.",
                normbezug="ISO 27001 5.18", dokument=1, nr=4)
        f1 = neu(art="feststellung", titel="Access Reviews nicht nachgewiesen", beschreibung="Jährliche Access Reviews ohne Nachweis.",
                 normbezug="ISO 27001 A.5.18", dokument=2, nr=9)
        f2 = neu(art="inkonsistenz", titel="Abweichende Version", beschreibung="Zwei Versionen genannt.", dokument=1, nr=4)
        f3 = neu(art="feststellung", titel="Backup ungetestet", beschreibung="Wiederherstellung nie getestet.", normbezug="A.8.13", dokument=3, nr=1)
        audittrail.verknuepfen(aid)
        self.assertEqual(eigennotizen._eintrag(aid, o, "atbefund")["zugehoerig"], sorted([f1, f2]))
        r = audittrail.aendern(aid, "befund", o, {"status": "besprochen"})
        self.assertEqual(r["mitgeschlossen"], 2)
        st = lambda i: eigennotizen._eintrag(aid, i, "atbefund")["status"]
        self.assertEqual((st(f1), st(f2), st(f3)), ("besprochen", "besprochen", "offen"))
        audittrail.aendern(aid, "befund", o, {"status": "offen"})
        self.assertEqual((st(f1), st(f2)), ("offen", "offen"))

    def test_118_changelog(self):
        """Ben (16.12.2026): Change Log auf der Startseite mit Code je Änderung (Dateien aus der Git-Historie erzeugt)."""
        from app import server
        d = server.get_changelog(None, {}, {})
        if not d["eintraege"]:
            self.skipTest("Change Log noch nicht erzeugt")
        e = d["eintraege"][-1]
        self.assertIn("erste Version", e["titel"])
        self.assertIn("diff --git", server.get_changelog_code(None, {}, {}, e["hash"])["code"])
        with self.assertRaises(audits.Fehler):
            server.get_changelog_code(None, {}, {}, "0000000")

    def test_119_audittrail_dubletten_zusammengefasst(self):
        """Ben (16.12.2026): gleiche oder fast gleiche Überschriften (auch aus „… (1).pdf“) werden zu einem Punkt
        zusammengefasst, mit allen Fundstellen; das geschieht beim Öffnen automatisch."""
        from app import audittrail, eigennotizen
        aid = new_confirmed()
        neu = lambda **k: eigennotizen._neu(aid, "atbefund", {"status": "offen", "session": "s", "art": "offen",
                                                              "zuordnung_v": audittrail.ZUORDNUNG_V, **k})
        z = "Awareness jährlich für alle Mitarbeitenden, Beiträge im Weekly"
        a = neu(titel="Nachweis der jährlichen IS-Schulung", zitat=z, normbezug="ISO 27001 7.2",
                dokument_name="programm (1).pdf", seite=10, dokument=1, nr=3)
        b = neu(titel="Nachweis der jährlichen IS-Schulung", zitat=z, normbezug="ISO 27001 7.2",
                dokument_name="programm.pdf", seite=10, dokument=2, nr=3, notiz="Liste gesehen")
        c = neu(titel="Nachweis der jährlichen Schulung", zitat="Protokoll wird nachgereicht", normbezug="ISO 27001 7.2",
                dokument_name="kennzahlen.pdf", seite=7, dokument=3, nr=1)
        d = neu(titel="Nachweis der Wirksamkeit der Managementbewertung", normbezug="ISO 27001 9.3",
                dokument_name="programm.pdf", seite=7, dokument=2, nr=1)
        e = neu(titel="Nachweis der jährlichen IS-Schulung", art="feststellung", dokument_name="x.pdf", seite=1)
        self.assertEqual(audittrail._dok_basis("Plan (1).pdf"), audittrail._dok_basis("plan.pdf"))
        self.assertEqual(audittrail._dubletten(aid), 2)
        st = lambda i: eigennotizen._eintrag(aid, i, "atbefund")
        self.assertEqual([st(i)["status"] for i in (a, b, c, d, e)], ["geloescht", "offen", "geloescht", "offen", "offen"])
        self.assertEqual(st(b)["auch_in"], ["kennzahlen.pdf · S. 7"])   # Kopie „(1)“ mit gleicher Seite ist keine neue Fundstelle
        self.assertEqual(st(a)["dublette_von"], b)
        self.assertEqual(audittrail._dubletten(aid), 0)

    def test_120_audittrail_aelterer_punkt_im_neueren_bericht_umgesetzt(self):
        """Ben (16.12.2026): mehrere Berichte zu einem Thema – ist ein offener Punkt des älteren im neueren umgesetzt,
        wird er „zu validieren“ (mit Fundstelle im neueren Bericht)."""
        from app import audittrail, eigennotizen
        aid = new_confirmed()
        alt = eigennotizen._neu(aid, "atdokument", {"name": "2026-07-23_a5.35_internes-audit.pdf", "datei": "x1.pdf", "status": "geprueft"})
        neu_ = eigennotizen._neu(aid, "atdokument", {"name": "2026-12-09_a5.35_bericht-internes-audit-teil-2.pdf", "datei": "x2.pdf", "status": "geprueft"})
        fremd = eigennotizen._neu(aid, "atdokument", {"name": "2026-12-10_a8.13_backup.pdf", "datei": "x3.pdf", "status": "geprueft"})
        texte = {alt: [{"nr": 1, "text": "Das Schulungsprotokoll der Awareness-Schulung fehlt noch.", "seite": 3, "ort": "S. 3"}],
                 neu_: [{"nr": 1, "text": "Einleitung des Berichts.", "seite": 1, "ort": "S. 1"},
                        {"nr": 2, "text": "Das Schulungsprotokoll der Awareness-Schulung wurde nachgereicht und geprüft.", "seite": 4, "ort": "S. 4"}],
                 fremd: [{"nr": 1, "text": "Das Schulungsprotokoll der Awareness-Schulung wurde nachgereicht.", "seite": 1, "ort": "S. 1"}]}
        b1 = eigennotizen._neu(aid, "atbefund", {"art": "offen", "status": "offen", "dokument": alt, "dokument_name": "alt.pdf",
                                                 "titel": "Schulungsprotokoll Awareness-Schulung fehlt",
                                                 "zitat": "Das Schulungsprotokoll der Awareness-Schulung fehlt noch."})
        b2 = eigennotizen._neu(aid, "atbefund", {"art": "offen", "status": "offen", "dokument": alt, "dokument_name": "alt.pdf",
                                                 "titel": "Risikobehandlungsplan ohne Freigabe der Geschäftsführung"})
        self.assertTrue(audittrail.gleiches_thema({"name": "2026-07-23_a5.35_x.pdf"}, {"name": "2026-12-09_a5.35_y.pdf"}))
        self.assertFalse(audittrail.gleiches_thema({"name": "2026-07-23_a5.35_x.pdf"}, {"name": "2026-12-10_a8.13_y.pdf"}))
        with mock.patch.object(audittrail, "stellen", side_effect=lambda a, i: texte[i]):
            self.assertEqual(audittrail.umsetzung_pruefen(aid, mit_ki=False), 1)
            zv = eigennotizen._eintrag(aid, b1, "atbefund")["zu_validieren"]
            self.assertEqual((zv["dokument"], zv["nr"], zv["seite"]), (neu_, 2, 4))
            self.assertNotIn("zu_validieren", eigennotizen._eintrag(aid, b2, "atbefund"))
            audittrail.zv_verwerfen(aid, b1)
            self.assertEqual(audittrail.umsetzung_pruefen(aid, mit_ki=False), 0)   # verworfen kommt nicht wieder
            self.assertNotIn("zu_validieren", eigennotizen._eintrag(aid, b1, "atbefund"))

    def test_121_dqs_feststellungen_abschnitt1(self):
        """Ben (16.12.2026): DQS-Reiter Feststellungen – blaue Felder aus Abschnitt 1 „Finding“ des DQS-Formulars."""
        from app import dqs_feststellungen
        self.assertEqual(dqs_feststellungen._referenzen("ISO 27001 A.5.15, 9.1; ITSiKat 1b ENR 5.15"),
                         (["9.1", "A.5.15"], ["ITSiKat 1b ENR 5.15"]))
        aid = new_confirmed()
        server.post_item(None, {"art": "feststellung", "daten": {"nr": "1", "einstufung": "Verbesserungspotenzial",
            "standard": "ISO 27001", "kriterium": "ISO 27001 A.5.1; A.5.15", "bereich": "Zugriffssteuerung",
            "sachverhalt": "Die Berechtigungen werden nicht regelmäßig überprüft.", "nachweis": "Eingesehen: Rollenmatrix, S. 3"}}, {}, aid)
        d = dqs_feststellungen.felder(aid)["feststellungen"][0]
        w = {x["key"]: x["wert"] for x in d["felder"]}
        self.assertEqual((w["referenz"], w["weitere"]), ("A.5.01", "A.5.15"))
        self.assertEqual(w["feststellung"], "Die Berechtigungen werden nicht regelmäßig überprüft.")
        self.assertEqual(w["nachweise"], "Eingesehen: Rollenmatrix, S. 3")
        self.assertTrue(w["thema"] and w["standard"])
        self.assertEqual(d["fehlt"], [])

    def test_122_dqs_umwandeln_mit_ki_und_prozess(self):
        """Ben (16.12.2026): Umwandeln aus dem Audittrail – übernommener Text in „Mein Text“, KI-Fassung im Sachverhalt;
        bei DQS ist Bereich/Prozess der Prozess der DQS-Prozessliste, ein von Hand geänderter Bereich bleibt."""
        from app import audittrail, eigennotizen, dqs_feststellungen, ki, report
        aid = new_confirmed()
        audits.set_zertstelle(aid, "DQS")
        b = eigennotizen._neu(aid, "atbefund", {"art": "feststellung", "status": "offen", "titel": "Eskalation",
                                                "dokument_name": "betrieb.pdf", "ort": "S. 4", "session": ""})
        bereit = {"bereit": True, "anbieter": "lokal"}
        with mock.patch.object(ki, "status", return_value=bereit), \
                mock.patch.object(ki, "formulieren", return_value="KI-Fassung der Feststellung.") as f:
            res = audittrail.in_feststellung(None, aid, "befund", b, {"einstufung": "Verbesserungspotenzial (VP)",
                "sachverhalt": "Eskalation unvollständig beschrieben.", "normbezug": "ISO 27001 A.5.24"}, server.post_item)
        self.assertTrue(f.called)
        x = next(i for i in report.items(aid, "feststellung") if i["_id"] == res["feststellung_id"])
        self.assertEqual((x["rohtext"], x["sachverhalt"]), ("Eskalation unvollständig beschrieben.", "KI-Fassung der Feststellung."))
        name = dqs_feststellungen.prozess_name(aid, "ISO 27001 A.5.24")
        self.assertTrue(name)
        self.assertEqual(x["bereich"], name)
        d = dqs_feststellungen.felder(aid)["feststellungen"][0]
        self.assertEqual(next(f["wert"] for f in d["felder"] if f["key"] == "thema"), name)
        self.assertEqual(next(f["wert"] for f in d["felder"] if f["key"] == "feststellung"), "KI-Fassung der Feststellung.")
        server.put_item(None, {"daten": {**{k: v for k, v in x.items() if not k.startswith("_")}, "bereich": "Mein Prozess"}}, {}, aid, str(x["_id"]))
        d = dqs_feststellungen.felder(aid)["feststellungen"][0]
        # Ben (18.12.2026): Thema/Prozess immer ein Prozess der DQS-Auswahlliste; die eigene Bezeichnung bleibt als Hinweis
        self.assertEqual(next(f["wert"] for f in d["felder"] if f["key"] == "thema"), name)
        self.assertEqual(d["thema_bisher"], f"{name} – Mein Prozess")

    def test_123_rueckgaengig(self):
        """Ben (16.12.2026): Rückgängig – versehentlich Gelöschtes (auch Dateien) und Änderungen zurückholen."""
        from app import rueckgaengig, eigennotizen, report
        aid = new_confirmed()
        def schritt(fn, *a):
            db.undo_start("test")
            try:
                return fn(*a)
            finally:
                db.undo_setzen(None)
        r = schritt(server.post_item, None, {"art": "feststellung", "daten": {"nr": "1", "sachverhalt": "Alt"}}, {}, aid)
        fid = r["id"]
        schritt(server.put_item, None, {"daten": {"nr": "1", "sachverhalt": "Neu"}}, {}, aid, str(fid))
        schritt(server.delete_item, None, {}, {}, aid, str(fid))
        self.assertFalse(report.items(aid, "feststellung"))
        L = rueckgaengig.liste(aid)["schritte"]
        self.assertEqual(L[0]["beschreibung"], "Feststellung gelöscht")
        self.assertEqual(L[1]["beschreibung"], "Feststellung geändert")
        rueckgaengig.zuruecknehmen(aid)   # Löschen zurück
        self.assertEqual(report.items(aid, "feststellung")[0]["sachverhalt"], "Neu")
        rueckgaengig.zuruecknehmen(aid, L[2]["gruppe"])   # bis zum Anlegen: alles zurück
        self.assertFalse(report.items(aid, "feststellung"))
        self.assertFalse(rueckgaengig.liste(aid)["schritte"])
        # ohne Gruppe (automatische Arbeiten) wird nichts protokolliert
        server.post_item(None, {"art": "feststellung", "daten": {"nr": "2"}}, {}, aid)
        self.assertFalse(rueckgaengig.liste(aid)["schritte"])
        # Datei: Screenshot/eigene Datei löschen und zurückholen
        d = eigennotizen.ordner(aid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "x1.txt").write_text("Inhalt")
        iid = eigennotizen._neu(aid, "eigendatei", {"name": "notiz.txt", "datei": "x1.txt", "art": "datei"})
        schritt(eigennotizen.loeschen, aid, iid)
        self.assertFalse((d / "x1.txt").exists())
        r = rueckgaengig.zuruecknehmen(aid)
        self.assertEqual(r["hinweise"], [])
        self.assertTrue((d / "x1.txt").is_file())
        self.assertEqual(eigennotizen._eintrag(aid, iid)["name"], "notiz.txt")
        with self.assertRaises(audits.Fehler):
            rueckgaengig.zuruecknehmen(aid)

    def test_124_hinweis_wird_anmerkung(self):
        """Ben (16.12.2026): Einstufung „Hinweis“ in bestehenden Audits zu „Anmerkung“; gespeicherte Einstellungen umgestellt."""
        aid = new_confirmed()
        r = server.post_item(None, {"art": "feststellung", "daten": {"nr": "1", "einstufung": "Hinweis", "sachverhalt": "x"}}, {}, aid)
        self.assertEqual(db._hinweis_zu_anmerkung(db.conn()), 1)
        x = next(i for i in bericht._items(aid, "feststellung") if i["_id"] == r["id"])
        self.assertEqual(x["einstufung"], "Anmerkung")
        self.assertEqual(db._hinweis_zu_anmerkung(db.conn()), 0)
        cfg = {"listen": {"einstufung": ["NC A (major)", "Anmerkung", "Hinweis"]},
               "ki_prompts": {"feststellung_Hinweis": "Mein eigener Prompt"}, "ki_auswahl": {"feststellung_Hinweis": "claude"},
               "bericht_tabellen": {"Anm": ["Anmerkung", "Hinweis"]}}
        config._ohne_hinweis(cfg)
        self.assertEqual(cfg["listen"]["einstufung"], ["NC A (major)", "Anmerkung"])
        self.assertEqual(cfg["ki_prompts"], {"feststellung_Anmerkung": "Mein eigener Prompt"})
        self.assertEqual(cfg["ki_auswahl"], {"feststellung_Anmerkung": "claude"})
        self.assertEqual(cfg["bericht_tabellen"]["Anm"], ["Anmerkung"])
        self.assertNotIn("Hinweis", config.load()["listen"]["einstufung"])

    def test_125_audittrail_erstellen_je_session_und_fortsetzen(self):
        """Ben (16.12.2026): „Audittrail erstellen“ brach mit der lokalen KI nach langer Zeit ab. Jetzt eine Session je
        KI-Anfrage, Zeitlimit einer Session → Vorlagefragen, abgebrochener Lauf wird fortgesetzt."""
        from app import eigennotizen, audittrail, ki
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Trail GmbH", "Standard1": "ISO 27001", "Auditart1": "Überwachungsaudit",
                                       "Auditleiter": "Max Prüfer", "Von": "2027-05-03", "Bis": "2027-05-03"})
        eigennotizen._neu(aid, "audittag", {"datum": "2027-05-03", "stufe1": False, "beginn": "09:00", "zeilen": [
            {"prozess": "Kontext und ISMS", "dauer": 60, "auditor": "MP"},
            {"prozess": "Führungs- und Steuerungsprozess", "dauer": 60, "auditor": "MP"},
            {"prozess": "Leistungsbewertung und Verbesserung", "dauer": 60, "auditor": "MP"}]})
        ss = audittrail.sessions(aid, audits.get_audit(aid)["stammdaten"])
        self.assertEqual(len(ss), 3)
        an = {"bereit": True, "anbieter": "lokal", "text": ""}
        aufrufe = []

        def frage(system, prompt, zweck="", schema=None, bilder=None):
            sid = next(s["id"] for s in ss if f'"id": "{s["id"]}"' in prompt)
            aufrufe.append(sid)
            if sid == ss[1]["id"]:
                raise ki.KiFehler("Ollama hat 600 s lang nichts geliefert")
            if sid == ss[2]["id"] and len(aufrufe) < 4:
                raise RuntimeError("Abbruch (z. B. App beendet)")
            return {"fragen": [{"session": sid, "frage": f"KI-Frage {sid}?", "bezug": ""}]}
        with mock.patch.object(ki, "frage", frage), mock.patch.object(ki, "status", return_value=an), \
                mock.patch.object(ki, "wahl", return_value="aus"):
            with self.assertRaises(RuntimeError):
                audittrail.erstellen(aid)
            self.assertEqual(aufrufe, [s["id"] for s in ss])   # je Session eine Anfrage
            D = audittrail.uebersicht(aid)
            self.assertTrue(any(f["frage"] == f"KI-Frage {ss[0]['id']}?" for f in D["fragen"]))   # sofort gespeichert
            self.assertTrue(any(f["session"] == ss[1]["id"] and f["quelle"] == "vorlage" for f in D["fragen"]))
            r = audittrail.erstellen(aid)   # fortsetzen: nur Session 3
        self.assertEqual(aufrufe[3:], [ss[2]["id"]])
        self.assertTrue(any("Fortgesetzt: 2 von 3" in h for h in r["hinweise"]))
        D = audittrail.uebersicht(aid)
        self.assertTrue(any(f["frage"] == f"KI-Frage {ss[2]['id']}?" for f in D["fragen"]))

    def test_126_feststellung_ki_text_automatisch(self):
        """Ben (16.12.2026): Der KI-Sachverhalt entsteht automatisch, sobald eine Feststellung in der Liste liegt;
        „Mein Text“ bekommt den Ausgangstext. Eigene Änderungen am Sachverhalt bleiben."""
        import time
        from app import fs_ki, ki, server, report
        from app import fs_normfrei
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "KI GmbH", "Standard1": "ISO 27001"})
        post = lambda d: server.post_item(None, {"art": "feststellung", "daten": d}, {}, aid)["id"]
        bereit = {"bereit": True, "anbieter": "lokal"}
        aufrufe = []

        def formulieren(art, text, kontext=None, audit_id="", **_):
            aufrufe.append(text)
            if "Fehler" in text:
                raise ki.KiFehler("Zeitlimit")
            return f"KI({kontext['einstufung']}): {text}"

        def warten():
            for _ in range(200):
                if not fs_ki.laeuft(aid):
                    return
                time.sleep(0.02)
        lesen = lambda i: next(x for x in report.items(aid, "feststellung") if x["_id"] == i)
        with mock.patch.object(ki, "status", return_value={"bereit": False}):
            a = post({"nr": "1", "einstufung": "Anmerkung", "sachverhalt": "Prozess für Verdachtsfälle vorhanden."})
            fs_ki.anstossen(aid, warten=True)
        self.assertEqual(lesen(a)["rohtext"], "Prozess für Verdachtsfälle vorhanden.")   # ohne KI: nur „Mein Text“
        self.assertEqual(aufrufe, [])
        with mock.patch.object(ki, "status", return_value=bereit), mock.patch.object(ki, "formulieren", formulieren):
            b = post({"nr": "2", "einstufung": "Anmerkung", "rohtext": "roh", "sachverhalt": "schon formuliert"})
            c = post({"nr": "3", "einstufung": "Verbesserungspotenzial (VP)", "sachverhalt": "Fehler beim Formulieren"})
            warten()
            fs_ki.anstossen(aid, warten=True)
            A, B, C = lesen(a), lesen(b), lesen(c)
            # Ben (18.12.2026): Anmerkungen bekommen den festen Zusatz (Aufgabe erfasst, Fristen, Stand geprüft)
            self.assertEqual(A["sachverhalt"], "KI(Anmerkung): Prozess für Verdachtsfälle vorhanden. " + fs_normfrei.ANMERKUNG_ZUSATZ)
            self.assertEqual(A["sachverhalt_vorher"], "Prozess für Verdachtsfälle vorhanden.")
            self.assertEqual(B["sachverhalt"], "schon formuliert. " + fs_normfrei.ANMERKUNG_ZUSATZ)
            self.assertEqual(C["sachverhalt"], "Fehler beim Formulieren")
            self.assertIn("Zeitlimit", C["ki_hinweis"])
            self.assertEqual(aufrufe.count("Fehler beim Formulieren"), 1)   # kein neuer Versuch vor 30 min
            # Ben ändert „Mein Text“ → neu formuliert; ändert er den Sachverhalt selbst → bleibt
            d = {k: v for k, v in A.items() if k not in ("_id", "ki_quelle")}
            server.put_item(None, {"daten": {**d, "rohtext": "neuer Text"}}, {}, aid, str(a))
            fs_ki.anstossen(aid, warten=True)
            self.assertEqual(lesen(a)["sachverhalt"], "KI(Anmerkung): neuer Text. " + fs_normfrei.ANMERKUNG_ZUSATZ)
            d = {k: v for k, v in lesen(a).items() if k not in ("_id", "ki_quelle")}
            server.put_item(None, {"daten": {**d, "sachverhalt": "Mein eigener Sachverhalt"}}, {}, aid, str(a))
            warten()
            n = len(aufrufe)
            fs_ki.anstossen(aid, warten=True)
            self.assertEqual(lesen(a)["sachverhalt"], "Mein eigener Sachverhalt. " + fs_normfrei.ANMERKUNG_ZUSATZ)
            self.assertEqual(len(aufrufe), n)

    def test_127_ki_sachverhalt_ohne_formulargeruest(self):
        """Ben (16.12.2026): Die lokale KI lieferte „Einstufung: NCB / Kurzbezeichnung: … / Feststellung: …“ statt des
        Fließtexts nach dem Prompt. Ausgabe wird nachgefragt und bereinigt; betroffene Feststellungen werden neu formuliert."""
        from app import fs_ki, ki, server, report
        geruest = ("Einstufung: NCB\nKurzbezeichnung: Patchstand unzureichend\nNorm / Regelwerk: ISO/IEC 27001\n"
                   "Normkapitel: Anhang A 8.1\nFeststellung: Nur 9 von 17 Geräten sind aktuell.\nJamf meldet keine Updates.")
        antworten = [{"text": geruest}, {"text": geruest}]
        prompts = []

        def frage(system, prompt, zweck="", schema=None, bilder=None):
            prompts.append(prompt)
            return antworten.pop(0) if antworten else {"text": "Gemäß ISO/IEC 27001 A.8.8 sind Patches zeitnah einzuspielen. Nur 9 von 17 Geräten waren aktuell."}
        with mock.patch.object(ki, "frage", frage):
            out = ki.formulieren("feststellung", "Patchstand 9/17", {"einstufung": "NC B (minor)", "normbezug": "A.8.1"})
        self.assertEqual(out, "Nur 9 von 17 Geräten sind aktuell. Jamf meldet keine Updates.")
        self.assertEqual(len(prompts), 2)                    # einmal nachgefragt
        self.assertIn("Fließtext", prompts[0])
        self.assertIn("nicht als Felder ausgeben", prompts[0])
        self.assertFalse(ki.gerust("Gemäß ISO 27001 A.8.8 ist … Norm: siehe oben."))
        # bestehende Feststellung mit Gerüst (auch von Ben gespeichert) wird neu formuliert
        aid = audits.create_draft()["id"]
        iid = server.post_item(None, {"art": "feststellung", "daten": {"nr": "1", "einstufung": "NC B (minor)",
                                                                         "rohtext": "Patchstand 9/17", "sachverhalt": geruest}}, {}, aid)["id"]
        for _ in range(200):
            if not fs_ki.laeuft(aid):
                break
            import time; time.sleep(0.02)
        with mock.patch.object(ki, "status", return_value={"bereit": True}), mock.patch.object(ki, "frage", frage):
            fs_ki.anstossen(aid, warten=True)
        x = next(f for f in report.items(aid, "feststellung") if f["_id"] == iid)
        # Ben (18.12.2026): keine Normverweise im Text von NC/VP – der Punkt steht in den Normfeldern
        self.assertEqual(x["sachverhalt"], "Gemäß der Norm sind Patches zeitnah einzuspielen. Nur 9 von 17 Geräten waren aktuell.")
        self.assertEqual(x["sachverhalt_vorher"], geruest)

    def test_128_normbezuege_aus_ki_text(self):
        """Ben (16.12.2026): Die im KI-Sachverhalt genannten Kapitel/Controls werden automatisch übernommen:
        Hauptbezug (Normbezug) + Feld für weitere betroffene Controls – TNC und DQS, auch für bestehende Feststellungen."""
        from app import fs_ki, fs_norm, ki, server, report, dqs_feststellungen
        t = ("Gemäß ISO/IEC 27001 Anhang A 8.8 sind Schwachstellen zu behandeln; betroffen ist auch Control 8.1 und Kapitel 7.5.3. "
             "Im Dokument „2026-12-09_kap8.2_bericht.pdf“ (S. 12) stand macOS 26.7.3.")
        self.assertEqual(fs_norm.zusammenfuehren("", "", t, ["ISO 27001"]), ("ISO 27001 A.8.8", "ISO 27001 A.8.1, 7.5.3"))
        self.assertEqual(fs_norm.zusammenfuehren("ISO 27001 A.8.1", "ISO 27001 A.5.15; ITSiKat 1b ENR 5.15", t, ["ISO 27001", "ITSiKat"]),
                         ("ISO 27001 A.8.1", "ISO 27001 A.5.15, A.8.8, 7.5.3; ITSiKat 1b ENR 5.15"))
        self.assertEqual(fs_norm.zusammenfuehren("", "", "Lenkung nach Kapitel 8.4 und 7.1.5 fehlte.", ["ISO 9001"]), ("ISO 9001 8.4", "ISO 9001 7.1.5"))
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Norm GmbH", "Standard1": "ISO 27001"})
        iid = server.post_item(None, {"art": "feststellung", "daten": {"nr": "1", "einstufung": "NC B (minor)", "rohtext": "roh",
                                                                         "kriterium": "", "sachverhalt": t}}, {}, aid)["id"]
        for _ in range(200):
            if not fs_ki.laeuft(aid):
                break
            import time; time.sleep(0.02)
        with mock.patch.object(ki, "status", return_value={"bereit": False}):
            fs_ki.anstossen(aid, warten=True)
        x = next(f for f in report.items(aid, "feststellung") if f["_id"] == iid)
        self.assertEqual((x["kriterium"], x["kriterium_weitere"], x["standard"]), ("ISO 27001 A.8.8", "ISO 27001 A.8.1, 7.5.3", "ISO 27001"))
        # Ben entfernt 7.5.3 von Hand → kommt nicht wieder, solange der Text gleich bleibt
        d = {k: v for k, v in x.items() if k not in ("_id", "norm_aus", "ki_quelle")}
        server.put_item(None, {"daten": {**d, "kriterium_weitere": "ISO 27001 A.8.1"}}, {}, aid, str(iid))
        for _ in range(200):
            if not fs_ki.laeuft(aid):
                break
            import time; time.sleep(0.02)
        with mock.patch.object(ki, "status", return_value={"bereit": False}):
            fs_ki.anstossen(aid, warten=True)
        x = next(f for f in report.items(aid, "feststellung") if f["_id"] == iid)
        self.assertEqual(x["kriterium_weitere"], "ISO 27001 A.8.1")
        # DQS: Referenz = Hauptbezug, Weitere Referenzen = weitere Controls
        with mock.patch.object(audits, "get_audit", wraps=audits.get_audit), \
                mock.patch.object(dqs_feststellungen, "_liste", return_value={"prozesse": [], "standard": "ISO/IEC 27001:2022"}):
            f = dqs_feststellungen.felder(aid)["feststellungen"][0]
        w = {y["key"]: y["wert"] for y in f["felder"]}
        self.assertEqual((w["referenz"], w["weitere"]), ("A.8.08", "A.8.01"))

    def test_129_normbezug_fachlich_bestimmen(self):
        """Ben (16.12.2026): Normbezug mit mehr Gehirnschmalz (ISO 27002): technischer Sachverhalt → A.8-Control als
        Hauptbezug, weitere passende Controls/Kapitel; bestehende Feststellungen werden nachgearbeitet, Text neu formuliert."""
        from app import fs_ki, fs_normbezug, ki, server, report
        roh = ("Der Patchstand der macOS-Endgeräte ist unzureichend; nur 9 von 17 Geräten sind aktuell. Jamf meldet keine "
               "verfügbaren Updates, obwohl die Versionen teils veraltet sind. Im Dokument „2026-12-09_a5.35_bericht.pdf“ (S. 12).")
        e = fs_normbezug.lokal(roh, "ISO 27001")
        self.assertEqual(e["haupt"], "A.8.8")
        self.assertIn("A.8.1", e["weitere"])
        self.assertNotIn("A.5.35", e["weitere"] + [e["haupt"]])
        antwort = {"haupt": "8.8", "haupt_grund": "Patches fehlen",
                   "weitere": [{"punkt": "A.8.1", "grund": "Endgeräte"}, {"punkt": "A.99.1", "grund": "ungültig"},
                               {"punkt": "9.1", "grund": "Jamf-Überwachung"}]}
        with mock.patch.object(ki, "frage", return_value=antwort), mock.patch.object(ki, "status", return_value={"bereit": True}):
            k = fs_normbezug.mit_ki(roh, "ISO 27001", "NC B (minor)", "ISO 27001 A.8.1")
        self.assertEqual((k["haupt"], k["weitere"]), ("A.8.8", ["A.8.1", "9.1"]))
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Patch GmbH", "Standard1": "ISO 27001"})
        iid = server.post_item(None, {"art": "feststellung", "daten": {
            "nr": "18", "einstufung": "NC B (minor)", "kriterium": "ISO 27001 A.8.1", "rohtext": roh,
            "sachverhalt": "Nebenabweichung zur Verwaltung von Werten gemäß A.8.1."}}, {}, aid)["id"]
        texte = []

        def formulieren(art, text, kontext=None, audit_id="", **_):
            texte.append(kontext.get("normbezug"))
            return f"Gemäß {kontext.get('normbezug')}: Patches fehlen."
        with mock.patch.object(ki, "status", return_value={"bereit": False}):
            fs_ki.anstossen(aid, warten=True)        # ohne KI: lokal bestimmt
        x = next(f for f in report.items(aid, "feststellung") if f["_id"] == iid)
        self.assertEqual(x["kriterium"], "ISO 27001 A.8.8")
        self.assertIn("A.8.1", x["kriterium_weitere"])
        self.assertEqual(x["normbezug_v"]["modus"], "lokal")
        with mock.patch.object(ki, "status", return_value={"bereit": True}), mock.patch.object(ki, "frage", return_value=antwort), \
                mock.patch.object(ki, "formulieren", formulieren):
            fs_ki.anstossen(aid, warten=True)        # KI da: neu bestimmt, Text zum neuen Hauptbezug formuliert
        x = next(f for f in report.items(aid, "feststellung") if f["_id"] == iid)
        self.assertEqual(x["normbezug_v"]["modus"], "ki")
        self.assertEqual(x["sachverhalt"], "Patches fehlen.")   # Ben (18.12.2026): Normverweis nur in den Normfeldern
        self.assertIn("9.1", x["kriterium_weitere"])
        self.assertEqual(x["norm_gruende"]["A.8.8"], "Patches fehlen")
        # Ben setzt den Hauptbezug selbst → bleibt, auch wenn sich der Text ändert
        d = {k: v for k, v in x.items() if k not in ("_id", "normbezug_v", "ki_kriterium", "ki_quelle", "norm_gruende", "norm_aus")}
        server.put_item(None, {"daten": {**d, "kriterium": "ISO 27001 A.8.19"}}, {}, aid, str(iid))
        d = {k: v for k, v in next(f for f in report.items(aid, "feststellung") if f["_id"] == iid).items() if k != "_id"}
        server.put_item(None, {"daten": {**d, "rohtext": roh + " Ergänzung."}}, {}, aid, str(iid))
        with mock.patch.object(ki, "status", return_value={"bereit": True}), mock.patch.object(ki, "frage", return_value=antwort), \
                mock.patch.object(ki, "formulieren", formulieren):
            fs_ki.anstossen(aid, warten=True)
        x = next(f for f in report.items(aid, "feststellung") if f["_id"] == iid)
        self.assertEqual(x["kriterium"], "ISO 27001 A.8.19")
        self.assertTrue(x["kriterium_manuell"])

    def test_130_normbezug_plausibel(self):
        """Ben (16.12.2026): „Was hat das mit interessierten Parteien zu tun?“ – „Session 4.2“ ist kein Kapitel; ein
        KI-Vorschlag ohne Beleg im Sachverhalt wird verworfen, unpassende weitere Punkte fliegen raus."""
        from app import fs_ki, fs_norm, fs_normbezug, ki, server, report
        self.assertEqual(fs_norm.tokens("Dies wurde auf Seite 12 unter Session 4.2 dokumentiert (macOS 14.2).", "ISO 27001", streng=True), [])
        self.assertEqual(fs_norm.tokens("Kapitel 7.5.2 und 7.5.3 sowie A.8.8 sind betroffen.", "ISO 27001", streng=True),
                         ["7.5.2", "7.5.3", "A.8.8"])
        roh = ("Der Patchstand der macOS-Endgeräte ist unzureichend; nur 9 von 17 Geräten befinden sich auf dem aktuellen Stand. "
               "Zudem meldet Jamf fälschlicherweise keine verfügbaren Updates, obwohl die Versionen teils veraltet sind.")
        sv = ("Es wurde eine Nebenabweichung im Bereich der Verwaltung von Werten gemäß ISO 27001 Anhang A.8.1 festgestellt. "
              "Dies wurde im Dokument x.pdf auf Seite 12 unter Session 4.2 dokumentiert.")
        unsinn = {"haupt": "4.2", "haupt_grund": "", "weitere": [{"punkt": "4.1", "grund": ""}, {"punkt": "A.8.1", "grund": "Endgeräte"},
                                                               {"punkt": "A.8.16", "grund": "Jamf-Meldungen überwachen"}]}
        with mock.patch.object(ki, "frage", return_value=unsinn):
            e = fs_normbezug.mit_ki(roh, "ISO 27001", "NC B (minor)", "ISO 27001 A.8.1")
        self.assertEqual(e["haupt"], "A.8.8")
        self.assertIn("A.8.1", e["weitere"])
        self.assertNotIn("4.1", e["weitere"])
        self.assertIn("A.8.16", e["weitere"])   # technischer Control mit Begründung bleibt
        self.assertIn("4.2", e["verworfen"])
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Patch GmbH", "Standard1": "ISO 27001"})
        iid = server.post_item(None, {"art": "feststellung", "daten": {
            "nr": "18", "einstufung": "NC B (minor)", "kriterium": "ISO 27001 A.8.1", "kriterium_weitere": "ISO 27001 4.2",
            "rohtext": roh, "sachverhalt": sv}}, {}, aid)["id"]
        with mock.patch.object(ki, "status", return_value={"bereit": True}), mock.patch.object(ki, "frage", return_value=unsinn), \
                mock.patch.object(ki, "formulieren", lambda art, text, kontext=None, audit_id="", **_: f"Gemäß {kontext['normbezug']} fehlen Patches."):
            fs_ki.anstossen(aid, warten=True)
        x = next(f for f in report.items(aid, "feststellung") if f["_id"] == iid)
        self.assertEqual(x["kriterium"], "ISO 27001 A.8.8")
        self.assertNotIn("4.2", x["kriterium_weitere"])
        self.assertIn("A.8.1", x["kriterium_weitere"])
        self.assertEqual(x["sachverhalt"], "Gemäß der Norm fehlen Patches.")   # Ben (18.12.2026): ohne Nummer im Text

    def test_130b_keine_normverweise_im_text(self):
        """Ben (18.12.2026): Im Text von VP/NC keine Normverweise – die stehen in Hauptbezug/weiteren Feldern.
        Gilt künftig (Prompt + Bereinigung) und für bestehende Texte (alter Text bleibt in sachverhalt_vorher)."""
        from app import fs_ki, fs_normfrei, ki, server, report
        alt = ("Die Planung für die anstehende Neubewertung der Risiken RL-01 und RL-05 war im Rahmen des Risikomanagements "
               "gemäß ISO 27001, Kapitel 6.1, bereits dokumentiert und terminiert. Eine noch frühere Durchführung der "
               "Risikobewertungen könnte die Aktualität der Informationssicherheitsmaßnahmen im Hinblick auf die Anforderungen "
               "der ISO 27001, Kapitel 6.1.3, 8.1 und 9.1 weiter stärken.")
        soll = ("Die Planung für die anstehende Neubewertung der Risiken RL-01 und RL-05 war im Rahmen des Risikomanagements "
                "bereits dokumentiert und terminiert. Eine noch frühere Durchführung der Risikobewertungen könnte die Aktualität "
                "der Informationssicherheitsmaßnahmen weiter stärken.")
        self.assertEqual(fs_normfrei.entfernen(alt), soll)
        faelle = {
            "Im Rahmen des Schwachstellenmanagements gemäß ISO 27001 A.5.29 wurde ein Prozess implementiert.":
                "Im Rahmen des Schwachstellenmanagements wurde ein Prozess implementiert.",
            "Die Anforderung aus ISO 27001 Kapitel 8.1 ist damit nicht erfüllt.": "Die Anforderung ist damit nicht erfüllt.",
            "Für SYSL13 (Kafka) lag keine Restrisikofreigabe vor (ISO 27001, 6.1.3 e).": "Für SYSL13 (Kafka) lag keine Restrisikofreigabe vor.",
            "Ticket Nr. 4711 vom 10.12.2026 war offen; vgl. Maßnahme A.8.8.": "Ticket Nr. 4711 vom 10.12.2026 war offen.",
            "Die Maßnahme 3 aus dem Plan fehlte, die Version 2.4.1 ist veraltet.": "Die Maßnahme 3 aus dem Plan fehlte, die Version 2.4.1 ist veraltet.",
            "In Session 4.2 wurde der Prozess besprochen.": "In Session 4.2 wurde der Prozess besprochen.",
        }
        for a, b in faelle.items():
            self.assertEqual(fs_normfrei.entfernen(a), b)
        # Ben (18.12.2026 mittags): auch Anmerkungen und positive Aspekte ohne Normverweise
        for e in ("Anmerkung", "Positive Feststellung", "NC A (major)", "Verbesserungspotenzial (VP)"):
            self.assertTrue(fs_normfrei.betroffen(e))
        # bestehende Feststellung wird angepasst, genannte Punkte kommen in die Normfelder; Anmerkung bleibt
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Normfrei GmbH", "Standard1": "ISO 27001"})
        post = lambda d: server.post_item(None, {"art": "feststellung", "daten": d}, {}, aid)["id"]
        with mock.patch.object(ki, "status", return_value={"bereit": False}):
            vp = post({"nr": "1", "einstufung": "Verbesserungspotenzial (VP)", "rohtext": "roh", "sachverhalt": alt,
                       "kriterium": "ISO 27001 6.1.2", "kriterium_manuell": True})
            anm = post({"nr": "2", "einstufung": "Anmerkung", "rohtext": "roh2", "sachverhalt": "Hinweis gemäß ISO 27001 A.5.1."})
            fs_ki.anstossen(aid, warten=True)
            lesen = lambda i: next(x for x in report.items(aid, "feststellung") if x["_id"] == i)
            x = lesen(vp)
            self.assertEqual(x["sachverhalt"], soll)
            self.assertEqual(x["sachverhalt_vorher"], alt)
            self.assertEqual(x["kriterium"], "ISO 27001 6.1.2")
            for k in ("6.1.3", "8.1", "9.1"):
                self.assertIn(k, x["kriterium_weitere"])
            self.assertEqual(lesen(anm)["sachverhalt"], "Hinweis. " + fs_normfrei.ANMERKUNG_ZUSATZ)
            self.assertEqual(fs_normfrei.mit_zusatz(lesen(anm)["sachverhalt"], "Anmerkung"), lesen(anm)["sachverhalt"])   # nur einmal
            # zweiter Lauf ändert nichts mehr
            self.assertEqual(fs_ki.braucht_arbeit(aid), 0)
        # künftig: Regel im Prompt, Ausgabe bereinigt
        prompts = []

        def frage(system, prompt, zweck="", schema=None, bilder=None):
            prompts.append(prompt)
            return {"text": "Die Leitlinie wurde gemäß ISO 27001 Kapitel 5.2 nicht überprüft."}
        with mock.patch.object(ki, "frage", frage):
            out = ki.formulieren("feststellung", "Leitlinie alt", {"einstufung": "NC B (minor)"})
        self.assertEqual(out, "Die Leitlinie wurde nicht überprüft.")
        self.assertIn("KEINE NORMVERWEISE", prompts[0])
        with mock.patch.object(ki, "frage", frage):
            out = ki.formulieren("feststellung", "Leitlinie alt", {"einstufung": "Anmerkung"})
        self.assertIn("KEINE NORMVERWEISE", prompts[-1])
        self.assertIn("ergänzt die App selbst", prompts[-1])
        self.assertEqual(out, "Die Leitlinie wurde nicht überprüft. " + fs_normfrei.ANMERKUNG_ZUSATZ)
        with mock.patch.object(ki, "frage", lambda *a, **k: {"text": "Gemäß ISO 27001 A.5.1 ist die Leitlinie vorbildlich gepflegt."}):
            out = ki.formulieren("feststellung", "Leitlinie", {"einstufung": "Positive Feststellung"})
        self.assertNotIn("27001", out)
        self.assertNotIn("definierten Fristen", out)

    def test_131_dqs_feststellung_uebertragen(self):
        """Ben (17.12.2026): Haken „in den DQS Audit-Manager übernommen“; Änderung danach wird angezeigt."""
        from app import server, dqs_feststellungen, report
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "DQS GmbH", "Standard1": "ISO 27001"})
        iid = server.post_item(None, {"art": "feststellung", "daten": {"nr": "1", "einstufung": "Verbesserungspotenzial",
                                                                         "kriterium": "ISO 27001 A.5.29", "sachverhalt": "Text"}}, {}, aid)["id"]
        with mock.patch.object(dqs_feststellungen, "_liste", return_value={"prozesse": [], "standard": "ISO/IEC 27001:2022"}):
            dqs_feststellungen.uebertragen(aid, iid, True)
            f = dqs_feststellungen.felder(aid)["feststellungen"][0]
            self.assertTrue(f["uebertragen"]); self.assertFalse(f["geaendert_seit"])
            d = {k: v for k, v in report.items(aid, "feststellung")[0].items() if k not in ("_id", "dqs_uebertragen")}
            server.put_item(None, {"daten": {**d, "sachverhalt": "Neuer Text"}}, {}, aid, str(iid))
            f = dqs_feststellungen.felder(aid)["feststellungen"][0]
            self.assertTrue(f["uebertragen"]); self.assertTrue(f["geaendert_seit"])
            dqs_feststellungen.uebertragen(aid, iid, False)
            self.assertFalse(dqs_feststellungen.felder(aid)["feststellungen"][0]["uebertragen"])

    def test_131b_dqs_uebertragene_nicht_automatisch_aendern(self):
        """Ben (18.12.2026): Übertragene Findings erschienen wieder, weil die App den Text automatisch geändert hatte
        (Normverweise entfernt, KI-JSON). Automatisches bleibt weg bzw. wird zurückgenommen, Bens Änderungen bleiben sichtbar."""
        from app import server, dqs_feststellungen, fs_ki, fs_normfrei, ki, report
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "DQS Auto GmbH", "Standard1": "ISO 27001"})
        alt = "Die Leitlinie wurde gemäß ISO 27001 Kapitel 5.2 nicht überprüft."
        iid = server.post_item(None, {"art": "feststellung", "daten": {"nr": "1", "einstufung": "NC B (minor)", "rohtext": "roh",
                                                                         "kriterium": "ISO 27001 5.2", "sachverhalt": alt}}, {}, aid)["id"]
        lesen = lambda: next(x for x in report.items(aid, "feststellung") if x["_id"] == iid)
        liste = mock.patch.object(dqs_feststellungen, "_liste", return_value={"prozesse": [], "standard": "ISO/IEC 27001:2022"})
        with liste:
            dqs_feststellungen.uebertragen(aid, iid, True)
            with mock.patch.object(ki, "status", return_value={"bereit": False}):
                fs_ki.anstossen(aid, warten=True)
            self.assertEqual(lesen()["sachverhalt"], alt)              # übertragen → nicht normfrei umgeschrieben
            # Bestand: früher automatisch geändert (normfrei + weitere ergänzt, bzw. JSON) → zurückgenommen
            d = {k: v for k, v in lesen().items() if k != "_id"}
            neu = fs_normfrei.entfernen(alt)
            d.update(sachverhalt=neu, sachverhalt_vorher=alt, normfrei_aus=fs_normfrei.stempel(neu), kriterium_weitere="ISO 27001 9.1")
            from app import db
            with db.tx() as con:
                con.execute("UPDATE items SET data=? WHERE id=?", (db.j(d), iid))
            f = dqs_feststellungen.felder(aid)["feststellungen"][0]
            self.assertFalse(f["geaendert_seit"])
            self.assertEqual(lesen()["sachverhalt"], alt)
            self.assertEqual(lesen()["sachverhalt_auto"], neu)
            # JSON-Antwort der KI wird ausgepackt
            j = '{"Einstufung": "NCB", "Kurzbezeichnung": "x", "Sachverhalt": "' + alt + '", "Objektive Nachweise": "y"}'
            d = {k: v for k, v in lesen().items() if k != "_id"}
            d["sachverhalt"] = j
            with db.tx() as con:
                con.execute("UPDATE items SET data=? WHERE id=?", (db.j(d), iid))
            self.assertFalse(dqs_feststellungen.felder(aid)["feststellungen"][0]["geaendert_seit"])
            self.assertEqual(lesen()["sachverhalt"], alt)
            # JSON aus anderem Text, erst von fs_ki ausgepackt, dann zurückgenommen
            d = {k: v for k, v in lesen().items() if k != "_id"}
            d.update(sachverhalt='{"Einstufung": "NCB", "Sachverhalt": "Ganz anderer KI-Text."}', sachverhalt_vorher=alt)
            with db.tx() as con:
                con.execute("UPDATE items SET data=? WHERE id=?", (db.j(d), iid))
            with mock.patch.object(ki, "status", return_value={"bereit": False}):
                fs_ki.anstossen(aid, warten=True)
            self.assertEqual(lesen()["sachverhalt"], "Ganz anderer KI-Text.")
            self.assertFalse(dqs_feststellungen.felder(aid)["feststellungen"][0]["geaendert_seit"])
            self.assertEqual(lesen()["sachverhalt"], alt)
            # Bens eigene Änderung bleibt sichtbar
            d = {k: v for k, v in lesen().items() if k not in ("_id", "dqs_uebertragen")}
            server.put_item(None, {"daten": {**d, "sachverhalt": "Bens neuer Text"}}, {}, aid, str(iid))
            self.assertTrue(dqs_feststellungen.felder(aid)["feststellungen"][0]["geaendert_seit"])
            self.assertEqual(lesen()["sachverhalt"], "Bens neuer Text")
        # nicht übertragene Feststellung mit JSON-Sachverhalt: fs_ki packt aus
        i2 = server.post_item(None, {"art": "feststellung", "daten": {"nr": "2", "einstufung": "NC B (minor)", "rohtext": "roh2",
                                                                       "sachverhalt": "x"}}, {}, aid)["id"]
        d = {k: v for k, v in next(x for x in report.items(aid, "feststellung") if x["_id"] == i2).items() if k != "_id"}
        d["sachverhalt"] = '{"Einstufung": "NCB", "Sachverhalt": "Patches fehlen."}'
        d["ki_quelle"] = fs_ki.quelle(d)
        from app import db
        with db.tx() as con:
            con.execute("UPDATE items SET data=? WHERE id=?", (db.j(d), i2))
        with mock.patch.object(ki, "status", return_value={"bereit": False}):
            fs_ki.anstossen(aid, warten=True)
        self.assertEqual(next(x for x in report.items(aid, "feststellung") if x["_id"] == i2)["sachverhalt"], "Patches fehlen.")

    def test_132_geltungsbereich_sprachen_und_standorte(self):
        """Ben (17.12.2026): Geltungsbereich in weiteren Sprachen (Hauptstandort Zeilen 2–5) und je Standort
        (Karteikarten); mehr Standorte als Karten -> Karten werden angehängt."""
        from app import geltung, ki, server, standorte, zweisprachig
        fixtures.zertifikatsbestellung_sprachen(TMP / "vorlagen" / "A00F261 - Zertifikatsbestellung Sprachen.docx")
        stopp = mock.patch.object(zweisprachig, "anstossen")
        stopp.start()
        self.addCleanup(stopp.stop)
        aid = new_confirmed(("A00F261 - Zertifikatsbestellung Sprachen.docx",),
                            {**VALS, "Geltungsbereich1": "Betrieb von Solarparks"})
        audits.create_audit_folder(aid)
        # Übersetzung: Englisch und Französisch, mit Zwischenspeicher
        with mock.patch.object(ki, "status", return_value={"bereit": True}), \
                mock.patch.object(ki, "uebersetzen", side_effect=lambda t, z="Englisch": {0: {"Englisch": "Operation of solar parks",
                                                                                         "Französisch": "Exploitation de parcs solaires"}[z]}) as m:
            r = server.post_geltungsbereich_uebersetzen(None, {"text": "Betrieb von Solarparks", "sprache": "Französisch"}, {}, aid)
            self.assertEqual(r["text"], "Exploitation de parcs solaires")
            self.assertEqual(geltung.uebersetzen("Betrieb von Solarparks", "Französisch"), "Exploitation de parcs solaires")
            self.assertEqual(m.call_count, 1)
            self.assertEqual(geltung.uebersetzen("Betrieb von Solarparks", "Englisch"), "Operation of solar parks")
        with mock.patch.object(ki, "status", return_value={"bereit": False, "text": "keine KI"}):
            with self.assertRaises(audits.Fehler):
                server.post_geltungsbereich_uebersetzen(None, {"text": "Neu", "sprache": "Spanisch"}, {}, aid)
        st = [{"name": "Muster GmbH", "zentrale": True},
              {"name": "Werk Nord", "plz": "20000", "ort": "Hamburg"},
              {"name": "Werk Süd", "plz": "80000", "ort": "München"},
              {"name": "Lager Ost", "plz": "10000", "ort": "Berlin"}]
        k_nord = geltung.schluessel(st[1])
        wert = {"sprachen": [{"sprache": "Englisch", "text": "Operation of solar parks", "quelle": "Betrieb von Solarparks"},
                             {"sprache": "Französisch", "text": "Exploitation de parcs solaires", "manuell": True}],
                "je_standort": True,
                "standorte": {k_nord: {"text": "Wartung von Solarparks",
                                       "sprachen": [{"sprache": "Spanisch", "text": "Mantenimiento de parques solares"}]}}}
        a = audits.update_stammdaten(aid, {"Standorte": st, "Geltungsbereich1_Sprachen": wert})
        self.assertTrue(a["stammdaten"]["Geltungsbereich1_Sprachen"]["sprachen"][1]["manuell"])
        audits.sync_all(aid)
        name = next(d["rel_path"] for d in audits.list_documents(aid) if "A00F261" in d["rel_path"])
        wd = wordsync.WordDoc(docpath(aid, name))
        keys = ("SpracheE", "ScopeE", "Sprache3", "Scope3", "Sprache4", "Scope4", "Geltungsbereich")
        v = {k: x["wert"] for k, x in wordsync.read_values(wd, {k: {"key": k, "typ": "text"} for k in keys}, {}).items()}
        self.assertEqual((v["SpracheE"], v["ScopeE"]), ("Englisch", "Operation of solar parks"))
        self.assertEqual((v["Sprache3"], v["Scope3"]), ("Französisch", "Exploitation de parcs solaires"))
        self.assertEqual(v["Sprache4"], "")
        self.assertEqual(v["Geltungsbereich"], "Betrieb von Solarparks")
        # drei zusätzliche Standorte, Vorlage hat zwei Karten -> eine angehängt; Karte 1 mit eigenem Geltungsbereich
        ks = standorte.karten(wd)
        self.assertEqual(len(ks), 3)
        x = dict(zip(standorte.KARTE_X, standorte.karte_x_lesen(ks[0])))
        self.assertEqual((x["sprache1"], x["scope1"]), ("Deutsch", "Wartung von Solarparks"))
        self.assertEqual((x["sprache2"], x["scope2"]), ("Spanisch", "Mantenimiento de parques solares"))
        x2 = dict(zip(standorte.KARTE_X, standorte.karte_x_lesen(ks[1])))
        self.assertEqual(x2["scope1"], "")   # Standort ohne eigene Angaben: Karte bleibt wie in der Vorlage
        self.assertEqual(standorte.karte_lesen(ks[2])[0], "Lager Ost")
        # Sprache entfernt -> Zeile wird geleert
        wert["sprachen"] = wert["sprachen"][:1]
        audits.update_stammdaten(aid, {"Geltungsbereich1_Sprachen": wert})
        audits.sync_all(aid)
        wd = wordsync.WordDoc(docpath(aid, name))
        v = {k: x["wert"] for k, x in wordsync.read_values(wd, {k: {"key": k, "typ": "text"} for k in keys}, {}).items()}
        self.assertEqual((v["Sprache3"], v["Scope3"]), ("", ""))
        self.assertEqual(v["ScopeE"], "Operation of solar parks")
        self.assertEqual(audits.list_pending(aid), [])

    def test_134_standort_relevant_je_standard(self):
        """Ben (17.12.2026): Haken je Standort und Standard – Karteikarten der Zertifikatsbestellung je Standard und
        nStandorte{i}; Vorbelegung aus den Stunden, ohne Stunden für alle."""
        from app import standorte
        fixtures.zertifikatsbestellung_sprachen(TMP / "vorlagen" / "A00F261 - Zertifikatsbestellung Relevanz.docx")
        aid = new_confirmed(("A00F261 - Zertifikatsbestellung Relevanz.docx",),
                            {**VALS, "Standard2": "ISO 27001", "Auditart2": "1. Überwachungsaudit", "ZA2": "ZA-200"})
        audits.create_audit_folder(aid)
        st = [{"name": "Muster GmbH", "zentrale": True},
              {"name": "Werk Nord", "plz": "20000", "ort": "Hamburg", "dauer1": "8"},
              {"name": "Werk Süd", "plz": "80000", "ort": "München", "dauer2": "4"},
              {"name": "Lager Ost", "plz": "10000", "ort": "Berlin"}]
        a = audits.update_stammdaten(aid, {"Standorte": st})
        sd = a["stammdaten"]
        self.assertEqual([s["name"] for s in standorte.weitere(sd, 1)], ["Werk Nord", "Lager Ost"])
        self.assertEqual([s["name"] for s in standorte.weitere(sd, 2)], ["Werk Süd", "Lager Ost"])
        self.assertEqual((sd.get("nStandorte1"), sd.get("nStandorte2")), ("3", "3"))
        # Ben hakt Lager Ost nur für ISO 27001 an
        st2 = [dict(x) for x in standorte.liste(sd)]
        st2[3].update(standards_hand=True, standards=[2])
        sd = audits.update_stammdaten(aid, {"Standorte": st2})["stammdaten"]
        self.assertTrue(standorte.liste(sd)[3]["standards_hand"])
        self.assertEqual((sd["nStandorte1"], sd["nStandorte2"]), ("2", "3"))
        audits.sync_all(aid)
        docs = {d["rel_path"]: d for d in audits.list_documents(aid) if "A00F261" in d["rel_path"]}
        self.assertEqual(len(docs), 2)
        for rel, d in docs.items():
            ks = standorte.karten(wordsync.WordDoc(docpath(aid, rel)))
            namen = [standorte.karte_lesen(k)[0] for k in ks if standorte.karte_lesen(k)[0]]
            self.assertEqual(namen, ["Werk Nord"] if "9001" in rel else ["Werk Süd", "Lager Ost"], rel)

    def test_135_dqs_anmerkungen_textfeld(self):
        """Ben (17.12.2026): DQS – Anmerkungen nicht als Eintrag, sondern als Freitext (ein Absatz je Anmerkung) im
        Textfeld; Validieren füllt es, Bens Änderungen bleiben (dann Vorschlag); Haken „übernommen“."""
        from app import dqs_feststellungen, fs_validieren, ki
        aid = new_confirmed()
        audits.set_zertstelle(aid, "DQS")
        for nr, e, t in (("2", "Anmerkung", "Die Leitlinie ist nicht im Intranet verlinkt."),
                         ("1", "Verbesserungspotenzial", "Berechtigungen werden nicht überprüft."),
                         ("3", "Anmerkung", "Das Notfallhandbuch nennt einen\n\nveralteten Ansprechpartner.")):
            server.post_item(None, {"art": "feststellung", "daten": {"nr": nr, "einstufung": e, "kriterium": "ISO 27001 A.5.1",
                                                                     "sachverhalt": t}}, {}, aid)
        D = dqs_feststellungen.felder(aid)
        self.assertEqual([f["nr"] for f in D["feststellungen"]], ["1"])        # Anmerkungen nicht als Eintrag
        self.assertEqual((D["anmerkungen"]["text"], D["anmerkungen"]["anzahl"]), ("", 2))
        with mock.patch.object(ki, "wahl", return_value="aus"):
            r = fs_validieren.pruefen(aid)
        soll = "Die Leitlinie ist nicht im Intranet verlinkt.\n\nDas Notfallhandbuch nennt einen\nveralteten Ansprechpartner."
        self.assertEqual(dqs_feststellungen.anmerkungen(aid)["text"], soll)
        self.assertTrue(any("Textfeld eingefügt" in h for h in r["hinweise"]))
        A = server.post_dqs_anmerkungen(None, {"ja": True}, {}, aid, "uebertragen")
        self.assertTrue(A["uebertragen"] and not A["geaendert_seit"])
        A = server.put_dqs_anmerkungen(None, {"text": soll + "\n\nEigener Satz."}, {}, aid)
        self.assertTrue(A["geaendert_seit"])
        server.post_item(None, {"art": "feststellung", "daten": {"nr": "4", "einstufung": "Anmerkung", "sachverhalt": "Neu."}}, {}, aid)
        with mock.patch.object(ki, "wahl", return_value="aus"):
            fs_validieren.pruefen(aid)
        A = dqs_feststellungen.anmerkungen(aid)
        self.assertTrue(A["text"].endswith("Eigener Satz."))                      # Bens Text bleibt
        self.assertTrue(A["vorschlag"].endswith("Neu."))
        A = server.post_dqs_anmerkungen(None, {"annehmen": True}, {}, aid, "vorschlag")
        self.assertTrue(A["text"].endswith("Neu.") and A["vorher"].endswith("Eigener Satz.") and not A["vorschlag"])
        A = server.post_dqs_anmerkungen(None, {"annehmen": False}, {}, aid, "vorschlag")   # vorigen Text wiederherstellen
        self.assertTrue(A["text"].endswith("Eigener Satz."))

    def test_136_dubletten_strenger(self):
        """Ben (17.12.2026): zu viele doppelte Punkte – umformulierte Dubletten erkennen (Validieren), mögliche
        Feststellungen nicht doppelt aufnehmen/übernehmen, DQS-Textfeld der Anmerkungen immer mit abgleichen."""
        from app import dqs_feststellungen, dubletten, eigennotizen, fs_validieren, ki, report
        self.assertTrue(dubletten.doppelt("Die Schulungsnachweise für Awareness fehlen für 2026.",
                                          "Für 2026 fehlen die Nachweise der Awareness-Schulungen."))
        self.assertFalse(dubletten.doppelt("Die Lieferantenbewertung ist nicht dokumentiert.", "Die Risikobewertung ist nicht dokumentiert."))
        self.assertFalse(dubletten.doppelt("Die Zugriffsrechte auf das Kundensystem werden nicht regelmäßig überprüft.",
                                           "Die Zugriffsrechte auf das Ticketsystem werden nicht regelmäßig überprüft.", streng=True))
        aid = new_confirmed()
        audits.set_zertstelle(aid, "DQS")
        for nr, e, t in (("1", "Verbesserungspotenzial", "Die Informationssicherheitsleitlinie ist nicht durch die Geschäftsführung freigegeben."),
                         ("2", "Verbesserungspotenzial", "Eine Freigabe der Informationssicherheitsleitlinie durch die Geschäftsführung fehlt."),
                         ("3", "Anmerkung", "Das Notfallhandbuch nennt einen veralteten Ansprechpartner."),
                         ("4", "Verbesserungspotenzial", "Im Notfallhandbuch ist ein veralteter Ansprechpartner genannt.")):
            server.post_item(None, {"art": "feststellung", "daten": {"nr": nr, "einstufung": e, "sachverhalt": t}}, {}, aid)
        dqs_feststellungen.anmerkungen_speichern(aid, "Das Notfallhandbuch nennt einen veralteten Ansprechpartner.")
        # offene mögliche Feststellungen: eine doppelt zu Feststellung 1, zwei untereinander doppelt
        v1 = eigennotizen._neu(aid, "vorschlag", {"sachverhalt": "Die Informationssicherheitsleitlinie ist nicht durch die Geschäftsführung freigegeben.",
                                                  "status": "offen", "einstufung": "Verbesserungspotenzial"})
        v2 = eigennotizen._neu(aid, "vorschlag", {"sachverhalt": "Die Passwortrichtlinie verlangt nur acht Zeichen.", "status": "offen",
                                                  "beleg": "Zitat A"})
        v3 = eigennotizen._neu(aid, "vorschlag", {"sachverhalt": "Die Passwortrichtlinie verlangt nur acht Zeichen.", "status": "offen",
                                                  "beleg": "Zitat B"})
        with mock.patch.object(ki, "wahl", return_value="aus"):
            r = fs_validieren.pruefen(aid)
        self.assertEqual(sorted(sorted(g["nrn"]) for g in r["gruppen"]), [["1", "2"], ["3", "4"]])
        self.assertTrue(any("DQS-Textfeld" in h and "4" in h for h in r["hinweise"]), r["hinweise"])
        self.assertEqual(eigennotizen._eintrag(aid, v1, "vorschlag")["doppelt_zu"], "Feststellung 1")
        self.assertEqual(eigennotizen._eintrag(aid, v3, "vorschlag")["zusammengefasst_in"], v2)
        self.assertIn("Zitat B", eigennotizen._eintrag(aid, v2, "vorschlag")["beleg"])
        # Aufnahme: schon offen -> nicht neu, Beleg ergänzt
        self.assertTrue(eigennotizen._bei_aufnahme_doppelt(aid, {"sachverhalt": "Die Passwortrichtlinie verlangt nur acht Zeichen!", "beleg": "Zitat C"}))
        self.assertIn("Zitat C", eigennotizen._eintrag(aid, v2, "vorschlag")["beleg"])
        self.assertFalse(eigennotizen._bei_aufnahme_doppelt(aid, {"sachverhalt": "Die Firewall-Regeln werden nicht dokumentiert."}))
        # Übernahme einer Dublette: keine neue Feststellung, sondern Ergänzung der vorhandenen
        n_vor = len(report.items(aid, "feststellung"))
        v4 = eigennotizen._neu(aid, "vorschlag", {"sachverhalt": "Die Informationssicherheitsleitlinie ist nicht durch die Geschäftsführung freigegeben.",
                                                  "status": "offen", "normbezug": "ISO 27001 5.2", "einstufung": "Verbesserungspotenzial"})
        res = eigennotizen.validieren(None, aid, v4, server.post_item)
        self.assertEqual(res["zusammengefuehrt_mit"], "1")
        self.assertEqual(len(report.items(aid, "feststellung")), n_vor)
        self.assertIn("5.2", next(x for x in report.items(aid, "feststellung") if x["nr"] == "1")["kriterium"])

    def test_137_nachweise_straffen(self):
        """Ben (17.12.2026): Nachweise in den Feststellungen zu umfangreich – generell straffen."""
        from app import fs_validieren, ki, nachweis_kurz, report
        text = ("Im Interview mit dem ISB in Session 4.5 erläutert\nSession 4.5 (Leitlinie)\n"
                "Eingesehen: Organigramm, Stand 03/2026; Leitlinie_v3.pdf, S. 4; auch in: Leitlinie_v3 (1).pdf\n"
                "Eingesehen: Leitlinie_v3.pdf, S. 4; Dok A; Dok B; Dok C; Dok D")
        k = nachweis_kurz.straffen(text)
        self.assertEqual(k.splitlines()[0], "Im Interview mit dem ISB in Session 4.5 erläutert")
        self.assertNotIn("auch in", k)
        self.assertEqual(k.count("Leitlinie_v3.pdf"), 1)
        self.assertTrue(k.splitlines()[1].endswith("und 2 weitere"), k)
        self.assertEqual(nachweis_kurz.straffen(""), "")
        self.assertEqual(nachweis_kurz.straffen("Eingesehen: X"), "Eingesehen: X")
        aid = new_confirmed()
        server.post_item(None, {"art": "feststellung", "daten": {"nr": "1", "einstufung": "Verbesserungspotenzial",
                                                                "sachverhalt": "Die Leitlinie ist veraltet.", "nachweis": text}}, {}, aid)
        server.post_item(None, {"art": "feststellung", "daten": {"nr": "2", "einstufung": "Verbesserungspotenzial",
                                                                "sachverhalt": "Das Backup wird nicht getestet.", "nachweis": "Eingesehen: Backupkonzept"}}, {}, aid)
        with mock.patch.object(ki, "wahl", return_value="aus"):
            r = fs_validieren.pruefen(aid)
        f = {x["nr"]: x for x in report.items(aid, "feststellung")}
        self.assertEqual(f["1"]["nachweis"], k)
        self.assertEqual(f["1"]["nachweis_vorher"], text)
        self.assertEqual(f["2"]["nachweis"], "Eingesehen: Backupkonzept")
        self.assertNotIn("nachweis_vorher", f["2"])
        self.assertTrue(any("gestrafft" in h and "1" in h for h in r["hinweise"]), r["hinweise"])

    def test_138_dqs_anmerkungen_im_textfeld(self):
        """Ben (17.12.2026): Haken „Ins DQS-Textfeld übertragene Anmerkungen ausblenden“ – welche Anmerkungen stehen drin."""
        from app import dqs_feststellungen
        aid = new_confirmed()
        audits.set_zertstelle(aid, "DQS")
        ids = [server.post_item(None, {"art": "feststellung", "daten": {"nr": nr, "einstufung": e, "sachverhalt": t}}, {}, aid)["id"]
               for nr, e, t in (("1", "Anmerkung", "Das Organigramm ist nicht aktuell."),
                                ("2", "Verbesserungspotenzial", "Das Backup wird nicht getestet."))]
        dqs_feststellungen.anmerkungen_erzeugen(aid)
        self.assertEqual(dqs_feststellungen.anmerkungen(aid)["im_textfeld_ids"], [ids[0]])   # steht im Textfeld
        dqs_feststellungen.anmerkungen_uebertragen(aid, True)
        self.assertEqual(dqs_feststellungen.anmerkungen(aid)["im_textfeld_ids"], [ids[0]])
        server.post_item(None, {"art": "feststellung", "daten": {"nr": "3", "einstufung": "Anmerkung", "sachverhalt": "Die Rollenbeschreibung fehlt."}}, {}, aid)
        self.assertEqual(dqs_feststellungen.anmerkungen(aid)["im_textfeld_ids"], [ids[0]])   # neue Anmerkung noch nicht drin

    def test_133_dqs_cf33_nur_bei_remote(self):
        """Ben (17.12.2026): DQS – CF33 (Dokument und Reiter) nur, wenn die Auditplanung Remote-Zeit enthält
        (Stufe 1 und 2). Fällt sie weg, wird CF33 wiederherstellbar entfernt; kommt sie wieder, wird es neu angelegt."""
        from app import dqs, server
        tpl = Path(audits.cfg()["vorlagen_ordner"])
        (tpl / "DQS").mkdir(exist_ok=True)
        fixtures.dqs_remote_bewertung(tpl / "DQS" / "CF33_Risk assessment for remote audits.docx")
        rel = "CF33_Risk assessment for remote audits.docx"
        aid = audits.create_draft("DQS")["id"]
        audits.set_selection(aid, rel, True)
        # ohne Auditplanung bzw. ohne Remote: Haken wird entfernt
        self.assertFalse(next(t for t in audits.templates_for_audit(aid)["vorlagen"] if t["rel_path"] == rel)["ausgewaehlt"])
        tag = _remote_tag(aid, False)
        audits.update_stammdaten(aid, {"Organisation": "Remote GmbH", "Standard1": "ISO 27001", "Stand1": "2022",
                                       "Auditart1": "Zertifizierungsaudit", "Auditleiter": "Ben", "Von": "2027-02-10",
                                       "Bis": "2027-02-11", "DQSAZ": "AZ-9"})
        audits.confirm(aid)
        r = audits.create_audit_folder(aid)
        folder = Path(r["ordner"])
        cf33 = lambda: [d["rel_path"] for d in audits.list_documents(aid) if "CF33" in d["rel_path"]]
        self.assertEqual(cf33(), [])
        self.assertFalse((folder / rel).exists())
        # Remote-Zeit kommt dazu (Speichern eines Audittags) -> CF33 angelegt
        _remote_tag(aid, True, tag)
        res = server._live(aid, "audittag", tag)
        self.assertIn("angelegt", res["auswirkung"]["hinweise"][0])
        self.assertEqual(cf33(), [rel])
        self.assertTrue((folder / rel).exists())
        self.assertTrue(dqs.hat_remote(aid))
        # Remote fällt weg -> beim Abgleich entfernt, wiederherstellbar in .auditmanager/entfernt
        _remote_tag(aid, False, tag)
        s = audits.sync_all(aid)
        self.assertIn(rel, s["entfernt"])
        self.assertEqual(cf33(), [])
        self.assertFalse((folder / rel).exists())
        self.assertTrue(list((folder / ".auditmanager" / "entfernt").rglob("CF33*.docx")))
        # TNC-Audits bleiben unberührt
        self.assertEqual(dqs.remote_abgleich(audits.create_draft("TNC")["id"]), {})

    def test_134_dqs_cf33_automatisch_ausgefuellt(self):
        """Ben (18.12.2026): Erkennt die App Remote-Zeit in der DQS-Auditplanung, wird CF33 direkt ausgefüllt,
        auch die Kästchen (Gründe, Bewertung 0–3, Freigabe Schritt 1, ISO-27001-Zusatzkriterien)."""
        from app import dokfelder, dqs
        tpl = Path(audits.cfg()["vorlagen_ordner"])
        (tpl / "DQS").mkdir(exist_ok=True)
        fixtures.dqs_remote_bewertung(tpl / "DQS" / "CF33_Risk assessment for remote audits.docx")
        rel = "CF33_Risk assessment for remote audits.docx"
        aid = audits.create_draft("DQS")["id"]
        daten = {"datum": "2027-02-10", "stufe": "audit", "zeilen": [
            {"von": "09:00", "bis": "15:00", "prozess": "Informationssicherheitsrisiken", "standort": "Berlin", "remote": True},
            {"von": "15:00", "bis": "15:30", "prozess": "Pause", "anrechenbar": False, "remote": True},
            {"von": "15:30", "bis": "17:30", "prozess": "Physische Sicherheit", "standort": "Berlin"}]}
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j(daten), 1, db.now(), db.now()))
        audits.set_selection(aid, rel, True)
        audits.update_stammdaten(aid, {"Organisation": "Remote GmbH", "Standard1": "ISO 27001", "Stand1": "2022",
                                       "Auditart1": "1. Überwachungsaudit", "Auditleiter": "Ben", "Von": "2027-02-10",
                                       "Bis": "2027-02-11", "DQSAZ": "AZ-9"})
        ra = dqs.remote_anteil(aid)
        self.assertEqual((ra["remote"], ra["gesamt"], ra["prozent"]), (360, 480, 75))
        audits.confirm(aid)
        r = audits.create_audit_folder(aid)
        path = Path(r["ordner"]) / rel
        wd = wordsync.WordDoc(path)
        kb = lambda n: wordsync._sdt_checkbox(wd.sdts[n][0])
        txt = lambda n: wd.formfields[n][0].result_text()
        self.assertTrue(kb("CF33_GrundReise"))
        self.assertFalse(kb("CF33_GrundIATF"))
        self.assertTrue(kb("CF33_K1_1"))
        self.assertFalse(kb("CF33_K1_0"))
        self.assertTrue(kb("CF33_K4_0"))
        self.assertIn("Vor-Ort-Anteil 25 %", txt("CF33_K2_Kommentar"))
        # ISO 27001 über 50 % remote: Zusatzkriterien und Freigabe Schritt 1
        self.assertTrue(kb("CF33_Z1_0"))
        self.assertTrue(kb("CF33_Mehr30Ja"))
        self.assertIn("75 % (6 h von 8 h)", txt("CF33_Mehr30Text"))
        self.assertEqual(txt("CF33_RemoteBereiche"), "Berlin: Informationssicherheitsrisiken")
        self.assertEqual(txt("CF33_Datum"), "10.02.2027")
        self.assertFalse(kb("CF33_S2_GruendeJa"))   # Schritt 2 gehört dem Büro
        # eigene Wahl im Dokument-Reiter: berechneter Haken derselben Zeile geht weg
        doc = next(d for d in audits.list_documents(aid) if d["rel_path"] == rel)
        dokfelder.speichern(aid, doc["id"], {"CF33_K1_2": True}, {})
        wd = wordsync.WordDoc(path)
        self.assertTrue(kb("CF33_K1_2"))
        self.assertFalse(kb("CF33_K1_1"))

    def test_135_dqs_bewertung_managementsystem(self):
        """Ben (18.12.2026): DQS-Reiter „Bewertung des Managementsystems“ – ein Feld je Normenpunkt/Thema (Standardtext),
        wächst mit den Notizen; selbst geänderte Felder bleiben, neue Fassung als Vorschlag."""
        from app import dqs_bewertung, zf_wachsen
        cfg = config.load()
        config.save({"ki_auswahl": {**(cfg.get("ki_auswahl") or {}), "dqs_bewertung": "aus"}})
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Bewertung GmbH", "Standard1": "ISO 27001", "Stand1": "2022",
                                       "Auditart1": "Zertifizierungsaudit", "Auditleiter": "Ben", "Von": "2027-03-01",
                                       "Bis": "2027-03-02", "DQSAZ": "AZ-1"})
        with mock.patch.object(dqs_bewertung, "anstossen"):
            dqs_bewertung.aktualisieren(aid)
            d = dqs_bewertung.ansicht(aid)
        f = {x["titel"]: x for x in d["felder"]}
        bs = {b["id"]: b["text"] for b in zf_wachsen.bausteine()}
        self.assertEqual(f["4.1"]["text"], bs["k4.1"])
        self.assertEqual(f["Klimawandel"]["text"].count("\n\n"), 3)          # vier Absätze in einem Feld
        self.assertEqual(f["Schichtwechsel"]["status"], "entfaellt")
        self.assertEqual(f["4.1"]["status"], "standard")
        # Ben ändert 4.1; danach kommen neue Fassungen aus den Notizen
        key41 = f["4.1"]["key"]
        dqs_bewertung.feld_speichern(aid, key41, "Mein eigener Text zu 4.1.")
        pkt = [p for p in dqs_bewertung.punkte(aid) if p["gilt"]]
        with mock.patch.object(dqs_bewertung, "_schreiben", return_value={p["nr"]: p["vorgabe"] + " Neu aus dem Audit." for p in pkt}), \
                mock.patch.object(dqs_bewertung, "anstossen"):
            dqs_bewertung.aktualisieren(aid, erzwingen=True)
            f = {x["titel"]: x for x in dqs_bewertung.ansicht(aid)["felder"]}
        self.assertEqual(f["4.1"]["text"], "Mein eigener Text zu 4.1.")
        self.assertEqual(f["4.1"]["status"], "eigen")
        self.assertTrue(f["4.1"]["vorschlag"].endswith("Neu aus dem Audit."))
        self.assertTrue(f["4.2"]["text"].endswith("Neu aus dem Audit."))
        dqs_bewertung.vorschlag(aid, key41, True)
        self.assertTrue(dqs_bewertung.zustand(aid)["felder"][key41].endswith("Neu aus dem Audit."))
        # n.A. für ein ganzes Feld
        with mock.patch.object(dqs_bewertung, "anstossen"):
            dqs_bewertung.thema_setzen(aid, f["Klimawandel"]["key"], na=True)
            f = {x["titel"]: x for x in dqs_bewertung.ansicht(aid)["felder"]}
        self.assertEqual(f["Klimawandel"]["status"], "na")
        # TNC: nichts
        self.assertEqual(dqs_bewertung.aktualisieren(audits.create_draft("TNC")["id"]), {})

    def test_136_dqs_iso27001_checkliste(self):
        """Ben (18.12.2026): ISO-27001-Checkliste für jedes DQS-Audit, gefüllt aus Notizen/Feststellungen, Grün/Rot-Status,
        eigene Werte gehen vor, Excel-Änderungen werden nicht überschrieben."""
        import openpyxl
        from app import dqs_checkliste
        cfg = config.load()
        config.save({"ki_auswahl": {**(cfg.get("ki_auswahl") or {}), "dqs_checkliste": "aus"}})
        tpl = Path(audits.cfg()["vorlagen_ordner"])
        (tpl / "DQS").mkdir(exist_ok=True)
        rel = "ISMS_F003_Checkliste AM_ISO 27001.xlsx"
        fixtures.dqs_iso_checkliste(tpl / "DQS" / rel)
        self.addCleanup(lambda: (tpl / "DQS" / rel).unlink())
        aid = audits.create_draft("DQS")["id"]
        self.assertTrue(next(t for t in audits.templates_for_audit(aid)["vorlagen"] if t["rel_path"] == rel)["ausgewaehlt"])
        sd = {"Organisation": "Check GmbH", "Standard1": "ISO 27001", "Stand1": "2022", "Auditart1": "Rezertifizierungsaudit",
              "Auditleiter": "Ben Hücker", "Von": "2027-03-01", "Bis": "2027-03-02", "DQSAZ": "AZ-77"}
        audits.update_stammdaten(aid, sd)
        kz = planung._auditoren_kz(sd)[0][1]
        tag = {"datum": "2027-03-01", "stufe": "audit", "zeilen": [
            {"uid": "s1", "von": "09:00", "bis": "11:00", "prozess": "Zugangssteuerung", "auditor": kz,
             "partner": "IT-Leitung", "norm": "ISO 27001:2022 A.5.15, A.8.05"},
            {"uid": "s2", "von": "11:00", "bis": "12:00", "prozess": "Leitlinie", "auditor": kz, "norm": "ISO 27001:2022 A.5.01"}]}
        with db.tx() as con:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "audittag", db.j(tag), 1, db.now(), db.now()))
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "eigennotiz", db.j({"session": "s1", "notiz": "Die Zugangssteuerung ist in der Berechtigungsrichtlinie geregelt. "
                                                  "Rezertifizierung der Zugänge erfolgt halbjährlich.",
                                                  "dokumente": "Berechtigungskonzept in der Version 2.1 vom 01.02.2027"}), 1, db.now(), db.now()))
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (aid, "feststellung", db.j({"einstufung": "Verbesserungspotenzial (VP)", "kriterium": "ISO 27001 A.5.15",
                                                    "sachverhalt": "Die halbjährliche Rezertifizierung wird nicht dokumentiert.", "nr": 1}),
                         1, db.now(), db.now()))
        audits.confirm(aid)
        r = audits.create_audit_folder(aid)
        pfad = Path(r["ordner"]) / rel
        self.assertTrue(pfad.exists())
        e = dqs_checkliste.ausgeben(aid)
        self.assertTrue(e["geschrieben"])
        wb = openpyxl.load_workbook(pfad)
        ws = wb["Annex A"]
        self.assertEqual((ws["C1"].value, ws["C2"].value, ws["F1"].value, ws["C4"].value, ws["C5"].value),
                         ("AZ-77", "Check GmbH", "Ben Hücker", 3, 2027))
        self.assertIn("halbjährlich", ws["E10"].value)              # A.5.15: Nachweis aus der Notiz
        self.assertIn("Berechtigungskonzept", ws["D10"].value)
        self.assertEqual(ws["G10"].value, "OFI")                     # VP → OFI (Rezertifizierung = Spalte Stufe 2/Re)
        self.assertIn("nicht dokumentiert", ws["J10"].value)
        self.assertEqual(ws["G11"].value, "checked")                  # A.8.05 auditiert, ohne Befund
        self.assertIsNone(ws["G9"].value)                             # A.5.01: Session ohne Notiz zählt nicht
        self.assertEqual(ws["G106"].value, '=COUNTIF(G9:G101,"nc2")')  # andere Formeln bleiben
        v = dqs_checkliste.ansicht(aid)
        offen = {o["ref"] for o in v["offen"]}
        self.assertIn("E9", offen)
        self.assertNotIn("E10", offen)
        self.assertNotIn("E11", offen)                                # Zeile 11 laut Prüfplan optional (O)
        # eigener Wert geht vor
        dqs_checkliste.feld_setzen(aid, "E9", "Leitlinie vom 01.01.2027 eingesehen.")
        dqs_checkliste.feld_setzen(aid, "D9", "IS-Leitlinie")
        dqs_checkliste.feld_setzen(aid, "G9", "checked")
        self.assertEqual(openpyxl.load_workbook(pfad)["Annex A"]["E9"].value, "Leitlinie vom 01.01.2027 eingesehen.")
        v = dqs_checkliste.ansicht(aid)
        self.assertEqual(v["offen"], [])
        # Rücksync (Ben, 18.12.): in Excel geändert, App unverändert → Excel-Wert gilt in der App
        wb = openpyxl.load_workbook(pfad)
        wb["Annex A"]["E10"] = "In Excel geschrieben"
        wb["Annex A"]["G11"] = "n.a."
        wb.save(pfad)
        v = dqs_checkliste.ansicht(aid)
        self.assertEqual(v["abweichungen"], {})
        self.assertEqual(v["zeilen"][1]["felder"]["E"]["wert"], "In Excel geschrieben")
        self.assertEqual(v["zeilen"][2]["felder"]["G"]["wert"], "n.a.")
        self.assertEqual(sorted(v["aus_excel"]["felder"]), ["E10", "G11"])
        dqs_checkliste.feld_setzen(aid, "J9", "egal")      # schreibt, ohne die Excel-Werte zu überschreiben
        ws = openpyxl.load_workbook(pfad)["Annex A"]
        self.assertEqual((ws["E10"].value, ws["G11"].value, ws["J9"].value), ("In Excel geschrieben", "n.a.", "egal"))
        # Konflikt: App-Änderung konnte nicht geschrieben werden (Datei offen), dasselbe Feld in Excel geändert
        sperre = pfad.parent / ("~$" + pfad.name)
        sperre.write_text("x")
        dqs_checkliste.feld_setzen(aid, "J10", "aus der App")
        sperre.unlink()
        wb = openpyxl.load_workbook(pfad)
        wb["Annex A"]["J10"] = "aus Excel"
        wb["Annex A"]["J11"] = "nur Excel"
        wb.save(pfad)
        v = dqs_checkliste.ansicht(aid)
        self.assertEqual(v["abweichungen"], {"J10": "aus Excel"})
        self.assertEqual(v["zeilen"][2]["felder"]["J"]["wert"], "nur Excel")
        dqs_checkliste.feld_setzen(aid, "J9", "noch egal")   # solange offen: nichts schreiben
        self.assertEqual(openpyxl.load_workbook(pfad)["Annex A"]["J10"].value, "aus Excel")
        dqs_checkliste.excel_entscheiden(aid, False)          # App-Stand gilt
        ws = openpyxl.load_workbook(pfad)["Annex A"]
        self.assertEqual((ws["J10"].value, ws["J11"].value, ws["J9"].value), ("aus der App", "nur Excel", "noch egal"))
        self.assertEqual(dqs_checkliste.fuellstand(aid)["gefuellt"], dqs_checkliste.fuellstand(aid)["gesamt"])

    def test_137_checkliste_eins_zu_eins_feststellungen(self):
        """Ben (18.12.2026): Checkliste muss 1:1 zur validierten Feststellungsliste passen (1 NC dort = 1 NC hier)."""
        import openpyxl
        from app import dqs_checkliste
        cfg = config.load()
        config.save({"ki_auswahl": {**(cfg.get("ki_auswahl") or {}), "dqs_checkliste": "aus"}})
        tpl = Path(audits.cfg()["vorlagen_ordner"])
        (tpl / "DQS").mkdir(exist_ok=True)
        rel = "ISMS_F003_Checkliste AM_ISO 27001.xlsx"
        fixtures.dqs_iso_checkliste(tpl / "DQS" / rel)
        self.addCleanup(lambda: (tpl / "DQS" / rel).unlink())
        aid = audits.create_draft("DQS")["id"]
        sd = {"Organisation": "Eins GmbH", "Standard1": "ISO 27001", "Stand1": "2022", "Auditart1": "Rezertifizierungsaudit",
              "Auditleiter": "Ben Hücker", "Von": "2027-03-01", "Bis": "2027-03-02", "DQSAZ": "AZ-78"}
        audits.update_stammdaten(aid, sd)
        fs = [{"einstufung": "NC B", "kriterium": "ISO 27001 A.5.15", "kriterium_weitere": "A.5.01, A.8.05",
               "sachverhalt": "Zugänge werden nicht rezertifiziert.", "nr": 1},
              {"einstufung": "Verbesserungspotenzial (VP)", "kriterium": "ISO 27001 A.5.15", "kriterium_weitere": "A.8.05",
               "sachverhalt": "MFA nur teilweise.", "nr": 2},
              {"einstufung": "Positive Feststellung", "kriterium": "ISO 27001 6.1", "sachverhalt": "Gutes Risikomanagement.", "nr": 3}]
        with db.tx() as con:
            for i, f in enumerate(fs):
                con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (aid, "feststellung", db.j(f), i, db.now(), db.now()))
        audits.confirm(aid)
        pfad = Path(audits.create_audit_folder(aid)["ordner"]) / rel
        dqs_checkliste.ausgeben(aid)
        ws = openpyxl.load_workbook(pfad)["Annex A"]
        spalte = [ws[f"G{r}"].value for r in (9, 10, 11)]
        self.assertEqual(spalte.count("nc2"), 1)                     # nicht auch auf den weiteren Controls
        self.assertEqual(ws["G10"].value, "nc2")                      # Hauptbezug
        self.assertEqual(ws["G11"].value, "OFI")                      # Hauptbezug belegt → nächstes freies Control
        self.assertNotIn(ws["G9"].value, ("nc2", "OFI", "NC1"))
        v = dqs_checkliste.ansicht(aid)
        self.assertEqual(v["fs_zellen"], ["G10", "G11"])
        self.assertTrue(v["zeilen"][1]["felder"]["G"]["fs"])
        # eigene NC-Bewertung ohne Feststellung: still verworfen (Ben 18.12.: „alles andere überbügeln“)
        dqs_checkliste.feld_setzen(aid, "G9", "NC1")
        self.assertNotIn("G9", dqs_checkliste.zustand(aid).get("eigen") or {})
        self.assertNotEqual(openpyxl.load_workbook(pfad)["Annex A"]["G9"].value, "NC1")
        # in Excel gesetzte Bewertungen: ohne Rückfrage durch die Feststellungen ersetzt
        wb = openpyxl.load_workbook(pfad)
        wb["Annex A"]["G9"] = "OFI"
        wb["Annex A"]["G10"] = "checked"
        wb.save(pfad)
        v = dqs_checkliste.ansicht(aid)
        self.assertEqual(v["abweichungen"], {})
        dqs_checkliste.ausgeben(aid)
        ws = openpyxl.load_workbook(pfad)["Annex A"]
        self.assertEqual(ws["G10"].value, "nc2")
        self.assertNotEqual(ws["G9"].value, "OFI")

    def test_139_dqs_auditierte_themen(self):
        """Ben (18.12.2026): Reiter „Auditierte Themen“ – je DQS-Prozess (K01–K04, P01–P14) ein Kasten mit eigenem Text, nur
        Sessions der Stufe 2, Referenzdokumente mit Datum/Version, Aktualisierung mit den Notizen, eigene Änderungen bleiben."""
        import re
        from app import dqs_bewertung, dqs_themen
        cfg = config.load()
        config.save({"ki_auswahl": {**(cfg.get("ki_auswahl") or {}), "dqs_themen": "aus"}})
        self.assertTrue(dqs_themen.hat_version_und_datum("Berechtigungskonzept, Version 2.1, 01.02.2027"))
        self.assertTrue(dqs_themen.hat_version_und_datum("IS-Leitlinie v1.3 vom März 2026"))
        self.assertFalse(dqs_themen.hat_version_und_datum("IS-Leitlinie vom 01.02.2027"))
        self.assertEqual(dqs_themen.themen_teilen("Netz; Sichere Konfiguration"), ["Netz", "Sichere Konfiguration"])
        aid = audits.create_draft("DQS")["id"]
        sd = {"Organisation": "Themen GmbH", "Standard1": "ISO 27001", "Stand1": "2022", "Auditart1": "Rezertifizierungsaudit",
              "Auditleiter": "Ben Hücker", "Von": "2027-03-01", "Bis": "2027-03-02", "DQSAZ": "AZ-78",
              "Stufe1Von": "2027-02-01", "Stufe1Bis": "2027-02-01"}
        audits.update_stammdaten(aid, sd)
        kz = planung._auditoren_kz(sd)[0][1]
        tag1 = {"datum": "2027-02-01", "stufe1": True, "zeilen": [
            {"uid": "s0", "von": "09:00", "bis": "10:00", "prozess": "Physische Sicherheit", "auditor": kz, "norm": "ISO 27001:2022 A.7.01"}]}
        tag = {"datum": "2027-03-01", "stufe": "audit", "zeilen": [
            {"uid": "s1", "von": "09:00", "bis": "10:00", "prozess": "Zugangssteuerung", "auditor": kz,
             "partner": "IT-Leitung", "norm": "ISO 27001:2022 A.5.15, A.8.05"},
            {"uid": "s2", "von": "10:00", "bis": "11:00", "prozess": "Zugangssteuerung (Fortsetzung)", "auditor": kz,
             "partner": "Jonas P. (ISB/DSB)", "norm": "ISO 27001:2022 A.5.18"},
            {"uid": "s4", "von": "11:00", "bis": "13:00", "auditor": kz, "partner": "IT-Leitung",
             "prozess": "System- und Netzwerksicherheit; Sichere Konfiguration; Anwendungs- und Systemsicherheit"}]}
        ein = lambda con, kind, d, pos: con.execute(
            "INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (aid, kind, db.j(d), pos, db.now(), db.now()))
        with db.tx() as con:
            ein(con, "audittag", tag1, 1)
            ein(con, "audittag", tag, 2)
            ein(con, "eigennotiz", {"session": "s0", "notiz": "In Stufe 1 wurde der Zutrittsschutz des Serverraums besprochen."}, 1)
            ein(con, "eigennotiz", {"session": "s1", "notiz": "Kennzahlen (KPIs)\nJe KPI sind folgende Angaben zu erfassen:\n"
                                    "Die Zugangssteuerung ist in der Berechtigungsrichtlinie geregelt. Rezertifizierung der Zugänge erfolgt halbjährlich. "
                                    "Die Managementbewertung vom 09.12.2026 wurde mit der Geschäftsführung besprochen.",
                                    "dokumente": "Berechtigungskonzept, Version 2.1, 01.02.2027\nScreenshot AD-Gruppen (Tagesaktuelle Einsicht während des Audits)\n"
                                                 "Managementbewertung H2 vom 25.09.2026 (Tagesaktuelle Einsicht während des Audits)\n"
                                                 "Maßnahme Rollenmodell, Status offen, fällig 29.01.2027"}, 2)
            ein(con, "eigennotiz", {"session": "s2", "notiz": "Stichprobe von fünf Austritten: Zugänge wurden zeitnah entzogen."}, 3)
            ein(con, "eigennotiz", {"session": "s4", "notiz": "Die Netzwerksegmentierung erfolgt über VLANs und eine zentrale Firewall. "
                                    "Die Härtung der Server folgt einer dokumentierten Baseline nach CIS. "
                                    "Vor jedem Release wird ein Penetrationstest der Webanwendung durchgeführt.",
                                    "dokumente": "Netzplan, Version 4, 01.02.2027\nHärtungsrichtlinie Server, Version 1.2, 15.01.2027"}, 4)
        with mock.patch.object(dqs_bewertung, "anstossen"):
            v = dqs_themen.ansicht(aid)
        nrn = [t["nr"] for t in v["themen"]]
        self.assertEqual(nrn[:4], ["K01", "K02", "K03", "K04"])
        self.assertIn("P14", nrn)
        th = {t["nr"]: t for t in v["themen"]}
        f = lambda nr: {x["feld"]: x["text"] for x in th[nr]["felder"]}
        p09 = f("P09")
        self.assertEqual(p09["thema"], "Identitäts- und Zugangsverwaltung")
        self.assertEqual(p09["gruppe"], "Betriebsprozesse")
        self.assertEqual(f("K01")["gruppe"], "Managementprozesse")
        self.assertEqual(p09["auditiert"], "Ja")
        self.assertIn("halbjährlich", p09["details"])
        self.assertIn("Austritten", p09["details"])
        self.assertNotIn("Managementbewertung", p09["details"])     # gehört zu K02, nicht kopiert
        self.assertNotIn("Kennzahlen (KPIs)", p09["details"])
        self.assertIn("Berechtigungskonzept, Version 2.1, 01.02.2027", p09["refdok"])
        self.assertNotIn("Screenshot", p09["refdok"])
        self.assertNotIn("fällig", p09["refdok"])
        self.assertEqual(p09["eigner"], "IT-Leitung, Jonas P. (ISB/DSB)")
        self.assertIn("A.5.15", p09["anforderungen"])
        k02 = f("K02")   # ohne eigene Session: passende Sätze/Dokumente aus den Stufe-2-Notizen
        self.assertIn("Managementbewertung", k02["details"])
        self.assertIn("Managementbewertung H2 vom 25.09.2026", k02["refdok"])
        # Stufe 1 zählt nicht
        self.assertFalse(th["P05"]["auditiert"])
        self.assertNotIn("Serverraum", f("P05")["details"])
        # Session mit mehreren Prozessen: getrennt, jeder mit eigenem Text
        netz, konf, anw = f("P06"), f("P08"), f("P07")
        self.assertIn("Firewall", netz["details"])
        self.assertNotIn("Härtung", netz["details"])
        self.assertIn("Härtung", konf["details"])
        self.assertNotIn("Firewall", konf["details"])
        self.assertIn("Penetrationstest", anw["details"])
        self.assertEqual(netz["refdok"], "Netzplan, Version 4, 01.02.2027")
        self.assertEqual(konf["refdok"], "Härtungsrichtlinie Server, Version 1.2, 15.01.2027")
        # eigene Änderung bleibt, neue Notiz → Vorschlag
        key = th["P09"]["key"]
        dqs_themen.feld_speichern(aid, key, "eigner", "Leitung IT-Betrieb")
        with db.tx() as con:
            con.execute("UPDATE items SET data=? WHERE audit_id=? AND kind='eigennotiz' AND position=3",
                        (db.j({"session": "s2", "notiz": "Stichprobe von fünf Austritten: Zugänge wurden zeitnah entzogen.",
                               "dokumente": "Berechtigungsliste Rev. 4 vom 15.01.2027"}), aid))
        frisch = lambda: {x["feld"]: x for x in next(t for t in dqs_themen.ansicht(aid)["themen"] if t["key"] == key)["felder"]}
        with mock.patch.object(dqs_bewertung, "anstossen"):
            g = frisch()
        self.assertEqual(g["eigner"]["text"], "Leitung IT-Betrieb")
        self.assertEqual(g["eigner"]["status"], "eigen")
        self.assertIn("Berechtigungsliste Rev. 4 vom 15.01.2027", g["refdok"]["text"])
        # KI-Antwort fließt in Auditdetails, Referenzdokumente und Anforderungen
        config.save({"ki_auswahl": {**(config.load().get("ki_auswahl") or {}), "dqs_themen": "lokal"}})
        from app import ki
        def frage(system, prompt, zweck, schema):
            keys = re.findall(r"key=(\w+)", prompt)
            return {"themen": [{"key": k, "auditdetails": f"Eigener Absatz {k}.", "referenzdokumente":
                                ["Rollenkonzept, Version 1.0, 03/2026", "Handbuch ohne Stand"], "anforderungen": ["DSGVO Art. 32"]} for k in keys]}
        with mock.patch.object(ki, "status", return_value={"bereit": True}), mock.patch.object(ki, "frage", side_effect=frage), \
                mock.patch.object(dqs_bewertung, "anstossen"):
            dqs_themen.aktualisieren(aid)
            g = frisch()
        self.assertEqual(g["details"]["text"], f"Eigener Absatz {key}.")
        self.assertIn("Rollenkonzept, Version 1.0, 03/2026", g["refdok"]["text"])
        self.assertNotIn("Handbuch ohne Stand", g["refdok"]["text"])
        self.assertIn("DSGVO Art. 32", g["anforderungen"]["text"])
        dqs_themen.vorschlag(aid, key, "eigner", True)
        with mock.patch.object(dqs_bewertung, "anstossen"):
            self.assertEqual(frisch()["eigner"]["status"], "auto")


class ImportInhaltTest(unittest.TestCase):
    """Ben (17.12.2026): Andere Dokumente als Beauftragung/Kalkulation/Kundeninfo liefern keine Stammdaten; ihr Inhalt
    geht in das passende Dokument der Auditdoku, Konflikte entscheidet Ben."""

    def test_inhalt_in_die_auditdoku(self):
        import base64
        from app import dokimport
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F251 - Freigabeprotokoll.docx"))
        audits.create_audit_folder(aid)
        ziel = next(p for p in Path(audits.get_audit(aid)["folder"]).glob("A00F251*.docx"))
        # hochgeladenes Exemplar: anderer Kopf (Organisation), Inhalt „TeamEmpfehlung“ ausgefüllt
        up = TMP / "upload_A00F251.docx"
        shutil.copy(ziel, up)
        wd = wordsync.WordDoc(up)
        wd.formfields["ZNR"][0].set_text("4410000099")
        ff = wd.formfields["TeamEmpfehlung"][0]
        ff.set_index(ff.entries().index("den Fortbestand"))
        wd.save()
        r = dokimport.analysieren(aid, [{"name": "A00F251 - Freigabeprotokoll alt.docx", "daten": base64.b64encode(up.read_bytes()).decode()}])
        d = r["lauf"]["dateien"][0]
        self.assertEqual(d["werte"], [])                         # Kopf (Stammdaten) wird nicht übernommen
        self.assertTrue(d.get("kopf_ignoriert"))
        ih = d["inhalt"]
        self.assertTrue(ih["datei"].startswith("A00F251"))
        f = next(x for x in ih["felder"] if x["name"] == "TeamEmpfehlung")
        self.assertEqual((f["wert"], f["status"]), ("den Fortbestand", "neu"))
        self.assertFalse(any(x["name"] in ("Organisation", "ZNR") for x in ih["felder"]))
        res = dokimport.uebernehmen(aid, r["lauf"]["id"])
        self.assertTrue(any("TeamEmpfehlung" in x for x in res["ergebnis"]["inhalte"]))
        self.assertNotEqual(audits.get_audit(aid)["stammdaten"].get("ZNR1"), "4410000099")
        vals = wordsync.read_values(wordsync.WordDoc(ziel), {"TeamEmpfehlung": {"typ": "auswahl"}}, {})
        self.assertEqual(vals["TeamEmpfehlung"]["wert"], "den Fortbestand")
        # zweiter Upload mit anderem Inhalt → Konflikt, ohne Entscheidung keine Übernahme
        wd = wordsync.WordDoc(up)
        ff = wd.formfields["TeamEmpfehlung"][0]
        ff.set_index(ff.entries().index("die Erteilung"))
        wd.save()
        r = dokimport.analysieren(aid, [{"name": "A00F251 - Freigabeprotokoll neu.docx", "daten": base64.b64encode(up.read_bytes()).decode()}])
        d = r["lauf"]["dateien"][0]
        f = next(x for x in d["inhalt"]["felder"] if x["name"] == "TeamEmpfehlung")
        self.assertEqual(f["status"], "konflikt")
        # Ben (17.12.2026): Zielkonflikte halten die Übernahme nicht auf, sie werden im Dokument zur Wahl A/B markiert
        from app import imp_inhalt, dokfelder
        res = dokimport.uebernehmen(aid, r["lauf"]["id"])
        self.assertEqual(res["ergebnis"]["zielkonflikte"], 1)
        vals = wordsync.read_values(wordsync.WordDoc(ziel), {"TeamEmpfehlung": {"typ": "auswahl"}}, {})
        self.assertEqual(vals["TeamEmpfehlung"]["wert"], "den Fortbestand")   # bis zur Wahl bleibt die Auditdoku
        doc_id = db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND rel_path=?", (aid, ziel.name)).fetchone()[0]
        v = dokfelder.ansicht(aid, doc_id)
        self.assertEqual([k["feldname"] for k in v["importkonflikte"]], ["TeamEmpfehlung"])
        fk = next(x for x in v["felder"] if x["name"] == "TeamEmpfehlung")["importkonflikt"]
        self.assertEqual((fk["a"], fk["b"]), ("den Fortbestand", "die Erteilung"))
        self.assertEqual(imp_inhalt.konflikt_entscheiden(aid, fk["id"], "b"), {"offen": 0})
        vals = wordsync.read_values(wordsync.WordDoc(ziel), {"TeamEmpfehlung": {"typ": "auswahl"}}, {})
        self.assertEqual(vals["TeamEmpfehlung"]["wert"], "die Erteilung")     # B = Upload
        self.assertEqual(dokfelder.ansicht(aid, doc_id)["importkonflikte"], [])
        with self.assertRaises(audits.Fehler):
            imp_inhalt.konflikt_entscheiden(aid, fk["id"], "a")               # schon entschieden

    def test_na_im_upload_wird_als_na_uebernommen(self):
        """Ben (17.12.2026): Mit n.A. gekennzeichnete Felder werden auch als n.A. übernommen."""
        import base64
        from app import dokimport
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F241 - NK Management.docx"))
        audits.create_audit_folder(aid)
        ziel = docpath(aid, "A00F241 - NK Management.docx")
        up = TMP / "upload_na_A00F241.docx"
        shutil.copy(ziel, up)
        wd = wordsync.WordDoc(up)
        wd.formfields["Sachverhalt"][0].set_text("n.a.")
        wd.save()
        r = dokimport.analysieren(aid, [{"name": "A00F241 - NK Management alt.docx", "daten": base64.b64encode(up.read_bytes()).decode()}])
        d = r["lauf"]["dateien"][0]
        f = next(x for x in d["inhalt"]["felder"] if x["name"] == "Sachverhalt")
        self.assertEqual((f["wert"], f["status"], f.get("na")), ("n.A.", "neu", True))
        dokimport.uebernehmen(aid, r["lauf"]["id"])
        doc_id = db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND rel_path=?", (aid, ziel.name)).fetchone()[0]
        g = {x["name"]: x for x in dokfelder.ansicht(aid, doc_id)["felder"]}["Sachverhalt"]
        self.assertTrue(g.get("na"))
        self.assertEqual(wordsync.read_values(wordsync.WordDoc(ziel), {}, {"Sachverhalt": "Sachverhalt"})["Sachverhalt"]["wert"], "n.A.")

    def test_tabellen_und_freitext_in_die_auditdoku(self):
        """Ben (17.12.2026): Auch Tabellen und freier Text der hochgeladenen Dokumente gehen in die Auditdoku."""
        import base64
        from docx import Document
        from app import dokimport, imp_inhalt
        aid = new_confirmed(("A00F200 - Stammdatenblatt.docx", "A00F251 - Freigabeprotokoll.docx"))
        audits.create_audit_folder(aid)
        a = audits.get_audit(aid)
        ziel = next(p for p in Path(a["folder"]).glob("A00F251*.docx"))
        # Auditdokument: Abschnitt „Bemerkungen“ und eine freie Tabelle mit leerer Zeile (wie in einer Vorlage)
        doc = Document(str(ziel))
        doc.add_paragraph("Bemerkungen zur Prüfung")
        doc.add_paragraph("Schlusswort der Vorlage")
        t = doc.add_table(rows=2, cols=2)
        t.cell(0, 0).text, t.cell(0, 1).text = "Dokument", "Bewertung"
        doc.save(str(ziel))
        doc_id = db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND rel_path=?", (aid, ziel.name)).fetchone()[0]
        audits.sync_document(aid, doc_id, force=True)
        # Upload: Tabelle ausgefüllt, eine Zeile mehr, Text unter „Bemerkungen“
        up = TMP / "upload_tab_A00F251.docx"
        shutil.copy(ziel, up)
        doc = Document(str(up))
        t = doc.tables[-1]
        t.cell(1, 0).text, t.cell(1, 1).text = "ISMS-Handbuch", "angemessen"
        r = t.add_row()
        r.cells[0].text, r.cells[1].text = "Risikoanalyse", "vollständig"
        bem = next(p for p in doc.paragraphs if p.text == "Bemerkungen zur Prüfung")
        neu = bem.insert_paragraph_before("x")
        bem._p.addnext(neu._p)
        neu.text = "Keine Auffälligkeiten in der Dokumentation."
        doc.save(str(up))
        r = dokimport.analysieren(aid, [{"name": "A00F251 - Freigabeprotokoll Upload.docx", "daten": base64.b64encode(up.read_bytes()).decode()}])
        d = r["lauf"]["dateien"][0]
        st = {(x["art"], x["status"]) for x in d["inhalt"]["felder"] if x.get("art")}
        self.assertEqual(st, {("zelle", "neu"), ("zeile", "neu"), ("text", "neu")})
        txt = next(x for x in d["inhalt"]["felder"] if x.get("art") == "text")
        self.assertIn("Bemerkungen zur Prüfung", txt["label"])
        dokimport.uebernehmen(aid, r["lauf"]["id"])
        doc = Document(str(ziel))
        t = doc.tables[-1]
        self.assertEqual([[c.text for c in row.cells] for row in t.rows],
                         [["Dokument", "Bewertung"], ["ISMS-Handbuch", "angemessen"], ["Risikoanalyse", "vollständig"]])
        texte = [p.text for p in doc.paragraphs]
        i = texte.index("Bemerkungen zur Prüfung")
        self.assertEqual(texte[i + 1:i + 3], ["Keine Auffälligkeiten in der Dokumentation.", "Schlusswort der Vorlage"])
        self.assertTrue(list((Path(a["folder"]) / ".auditmanager" / "sicherungen").rglob("A00F251*")))
        # zweiter Upload mit anderer Bewertung → Konflikt; „Upload“ gewählt → ersetzt
        doc = Document(str(up))
        doc.tables[-1].cell(1, 1).text = "teilweise angemessen"
        doc.save(str(up))
        r = dokimport.analysieren(aid, [{"name": "A00F251 - Freigabeprotokoll Upload2.docx", "daten": base64.b64encode(up.read_bytes()).decode()}])
        d = r["lauf"]["dateien"][0]
        k = [x for x in d["inhalt"]["felder"] if x.get("art")]
        self.assertEqual([(x["art"], x["status"], x["aktuell"]) for x in k], [("zelle", "konflikt", "angemessen")])
        dokimport.uebernehmen(aid, r["lauf"]["id"])
        self.assertEqual(Document(str(ziel)).tables[-1].cell(1, 1).text, "angemessen")   # erst nach der Wahl
        ks = imp_inhalt.konflikte(aid, doc_id)
        self.assertEqual([(x["art"], x["a"], x["b"]) for x in ks], [("zelle", "angemessen", "teilweise angemessen")])
        imp_inhalt.konflikt_entscheiden(aid, ks[0]["id"], "b")
        self.assertEqual(Document(str(ziel)).tables[-1].cell(1, 1).text, "teilweise angemessen")


class ImportPdfZertifikatsbestellungTest(unittest.TestCase):
    """Ben (17.12.2026): PDF der Zertifikatsbestellung (BNetzA) – Karteikarten über die Standortliste abgleichen."""

    def test_karten_lesen_und_standorte_zuordnen(self):
        from app import imp_inhalt, standorte
        zeilen = ["Zertifikatsbestellung", "Organisation Beispiel AG", "Standort-Nr.: 1 Zertifikat-Registr.-Nr.:*", "Ja/",
                  "Firmierung: Nordwind GmbH & Co.KG Anzahl", "Nein", "Straße: Hafenweg 1", "PLZ Ort 12345, Musterstadt Papier Papier",
                  "Pdf", "Land: Deutschland A3 A4", "Geltungsbereich für die erste Sprache: Deutsch x", "Betrieb des Windparks",
                  "Nordwind", "Geltungsbereich für eine weitere Sprache: Englisch x 2", "Operation of the Nordwind wind farm",
                  "x_A00F261 - Zertifikatsbestellung.docx Rev. 15/06.26 4 / 5", "Geltungsbereich für eine weitere Sprache:",
                  "Standort-Nr.: 2 Zertifikat-Registr.-Nr.:*", "Firmierung: Südwind GmbH Anzahl", "Straße: Weg 2",
                  "PLZ Ort 54321 Neustadt Papier Papier", "Land: Deutschland A3 A4"]
        k = imp_inhalt._karten(zeilen)
        self.assertEqual(len(k), 2)
        self.assertEqual((k[0]["name"], k[0]["plzort"], k[0]["pdf1"], k[0]["scope1"], k[0]["pdf2"], k[0]["a3_2"]),
                         ("Nordwind GmbH & Co.KG", "12345 Musterstadt", "x", "Betrieb des Windparks Nordwind", "x", "2"))
        self.assertEqual(k[0]["scope2"], "Operation of the Nordwind wind farm")
        li = [{"name": "Beispiel AG", "zentrale": True, "ort": "Musterstadt"}, {"name": "Nordwind", "ort": "Hafenstadt"},
              {"name": "Beispiel AG", "ort": "Bilbao"}]
        self.assertEqual(imp_inhalt._standort_suchen(k[0], li, set()), 1)       # Kurzname ohne Rechtsform
        self.assertIsNone(imp_inhalt._standort_suchen({"name": "Beispiel Renovables AG", "plzort": "1 Berlin"}, li, set()))
        # Karteikarten je Standard: Karte k zeigt den k-ten für diesen Standard relevanten Standort
        sd = {"Organisation": "Beispiel AG", "Ort": "Musterstadt", "Standorte": [
            {"name": "A GmbH", "ort": "X", "dauer1": "8"}, {"name": "B GmbH", "ort": "Y", "dauer2": "4"}]}
        li2 = standorte.karte_setzen(sd, 1, "strasse", "Weg 9", 2)
        self.assertEqual([x.get("strasse") for x in li2 if x.get("name") == "B GmbH"], ["Weg 9"])
        li3 = standorte.karte_setzen(sd, 2, "name", "C GmbH", 2)
        self.assertEqual(next(x for x in li3 if x["name"] == "C GmbH")["standards"], [2])

    def test_reihenfolge_und_fehlende_karten_als_zielkonflikt(self):
        """Ben (17.12.2026): Reihenfolge der Karteikarten wie im Upload (A/B); Standorte ohne Karte im Upload → A/B."""
        from app import imp_inhalt, standorte
        aid = new_confirmed()
        sd = audits.get_audit(aid)["stammdaten"]
        audits.update_stammdaten(aid, {"Standorte": [
            {"name": "Nord GmbH", "strasse": "A 1", "plz": "11111", "ort": "Aort"},
            {"name": "Glas GmbH", "strasse": "", "plz": "", "ort": "Glasgow", "land": "UK"},
            {"name": "Ost GmbH", "strasse": "B 2", "plz": "22222", "ort": "Bort"}]})
        std = audits.get_audit(aid)["stammdaten"].get("Standard1")
        karten = [{"name": "Ost GmbH", "strasse": "B 2", "plzort": "22222 Bort"}, {"name": "Nord GmbH", "strasse": "A 1", "plzort": "11111 Aort"}]
        out, _ = imp_inhalt.standort_eintraege(aid, karten, std)
        ohne = [e for e in out if e["name"].endswith(":_ohne")]
        ord_ = next(e for e in out if e["name"].endswith(":reihenfolge"))
        self.assertEqual([e["standort"] for e in ohne], ["Glas GmbH"])
        self.assertEqual(ord_["wert"], "Ost GmbH → Nord GmbH")
        imp_inhalt.standorte_schreiben(aid, [ord_] + ohne)
        sd = audits.get_audit(aid)["stammdaten"]
        self.assertEqual([x["name"] for x in standorte.weitere(sd, 1)], ["Ost GmbH", "Nord GmbH"])
        self.assertIn("Glas GmbH", [x["name"] for x in standorte.weitere(sd)])     # bleibt in der Liste


if __name__ == "__main__":
    unittest.main()
