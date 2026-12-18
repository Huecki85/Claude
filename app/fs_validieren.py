"""Feststellungen validieren (Ben, 14.12.2026): Knopf „✓ Validieren“ auf der Seite Feststellungen.

1. Alle Feststellungen werden gegeneinander abgeglichen: lokal per Textähnlichkeit, mit KI zusätzlich inhaltlich
   (Einsatzfall „feststellungen_abgleich“). Doppelte werden als Gruppe mit zusammengeführtem Text VORGESCHLAGEN –
   zusammengeführt wird erst auf Bens Klick (dabei wird eine Feststellung gelöscht, ggf. mit NC-Dokument).
2. Jeder Text wird gegen den Prompt seiner Einstufung geprüft (Einsatzfall feststellung_<Einstufung>); passt er nicht,
   formuliert die KI ihn neu. Der vorige Text bleibt in „sachverhalt_vorher“ (rückgängig im Dialog möglich).
   Normbezug, Bereich und Nachweis bleiben unverändert.
"""
from __future__ import annotations

import difflib
import re

from . import audits, db, dubletten, fortschritt, fs_normfrei, ki, report

# Ben (17.12.2026): Dubletten strenger erkennen – feste Regel an jedem Abgleich-Prompt (auch an Bens eigenem)
ABGLEICH_REGEL = ("Prüfe streng auf Dubletten: Zwei Feststellungen sind doppelt, wenn sie denselben Mangel bzw. dieselbe "
                  "Beobachtung beschreiben – auch bei anderer Formulierung, anderer Einstufung, anderem Detailgrad oder wenn "
                  "eine nur einen Teil der anderen enthält. Gleicher Normpunkt, gleicher Prozess oder gleiches Dokument mit "
                  "gleichem Kern sind starke Hinweise. Nicht doppelt sind nur Feststellungen zu wirklich verschiedenen "
                  "Sachverhalten. Einträge mit nr „Textfeld-…“ stehen bereits im DQS-Textfeld für Anmerkungen; nimm sie "
                  "in Gruppen auf, wenn eine Feststellung dasselbe sagt.")

SCHWERE = ("nc a", "nc b", "verbesserung", "identifizierte", "anmerkung", "hinweis", "positiv")

SCHEMA_ABGLEICH = ki._obj({"gruppen": {"type": "array", "items": ki._obj({
    "nrn": {"type": "array", "items": {"type": "string"}}, "sachverhalt": ki._S, "einstufung": ki._S})}})
SCHEMA_PRUEFUNG = ki._obj({"passt": {"type": "boolean"}, "grund": ki._S, "text": ki._S})


def _norm(t: str) -> str:
    return re.sub(r"\W+", " ", str(t or "").lower()).strip()


def _aehnlich(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def _rang(einst: str) -> int:
    e = _norm(einst)
    return next((i for i, s in enumerate(SCHWERE) if e.startswith(s)), len(SCHWERE))


def _kriterien_vereinigen(werte: list[str]) -> str:
    teile = []
    for w in werte:
        for t in str(w or "").split(";"):
            t = t.strip()
            if t and t not in teile:
                teile.append(t)
    return "; ".join(teile)


def _gruppen_lokal(fs: list[dict]) -> list[list[int]]:
    """Paare mit sehr ähnlichem Text (gleiche Feststellung zweimal erfasst) → Gruppen (Union-Find)."""
    eltern = list(range(len(fs)))

    def wurzel(i):
        while eltern[i] != i:
            eltern[i] = eltern[eltern[i]]
            i = eltern[i]
        return i
    for i in range(len(fs)):
        for j in range(i + 1, len(fs)):
            # Ben (17.12.2026): auch umformulierte Dubletten (Wortstämme, gleicher Normpunkt, Mein Text) – dubletten.py
            if dubletten.eintraege_doppelt(fs[i], fs[j]):
                eltern[wurzel(j)] = wurzel(i)
    g: dict = {}
    for i in range(len(fs)):
        g.setdefault(wurzel(i), []).append(i)
    return [v for v in g.values() if len(v) > 1]


def _vorschlag(audit_id: str, glieder: list[dict], text: str = "", einst: str = "") -> dict:
    from . import nachweis_kurz
    glieder = sorted(glieder, key=lambda x: (_rang(x.get("einstufung")), int(re.sub(r"\D", "", str(x.get("nr") or "")) or 9999)))
    haupt = glieder[0]
    nachweise = []
    for x in glieder:
        n = str(x.get("nachweis") or "").strip()
        if n and n not in nachweise:
            nachweise.append(n)
    return {"ids": [x["_id"] for x in glieder], "nrn": [str(x.get("nr") or "") for x in glieder], "behalten": haupt["_id"],
            "daten": {"einstufung": einst or haupt.get("einstufung") or "",
                      "sachverhalt": text or max((str(x.get("sachverhalt") or "") for x in glieder), key=len),
                      "kriterium": _kriterien_vereinigen([x.get("kriterium") for x in glieder]),
                      "standard": haupt.get("standard") or "",
                      "nachweis": nachweis_kurz.straffen("\n".join(nachweise))},
            "texte": [{"nr": str(x.get("nr") or ""), "einstufung": x.get("einstufung") or "", "sachverhalt": x.get("sachverhalt") or ""}
                      for x in glieder]}


def pruefen(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    fs = report.items(audit_id, "feststellung")
    if not fs:
        return {"geprueft": 0, "neu_formuliert": [], "gruppen": [], "hinweise": ["Keine Feststellungen vorhanden."]}
    einstufungen = list(a.get("einstufungen") or [])
    hinweise = []
    ist_dqs = (a.get("zertstelle") or "TNC") == "DQS"
    # Ben (17.12.2026): bereits ins DQS-Textfeld übernommene Anmerkungen immer mit abgleichen
    textfeld, im_textfeld = [], set()
    if ist_dqs:
        from . import dqs_feststellungen
        textfeld = dubletten.absaetze(dqs_feststellungen.anmerkungen(audit_id).get("text"))
    # 0) Ben (17.12.2026): Nachweise straffen (Doppelungen weg, höchstens 4 Dokumente) – vorheriger Text bleibt in nachweis_vorher
    from . import nachweis_kurz
    gestrafft = []
    for x in fs:
        alt_n = str(x.get("nachweis") or "")
        neu_n = nachweis_kurz.straffen(alt_n)
        if x.get("dqs_uebertragen"):   # schon im DQS Audit-Manager: nicht verändern (sonst „seit Übertragung geändert“)
            continue
        if alt_n.strip() and neu_n != alt_n.strip():
            d = {k: v for k, v in x.items() if not k.startswith("_")}
            d["nachweis_vorher"], d["nachweis"] = alt_n, neu_n
            with db.tx() as con:
                con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind='feststellung'",
                            (db.j(d), db.now(), x["_id"], audit_id))
            x["nachweis_vorher"], x["nachweis"] = alt_n, neu_n
            gestrafft.append(str(x.get("nr") or x["_id"]))
    if gestrafft:
        hinweise.append("Objektiver Nachweis gestrafft (Doppelungen entfernt, höchstens 4 Dokumente): Feststellung "
                        + ", ".join(gestrafft) + ".")
    # 1) Dubletten
    fortschritt.melden("Feststellungen gegeneinander abgleichen …")
    gruppen = [[fs[i] for i in g] for g in _gruppen_lokal(fs)]
    ki_gruppen = []
    if ki.wahl("feststellungen_abgleich") != "aus" and len(fs) > 1:
        liste = [{"nr": str(x.get("nr") or x["_id"]), "einstufung": x.get("einstufung") or "", "normbezug": x.get("kriterium") or "",
                  "bereich": x.get("bereich") or "", "sachverhalt": x.get("sachverhalt") or "",
                  **({"mein_text": x["rohtext"]} if x.get("rohtext") and x.get("rohtext") != x.get("sachverhalt") else {})} for x in fs]
        liste += [{"nr": f"Textfeld-{k}", "einstufung": "Anmerkung (bereits im DQS-Textfeld)", "sachverhalt": t}
                  for k, t in enumerate(textfeld, 1)]
        anweisung = ki.prompt("feststellungen_abgleich") or (
            "Gleiche die Feststellungen eines Audits gegeneinander ab. Finde Feststellungen, die denselben Sachverhalt "
            "beschreiben (doppelt erfasst oder inhaltlich überlappend), und fasse jede solche Gruppe zu einer Feststellung zusammen.")
        anweisung += "\n\n" + ABGLEICH_REGEL
        p = (f"{anweisung}\n\nFESTSTELLUNGEN (JSON):\n{db.j(liste)}\n\nMögliche Einstufungen: {', '.join(einstufungen)}\n\n"
             "Gib nur Gruppen mit mindestens zwei Nummern zurück; Feststellungen ohne Doppel nicht nennen. Für jede Gruppe: nrn, "
             "zusammengeführter sachverhalt (nichts erfinden, nichts weglassen, was nur in einer steht) und die zutreffende "
             'einstufung (im Zweifel die schwerere). JSON: {"gruppen": [{"nrn": ["1", "4"], "sachverhalt": "...", "einstufung": "..."}]}')
        try:
            r = ki.frage(ki.system(), p, "feststellungen_abgleich", SCHEMA_ABGLEICH) or {}
            nr_fs = {str(x.get("nr") or x["_id"]): x for x in fs}
            for g in r.get("gruppen") or []:
                tf = [str(n).strip() for n in g.get("nrn") or [] if str(n).strip().startswith("Textfeld-")]
                glieder = [nr_fs[str(n).strip()] for n in g.get("nrn") or [] if str(n).strip() in nr_fs]
                if tf and glieder:   # steht schon im DQS-Textfeld für Anmerkungen
                    im_textfeld.update(str(x.get("nr") or x["_id"]) for x in glieder)
                    continue
                glieder = list({x["_id"]: x for x in glieder}.values())
                if len(glieder) > 1:
                    e = str(g.get("einstufung") or "").strip()
                    ki_gruppen.append((glieder, ki.ohne_transkript(str(g.get("sachverhalt") or "")).strip(),
                                       e if e in einstufungen else ""))
        except ki.KiFehler as e:
            hinweise.append(f"KI-Abgleich nicht möglich ({e}) – nur Textvergleich.")
    vorschlaege, belegt = [], set()
    for glieder, text, einst in ki_gruppen:
        ids = {x["_id"] for x in glieder}
        if ids & belegt:
            continue
        belegt |= ids
        vorschlaege.append(_vorschlag(audit_id, glieder, text, einst))
    for glieder in gruppen:
        ids = {x["_id"] for x in glieder}
        if ids & belegt:
            continue
        belegt |= ids
        vorschlaege.append(_vorschlag(audit_id, glieder))
    # Feststellungen (keine Anmerkungen), die inhaltlich schon im DQS-Textfeld stehen
    if textfeld:
        from . import dqs_feststellungen
        for x in fs:
            if any(dubletten.doppelt(t, q) for t in dubletten.texte_von(x) for q in textfeld):
                im_textfeld.add(str(x.get("nr") or x["_id"]))
        im_textfeld -= {str(x.get("nr") or x["_id"]) for x in fs if dqs_feststellungen.ist_anmerkung(x)}
        if im_textfeld:
            hinweise.append("Steht inhaltlich schon im DQS-Textfeld für Anmerkungen: Feststellung "
                            + ", ".join(sorted(im_textfeld, key=lambda n: int(re.sub(r"\D", "", n) or 0)))
                            + " – bitte prüfen, ob sie doppelt ist.")
    # mögliche Feststellungen (Meine Notizen), die schon als Feststellung oder doppelt offen erfasst sind
    from . import eigennotizen
    n_vor = eigennotizen.vorschlaege_entdoppeln(audit_id)
    if n_vor:
        hinweise.append(f"Mögliche Feststellungen (Meine Notizen): {n_vor} Dublette(n) zusammengeführt – sie stehen unter "
                        "„zusammengeführte Einzel-Feststellungen“.")
    # 2) Text passt zum Prompt der Einstufung?
    neu, text_geprueft = [], 0
    for n, x in enumerate(fs, 1):
        einst = str(x.get("einstufung") or "").strip()
        zweck = f"feststellung_{einst}"
        text = str(x.get("sachverhalt") or "").strip()
        if not text or ki.wahl(zweck) == "aus" or x.get("dqs_uebertragen"):
            continue   # übertragene DQS-Feststellungen nicht automatisch umschreiben (Ben, 18.12.2026)
        fortschritt.melden(f"Text prüfen: Feststellung {x.get('nr') or n}", n, len(fs))
        anweisung = (ki.prompt(zweck) or ki.prompt("feststellung_Anmerkung") or "Formuliere die Feststellung auditfest.") \
            + "\n\n" + ki.SACHVERHALT_REGEL + ("\n\n" + fs_normfrei.NORMFREI_REGEL if fs_normfrei.betroffen(einst) else "") \
            + ("\n\n" + fs_normfrei.ANMERKUNG_REGEL if fs_normfrei.ist_anmerkung(einst) else "")
        p = (f"ANWEISUNG FÜR FESTSTELLUNGEN DER EINSTUFUNG „{einst}“:\n{anweisung}\n\n"
             f"KONTEXT:\nNormbezug: {x.get('kriterium') or '–'}\nBereich: {x.get('bereich') or '–'}\nNachweis: {x.get('nachweis') or '–'}\n\n"
             f"TEXT DER FESTSTELLUNG:\n{text.replace(fs_normfrei.ANMERKUNG_ZUSATZ, '').strip()}\n\n"
             "Prüfe, ob der Text der Anweisung entspricht (Aufbau, Inhalt, Ton, passt zur Einstufung). passt=true, wenn ja – "
             "dann text leer lassen. Wenn nein: passt=false, grund kurz, text = Neufassung nach der Anweisung (nur Inhalte aus "
             'Text und Kontext, nichts erfinden). JSON: {"passt": true, "grund": "", "text": ""}')
        try:
            r = ki.frage(ki.system(), p, zweck, SCHEMA_PRUEFUNG) or {}
        except ki.KiFehler as e:
            hinweise.append(f"Feststellung {x.get('nr')}: {e}")
            continue
        text_geprueft += 1
        neu_text = ki.sachverhalt_bereinigen(ki.ohne_transkript(str(r.get("text") or "")).strip())
        neu_text = fs_normfrei.bereinigen(neu_text, einst) if neu_text else neu_text
        if r.get("passt") is False and neu_text and _norm(neu_text) != _norm(text):
            d = {k: v for k, v in x.items() if not k.startswith("_")}
            d["sachverhalt_vorher"], d["sachverhalt"] = text, neu_text
            d["validiert_grund"] = str(r.get("grund") or "").strip()
            with db.tx() as con:
                con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind='feststellung'",
                            (db.j(d), db.now(), x["_id"], audit_id))
            neu.append({"nr": str(x.get("nr") or ""), "grund": d["validiert_grund"]})
    with db.tx() as con:
        db.log(con, audit_id, "Feststellungen validiert", f"{len(neu)} neu formuliert, {len(vorschlaege)} Gruppe(n) doppelt")
    if (neu or gestrafft) and a["phase"] == "angelegt":
        fortschritt.melden("Dokumente aktualisieren …")
        audits.sync_all(audit_id)
        audits.write_snapshot(audit_id)
    if ist_dqs:   # Ben (17.12.2026): Anmerkungen als Freitext ins DQS-Textfeld
        from . import dqs_feststellungen
        r_anm = dqs_feststellungen.anmerkungen_erzeugen(audit_id)
        if r_anm["status"] == "eingefuegt":
            hinweise.append(f"Anmerkungen für den DQS Audit-Manager: Freitext aus {r_anm['anzahl']} Anmerkung(en) ins Textfeld eingefügt.")
        elif r_anm["status"] == "vorschlag":
            hinweise.append("Anmerkungen für den DQS Audit-Manager: Du hast den Text geändert – der neu erzeugte Text steht als Vorschlag am Textfeld.")
    if text_geprueft < len([x for x in fs if str(x.get("sachverhalt") or "").strip()]):
        hinweise.append(f"Texte gegen den Prompt geprüft: {text_geprueft} – für die übrigen ist keine KI gewählt (Seite „Prompts“) "
                        "oder die KI war nicht erreichbar.")
    return {"geprueft": len(fs), "text_geprueft": text_geprueft, "neu_formuliert": neu, "gruppen": vorschlaege, "hinweise": hinweise}
