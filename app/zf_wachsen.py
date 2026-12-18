"""Auditzusammenfassung, die während des Audits „wächst“ (Ben, 14.12.2026).

- Punkte: aus den Ausfüllhinweisen der Vorlage (z. B. „Hervorzuhebende Aspekte …“, „Risikobasierter Ansatz …“).
  Punkte, die nur für nicht auditierte Standards gelten (ISO 14001, SCC/SCP …), entfallen automatisch; Ben kann
  einzelne Punkte auf n.A. setzen.
- Die KI schreibt je Punkt einen Absatz (Grundlage: Notizen je Session, Transkript-Auswertungen, Transkripte,
  Feststellungen, Stammdaten). Das Dashboard zeigt, ob zu jedem Punkt etwas im Text steht.
- Ändern sich Notizen/Feststellungen, wird die Zusammenfassung nach kurzer Ruhezeit im Hintergrund neu erzeugt.
  Ins Dokument geht sie automatisch nur, solange Ben den Text nicht selbst geändert hat – sonst als Vorschlag
  zum Übernehmen (nichts still überschreiben).
"""
from __future__ import annotations

import difflib
import hashlib
import re
import threading

from . import audits, db, fortschritt

RUHEZEIT = 90          # Sekunden nach der letzten Änderung, bevor neu erzeugt wird
_timer: dict = {}
_laeuft: set = set()
_lock = threading.Lock()

# Hinweiszeilen, die nur für bestimmte Standards gelten (Kürzel wie in den Stammdaten)
_NUR = [
    (re.compile(r"umwelt|bindende[rn]? verpflichtung|lebensweg|14001", re.I), ("14001",)),
    (re.compile(r"\bSCC\b|\bSCP\b|unfall|baustelle|arbeitsschutz|45001|ohsas", re.I), ("SCC", "SCP", "45001")),
    (re.compile(r"energie|50001", re.I), ("50001",)),
]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def punkte(hinweis: str, standards: list[str]) -> list[dict]:
    """Ausfüllhinweise -> [{nr, punkt, gilt, grund}] (gilt=False: Standard nicht auditiert)."""
    out, gruppe = [], None
    zeilen = [_norm(z) for z in str(hinweis or "").split("\n") if _norm(z)]
    std = " ".join(standards).upper()
    for i, z in enumerate(zeilen):
        zl = z.lower()
        if i == 0 and (z.endswith(":") or "hinterlegte text" in zl):
            continue                      # Einleitung („Zusammenfassung:“, „Firmenprofil mit folgenden Angaben …“)
        if re.fullmatch(r"u\.?\s?a\.?|usw\.?|etc\.?|…", zl):
            continue
        if re.match(r"^für\s", zl):       # Gruppenkopf, z. B. „Für SCC/SCP-Verfahren“
            gruppe = z
            continue
        if zl.startswith("bei bedarf"):
            gruppe = None
        text = re.sub(r"^ISO\s*\d+(\s*/\s*ISO\s*\d+)*\s*[-–]\s*", "", z).strip()   # „ISO 9001/ISO 14001 - Aussage …“
        nur = None
        for muster, kuerzel in _NUR:
            if muster.search(text) or (gruppe and muster.search(gruppe)):
                nur = kuerzel
                break
        gilt = nur is None or any(k.upper() in std for k in nur)
        out.append({"nr": len(out) + 1, "punkt": text, "gilt": gilt, "optional": zl.startswith("bei bedarf"),
                    "grund": "" if gilt else f"nur bei {'/'.join(nur)}"})
    return out


# ------------------------------------------------------------------ Textbausteine (Ben, 14.12.2026)
# Für die Zusammenfassung des Audits gibt es feste Vorgabetexte (config zf_bausteine, änderbar unter Einstellungen).
# Je Baustein entsteht ein Absatz: Vorgabetext, individualisiert mit Notizen/Transkripten. Bedingte Bausteine nur, wenn
# sie zum Audit passen (Lesart Claude, Ben nicht bestätigt) – im Dashboard per „einbeziehen“ bzw. „n.A.“ änderbar.

BEDINGUNGEN = {
    "immer": "immer",
    "ueber8h": "nur wenn ein Audittag mehr als 8 h Auditzeit hat",
    "itsikat": "nur bei IT-Sicherheitskatalog (§ 11 EnWG)",
    "isms": "nur bei ISO 27001 / IT-Sicherheitskatalog",
    "remote": "nur wenn Teile remote auditiert wurden",
    "multisite": "nur bei mehreren Standorten",
    "schicht": "nur bei Schichtbetrieb bzw. wenn die Notizen einen Schichtwechsel erwähnen",
}


def bausteine() -> list[dict]:
    from . import config
    return [b for b in (config.load().get("zf_bausteine") or []) if isinstance(b, dict) and str(b.get("text") or "").strip()]


def _tag_ueber_8h(audit_id: str) -> bool:
    from . import planung
    for t in planung.tage(audit_id):
        summe = 0
        for z in t.get("zeilen") or []:
            if z.get("parallel") or re.search(r"\bpause\b|mittag", str(z.get("prozess") or ""), re.I):
                continue
            summe += planung.dauer(z) or 0
        if summe > 480:
            return True
    return False


def bedingungen(audit_id: str) -> dict:
    from . import bericht, planung, zusammenfassung as zf
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    std = " ".join(planung.standards(sd))
    sikat = bool(re.search(r"sikat|sicherheitskatalog|enwg", std, re.I))
    try:
        remote = (bericht.remote_anteil(audit_id, sd) or 0) > 0
    except Exception:
        remote = False
    orte = [s for s in sd.get("Standorte") or [] if isinstance(s, dict) and (s.get("name") or s.get("anschrift") or s.get("ort"))]
    schicht_sd = str(sd.get("Schichtbetrieb") or "").strip().lower()
    schicht = schicht_sd not in ("", "nein", "---", "n.a.", "no") or bool(
        re.search(r"schichtwechsel|schichtbuch|schichtübergabe", zf._kontext(audit_id, a, mit_transkripten=True), re.I))
    return {"immer": True, "ueber8h": _tag_ueber_8h(audit_id), "itsikat": sikat,
            "isms": sikat or "27001" in std, "remote": remote, "multisite": len(orte) > 1, "schicht": schicht}


def _baustein_punkte(audit_id: str, z: dict) -> list[dict]:
    bed = bedingungen(audit_id)
    na, mit = set(z.get("na_ids") or []), set(z.get("erzwingen_ids") or [])
    out = []
    for i, b in enumerate(bausteine()):
        bid = str(b.get("id") or f"b{i + 1}")
        k = b.get("bedingung") or "immer"
        gilt = bool(bed.get(k, True)) or bid in mit
        vorgabe = str(b["text"]).strip()
        if b.get("zusatz") and (bed.get(b.get("zusatz_bedingung") or "immer", True) or bid in mit):
            vorgabe += " " + str(b["zusatz"]).strip()
        titel = str(b.get("ueberschrift") or "").strip()
        out.append({"nr": i + 1, "id": bid, "punkt": (titel + " – " if titel else "") + vorgabe[:70] + ("…" if len(vorgabe) > 70 else ""),
                    "gruppe": str(b.get("gruppe") or ""), "ueberschrift": titel, "vorgabe": vorgabe,
                    "gilt": gilt, "optional": False, "erzwungen": bid in mit and not bed.get(k, True),
                    "grund": "" if gilt else BEDINGUNGEN.get(k, k), "na_id": bid in na})
    return out


def mit_bausteinen(st: dict) -> bool:
    return st.get("art") == "audit" and bool(bausteine())


def punkte_fuer(audit_id: str, st: dict, z: dict, standards: list[str]) -> list[dict]:
    if mit_bausteinen(st):
        return _baustein_punkte(audit_id, z)
    return punkte(st.get("hinweis") or "", standards)


def _na(z: dict, p: dict) -> bool:
    return p.get("na_id") if "id" in p else p["nr"] in set(z.get("na") or [])


def zusammensetzen(pkt: list[dict], texte: dict) -> str:
    """Nur die Absätze untereinander, ohne Überschriften (Ben, 14.12.2026)."""
    return "\n\n".join(t for t in (str(texte.get(p["nr"]) or "").strip() for p in pkt) if t)


# ------------------------------------------------------------------ Zustand je Stelle (items kind zf_wachsen)

def _schluessel(dok: int, nr: int) -> str:
    return f"{dok}/{nr}"


def zustand(audit_id: str, dok: int, nr: int) -> dict:
    k = _schluessel(dok, nr)
    for r in db.conn().execute("SELECT id, data FROM items WHERE audit_id=? AND kind='zf_wachsen'", (audit_id,)).fetchall():
        d = db.pj(r["data"], {})
        if d.get("schluessel") == k:
            return {**d, "_id": r["id"]}
    return {"schluessel": k, "dok": dok, "nr": nr}


def _zustand_speichern(audit_id: str, z: dict) -> None:
    d = {k: v for k, v in z.items() if not k.startswith("_")}
    with db.tx() as con:
        if z.get("_id"):
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), z["_id"], audit_id))
        else:
            cur = con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                              (audit_id, "zf_wachsen", db.j(d), 0, db.now(), db.now()))
            z["_id"] = cur.lastrowid


def na_setzen(audit_id: str, dok: int, nr: int, punkt: int, na: bool, erzwingen: bool | None = None) -> dict:
    """n.A. setzen bzw. zurücknehmen; bei Textbausteinen auch einen entfallenden Baustein „einbeziehen“ (erzwingen)."""
    audits.get_audit(audit_id)
    z = zustand(audit_id, dok, nr)
    from . import zusammenfassung as zf
    st = next((s for s in zf.stellen(audit_id) if s["dok"] == dok and s["nr"] == nr), {"art": ""})
    if mit_bausteinen(st):
        b = next((p for p in _baustein_punkte(audit_id, z) if p["nr"] == int(punkt)), None)
        if not b:
            raise zf.Fehler("Baustein nicht gefunden.", 404)
        if erzwingen is not None:
            s = set(z.get("erzwingen_ids") or [])
            (s.add if erzwingen else s.discard)(b["id"])
            z["erzwingen_ids"] = sorted(s)
        else:
            s = set(z.get("na_ids") or [])
            (s.add if na else s.discard)(b["id"])
            z["na_ids"] = sorted(s)
    else:
        s = set(z.get("na") or [])
        (s.add if na else s.discard)(int(punkt))
        z["na"] = sorted(s)
    _zustand_speichern(audit_id, z)
    return {"ok": True}


# ------------------------------------------------------------------ Abdeckung (Dashboard)

def _absaetze(text: str) -> list[str]:
    return [_norm(a) for a in re.split(r"\n\s*\n|\n", str(text or "")) if _norm(a)]


def _worte(s: str) -> set:
    return {w for w in re.findall(r"[a-zäöüß]{5,}", s.lower())} - {"sowie", "werden", "wurde", "wurden", "durch", "einer", "eines"}


def abdeckung(st: dict, z: dict, standards: list[str], audit_id: str = "") -> list[dict]:
    """Je Punkt: ok (Absatz der KI noch im Text), vorgabe (Absatz steht, aber kaum individualisiert), erkannt
    (Stichworte im Text), fehlt, na, entfaellt."""
    pkt = punkte_fuer(audit_id, st, z, standards) if audit_id else punkte(st.get("hinweis") or "", standards)
    text = st.get("text") or ""
    abs_ = _absaetze(text)
    ki = {int(a.get("nr") or 0): _norm(a.get("text")) for a in z.get("abschnitte") or [] if isinstance(a, dict)}
    out = []
    for p in pkt:
        if not p["gilt"]:
            status = "entfaellt"
        elif _na(z, p):
            status = "na"
        elif p.get("vorgabe") and ki.get(p["nr"]) and any(ki[p["nr"]] == a or aehnlich(ki[p["nr"]], a) >= 0.6 for a in abs_):
            status = "vorgabe" if aehnlich(_norm(p["vorgabe"]), ki[p["nr"]]) >= 0.85 else "ok"
        elif p.get("vorgabe") and any(aehnlich(p["vorgabe"], a) >= 0.6 for a in abs_):
            status = "vorgabe"
        elif ki.get(p["nr"]) and any(difflib.SequenceMatcher(None, ki[p["nr"]], a, autojunk=False).ratio() >= 0.5 or ki[p["nr"]] in a for a in abs_):
            status = "ok"
        else:
            w = _worte(p["punkt"])
            status = "erkannt" if w and any(len(w & _worte(a)) >= max(1, min(2, len(w) // 2)) for a in abs_) else "fehlt"
            if status == "fehlt" and p["optional"]:
                status = "optional"
        out.append({**p, "status": status})
    return out


# ------------------------------------------------------------------ KI: Absatz je Punkt

def schreiben_lassen(audit_id: str, st: dict, eigener_text: str = "") -> dict:
    """KI-Text mit einem Absatz je zutreffendem Punkt. -> {text, abschnitte}"""
    from . import ki, planung, zusammenfassung as zf
    a = audits.get_audit(audit_id)
    stds = planung.standards(a["stammdaten"])
    z = zustand(audit_id, st["dok"], st["nr"])
    pkt = [p for p in punkte_fuer(audit_id, st, z, stds) if p["gilt"] and not _na(z, p)]
    zweck = st["zweck"]
    if mit_bausteinen(st):
        return _bausteine_schreiben(audit_id, a, st, pkt, eigener_text)
    aufgabe = ki.prompt(zweck) or "Schreibe den Text für diese Stelle des Auditberichts."
    liste = "\n".join(f"{p['nr']}. {p['punkt']}" + (" (nur wenn das Material etwas dazu hergibt)" if p["optional"] else "") for p in pkt)
    prompt = (f"{aufgabe}\n\nSTELLE IM DOKUMENT: {st['titel']}\nAUDITIERTE STANDARDS: {', '.join(stds)}\n"
              + (f"\nPUNKTE (zu jedem Punkt ein eigener Absatz, in dieser Reihenfolge; ohne Überschrift, ohne Nummer, der Absatz "
                 f"beginnt direkt mit dem Inhalt):\n{liste}\n" if pkt else "")
              + (f"\nBISHERIGER TEXT (Vorrang: Inhalte und Formulierungen beibehalten, nur ergänzen und aktualisieren):\n{eigener_text.strip()}\n"
                 if eigener_text.strip() else "")
              + f"\nMATERIAL AUS DEM AUDIT:\n{zf._kontext(audit_id, a, mit_transkripten=True)}\n\n"
              "Erfinde nichts. Gibt das Material zu einem Punkt (noch) nichts her, schreibe einen kurzen sachlichen Satz zum "
              "Stand (z. B. dass der Punkt im Audit betrachtet wurde und keine Auffälligkeiten bestanden) nur, wenn das Material "
              "das trägt; sonst lass den Absatz leer. "
              'JSON-Format: {"abschnitte": [{"nr": 1, "text": "..."}], "text": "nur falls keine Punkte vorgegeben"}')
    r = ki.frage(ki.system(), prompt, zweck, SCHEMA if pkt else ki.SCHEMA_TEXT)
    abschnitte = [{"nr": int(x.get("nr") or 0), "text": ki.ohne_transkript(str(x.get("text") or "").strip())}
                  for x in (r.get("abschnitte") or []) if isinstance(x, dict)]
    gueltig = {p["nr"] for p in pkt}
    abschnitte = sorted((x for x in abschnitte if x["nr"] in gueltig and x["text"]), key=lambda x: x["nr"])
    text = "\n\n".join(x["text"] for x in abschnitte) if abschnitte else ki.ohne_transkript(str(r.get("text") or "").strip())
    if not text:
        raise zf.Fehler("Die KI hat keinen Text geliefert.")
    return {"text": text, "abschnitte": abschnitte}


MODUS = "bausteine_v3"
BLOCK = 3   # Bausteine je KI-Anfrage: kleine Blöcke halten die Zuordnung Absatz ↔ Baustein stabil (auch bei lokaler KI)


def _woerter(s: str) -> set:
    return {w for w in re.findall(r"[a-zäöüß0-9]{4,}", str(s or "").lower())}


def aehnlich(a: str, b: str) -> float:
    """Wortüberlappung 0..1 (robust auch bei langen Absätzen; difflib unterschätzt dort stark)."""
    wa, wb = _woerter(a), _woerter(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


def abdeckung_vorgabe(t: str, vorgabe: str) -> float:
    """Anteil der Wörter des Vorgabetexts, die im Absatz vorkommen (individualisierte Fassung behält viele davon)."""
    wv = _woerter(vorgabe)
    return len(_woerter(t) & wv) / len(wv) if wv else 0.0


def nur_vorgabe(t: str, vorgabe: str) -> bool:
    """Absatz ist (fast) nur der Vorgabetext – kaum eigene Begriffe hinzugekommen."""
    return len(_woerter(t) - _woerter(vorgabe)) < 6


def passt_zu(t: str, p: dict, alle: list[dict]) -> bool:
    """Gehört der KI-Absatz wirklich zu seinem Baustein? Sonst bleibt der Vorgabetext (Ben, 14.12.2026: Absätze waren
    verrutscht, Klimatext unter „Allgemeine Bemerkungen“, 10.2 doppelt)."""
    eigen = abdeckung_vorgabe(t, p["vorgabe"])
    fremd = max((abdeckung_vorgabe(t, q["vorgabe"]) for q in alle if q is not p and q["vorgabe"] != p["vorgabe"]), default=0.0)
    return eigen >= 0.3 and fremd < 0.5 and fremd <= eigen


def _ein_absatz(t: str, p: dict) -> str:
    """KI-Antwort zu genau einem Absatz machen: eingeschobene Überschriften (z. B. „10.2 – Nichtkonformität …“, die
    Überschrift des Bausteins) und Aufzählungszeichen entfernen."""
    zeilen = []
    for z in str(t or "").splitlines():
        z = re.sub(r"^\s*(?:[-•*]\s+|#+\s*)", "", z).strip()
        if not z:
            continue
        kurz = len(z) < 90 and not re.search(r"[.!?:]$", z)
        if kurz and (re.match(r"^\d+(\.\d+)*\b", z) or z.lower() == str(p.get("ueberschrift") or "").lower()
                     or z.lower() == str(p.get("gruppe") or "").lower()):
            continue
        zeilen.append(z)
    return re.sub(r"\s+", " ", " ".join(zeilen)).strip()


def _bausteine_schreiben(audit_id: str, a: dict, st: dict, pkt: list[dict], eigener_text: str = "") -> dict:
    """Je Baustein ein Absatz: Vorgabetext, individualisiert mit dem Material (Ben, 14.12.2026). Ohne KI oder wenn die
    KI zu einem Baustein nichts Passendes liefert, steht der Vorgabetext.
    Die Bausteine gehen in kleinen Blöcken an die KI, jeweils fortlaufend nummeriert; jede Antwort wird geprüft, ob sie
    zu ihrem Baustein passt (Ben, 14.12.: bei einer Anfrage mit allen Bausteinen waren Absätze verrutscht)."""
    from . import ki, planung, zusammenfassung as zf
    zweck = st["zweck"]
    texte = {p["nr"]: p["vorgabe"] for p in pkt}
    if not pkt:
        raise zf.Fehler("Für dieses Audit trifft kein Textbaustein zu (Einstellungen → Textbausteine).")
    if ki.wahl(zweck) != "aus" and ki.status(zweck).get("bereit"):
        aufgabe = ki.prompt(zweck) or "Schreibe die Zusammenfassung des Audits aus den Textbausteinen."
        from . import zf_material
        grund = zf_material.grundlage(audit_id, a)
        je = zf_material.auswahl(pkt, zf_material.stuecke(audit_id, a))   # passendes Material je Baustein
        stds = ", ".join(planung.standards(a["stammdaten"]))
        fehler, angefragt = [], 0

        def anfrage(teil: list[dict], nachdruck: bool = False) -> None:
            nonlocal angefragt
            angefragt += 1
            liste = "\n\n".join(f"BAUSTEIN {k}" + (f" ({p['ueberschrift']})" if p["ueberschrift"] else "")
                                 + (f" – Abschnitt „{p['gruppe']}“" if p["gruppe"] else "") + f"\nVORGABETEXT: {p['vorgabe']}\n"
                                 + (f"MATERIAL ZU BAUSTEIN {k} (aus Notizen, Auswertungen, Feststellungen und Gesprächen dieses Audits):\n"
                                    f"{zf_material.als_text(je.get(p['nr']) or [])}" if je.get(p["nr"])
                                    else f"MATERIAL ZU BAUSTEIN {k}: nichts gefunden → Vorgabetext wörtlich übernehmen.")
                                 for k, p in enumerate(teil, 1))
            prompt = (f"{aufgabe}\n\nAUDITIERTE STANDARDS: {stds}\n\n"
                      f"TEXTBAUSTEINE {', '.join(str(k) for k in range(1, len(teil) + 1))}: Gib für JEDEN Baustein genau einen Absatz "
                      f"zurück, mit derselben Nummer (nr 1 bis {len(teil)}). Der Absatz behandelt NUR das Thema seines Bausteins "
                      "und baut auf SEINEM Vorgabetext auf; Inhalte anderer Bausteine gehören nicht hinein. "
                      "Keine Überschrift, keine Kapitelnummer, keine Aufzählung, keine Zeilenumbrüche im Absatz.\n\n"
                      f"{liste}\n"
                      + (f"\nBISHERIGER TEXT (eigene Ergänzungen daraus zum jeweiligen Baustein beibehalten):\n{eigener_text.strip()[:12000]}\n"
                         if eigener_text.strip() else "")
                      + f"\nALLGEMEINE ANGABEN ZUM AUDIT:\n{grund}\n\n"
                      "Enthält das Material zu einem Baustein nichts zu seinem Thema: Vorgabetext WÖRTLICH übernehmen. "
                      "Enthält es etwas: den Vorgabetext damit konkret individualisieren und ergänzen – mit den konkreten Aussagen "
                      "aus dem Material (z. B. eingesetzte Methoden, Werkzeuge, Häufigkeiten, Zuständigkeiten, Dokumente, "
                      "Verbesserungspotenziale), sodass der Absatz detailliert und aussagekräftig für genau dieses Unternehmen ist. "
                      "Aussagen des Vorgabetexts, die dem Material widersprechen, anpassen. Nichts erfinden. "
                      + ("WICHTIG: Zu diesem Baustein liegt Material vor; der Absatz darf nicht nur der Vorgabetext sein. " if nachdruck else "")
                      + "Diese Vorgaben zu Aufbau und Format gelten vor abweichenden Angaben oben. "
                      'JSON-Format: {"abschnitte": [{"nr": 1, "text": "..."}]}')
            try:
                r = ki.frage(ki.system(), prompt, zweck, SCHEMA)
            except Exception as e:
                fehler.append(str(e))
                return
            for x in r.get("abschnitte") or []:
                if not isinstance(x, dict):
                    continue
                try:
                    k = int(x.get("nr") or 0)
                except (TypeError, ValueError):
                    continue
                if not 1 <= k <= len(teil) or teil[k - 1]["nr"] in ok:
                    continue
                p = teil[k - 1]
                t = _ein_absatz(ki.ohne_transkript(str(x.get("text") or "")), p)
                if t and passt_zu(t, p, pkt):
                    texte[p["nr"]] = t
                    ok.add(p["nr"])

        def stand(anteil: float, text: str) -> None:
            fortschritt.melden(text, int(anteil * 1000), 1000)

        ok: set = set()
        for i in range(0, len(pkt), BLOCK):
            stand(0.75 * i / len(pkt), f"Bausteine {i + 1}–{min(i + BLOCK, len(pkt))} von {len(pkt)} werden geschrieben …")
            anfrage(pkt[i:i + BLOCK])
        # was im Paket nicht sauber zuzuordnen war: einzeln nachfragen (eine Anfrage je Baustein)
        nach = [p for p in pkt if p["nr"] not in ok]
        for j, p in enumerate(nach):
            if len(fehler) >= 3:
                break
            stand(0.75 + 0.1 * j / len(nach), f"Baustein {p['nr']} einzeln nachgefragt ({j + 1} von {len(nach)}) …")
            anfrage([p], nachdruck=bool(je.get(p["nr"])))
        # Material vorhanden, aber nur der Vorgabetext zurückgekommen: einmal mit Nachdruck einzeln nachfragen
        nach = [p for p in pkt if p["nr"] in ok and je.get(p["nr"]) and nur_vorgabe(texte[p["nr"]], p["vorgabe"])]
        for j, p in enumerate(nach):
            stand(0.85 + 0.15 * j / len(nach), f"Baustein {p['nr']} wird individualisiert ({j + 1} von {len(nach)}) …")
            if len(fehler) >= 3:
                break
            alt = texte[p["nr"]]
            ok.discard(p["nr"])
            anfrage([p], nachdruck=True)
            if p["nr"] not in ok:
                texte[p["nr"]] = alt
                ok.add(p["nr"])
        if fehler and len(fehler) >= angefragt:
            raise zf.Fehler("KI: " + fehler[0])
    abschnitte = [{"nr": p["nr"], "text": texte[p["nr"]]} for p in pkt]
    return {"text": zusammensetzen(pkt, texte), "abschnitte": abschnitte}


SCHEMA = {"type": "object", "additionalProperties": False, "required": ["abschnitte"],
          "properties": {"abschnitte": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["nr", "text"],
              "properties": {"nr": {"type": "integer"}, "text": {"type": "string"}}}}}}


# ------------------------------------------------------------------ Wachsen: automatisch nach Änderungen

def material_hash(audit_id: str, st: dict) -> str:
    from . import ki, zusammenfassung as zf
    a = audits.get_audit(audit_id)
    z = zustand(audit_id, st["dok"], st["nr"])
    roh = zf._kontext(audit_id, a, mit_transkripten=True) + "|" + st.get("hinweis", "") + "|" + ki.prompt(st["zweck"]) \
        + "|" + ",".join(map(str, z.get("na") or []))
    if mit_bausteinen(st):
        import json
        roh += "|v3|" + json.dumps(bausteine(), sort_keys=True, ensure_ascii=False) + "|" + json.dumps(bedingungen(audit_id), sort_keys=True) \
            + "|" + ",".join(z.get("na_ids") or []) + "|" + ",".join(z.get("erzwingen_ids") or [])
    return hashlib.sha1(roh.encode("utf-8")).hexdigest()[:16]


def _wachsende_stellen(audit_id: str) -> list[dict]:
    from . import zusammenfassung as zf
    try:
        return [s for s in zf.stellen(audit_id) if s["art"] == "audit" and not s["komplex"]]
    except Exception:
        return []


def aktualisieren(audit_id: str, nur_wenn_geaendert: bool = True) -> list[dict]:
    """Zusammenfassung(en) neu erzeugen, wenn sich das Material geändert hat."""
    from . import ki, zusammenfassung as zf
    erg = []
    for st in _wachsende_stellen(audit_id):
        if ki.wahl(st["zweck"]) == "aus" and not mit_bausteinen(st):
            continue   # Textbausteine gehen auch ohne KI (dann stehen die Vorgabetexte)
        z = zustand(audit_id, st["dok"], st["nr"])
        h = material_hash(audit_id, st)
        if nur_wenn_geaendert and z.get("material") == h:
            continue
        if not mit_bausteinen(st) and not str(z.get("auto_text") or "").strip() and not st["text"].strip() \
                and not _hat_material(audit_id):
            continue   # noch nichts aufgeschrieben: nichts zu erzeugen (Textbausteine dagegen sofort, Ben 14.12.2026)
        aktuell = st["text"].strip()
        unveraendert = not aktuell or aktuell == str(z.get("auto_text") or "").strip()
        umstellung = mit_bausteinen(st) and z.get("modus") != MODUS
        if umstellung:   # einmalig auf Textbausteine umstellen: alten Text ersetzen (Sicherung legt speichern an) – Ben, 14.12.2026
            unveraendert = True
        try:
            r = schreiben_lassen(audit_id, st, "" if unveraendert else aktuell)
        except Exception as e:
            print(f"Auditzusammenfassung ({st['titel']}) nicht erzeugt: {e}")
            z["fehler"], z["zeit_fehler"], z["fehler_material"] = str(e), db.now(), h
            _zustand_speichern(audit_id, z)
            erg.append({"stelle": st["titel"], "fehler": str(e)})
            continue
        z.update({"material": h, "zeit": db.now(), "fehler": ""})
        if mit_bausteinen(st):
            z["modus"] = MODUS
        if unveraendert:
            try:
                zf.speichern(audit_id, st["dok"], st["nr"], r["text"], st["stand"])
                z.update({"auto_text": r["text"], "abschnitte": r["abschnitte"], "vorschlag": "", "vorschlag_abschnitte": []})
                erg.append({"stelle": st["titel"], "geschrieben": True})
            except Exception as e:   # z. B. Word offen: als Vorschlag behalten
                print(f"Auditzusammenfassung ({st['titel']}) nur als Vorschlag gespeichert: {e}")
                z.update({"vorschlag": r["text"], "vorschlag_abschnitte": r["abschnitte"], "fehler": str(e)})
                erg.append({"stelle": st["titel"], "vorschlag": True})
        else:
            z.update({"vorschlag": r["text"], "vorschlag_abschnitte": r["abschnitte"]})
            erg.append({"stelle": st["titel"], "vorschlag": True})
        _zustand_speichern(audit_id, z)
    return erg


def profil_erstellen(audit_id: str) -> list[dict]:
    """Unternehmensprofil einmalig automatisch erzeugen, sobald der Auditordner mit den Dokumenten steht
    (Ben, 14.12.2026). Nur in eine leere Stelle; danach nie wieder automatisch."""
    from . import fortschritt, ki, zusammenfassung as zf
    erg = []
    try:
        stellen = [s for s in zf.stellen(audit_id) if s["art"] == "firmenprofil" and not s["komplex"]]
    except Exception:
        return erg
    for st in stellen:
        z = zustand(audit_id, st["dok"], st["nr"])
        if z.get("profil_erstellt") or st["text"].strip() or ki.wahl(st["zweck"]) == "aus" or not ki.status(st["zweck"]).get("bereit"):
            continue
        fortschritt.melden("Unternehmensprofil wird erstellt …")
        try:
            r = zf.ki_entwurf(audit_id, st["dok"], st["nr"])
            frisch = next((x for x in zf.stellen(audit_id) if x["dok"] == st["dok"] and x["nr"] == st["nr"]), st)
            if not frisch["text"].strip():
                zf.speichern(audit_id, st["dok"], st["nr"], r["text"], frisch["stand"])
            z["profil_erstellt"] = db.now()
            _zustand_speichern(audit_id, z)
            erg.append({"stelle": st["titel"], "geschrieben": True})
        except Exception as e:
            print(f"Unternehmensprofil nicht erstellt: {e}")
            erg.append({"stelle": st["titel"], "fehler": str(e)})
    return erg


def _hat_material(audit_id: str) -> bool:
    from . import bericht
    return any(str(n.get("notiz") or "").strip() or n.get("aus_transkripten") for n in bericht._items(audit_id, "eigennotiz")) \
        or bool(bericht._items(audit_id, "feststellung"))


def vorschlag_uebernehmen(audit_id: str, dok: int, nr: int, uebernehmen: bool) -> dict:
    from . import zusammenfassung as zf
    z = zustand(audit_id, dok, nr)
    if uebernehmen and str(z.get("vorschlag") or "").strip():
        st = next((s for s in zf.stellen(audit_id) if s["dok"] == dok and s["nr"] == nr), None)
        if not st:
            raise zf.Fehler("Textstelle nicht gefunden.", 404)
        zf.speichern(audit_id, dok, nr, z["vorschlag"], st["stand"])
        z.update({"auto_text": z["vorschlag"], "abschnitte": z.get("vorschlag_abschnitte") or []})
    z.update({"vorschlag": "", "vorschlag_abschnitte": [], "fehler": ""})
    _zustand_speichern(audit_id, z)
    return {"ok": True}


def ki_ergebnis_merken(audit_id: str, dok: int, nr: int, text: str, abschnitte: list) -> None:
    """Manueller KI-Entwurf: Absätze für das Dashboard merken (wird gleich danach ins Dokument übernommen)."""
    z = zustand(audit_id, dok, nr)
    z.update({"auto_text": text, "abschnitte": abschnitte})
    _zustand_speichern(audit_id, z)


def anstossen(audit_id: str, sofort: bool = False) -> None:
    """Nach einer Änderung an Notizen/Feststellungen: nach der Ruhezeit im Hintergrund aktualisieren."""
    try:   # DQS: Bewertung des Managementsystems und ISO-27001-Checkliste wachsen mit (Ben, 18.12.2026)
        from . import dqs_bewertung
        dqs_bewertung.anstossen(audit_id, sofort)
    except Exception as e:
        print(f"DQS-Bewertung nicht angestoßen: {e}")
    def lauf():
        with _lock:
            if audit_id in _laeuft:
                return
            _laeuft.add(audit_id)
        try:
            def arbeit():
                erg = profil_erstellen(audit_id) + aktualisieren(audit_id)
                f = [x for x in erg if x.get("fehler")]
                if f:
                    raise RuntimeError("; ".join(f"{x['stelle']}: {x['fehler']}" for x in f))
            if _noetig(audit_id):
                fortschritt.als_job("Auditzusammenfassung aktualisieren", audit_id, f"#/audit/{audit_id}/zusammenfassung",
                                    f"zf-{audit_id}", arbeit)
        except Exception as e:
            print(f"Auditzusammenfassung nicht aktualisiert: {e}")
        finally:
            with _lock:
                _laeuft.discard(audit_id)
    with _lock:
        alt = _timer.pop(audit_id, None)
        if alt:
            alt.cancel()
        t = threading.Timer(0.1 if sofort else RUHEZEIT, lauf)
        t.daemon = True
        _timer[audit_id] = t
    t.start()


def _noetig(audit_id: str) -> bool:
    """Gibt es überhaupt etwas zu tun? (sonst keine Anzeige „läuft im Hintergrund“)"""
    from . import ki, zusammenfassung as zf
    try:
        for st in zf.stellen(audit_id):
            if st["komplex"]:
                continue
            z = zustand(audit_id, st["dok"], st["nr"])
            if st["art"] == "firmenprofil":
                if not z.get("profil_erstellt") and not st["text"].strip() and ki.wahl(st["zweck"]) != "aus":
                    return True
            elif st["art"] == "audit" and (ki.wahl(st["zweck"]) != "aus" or mit_bausteinen(st)):
                if z.get("material") != material_hash(audit_id, st):
                    return True
    except Exception:
        return False
    return False


def laeuft(audit_id: str) -> bool:
    with _lock:
        return audit_id in _laeuft


def dashboard(audit_id: str) -> list[dict]:
    from . import ki, planung, zusammenfassung as zf
    a = audits.get_audit(audit_id)
    stds = planung.standards(a["stammdaten"])
    material = _hat_material(audit_id)
    out, anstoss = [], False
    for st in zf.stellen(audit_id):
        z = zustand(audit_id, st["dok"], st["nr"])
        pk = abdeckung(st, z, stds, audit_id)
        offen = [p for p in pk if p["status"] == "fehlt"]
        wachsend = st["art"] == "audit" and not st["komplex"]
        aktuell = True
        if wachsend and material and (ki.wahl(st["zweck"]) != "aus" or mit_bausteinen(st)):
            h = material_hash(audit_id, st)
            aktuell = z.get("material") == h
            if not aktuell and z.get("fehler_material") != h:
                anstoss = True   # z. B. Notizen von vor dem Update: einmal nachziehen
        out.append({"dok": st["dok"], "nr": st["nr"], "titel": st["titel"], "art": st["art"], "punkte": pk,
                    "offen": len(offen), "vorschlag": z.get("vorschlag") or "", "fehler": z.get("fehler") or "",
                    "zeit": z.get("zeit") or "", "wachsend": wachsend, "aktuell": aktuell})
    if anstoss and not laeuft(audit_id):
        anstossen(audit_id, sofort=True)
    return out
