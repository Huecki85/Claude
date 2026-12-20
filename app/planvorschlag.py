"""Auditplanvorschlag aus den gewählten Audittagen (Ben, 18.12.2026).

In der Gesamtübersicht der Auditplanung stehen alle Tage des Auditzeitraums zum Anhaken. „Auditplanung erstellen“
legt für die angehakten Tage einen Vorschlag an:

- Jeder Tag beginnt mit „Abstimmung des Audittages“ (am ersten Tag danach das Eröffnungsgespräch).
- Bei mehr als einem Auditor vor dem Tagesabschlussgespräch immer 30 Minuten „Auditorenzeit“.
- Am Ende jedes Tages „Tagesabschlussgespräch“ und danach „Ende des Audittages“ (Dauer 0, also mit der Endzeit des
  Tagesabschlussgesprächs). Am letzten Audittag steht an dieser Stelle das Abschlussgespräch (Annahme von Claude).
- Dazwischen die fachlichen Sessions. Bei mehreren Auditoren laufen sie parallel (je Auditor eine Session), damit das
  Team höchstens die Rahmensessions gemeinsam auditiert (Prüfprotokoll: max. 50 % gemeinsam).
- Die Zeit wird so verteilt, dass die Summe der beauftragten Auditzeit der Stufe entspricht. Mittagspause (30 min,
  nicht anrechenbar) gegen 12 Uhr, wenn der Tag länger als 6 Stunden ist.

Welche fachlichen Sessions:
- TNC: Themen der Themenliste, die zu den Standards des Audits gehören; bei Überwachungsaudits die Pflichtthemen zuerst.
- DQS: Prozesse, die im abgelegten Auditzyklusplan für dieses Jahr dran sind. Ohne Zyklusplan die Prozesse aus dem Reiter
  „Managementsystem und seine Prozesse“.
"""
from __future__ import annotations

import base64
import io
import math
import re
import uuid
import zipfile
from datetime import date
from pathlib import Path

from . import audits, db, eigennotizen, planung, wordsync

KIND_ZYKLUS = "dqszyklusplan"
AUDITORENZEIT = 30
PAUSE = 30
MIN_SESSION = 30

RAHMEN = {"Abstimmung des Audittages": 30, "Eröffnungsgespräch": 30, "Auditorenzeit": AUDITORENZEIT,
          "Tagesabschlussgespräch": 15, "Abschlussgespräch": 30, "Ende des Audittages": 0, "Pause": PAUSE,
          "Klärung offener Punkte": 30}


# ------------------------------------------------------------------ DQS-Auditzyklusplan lesen

ZYKLUS_MUSTER = {
    "E": r"\b(e|za|ze|erst\w*|zertifizierung\w*|initial\w*|certification|ca|stage\s*2|stufe\s*2)\b",
    "F1": r"\b(f\s*1|ü\s*-?\s*a\s*1|üa\s*1|1\.?\s*über\w*|sa\s*1|surveillance\s*1|1st\s*surv\w*|überwachung\s*1|ua\s*1)\b",
    "F2": r"\b(f\s*2|ü\s*-?\s*a\s*2|üa\s*2|2\.?\s*über\w*|sa\s*2|surveillance\s*2|2nd\s*surv\w*|überwachung\s*2|ua\s*2)\b",
    "W": r"\b(w|ra|rz|re-?\s*zert\w*|rezert\w*|re-?\s*cert\w*|recert\w*|wiederhol\w*)\b",
}
RX_PROZESS_KOPF = re.compile(r"prozess|process|thema|themen|bereich|element|anforderung|kapitel|norm|aktivität|activity", re.I)
RX_NR_KOPF = re.compile(r"^\s*(nr\.?|no\.?|id|kennung|lfd|#)\s*$", re.I)
RX_NR_WERT = re.compile(r"^[A-Z]{1,4}[-_ .]?\d{1,3}(\.\d+)?$|^E\.\d+$")
RX_LEER = re.compile(r"^\s*(-|–|—|0|nein|no|n|/|\.|o)?\s*$", re.I)


def _zellen(v) -> str:
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else str(v)
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


def _tabellen(name: str, roh: bytes) -> list[list[list[str]]]:
    """Alle Tabellen der Datei als Liste von Zeilen (Excel je Blatt, Word je Tabelle, PDF je Seite/Tabelle, CSV)."""
    suf = Path(name).suffix.lower()
    out: list[list[list[str]]] = []
    if suf in (".xlsx", ".xlsm") or roh[:2] == b"PK" and b"xl/workbook" in roh[:4000]:
        from . import dqs_zeitplan   # liest per XML (DQS-Dateien lehnt openpyxl wegen der Datenüberprüfung ab)
        with zipfile.ZipFile(io.BytesIO(roh)) as z:
            for _, pfad in dqs_zeitplan._blaetter(z).items():
                try:
                    out.append([[_zellen(c) for c in r] for r in dqs_zeitplan._zeilen(z, pfad)])
                except KeyError:
                    continue
        return out
    if suf in (".docx", ".docm"):
        from docx import Document
        for t in Document(io.BytesIO(roh)).tables:
            out.append([[_zellen(c.text) for c in r.cells] for r in t.rows])
        return out
    if suf == ".pdf":
        import pdfplumber
        with pdfplumber.open(io.BytesIO(roh)) as pdf:
            for page in pdf.pages:
                for tab in page.extract_tables() or []:
                    out.append([[_zellen(c) for c in r] for r in tab])
        # über Seiten hinweg fortgesetzte Tabellen gleicher Breite zusammenlegen
        zus: list[list[list[str]]] = []
        for t in out:
            if zus and t and zus[-1] and len(t[0]) == len(zus[-1][0]):
                zus[-1] += t
            else:
                zus.append(t)
        return zus
    if suf in (".csv", ".txt"):
        import csv
        text = roh.decode("utf-8-sig", errors="replace")
        trenner = ";" if text.count(";") > text.count(",") else ","
        return [[[_zellen(c) for c in r] for r in csv.reader(io.StringIO(text), delimiter=trenner)]]
    raise audits.Fehler(f"„{name}“: Format nicht unterstützt. Bitte den Auditzyklusplan als Excel, Word, PDF oder CSV ablegen.")


def _kopf_texte(rows: list[list[str]], h: int) -> list[str]:
    """Spaltenköpfe aus Zeile h (und ggf. h-1); leere Zellen verbundener Köpfe (z. B. ein Jahr über zwei Spalten) erben links."""
    # die Zeile davor nur, wenn sie selbst wie eine Kopfzeile aussieht (mind. 2 Zellen; kein Titel über der Tabelle)
    teile = ([rows[h - 1]] if h and sum(1 for c in rows[h - 1] if c) >= 2 else []) + [rows[h]]
    breite = max((len(r) for r in teile), default=0)
    kopf = [""] * breite
    for r in teile:
        letzter = ""
        for c in range(breite):
            v = r[c] if c < len(r) else ""
            if v:
                letzter = v
            elif r is not rows[h] and letzter and re.fullmatch(r"(19|20)\d\d", letzter):
                v = letzter
            if v and v not in kopf[c]:
                kopf[c] = (kopf[c] + " " + v).strip()
    return kopf


def _ist_spaltenkopf(text: str) -> bool:
    if re.search(r"\b(19|20)\d\d\b", text):
        return True
    return any(re.search(m, text, re.I) for m in ZYKLUS_MUSTER.values())


def zyklus_lesen(name: str, roh: bytes) -> dict:
    """Matrix „Prozess × Audit/Jahr“ finden. Ergebnis: {spalten: [Kopf], prozesse: [{nr, name, marken: {Kopf: Wert}}]}."""
    bestes = None
    for rows in _tabellen(name, roh):
        rows = [r for r in rows if any(c for c in r)]
        for h in range(min(len(rows), 15)):
            kopf = _kopf_texte(rows, h)
            pcol = next((c for c, k in enumerate(kopf) if RX_PROZESS_KOPF.search(k) and not _ist_spaltenkopf(k)), None)
            spalten = [c for c, k in enumerate(kopf) if c != pcol and _ist_spaltenkopf(k) and not RX_PROZESS_KOPF.search(k)]
            if pcol is None or not spalten:
                continue
            ncol = next((c for c, k in enumerate(kopf) if RX_NR_KOPF.match(k)), None)
            prozesse = []
            for r in rows[h + 1:]:
                nm = r[pcol] if pcol < len(r) else ""
                nr = r[ncol] if ncol is not None and ncol < len(r) else ""
                if not nm and not nr:
                    continue
                if ncol is None and RX_NR_WERT.match(nm.split(" ")[0] or ""):
                    nr, nm = nm.split(" ", 1)[0], (nm.split(" ", 1)[1] if " " in nm else nm)
                marken = {kopf[c]: (r[c] if c < len(r) else "") for c in spalten}
                prozesse.append({"nr": nr, "name": nm or nr, "marken": marken})
            if prozesse and (bestes is None or len(prozesse) * len(spalten) > bestes[0]):
                bestes = (len(prozesse) * len(spalten), {"spalten": [kopf[c] for c in spalten], "prozesse": prozesse})
            break
    if not bestes:
        raise audits.Fehler(f"In „{name}“ wurde kein Auditzyklusplan erkannt. Erwartet wird eine Tabelle mit einer Spalte "
                            "„Prozess“ (oder Thema) und je Audit bzw. Jahr einer Spalte (z. B. 2026, 2027 oder E, F1, F2, W), "
                            "in der die fälligen Prozesse markiert sind (x, ✓ …).")
    return bestes[1]


def zyklus_code(sd: dict) -> str:
    art = " ".join(str(sd.get(f"Auditart{i}") or "") for i in range(1, 5)).lower()
    if re.search(r"re-?zert|wiederhol|re-?cert", art):
        return "W"
    if re.search(r"2\.\s*über|überwachung\w*\s*2|üa\s*2|surveillance\s*2", art):
        return "F2"
    if re.search(r"über|surveillance", art):
        return "F1"
    if re.search(r"zertifizierung|erst|initial|certification", art):
        return "E"
    return ""


def audit_jahr(sd: dict) -> str:
    v, _ = planung.zeitraum(sd, False)
    return v[:4] if v else str(sd.get("Auditjahr") or "").strip()[:4]


def spalte_waehlen(spalten: list[str], sd: dict) -> str:
    """Spalte des laufenden Audits: Jahr des Auditzeitraums, sonst die Auditart (E/F1/F2/W)."""
    jahr, code = audit_jahr(sd), zyklus_code(sd)
    def punkte(k):
        p = 0
        if jahr and re.search(rf"\b{jahr}\b", k):
            p += 2
        if code and re.search(ZYKLUS_MUSTER[code], k, re.I):
            p += 1
        return p
    best = max(spalten, key=punkte, default="")
    return best if best and punkte(best) else ""


def faellig(zyklus: dict, spalte: str) -> list[dict]:
    return [{"nr": p["nr"], "name": p["name"]} for p in zyklus.get("prozesse") or []
            if spalte and not RX_LEER.match(str((p.get("marken") or {}).get(spalte, "")))]


def zyklus_gemerkt(audit_id: str) -> dict | None:
    l = planung._items(audit_id, KIND_ZYKLUS)
    return l[-1] if l else None


def zyklus_info(audit_id: str, sd: dict) -> dict | None:
    z = zyklus_gemerkt(audit_id)
    if not z:
        return None
    sp = z.get("spalte") or spalte_waehlen(z.get("spalten") or [], sd)
    return {"datei": z.get("datei"), "spalten": z.get("spalten") or [], "spalte": sp, "spalte_fest": bool(z.get("spalte")),
            "faellig": faellig(z, sp), "prozesse": len(z.get("prozesse") or []), "eingelesen": z.get("eingelesen")}


def zyklus_ablegen(audit_id: str, dateien: list[dict]) -> dict:
    """Auditzyklusplan (Drag & Drop in der Gesamtübersicht) lesen, Datei in den Auditordner, Daten merken."""
    if not dateien:
        raise audits.Fehler("Keine Datei übergeben.")
    from . import dqs_bestellung
    a = audits.get_audit(audit_id)
    f = dateien[-1]
    name = Path(str(f.get("name") or "Auditzyklusplan")).name
    roh = base64.b64decode(f.get("daten") or "")
    z = zyklus_lesen(name, roh)
    with db.tx() as con:   # nur ein Zyklusplan je Audit (der neue ersetzt den alten; die alte Datei bleibt im Ordner)
        con.execute("DELETE FROM items WHERE audit_id=? AND kind=?", (audit_id, KIND_ZYKLUS))
    dqs_bestellung.speichern(audit_id, name, roh, {**z, "art": "Auditzyklusplan"}, kind=KIND_ZYKLUS, schluessel="art",
                             titel="DQS-Auditzyklusplan")
    audits.write_snapshot(audit_id)
    return zyklus_info(audit_id, a["stammdaten"])


def zyklus_spalte(audit_id: str, spalte: str) -> dict:
    z = zyklus_gemerkt(audit_id)
    if not z:
        raise audits.Fehler("Es ist noch kein Auditzyklusplan abgelegt.")
    if spalte and spalte not in (z.get("spalten") or []):
        raise audits.Fehler("Diese Spalte gibt es im Auditzyklusplan nicht.")
    d = {k: v for k, v in z.items() if k != "_id"}
    d["spalte"] = spalte
    with db.tx() as con:
        con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(d), db.now(), z["_id"], audit_id))
    return zyklus_info(audit_id, audits.get_audit(audit_id)["stammdaten"])


# ------------------------------------------------------------------ Sessions auswählen

def _themen_tnc(sd: dict, stelle: str = "") -> list[str]:
    sp = set(planung.spalten_standard(sd, stelle))
    th = [t for t in planung.themen() if t.get("art") != "ablauf"]
    def passt(t):
        norm = planung.norm_abgeleitet(t.get("norm") or {})
        werte = {k for k, v in norm.items() if v}
        return bool(werte & sp) if sp else bool(werte)
    namen = [t["thema"] for t in th if passt(t)]
    ueberwachung = any(re.search(r"überwachung", str(sd.get(f"Auditart{i}") or ""), re.I) for i in range(1, 5))
    if ueberwachung:
        from . import config
        pflicht = [p for p in config.load().get("planung_pflicht_ueberwachung") or [] if p in namen]
        namen = pflicht + [n for n in namen if n not in pflicht]
    return namen


def sessions_vorschlag(audit_id: str, sd: dict) -> tuple[list[str], str]:
    """(fachliche Sessions in Reihenfolge, Herkunft für die Meldung)."""
    if audits.stelle_von(audit_id) == "DQS":
        zi = zyklus_info(audit_id, sd)
        if zi:
            if not zi["spalte"]:
                raise audits.Fehler("Im Auditzyklusplan ist keine Spalte für dieses Audit erkennbar "
                                    f"(Jahr {audit_jahr(sd) or '?'}). Bitte die Spalte in der Gesamtübersicht auswählen.")
            namen = [(f"{p['nr']} {p['name']}".strip() if p["nr"] and p["nr"] not in p["name"] else p["name"]) for p in zi["faellig"]]
            if not namen:
                raise audits.Fehler(f"Im Auditzyklusplan ist in der Spalte „{zi['spalte']}“ kein Prozess markiert.")
            return namen, f"Auditzyklusplan, Spalte „{zi['spalte']}“"
        try:
            from . import dqs_prozesse
            pr = dqs_prozesse.aufbauen(audit_id).get("prozesse") or []
        except Exception:
            pr = []
        if pr:
            return [(f"{p.get('nr')} {p['prozess']}".strip() if p.get("nr") else p["prozess"]) for p in pr], \
                "alle Prozesse aus „Managementsystem und seine Prozesse“ (kein Auditzyklusplan abgelegt)"
        return _themen_tnc(sd, "DQS"), "Themenliste (kein Auditzyklusplan abgelegt)"
    return _themen_tnc(sd), "Themenliste der Auditplanung"


# ------------------------------------------------------------------ Plan bauen

def _aufteilen(gesamt: int, teile: int, raster: int = 15) -> list[int]:
    """gesamt Minuten auf teile Stücke im Raster; der Rest kommt auf das letzte Stück."""
    if teile <= 0:
        return []
    basis = (gesamt // teile) // raster * raster
    out = [basis] * teile
    rest = gesamt - basis * teile
    i = 0
    while rest >= raster and teile > 1:
        out[i % (teile - 1)] += raster
        rest -= raster
        i += 1
    out[-1] += rest
    return out


def _min(s: str) -> int:
    m = re.match(r"\s*(\d{1,2})[:.](\d{2})", s or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else 9 * 60


def bauen(tage: list[str], sd: dict, sessions: list[str], soll_min: int | None, beginn: str = "09:00",
          dqs: bool = False, standort: str = "") -> dict:
    """Audittage für eine Stufe. tage: ISO-Daten (sortiert). Ergebnis {tage: [{datum, beginn, zeilen}], hinweise}."""
    tage = sorted(dict.fromkeys(tage))
    n = len(tage)
    namen = planung.team(sd)
    team = [planung.kuerzel(x) for x in namen]
    auditor_keys = ["Auditleiter"] + [f"Auditor{i}" for i in range(1, 7)]
    lanes = [planung.kuerzel(str(sd.get(k)).strip()) for k in auditor_keys if str(sd.get(k) or "").strip() not in ("", "---")]
    lanes = list(dict.fromkeys(lanes)) or team[:1] or [""]
    alle = ", ".join(team)
    L = len(lanes)
    hinweise = []

    def zeile(prozess, dauer, auditor, **extra):
        z = {"uid": uuid.uuid4().hex[:10], "prozess": prozess, "dauer": dauer, "auditor": auditor, "vorschlag": True, **extra}
        if standort:   # Ben (20.12.2026): Anschrift des Hauptstandorts, umbrochen auf 20 Zeichen
            z["standort" if dqs else "ort"] = standort
        if dqs:
            if prozess == "Pause":
                z["anrechenbar"] = False
        return z

    # Rahmen je Tag (Person-Minuten zählen je Teammitglied)
    def rahmen(i):
        vor = ["Abstimmung des Audittages"] + (["Eröffnungsgespräch"] if i == 0 else [])
        nach = (["Auditorenzeit"] if L > 1 else []) + (["Abschlussgespräch"] if i == n - 1 else ["Tagesabschlussgespräch"])
        return vor, nach
    k_team = max(len(team), 1)
    rahmen_pm = sum(sum(RAHMEN[x] for x in v + h) * k_team for v, h in map(rahmen, range(n)))
    if soll_min is None:
        soll_min = 8 * 60 * L * n
        hinweise.append("Keine beauftragte Auditzeit hinterlegt – je Auditor und Tag 8 Stunden angenommen.")
    frei_lane = (soll_min - rahmen_pm) / L   # fachliche Minuten je Auditor über alle Tage
    if frei_lane < MIN_SESSION * n:
        hinweise.append("Die beauftragte Auditzeit reicht kaum für den Rahmen (Abstimmung, Eröffnung, Abschluss) – "
                        "bitte Tage oder Auditzeit prüfen.")
        frei_lane = max(frei_lane, 0)
    if frei_lane != int(frei_lane):
        hinweise.append(f"Die Auditzeit lässt sich nicht genau auf {L} Auditoren aufteilen – Abweichung unter einer Minute je Auditor.")
    je_tag = _aufteilen(int(round(frei_lane)), n)

    # Slots (gleichzeitige Sessions der Auditoren) auf die Tage verteilen
    max_slots = [max(w // MIN_SESSION, 0) for w in je_tag]
    noetig = math.ceil(len(sessions) / L) if sessions else n
    slots_ges = min(noetig, sum(max_slots)) or 0
    slots = [0] * n
    if slots_ges:
        anteil = [slots_ges * w / max(sum(je_tag), 1) for w in je_tag]
        slots = [min(int(a), m) for a, m in zip(anteil, max_slots)]
        for _ in range(slots_ges - sum(slots)):
            kand = [i for i in range(n) if slots[i] < max_slots[i]]
            if not kand:
                break
            i = max(kand, key=lambda i: (anteil[i] - slots[i], -i))
            slots[i] += 1
    for i in range(n):   # Tag mit Zeit, aber ohne Slot: eine Session „Klärung offener Punkte“
        if not slots[i] and je_tag[i] > 0:
            slots[i] = 1

    offen = list(sessions)
    out = []
    for i, datum in enumerate(tage):
        vor, nach = rahmen(i)
        zl = [zeile(x, RAHMEN[x], alle) for x in vor]
        cur = _min(beginn) + sum(RAHMEN[x] for x in vor)
        pause_da = False
        tag_lang = sum(RAHMEN[x] for x in vor + nach) + je_tag[i] > 6 * 60
        for d in _aufteilen(je_tag[i], slots[i]):
            if tag_lang and not pause_da and cur >= 11 * 60 and (cur >= 12 * 60 or cur + d > 12 * 60 + 45):
                zl.append(zeile("Pause", PAUSE, "" if not dqs else alle))
                cur += PAUSE
                pause_da = True
            for j, k in enumerate(lanes):
                name = offen.pop(0) if offen else "Klärung offener Punkte"
                z = zeile(name, d, k)
                if j:
                    z["parallel"] = True
                zl.append(z)
            cur += d
        if tag_lang and not pause_da:   # Pause nach der letzten Session vor dem Abschluss
            zl.append(zeile("Pause", PAUSE, "" if not dqs else alle))
        for x in nach:
            zl.append(zeile(x, RAHMEN[x], alle))
        zl.append(zeile("Ende des Audittages", 0, ""))
        lane_min = je_tag[i] + sum(RAHMEN[x] for x in vor + nach)
        tag_pm = sum(RAHMEN[x] for x in vor + nach) * k_team + je_tag[i] * L
        if L > 1 and AUDITORENZEIT * k_team > tag_pm * 0.1 + 0.5:
            hinweise.append(f"{date.fromisoformat(datum):%d.%m.%Y}: Die Auditorenzeit (30 min) ist mehr als 10 % der Auditzeit "
                            "des Tages (Prüfprotokoll „Auditorenabstimmung“) – ggf. weniger Tage anhaken.")
        if lane_min > 600:
            std = f"{lane_min / 60:.1f}".replace(".", ",")
            hinweise.append(f"{date.fromisoformat(datum):%d.%m.%Y}: {std} h Auditzeit je Auditor – mehr als 10 h. "
                            "Bitte einen weiteren Tag anhaken.")
        out.append({"datum": datum, "beginn": beginn, "zeilen": zl})
    if offen:
        hinweise.append(f"{len(offen)} Session(s) passen zeitlich nicht mehr hinein (mind. {MIN_SESSION} min je Session): "
                        + ", ".join(offen))
    from . import plancreator   # „Klärung offener Punkte“ höchstens einmal im Plan (Ben, 20.12.2026)
    plancreator.einmal_klaerung(out)
    return {"tage": out, "hinweise": hinweise, "lanes": lanes}


def erstellen(audit_id: str, stufen: dict, beginn: str = "09:00", soll: dict | None = None, ersetzen: bool = False) -> dict:
    """stufen: {"stufe1": [ISO-Daten], "audit": [...]}; soll: beauftragte Auditzeit je Stufe in Stunden (aus der Oberfläche)."""
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    soll = soll or {}
    stufen = {k: [d for d in (v or []) if wordsync.parse_date(d)] for k, v in (stufen or {}).items() if k in ("stufe1", "audit")}
    stufen = {k: v for k, v in stufen.items() if v}
    if not stufen:
        raise audits.Fehler("Bitte zuerst die Tage anhaken, an denen auditiert wird.")
    noetig, _ = planung.stufe1_noetig(sd)
    vorhanden = [t for t in planung.tage(audit_id) if t.get("zeilen")]
    betroffen = [t for t in vorhanden if (bool(t.get("stufe1")) and noetig and "stufe1" in stufen)
                 or (not (t.get("stufe1") and noetig) and "audit" in stufen)]
    if betroffen and not ersetzen:
        return {"rueckfrage": f"Es sind schon {len(betroffen)} Audittag(e) geplant. Durch den neuen Vorschlag ersetzen? "
                              "(Die bisherige Planung wird aufbewahrt.)"}
    dqs = audits.stelle_von(audit_id) == "DQS"
    # Ben (20.12.2026): in der Spalte „Standort“ steht die Anschrift (Hauptstandort), umbrochen auf 20 Zeichen
    from . import standorte as _st
    standort = _st.adresse_umbrochen(_st.sitz(sd))
    sessions, herkunft = sessions_vorschlag(audit_id, sd)
    ergebnis, hinweise = {}, []
    # Stufe 1 und Stufe 2 bekommen dieselbe Liste in derselben Reihenfolge (was nicht passt, steht in den Hinweisen)
    for st, tage in stufen.items():
        s = soll.get(st)
        try:
            soll_min = int(round(float(s) * 60)) if s not in (None, "") else None
        except (TypeError, ValueError):
            soll_min = None
        r = bauen(tage, sd, sessions, soll_min, beginn or "09:00", dqs, standort)
        ergebnis[st] = r
        hinweise += [(("Stufe 1: " if st == "stufe1" else "Stufe 2: ") if len(stufen) > 1 else "") + h for h in r["hinweise"]]
    if betroffen:
        eigennotizen._neu(audit_id, "plansicherung", {"zeit": db.now(), "grund": "Auditplanvorschlag erstellt",
                                                       "tage": [{k: v for k, v in t.items() if k != "_id"} for t in betroffen]})
        with db.tx() as con:
            for t in betroffen:
                con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind='audittag'", (t["_id"], audit_id))
    n_tage = n_zeilen = 0
    for st, r in ergebnis.items():
        for t in r["tage"]:
            planung.prozessnummern_abtrennen(t["zeilen"])   # Ben: Prozessnummern nicht im Auditplan
            eigennotizen._neu(audit_id, "audittag", {**t, "stufe1": st == "stufe1", "aus_vorschlag": True})
            n_tage += 1
            n_zeilen += len(t["zeilen"])
    with db.tx() as con:
        db.log(con, audit_id, "Auditplanvorschlag erstellt", f"{n_tage} Audittag(e), Sessions aus: {herkunft}"
               + (f", {len(betroffen)} bisherige(r) Tag(e) ersetzt" if betroffen else ""))
    audits.write_snapshot(audit_id)
    hinweise = [planung.ohne_prozessnummern_text(h) for h in hinweise]
    return {"tage": n_tage, "zeilen": n_zeilen, "ersetzt": len(betroffen), "herkunft": herkunft,
            "sessions": len(sessions), "hinweise": hinweise}
