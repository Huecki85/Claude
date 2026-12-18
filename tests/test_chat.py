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


class ChatBefehleTest(unittest.TestCase):
    """Befehle aus dem Chat (Ben, 18.12.2026): Vorschau, Ausführen per Klick, Rückgängig-fähig."""

    def _item(self, aid, kind, data):
        with db.tx() as c:
            cur = c.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                            (aid, kind, db.j(data), 1, db.now(), db.now()))
            return cur.lastrowid

    def test_befehl_wird_erkannt(self):
        aid = audits.create_draft()["id"]
        antwort = {"antwort": "Ich trage das ein.", "aenderungen": [], "befehle": [
            {"befehl": "sessions_setzen", "felder": [{"feld": "ort", "wert": "CEO, CTO, ISB"}], "ausser": ["Mittagspause"],
             "nur": [], "modus": "ersetzen"}, {"befehl": "loeschen_alles", "felder": [], "ausser": [], "nur": [], "modus": ""}]}
        with mock.patch.object(ki, "wahl", return_value="lokal"), mock.patch.object(ki, "frage", return_value=antwort) as f:
            r = chat.antworten(aid, "Trage in jede Session … ein")
        self.assertEqual([b["befehl"] for b in r["befehle"]], ["sessions_setzen"])   # unbekannte Befehle fallen weg
        self.assertIn("sessions_setzen", f.call_args[0][1])                          # Befehlskatalog steht im Prompt

    def test_sessions_setzen(self):
        from app import chat_befehle
        aid = audits.create_draft("DQS")["id"]
        tid = self._item(aid, "audittag", {"datum": "2027-03-10", "zeilen": [
            {"prozess": "Eröffnungsbesprechung"}, {"prozess": "Mittagspause"}, {"prozess": "Risikomanagement", "partner": "Alt"},
            {"prozess": "Auditorenzeit"}]})
        b = {"befehl": "sessions_setzen", "felder": [{"feld": "Bereich/Abteilung", "wert": "CEO, CTO, ISB"},
                                                      {"feld": "Teilnehmer", "wert": "A. Beispiel, B. Muster"}],
             "ausser": ["Mittagspause", "auditorenzeit"], "nur": [], "modus": "ersetzen"}
        v = chat_befehle.vorschau(aid, b)
        self.assertEqual({(a["thema"], a["feld"]) for a in v["aenderungen"]},
                         {("Eröffnungsbesprechung", "ort"), ("Eröffnungsbesprechung", "partner"),
                          ("Risikomanagement", "ort"), ("Risikomanagement", "partner")})
        self.assertEqual(len(v["ausgelassen"]), 2)
        # Vorschau schreibt nichts
        z = db.pj(db.conn().execute("SELECT data FROM items WHERE id=?", (tid,)).fetchone()["data"], {})["zeilen"]
        self.assertNotIn("ort", z[0])
        # inzwischen geändert -> bleibt
        d = db.pj(db.conn().execute("SELECT data FROM items WHERE id=?", (tid,)).fetchone()["data"], {})
        d["zeilen"][2]["partner"] = "Von Ben geändert"
        with db.tx() as c:
            c.execute("UPDATE items SET data=? WHERE id=?", (db.j(d), tid))
        r = chat_befehle.ausfuehren(aid, v)
        self.assertEqual(r["kind"], "audittag")
        self.assertTrue(any("nicht überschrieben" in h for h in r["hinweise"]))
        z = db.pj(db.conn().execute("SELECT data FROM items WHERE id=?", (tid,)).fetchone()["data"], {})["zeilen"]
        self.assertEqual(z[0]["ort"], "CEO, CTO, ISB")
        self.assertEqual(z[0]["partner"], "A. Beispiel, B. Muster")
        self.assertEqual(z[2]["partner"], "Von Ben geändert")
        self.assertNotIn("ort", z[1])
        self.assertNotIn("ort", z[3])

    def test_prozesse_auswerten(self):
        from app import chat_befehle
        prozesse = [{"nr": "P01", "prozess": "Risikomanagement", "eigner": "", "refdok": "Risikoleitlinie (Version 1.0)"},
                    {"nr": "P02", "prozess": "Zugangssteuerung", "eigner": "CTO", "refdok": ""}]
        gefunden = [
            {"name": "Risikoleitlinie", "version": "V 2.0", "freigabe": "2026-05-04", "eigner": "ISB", "prozesse": ["P01"]},
            {"name": "Risikoleitlinie", "version": "1.5", "freigabe": "", "eigner": "", "prozesse": ["P1"]},
            {"name": "Berechtigungskonzept", "version": "", "freigabe": "12.01.2026", "eigner": "IT-Leiter", "prozesse": ["P2"]},
            {"name": "Passwortrichtlinie", "version": "", "freigabe": "", "eigner": "CTO", "prozesse": ["P02"]},
            {"name": "Notfallhandbuch", "version": "3", "freigabe": "", "eigner": "", "prozesse": ["X99"]}]
        v = chat_befehle._prozesse_auswerten(prozesse, gefunden, [], 3)
        a = {x["nr"]: x for x in v["aenderungen"]}
        self.assertEqual(a["P01"]["refdok_neu"], "Risikoleitlinie (Version 2.0, Freigabe 04.05.2026)")   # ersetzt, neueste
        self.assertEqual(a["P01"]["eigner_neu"], "ISB")
        self.assertEqual(a["P02"]["refdok_neu"], "Berechtigungskonzept (Freigabe 12.01.2026)")
        self.assertEqual(a["P02"]["eigner_neu"], "CTO")                                        # vorhandener Eigner bleibt
        self.assertIn("IT-Leiter", a["P02"]["hinweis"])
        self.assertEqual(v["ohne_version"], ["Passwortrichtlinie"])
        self.assertEqual(v["ohne_prozess"], ["Notfallhandbuch (Version 3)"])

    def test_prozesse_dokumente_mit_ki(self):
        from app import chat_befehle, dqs_prozesse
        aid = audits.create_draft("DQS")["id"]
        self._item(aid, "eigennotiz", {"session": "s1", "notiz": "Eingesehen: Informationssicherheitsleitlinie V3.1 vom "
                                                                  "01.02.2026, Eigner ISB.", "dokumente": ""})
        p = dqs_prozesse.aufbauen(aid)["prozesse"][0]
        antwort = {"dokumente": [{"name": "Informationssicherheitsleitlinie", "version": "3.1", "freigabe": "01.02.2026",
                                  "eigner": "ISB", "prozesse": [p["nr"]]}]}
        with mock.patch.object(ki, "wahl", return_value="lokal"), mock.patch.object(ki, "frage", return_value=antwort):
            v = chat_befehle.vorschau(aid, {"befehl": "prozesse_dokumente"})
        self.assertTrue(any(x["prozess"] == p["prozess"] for x in v["aenderungen"]))
        self.assertTrue(all(x["eigner_neu"] for x in v["aenderungen"]))   # Ben (18.12.): überall ein Eigner
        r = chat_befehle.ausfuehren(aid, v)
        self.assertEqual(r["hinweise"], [])
        neu = next(x for x in dqs_prozesse.aufbauen(aid)["prozesse"] if x["prozess"] == p["prozess"])
        self.assertIn("Informationssicherheitsleitlinie (Version 3.1, Freigabe 01.02.2026)", neu["refdok"])
        self.assertEqual(neu["eigner"], p["eigner"] or "ISB")


class ChatAbgleichTest(unittest.TestCase):
    """Ben (18.12.2026): jeder Prozess braucht einen Eigner, möglichst überall Dokumente."""
    PROZESSE = [{"nr": "P01", "prozess": "Führung und Managementbewertung", "thema": "", "eigner": "", "refdok": ""},
                {"nr": "P02", "prozess": "Zugangssteuerung", "thema": "", "eigner": "", "refdok": ""},
                {"nr": "P03", "prozess": "Personalsicherheit", "thema": "", "eigner": "", "refdok": ""},
                {"nr": "P04", "prozess": "Lieferantenbeziehungen", "thema": "Lieferanten", "eigner": "Frau Einkauf", "refdok": ""}]
    PERSONEN = [{"name": "Benjamin Muster", "funktion": "CEO"}, {"name": "Thies Test", "funktion": "CTO"},
                {"name": "Jonas Probe", "funktion": "ISB"}]
    GEFUNDEN = [{"name": "Berechtigungskonzept", "version": "2.0", "freigabe": "", "eigner": "", "prozesse": []},
                {"name": "Onboarding-Prozess", "version": "1", "freigabe": "", "eigner": "", "prozesse": ["P03"]},
                {"name": "Dienstleistersteuerung", "version": "", "freigabe": "01.02.2026", "eigner": "", "prozesse": []}]

    def test_ohne_ki(self):
        from app import chat_befehle
        sessions = [{"thema": "Personalsicherheit", "abteilung": "HR", "teilnehmer": "Jonas Probe, Thies Test"}]
        v = chat_befehle._prozesse_auswerten(self.PROZESSE, self.GEFUNDEN, [], 2,
                                             {"personen": self.PERSONEN, "sessions": sessions, "ki": False})
        a = {x["nr"]: x for x in v["aenderungen"]}
        self.assertEqual(a["P01"]["eigner_neu"], "Benjamin Muster (CEO)")
        self.assertEqual(a["P02"]["eigner_neu"], "Thies Test (CTO)")
        self.assertEqual(a["P03"]["eigner_neu"], "Jonas Probe (ISB)")          # Teilnehmer der Session zum Thema
        self.assertIn("Session", a["P03"]["eigner_grund"])
        self.assertEqual(a["P04"]["eigner_neu"], "Frau Einkauf")              # vorhandener Eigner bleibt
        self.assertIn("Berechtigungskonzept (Version 2.0)", a["P02"]["refdok_neu"])
        self.assertIn("Dienstleistersteuerung (Freigabe 01.02.2026)", a["P04"]["refdok_neu"])
        self.assertEqual(v["ohne_prozess"], [])
        self.assertEqual(v["ohne_dokument"], ["P01 Führung und Managementbewertung"])

    def test_mit_ki(self):
        from app import chat_befehle
        antwort = {"prozesse": [{"nr": "P01", "eigner": "Benjamin Muster (CEO)", "grund": "Leitung", "dokumente": ["Berechtigungskonzept"]},
                                {"nr": "P02", "eigner": "Claude", "grund": "", "dokumente": ["Erfunden"]},
                                {"nr": "P03", "eigner": "Jonas Probe (ISB)", "grund": "Awareness", "dokumente": []}]}
        with mock.patch.object(ki, "frage", return_value=antwort):
            v = chat_befehle._prozesse_auswerten(self.PROZESSE, self.GEFUNDEN, [], 2,
                                                 {"personen": self.PERSONEN, "sessions": [], "ki": True})
        a = {x["nr"]: x for x in v["aenderungen"]}
        self.assertEqual(a["P01"]["eigner_neu"], "Benjamin Muster (CEO)")
        self.assertIn("Berechtigungskonzept", a["P01"]["refdok_neu"])
        self.assertEqual(a["P02"]["eigner_neu"], "Thies Test (CTO)")          # KI-Eigner „Claude“ verworfen → Regel
        self.assertNotIn("Erfunden", a["P02"]["refdok_neu"])
        self.assertEqual(a["P03"]["eigner_neu"], "Jonas Probe (ISB)")


class ChatFallbackTest(unittest.TestCase):
    def test_befehl_ohne_ki_erkennung(self):
        """Ben (18.12.2026): erkennt die KI den Auftrag nicht, erkennt ihn die App (nur DQS)."""
        aid = audits.create_draft("DQS")["id"]
        antwort = {"antwort": "In den Daten stehen keine Dokumente.", "aenderungen": [], "befehle": []}
        with mock.patch.object(ki, "wahl", return_value="lokal"), mock.patch.object(ki, "frage", return_value=antwort):
            r = chat.antworten(aid, "Übernimm aus Dokumenten, Screenshots und Notizen die Dokumente und ordne sie den Prozessen zu")
            self.assertEqual([b["befehl"] for b in r["befehle"]], ["prozesse_dokumente"])
            r = chat.antworten(aid, "Welche Dokumente hat der Prozess Risikomanagement?")
            self.assertEqual(r["befehle"], [])


class ChatBereinigenTest(unittest.TestCase):
    def test_dubletten_und_unsinn(self):
        from app import chat_befehle
        prozesse = [{"nr": "E.01", "prozess": "Kontext und ISMS", "eigner": "", "refdok": ""},
                    {"nr": "E.08", "prozess": "Personalsicherheit", "eigner": "", "refdok": ""}]
        gefunden = [
            {"name": "IS-Politik", "version": "1.0", "freigabe": "", "eigner": "CISO", "prozesse": ["E.01"]},
            {"name": "Leitlinie zur Informationssicherheit (IS-Politik)", "version": "1.2", "freigabe": "01.03.2026",
             "eigner": "CISO", "prozesse": ["E.01"]},
            {"name": "Rechnung Anschreiben.pdf", "version": "", "freigabe": "02.02.2026", "eigner": "", "prozesse": ["E.01"]},
            {"name": "M-RL-34", "version": "", "freigabe": "18.09.2099", "eigner": "", "prozesse": ["E.01"]},
            {"name": "Onboarding_Checkliste.docx", "version": "2", "freigabe": "", "eigner": "Claude", "prozesse": ["E.08"]}]
        v = chat_befehle._prozesse_auswerten(prozesse, gefunden, [], 4)
        a = {x["nr"]: x for x in v["aenderungen"]}
        self.assertEqual(a["E.01"]["refdok_neu"], "Leitlinie zur Informationssicherheit (IS-Politik) (Version 1.2, Freigabe 01.03.2026)")
        self.assertEqual(a["E.01"]["eigner_neu"], "CISO")
        self.assertEqual(a["E.08"]["refdok_neu"], "Onboarding Checkliste (Version 2)")
        self.assertEqual(a["E.08"]["eigner_neu"], "")
        self.assertEqual(v["ohne_version"], ["M-RL-34"])   # Datum in der Zukunft ist kein Freigabedatum

    def test_vorschau_bleibt_gespeichert(self):
        from app import chat_befehle, dqs_prozesse
        aid = audits.create_draft("DQS")["id"]
        with db.tx() as c:
            c.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                      (aid, "eigennotiz", db.j({"session": "s", "notiz": "Leitlinie V2 vom 01.02.2026"}), 1, db.now(), db.now()))
        nr = dqs_prozesse.aufbauen(aid)["prozesse"][0]["nr"]
        antwort = {"dokumente": [{"name": "Leitlinie", "version": "2", "freigabe": "", "eigner": "", "prozesse": [nr]}]}
        with mock.patch.object(ki, "wahl", return_value="lokal"), mock.patch.object(ki, "frage", return_value=antwort):
            chat_befehle.vorschau(aid, {"befehl": "prozesse_dokumente"})
        g = chat_befehle.gespeichert(aid, "prozesse_dokumente")
        self.assertTrue(g["erstellt"])
        chat_befehle.ausfuehren(aid, g)
        self.assertTrue(chat_befehle.gespeichert(aid, "prozesse_dokumente")["ausgefuehrt"])
