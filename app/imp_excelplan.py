"""Bens Excel-Auditpläne als bearbeitbare Auditplanung einlesen (Ben, 17.12.2026).

Erkannt werden die Strukturen über Überschriften, Datentypen und Blattbeziehungen – nicht über feste Spaltenbuchstaben:
- klassische Vorlagen („Auditplan_vorlage_2026(1).xlsx“, „Auditplan_xx_vorlage.xlsx“): Blätter Auditaufteilung,
  Auditplan (Tabelle „Tabelle10“, Kopf Zeile 1), Themen, Datenfelder
- optimierte Vorlage („Auditplan_vorlage_2026_optimiert.xlsx“): zusätzlich „Control-Mapping“; Auditplan-Tabelle
  „AuditplanSessions“ (Kopf Zeile 4), Control-Mapping-Tabelle „ControlMappings“ (Kopf Zeile 4)

Regeln: keine Makros, keine externen Verknüpfungen; eine Formel oder ein leerer Formelrückgabewert allein begründet
keinen Datensatz; Hilfsbereiche, Themen- und Auswahllisten erzeugen keine Sessions; Zeiten werden intern in Minuten
geführt (01:30 als Dauer = 1,5 Dezimalstunden = 90 Minuten); jede Angabe trägt Blatt und Zelle als Fundstelle.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import re

from .extract import _col

# Spaltenarten → Überschriften (normalisiert: klein, ohne Leer-/Sonderzeichen); Reihenfolge = Vorrang
KOPF_PLAN = {
    "session_id": ["sessionid", "session-id", "sessionnr"],
    "nr": ["nr", "lfdnr", "nummer", "#", "laufendenummer"],
    "stufe": ["auditphase", "auditstufe", "stufe", "phase"],
    "datum": ["datum", "tag", "audittag"],
    "beginn": ["beginn", "von", "start", "uhrzeitvon", "anfang"],
    "ende": ["ende", "bis", "uhrzeitbis"],
    "dauer_h": ["gesamtdauerh", "gesamtdauer", "dauerh", "dauerstd", "dauerinstunden"],
    "dauer": ["dauer", "zeit"],
    "zeitkategorie": ["zeitkategorie", "kategorie", "zeitart"],
    "standort": ["standort", "ort", "auditstandort"],
    "schicht": ["schichtoderorganisationseinheit", "schicht", "organisationseinheit", "oe", "schichtoe", "bereich", "abteilung"],
    "format": ["format", "durchfuehrung", "durchführung", "auditformat"],
    "remote_anteil": ["remoteanteil", "remoteanteilbeihybrid", "remote%", "remoteanteil%", "anteilremote"],
    "prozess": ["prozess", "prozessthema", "thema", "themaoderasset", "themaasset", "asset"],
    "schwerpunkt": ["sessionschwerpunkt", "schwerpunkt"],
    "pruefung": ["prueffokusoderstichprobe", "prüffokusoderstichprobe", "prueffokus", "prüffokus", "stichprobe", "prueffokusstichprobe", "prüffokusstichprobe"],
    "kriterien": ["kriterienodernormbezug", "kriterien", "normbezug", "kriteriennormbezug"],
    "bemerkung": ["bemerkungenundmassnahmen", "bemerkungenundmaßnahmen", "bemerkungen", "bemerkung", "massnahmen", "maßnahmen", "hinweiseodernotizen", "hinweise", "notizen", "hinweisenotizen"],
    # Ben (17.12.2026): „Maßnahmen“ der klassischen Vorlage = Inhalt des Themas (VLOOKUP aus dem Blatt „Themen“)
    "inhalt": ["massnahmen", "maßnahmen", "prozesseoptional", "inhalt", "themeninhalt"],
    "auditor": ["auditor", "auditoren", "auditorin", "auditorinnen", "auditorenkuerzel", "auditorenkürzel", "kuerzel", "kürzel"],
    "partner": ["gespraechspartner", "gesprächspartner", "ansprechpartner", "teilnehmer"],
}
KOPF_MAPPING = {
    "session_id": ["sessionid", "session-id"],
    "thema": ["themaoderasset", "thema", "asset", "themaasset"],
    "prozess": ["prozessoderauditbereich", "prozess", "auditbereich", "prozessauditbereich"],
    "ziele": ["pruefziele", "prüfziele", "ziele"],
    "norm": ["normoderanforderungsbezug", "normbezug", "anforderungsbezug", "norm", "anforderung", "normanforderungsbezug"],
    "datum": ["datum"],
    "standort": ["standort"],
    "minuten": ["zugeordneteminuten", "minuten", "zugeordneteminutenmin"],
    "status": ["auditstatus", "status"],
    "stichprobe": ["stichprobeodernachweis", "stichprobe", "nachweis", "stichprobenachweis"],
    "ergebnis": ["ergebnisoderfeststellung", "ergebnis", "feststellung", "ergebnisfeststellung"],
    "auditor": ["auditor"],
    "hinweise": ["hinweise", "notizen", "bemerkungen"],
}
# Normspalten der klassischen Vorlagen → Normspalten der Auditplanung (planung.THEMEN_SPALTEN)
NORM_KOPF = [("iso27001", "ISO 27001"), ("itsikat", "ITSiKat"), ("iso27017", "ISO 27017"), ("iso27018", "ISO 27018"),
             ("iso27019", "ISO 27019"), ("8absig", "§8a BSiG"), ("bsig8a", "§8a BSiG"), ("angriffserkennung", "SzA"),
             ("sza", "SzA"), ("iso9001", "ISO 9001"), ("b3ssae", "B3S SAE"), ("b3s", "B3S SAE")]
NICHT_AUDITZEIT = ("pause", "transfer", "fahrt", "reise", "vorbereitung", "nachbereitung", "vor- und nachbereitung",
                   "intern", "auditorenbesprechung", "teambesprechung", "mittag", "sonstig")
STATUS = {"vorgesehen": "Vorgesehen", "geplant": "Vorgesehen", "auditiert": "Auditiert", "teilweise auditiert": "Teilweise auditiert",
          "teilweise": "Teilweise auditiert", "nicht auditiert": "Nicht auditiert"}
PLATZHALTER = re.compile(r"^\s*(-+|–|—|\.{2,}|…|x{2,}|leer|empty|n\.?\s?a\.?|tbd|\?+|#n/a|#nv|#wert!|#ref!|#div/0!|bitte .*auswählen.*)\s*$", re.I)


def _n(s) -> str:
    return re.sub(r"[\s_.:/()\-–]", "", str(s or "").lower()).replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("§", "")


def _leer(v) -> bool:
    return v is None or (isinstance(v, str) and (not v.strip() or bool(PLATZHALTER.match(v))))


# ------------------------------------------------------------------ Werte umrechnen

def minuten_dauer(v, einheit: str = "zeit") -> int | None:
    """Dauer in Minuten. einheit „zeit“: Excel-Zeitwert (Bruchteil eines Tages) oder hh:mm; „h“: Dezimalstunden."""
    if v is None or v == "":
        return None
    if isinstance(v, dt.timedelta):
        return int(round(v.total_seconds() / 60))
    if isinstance(v, dt.time):
        return v.hour * 60 + v.minute
    if isinstance(v, dt.datetime):   # Excel macht aus Dauern > 24 h gelegentlich ein Datum ab 1899/1900
        if v.year in (1899, 1900):
            basis = dt.datetime(1899, 12, 30) if v.year == 1899 else dt.datetime(1899, 12, 31)
            return int(round((v - basis).total_seconds() / 60))
        return None
    if isinstance(v, (int, float)):
        return int(round(v * 1440)) if einheit == "zeit" else int(round(v * 60))
    s = str(v).strip().lower().replace("std.", "").replace("std", "").replace("h", "").replace("min", "").strip()
    m = re.fullmatch(r"(\d{1,3}):(\d{2})(?::\d{2})?", s)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2))
    m = re.fullmatch(r"(\d+)(?:[,.](\d+))?", s)
    if m:
        x = float(s.replace(",", "."))
        return int(round(x * 60)) if einheit in ("h", "zeit") and x < 24 and ("," in s or "." in s or einheit == "h") else int(round(x))
    return None


def uhrzeit(v) -> str | None:
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return f"{v.hour:02d}:{v.minute:02d}"
    if isinstance(v, dt.time):
        return f"{v.hour:02d}:{v.minute:02d}"
    if isinstance(v, (int, float)) and 0 <= v < 1:
        m = int(round(v * 1440))
        return f"{m // 60 % 24:02d}:{m % 60:02d}"
    m = re.search(r"(\d{1,2})[:.](\d{2})", str(v))
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def datum(v, epoch1904: bool = False) -> str | None:
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, (int, float)) and 20000 < v < 80000:
        basis = dt.date(1904, 1, 1) if epoch1904 else dt.date(1899, 12, 30)
        return (basis + dt.timedelta(days=int(v))).isoformat()
    s = str(v).strip()
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})", s)
    if m:
        j = int(m.group(3))
        try:
            return dt.date(j + 2000 if j < 100 else j, int(m.group(2)), int(m.group(1))).isoformat()
        except ValueError:
            return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    return m.group(0) if m else None


def prozent(v) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v) * 100 if 0 <= v <= 1 else float(v)
    m = re.search(r"(\d+(?:[,.]\d+)?)", str(v))
    if not m:
        return None
    x = float(m.group(1).replace(",", "."))
    return x if "%" in str(v) or x > 1 else x * 100


def _hhmm(m: int) -> str:
    return f"{m // 60 % 24:02d}:{m % 60:02d}"


def _min(hhmm: str | None) -> int | None:
    if not hhmm:
        return None
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def kuerzel_teilen(text: str) -> list[str]:
    teile = re.split(r"\s*(?:[,;/+&\n]|\bund\b|\s{2,})\s*", str(text or ""))
    out = []
    for t in teile:
        t = t.strip()
        if t and not _leer(t) and t not in out:
            out.append(t)
    return out


# ------------------------------------------------------------------ Arbeitsmappe

class Mappe:
    """Arbeitsmappe zweimal geladen: gespeicherte Ergebnisse (data_only) und Formeln."""

    def __init__(self, roh: bytes):
        import openpyxl
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.werte = openpyxl.load_workbook(io.BytesIO(roh), data_only=True, keep_links=False)
            self.formeln = openpyxl.load_workbook(io.BytesIO(roh), data_only=False, keep_links=False)
        self.epoch1904 = bool(getattr(self.werte, "epoch", None) and self.werte.epoch.year == 1904)

    def blatt(self, *namen):
        idx = {_n(ws.title): ws.title for ws in self.werte.worksheets}
        for n in namen:
            if _n(n) in idx:
                return idx[_n(n)]
        return None

    def zelle(self, blatt: str, r: int, c: int):
        """(Wert, ist_formel, formeltext)"""
        v = self.werte[blatt].cell(row=r, column=c).value
        f = self.formeln[blatt].cell(row=r, column=c).value
        ist = isinstance(f, str) and f.startswith("=")
        if ist and isinstance(v, str) and v == "":
            v = None
        return v, ist, f if ist else None

    def tabellen(self, blatt: str) -> dict:
        try:
            return {n: (t.ref if hasattr(t, "ref") else t) for n, t in self.formeln[blatt].tables.items()}
        except Exception:
            return {}


def _bereich(ref: str):
    from openpyxl.utils import range_boundaries
    c1, r1, c2, r2 = range_boundaries(ref)
    return r1, r2, c1, c2


def _kopf_finden(m: Mappe, blatt: str, schema: dict, pflicht: tuple, max_zeile: int = 12):
    ws = m.werte[blatt]
    best = None
    for r in range(1, min(ws.max_row, max_zeile) + 1):
        spalten = _kopf_zuordnen([ws.cell(row=r, column=c).value for c in range(1, min(ws.max_column, 60) + 1)], schema)
        treffer = sum(1 for k in pflicht if k in spalten)
        if treffer >= len(pflicht) - 1 and (best is None or len(spalten) > len(best[1])):
            best = (r, spalten)
    return best


def _kopf_zuordnen(zellen: list, schema: dict) -> dict:
    spalten: dict = {}
    norm_sp: dict = {}
    auditoren = []
    for c, v in enumerate(zellen, 1):
        if not isinstance(v, str) or not v.strip():
            continue
        n = _n(v)
        if schema is KOPF_PLAN:
            ns = next((sp for k, sp in NORM_KOPF if k in n), None)
            if ns and "kriterien" not in n and "normbezug" not in n:
                norm_sp.setdefault(ns, (c, v.strip()))
                continue
            if re.fullmatch(r"auditor(in)?\d", n) or re.fullmatch(r"auditor\d", n):
                auditoren.append(c)
                continue
            if any(x in n for x in ("zaehler", "zähler", "summe", "anzahl", "auditzeitmin", "remotezeit", "vorortzeit",
                                     "controlminuten", "offeneminuten", "status", "minuten")) and "remoteanteil" not in n:
                spalten.setdefault("_rechen", []).append(c)
                continue
        for art, namen in schema.items():
            if art in spalten:
                continue
            if n in namen or any(n.startswith(x) and len(x) >= 5 for x in namen):
                spalten[art] = c
                break
    if norm_sp:
        spalten["_norm"] = norm_sp
    if auditoren:
        spalten["_auditoren"] = auditoren
    return spalten


def erkennen(roh: bytes) -> str | None:
    """'optimiert' | 'klassisch' | None"""
    try:
        m = Mappe(roh)
    except Exception:
        return None
    return _art(m)


def _art(m: Mappe) -> str | None:
    bp = m.blatt("Auditplan")
    if not bp:
        return None
    if m.blatt("Control-Mapping", "ControlMapping") or "AuditplanSessions" in m.tabellen(bp):
        return "optimiert"
    k = _kopf_finden(m, bp, KOPF_PLAN, ("datum", "beginn", "prozess"))
    return "klassisch" if k else None


# ------------------------------------------------------------------ Lesen

def lesen(roh: bytes, datei: str = "") -> dict:
    m = Mappe(roh)
    art = _art(m)
    if not art:
        return {"art": None}
    bp = m.blatt("Auditplan")
    out = {"art": art, "datei": datei, "sessions": [], "mappings": [], "team": [], "probleme": [], "ohne_datum": [],
           "ergebnis": {}, "vorlage_leer": False, "blaetter": [ws.title for ws in m.werte.worksheets]}
    tab = m.tabellen(bp)
    tname = "AuditplanSessions" if "AuditplanSessions" in tab else "Tabelle10" if "Tabelle10" in tab else (next(iter(tab), None))
    kopf = None
    if tname:
        r1, r2, c1, c2 = _bereich(tab[tname])
        spalten = _kopf_zuordnen([m.werte[bp].cell(row=r1, column=c).value for c in range(1, c2 + 1)], KOPF_PLAN)
        if "datum" in spalten or "session_id" in spalten:
            kopf = (r1, spalten, r2)
    if not kopf:
        k = _kopf_finden(m, bp, KOPF_PLAN, ("datum", "beginn", "prozess"))
        if not k:
            out["probleme"].append(_problem("technisch", "Im Blatt „Auditplan“ wurde keine Kopfzeile mit Datum/Beginn/Prozess gefunden.", bp, ""))
            return out
        kopf = (k[0], k[1], m.werte[bp].max_row)
    out["kopf"] = {"blatt": bp, "zeile": kopf[0], "tabelle": tname, "spalten": {k: (_col(v - 1) if isinstance(v, int) else v)
                                                                                for k, v in kopf[1].items() if not k.startswith("_")}}
    _sessions_lesen(m, bp, kopf, art, out)
    out["themen"] = _themen_lesen(m)
    for s_ in out["sessions"]:   # Formeln ohne gespeichertes Ergebnis: Inhalt/Normbezug aus dem Blatt „Themen“
        th = out["themen"].get(_n(s_.get("prozess")))
        if th:
            if not s_.get("norm"):
                s_["norm"] = dict(th["norm"])
            if not s_.get("inhalt"):
                s_["inhalt"] = th["inhalt"]
    _team_lesen(m, out)
    if art == "optimiert":
        _mapping_lesen(m, out)
    out["vorlage_leer"] = not out["sessions"] and not out["mappings"]
    if out.get("nachgerechnet"):
        out["probleme"].append(_problem("hinweis", f"{out['nachgerechnet']} berechnete Zelle(n) ohne gespeichertes Ergebnis "
                                                   "(Datei nicht in Excel gespeichert) – nach der bekannten Regel lokal nachgerechnet.", bp, ""))
    return out


def _problem(art: str, text: str, blatt: str, zelle: str, blockierend: bool = False, **x) -> dict:
    return {"art": art, "text": text, "fundstelle": {"blatt": blatt, "zelle": zelle} if blatt else None,
            "blockierend": blockierend, **x}


def _sessions_lesen(m: Mappe, bp: str, kopf, art: str, out: dict) -> None:
    r0, sp, r_ende = kopf
    norm_sp = sp.get("_norm", {})
    aud_sp = sp.get("_auditoren", [])
    gesehen_ids: dict = {}
    for r in range(r0 + 1, r_ende + 1):
        def w(key):
            c = sp.get(key)
            return m.zelle(bp, r, c) if isinstance(c, int) else (None, False, None)
        erste = m.werte[bp].cell(row=r, column=1).value
        if isinstance(erste, str) and re.match(r"(?i)\s*(summe|gesamt|ergebnis|total)", erste):
            out["ergebnis"] = {"zeile": r, "werte": {_col(c - 1): m.werte[bp].cell(row=r, column=c).value
                                                    for c in range(1, m.werte[bp].max_column + 1)
                                                    if m.werte[bp].cell(row=r, column=c).value not in (None, "")}}
            continue
        # echte Eingaben: Zellen ohne Formel mit Inhalt (Rechenspalten zählen nicht)
        eingaben = {}
        for key in ("session_id", "nr", "stufe", "datum", "beginn", "ende", "dauer", "dauer_h", "zeitkategorie", "standort",
                    "schicht", "format", "remote_anteil", "prozess", "schwerpunkt", "pruefung", "kriterien", "bemerkung",
                    "inhalt", "auditor", "partner"):
            v, ist_f, f = w(key)
            eingaben[key] = (v, ist_f, f)
        hat_eingabe = any(not ist_f and not _leer(v) for k_, (v, ist_f, _) in eingaben.items() if k_ not in ("nr", "session_id"))
        norm = {}
        for nsp, (c, kopftext) in norm_sp.items():
            v, ist_f, _ = m.zelle(bp, r, c)
            if not _leer(v) and v not in (0, "0"):
                norm[nsp] = str(v).strip()
                hat_eingabe = hat_eingabe or not ist_f
        auditoren_felder = []
        for c in aud_sp:
            v, ist_f, _ = m.zelle(bp, r, c)
            if not _leer(v):
                auditoren_felder.append((str(v).strip(), _col(c - 1) + str(r)))
                hat_eingabe = hat_eingabe or not ist_f
        if not hat_eingabe:
            continue
        zelle = lambda key: (_col(sp[key] - 1) + str(r)) if isinstance(sp.get(key), int) else ""  # noqa: E731
        s = {"zeile": r, "fundstelle": {"blatt": bp, "zelle": f"A{r}", "bereich": f"A{r}:{_col(m.werte[bp].max_column - 1)}{r}"},
             "zellen": {k: zelle(k) for k in sp if isinstance(sp.get(k), int)}, "hinweise": []}
        txt = lambda key: "" if _leer(eingaben[key][0]) else str(eingaben[key][0]).strip()  # noqa: E731
        s["nr"] = txt("nr")
        s["session_id"] = txt("session_id")
        s["stufe_text"] = txt("stufe")
        s["datum"] = datum(eingaben["datum"][0], m.epoch1904)
        if eingaben["datum"][0] not in (None, "") and not s["datum"]:
            s["hinweise"].append(_problem("inkonsistenz", f"Datum „{eingaben['datum'][0]}“ nicht lesbar.", bp, zelle("datum"), True))
        beg = uhrzeit(eingaben["beginn"][0])
        end = uhrzeit(eingaben["ende"][0])
        if art == "optimiert" or "dauer_h" in sp:
            dau = minuten_dauer(eingaben["dauer_h"][0], "h") if "dauer_h" in sp else None
            if dau is None and "dauer" in sp:
                dau = minuten_dauer(eingaben["dauer"][0], "h")
        else:
            dau = minuten_dauer(eingaben["dauer"][0], "zeit")
        # Rechenregeln: Ende = Beginn + Dauer, Dauer = Ende − Beginn (nur nachrechnen, wenn der gespeicherte Wert fehlt)
        ohne_ergebnis = []
        for key, wert in (("ende", end), ("dauer", dau)):
            v, ist_f, f = eingaben["dauer_h" if key == "dauer" and "dauer_h" in sp else key]
            if ist_f and wert is None:
                ohne_ergebnis.append((key, f, zelle("dauer_h" if key == "dauer" and "dauer_h" in sp else key)))
        if beg and dau is not None and not end:
            end = _hhmm(_min(beg) + dau)
        if beg and end and dau is None:
            d = _min(end) - _min(beg)
            if d < 0:
                s["hinweise"].append(_problem("inkonsistenz", f"Ende {end} liegt vor Beginn {beg} (kein Tageswechsel belegt).",
                                              bp, zelle("ende"), True))
            else:
                dau = d
        if beg and end and dau is not None:
            d = _min(end) - _min(beg)
            if d < 0 and d + 1440 != dau:
                s["hinweise"].append(_problem("inkonsistenz", f"Ende {end} liegt vor Beginn {beg} (kein Tageswechsel belegt).",
                                              bp, zelle("ende"), True))
            elif d >= 0 and abs(d - dau) > 1:
                s["hinweise"].append(_problem("inkonsistenz", f"Dauer {dau} min passt nicht zu {beg}–{end} ({d} min).",
                                              bp, zelle("dauer_h") or zelle("dauer"), True))
        s.update(beginn=beg, ende=end, dauer=dau)
        for key, f, z_ in ohne_ergebnis:   # Formel ohne gespeichertes Ergebnis: bekannte Regel lokal nachrechnen
            if (end if key == "ende" else dau) is None:
                s["hinweise"].append(_problem("technisch", f"Berechneter Wert ({key}) ohne gespeichertes Ergebnis und nicht "
                                                           f"nachrechenbar (Formel {str(f)[:60]}).", bp, z_, True))
            else:
                out["nachgerechnet"] = out.get("nachgerechnet", 0) + 1
        s["zeitkategorie"] = txt("zeitkategorie")
        s["standort"] = txt("standort")
        s["schicht"] = txt("schicht")
        fmt = txt("format")
        s["format"] = fmt
        anteil = prozent(eingaben["remote_anteil"][0])
        s["remote_anteil"] = 100.0 if fmt.lower().startswith("remote") else (0.0 if fmt.lower().replace("-", " ").startswith("vor ort") else anteil)
        if fmt.lower().startswith("hybrid") and (anteil is None or not 0 <= anteil <= 100):
            s["hinweise"].append(_problem("fehlende_angabe", "Hybride Session ohne gültigen Remoteanteil.", bp, zelle("remote_anteil"), True))
        s["prozess"] = txt("prozess")
        s["schwerpunkt"] = txt("schwerpunkt")
        s["pruefung"] = txt("pruefung")
        s["kriterien"] = txt("kriterien")
        s["bemerkung"] = txt("bemerkung")
        s["inhalt"] = txt("inhalt")
        s["partner"] = txt("partner")
        s["norm"] = norm
        aud = []
        if txt("auditor"):
            aud += [(k, zelle("auditor")) for k in kuerzel_teilen(txt("auditor"))]
        for v, z in auditoren_felder:
            aud += [(k, z) for k in kuerzel_teilen(v)]
        s["auditoren"] = list(dict.fromkeys(k for k, _ in aud))   # gleiche Person je Session nur einmal
        s["auditor_zellen"] = {k: z for k, z in aud}
        kat = (s["zeitkategorie"] or s["prozess"]).lower()
        s["anrechenbar"] = not any(kat.startswith(x) or x in kat.split() for x in NICHT_AUDITZEIT) \
            if s["zeitkategorie"] else not re.match(r"(?i)\s*(mittags)?pause\b|transfer\b|fahrt\b", s["prozess"] or "")
        # Session-ID: eindeutige Kennung der Quelle (optimierte Vorlage) – mehrfach vergeben → Klärung
        if s["session_id"]:
            if s["session_id"] in gesehen_ids:
                s["hinweise"].append(_problem("inkonsistenz", f"Session-ID {s['session_id']} ist im Blatt „Auditplan“ mehrfach vergeben "
                                                              f"(auch Zeile {gesehen_ids[s['session_id']]}).", bp, zelle("session_id"), True))
            gesehen_ids.setdefault(s["session_id"], r)
        elif art == "optimiert":
            v, ist_f, f = eingaben["session_id"]
            if ist_f and f:
                s["session_id"] = f"S{r - kopf[0]:03d}"   # klar definierte ID-Formel ohne Ergebnis: lokal nachgebildet
                s["hinweise"].append(_problem("technisch", f"Session-ID ohne gespeichertes Ergebnis – als {s['session_id']} angenommen.",
                                              bp, zelle("session_id")))
            else:
                s["hinweise"].append(_problem("fehlende_angabe", "Session ohne Session-ID.", bp, zelle("session_id") or f"A{r}"))
        # Zeilen ohne Datum (in Bens Vorlagen vorbelegte Prozesszeilen): im Entwurf sichtbar, aber kein Termin
        if not s["datum"]:
            out["ohne_datum"].append({"zeile": r, "prozess": s["prozess"] or s["schwerpunkt"], "beginn": beg, "dauer": dau,
                                      "auditoren": s["auditoren"], "fundstelle": s["fundstelle"]})
            continue
        s["fp"] = fingerprint(s)
        out["sessions"].append(s)


def fingerprint(s: dict) -> str:
    teile = [s.get("datum") or "", s.get("beginn") or "", s.get("ende") or "", s.get("standort") or "", s.get("prozess") or "",
             ",".join(sorted(s.get("auditoren") or [])), s.get("partner") or ""]
    return hashlib.sha1("|".join(teile).lower().encode()).hexdigest()[:16]


def _themen_lesen(m: Mappe) -> dict:
    """Blatt „Themen“ der klassischen Vorlage: Thema → Inhalt („Prozesse (optional)“) und Normbezug je Normspalte."""
    try:
        b = m.blatt("Themen")
    except Exception:
        return {}
    if not b:
        return {}
    ws = m.werte[b]
    out = {}
    kopf = [ws.cell(row=1, column=c).value for c in range(1, min(ws.max_column, 30) + 1)]
    norm_sp = {}
    for c, v in enumerate(kopf, 1):
        ns = next((sp for k, sp in NORM_KOPF if k in _n(v)), None)
        if ns and c > 2:
            norm_sp.setdefault(ns, c)
    for r in range(2, ws.max_row + 1):
        name = ws.cell(row=r, column=1).value
        if _leer(name) or not isinstance(name, str):
            continue
        inhalt = ws.cell(row=r, column=2).value
        norm = {}
        for sp, c in norm_sp.items():
            v = ws.cell(row=r, column=c).value
            if not _leer(v) and v not in (0, "0"):
                norm[sp] = str(v).strip()
        out.setdefault(_n(name), {"thema": " ".join(name.split()), "inhalt": "" if _leer(inhalt) else str(inhalt).strip(), "norm": norm})
    return out


def _team_lesen(m: Mappe, out: dict) -> None:
    """Auditaufteilung (Bens Vorlage, geprüft 17.12.2026): Kopf „Nr | Vorname | Nachname | Initialen | … | Auditzeit |
    V/N Zeit“ (Zeile 6), je Auditor eine Zeile; Auditzeit je Auditor ist eine Formel aus dem Auditplan (Ist), V/N Zeit eine
    Eingabe. Die Sollwerte stehen darüber/daneben: „Auditzeit gemäß Beauftragung“ (M5 → Wert M6) und „V/N Zeit gemäß
    Beauftragung“ (N5 → N6) – Teamsummen, keine Einzelwerte."""
    b = m.blatt("Auditaufteilung")
    if not b:
        return
    ws = m.werte[b]
    kopf_r, sp = None, {}
    for r in range(1, min(ws.max_row, 15) + 1):
        z = {}
        for c in range(1, min(ws.max_column, 40) + 1):
            n = _n(ws.cell(row=r, column=c).value)
            if not n:
                continue
            if n in ("vorname",):
                z.setdefault("vorname", c)
            elif n in ("nachname",):
                z.setdefault("nachname", c)
            elif n in ("name", "auditor", "namedesauditors"):
                z.setdefault("name", c)
            elif n in ("initialen", "kuerzel", "kurzzeichen"):
                z.setdefault("kuerzel", c)
            elif n in ("auditzeit", "istauditzeit"):
                z.setdefault("ist", c)
            elif n in ("vnzeit", "vn", "vundnzeit", "vorundnachbereitung"):
                z.setdefault("vn", c)
            elif "gemaessbeauftragung" in n or "gemaeßbeauftragung" in n or "gemäßbeauftragung" in n or "beauftragung" in n:
                art = "soll_vn" if n.startswith(("vn", "vundn", "vor")) else "soll_audit"
                v = ws.cell(row=r + 1, column=c).value
                out.setdefault("team_summe", {})[art + "_h"] = _stunden(v)
                out["team_summe"][art + "_zelle"] = f"{_col(c - 1)}{r + 1}"
        if ("vorname" in z or "name" in z) and "kuerzel" in z and not kopf_r:
            kopf_r, sp = r, z
    if not kopf_r:
        out["probleme"].append(_problem("hinweis", "Blatt „Auditaufteilung“: keine Kopfzeile mit Name/Initialen gefunden.", b, ""))
        return
    for r in range(kopf_r + 1, min(ws.max_row, kopf_r + 30) + 1):
        def v(k):
            return ws.cell(row=r, column=sp[k]).value if sp.get(k) else None
        name = " ".join(str(x).strip() for x in (v("vorname"), v("nachname")) if not _leer(x)) or str(v("name") or "").strip()
        kz = "" if _leer(v("kuerzel")) else str(v("kuerzel")).strip()
        if not name and not kz:
            continue
        out["team"].append({"name": name, "kuerzel": kz, "ist_h": _stunden(v("ist")), "vn_h": _stunden(v("vn")), "audit_h": None,
                            "fundstelle": {"blatt": b, "zelle": f"{_col(sp.get('kuerzel', 1) - 1)}{r}"}})
    ts = out.get("team_summe") or {}
    if ts.get("soll_audit_h") is not None:
        ts["audit_h"] = ts["soll_audit_h"]
        ts["fundstelle"] = {"blatt": b, "zelle": ts.get("soll_audit_zelle", "")}


def _stunden(v) -> float | None:
    if v is None or v == "" or (isinstance(v, str) and _leer(v)):
        return None
    if isinstance(v, (dt.time, dt.timedelta, dt.datetime)):
        mm = minuten_dauer(v)
        return None if mm is None else mm / 60
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return None


def _mapping_lesen(m: Mappe, out: dict) -> None:
    b = m.blatt("Control-Mapping", "ControlMapping")
    if not b:
        return
    tab = m.tabellen(b)
    if "ControlMappings" in tab:
        r1, r2, c1, c2 = _bereich(tab["ControlMappings"])
        sp = _kopf_zuordnen([m.werte[b].cell(row=r1, column=c).value for c in range(1, c2 + 1)], KOPF_MAPPING)
    else:
        k = _kopf_finden(m, b, KOPF_MAPPING, ("session_id", "thema", "minuten"))
        if not k:
            out["probleme"].append(_problem("technisch", "Blatt „Control-Mapping“ ohne erkennbare Kopfzeile.", b, ""))
            return
        r1, sp = k
        r2 = m.werte[b].max_row
    for r in range(r1 + 1, r2 + 1):
        e = {}
        echt = False
        for key, c in sp.items():
            if not isinstance(c, int):
                continue
            v, ist_f, _ = m.zelle(b, r, c)
            if not _leer(v):
                e[key] = v
                echt = echt or (not ist_f and key != "session_id")
        if not echt:
            continue
        x = {"zeile": r, "fundstelle": {"blatt": b, "zelle": f"A{r}", "bereich": f"A{r}:M{r}"},
             "session_id": str(e.get("session_id") or "").strip(),
             "thema": str(e.get("thema") or "").strip(), "prozess": str(e.get("prozess") or "").strip(),
             "ziele": str(e.get("ziele") or "").strip(), "norm": str(e.get("norm") or "").strip(),
             "datum": datum(e.get("datum"), m.epoch1904), "standort": str(e.get("standort") or "").strip(),
             "minuten": None, "status_quelle": "", "status": "",
             "stichprobe": str(e.get("stichprobe") or "").strip(), "ergebnis": str(e.get("ergebnis") or "").strip(),
             "auditor": str(e.get("auditor") or "").strip(), "hinweise": str(e.get("hinweise") or "").strip()}
        mi = e.get("minuten")
        if mi is not None:
            try:
                x["minuten"] = int(round(float(str(mi).replace(",", "."))))
            except ValueError:
                x["minuten_text"] = str(mi)
        st = str(e.get("status") or "").strip()
        x["status_quelle"] = st
        x["status"] = STATUS.get(st.lower(), st)
        out["mappings"].append(x)


# ------------------------------------------------------------------ Prüfen und in die Planung überführen

def pruefen(plan: dict, sd: dict, team_app: list[tuple[str, str]]) -> list[dict]:
    """Klärungen und Hinweise: Zeitüberschneidungen, Auditoren, Control-Minuten, Sollwerte. Ändert nichts."""
    out = []
    for s in plan["sessions"]:
        for h in s["hinweise"]:
            out.append({**h, "session": s.get("session_id") or s.get("nr") or str(s["zeile"])})
    # Auditoren: Kürzel gegen Auditaufteilung und Stammdaten
    bekannt = {k.upper() for _, k in team_app} | {str(t["kuerzel"]).upper() for t in plan["team"] if t.get("kuerzel")}
    namen = {n.lower() for n, _ in team_app} | {t["name"].lower() for t in plan["team"] if t.get("name")}
    if bekannt or namen:
        unbekannt = {}
        for s in plan["sessions"]:
            for k in s["auditoren"]:
                if k.upper() not in bekannt and k.lower() not in namen and k.lower() not in ("alle", "team", "all"):
                    unbekannt.setdefault(k, []).append(s)
        for k, ss in unbekannt.items():
            s0 = ss[0]
            out.append(_problem("unklare_zuordnung", f"Auditor „{k}“ ist weder in der Auditaufteilung noch im Auditteam der Stammdaten "
                                                     f"({len(ss)} Session(s)).", plan["kopf"]["blatt"],
                                s0["auditor_zellen"].get(k, ""), True, session=s0.get("session_id") or str(s0["zeile"]), auditor=k))
    # Überschneidungen derselben Person (parallele Sessions verschiedener Auditoren sind erlaubt)
    nach_tag: dict = {}
    for s in plan["sessions"]:
        if s["datum"] and s["beginn"] and s["ende"]:
            nach_tag.setdefault(s["datum"], []).append(s)
    for d, ss in nach_tag.items():
        for i, a in enumerate(ss):
            for b in ss[i + 1:]:
                gemeinsam = set(a["auditoren"]) & set(b["auditoren"])
                if gemeinsam and _min(a["beginn"]) < _min(b["ende"]) and _min(b["beginn"]) < _min(a["ende"]):
                    out.append(_problem("inkonsistenz", f"{', '.join(sorted(gemeinsam))}: Zeitüberschneidung am {d[8:10]}.{d[5:7]}. – "
                                                        f"{a['beginn']}–{a['ende']} (Zeile {a['zeile']}) und {b['beginn']}–{b['ende']} (Zeile {b['zeile']}).",
                                        plan["kopf"]["blatt"], f"A{b['zeile']}", True, session=b.get("session_id") or str(b["zeile"])))
    # Control-Mapping
    ids = {s["session_id"]: s for s in plan["sessions"] if s.get("session_id")}
    for x in plan["mappings"]:
        if not x["session_id"]:
            out.append(_problem("fehlende_angabe", f"Zuordnung „{x['thema'] or x['prozess']}“ ohne Session-ID.", x["fundstelle"]["blatt"],
                                x["fundstelle"]["zelle"], False))
        elif x["session_id"] not in ids:
            out.append(_problem("unklare_zuordnung", f"Zuordnung zu Session-ID {x['session_id']} ohne passende Session.",
                                x["fundstelle"]["blatt"], x["fundstelle"]["zelle"], False))
    for sid, s in ids.items():
        zu = [x for x in plan["mappings"] if x["session_id"] == sid]
        if zu and s.get("dauer") is not None and s["anrechenbar"]:
            summe = sum(x["minuten"] or 0 for x in zu)
            diff = summe - s["dauer"]
            if diff:
                out.append(_problem("hinweis", f"Session {sid}: Control-Minuten {summe} statt {s['dauer']} "
                                               f"({'Überdeckung' if diff > 0 else 'Unterdeckung'} {abs(diff)} min) – Verteilung bleibt unverändert.",
                                    plan["kopf"]["blatt"], f"A{s['zeile']}", False, session=sid))
    return out


def summen(plan: dict) -> dict:
    """Auditzeit je Tag und je Auditor (Personenminuten), remote/vor Ort."""
    tage: dict = {}
    je_auditor: dict = {}
    gesamt = {"session_min": 0, "personen_min": 0, "remote_min": 0, "vorort_min": 0, "nicht_auditzeit_min": 0}
    for s in plan["sessions"]:
        d = s.get("dauer") or 0
        t = tage.setdefault(s["datum"] or "", {"sessions": 0, "min": 0})
        t["sessions"] += 1
        if not s["anrechenbar"]:
            gesamt["nicht_auditzeit_min"] += d
            continue
        t["min"] += d
        gesamt["session_min"] += d
        n = max(1, len(s["auditoren"]))
        gesamt["personen_min"] += d * n
        anteil = s.get("remote_anteil") or 0
        r = round(d * anteil / 100)
        gesamt["remote_min"] += r
        gesamt["vorort_min"] += d - r
        for k in s["auditoren"]:
            je_auditor[k] = je_auditor.get(k, 0) + d
    return {"tage": tage, "je_auditor": je_auditor, "gesamt": gesamt}


def sollwerte(plan: dict, sd: dict) -> list[dict]:
    """Fiktiver Prüffall aus Bens Beschreibung: Sollwerte (Beauftragung ↔ Auditaufteilung) getrennt von der Planabweichung.
    Verglichen wird nur bei gleicher Bezugsgröße (Teamsumme bzw. dieselbe Person, Zeitart Auditzeit)."""
    out = []
    try:
        beauftragt = float(str(sd.get("Beauftragt_Auditzeit") or "").replace(",", ".")) if str(sd.get("Beauftragt_Auditzeit") or "").strip() else None
    except ValueError:
        beauftragt = None
    team = [t for t in plan["team"] if t.get("audit_h") is not None]
    aufteilung = sum(t["audit_h"] for t in team) if team else None
    if (plan.get("team_summe") or {}).get("audit_h") is not None:
        aufteilung = plan["team_summe"]["audit_h"]
        team = team or [{"fundstelle": plan["team_summe"]["fundstelle"]}]
    ist = summen(plan)["gesamt"]["personen_min"] / 60
    if beauftragt is not None and aufteilung is not None and abs(beauftragt - aufteilung) > 0.01:
        out.append({"art": "zielkonflikt", "feld": "Beauftragt_Auditzeit", "text": "Sollwerte der Auditzeit widersprechen sich: "
                    f"Beauftragung {_h(beauftragt)} h, Auditaufteilung {_h(aufteilung)} h.",
                    "werte": [{"wert": beauftragt, "quelle": "Stammdaten (Beauftragung)"}, {"wert": aufteilung, "quelle": "Auditaufteilung"}],
                    "blockierend": False, "fundstelle": team[0]["fundstelle"] if team else None})
    soll = beauftragt if beauftragt is not None else aufteilung
    if soll is not None and plan["sessions"] and abs(soll - ist) > 0.01:
        out.append({"art": "hinweis", "text": f"Planabweichung: geplant {_h(ist)} h Auditzeit (Personenstunden), Soll {_h(soll)} h – "
                    f"{'es fehlen' if ist < soll else 'Überplanung'} {_h(abs(soll - ist))} h. Sessions werden nicht automatisch verlängert.",
                    "blockierend": False, "soll": soll, "ist": ist})
    for t in team:
        k = t.get("kuerzel")
        if k:
            ist_p = summen(plan)["je_auditor"].get(k, 0) / 60
            if t["audit_h"] is not None and plan["sessions"] and abs(ist_p - t["audit_h"]) > 0.01:
                out.append({"art": "hinweis", "text": f"{t['name'] or k}: geplant {_h(ist_p)} h, Soll lt. Auditaufteilung {_h(t['audit_h'])} h.",
                            "blockierend": False, "fundstelle": t["fundstelle"]})
    return out


def _h(x: float) -> str:
    return (f"{x:.2f}".rstrip("0").rstrip(".")).replace(".", ",")


def stufe1(s: dict, sd: dict) -> bool:
    t = (s.get("stufe_text") or "").lower()
    if re.search(r"stufe\s*1|stage\s*1|\bs1\b|^1$", t):
        return True
    if re.search(r"stufe\s*2|stage\s*2|\bs2\b|^2$|überwachung|rezert", t):
        return False
    from . import wordsync
    v, b = wordsync.parse_date(str(sd.get("Stufe1Von") or "")), wordsync.parse_date(str(sd.get("Stufe1Bis") or sd.get("Stufe1Von") or ""))
    d = wordsync.parse_date(s.get("datum") or "")
    return bool(v and d and v <= d <= (b or v))


_STD_NAME = re.compile(r"ISO\s*/?\s*(?:IEC)?\s*\d{4,5}(?:-\d+)?(?::\d{4})?|B3S\s*SAE|IT-?SiKat[^\n]*|§\s*\d+\s*a?\s*BSiG|EnWG", re.I)


def _tokens(text) -> set:
    """Normbezüge vergleichbar machen: „ISO27001:2022; • Kap 4.1“ ≙ „4.1“, „A 5.31“ ≙ „A.5.31“. Wörter ohne Ziffer
    (Vorgaben, TNC …) zählen nicht, einzelne Großbuchstaben/röm. Gliederung (B, D.II) schon (IT-SiKat)."""
    t = _STD_NAME.sub(" ", str(text or ""))
    t = re.sub(r"\bA\s*\.?\s*(?=\d)", "A.", t)
    t = re.sub(r"(?i)\bkap\.?", " ", t)
    out = set()
    for w in re.split(r"[\s;,•'\"()]+", t):
        w = w.strip(".-:")
        if w and (re.search(r"\d", w) or re.fullmatch(r"[A-Z](\.[IVX]+)?", w)):
            out.add(re.sub(r"\b0+(\d)", r"\1", w.upper()))
    return out


def _zeilen_text(text) -> list[str]:
    return [x for x in (re.sub(r"^[\s•'\-–]+", "", z).strip().lower() for z in str(text or "").split("\n")) if x]


def katalog_name(name: str, kat: dict) -> str:
    """Thema der Excel auf das Thema der Themenleiste abbilden (Leerzeichen/Zeilenumbrüche, Tippfehler wie „Sicherheiit“)."""
    import difflib
    roh = " ".join(str(name or "").split())
    if not roh or roh in kat:
        return roh
    klein = {k.lower(): k for k in kat}
    if roh.lower() in klein:
        return klein[roh.lower()]
    m = difflib.get_close_matches(roh.lower(), list(klein), n=1, cutoff=0.92)
    return klein[m[0]] if m else roh


def als_zeilen(plan: dict, quelle: dict) -> dict:
    """Sessions → Audittage der Planung: {(stufe1, datum): [zeile, …]} mit dauerhaften IDs und Quellbezug.
    Mehrere Control-Zuordnungen je Session → eine Session mit mehreren Prüfobjekten (zeile.pruefobjekte)."""
    import uuid
    tage: dict = {}
    sd = quelle.get("sd") or {}
    kat = quelle.get("katalog")
    if kat is None:
        from . import planung
        kat = {t["thema"]: t for t in planung.themen()}
    for s in sorted(plan["sessions"], key=lambda s: (s["datum"] or "9999", s["beginn"] or "99:99", s["zeile"])):
        name = katalog_name(s["prozess"], kat) if s["prozess"] else ""
        th = kat.get(name) or {}
        z = {"uid": uuid.uuid4().hex[:10], "prozess": name or s["schwerpunkt"] or s["zeitkategorie"],
             "ort": " / ".join(x for x in (s["standort"], s["schicht"]) if x) if not quelle.get("dqs") else s["schicht"],
             "standort": s["standort"], "auditor": ", ".join(s["auditoren"]), "partner": s["partner"],
             "remote": (s.get("remote_anteil") or 0) >= 100, "anrechenbar": s["anrechenbar"]}
        if re.fullmatch(r"(?i)\s*remote\s*", z["ort"] or ""):   # „remote“ in der Standortspalte = Format, kein Ort
            z["remote"], z["ort"], z["standort"] = True, "", ""
        if s["beginn"]:
            z["von"] = s["beginn"]
        if s["ende"]:
            z["bis"] = s["ende"]
        elif s["dauer"] is not None:
            z["dauer"] = s["dauer"]
        if s.get("remote_anteil") not in (None, 0.0, 100.0):
            z["remote_anteil"] = s["remote_anteil"]
            z["format"] = s["format"] or "Hybrid"
        elif s["format"]:
            z["format"] = s["format"]
        for k in ("zeitkategorie", "schwerpunkt", "pruefung", "kriterien", "bemerkung"):
            if s.get(k):
                z[k] = s[k]
        # Ben (17.12.2026): Format der Auditplanung – Normbezüge, die der Themenleiste entsprechen, bleiben automatisch
        # (aus dem Thema); nur abweichende Einträge der Excel werden als eigene Einträge der Zeile gespeichert.
        eigen = {}
        for sp, v in (s["norm"] or {}).items():
            if th:
                kv = th.get("norm") or {}
                basis = _tokens("\n".join(kv.get(sp) or []) + "\n" + str(th.get("norm_allgemein") or ""))
                tv = _tokens(v)
                if tv <= basis:
                    continue
            eigen[sp] = v
        if eigen:
            z["norm_sp"] = eigen
            z["norm"] = "; ".join(f"{k} {v}" for k, v in eigen.items())
        elif s["kriterien"] and not th:
            z["norm"] = s["kriterien"]
        if s.get("inhalt") and _zeilen_text(s["inhalt"]) != [x.lower() for x in (th.get("inhalt") or [])] and \
                _zeilen_text(s["inhalt"]) != [_zeilen_text(name)[0] if name else ""]:
            z["inhalt"] = s["inhalt"]
        po = [x for x in plan["mappings"] if s.get("session_id") and x["session_id"] == s["session_id"]]
        if po:
            z["pruefobjekte"] = [dict(x) for x in po]
        z["import"] = {"datei": quelle["datei"], "sha": quelle["sha"], "lauf": quelle["lauf"], "blatt": s["fundstelle"]["blatt"],
                       "zeile": s["zeile"], "session_id": s.get("session_id") or "", "nr": s.get("nr") or "", "fp": s["fp"]}
        tage.setdefault((stufe1(s, sd), s["datum"] or ""), []).append(z)
    # Parallelsessions: gleiche Zeit wie die Session davor
    for zeilen in tage.values():
        for i in range(1, len(zeilen)):
            if zeilen[i].get("von") and zeilen[i].get("von") == zeilen[i - 1].get("von") and zeilen[i].get("bis") == zeilen[i - 1].get("bis"):
                zeilen[i]["parallel"] = True
    return tage
