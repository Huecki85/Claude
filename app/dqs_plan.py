"""DQS-Auditplan (Ben, 15.12.2026): PDF „AuditPlan“ der DQS für Stufe 1 und Stufe 2 auslesen.

Der Plan hat je Audittag („Auditdatum: TT.MM.JJJJ“) eine Tabelle mit den Spalten Zeit, Ort, Thema / Prozess,
Auditregelwerk(e), Referenz, Abteilung, Teilnehmer, Auditor(en) und Remote; eine Tabelle kann auf der nächsten Seite
ohne neues Auditdatum weitergehen. Am Ende steht die „Zusammenfassung der Auditzeit“ (Stunden je Tag und Auditor).
Anders als ein Plan aus einem verbundenen Audit gehört der DQS-Plan zu diesem Audit: die Daten bleiben, wie sie sind.
"""
from __future__ import annotations

import io
import re

from . import planung, wordsync

KIND = "dqsplan"
SPALTEN = ["zeit", "ort", "thema", "regelwerk", "referenz", "abteilung", "teilnehmer", "auditor", "remote"]
KOPF = {"zeit": "zeit", "ort": "ort", "thema/prozess": "thema", "auditregelwerk(e)": "regelwerk", "referenz": "referenz",
        "abteilung": "abteilung", "teilnehmer": "teilnehmer", "auditor(en)": "auditor", "remote": "remote"}


def _kopf(x: str) -> str:
    k = re.sub(r"\s+", "", str(x or "").lower())
    return KOPF.get(k, k)
# Zeilen, die keine Auditzeit sind (die DQS zählt sie in der Zusammenfassung der Auditzeit nicht mit)
KEINE_AUDITZEIT = re.compile(r"(?i)^(mittagspause|pause|ankunft|abreise|anreise)\b")
_DATUM = re.compile(r"(\d{1,2}\.\d{1,2}\.\d{4})")


def _text(roh: bytes, seiten: int | None = None) -> str:
    import pdfplumber
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        return "\n".join((p.extract_text() or "") for p in pdf.pages[:seiten])


def ist_dqs_plan(roh: bytes) -> bool:
    try:
        t = _text(roh, 3)
    except Exception:
        return False
    return "AuditPlan" in t and "DQS" in t and ("Auditzeitplan" in t or "Auditdatum:" in t)


def _zelle(x) -> str:
    return str(x or "").strip()


def _einzeilig(x: str) -> str:
    """Zeilenumbrüche der PDF-Zelle zusammenführen („Identitäts-\\nund“ → „Identitäts- und“)."""
    return re.sub(r"\s+", " ", str(x or "").replace("\n", " ")).strip()


def _iso(d: str) -> str:
    x = wordsync.parse_date(d)
    return x.isoformat() if x else ""


def lesen(roh: bytes, name: str = "") -> dict:
    import pdfplumber
    out = {"stufe1": False, "zeitraum": ["", ""], "auditteam": "", "tage": [], "zusammenfassung": {}, "plan_id": "",
           "stand": "", "datei": name}
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        erste = pdf.pages[0].extract_text() or ""
        out["stufe1"] = bool(re.search(r"Stufe\s*1\b|Stage\s*1\b", erste)) or bool(re.search(r"(?i)stage-?1|stufe-?1", name))
        m = re.search(r"Auditdatum\s+(\d{1,2}\.\d{1,2}\.\d{4})\s*-\s*(\d{1,2}\.\d{1,2}\.\d{4})", erste)
        if m:
            out["zeitraum"] = [_iso(m.group(1)), _iso(m.group(2))]
        m = re.search(r"Auditteam\s+(.+)", erste)
        if m:
            out["auditteam"] = m.group(1).strip()
        m = re.search(r"ID:\s*(\w+)", erste)
        if m:
            out["plan_id"] = m.group(1)
        m = re.search(r"\n[^\n]*?(\d{1,2}\.\d{1,2}\.\d{4})\s+AuditPlan", erste)
        if m:
            out["stand"] = _iso(m.group(1))
        for page in pdf.pages:
            seiten_daten = re.findall(r"Auditdatum:\s*(\d{1,2}\.\d{1,2}\.\d{4})", page.extract_text() or "")
            n_plan = 0
            for t in page.extract_tables() or []:
                rows = [[_zelle(x) for x in r if x is not None] for r in t]
                # Zusammenfassung der Auditzeit: „TT.MM.JJJJ | 7.5 Stunden“
                if any("Zusammenfassung der Auditzeit" in " ".join(r) for r in rows):
                    for r in rows:
                        if len(r) >= 2 and _DATUM.fullmatch(r[0]):
                            h = re.search(r"([\d.,]+)\s*Stunden", r[1])
                            if h:
                                out["zusammenfassung"][_iso(r[0])] = float(h.group(1).replace(",", "."))
                    continue
                k = next((i for i, r in enumerate(rows) if [_kopf(x) for x in r[:2]] == ["zeit", "ort"]), None)
                if k is None:
                    continue
                spalten = [_kopf(x) for x in rows[k]]
                datum = ""
                for r in rows[:k]:
                    m = re.search(r"Auditdatum:\s*(\d{1,2}\.\d{1,2}\.\d{4})", " ".join(r))
                    if m:
                        datum = _iso(m.group(1))
                if not datum and n_plan < len(seiten_daten) and not any("Auditdatum" in " ".join(r) for r in rows[:k]):
                    datum = _iso(seiten_daten[n_plan])   # Datum steht über der Tabelle statt in ihr
                n_plan += 1
                if datum or not out["tage"]:
                    out["tage"].append({"datum": datum, "zeilen": []})
                for r in rows[k + 1:]:
                    if len(r) < len(spalten) - 1 or not re.match(r"\d{1,2}[:.]\d{2}", r[0] or ""):
                        continue
                    w = dict(zip(spalten, r))
                    out["tage"][-1]["zeilen"].append(w)
    out["tage"] = [t for t in out["tage"] if t["zeilen"]]
    return out


def _zeit(z: str) -> tuple[str, str]:
    m = re.findall(r"(\d{1,2})[:.](\d{2})", z or "")
    f = [f"{int(h):02d}:{mi}" for h, mi in m]
    return (f[0] if f else "", f[1] if len(f) > 1 else "")


def _auditor(namen: str, team_kz: list[tuple[str, str]]) -> str:
    out = []
    for n in re.split(r"[,;/]|\s+und\s+", _einzeilig(namen)):
        n = re.sub(r"\s*\((?:Teamleiter|Auditleiter|Auditor|Experte)[^)]*\)", "", n).strip()
        if not n:
            continue
        k = next((k for name, k in team_kz if name.lower() == n.lower() or k.lower() == n.lower()), None)
        out.append(k or n)
    return ", ".join(out)


def als_zeilen(tag: dict, sd: dict) -> list[dict]:
    """Zeilen eines Audittags im Format der Auditplanung (von, bis, ort, prozess, auditor, partner, norm, remote)."""
    team_kz = planung._auditoren_kz(sd)
    out, vorher = [], None
    for w in tag["zeilen"]:
        von, bis = _zeit(w.get("zeit", ""))
        thema = _einzeilig(w.get("thema", ""))
        ort_roh = [x.strip() for x in (w.get("ort") or "").split("\n") if x.strip()]
        ort_teile = [x for x in ort_roh if not re.fullmatch(r"\d{4,}", x)]
        az = next((x for x in ort_roh if re.fullmatch(r"\d{4,}", x)), "")
        ort = _einzeilig(w.get("abteilung", ""))   # Spalte „Bereich/Abteilung“; der Ort steht unter „Standort“
        standort = f"{az}-{_einzeilig(' '.join(ort_teile))}" if az and ort_teile else _einzeilig(" ".join(ort_roh))
        ref = _einzeilig(w.get("referenz", ""))
        regel = _einzeilig(w.get("regelwerk", ""))
        z = {"von": von, "bis": bis, "ort": ort, "standort": standort, "prozess": thema,
             "auditor": _auditor(w.get("auditor", ""), team_kz),
             "partner": _einzeilig(w.get("teilnehmer", "")),
             "norm": " ".join(x for x in [regel, ref] if x)}
        if KEINE_AUDITZEIT.match(thema):
            z["anrechenbar"] = False   # wie „Anrechenbar: Nein“ im DQS-Auditzeitplan
        if (w.get("remote") or "").strip().lower() in ("ja", "yes", "x"):
            z["remote"] = True
        if vorher and von and von == vorher.get("von") and bis == vorher.get("bis"):
            z["parallel"] = True
        out.append(z)
        vorher = z
    return out


def nachziehen(audit_id: str) -> int:
    """DQS-Audittage, die vor dem 15.12.2026 (abends) eingelesen wurden, auf den neuen Stand bringen (Ben: „die Haken bei
    Anrechenbar sind nicht korrekt“): Pause, Ankunft u. Ä. ohne eigene Angabe → nicht anrechenbar; der Ort aus dem Plan
    stand damals unter „Bereich/Abteilung“ und wird zum Standort („AZ-Ort“), wenn er zu einem bekannten Standort passt."""
    from . import audits, db, dqs_zeitplan
    if audits.stelle_von(audit_id) != "DQS":
        return 0
    sd = audits.get_audit(audit_id)["stammdaten"]
    orte = dqs_zeitplan.standorte(audit_id, sd)
    n = 0
    for t in planung.tage(audit_id):
        # Ben (20.12.2026): Prozessnummern nicht im Auditplan (bleiben intern in prozess_nr)
        geaendert = planung.prozessnummern_abtrennen(t.get("zeilen") or [])
        for z in t.get("zeilen") or []:
            if "anrechenbar" not in z and KEINE_AUDITZEIT.match(str(z.get("prozess") or "").strip()):
                z["anrechenbar"] = False
                geaendert = True
            if t.get("aus_dqs_plan") and "standort" not in z:
                ort = str(z.get("ort") or "").strip()
                treffer = next((o for o in orte if ort and o.lower().endswith("-" + ort.lower())), "")
                z["standort"] = treffer
                if treffer:
                    z["ort"] = ""
                geaendert = True
        if geaendert:
            d = {k: v for k, v in t.items() if k != "_id"}
            with db.tx() as con:
                con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=? AND kind='audittag'",
                            (db.j(d), db.now(), t["_id"], audit_id))
            n += 1
    return n


def stunden(zeilen: list[dict]) -> float:
    """Auditzeit eines Tages (anrechenbare Zeilen mit Auditor), in Stunden."""
    s = 0
    for z in zeilen:
        if z.get("anrechenbar") is False or not z.get("auditor") or not z.get("von") or not z.get("bis"):
            continue
        a, b = (int(x[:2]) * 60 + int(x[3:]) for x in (z["von"], z["bis"]))
        s += max(0, b - a)
    return round(s / 60, 2)


def hinweise(plan: dict, sd: dict, tage: list[dict]) -> list[str]:
    out = []
    v, b = planung.zeitraum(sd, plan["stufe1"])
    pv, pb = plan["zeitraum"]
    name = "Stufe 1" if plan["stufe1"] else "Stufe 2"
    de = lambda x: (wordsync.parse_date(x).strftime("%d.%m.%Y") if wordsync.parse_date(x) else "")
    if pv and (pv, pb) != (v, b):
        out.append(f"{name}: Auditzeitraum laut Plan {de(pv)}–{de(pb)}, laut Stammdaten "
                   f"{(de(v) + '–' + de(b)) if v else 'noch leer'}.")
    for t in tage:
        soll = plan["zusammenfassung"].get(t["datum"])
        ist = stunden(t["zeilen"])
        if soll is not None and abs(soll - ist) > 0.01:
            out.append(f"{name} {de(t['datum'])}: Auditzeit aus den Sessions {str(ist).replace('.', ',')} h, "
                       f"Zusammenfassung im Plan {str(soll).replace('.', ',')} h.")
    return out
