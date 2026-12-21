"""Tests Auditplan Creator (Ben, 19.12.2026). Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from test_planvorschlag import personen_minuten  # noqa: E402
from app import audits, plancreator, planung  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


def anlegen(**extra):
    aid = audits.create_draft()["id"]
    sd = {"Organisation": "Netz AG", "Strasse": "Hauptstr. 1", "PLZ": "24768", "Ort": "Rendsburg",
          "Standard1": "ISO 27001", "Auditart1": "Rezertifizierungsaudit", "Auditleiter": "Max Prüfer",
          "Von": "2027-03-08", "Bis": "2027-03-12", "Beauftragt_Audit1": "40",
          "Standorte": [
              {"name": "Netz AG", "strasse": "Hauptstr. 1", "plz": "24768", "ort": "Rendsburg", "dauer1": "16,88"},
              {"name": "Netz AG Umspannwerk", "strasse": "Werkweg 2", "plz": "80331", "ort": "München", "dauer1": "8"},
              {"name": "Netz AG Leitstelle", "strasse": "Kai 3", "plz": "20095", "ort": "Hamburg", "dauer1": "13,12"},
          ]}
    sd.update(extra)
    audits.update_stammdaten(aid, sd)
    return aid


class RundenTest(unittest.TestCase):

    def test_halbe_stunden_summe_bleibt(self):
        r, rest = plancreator.runden([16.88, 15.12, 8.0], 40)
        self.assertEqual(r, [17.0, 15.0, 8.0])
        self.assertEqual(rest, 0)

    def test_aufrunden_wird_woanders_abgezogen(self):
        r, rest = plancreator.runden([16.88, 15.37, 8.0], 40)
        self.assertEqual(sum(r), 40)
        self.assertTrue(all(x * 2 == int(x * 2) for x in r))
        self.assertEqual(r[0], 17.0)

    def test_rest_bleibt_zum_verteilen(self):
        r, rest = plancreator.runden([16.88, 12.0, 8.0], 40)
        self.assertEqual(r, [17.0, 12.0, 8.0])
        self.assertEqual(rest, 3.0)

    def test_reihenfolge_hauptstandort_zuerst_dann_naechster(self):
        orte = [{"name": "A", "plz": "24768", "haupt": True}, {"name": "M", "plz": "80331"}, {"name": "H", "plz": "20095"}]
        self.assertEqual([o["name"] for o in plancreator.reihenfolge(orte)], ["A", "H", "M"])


class CreatorTest(unittest.TestCase):

    def test_basis_aus_standortliste(self):
        aid = anlegen()
        b = plancreator.basis(aid, [{"key": "1", "name": "ISO 27001", "soll": 40}])
        namen = [o["name"] for o in b["standorte"]]
        self.assertEqual(namen[0], "Netz AG")            # Hauptstandort zuerst
        self.assertTrue(b["standorte"][0]["haupt"])
        self.assertEqual(namen[1:], ["Netz AG Leitstelle", "Netz AG Umspannwerk"])   # Hamburg vor München
        self.assertEqual([o["gerundet"]["1"] for o in b["standorte"]], [17.0, 13.0, 8.0])
        self.assertEqual(b["rest"]["1"], 2.0)

    def test_plan_beginnt_am_hauptstandort_und_trifft_soll(self):
        aid = anlegen()
        tage = [{"datum": d, "beginn": "08:30", "ende": "17:00", "stufe": "audit"}
                for d in ("2027-03-08", "2027-03-09", "2027-03-10", "2027-03-11", "2027-03-12")]
        orte = [{"name": "Netz AG", "stunden": 19, "haupt": True}, {"name": "Netz AG Leitstelle", "stunden": 13},
                {"name": "Netz AG Umspannwerk", "stunden": 8}]
        r = plancreator.erstellen(aid, tage, orte, fahrzeit=30)
        geplant = planung.tage(aid)
        self.assertEqual(personen_minuten(geplant), 40 * 60)
        erster = geplant[0]["zeilen"]
        self.assertEqual(erster[0]["prozess"], "Abstimmung des Audittages")
        self.assertEqual(erster[0]["ort"], "Hauptstr. 1\n24768 Rendsburg")   # Anschrift, umbrochen (Ben, 20.12.2026)
        self.assertEqual(erster[1]["prozess"], "Eröffnungsgespräch")
        self.assertEqual(geplant[0]["beginn"], "08:30")
        # Standorte in der Reihenfolge: Hauptstandort, Leitstelle, Umspannwerk
        folge = []
        for t in geplant:
            for z in t["zeilen"]:
                if z.get("ort") and (not folge or folge[-1] != z["ort"]):
                    folge.append(z["ort"])
        self.assertEqual(folge, ["Hauptstr. 1\n24768 Rendsburg", "Kai 3\n20095 Hamburg", "Werkweg 2\n80331 München"])
        namen = [z["prozess"] for t in geplant for z in t["zeilen"]]
        # Ben (20.12.2026): Begehung als Zusammenfassung vorn, darunter ein Prozess der Liste
        beg = [z for t in geplant for z in t["zeilen"] if z.get("oberthema") == "Begehung Standort Netz AG Leitstelle"]
        self.assertTrue(beg and all(z["prozess"] in [x["thema"] for x in planung.themen()] for z in beg), beg)
        self.assertFalse([n for n in namen if n.startswith(("Begehung", "Stichproben", "Vertiefung"))
                          or n == "Klärung offener Punkte"], namen)
        self.assertEqual(geplant[-1]["zeilen"][-2]["prozess"], "Abschlussgespräch")
        # Zeit je Standort wie vorgegeben
        je = {x["name"]: x["geplant_h"] for x in r["je_standort"]}
        self.assertEqual(je, {"Netz AG": 19, "Netz AG Leitstelle": 13, "Netz AG Umspannwerk": 8})
        # Fahrten zählen nicht
        fahrten = [z for t in geplant for z in t["zeilen"] if z["prozess"].startswith("Fahrt ")]
        self.assertTrue(all(not z["auditor"] for z in fahrten))
        # zweiter Lauf nur nach Rückfrage
        self.assertIn("rueckfrage", plancreator.erstellen(aid, tage, orte))

    def test_zwei_auditoren_und_ueberzaehlige_tage(self):
        aid = anlegen(Auditor1="Erika Muster")
        tage = [{"datum": d, "beginn": "09:00", "ende": "17:30", "stufe": "audit"}
                for d in ("2027-03-08", "2027-03-09", "2027-03-10", "2027-03-11", "2027-03-12")]
        orte = [{"name": "Netz AG", "stunden": 12, "haupt": True}, {"name": "Netz AG Leitstelle", "stunden": 8}]
        r = plancreator.erstellen(aid, tage, orte)
        geplant = planung.tage(aid)
        self.assertEqual(personen_minuten(geplant), 20 * 60)
        # 20 Auditorenstunden bei zwei Auditoren füllen fünf Tage nicht: alle gewählten Tage bleiben, sie enden früher
        self.assertEqual(len(geplant), 5)
        self.assertTrue(all(any(z["prozess"] not in plancreator.RAHMEN and z["auditor"] for z in t["zeilen"]) for t in geplant))
        self.assertTrue(any("gleichmäßig früher" in h for h in r["hinweise"]))
        self.assertEqual(geplant[-1]["zeilen"][-2]["prozess"], "Abschlussgespräch")

    def test_zeit_je_standort_bleibt_bei_frueherem_tagesende(self):
        aid = anlegen(Auditor1="Erika Muster")
        tage = [{"datum": d, "beginn": "09:00", "ende": "17:30", "stufe": "audit"}
                for d in ("2027-03-08", "2027-03-09", "2027-03-10", "2027-03-11", "2027-03-12")]
        orte = [{"name": "Netz AG", "stunden": 21, "haupt": True}, {"name": "Netz AG Leitstelle", "stunden": 13},
                {"name": "Netz AG Umspannwerk", "stunden": 9.5}]
        r = plancreator.erstellen(aid, tage, orte)
        self.assertEqual({x["name"]: x["geplant_h"] for x in r["je_standort"]},
                         {"Netz AG": 21, "Netz AG Leitstelle": 13, "Netz AG Umspannwerk": 9.5})
        self.assertEqual(personen_minuten(planung.tage(aid)), int(43.5 * 60))
        self.assertFalse([z for t in planung.tage(aid) for z in t["zeilen"]
                          if z["dauer"] == 0 and z["prozess"] != "Ende des Audittages"])

    def test_nur_stufe1_am_hauptstandort(self):
        aid = anlegen(ddAuditStufe1="Vor-Ort-Besuch", Stufe1Von="2027-02-01", Stufe1Bis="2027-02-01")
        r = plancreator.erstellen(aid, [{"datum": "2027-02-01", "beginn": "09:00", "ende": "17:30", "stufe": "stufe1"}],
                                  [{"name": "Netz AG", "stunden": 0, "haupt": True}], soll_s1=6)
        t = planung.tage(aid)
        self.assertEqual(r["tage"], 1)
        self.assertTrue(t[0]["stufe1"])
        self.assertEqual(personen_minuten(t), 6 * 60)
        self.assertEqual({z.get("ort") for z in t[0]["zeilen"]}, {"Hauptstr. 1\n24768 Rendsburg"})

    def test_verfuegbarkeit_je_auditor(self):
        aid = anlegen(Auditor1="Erika Muster")
        tage = [{"datum": d, "beginn": "09:00", "ende": "17:30", "stufe": "audit", "auditoren": av}
                for d, av in (("2027-03-08", ["MP", "EM"]), ("2027-03-09", ["MP", "EM"]), ("2027-03-10", ["MP"]))]
        orte = [{"name": "Netz AG", "stunden": 24, "haupt": True}, {"name": "Netz AG Leitstelle", "stunden": 12}]
        plancreator.erstellen(aid, tage, orte)
        geplant = planung.tage(aid)
        self.assertEqual(personen_minuten(geplant), 36 * 60)
        dritter = [z for z in geplant[2]["zeilen"] if z.get("auditor")]
        self.assertTrue(dritter)
        self.assertTrue(all("EM" not in z["auditor"] for z in dritter))
        self.assertNotIn("Auditorenzeit", [z["prozess"] for z in geplant[2]["zeilen"]])
        self.assertTrue(any("EM" in z["auditor"] for z in geplant[0]["zeilen"]))

    def test_keine_doppelten_lueckenfueller(self):
        """Ben (20.12.2026): zweimal „Klärung offener Punkte“ hintereinander geht nicht."""
        aid = anlegen(ddAuditStufe1="Vor-Ort-Besuch", Stufe1Von="2027-02-01", Stufe1Bis="2027-02-02")
        plancreator.erstellen(aid, [{"datum": d, "beginn": "09:00", "ende": "17:30", "stufe": "stufe1"}
                                    for d in ("2027-02-01", "2027-02-02")],
                              [{"name": "Netz AG", "stunden": 0, "haupt": True}], soll_s1=16)
        t = planung.tage(aid)
        self.assertEqual(personen_minuten(t), 16 * 60)
        for tag in t:
            namen = [z["prozess"] for z in tag["zeilen"]]
            for a, b in zip(namen, namen[1:]):
                self.assertFalse(a == b, namen)
            self.assertLessEqual(namen.count("Klärung offener Punkte"), 1, namen)

    def test_lueckenfueller_verlaengert_session_davor(self):
        z = lambda p, d, **x: {"prozess": p, "dauer": d, "auditor": "MP", "ort": "A", **x}
        out = plancreator.fueller_verbinden([z("Thema 1", 60), z("Klärung offener Punkte", 60, _fueller=True),
                                             z("Klärung offener Punkte", 45, _fueller=True), z("Tagesabschlussgespräch", 30)])
        self.assertEqual([(x["prozess"], x["dauer"]) for x in out], [("Thema 1", 165), ("Tagesabschlussgespräch", 30)])
        self.assertFalse(any("_fueller" in x for x in out))

    def test_klaerung_offener_punkte_hoechstens_einmal(self):
        """Ben (20.12.2026, METZ CONNECT: viermal „Klärung offener Punkte“ nach der Pause). Über viele Konstellationen
        darf die Session höchstens einmal im ganzen Plan stehen und nie zweimal hintereinander gleich heißen."""
        from app import stufe1
        sd = {"Organisation": "METZ", "Strasse": "Im Tal 2", "PLZ": "78176", "Ort": "Blumberg",
              "Auditleiter": "Benjamin Hücker", "Auditor1": "Günter Holzhauser"}
        orte = lambda m: [{"name": "METZ", "minuten": m, "haupt": True, "adresse": "Im Tal 2\n78176 Blumberg"}]
        faelle = 0
        for n_tage in (1, 2, 3):
            for stunden in (6, 8, 12, 16, 20, 24):
                for verf in (["BH"], None):
                    for ergaenzt in (0, 3):
                        for dqs in (False, True):
                            tage = [{"datum": f"2026-12-{21 + i}", "beginn": "08:30", "ende": "17:00",
                                     **({"auditoren": verf} if verf else {})} for i in range(n_tage)]
                            ses = stufe1.sessions([{"prozess": f"Ergänzung {i}", "norm": "x"} for i in range(ergaenzt)])
                            r = plancreator.bauen_tage(tage, orte(stunden * 60), sd, ses, 30, dqs)
                            alle = [z["prozess"] for t in r["tage"] for z in t["zeilen"]]
                            self.assertLessEqual(alle.count("Klärung offener Punkte"), 1, (n_tage, stunden, verf, alle))
                            for t in r["tage"]:
                                namen = [z["prozess"] for z in t["zeilen"] if not z.get("parallel")]
                                for a, b in zip(namen, namen[1:]):
                                    self.assertNotEqual(a, b, (n_tage, stunden, verf, namen))
                            faelle += 1
        self.assertEqual(faelle, 144)

    def test_einmal_klaerung_ueber_tage(self):
        z = lambda p, d: {"prozess": p, "dauer": d, "auditor": "BH"}
        tage = [{"zeilen": [z("Thema A", 60), z("Pause", 30), z("Klärung offener Punkte", 60)]},
                {"zeilen": [z("Thema B", 60), z("Pause", 30), z("Klärung offener Punkte", 60), z("Abschlussgespräch", 30)]},
                {"zeilen": [z("Abstimmung des Audittages", 30), z("Klärung offener Punkte", 60)]}]
        plancreator.einmal_klaerung(tage)
        self.assertEqual([(x["prozess"], x["dauer"]) for x in tage[1]["zeilen"]],
                         [("Thema B", 120), ("Pause", 30), ("Abschlussgespräch", 30)])
        self.assertEqual(tage[2]["zeilen"][1]["prozess"], "Vertiefung: Thema B")
        alle = [x["prozess"] for t in tage for x in t["zeilen"]]
        self.assertEqual(alle.count("Klärung offener Punkte"), 1)

    def test_kein_hinweis_fuer_abgewaehlten_auditor(self):
        aid = anlegen(Auditor1="Günter Holzhauser", ddAuditStufe1="Vor-Ort-Besuch", Stufe1Von="2027-02-01",
                      Stufe1Bis="2027-02-02")
        r = plancreator.erstellen(aid, [{"datum": d, "beginn": "08:30", "ende": "17:00", "stufe": "stufe1",
                                         "auditoren": ["MP"]} for d in ("2027-02-01", "2027-02-02")],
                                  [{"name": "Netz AG", "stunden": 0, "haupt": True}], soll_s1=16)
        # Ben (20.12.2026): bewusst nicht angehakt heißt „nicht dabei“ – kein Hinweis
        self.assertFalse(any("Günter Holzhauser" in h for h in r["hinweise"]), r["hinweise"])

    def test_gleiche_firmierung_am_selben_ort(self):
        # aus der lokalen Änderung auf Bens Mac übernommen (20.12.2026, 19:20). Ben: vier Standorte gleicher Firmierung in derselben PLZ fielen zu einer Zeile zusammen
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {
            "Organisation": "Muster Werk GmbH", "Strasse": "Talweg 1", "PLZ": "12345", "Ort": "Musterstadt",
            "Standard1": "ISO 27001", "Auditart1": "Rezertifizierungsaudit", "Auditleiter": "Max Prüfer",
            "Von": "2027-03-01", "Bis": "2027-03-05", "Beauftragt_Audit1": "40",
            "Standorte": [
                {"name": "Muster Werk GmbH", "strasse": "Talweg 1", "plz": "12345", "ort": "Musterstadt", "az": "100", "dauer1": "10"},
                {"name": "Muster Werk GmbH", "strasse": "Ahornweg 5", "plz": "12345", "ort": "Musterstadt", "az": "101", "dauer1": "10"},
                {"name": "Muster Werk GmbH", "strasse": "Nordring 9", "plz": "12345", "ort": "Musterstadt", "az": "102", "dauer1": "12"},
                {"name": "Muster Werk GmbH", "strasse": "Birkenstr. 3", "plz": "12345", "ort": "Musterstadt", "az": "103", "dauer1": "8"},
            ]})
        b = plancreator.basis(aid, [{"key": "1", "name": "ISO 27001", "soll": 40}])
        self.assertEqual(len(b["standorte"]), 4)
        self.assertEqual(len({o["key"] for o in b["standorte"]}), 4)
        self.assertTrue(b["standorte"][0]["haupt"])
        self.assertEqual(sorted(o["gerundet"]["1"] for o in b["standorte"]), [8.0, 10.0, 10.0, 12.0])
        self.assertIn("Ahornweg 5", " ".join(o["ort"] for o in b["standorte"]))
        tage = [{"datum": d, "beginn": "08:30", "ende": "17:00", "stufe": "audit"}
                for d in ("2027-03-01", "2027-03-02", "2027-03-03", "2027-03-04", "2027-03-05")]
        orte = [{"name": o["name"], "adresse": o["adresse"], "haupt": o["haupt"], "stunden": o["gerundet"]["1"]}
                for o in b["standorte"]]
        plancreator.erstellen(aid, tage, orte, fahrzeit=30)
        anschriften = {z["ort"] for t in planung.tage(aid) for z in t["zeilen"] if z.get("ort")}
        self.assertEqual(anschriften, {"Talweg 1\n12345 Musterstadt", "Ahornweg 5\n12345 Musterstadt",
                                       "Nordring 9\n12345 Musterstadt", "Birkenstr. 3\n12345 Musterstadt"})

    def test_mehrere_standorte_gleicher_firmierung(self):
        """Ben (20.12.2026, METZ CONNECT): Sitz + 3 Standorte mit gleicher Firmierung und gleichem Ort – alle müssen
        im Creator erscheinen und eigene Anschriften im Plan bekommen."""
        aid = anlegen(Organisation="METZ CONNECT GmbH", Strasse="Im Tal 2", PLZ="78176", Ort="Blumberg", Standorte=[
            {"name": "METZ CONNECT GmbH", "strasse": "Ottilienweg 9", "plz": "78176", "ort": "Blumberg", "az": "31640247", "dauer1": "8"},
            {"name": "METZ CONNECT GmbH", "strasse": "Nordwerk 1", "plz": "78176", "ort": "Blumberg", "az": "31640248", "dauer1": "8"},
            {"name": "METZ CONNECT GmbH", "strasse": "Vogelherd 3", "plz": "78176", "ort": "Blumberg", "az": "31640249", "dauer1": "8"}])
        b = plancreator.basis(aid, [{"key": "1", "name": "ISO 27001", "soll": 40}])
        self.assertEqual(len(b["standorte"]), 4)
        self.assertEqual(len({o["key"] for o in b["standorte"]}), 4)
        self.assertTrue(b["standorte"][0]["haupt"])
        self.assertIn("Ottilienweg 9", " ".join(o["name"] for o in b["standorte"]))
        orte = [{"name": o["name"], "haupt": o["haupt"], "adresse": o["adresse"], "stunden": 10} for o in b["standorte"]]
        tage = [{"datum": d, "beginn": "08:30", "ende": "17:00", "stufe": "audit", **({"remote": True} if d == "2027-03-12" else {})}
                for d in ("2027-03-08", "2027-03-09", "2027-03-10", "2027-03-11", "2027-03-12")]
        plancreator.erstellen(aid, tage, orte)
        geplant = planung.tage(aid)
        adressen = {z.get("ort") for t in geplant for z in t["zeilen"]}
        for a in ("Im Tal 2\n78176 Blumberg", "Ottilienweg 9\n78176 Blumberg", "Nordwerk 1\n78176 Blumberg",
                  "Vogelherd 3\n78176 Blumberg"):
            self.assertIn(a, adressen)
        # Remote-Tag: alle Sessions remote, keine Fahrt
        letzter = [z for z in geplant[-1]["zeilen"] if z["prozess"] not in ("Pause", "Ende des Audittages")]
        self.assertTrue(letzter and all(z.get("remote") for z in letzter))
        self.assertFalse([z for z in geplant[-1]["zeilen"] if z["prozess"].startswith("Fahrt ")])
        self.assertFalse(any(z.get("remote") for z in geplant[0]["zeilen"]))

    def test_dokumentenpruefung_ohne_dubletten(self):
        """Ben (20.12.2026): Haken „Dokumentenprüfung“ – Themen mit dokumentierter Information, Asset- und
        Risikomanagement; nichts darf doppelt erscheinen, die Auditzeit bleibt gleich."""
        from collections import Counter
        for auditor1 in ("", "Erika Muster"):
            aid = anlegen(**({"Auditor1": auditor1} if auditor1 else {}))
            tage = [{"datum": d, "beginn": "08:30", "ende": "17:00", "stufe": "audit",
                     **({"dokpruefung": True} if d in ("2027-03-08", "2027-03-09") else {})}
                    for d in ("2027-03-08", "2027-03-09", "2027-03-10", "2027-03-11", "2027-03-12")]
            orte = [{"name": "Netz AG", "stunden": 24, "haupt": True}, {"name": "Netz AG Leitstelle", "stunden": 13},
                    {"name": "Netz AG Umspannwerk", "stunden": 8}]
            r = plancreator.erstellen(aid, tage, orte)
            geplant = planung.tage(aid)
            self.assertEqual(personen_minuten(geplant), 45 * 60)
            dok = [z for t in geplant[:2] for z in t["zeilen"] if z.get("dokpruefung")]
            namen = [z["prozess"].replace("Dokumentenprüfung: ", "") for z in dok]
            self.assertEqual(namen[:1], ["Risikomanagement"])
            self.assertIn("Verwaltung der Werte (Asset Management)", namen)
            self.assertTrue(all(z.get("remote") and "Dokumentierte Information" in z.get("norm", "") for z in dok))
            self.assertFalse([z for t in geplant[:2] for z in t["zeilen"] if z["prozess"] in
                              ("Abstimmung des Audittages", "Eröffnungsgespräch", "Tagesabschlussgespräch")])
            # kein Thema doppelt – weder in der Dokumentenprüfung noch zwischen Dokumentenprüfung und vor Ort
            alle = Counter(z["prozess"].replace("Dokumentenprüfung: ", "") for t in geplant for z in t["zeilen"]
                           if z["prozess"] not in plancreator.RAHMEN and not z["prozess"].startswith(("Fahrt ", "Begehung ")))
            self.assertEqual({k: v for k, v in alle.items() if v > 1}, {}, r["hinweise"])
            self.assertEqual(geplant[2]["zeilen"][1]["prozess"], "Eröffnungsgespräch")
            self.assertEqual(sum(x["geplant_h"] for x in r["je_standort"]), 45)

    def test_dokumentenpruefung_fuellt_die_fenster(self):
        """Ben (20.12.2026, METZ): nur 6 Themen an 5 Dokumentenprüfungstagen, der letzte Tag endete um 36:30.
        „Es soll nichts frei bleiben, er soll die Zeitfenster planen, die ich angegeben habe.“"""
        from collections import Counter
        sd = {"Organisation": "METZ", "Strasse": "Im Tal 2", "PLZ": "78176", "Ort": "Blumberg",
              "Auditleiter": "Benjamin Hücker", "Auditor1": "Günter Holzhauser"}
        ses = ["F01 Führung und Strategie", "K01 Kontext der Organisation", "K03 Risikomanagement",
               "P02 Verwaltung der Werte (Asset Management)", "P03 Zugangssteuerung", "P04 IT-Betrieb",
               "P05 Netzwerksicherheit", "P06 Entwicklung", "P07 Physische Sicherheit", "P08 Personal", "P09 Lieferanten",
               "P10 Vorfallmanagement", "P11 Notfallmanagement", "S01 Internes Audit", "S02 Managementbewertung",
               "S03 Dokumentenlenkung"]
        tage = []
        for d in ("01", "02", "03", "04", "05", "08", "09", "10", "11", "12"):
            t = {"datum": f"2027-03-{d}", "beginn": "08:30", "ende": "17:00"}
            if d < "06":
                t.update(dokpruefung=True, auditoren=["BH"])
            elif d in ("11", "12"):
                t["auditoren"] = ["BH"]
            tage.append(t)
        orte = [{"name": "Sitz", "haupt": True, "minuten": 44 * 60, "adresse": "Im Tal 2\n78176 Blumberg"},
                {"name": "Ottilienweg", "minuten": 20 * 60, "adresse": "Ottilienweg 9"},
                {"name": "Nordwerk", "minuten": 24 * 60, "adresse": "Nordwerk"},
                {"name": "Vogelherd", "minuten": 12 * 60, "adresse": "Vogelherd 5"}]
        r = plancreator._mit_dokpruefung(tage, orte, sd, ses, 30, True, [], orte[0])
        self.assertEqual(personen_minuten(r["tage"]), 100 * 60, r["hinweise"])
        self.assertFalse([h for h in r["hinweise"] if "endet erst" in h], r["hinweise"])
        for t in r["tage"]:
            ende = plancreator._min(t["beginn"], 0) + sum(z["dauer"] for z in t["zeilen"] if not z.get("parallel"))
            self.assertLessEqual(ende, 17 * 60, t["datum"])
            if t.get("dokpruefung"):   # Dokumentenprüfungstage voll geplant
                self.assertEqual(ende, 17 * 60, t["datum"])
                self.assertGreaterEqual(len([z for z in t["zeilen"] if z.get("dokpruefung")]), 1)
                self.assertTrue(all(z.get("oberthema") == "Dokumentenprüfung" for z in t["zeilen"] if z.get("dokpruefung")))
                self.assertTrue(all("ISO 27001" in z.get("norm_dqs", "") for z in t["zeilen"] if z.get("dokpruefung")))
        alle = Counter(z["prozess"].replace("Dokumentenprüfung: ", "") for t in r["tage"] for z in t["zeilen"]
                       if z["prozess"] not in plancreator.RAHMEN and not z["prozess"].startswith(("Fahrt ", "Begehung ")))
        self.assertEqual({k: v for k, v in alle.items() if v > 1}, {})
        # Ben (20.12.2026): Managementrahmen (Kapitel 4–10) zuerst und gemeinsam, keine Auditorentrennung
        vor_ort = [z for t in r["tage"] if not t.get("dokpruefung") for z in t["zeilen"]
                   if z["prozess"] not in plancreator.RAHMEN and not z["prozess"].startswith(("Fahrt ", "Begehung "))]
        mr = [z for z in vor_ort if plancreator.ist_managementrahmen(z["prozess"])]
        self.assertTrue(mr)
        # an Tagen mit beiden Auditoren gemeinsam, nie parallel getrennt
        zwei = {id(z) for t in r["tage"] if t["datum"] in ("2027-03-08", "2027-03-09", "2027-03-10") for z in t["zeilen"]}
        self.assertTrue(all(not z.get("parallel") and (z["auditor"] == "BH, GH" or id(z) not in zwei) for z in mr), mr)
        self.assertEqual(vor_ort[:len(mr)], mr)
        self.assertFalse(plancreator.ist_managementrahmen("P04 IT-Betrieb"))
        self.assertFalse(plancreator.ist_managementrahmen("P08 Personal"))
        # Ben (20.12.2026): Prüfung Auditplan berücksichtigen – kein Kriterium rot
        rot = [k for k in plancreator.pruefung(r["tage"], 100 * 60, "2027-03-01", "2027-03-12") if k["ok"] is False]
        self.assertEqual(rot, [])

    def test_kurzer_tag_auditorenzeit_hoechstens_10_prozent(self):
        """Prüfung Auditplan Kriterium 5 (Ben: letzter Tag 08:30–11:15 mit zwei Auditoren)."""
        sd = {"Organisation": "X", "Auditleiter": "Benjamin Hücker", "Auditor1": "Günter Holzhauser"}
        tage = [{"datum": "2027-03-11", "beginn": "08:30", "ende": "17:00"},
                {"datum": "2027-03-12", "beginn": "08:30", "ende": "11:15"}]
        orte = [{"name": "Sitz", "haupt": True, "minuten": 2 * 8 * 60 + 2 * 165, "adresse": "A"}]
        r = plancreator.bauen(tage, orte, sd, ["P04 IT-Betrieb", "P05 Netzwerk", "P06 Entwicklung", "P07 Personal",
                                               "P08 Lieferanten", "P09 Vorfälle"], 30, True)
        rot = [k for k in plancreator.pruefung(r["tage"], orte[0]["minuten"]) if k["ok"] is False]
        self.assertEqual(rot, [], [(z["prozess"], z["dauer"], z["auditor"]) for t in r["tage"] for z in t["zeilen"]])

    def test_prozessnummern_nicht_im_auditplan(self):
        """Ben (20.12.2026): Prozessnummern („P13“, „K03“) dürfen im Auditplan nicht auftauchen, bleiben intern erhalten."""
        self.assertEqual(planung.ohne_prozessnummer("P13 Recht und Einhaltung (Compliance)"),
                         ("Recht und Einhaltung (Compliance)", "P13"))
        self.assertEqual(planung.ohne_prozessnummer("Dokumentenprüfung: K03 Risikomanagement"),
                         ("Dokumentenprüfung: Risikomanagement", "K03"))
        for t in ("ISO 27001 Kontext", "A.5.1 Leitlinien", "IT-Betrieb", "BSI 200-2 Methodik"):
            self.assertEqual(planung.ohne_prozessnummer(t), (t, ""))
        aid = anlegen()
        from app import eigennotizen
        eigennotizen._neu(aid, "audittag", {"datum": "2027-03-08", "beginn": "09:00", "zeilen": [
            {"uid": "x1", "prozess": "P14 Umgang mit Informationssicherheitsereignissen", "dauer": 45}]})
        z = planung.tage(aid)[0]["zeilen"][0]
        self.assertEqual((z["prozess"], z["prozess_nr"]), ("Umgang mit Informationssicherheitsereignissen", "P14"))
        self.assertEqual(planung.tage(aid)[0]["zeilen"][0]["prozess"], "Umgang mit Informationssicherheitsereignissen")

    def test_dqs_export_zusammenfassung_in_einer_zeile(self):
        """Ben (21.12.2026): Hauptthema und Unterthemen in einer Zeile, durch „;“ getrennt; mehrere Auditoren durch Komma."""
        from app import dqs_zeitplan, eigennotizen
        aid = anlegen(Auditor1="Erika Muster")
        eigennotizen._neu(aid, "audittag", {"datum": "2027-03-08", "beginn": "09:00", "zeilen": [
            {"uid": "a1", "prozess": "Physische Sicherheit\nPersonalsicherheit", "oberthema": "Begehung Standort Werk 5",
             "dauer": 90, "auditor": "MP, EM"}]})
        rows, hinweise = dqs_zeitplan.export_zeilen(aid, audits.get_audit(aid)["stammdaten"], [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][4], "Begehung Standort Werk 5; Physische Sicherheit; Personalsicherheit")
        self.assertEqual(rows[0][8], "Max Prüfer, Erika Muster")
        self.assertEqual((rows[0][1], rows[0][2]), ("09:00", "10:30"))
        self.assertIn("A.7", rows[0][5])
        self.assertFalse([h for h in hinweise if "mehrere Auditoren" in h])


class StandortAdresseTest(unittest.TestCase):
    """Ben (20.12.2026): Spalte „Standort“ = Anschrift, umbrochen auf 20 Zeichen."""

    def test_umbruch_20_zeichen(self):
        from app import standorte
        self.assertEqual(standorte.adresse_umbrochen({"name": "METZ CONNECT GmbH", "strasse": "Im Tal 2", "plz": "78176",
                                                       "ort": "Blumberg", "land": "Deutschland"}), "Im Tal 2\n78176 Blumberg")
        t = standorte.adresse_umbrochen({"strasse": "Hauptstraße 123-125 Gebäude B", "plz": "24768", "ort": "Rendsburg",
                                         "land": "Österreich"})
        self.assertTrue(all(len(x) <= 20 for x in t.split("\n")), t)
        self.assertTrue(t.endswith("Österreich"))

    def test_dqs_export_fuehrt_anschrift_auf_az_ort_zurueck(self):
        from app import dqs_zeitplan
        sd = {"Organisation": "Netz AG", "Strasse": "Hauptstr. 1", "PLZ": "24768", "Ort": "Rendsburg", "DQSAZ": "123456",
              "Standorte": [{"name": "Netz AG Leitstelle", "strasse": "Kai 3", "plz": "20095", "ort": "Hamburg", "az": "777"}]}
        orte = ["123456-Rendsburg", "777-Hamburg"]
        self.assertEqual(dqs_zeitplan.az_ort(sd, "Hauptstr. 1\n24768 Rendsburg", orte, orte[0]), "123456-Rendsburg")
        self.assertEqual(dqs_zeitplan.az_ort(sd, "Kai 3\n20095 Hamburg", orte, orte[0]), "777-Hamburg")
        self.assertEqual(dqs_zeitplan.az_ort(sd, "777-Hamburg", orte, orte[0]), "777-Hamburg")
        self.assertEqual(dqs_zeitplan.az_ort(sd, "Netz AG", orte, orte[0]), "123456-Rendsburg")
        self.assertEqual(dqs_zeitplan.az_ort(sd, "", orte, orte[0]), "123456-Rendsburg")



if __name__ == "__main__":
    unittest.main()


class Stufe1Test(unittest.TestCase):

    def test_pflichtpunkte_und_ergaenzungen_ohne_ki(self):
        from app import stufe1
        aid = anlegen(ddAuditStufe1="Vor-Ort-Besuch", Stufe1Von="2027-02-01", Stufe1Bis="2027-02-01",
                      Standard2="ITSiKat 1a", Konzern="Netz Holding")
        a = stufe1.ansicht(aid)
        self.assertEqual(len(a["pflicht"]), 6)
        self.assertTrue(all("17021-1" in p["norm"] for p in a["pflicht"]))
        self.assertFalse(a["recherche"]["vorhanden"])
        v = stufe1.vorschlagen(aid)["vorschlaege"]
        themen = [x["thema"] for x in v]
        self.assertTrue(any("Multi-Site" in t for t in themen))
        self.assertTrue(any("IT-Sicherheitskatalog" in t for t in themen))
        self.assertTrue(any("Konzern" in t for t in themen))
        wahl = [x for x in v if "Konzern" in x["thema"]]
        r = plancreator.erstellen(aid, [{"datum": "2027-02-01", "beginn": "09:00", "ende": "17:30", "stufe": "stufe1"}],
                                  [{"name": "Netz AG", "stunden": 0, "haupt": True}], soll_s1=8, stufe1_themen=wahl)
        namen = [z["prozess"] for t in planung.tage(aid) for z in t["zeilen"]]
        for p in stufe1.PFLICHT:
            self.assertIn(p[0], namen)
        self.assertIn(wahl[0]["thema"], namen)
        self.assertNotIn("Multi-Site", " ".join(namen))
        z = next(z for t in planung.tage(aid) for z in t["zeilen"] if z["prozess"] == stufe1.PFLICHT[0][0])
        self.assertIn("9.3.1.2.2 a)", z["norm"])
        self.assertFalse([h for h in r["hinweise"] if "passen zeitlich nicht" in h])

    def test_ergaenzungen_mit_ki_nutzen_unternehmensprofil(self):
        from unittest import mock
        from app import eigennotizen, ki, stufe1
        aid = anlegen(ddAuditStufe1="Vor-Ort-Besuch", Stufe1Von="2027-02-01", Stufe1Bis="2027-02-01")
        eigennotizen._neu(aid, "atrecherche", {"profil": "Stadtwerk mit eigenem Rechenzentrum.", "anlaesse": [], "am": "2027-01-10"})
        gesehen = {}

        def frage(system, prompt, zweck="", schema=None, bilder=None):
            gesehen["prompt"], gesehen["zweck"] = prompt, zweck
            return {"vorschlaege": [{"thema": "Betrieb des eigenen Rechenzentrums", "begruendung": "laut Profil", "norm": "ISO 27001 A.7"},
                                    {"thema": "Dokumentierte Informationen des ISMS", "begruendung": "doppelt", "norm": ""}]}
        with mock.patch.object(ki, "status", return_value={"bereit": True, "anbieter": "claude"}), \
                mock.patch.object(ki, "frage", side_effect=frage):
            v = stufe1.vorschlagen(aid)
        self.assertEqual(gesehen["zweck"], "planung_stufe1")
        self.assertIn("Stadtwerk mit eigenem Rechenzentrum", gesehen["prompt"])
        self.assertEqual([x["thema"] for x in v["vorschlaege"]], ["Betrieb des eigenen Rechenzentrums"])   # Pflichtpunkt nicht doppelt
        self.assertTrue(v["mit_profil"])
