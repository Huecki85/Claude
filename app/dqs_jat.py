"""DQS-JAT (Ben, 15.12.2026): „Application review & Justification of audit time“ (PDF der DQS).

Alle Angaben werden ausgewertet und je Audit gespeichert (Eintrag kind „dqsjat“), die Datei kommt wie die Bestellung in
den Auditordner. Dazu der Abgleich „Auditzeit laut JAT ↔ Gesamtauditzeit der Bestellung“ (Dashboard im Stammdatenblatt).
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from pathlib import Path

from . import dqs_bestellung

KIND = "dqsjat"

# Zyklus der JAT (E = Erstzertifizierung, F1/F2 = Überwachung, W = Wiederholung/Rezertifizierung)
ZYKLUS_NAME = {"E": "Erstzertifizierung", "F1": "1. Überwachungsaudit", "F2": "2. Überwachungsaudit",
               "W": "Rezertifizierung"}


def _zahl(s) -> float | None:
    s = str(s or "").strip().replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _datum(s: str) -> str:
    """„07/02/2026“ (MM/TT/JJJJ in der englischen JAT) → ISO."""
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s or "")
    if not m:
        return ""
    for fmt in ("%m/%d/%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(m.group(0), fmt).date().isoformat()
        except ValueError:
            continue
    return ""


def ist_jat(text: str) -> bool:
    return "Justification of audit time" in text and ("Calc-No" in text or "auditor days" in text)


def _zelle(t, i, j) -> str:
    try:
        return (t[i][j] or "").strip()
    except (IndexError, TypeError):
        return ""


def auswerten(pdf_bytes: bytes) -> dict:
    import pdfplumber
    d: dict = {"standards": [], "dauer": [], "zyklus": [], "faktoren": []}
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        tabellen = [t for p in pdf.pages for t in p.extract_tables()]
    m = re.search(r"Calc-No\.\s*(\S+)\s+Version\s+(\S+)", text)
    if m:
        d["calc_nr"], d["version"] = m.group(1), m.group(2)
    m = re.search(r"Owner\s+(.+?)\s+Date\s+(\S+)", text)
    if m:
        d["ersteller"], d["datum"] = m.group(1).strip(), _datum(m.group(2))
    for t in tabellen:
        kopf = " ".join(str(c or "") for c in (t[0] if t else []))
        erste = [str(r[0] or "") for r in t if r]
        if kopf.startswith("Calc-No"):
            for r in t:
                k = str(r[0] or "")
                werte = [str(c).strip() for c in r[1:] if c]
                if k.startswith("(main) Ref"):
                    teile = (werte[0] if werte else "").split("\n")
                    for feld, v in zip(("ref_nr", "name", "ort"), teile):
                        d[feld] = v.strip()
                elif k == "Scope":
                    d["geltungsbereich"] = " ".join(werte).replace("\n", " ").strip()
                elif k == "Branch":
                    d["branche"] = " ".join(werte)
                    mm = re.search(r"EAC\s*(\d+)", d["branche"])
                    if mm:
                        d["eac"] = mm.group(1)
                elif k == "additional Branches":
                    d["weitere_branchen"] = " ".join(werte)
                elif "accredited" in k:
                    d["akkreditiert"] = " ".join(werte)
                elif "Competent auditors" in k:
                    d["auditoren_verfuegbar"] = " ".join(werte)
                elif "integrated management" in k:
                    d["integriertes_ms"] = " ".join(werte)
        elif kopf.startswith("Standard") and "headcount" in kopf:
            for r in t[1:]:
                if r and r[0]:
                    d["standards"].append({"standard": r[0], "mitarbeiter": _zahl(r[1]), "mitarbeiter_effektiv": _zahl(r[2]),
                                           "risiko_komplexitaet": _zelle([r], 0, 3), "akkreditierung": _zelle([r], 0, 4),
                                           "akkreditierte_stelle": _zelle([r], 0, 5).replace("\n", " ")})
        elif any("Increase / Decrease" in str(c or "") for r in t for c in r):
            k_i = next((i for i, r in enumerate(t) if any("Increase / Decrease" in str(c or "") for c in r)), None)
            for r in t[k_i + 1:] if k_i is not None else []:
                if r and r[0]:
                    werte = [c for c in r[1:]]
                    d["faktoren"].append({"standard": r[0], "zu_abschlag_prozent": _zahl(werte[0]),
                                          "kombiniert_prozent": _zahl(werte[1]),
                                          "corporate_scheme": next((str(c) for c in werte[2:] if c and not _zahl(c)), ""),
                                          "aat_pt": _zahl(werte[-1])})
        elif any("Calculated auditor days" in e for e in erste):
            for r in t[1:]:
                if not r or not r[1] or not r[0]:
                    continue
                art = "iaf_100" if "IAF" in r[0] else "berechnet"
                d["dauer"].append({"art": art, "standard": r[1], "erst": r[2], "erst_offsite": _zahl(r[3]),
                                   "ueberwachung": r[4], "ueberwachung_offsite": _zahl(r[5]),
                                   "rezert": r[6], "rezert_offsite": _zahl(r[7])})
            for r in t:
                zellen = [str(c or "").strip() for c in r]
                for i, z in enumerate(zellen[:-1]):
                    if z in ("Transition audit", "Transfer audit", "Audit rhythm"):
                        d[{"Transition audit": "umstellungsaudit", "Transfer audit": "transferaudit",
                           "Audit rhythm": "auditrhythmus"}[z]] = zellen[i + 1]
        elif kopf.startswith("Explanation if"):
            for r in t:
                k = str(r[0] or "").replace("\n", " ")
                v = str(r[1] or "").strip() if len(r) > 1 else ""
                if "effective headcount" in k:
                    d["erklaerung_mitarbeiter"] = v.replace("\nt", "").strip()
                elif "risk/complexity" in k:
                    d["erklaerung_risiko"] = v
                elif "increase- and" in k:
                    d["kommentar_faktoren"] = v
                elif "Adjustment" in k:
                    d["kommentar_anpassung"] = v
        elif kopf.startswith("Prepared by"):
            if len(t) > 1:
                d["erstellt"] = str(t[1][0] or "").strip()
                d["geprueft"] = str(t[1][1] or "").strip() if len(t[1]) > 1 else ""
        elif t and t[0] and len(t) > 2 and any(str(c or "").startswith("Ref-No") for c in t[1]):
            std = t[0][0]
            for r in t[3:]:
                if not r or not r[0]:
                    continue
                jahre = str(r[9] or "").split("\n")
                zyklen = str(r[10] or "").split("\n")
                iaf = str(r[11] or "").split("\n")
                pd = str(r[12] or "").split("\n")
                off = str(r[13] or "").split("\n")
                aat = str(r[14] or "").split("\n") if len(r) > 14 else []
                bereich = str(r[1] or "").replace("\n", " ")
                stufe1 = r[0] == "SA" or "Stufe 1" in bereich or "Stage 1" in bereich
                for n, (jahr, zyk) in enumerate(zip(jahre, zyklen)):
                    if n >= len(pd) or not pd[n].strip():
                        continue
                    d["zyklus"].append({"standard": std, "ref_nr": r[0], "bereich": bereich, "stufe1": stufe1,
                                        "mitarbeiter": _zahl(r[5]), "jahr": jahr.strip(), "zyklus": zyk.strip(),
                                        "iaf_pt": _zahl(iaf[n]) if n < len(iaf) else None, "pt": _zahl(pd[n]),
                                        "offsite_prozent": _zahl(off[n]) if n < len(off) else None,
                                        "aat_pt": _zahl(aat[n]) if n < len(aat) else None})
    m = re.search(r"Justification of audit time\s+(\d{2}/\d{2}/\d{4})", text)
    if m:
        d["ausgedruckt"] = _datum(m.group(1))
    return d


def kandidaten(d: dict, datei: str) -> list[dict]:
    out = []

    def add(feld, wert, wo):
        if wert not in (None, ""):
            out.append({"feld": feld, "wert": str(wert), "datei": datei, "fundstelle": wo})

    add("DQSAZ", d.get("ref_nr"), "JAT „(main) Ref. No.“")
    add("Organisation", d.get("name"), "JAT „Name“")
    add("Vorgabe_EAC", d.get("eac"), "JAT „Branch“")
    st = (d.get("standards") or [{}])[0]
    if st.get("mitarbeiter") is not None:
        add("Mitarbeiter", int(st["mitarbeiter"]), "JAT „Total headcount“")
    return out


def als_kandidaten(datei: str, data: bytes):
    if Path(datei).suffix.lower() != ".pdf":
        return None
    try:
        text = dqs_bestellung.text_aus_pdf(data)
    except Exception:
        return None
    if not ist_jat(text):
        return None
    d = auswerten(data)
    return kandidaten(d, datei), d


def speichern(audit_id: str, datei: str, data: bytes, d: dict) -> dict:
    return dqs_bestellung.speichern(audit_id, datei, data, d, kind=KIND, schluessel="calc_nr", titel="DQS-JAT")


def liste(audit_id: str) -> list[dict]:
    return dqs_bestellung.liste(audit_id, KIND)


# ------------------------------------------------------------------ Abgleich mit der Bestellung

def _zyklus_aus_auditart(text: str) -> str:
    t = (text or "").lower()
    if re.search(r"erst|zertifizierungsaudit", t) and "re-" not in t and "rezert" not in t:
        return "E"
    m = re.search(r"(\d)\.\s*überwach", t)
    if m:
        return f"F{m.group(1)}"
    if "überwach" in t:
        return "F1"
    if re.search(r"re-?zert|wiederhol", t):
        return "W"
    return ""


def abgleich(audit_id: str, sd: dict) -> dict:
    """Auditzeit laut JAT (Personentage des betroffenen Zyklus) gegen die Personentage der Bestellung."""
    jats = liste(audit_id)
    best = dqs_bestellung.liste(audit_id)
    out = {"jat": bool(jats), "bestellung": bool(best), "zeilen": [], "status": "unvollstaendig", "hinweise": []}
    if not jats or not best:
        out["hinweise"].append("Für den Abgleich werden JAT und Bestellung gebraucht."
                               + ("" if jats else " Die JAT fehlt.") + ("" if best else " Die Bestellung fehlt."))
        return out
    j, b = jats[-1], best[-1]
    pos = b.get("positionen") or []
    art = next((p.get("auftragsart") for p in pos if p.get("auftragsart")), "") or sd.get("Auditart1") or ""
    zyk = _zyklus_aus_auditart(art)
    jahr = ""
    audit_pos = [p for p in pos if p.get("phase") == "audit" and p.get("von")]
    if audit_pos:
        jahr = audit_pos[0]["von"][:4]
    eintraege = [z for z in j.get("zyklus") or [] if (not zyk or z["zyklus"] == zyk)]
    if not zyk and jahr:
        eintraege = [z for z in j.get("zyklus") or [] if z["jahr"] == jahr]
    out["zyklus"] = zyk
    out["zyklus_name"] = ZYKLUS_NAME.get(zyk, zyk)
    out["auftragsart"] = art
    jat_s1 = sum(z["pt"] or 0 for z in eintraege if z["stufe1"])
    jat_audit = sum(z["pt"] or 0 for z in eintraege if not z["stufe1"])
    b_s1 = sum(p.get("menge") or 0 for p in pos if p.get("phase") == "stufe1" and (p.get("einheit") or "PT") == "PT")
    b_audit = sum(p.get("menge") or 0 for p in pos if p.get("phase") == "audit" and (p.get("einheit") or "PT") == "PT")
    b_bericht = sum(p.get("menge") or 0 for p in pos if p.get("phase") == "bericht" and (p.get("einheit") or "PT") == "PT")
    off = [z["offsite_prozent"] for z in eintraege if z.get("offsite_prozent") is not None]

    def zeile(name, jat, bst):
        ok = abs((jat or 0) - (bst or 0)) < 0.01
        return {"name": name, "jat": jat, "bestellung": bst, "differenz": round((bst or 0) - (jat or 0), 2), "ok": ok}

    if jat_s1 or b_s1:
        out["zeilen"].append(zeile("Stufe 1 / Systemanalyse", jat_s1, b_s1))
    out["zeilen"].append(zeile("Audit", jat_audit, b_audit))
    out["zeilen"].append(zeile("Gesamtauditzeit", jat_s1 + jat_audit, b_s1 + b_audit))
    out["bericht_pt"] = b_bericht
    out["offsite_prozent"] = off
    out["status"] = "ok" if all(z["ok"] for z in out["zeilen"]) else "abweichung"
    if not eintraege:
        out["status"] = "unvollstaendig"
        out["hinweise"].append(f"In der JAT steht keine Auditzeit für {out['zyklus_name'] or 'diesen Zyklus'}.")
    if b_bericht:
        out["hinweise"].append(f"Die Bestellung enthält zusätzlich {str(b_bericht).replace('.', ',').rstrip('0').rstrip(',')} PT "
                               "für den Bericht – sie zählen nicht zur Auditzeit.")
    if off and any(off):
        out["hinweise"].append("Laut JAT ist ein Off-site-Anteil vorgesehen: " + ", ".join(f"{abs(o):g} %" for o in off if o)
                               + (f" ({j.get('kommentar_anpassung')})" if j.get("kommentar_anpassung") else "") + ".")
    return out
