"""TNC-Kalkulation (ACE-Tool „A50F_011“, .xlsm) lesen – Ben, 17.12.2026.

Zu jedem TNC-Audit gibt es diese Kalkulation. Gelesen werden nur die Teile, die für die Durchführung des Audits
relevant sind (Ben: „es ist nicht alles relevant“):
Ben hat den Umfang am 17.12.2026 festgelegt; alles wird mit den Stammdaten abgeglichen, Abweichungen werden angezeigt:
- Main data: Kunde, Anschrift, Ansprechpartner, EAC, Zertifikate je Standard (Zertifikatsnummer, gültig bis, ZE)
- Site Core Process List: Standorte mit Kernprozess, Anschrift, Personen, Risiko
- Aggregation + „Year n“: Auditart und Zeiten je Standard und Jahr (vor Ort / off-site = Vor- und Nachbereitung),
  je Standort Zeit, Mindestteam, Übernachtungen
- Audittype Selection: Auditprogramm (Auditart je Jahr)
- Kalkulation (BNetzA): Betriebsstätten mit Anzahl und Stichprobe
Nicht gelesen: Bemerkungen/Hinweise, Auditteam, Komplexitätsfaktoren, Geltungsbereich (von Ben nicht gewählt), Preise, Angebot, Verfahrenspauschale, Parameter- und Rechentabellen, Release Notes.

Makros werden nie ausgeführt, externe Verknüpfungen nicht geladen (openpyxl, nur gespeicherte Ergebnisse).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import re
import zipfile
from pathlib import Path

from . import audits, config, db, planung

KIND = "tnckalkulation"
BLAETTER = ("Main data", "Aggregation", "Site Core Process List")

AUDITART = {"CA": "Zertifizierungsaudit", "SA1": "1. Überwachungsaudit", "SA2": "2. Überwachungsaudit",
            "SA3": "3. Überwachungsaudit", "RCA": "Re-Zertifizierungsaudit", "TA": "Transfer Audit"}
AUDITART_KURZ = {"CA": "Erstzertifizierung", "SA1": "1. Überwachung", "SA2": "2. Überwachung", "RCA": "Rezertifizierung"}
LAENDER = {"germany": "Deutschland", "austria": "Österreich", "switzerland": "Schweiz", "netherlands": "Niederlande",
           "france": "Frankreich", "spain": "Spanien", "united kingdom": "Vereinigtes Königreich", "poland": "Polen",
           "italy": "Italien", "denmark": "Dänemark", "belgium": "Belgien", "luxembourg": "Luxemburg"}
LAND_ISO = {"DE": "Deutschland", "AT": "Österreich", "CH": "Schweiz", "NL": "Niederlande", "FR": "Frankreich", "ES": "Spanien",
            "GB": "Vereinigtes Königreich", "UK": "Vereinigtes Königreich", "PL": "Polen", "IT": "Italien", "DK": "Dänemark",
            "BE": "Belgien", "LU": "Luxemburg", "US": "USA"}


def ist_kalkulation(roh: bytes) -> bool:
    """Am Inhalt erkannt: Arbeitsmappe mit den Blättern „Main data“, „Aggregation“ und „Site Core Process List“."""
    try:
        with zipfile.ZipFile(io.BytesIO(roh)) as z:
            wb = z.read("xl/workbook.xml").decode("utf-8", "ignore")
    except Exception:
        return False
    return all(f'name="{b}"' in wb for b in BLAETTER)


# ------------------------------------------------------------------ Lesen

def _blatt(wb, name: str, max_row: int, max_col: int) -> dict:
    if name not in wb.sheetnames:
        return {}
    ws = wb[name]
    out = {}
    for r, zeile in enumerate(ws.iter_rows(min_row=1, max_row=max_row, max_col=max_col, values_only=True), 1):
        for c, v in enumerate(zeile, 1):
            if v not in (None, ""):
                out[(r, c)] = v
    return out


def _col(s: str) -> int:
    n = 0
    for ch in s:
        n = n * 26 + ord(ch) - 64
    return n


def _g(b: dict, ref: str):
    m = re.match(r"([A-Z]+)(\d+)$", ref)
    return b.get((int(m.group(2)), _col(m.group(1))))


def _t(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (dt.datetime, dt.date)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = re.sub(r"[ \t]+", " ", str(v)).strip()
    return "" if s in ("<VALUE>", "TBD", "tbd", "DD/MM/YYYY", "0") or re.match(r"^<.*>$", s) else s


def _z(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _ja(v) -> bool | None:
    s = str(v or "").strip().lower()
    return True if s in ("yes", "ja", "x", "true") else False if s in ("no", "nein", "false") else None


def lesen(roh: bytes) -> dict:
    import warnings
    import openpyxl
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(io.BytesIO(roh), data_only=True, read_only=True, keep_links=False)
    try:
        md = _blatt(wb, "Main data", 120, 12)
        sc = _blatt(wb, "Site Core Process List", 520, 30)
        ag = _blatt(wb, "Aggregation", 60, 30)
        at = _blatt(wb, "Audittype Selection", 15, 8)
        ka = _blatt(wb, "Kalkulation", 70, 8)
        jahre_bl = {n: _blatt(wb, f"Year {n}", 520, 50) for n in (1, 2, 3, 4) if f"Year {n}" in wb.sheetnames}
    finally:
        wb.close()
    # Ben (17.12.2026) hat den Umfang festgelegt: Kundendaten (EAC, Mitarbeiter, Zertifikatsnummern, ZE), Standorte,
    # Auditzeiten, Auditprogramm, Zeiten je Standort (vor Ort = Auditzeit, off-site = V/N) und BNetzA-Betriebsstätten.
    # Bemerkungen, Hinweise, Auditteam und Komplexitätsfaktoren werden nicht übernommen.
    d = {"kunde": _kunde(md), "zertifikate": _zertifikate(md), "standorte": _standorte(sc),
         "jahre": _aggregation(ag), "programm": _programm(at), "bnetza": _bnetza(ka), "revision": _t(_g(md, "E14"))}
    for j in d["jahre"]:
        bl = jahre_bl.get(j["index"])
        if bl:
            j["standorte"] = _jahr_standorte(bl)
    return d


def _kunde(b: dict) -> dict:
    eac = []
    for r in (26, 27, 28):
        nr = _t(_g(b, f"B{r}"))
        if nr:
            eac.append({"nr": nr, "text": _t(_g(b, f"C{r}")), "risiko": _t(_g(b, f"E{r}"))})
    land = _t(_g(b, "B17"))
    return {"organisation": _t(_g(b, "B15")), "strasse": _t(_g(b, "B16")), "plz": _t(_g(b, "E16")), "ort": _t(_g(b, "E17")),
            "land": LAENDER.get(land.lower(), land), "land_code": _t(_g(b, "E18")), "kontakt": _t(_g(b, "B18")),
            "telefon": _t(_g(b, "B19")), "email": _t(_g(b, "E19")), "mobil": _t(_g(b, "B20")), "web": _t(_g(b, "E20")),
            "audittyp": _t(_g(b, "E22")), "kombiniert": _ja(_g(b, "E23")), "eac": eac, "schicht": _ja(_g(b, "B29")),
            "schicht_hinweis": _t(_g(b, "C29")), "zyklus": _t(_g(b, "C31")), "akquise": _t(_g(b, "C32")),
            "umfang": _t(_g(b, "B34")), "teilorganisation": _t(_g(b, "E34")), "geltungsbereich": _t(_g(b, "A37")),
            "geltungsbereich_9001": _t(_g(b, "E37"))}


def _standard(name: str) -> str:
    """„ISO 27001 (ISMS)“ → „ISO 27001“, „BNetzA 1b“ → „ITSiKat 1b“; SzA und Platzhalter → ''."""
    from . import quellen_tuevnord as tn
    s = tn.norm_standard(name)
    return s[0] if s else ""


def _zertifikate(b: dict) -> list[dict]:
    out = []
    for r in range(53, 61):
        name = _t(_g(b, f"A{r}"))
        if not name or str(_g(b, f"B{r}") or "").strip().lower() != "x":
            continue
        tp = re.sub(r"\s+", "", _t(_g(b, f"C{r}")))
        out.append({"name": name, "standard": _standard(name), "tp": tp if re.match(r"^\d{8,}$", tp) else "",
                    "gueltig": _t(_g(b, f"E{r}"))[:10] if isinstance(_g(b, f"E{r}"), (dt.date, dt.datetime)) else "",
                    "stelle": _t(_g(b, f"F{r}")), "service": _t(_g(b, f"G{r}")),
                    "ze": _t(_g(b, f"H{r}")) if re.match(r"^300\d{5,}$", _t(_g(b, f"H{r}"))) else ""})
    return out


def _standorte(b: dict) -> list[dict]:
    # Kopfzeile suchen („Site name*“), danach je Zeile ein Standort, bis die Namensspalte leer ist
    kopf = next((r for (r, c), v in b.items() if c == 1 and str(v).startswith("Site name")), 6)
    out = []
    # Ben (17.12.2026): alle Standorte der Liste – Leerzeilen dazwischen beenden die Liste nicht
    ende = max((r for (r, c) in b if c == 1), default=kopf)
    for r in range(kopf + 1, ende + 1):
        name = _t(b.get((r, 1)))
        if not name or not (b.get((r, 2)) is not None or _t(b.get((r, 5))) or _t(b.get((r, 4)))):
            continue   # nur Zeilen mit Standortnummer, Ort oder PLZ (keine Anmerkungen unter der Liste)
        out.append({"nr": _t(b.get((r, 2))) or ("0" if b.get((r, 2)) == 0 else ""), "name": name,
                    "kernprozess": _t(b.get((r, 3))), "plz": _t(b.get((r, 4))), "ort": _t(b.get((r, 5))),
                    "strasse": _t(b.get((r, 6))), "land": LAND_ISO.get(_t(b.get((r, 7))), _t(b.get((r, 7)))),
                    "personen": int(_z(b.get((r, 8)))), "risiko": _t(b.get((r, 13))), "nicht_anwendbar": _t(b.get((r, 14))),
                    "unbemannt": _t(b.get((r, 28))) not in ("", "-")})
    return out


def _aggregation(b: dict) -> list[dict]:
    out = []
    starts = sorted(r for (r, c), v in b.items() if c == 1 and isinstance(v, (int, float)) and 2000 < v < 2100)
    for r0 in starts:
        j = {"jahr": int(_g(b, f"A{r0}")), "index": int(_z(b.get((r0, 3)))), "standards": [], "gesamt": {}, "einsatz": {}}
        for r in range(r0 + 4, r0 + 13):
            name = _t(b.get((r, 1)))
            if not name:
                continue
            werte = {"stufe1_vor_ort_h": _z(b.get((r, 18))), "stufe1_off_h": _z(b.get((r, 19))),
                     "vor_ort_tage": _z(b.get((r, 20))), "off_tage": _z(b.get((r, 21))),
                     "vor_ort_h": _z(b.get((r, 22))), "off_h": _z(b.get((r, 23))), "standorte": int(_z(b.get((r, 24))))}
            if name == "Total":
                j["gesamt"] = werte
            elif name in ("ISMS",):
                continue
            elif str(b.get((r, 2))) == "True":
                art = _t(b.get((r, 3)))
                j["standards"].append({"name": name, "standard": _standard(name), "art": art, "auditart": AUDITART.get(art, art), **werte})
        for r in range(r0 + 2, r0 + 9):
            k = _t(b.get((r, 27)))
            if k.startswith("#"):
                j["einsatz"][k] = int(_z(b.get((r, 29))))
        out.append(j)
    return out


def _jahr_standorte(b: dict) -> list[dict]:
    kopf = 22
    spalten = {}
    for c in range(39, 45):   # AM.. AR: weitere Standards (Kopf in Zeile 12, z. B. „BNetzA 1b“, „SzA“)
        n = _t(b.get((12, c)))
        if n and c % 2 == 1:
            spalten[n] = c
    out = []
    ende = max((r for (r, c) in b if c == 12), default=kopf)
    for r in range(kopf + 1, ende + 1):
        name = _t(b.get((r, 12)))
        if not name or not any(isinstance(b.get((r, c)), (int, float)) for c in (10, 11, 18, 45, 46)):
            continue
        je = {"ISO 27001 (ISMS)": (_z(b.get((r, 24))), _z(b.get((r, 26))))}
        for n, c in spalten.items():
            je[n] = (_z(b.get((r, c))), _z(b.get((r, c + 1))))
        vor, off = _z(b.get((r, 45))), _z(b.get((r, 46)))
        out.append({"nr": _t(b.get((r, 11))) or "0", "name": name, "ort": _t(b.get((r, 13))), "kernprozess": _t(b.get((r, 14))),
                    "risiko": _t(b.get((r, 15))), "personen": int(_z(b.get((r, 18)))),
                    "vor_ort_tage": vor, "off_tage": off,
                    "je_standard": {k: {"vor_ort_tage": v[0], "off_tage": v[1]} for k, v in je.items() if v[0] or v[1]},
                    "min_team": int(_z(b.get((r, 49)))), "naechte": int(_z(b.get((r, 50))))})
    return out


def _programm(b: dict) -> list[dict]:
    jahre = [_g(b, f"{c}3") for c in "DEFG"]
    out = []
    for r in range(5, 12):
        name = _t(_g(b, f"B{r}"))
        if not name or str(_g(b, f"C{r}") or "").lower() != "yes":
            continue
        out.append({"name": name, "jahre": [{"jahr": int(_z(jahre[i])), "art": _t(_g(b, f"{c}{r}")),
                                              "auditart": AUDITART.get(_t(_g(b, f"{c}{r}")), _t(_g(b, f"{c}{r}")))}
                                             for i, c in enumerate("DEFG") if jahre[i]]})
    return out


def _bnetza(b: dict) -> list[dict]:
    kopf = next((r for (r, c), v in b.items() if c == 2 and str(v).strip() == "Typ"), None)
    if not kopf:
        return []
    out = []
    for r in range(kopf + 1, kopf + 15):
        typ, anzahl, name = _t(b.get((r, 2))), _t(b.get((r, 3))), _t(b.get((r, 5)))
        if typ == "Summe":
            break
        if not (anzahl or name):
            continue
        out.append({"typ": typ, "anzahl": anzahl, "stichprobe": _t(b.get((r, 4))), "name": name,
                    "kritikalitaet": _t(b.get((r, 6))), "adresse": _t(b.get((r, 7)))})
    return out


# ------------------------------------------------------------------ Jahr des Audits, Stammdaten-Kandidaten

def jahr_waehlen(daten: dict, sd: dict) -> dict | None:
    """Das Jahr des Audits: aus Audit von, sonst „Audit spätestens am“ bzw. Audit bis, sonst das laufende Jahr, sonst
    das Auditprogramm-Jahr, das zur Auditart passt, sonst das erste Jahr der Kalkulation."""
    jahre = daten.get("jahre") or []
    if not jahre:
        return None
    for k in ("Von", "Vorgabe_RelevDat", "Bis"):
        m = re.match(r"(\d{4})", str(sd.get(k) or ""))
        if m:
            j = next((x for x in jahre if x["jahr"] == int(m.group(1))), None)
            if j:
                return j
    # Ben (17.12.2026): „die Auditzeiten für 2026“ – ohne Termin gilt das laufende Jahr; die Auditart der Stammdaten
    # entscheidet erst danach, sonst würde eine abweichende Auditart still ein anderes Jahr wählen.
    j = next((x for x in jahre if x["jahr"] == dt.date.today().year), None)
    art = str(sd.get("Auditart1") or "")
    return j or next((x for x in jahre if x["standards"] and x["standards"][0]["auditart"] == art), None) or jahre[0]


def _h(x: float) -> str:
    return (f"{x:.2f}".rstrip("0").rstrip(".")).replace(".", ",")


def kandidaten(daten: dict, sd: dict, datei: str) -> list[dict]:
    """Kandidaten für die Stammdaten (wie aus anderen Quelldokumenten): leere Felder werden gefüllt, Abweichungen
    werden Konflikte. Standards laufen über die Zuordnung auf Standard 1–4 („@standard“)."""
    out = []

    def add(feld, wert, wo):
        if wert not in (None, ""):
            out.append({"feld": feld, "wert": wert, "datei": datei, "fundstelle": wo})
    k = daten["kunde"]
    add("Organisation", k["organisation"], "Main data, B15")
    add("Strasse", k["strasse"], "Main data, B16")
    add("PLZ", k["plz"], "Main data, E16")
    add("Ort", k["ort"], "Main data, E17")
    add("Land", k["land"], "Main data, B17")
    add("Auditbeauftragter", k["kontakt"], "Main data, B18")
    add("Telefon", k["telefon"], "Main data, B19")
    add("EMail", k["email"], "Main data, E19")
    if k["eac"]:
        add("Vorgabe_EAC", ", ".join(e["nr"] for e in k["eac"]), "Main data, B26")
    pers = sum(s["personen"] for s in daten["standorte"])
    if pers:
        add("Mitarbeiter", str(pers), "Site Core Process List, Summe Personen")
    ze = sorted({z["ze"] for z in daten["zertifikate"] if z["ze"]})
    if len(ze) == 1:
        add("ZE", ze[0], "Main data, „ZE (for DE/nonCrL)“")
    j = jahr_waehlen(daten, sd)
    if j and j["gesamt"]:
        add("Beauftragt_Auditzeit", _h(j["gesamt"]["vor_ort_h"]), f"Aggregation {j['jahr']}, Summe vor Ort (h)")
        add("Beauftragt_VN", _h(j["gesamt"]["off_h"]), f"Aggregation {j['jahr']}, Summe off-site (h)")
    recs = {}
    for z in daten["zertifikate"]:
        if not z["standard"]:
            continue
        r = recs.setdefault(z["standard"], {"std": z["standard"], "datei": datei, "quelle": f"Main data „{z['name']}“"})
        if z["tp"]:
            r["tp"] = z["tp"]
        if z["gueltig"]:
            r["gueltig"] = z["gueltig"]
        m = re.search(r":(\d{4})", z["service"])
        if m:
            r["ausgabe"] = m.group(1)
    if j:
        for s in j["standards"]:
            if not s["standard"]:
                continue
            r = recs.setdefault(s["standard"], {"std": s["standard"], "datei": datei, "quelle": f"Aggregation {j['jahr']}"})
            r["auditart"] = s["auditart"]
            r["h_audit"] = _h(s["vor_ort_h"])
            r["h_vn"] = _h(s["off_h"])
    for r in recs.values():
        out.append({"feld": "@standard", "wert": r, "datei": datei, "fundstelle": r["quelle"]})
    return out


def standort_vorschlag(daten: dict, sd: dict) -> dict:
    """Vorschlag für die Standortliste (gleiches Format wie der Screenshot der Kalkulation): je Standort Anschrift,
    Personen und die Zeit vor Ort des Auditjahres in Stunden (Tage × 8), je Standard in dauer1–4."""
    j = jahr_waehlen(daten, sd)
    zeiten = {s["nr"]: s for s in (j or {}).get("standorte") or []}
    # Schreibweise der Stammdaten egal („ISO/IEC 27001“, „ISO 27001:2022“, „IT-SiKat 1b“ …)
    stds = [(_standard(str(sd.get(f"Standard{i}") or "")) or str(sd.get(f"Standard{i}") or "")) if sd.get(f"Standard{i}") else ""
            for i in range(1, 5)]
    out = []
    for s in daten["standorte"]:
        d = {"name": s["name"], "strasse": s["strasse"], "plz": s["plz"], "ort": s["ort"], "land": s["land"],
             "personen": str(s["personen"]) if s["personen"] else "", "dauer": "", "zentrale": s["nr"] == "0"}
        z = zeiten.get(s["nr"])
        if z:
            d["dauer"] = _h(z["vor_ort_tage"] * 8) if z["vor_ort_tage"] else ""
            for name, w in z["je_standard"].items():
                st = _standard(name)
                if st and st in stds and w["vor_ort_tage"]:
                    k = f"dauer{stds.index(st) + 1}"
                    d[k] = _h((_zahl(d.get(k)) or 0) + w["vor_ort_tage"] * 8)
        out.append(d)
    return {"abgebrochen": False, "standorte": out, "quelle": "Kalkulation",
            "einheit": f"Stunden vor Ort {j['jahr']} (Tage × 8)" if j else "Stunden"}


def _zahl(v) -> float | None:
    try:
        return float(str(v).replace(",", ".")) if str(v or "").strip() != "" else None
    except ValueError:
        return None


def _zuordnen(daten: dict, liste: list[dict], haupt_als_standort: bool = False) -> list[int | None]:
    """Je Standort der Kalkulation der Index in der Standortliste: Hauptstandort (Nr. 0) = Sitz (Eintrag 0), sonst gleiche
    Anschrift, sonst gleiche Firmierung am gleichen Ort. Mit haupt_als_standort wird der Hauptstandort wie ein
    zusätzlicher Standort zugeordnet (Ben: „als Standort anlegen“)."""
    from . import standorte as so
    vergeben, out = set(), []
    if liste and liste[0].get("zentrale"):
        vergeben.add(0)   # der Sitz ist nur für den Hauptstandort da (und bei „als Standort anlegen“ für keinen)
    for s in daten["standorte"]:
        treffer = 0 if s["nr"] == "0" and 0 in vergeben and not haupt_als_standort else None
        for pruef in (lambda x: so._n(x.get("strasse")) and so._n(x.get("strasse")) == so._n(s["strasse"])
                      and so._n(x.get("plz") or x.get("ort")) == so._n(s["plz"] or s["ort"]),
                      lambda x: so._n(x.get("name")) == so._n(s["name"]) and so._n(x.get("ort")) == so._n(s["ort"]),
                      # Ben (17.12.2026): in der Liste steht der vollständige Name („Baltic Eagle GmbH & Co. KG“)
                      lambda x: so._n(s["name"]) and so._n(x.get("name")).startswith(so._n(s["name"]))
                      and so._n(x.get("ort")) == so._n(s["ort"])):
            if treffer is not None:
                break
            treffer = next((i for i, x in enumerate(liste) if i not in vergeben and pruef(x)), None)
        if treffer is not None:
            vergeben.add(treffer)
        out.append(treffer)
    return out


RECHTSFORM = re.compile(r"\b(GmbH|AG|SE|KG|KGaA|OHG|GbR|UG|e\.\s?V\.?|eG|mbH|Ltd\.?|Limited|PLC|LLC|Inc\.?|Corp\.?|S\.?\s?A\.?|"
                        r"S\.?\s?L\.?(?:U\.?)?|S\.?\s?p\.?\s?A\.?|S\.?\s?r\.?\s?l\.?|B\.?\s?V\.?|N\.?\s?V\.?|A/S|ApS|AB|Oy|AS|SAS|SARL|"
                        r"Sp\.\s?z\s?o\.?\s?o\.?|s\.\s?r\.\s?o\.|Stiftung|Anstalt|KöR|AöR)\b", re.I)


def hat_rechtsform(name: str) -> bool:
    return bool(RECHTSFORM.search(str(name or "")))


def name_pruefen(kalk_name: str, sd: dict, liste_name: str = "") -> dict:
    """Ben (17.12.2026): In der Kalkulation steht oft nur ein Kurzname („Baltic Eagle“); maßgeblich ist der vollständige
    Unternehmensname („Baltic Eagle GmbH & Co. KG“). Vorschlag: Name aus der Standortliste, sonst ein bekannter
    vollständiger Name (Organisation, Standortliste), der mit dem Kurznamen beginnt; sonst Hinweis."""
    from . import standorte as so
    if liste_name and so._n(liste_name).startswith(so._n(kalk_name)):
        name = liste_name
    else:
        bekannt = [str(sd.get("Organisation") or "")] + [str(x.get("name") or "") for x in so.liste(sd)]
        name = next((b for b in bekannt if b and hat_rechtsform(b) and so._n(b).startswith(so._n(kalk_name))
                     and so._n(b) != so._n(kalk_name)), kalk_name)
    hinweis = "" if hat_rechtsform(name) else \
        "Unternehmensname ohne Rechtsform – bitte den vollständigen Namen eintragen (z. B. „… GmbH & Co. KG“)."
    return {"name": name, "kalkulation": kalk_name, "geaendert": name != kalk_name, "hinweis": hinweis}


def hauptstandort(daten: dict, sd: dict) -> dict | None:
    """Ben (17.12.2026): Der Hauptstandort der Kalkulation (Nr. 0) wird mit der Unternehmensanschrift der Stammdaten
    abgeglichen. Bei Abweichung: Unternehmensanschrift anpassen oder als zusätzlichen Standort anlegen."""
    from . import standorte as so
    h = next((s for s in daten["standorte"] if s["nr"] == "0"), None)
    if not h:
        return None
    felder = [("strasse", "Strasse", "Straße"), ("plz", "PLZ", "PLZ"), ("ort", "Ort", "Ort"), ("land", "Land", "Land")]
    abw = [{"feld": f, "label": label, "kalkulation": h[k], "stammdaten": str(sd.get(f) or "")}
           for k, f, label in felder if h[k] and str(sd.get(f) or "").strip() and so._n(h[k]) != so._n(sd.get(f))
           and so._n(sd.get(f)) not in ("geltungsbereich", "land", "strasse", "ort", "plz")]
    liste = so.liste(sd)
    als_standort = bool(abw) and any(so._n(x.get("strasse")) == so._n(h["strasse"]) and so._n(x.get("plz") or x.get("ort")) == so._n(h["plz"] or h["ort"])
                                     for x in liste[1:])
    return {"name": h["name"], "als_standort": als_standort, "anschrift": ", ".join(filter(None, [h["strasse"], " ".join(filter(None, [h["plz"], h["ort"]])), h["land"]])),
            "unternehmen": ", ".join(filter(None, [str(sd.get("Organisation") or ""), str(sd.get("Strasse") or ""),
                                                   " ".join(filter(None, [str(sd.get("PLZ") or ""), str(sd.get("Ort") or "")])), str(sd.get("Land") or "")])),
            "konflikt": bool(abw) and not als_standort, "abweichungen": abw}


def standorte_abgleich(daten: dict, sd: dict) -> list[dict]:
    """Je Standort der Kalkulation: Gegenstück in der Standortliste der Stammdaten und die abweichenden Angaben
    (Anschrift, Personen, Stunden vor Ort gesamt und je Standard), dazu die geplanten Zeiten aller Jahre der Kalkulation
    und der Vorschlag für das Auditjahr. Off-site (V/N) je Standort hat die Standortliste nicht; es wird nur angezeigt."""
    from . import standorte as so
    liste = so.liste(sd)
    vorschlag = standort_vorschlag(daten, sd)["standorte"]
    j = jahr_waehlen(daten, sd)
    stds = [str(sd.get(f"Standard{i}") or "") for i in range(1, 5)]
    stds_n = [(_standard(x) or x) if x else "" for x in stds]
    out = []
    hs = hauptstandort(daten, sd)
    for s, v, treffer in zip(daten["standorte"], vorschlag, _zuordnen(daten, liste, bool(hs and hs["als_standort"]))):
        jahre = []
        for jj in daten.get("jahre") or []:
            z = next((x for x in jj.get("standorte") or [] if x["nr"] == s["nr"]), {})
            jahre.append({"jahr": jj["jahr"], "vor_ort_h": round((z.get("vor_ort_tage") or 0) * 8, 2),
                          "off_h": round((z.get("off_tage") or 0) * 8, 2),
                          "je_standard": [{"name": n, "standard": _standard(n), "vor_ort_h": round(w["vor_ort_tage"] * 8, 2),
                                           "off_h": round(w["off_tage"] * 8, 2),
                                           "feld": f"dauer{stds_n.index(_standard(n)) + 1}" if _standard(n) and _standard(n) in stds_n else ""}
                                          for n, w in (z.get("je_standard") or {}).items()]})
        dies = next((x for x in jahre if j and x["jahr"] == j["jahr"]), {"vor_ort_h": 0, "off_h": 0, "je_standard": []})
        e = {"nr": s["nr"], "name": s["name"], "hauptstandort": s["nr"] == "0",
             "anschrift": ", ".join(filter(None, [s["strasse"], " ".join(filter(None, [s["plz"], s["ort"]])), s["land"]])),
             "personen": s["personen"], "vor_ort_h": dies["vor_ort_h"], "off_h": dies["off_h"], "je_standard": dies["je_standard"],
             "jahre": jahre, "vorschlag": {k: v.get(k, "") for k in ("personen", "dauer", "dauer1", "dauer2", "dauer3", "dauer4")},
             "auditiert": False, "status": "neu", "abweichungen": [], "stammdaten": ""}
        e["name_pruefung"] = name_pruefen(s["name"], sd, liste[treffer].get("name", "") if treffer is not None else "")
        if treffer is not None:
            x = liste[treffer]
            e["stammdaten"] = so.anzeige(x)
            e["auditiert"] = bool(x.get("auditiert"))
            felder = [("strasse", "Straße"), ("plz", "PLZ"), ("ort", "Ort"), ("land", "Land"), ("personen", "Personen"),
                      ("dauer", "Stunden vor Ort")] + [(f"dauer{i + 1}", f"Stunden {st}") for i, st in enumerate(stds) if st]
            for k, label in felder:
                neu, alt = str(v.get(k) or ""), str(x.get(k) or "")
                if not neu or (x.get("zentrale") and k in ("strasse", "plz", "ort", "land")):
                    continue   # Anschrift des Sitzes: eigener Abgleich (hauptstandort)
                if k.startswith("dauer") and not alt and not x.get("auditiert"):
                    continue   # dieses Jahr nicht auditiert: keine Stunden ist kein Konflikt
                if k == "personen" or k.startswith("dauer"):
                    a, b = _zahl(neu), _zahl(alt)
                    gleich = a is not None and b is not None and abs(a - b) <= 0.01
                else:
                    gleich = so._n(neu) == so._n(alt)
                if not gleich:
                    e["abweichungen"].append({"feld": k, "label": label, "kalkulation": neu, "stammdaten": alt})
            e["status"] = "abweichend" if e["abweichungen"] else "identisch"
        out.append(e)
    return out


def kalk_jahre(daten: dict, nr: str) -> list[dict]:
    """Auditzeit (onsite) und V/N (offsite) eines Standorts je Jahr der Kalkulation, in Stunden."""
    out = []
    for jj in daten.get("jahre") or []:
        z = next((x for x in jj.get("standorte") or [] if x["nr"] == nr), {})
        out.append({"jahr": jj["jahr"], "audit_h": round((z.get("vor_ort_tage") or 0) * 8, 2),
                    "vn_h": round((z.get("off_tage") or 0) * 8, 2)})
    return out


def zeiten_nachziehen(audit_id: str) -> int:
    """Einmalig (Ben, 17.12.2026, 13:31): Standorte, die schon aus der Kalkulation übernommen wurden, bekommen die
    Zeiten aller Jahre (kalk_jahre) und – nur wenn bei ihnen noch keine Stunde steht – die Stunden des Auditjahres."""
    from . import standorte as so
    k = gespeichert(audit_id)
    a = audits.get_audit(audit_id) if k else None
    if not k or not a:
        return 0
    sd, daten = a["stammdaten"], k["daten"]
    liste = [dict(x) for x in so.liste(sd)]
    if not liste:
        return 0
    hs = hauptstandort(daten, sd)
    vorschlag = {s["nr"]: v for s, v in zip(daten["standorte"], standort_vorschlag(daten, sd)["standorte"])}
    n = 0
    for s, treffer in zip(daten["standorte"], _zuordnen(daten, liste, bool(hs and hs["als_standort"]))):
        if treffer is None:
            continue
        e = liste[treffer]
        e["kalk_jahre"] = kalk_jahre(daten, s["nr"])
        felder = ("dauer", "dauer1", "dauer2", "dauer3", "dauer4")
        if not any(str(e.get(f) or "").strip() for f in felder):
            for f in felder:
                e[f] = str(vorschlag.get(s["nr"], {}).get(f) or "").replace(".", ",")
        n += 1
    if n:
        audits.update_stammdaten(audit_id, {"Standorte": liste})
    return n


def standorte_uebernehmen(audit_id: str, zeilen: list[dict] | None, haupt: str = "", kundendaten: bool = False,
                          nur_neue: bool = False) -> dict:
    """Ben (17.12.2026): Standorte der Kalkulation in die Standortliste der Stammdaten übernehmen. Je Standort ein Haken
    „dieses Jahr auditiert“ (vorbelegt: nicht angehakt) und die – änderbaren – Stunden des Auditjahres; dazu die Zeiten
    aller Jahre der Kalkulation (Auditzeit und V/N, nur zur Ansicht, Attribut kalk_jahre). Standorte der Liste, die
    nicht in der Kalkulation stehen, bleiben unverändert.
    haupt: „anpassen“ = Unternehmensanschrift aus dem Hauptstandort übernehmen, „standort“ = Hauptstandort als
    zusätzlichen Standort anlegen, sonst gilt der Hauptstandort als Sitz (nur bei gleicher Anschrift sinnvoll)."""
    from . import standorte as so
    k = gespeichert(audit_id)
    if not k:
        raise audits.Fehler("Noch keine Kalkulation eingelesen.")
    ergebnis = {}
    if kundendaten:   # Ben (17.12.2026): ein Knopf übernimmt Kundendaten und Standorte
        ergebnis = stammdaten_uebernehmen(audit_id)
    a = audits.get_audit(audit_id)
    sd = dict(a["stammdaten"])
    daten = k["daten"]
    vorschlag = {s["nr"]: v for s, v in zip(daten["standorte"], standort_vorschlag(daten, sd)["standorte"])}
    if zeilen is None:   # ohne Auswahl (Import): alle Standorte, nicht angehakt
        zeilen = [{"nr": s["nr"], "auditiert": False} for s in daten["standorte"]]
    werte = {}
    hs = hauptstandort(daten, sd)
    if haupt == "anpassen" and hs:
        for x in hs["abweichungen"]:
            werte[x["feld"]] = x["kalkulation"]
        sd.update(werte)
    elif hs and hs["konflikt"] and haupt != "standort":
        # Ben (17.12.2026): ohne Wahl beim Hauptstandort nicht alles blockieren – die übrigen Standorte kommen in die
        # Liste, der Hauptstandort wartet auf die Entscheidung im Reiter Kalkulation
        zeilen = [z for z in zeilen if str(z.get("nr")) != "0"]
        ergebnis["haupt_offen"] = True
    liste = so.liste(sd)
    # leere Zeilen (ohne Firmierung, Anschrift und Zeiten) fallen bei der Übernahme weg
    liste = [x for i, x in enumerate(liste) if i == 0 or so._hat_adresse(x)
             or any(str(x.get(k) or "").strip() for k in ("personen", "dauer", "dauer1", "dauer2", "dauer3", "dauer4", "von", "bis"))]
    if haupt == "standort" and not liste:
        # Sitz zuerst anlegen (Anschrift der Stammdaten), sonst würde der gleichnamige Hauptstandort zum Sitz
        liste = [{"name": str(sd.get("Organisation") or ""), "strasse": str(sd.get("Strasse") or ""), "plz": str(sd.get("PLZ") or ""),
                  "ort": str(sd.get("Ort") or ""), "land": str(sd.get("Land") or ""), "zentrale": True}]
    zuordnung = _zuordnen(daten, liste, haupt_als_standort=(haupt == "standort"))
    nach_nr = {str(z.get("nr")): z for z in zeilen or []}
    neu_anz = akt = 0
    for s, treffer in zip(daten["standorte"], zuordnung):
        z = nach_nr.get(s["nr"])
        if z is None or (nur_neue and treffer is not None):
            continue
        z = {**{f: x for f, x in vorschlag.get(s["nr"], {}).items() if f.startswith("dauer") or f == "personen"}, **z}
        ein = bool(z.get("auditiert"))
        np = name_pruefen(s["name"], sd, liste[treffer].get("name", "") if treffer is not None else "")
        e = dict(liste[treffer]) if treffer is not None else {"name": np["name"], "strasse": s["strasse"], "plz": s["plz"],
                                                                "ort": s["ort"], "land": s["land"], "zentrale": False}
        # Ben (17.12.2026): im Reiter Kalkulation geprüfter/vervollständigter Unternehmensname
        if str(z.get("name") or "").strip() and not e.get("zentrale"):
            e["name"] = str(z["name"]).strip()
        for f in ("name", "strasse", "plz", "ort", "land"):
            if not str(e.get(f) or "").strip():
                e[f] = s[f]
        e["personen"] = str(z.get("personen") if z.get("personen") not in (None, "") else (s["personen"] or ""))
        # Ben (17.12.2026, 13:31): die geplanten Stunden des Auditjahres stehen bei jedem Standort in der Liste – der Haken
        # „dieses Jahr auditiert“ ist nur noch die Bestätigung, er leert keine Stunden mehr
        for f in ("dauer", "dauer1", "dauer2", "dauer3", "dauer4"):
            e[f] = str(z.get(f) or "").replace(".", ",")
        e["auditiert"] = ein
        e["kalk_jahre"] = kalk_jahre(daten, s["nr"])
        if treffer is not None:
            liste[treffer] = e
            akt += 1
        else:
            liste.append(e)
            neu_anz += 1
    werte["Standorte"] = liste
    if neu_anz or akt or len(werte) > 1:
        audits.update_stammdaten(audit_id, werte)
    return {"neu": neu_anz, "aktualisiert": akt, "anschrift_angepasst": [x for x in werte if x != "Standorte"],
            "uebernommen": ergebnis.get("uebernommen", []), "konflikte": ergebnis.get("konflikte", []),
            "haupt_offen": bool(ergebnis.get("haupt_offen"))}


# ------------------------------------------------------------------ Ablage

def _ordner(audit_id: str) -> Path:
    p = config.data_dir() / "eigene" / audit_id / "kalkulation"
    p.mkdir(parents=True, exist_ok=True)
    return p


def speichern(audit_id: str, name: str, roh: bytes) -> dict:
    audits.get_audit(audit_id)
    if not ist_kalkulation(roh):
        raise audits.Fehler("Das ist keine TNC-Kalkulation (erwartet: Blätter „Main data“, „Aggregation“, „Site Core Process List“).")
    daten = lesen(roh)
    sha = hashlib.sha256(roh).hexdigest()
    ziel = _ordner(audit_id) / f"{sha[:20]}{Path(name).suffix.lower() or '.xlsm'}"
    if not ziel.exists():
        with open(ziel, "xb") as f:
            f.write(roh)
    eintrag = {"datei": name, "sha": sha, "kopie": ziel.name, "gelesen_am": db.now(), "daten": daten}
    with db.tx() as con:
        alt = con.execute("SELECT id FROM items WHERE audit_id=? AND kind=?", (audit_id, KIND)).fetchone()
        if alt:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(eintrag), db.now(), alt["id"], audit_id))
        else:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, KIND, db.j(eintrag), 0, db.now(), db.now()))
        db.log(con, audit_id, "Kalkulation eingelesen", name)
    return ansicht(audit_id)


def gespeichert(audit_id: str) -> dict | None:
    x = planung._items(audit_id, KIND)
    return x[0] if x else None


def _num(v) -> float | None:
    t = str(v or "").strip().replace(" ", "")
    if not t:
        return None
    try:
        return float(t.replace(".", "").replace(",", ".")) if "," in t else float(t)
    except ValueError:
        return None


def geplante_zeiten(audit_id: str, sd: dict) -> dict:
    """Tatsächlich geplante Auditzeit aus dem Reiter Auditplanung (Auditorenstunden wie in der Gesamtübersicht:
    jede Session zählt je beteiligtem Auditor, „Team“/„alle“ = alle) und die verteilte V/N je Auditor."""
    from . import planung
    team = [planung.kuerzel(n) for n in planung.team(sd)]
    km = {k.lower(): k for k in team}
    km.update({n.lower(): planung.kuerzel(n) for n in planung.team(sd)})
    minuten = 0
    for t in planung.tage(audit_id):
        for z in t.get("zeilen") or []:
            d = planung.dauer(z) or 0
            toks = [x.strip() for x in re.split(r"[,;/+&]|\s+und\s+", str(z.get("auditor") or "")) if x.strip()]
            if not d or not toks or z.get("anrechenbar") is False:
                continue
            if any(re.fullmatch(r"(?i)team|alle", x) for x in toks):
                n = len(team)
            else:
                n = len({km[x.lower()] for x in toks if x.lower() in km})
            minuten += d * n
    vn = planung.planungsinfo(audit_id).get("vn") or {}
    vn_h = sum(_num(v) or 0 for v in vn.values())
    return {"audit_h": round(minuten / 60, 2), "vn_h": round(vn_h, 2)}


def gegenueberstellung(audit_id: str, daten: dict, sd: dict) -> dict:
    """Ben (17.12.2026): Beauftragung (Stammdaten) ↔ Kalkulation (Auditjahr) ↔ tatsächlich geplant (Auditplanung),
    je Standard Auditzeit und V/N. Positionen ohne Standardfeld (z. B. SzA / BSI-KritisV) als eigene Zeile."""
    j = jahr_waehlen(daten, sd) or {"standards": [], "gesamt": {}, "jahr": None}
    zeilen, k_rest_a, k_rest_v = [], 0.0, 0.0
    belegt = set()
    for ks in j.get("standards") or []:
        st = ks.get("standard") or ""
        i = next((i for i in range(1, 5) if st and (_standard(str(sd.get(f"Standard{i}") or "")) or str(sd.get(f"Standard{i}") or "")) == st), None)
        if i is None:
            if ks.get("vor_ort_h") or ks.get("off_h"):
                zeilen.append({"name": ks["name"], "feld": "", "b_audit": None, "b_vn": None,
                               "k_audit": ks.get("vor_ort_h") or 0, "k_vn": ks.get("off_h") or 0})
                k_rest_a += ks.get("vor_ort_h") or 0
                k_rest_v += ks.get("off_h") or 0
            continue
        belegt.add(i)
        zeilen.append({"name": str(sd.get(f"Standard{i}")), "feld": str(i), "b_audit": _num(sd.get(f"Beauftragt_Audit{i}")),
                       "b_vn": _num(sd.get(f"Beauftragt_VN{i}")), "k_audit": ks.get("vor_ort_h") or 0, "k_vn": ks.get("off_h") or 0})
    for i in range(1, 5):   # Standards der Stammdaten ohne Kalkulationszeile
        if i not in belegt and str(sd.get(f"Standard{i}") or "").strip() and (sd.get(f"Beauftragt_Audit{i}") or sd.get(f"Beauftragt_VN{i}")):
            zeilen.append({"name": str(sd.get(f"Standard{i}")), "feld": str(i), "b_audit": _num(sd.get(f"Beauftragt_Audit{i}")),
                           "b_vn": _num(sd.get(f"Beauftragt_VN{i}")), "k_audit": None, "k_vn": None})
    b_ges_a, b_ges_v = _num(sd.get("Beauftragt_Auditzeit")), _num(sd.get("Beauftragt_VN"))
    b_std_a = sum(z["b_audit"] or 0 for z in zeilen if z["feld"])
    b_std_v = sum(z["b_vn"] or 0 for z in zeilen if z["feld"])
    # Beauftragung ohne Standardfeld (Gesamtsumme minus Summe je Standard) auf die Zeilen ohne Feld legen
    rest = [z for z in zeilen if not z["feld"]]
    if rest and b_ges_a is not None and len(rest) == 1:
        rest[0]["b_audit"] = round(b_ges_a - b_std_a, 2)
        rest[0]["b_vn"] = round((b_ges_v or 0) - b_std_v, 2) if b_ges_v is not None else None
    for z in zeilen:
        z["ok"] = all(a is None or b is None or abs(a - b) < 0.01 for a, b in ((z["b_audit"], z["k_audit"]), (z["b_vn"], z["k_vn"])))
    g = j.get("gesamt") or {}
    plan = geplante_zeiten(audit_id, sd)
    hinweise = []
    if b_ges_a is not None and b_std_a > b_ges_a + 0.01:
        hinweise.append(f"Die Stunden je Standard der Beauftragung ({_h(b_std_a)} h) sind größer als die Gesamtauditzeit der Beauftragung ({_h(b_ges_a)} h).")
    return {"jahr": j.get("jahr"), "zeilen": zeilen, "hinweise": hinweise,
            "summe": {"b_audit": b_ges_a, "b_vn": b_ges_v, "k_audit": g.get("vor_ort_h"), "k_vn": g.get("off_h"),
                      "p_audit": plan["audit_h"], "p_vn": plan["vn_h"]}}


def ansicht(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    k = gespeichert(audit_id)
    if not k:
        return {"kalkulation": None}
    sd = a["stammdaten"]
    j = jahr_waehlen(k["daten"], sd)
    cands = audits.standards_zuordnen(audit_id, kandidaten(k["daten"], sd, k["datei"]))
    fmap = audits.fields()
    from . import wordsync
    vergleich = []
    for c in cands:
        f = fmap.get(c["feld"])
        if not f:
            continue
        cur = sd.get(c["feld"])
        leer = audits.is_empty(f, cur)
        gleich = not leer and wordsync.canonical(f, cur) == wordsync.canonical(f, c["wert"])
        vergleich.append({"feld": c["feld"], "label": f.get("label") or c["feld"], "gruppe": f.get("gruppe", ""), "typ": f.get("typ"),
                          "wert": c["wert"], "aktuell": cur if cur is not None else "", "fundstelle": c["fundstelle"],
                          "status": "neu" if leer else "identisch" if gleich else "abweichend"})
    return {"kalkulation": {kk: v for kk, v in k.items() if kk != "_id"}, "jahr": j["jahr"] if j else None, "vergleich": vergleich,
            "standorte_vorschlag": standort_vorschlag(k["daten"], sd), "standorte_abgleich": standorte_abgleich(k["daten"], sd),
            "hauptstandort": hauptstandort(k["daten"], sd), "gegenueberstellung": gegenueberstellung(audit_id, k["daten"], sd)}


def stammdaten_uebernehmen(audit_id: str) -> dict:
    k = gespeichert(audit_id)
    if not k:
        raise audits.Fehler("Noch keine Kalkulation eingelesen.")
    a = audits.get_audit(audit_id)
    cands = audits.standards_zuordnen(audit_id, kandidaten(k["daten"], a["stammdaten"], k["datei"]))
    r = audits.apply_candidates(audit_id, cands, [])
    return {"uebernommen": r.get("uebernommen", []), "konflikte": r.get("konflikte", [])}
