"""Tests Auditplanvorschlag aus gewählten Audittagen (Ben, 18.12.2026). Ausführen: python3 -m unittest discover -s tests"""
from __future__ import annotations

import base64
import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_workflow as tw  # noqa: E402
from app import audits, planung, planvorschlag  # noqa: E402


def setUpModule():
    try:
        tw.setUpModule()
    except FileExistsError:
        pass


def personen_minuten(tage):
    """wie die Auswertung der App: Dauer × Anzahl Kürzel, „Anrechenbar: Nein“ zählt nicht."""
    s = 0
    for t in tage:
        for z in t["zeilen"]:
            if z.get("anrechenbar") is False:
                continue
            k = [x for x in str(z.get("auditor") or "").split(",") if x.strip()]
            s += (z.get("dauer") or 0) * len(k)
    return s


def zyklus_xlsx() -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Auditzyklusplan"
    ws.append(["Auditzyklusplan ISO 27001"])
    ws.append(["Nr.", "Prozess", "2025 (E)", "2026 (F1)", "2027 (F2)"])
    ws.append(["K01", "Kontext und ISMS", "x", "x", "x"])
    ws.append(["K02", "Führungs- und Steuerungsprozess", "x", "", "x"])
    ws.append(["P01", "Personalsicherheit", "x", "x", ""])
    ws.append(["P02", "Physische Sicherheit", "x", "-", "x"])
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


class PlanvorschlagTest(unittest.TestCase):

    def test_tnc_zwei_auditoren(self):
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Vorschlag AG", "Standard1": "ISO 27001", "Auditart1": "Rezertifizierungsaudit",
                                       "Auditleiter": "Max Prüfer", "Auditor1": "Erika Muster",
                                       "Von": "2027-03-08", "Bis": "2027-03-12"})
        tage = ["2027-03-08", "2027-03-09", "2027-03-11", "2027-03-12"]   # Mo, Di, Do, Fr
        r = planvorschlag.erstellen(aid, {"audit": tage}, "08:30", {"audit": 64})
        self.assertEqual(r["tage"], 4)
        geplant = sorted(planung.tage(aid), key=lambda t: t["datum"])
        self.assertEqual([t["datum"] for t in geplant], tage)
        for i, t in enumerate(geplant):
            namen = [z["prozess"] for z in t["zeilen"]]
            self.assertEqual(namen[0], "Abstimmung des Audittages")
            self.assertEqual(namen[-1], "Ende des Audittages")
            self.assertEqual(t["zeilen"][-1]["dauer"], 0)
            abschluss = "Abschlussgespräch" if i == 3 else "Tagesabschlussgespräch"
            self.assertEqual(namen[-2], abschluss)
            self.assertEqual(namen[-3], "Auditorenzeit")
            self.assertEqual(t["zeilen"][-3]["dauer"], 30)
            self.assertEqual(t["beginn"], "08:30")
            # fachliche Sessions parallel: je Auditor eine Zeile mit einem Kürzel
            fach = [z for z in t["zeilen"] if z["prozess"] not in planvorschlag.RAHMEN]
            self.assertTrue(fach)
            self.assertTrue(all(z["auditor"] in ("MP", "EM") for z in fach))
            self.assertTrue(any(z.get("parallel") for z in fach))
        self.assertIn("Eröffnungsgespräch", [z["prozess"] for z in geplant[0]["zeilen"]])
        self.assertEqual(personen_minuten(geplant), 64 * 60)   # Summe = beauftragte Auditzeit
        self.assertIn("Kontext und ISMS", [z["prozess"] for t in geplant for z in t["zeilen"]])
        # zweiter Lauf: nur nach Rückfrage, alte Planung wird aufbewahrt
        r2 = planvorschlag.erstellen(aid, {"audit": tage[:2]}, "09:00", {"audit": 16})
        self.assertIn("rueckfrage", r2)
        r3 = planvorschlag.erstellen(aid, {"audit": tage[:2]}, "09:00", {"audit": 16}, ersetzen=True)
        self.assertEqual(r3["ersetzt"], 4)
        self.assertEqual(len(planung.tage(aid)), 2)
        self.assertTrue(planung._items(aid, "plansicherung"))

    def test_ein_auditor_ohne_auditorenzeit(self):
        aid = audits.create_draft()["id"]
        audits.update_stammdaten(aid, {"Organisation": "Solo GmbH", "Standard1": "ISO 27001", "Auditart1": "1. Überwachungsaudit",
                                       "Auditleiter": "Max Prüfer", "Von": "2027-05-03", "Bis": "2027-05-04"})
        r = planvorschlag.erstellen(aid, {"audit": ["2027-05-03", "2027-05-04"]}, "09:00", {"audit": 16})
        geplant = planung.tage(aid)
        namen = [z["prozess"] for t in geplant for z in t["zeilen"]]
        self.assertNotIn("Auditorenzeit", namen)
        self.assertIn("Pause", namen)
        self.assertEqual(personen_minuten(geplant), 16 * 60)
        # Überwachung: Pflichtthemen zuerst
        fach = [n for n in namen if n not in planvorschlag.RAHMEN]
        self.assertEqual(fach[0], "Kontext und ISMS")
        self.assertEqual(r["tage"], 2)

    def test_dqs_zyklusplan(self):
        aid = audits.create_draft("DQS")["id"]
        audits.update_stammdaten(aid, {"Organisation": "Zyklus GmbH", "Standard1": "ISO 27001", "Auditart1": "1. Überwachungsaudit",
                                       "Auditleiter": "Max Prüfer", "Von": "2026-06-15", "Bis": "2026-06-16"})
        sd = audits.get_audit(aid)["stammdaten"]
        z = planvorschlag.zyklus_lesen("Auditzyklusplan.xlsx", zyklus_xlsx())
        self.assertEqual(z["spalten"], ["2025 (E)", "2026 (F1)", "2027 (F2)"])
        self.assertEqual(planvorschlag.spalte_waehlen(z["spalten"], sd), "2026 (F1)")
        info = planvorschlag.zyklus_ablegen(aid, [{"name": "Auditzyklusplan.xlsx", "daten": base64.b64encode(zyklus_xlsx()).decode()}])
        self.assertEqual(info["spalte"], "2026 (F1)")
        self.assertEqual([p["nr"] for p in info["faellig"]], ["K01", "P01"])
        self.assertEqual(planung.info(aid, sd)["dqs_zyklus"]["spalte"], "2026 (F1)")
        r = planvorschlag.erstellen(aid, {"audit": ["2026-06-15", "2026-06-16"]}, "09:00", {"audit": 12})
        self.assertIn("Auditzyklusplan", r["herkunft"])
        namen = [z["prozess"] for t in planung.tage(aid) for z in t["zeilen"]]
        # Ben (20.12.2026): Prozessnummern nicht im Auditplan, intern in prozess_nr
        self.assertIn("Kontext und ISMS", namen)
        self.assertIn("Personalsicherheit", namen)
        self.assertNotIn("Führungs- und Steuerungsprozess", namen)
        self.assertIn("K01", [z.get("prozess_nr") for t in planung.tage(aid) for z in t["zeilen"]])
        pause = [z for t in planung.tage(aid) for z in t["zeilen"] if z["prozess"] == "Pause"]
        self.assertTrue(all(z.get("anrechenbar") is False for z in pause))
        self.assertEqual(personen_minuten(planung.tage(aid)), 12 * 60)
        # Spalte von Hand wählen
        info = planvorschlag.zyklus_spalte(aid, "2027 (F2)")
        self.assertEqual([p["nr"] for p in info["faellig"]], ["K01", "K02", "P02"])
        self.assertTrue(info["spalte_fest"])

    def test_zyklus_codes_ohne_jahr(self):
        rows = "Thema;E;F1;F2;W\nRisikomanagement;x;;x;x\nLieferanten;x;x;;x\n".encode()
        z = planvorschlag.zyklus_lesen("zyklus.csv", rows)
        sd = {"Auditart1": "2. Überwachungsaudit"}
        sp = planvorschlag.spalte_waehlen(z["spalten"], sd)
        self.assertEqual(sp, "F2")
        self.assertEqual([p["name"] for p in planvorschlag.faellig(z, sp)], ["Risikomanagement"])

    def test_unbekannte_datei(self):
        with self.assertRaises(audits.Fehler):
            planvorschlag.zyklus_lesen("x.csv", b"a;b\n1;2\n")


if __name__ == "__main__":
    unittest.main()
