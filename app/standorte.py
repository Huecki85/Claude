"""Standorte des Audits: Liste im Stammdatenblatt -> Zeilen und Karteikarten in den Dokumenten.

- A00F200 (Tabelle „Auditdaten an den festgelegten Standorten“): die Zeile mit dem Formularfeld
  „Standort“ ist die Musterzeile. Für jeden weiteren Standort fügt die App eine Kopie ein; deren Felder
  heißen „Standort_2“, „TextDate1_2“ … Wird ein Standort entfernt, verschwindet seine Zeile wieder.
- Felder „Standortliste“ (Auditplan, Auditbericht) und „nSites“ werden aus der Liste gebildet.
- A00F261 (Karteikarten „Standort-Nr.:“): je weiterem Standort (nicht Zentrale) eine Karte mit
  Firmierung, Straße, PLZ Ort, Land; fehlende Karten werden angehängt.
"""
from __future__ import annotations

import copy
import re

from docx.oxml.ns import qn

from . import wordsync

W = wordsync.W
# Zertifikatsbestellung (A00F261) je Karteikarte: Registriernummer und bis zu drei Sprachen mit PDF/A3/A4 und Geltungsbereich
KARTE_X = ("zertnr", "sprache1", "pdf1", "a3_1", "a4_1", "scope1", "sprache2", "pdf2", "a3_2", "a4_2", "scope2",
           "sprache3", "pdf3", "a3_3", "a4_3", "scope3")
KARTE_X_VORGABE = {"sprache1": "Deutsch", "sprache2": "Englisch"}
ATTRS = ("name", "strasse", "plz", "ort", "land", "von", "bis", "personen", "dauer", "dauer1", "dauer2", "dauer3", "dauer4",
         "zentrale", "auditiert", "az") + KARTE_X   # az: DQS-Aktenzeichen des Standorts (Ben, 19.12.2026)
BOOL = ("zentrale", "auditiert")
SUFFIX = re.compile(r"^(.*)_(\d+)$")


def _zahl_oder_0(v) -> float:
    try:
        return round(float(str(v).replace(",", ".")), 2)
    except (TypeError, ValueError):
        return 0.0


def bereinigen(v) -> list[dict]:
    if not isinstance(v, list):
        return []
    out = []
    for e in v:
        if not isinstance(e, dict):
            continue
        d = {k: (bool(e.get(k)) if k in BOOL else str(e.get(k) or "").strip()) for k in ATTRS}
        # Ben (17.12.2026): für welche Standards der Standort relevant ist (Haken je Standard). Ohne eigene Wahl gilt
        # die Vorbelegung aus den Stunden je Standard (relevant_fuer).
        if e.get("standards_hand"):
            d["standards_hand"] = True
            d["standards"] = sorted({int(x) for x in (e.get("standards") or []) if str(x).strip() in ("1", "2", "3", "4")})
        # Ben (17.12.2026): Zeiten aller Jahre der TNC-Kalkulation (nur zur Ansicht)
        kj = e.get("kalk_jahre")
        if isinstance(kj, list):
            d["kalk_jahre"] = [{"jahr": str(x.get("jahr") or ""), "audit_h": _zahl_oder_0(x.get("audit_h")),
                                "vn_h": _zahl_oder_0(x.get("vn_h"))} for x in kj if isinstance(x, dict) and x.get("jahr")]
        out.append(d)
    return out


def anzeige(s: dict) -> str:
    ort = " ".join(filter(None, [s.get("plz"), s.get("ort")]))
    return ", ".join(filter(None, [s.get("name"), s.get("strasse"), ort]))


# Ben (20.12.2026): In der Spalte „Standort“ steht im ganzen Auditmanager die Anschrift (nicht die Firmierung),
# schon umbrochen für eine Spaltenbreite von 20 Zeichen – z. B. „Im Tal 2\n78176 Blumberg“.
SPALTENBREITE = 20


def umbrechen(text, breite: int = SPALTENBREITE) -> str:
    """Zeilenumbruch nach Wörtern auf höchstens breite Zeichen; vorhandene Umbrüche bleiben, zu lange Wörter werden
    geteilt."""
    import textwrap
    out = []
    for teil in str(text or "").replace("\r", "").split("\n"):
        teil = " ".join(teil.split())
        if teil:
            out.extend(textwrap.wrap(teil, breite, break_long_words=True, break_on_hyphens=True))
    return "\n".join(out)


def adresse(s: dict) -> str:
    """Anschrift eines Standorts: Straße und PLZ Ort (ohne Firmierung); fehlt sie, der Name."""
    teile = [str(s.get("strasse") or "").strip(), " ".join(filter(None, [str(s.get("plz") or "").strip(),
                                                                         str(s.get("ort") or "").strip()]))]
    land = str(s.get("land") or "").strip()
    if land and _n(land) not in ("deutschland", "germany", "de", "d", "brd"):
        teile.append(land)
    return ", ".join(t for t in teile if t) or str(s.get("name") or "").strip()


def adresse_umbrochen(s: dict, breite: int = SPALTENBREITE) -> str:
    """Anschrift für die Spalte „Standort“: jede Angabe (Straße, PLZ Ort, Land) auf eigener Zeile, je Zeile höchstens
    breite Zeichen."""
    return umbrechen(adresse(s).replace(", ", "\n"), breite)


def sitz(sd: dict) -> dict:
    st = liste(sd)
    return st[0] if st else {**{k: str(sd.get(f) or "").strip() for k, f in SITZ.items()}, "zentrale": True}


def adressen(sd: dict) -> list[dict]:
    """Alle Standorte (Sitz zuerst) mit umbrochener Anschrift – für die Auswahl in der Auditplanung."""
    st = fuer_dokumente(sd) or [sitz(sd)]
    return [{"name": str(s.get("name") or "").strip(), "adresse": adresse_umbrochen(s), "az": str(s.get("az") or "").strip(),
             "ort": str(s.get("ort") or "").strip(), "zentrale": bool(s.get("zentrale"))} for s in st]


def standort_zu(sd: dict, wert) -> dict | None:
    """Welcher Standort ist gemeint? wert = Anschrift (auch umbrochen), Name oder „AZ-Ort“."""
    w = _n(wert)
    if not w:
        return None
    st = fuer_dokumente(sd) or [sitz(sd)]
    for pruef in (lambda s: _n(adresse(s)) == w or _n(adresse_umbrochen(s)) == w,
                  lambda s: _n(s.get("name")) == w,
                  lambda s: bool(_n(s.get("strasse"))) and _n(s.get("strasse")) in w and _n(s.get("plz") or s.get("ort")) in w,
                  lambda s: bool(s.get("az")) and w.startswith(_n(s.get("az")))):
        t = next((s for s in st if pruef(s)), None)
        if t:
            return t
    return None


def _n(t) -> str:
    return re.sub(r"[^a-z0-9äöüß]", "", re.sub(r"str(\.|asse|aße)", "str", str(t or "").lower()))


SITZ = {"name": "Organisation", "strasse": "Strasse", "plz": "PLZ", "ort": "Ort", "land": "Land"}


def _hat_adresse(x) -> bool:
    return any(str(x.get(k) or "").strip() for k in ("name", "strasse", "plz", "ort"))


def ordnen(st: list[dict], sd: dict) -> list[dict]:
    """Ben, 14.12.2026: Die Liste im Stammdatenblatt enthält die zusätzlichen Standorte; der Sitz der Organisation
    (Abschnitt „Stammdaten der Organisation“) steht immer vorn als Zentrale – Firmierung und Anschrift kommen von dort,
    Zeiten/Personen bleiben in der Liste. Als Sitz gilt ein Eintrag mit der Anschrift des Sitzes, sonst einer mit gleicher
    Firmierung ohne abweichenden Ort, sonst ein als Zentrale markierter Eintrag ohne eigene abweichende Anschrift. Ein
    früher als Zentrale markierter Standort mit anderer Anschrift (z. B. Hamburg statt Rendsburg) bleibt als zusätzlicher
    Standort erhalten – seine Anschrift wird nicht durch die des Sitzes ersetzt."""
    if not st:
        return []
    org = {k: str(sd.get(f) or "").strip() for k, f in SITZ.items()}
    org_ort = _n(org["plz"] or org["ort"])

    def gleiche_adresse(x):
        return bool(org["strasse"]) and _n(x.get("strasse")) == _n(org["strasse"]) and _n(x.get("plz") or x.get("ort")) == org_ort

    def ort_passt(x):  # kein eigener oder derselbe Ort wie der Sitz
        eigen = _n(x.get("plz") or x.get("ort"))
        return not eigen or not org_ort or eigen == org_ort or _n(x.get("ort")) == _n(org["ort"])

    def strasse_passt(x):  # Ben (20.12.2026, METZ CONNECT): gleiche Firmierung am selben Ort, aber andere Straße = eigener Standort
        return not _n(x.get("strasse")) or not _n(org["strasse"]) or _n(x.get("strasse")) == _n(org["strasse"])

    def gleicher_name(x):
        return bool(org["name"]) and _n(x.get("name")) == _n(org["name"]) and ort_passt(x) and strasse_passt(x)

    def zentrale_ohne_eigene_adresse(x):  # markierte Zentrale am Ort des Sitzes (oder ohne Ort)
        return bool(x.get("zentrale")) and ort_passt(x) and strasse_passt(x)

    i = None
    for pruefung in (gleiche_adresse, gleicher_name, zentrale_ohne_eigene_adresse):
        i = next((j for j, x in enumerate(st) if pruefung(x)), None)
        if i is not None:
            break
    sitz = dict(st[i]) if i is not None else {k: (False if k in BOOL else "") for k in ATTRS}
    rest = [dict(x, zentrale=False) for j, x in enumerate(st) if j != i]
    sitz["zentrale"] = True
    for k, v in org.items():
        if v:
            sitz[k] = v
    return [sitz] + rest


def liste(sd: dict) -> list[dict]:
    return ordnen(bereinigen(sd.get("Standorte")), sd)


def fuer_dokumente(sd: dict) -> list[dict]:
    """Standorte für die Dokumente: Sitz + zusätzliche Standorte mit Angaben (leere, nur angelegte Zeilen der Liste
    erzeugen keine leere Zeile/Karteikarte)."""
    return [s for s in liste(sd) if s.get("zentrale") or _hat_adresse(s)]


def ableitungen(sd: dict) -> dict:
    """Werte in Stammdatenfeldern, die aus der Standortliste entstehen (nur bei vorhandener Liste)."""
    st = fuer_dokumente(sd)
    if not st:
        return {}
    return {"Standort": anzeige(st[0]), "Vorgabe_nStandorte": str(len(st))}


def zeilen_cfg(c: dict) -> dict:
    return c.get("standort_zeilen", {"anker": "Standort", "felder": {
        "Standort": "anzeige", "TextDate1": "von", "TextDate2": "bis",
        "StandortPersonen": "personen", "StandortDauer": "dauer"},
        "spalten": {"3": "StandortPersonen", "4": "StandortDauer", "5": "StandortDauer1", "6": "StandortDauer2",
                    "7": "StandortDauer3", "8": "StandortDauer4"}})


def _num(v) -> float | None:
    t = str(v or "").strip().replace(" ", "")
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def zeitwerte(sd: dict) -> dict:
    """Tabelle „Auditdaten an den festgelegten Standorten“ (A00F200): Dauer je Standard (ohne Stufe 1), V/N und Summen
    aus den Zeiten der Beauftragung im Stammdatenblatt (Stunden; bei Einheit „Tage“ geteilt durch 8)."""
    audit = {i: _num(sd.get(f"Beauftragt_Audit{i}")) for i in range(1, 5)}
    vn = {i: _num(sd.get(f"Beauftragt_VN{i}")) for i in range(1, 5)}
    s1 = {i: _num(sd.get(f"Beauftragt_S1{i}")) for i in range(1, 5)}
    aktiv = [i for i in range(1, 5) if str(sd.get(f"Standard{i}") or "").strip() not in ("", "---")]
    if not any(audit[i] is not None or vn[i] is not None or s1[i] is not None for i in aktiv):
        return {}
    teiler = 8.0 if str(sd.get("ZeitEinheit") or "").strip().lower().startswith("tag") else 1.0
    fmt = lambda x: f"{x / teiler:.2f}".replace(".", ",")
    out = {}
    s_audit = s_vn = 0.0
    for i in range(1, 5):
        a_i = (audit[i] or 0.0) if i in aktiv else 0.0
        v_i = (vn[i] or 0.0) if i in aktiv else 0.0
        out[f"SumVNTage{i}"] = fmt(v_i)
        out[f"SumTage{i}"] = fmt(a_i + v_i)
        out[f"StandortDauer{i}"] = fmt(a_i)
        s_audit += a_i
        s_vn += v_i
    out["SumVNTage"] = fmt(s_vn)
    out["SumTage"] = fmt(s_audit + s_vn)
    # Details Stufe 1 und Zusammenfassung des Audits
    s_s1 = 0.0
    for i in range(1, 5):
        w = (s1[i] or 0.0) if i in aktiv else 0.0
        out[f"DauerStd{i}Stufe1"] = fmt(w)
        s_s1 += w
    out["DauerStufe1"] = out["Dauer_Stufe1"] = fmt(s_s1)
    out["DauerVorOrt"] = fmt(s_audit)
    out["DauerGesamt"] = fmt(s_s1 + s_audit + s_vn)
    st = fuer_dokumente(sd)
    verteilt = any(_num(x.get(f"dauer{i}")) is not None for x in st for i in range(1, 5)) or (
        len(st) > 1 and any(_num(x.get("dauer")) is not None for x in st))
    if len(st) <= 1 and not verteilt:
        eigene = _num(st[0].get("dauer")) if st else None
        out["StandortDauer"] = fmt(eigene if eigene is not None else s_audit)
        pers = (st[0].get("personen") if st else "") or sd.get("Mitarbeiter") or ""
        if str(pers).strip():
            out["StandortPersonen"] = str(pers).strip()
        return out
    # Zeiten je Standort aus der Verteilung im Stammdatenblatt (Standortliste); unten bleiben die Gesamtsummen
    for k in range(1, 5):
        out.pop(f"StandortDauer{k}", None)
    for n, x in enumerate(st, 1):
        suf = "" if n == 1 else f"_{n}"
        teile = {i: _num(x.get(f"dauer{i}")) for i in aktiv}
        if any(v is not None for v in teile.values()):
            for i in range(1, 5):
                out[f"StandortDauer{i}{suf}"] = fmt(teile.get(i) or 0.0)
            out[f"StandortDauer{suf}"] = fmt(sum(v or 0.0 for v in teile.values()))
        elif _num(x.get("dauer")) is not None:
            out[f"StandortDauer{suf}"] = fmt(_num(x.get("dauer")))
        elif verteilt:  # Standort ohne verteilte Zeit: 0 statt leerer Felder
            for i in range(1, 5):
                out[f"StandortDauer{i}{suf}"] = fmt(0.0)
            out[f"StandortDauer{suf}"] = fmt(0.0)
        if str(x.get("personen") or "").strip():
            out[f"StandortPersonen{suf}"] = str(x["personen"]).strip()
    return out


def feldwerte(sd: dict, c: dict) -> dict:
    """Werte der Standort-Felder in den Dokumenten (Zeilen 1..n, Liste, Anzahl, Zeiten)."""
    vals = _feldwerte(sd, c)
    for k, v in zeitwerte(sd).items():
        vals[k] = v
    return vals


def _feldwerte(sd: dict, c: dict) -> dict:
    st = fuer_dokumente(sd)
    if not st:
        # Ohne Standortliste: nur die Organisation selbst (statt „### Undefined“ aus der Vorlage)
        if sd.get("Standort"):
            return {"Standortliste": sd["Standort"]}
        org = {"name": sd.get("Organisation"), "strasse": sd.get("Strasse"), "plz": sd.get("PLZ"), "ort": sd.get("Ort")}
        return {"Standortliste": anzeige(org)} if org["name"] else {}
    zc = zeilen_cfg(c)
    vals = {"Standortliste": "; ".join(anzeige(s) for s in st), "nSites": str(len(st))}
    for i, s in enumerate(st, 1):
        for feld, attr in zc["felder"].items():
            if i == 1 and feld == zc["anker"]:
                continue  # Feld „Standort“ selbst ist ein Stammdatenfeld (wird abgeleitet)
            v = anzeige(s) if attr == "anzeige" else s.get(attr, "")
            if attr == "von" and not v:
                v = sd.get("Von", "")  # ohne eigenes Datum: Zeitraum des Audits
            if attr == "bis" and not v:
                v = sd.get("Bis", "")
            vals[feld if i == 1 else f"{feld}_{i}"] = v
    return vals


def feldtyp(name: str) -> str:
    base = SUFFIX.match(name).group(1) if SUFFIX.match(name) else name
    if base in ("TextDate1", "TextDate2"):
        return "datum"
    if base in ("StandortPersonen", "StandortDauer", "nSites") or re.fullmatch(r"(StandortDauer|SumVNTage|SumTage)\d?|DauerStd\dStufe1|DauerStufe1|Dauer_Stufe1|DauerVorOrt|DauerGesamt", base):
        return "zahl"
    return "text"


# ------------------------------------------------------------------ Zeilen in A00F200

def _row_of(el):
    for a in el.iterancestors():
        if a.tag == W("w:tr"):
            return a
    return None


def _ff_names(tr):
    out = []
    for fc in tr.iter(W("w:fldChar")):
        ffd = fc.find(W("w:ffData"))
        if ffd is not None:
            n = ffd.find(W("w:name"))
            out.append((ffd, n))
    return out


def zeilen_anpassen(wd, anzahl: int, c: dict) -> str | None:
    """Passt die Zahl der Standortzeilen an. Rückgabe: Beschreibung der Änderung oder None."""
    zc = zeilen_cfg(c)
    anker = zc["anker"]
    ffs = wd.formfields.get(anker)
    if not ffs or anzahl < 1:
        return None
    tr0 = _row_of(ffs[0].begin_run)
    if tr0 is None:
        return None
    changed = []
    # unbenannte Felder der Musterzeile benennen (Personen, Dauer)
    cells = [x for x in tr0 if x.tag == W("w:tc")]
    for col, name in zc.get("spalten", {}).items():
        col = int(col)
        if col < len(cells):
            for ffd, n in _ff_names(cells[col]):
                if n is None:
                    n = ffd.makeelement(W("w:name"), {})
                    ffd.insert(0, n)
                if not n.get(W("w:val")):
                    n.set(W("w:val"), name)
                    changed.append(name)
                break
    # vorhandene Kopien finden
    kopien = {}
    tr = tr0.getnext()
    while tr is not None and tr.tag == W("w:tr"):
        k = None
        for ffd, n in _ff_names(tr):
            m = SUFFIX.match(n.get(W("w:val")) or "") if n is not None else None
            if m and m.group(1) == anker:
                k = int(m.group(2))
        if k is None:
            break
        kopien[k] = tr
        tr = tr.getnext()
    for k, tr_k in kopien.items():  # ältere Kopien: unbenannte Spalten nachbenennen
        cells_k = [x for x in tr_k if x.tag == W("w:tc")]
        for col, name in zc.get("spalten", {}).items():
            col = int(col)
            if col < len(cells_k):
                for ffd, n in _ff_names(cells_k[col]):
                    if n is None:
                        n = ffd.makeelement(W("w:name"), {})
                        ffd.insert(0, n)
                    if not n.get(W("w:val")):
                        n.set(W("w:val"), f"{name}_{k}")
                        changed.append(f"{name}_{k}")
                    break
    soll = set(range(2, anzahl + 1))
    for k in sorted(set(kopien) - soll):
        kopien[k].getparent().remove(kopien[k])
        changed.append(f"Zeile Standort {k} entfernt")
    last = tr0
    for k in range(2, anzahl + 1):
        if k in kopien:
            last = kopien[k]
            continue
        neu = copy.deepcopy(tr0)
        for b in list(neu.iter(W("w:bookmarkStart"))) + list(neu.iter(W("w:bookmarkEnd"))):
            b.getparent().remove(b)
        for ffd, n in _ff_names(neu):
            if n is not None and n.get(W("w:val")):
                n.set(W("w:val"), f"{n.get(W('w:val'))}_{k}")
        # Feldergebnisse leeren (werden anschließend befüllt)
        for cf in wordsync.scan_complex_fields(neu):
            if cf.kind == "text":
                cf.set_text("")
        last.addnext(neu)
        last = neu
        changed.append(f"Zeile Standort {k} ergänzt")
    if not changed:
        return None
    wd._scan()
    rows = [x for x in changed if x.startswith("Zeile")]
    return "Standortzeilen: " + ", ".join(rows) if rows else "Standortzeile: Felder benannt"


# ------------------------------------------------------------------ Karteikarten in A00F261

def _txt(tc) -> str:
    return "".join(t.text or "" for t in tc.iter(W("w:t"))).replace(" ", " ").strip()


def karten(wd) -> list:
    out = []
    for tbl in wd.doc.element.body.iter(W("w:tbl")):
        trs = tbl.findall(W("w:tr"))
        if len(trs) < 5:
            continue
        tcs = trs[0].findall(W("w:tc"))
        if tcs and _txt(tcs[0]).rstrip(":").lower().startswith("standort-nr"):
            out.append(tbl)
    return out


def _zelle(tbl, r):
    tcs = tbl.findall(W("w:tr"))[r].findall(W("w:tc"))
    return tcs[1] if len(tcs) > 1 else None


def karte_lesen(tbl) -> list[str]:
    return [_txt(_zelle(tbl, r)) if _zelle(tbl, r) is not None else "" for r in range(1, 5)]


def karte_soll(s: dict | None) -> list[str]:
    if not s:
        return ["", "", "", ""]
    return [s.get("name", ""), s.get("strasse", ""), " ".join(filter(None, [s.get("plz"), s.get("ort")])), s.get("land", "")]


def karte_schreiben(tbl, werte: list[str]) -> None:
    from .bericht import _set_cell
    for r, v in enumerate(werte, 1):
        tc = _zelle(tbl, r)
        if tc is not None:
            _set_cell(tc, v)


def _x_zellen(tbl) -> list:
    """Zellen der Zusatzangaben einer Karte in der Reihenfolge von KARTE_X (None, wenn die Karte anders aufgebaut ist)."""
    trs = tbl.findall(W("w:tr"))
    def tc(r, i):
        if r >= len(trs):
            return None
        tcs = trs[r].findall(W("w:tc"))
        return tcs[i] if i < len(tcs) else None
    out = [tc(0, 3)]
    for k in range(3):
        r = 5 + 2 * k
        out += [tc(r, 1), tc(r, 2), tc(r, 3), tc(r, 4), tc(r + 1, 0)]
    return out


def karte_x_lesen(tbl) -> list[str]:
    return [_txt(z) if z is not None else "" for z in _x_zellen(tbl)]


def karte_x_soll(s: dict | None, cur: list[str], tbl=None) -> list[str]:
    """Sollwerte der Zusatzangaben. Leere Angaben in der App lassen den Wert in Word stehen (z. B. „Deutsch“ aus der
    Vorlage oder eine in Word eingetragene Registriernummer); ohne Standort gilt die leere Karte der Vorlage.
    Zellen, die es in der Karte nicht gibt (anders aufgebaute Vorlage), bleiben leer."""
    da = [z is not None for z in _x_zellen(tbl)] if tbl is not None else [True] * len(KARTE_X)
    if not s:
        soll = [KARTE_X_VORGABE.get(a, "") for a in KARTE_X]
    else:
        soll = [str(s.get(a) or "").strip() or (cur[j] if j < len(cur) else "") for j, a in enumerate(KARTE_X)]
    return [v if d else "" for v, d in zip(soll, da)]


def karte_x_leer(cur: list[str]) -> bool:
    return all(c in ("", KARTE_X_VORGABE.get(a, "")) for a, c in zip(KARTE_X, cur))


def karte_x_schreiben(tbl, werte: list[str]) -> None:
    from .bericht import _set_cell
    for z, v in zip(_x_zellen(tbl), werte):
        if z is not None:
            _set_cell(z, v)


KARTE_ADR = ("name", "strasse", "plzort", "land")
KARTE_LABEL = {"name": "Firmierung", "strasse": "Straße", "plzort": "PLZ Ort", "land": "Land", "zertnr": "Zertifikat-Registr.-Nr.",
               "sprache1": "Sprache 1", "pdf1": "Sprache 1 – PDF", "a3_1": "Sprache 1 – Papier A3", "a4_1": "Sprache 1 – Papier A4",
               "scope1": "Geltungsbereich Sprache 1", "sprache2": "Sprache 2", "pdf2": "Sprache 2 – PDF", "a3_2": "Sprache 2 – Papier A3",
               "a4_2": "Sprache 2 – Papier A4", "scope2": "Geltungsbereich Sprache 2", "sprache3": "Sprache 3", "pdf3": "Sprache 3 – PDF",
               "a3_3": "Sprache 3 – Papier A3", "a4_3": "Sprache 3 – Papier A4", "scope3": "Geltungsbereich Sprache 3"}
KARTE_FELD = re.compile(r"^Karte(\d+)_(\w+)$")


def karten_zellen(wd) -> list[tuple[str, object]]:
    """Alle ausfüllbaren Zellen der Karteikarten als (Name, Zelle); Name „Karte<k>_<Angabe>“ (Ben, 14.12.2026:
    die Karten sollen in der Dokumentansicht vollständig ausfüllbar sein)."""
    out = []
    for k, tbl in enumerate(karten(wd), 1):
        for r, attr in enumerate(KARTE_ADR, 1):
            tc = _zelle(tbl, r)
            if tc is not None:
                out.append((f"Karte{k}_{attr}", tc))
        for attr, tc in zip(KARTE_X, _x_zellen(tbl)):
            if tc is not None:
                out.append((f"Karte{k}_{attr}", tc))
    return out


def plz_ort(v: str) -> tuple[str, str]:
    m = re.match(r"^\s*([A-Z]{0,3}-?\d{3,6})\s+(.*)$", str(v or ""))
    return (m.group(1), m.group(2).strip()) if m else ("", str(v or "").strip())


def karte_setzen(sd: dict, k: int, attr: str, wert: str, si: int | None = None) -> list[dict]:
    """Eingabe in einer Karte k (1 = erster Standort außer der Zentrale) auf die Standortliste übertragen.
    si: Zertifikatsbestellung je Standard – dort zeigen die Karten nur die für Standard si relevanten Standorte
    (weitere(sd, si)); ein neuer Standort gilt dann nur für diesen Standard.
    Rückgabe: neue Standortliste für das Stammdatenblatt."""
    li = liste(sd)
    idx = [j for j, s in enumerate(li) if not s.get("zentrale") and _hat_adresse(s) and (si is None or relevant_fuer(s, si))]
    wert = str(wert if not isinstance(wert, bool) else ("x" if wert else "")).strip()
    if k <= len(idx):
        s = li[idx[k - 1]]
    elif k == len(idx) + 1 and attr in KARTE_ADR:   # nächste leere Karte: neuer Standort
        s = {a: (False if a in BOOL else "") for a in ATTRS}
        if si:
            s.update(standards_hand=True, standards=[int(si)])
        li.append(s)
    else:
        raise ValueError("Bitte zuerst Firmierung und Anschrift dieses Standorts eintragen (bzw. die Karte davor ausfüllen).")
    if attr == "plzort":
        s["plz"], s["ort"] = plz_ort(wert)
    elif attr in ATTRS and attr not in BOOL:
        s[attr] = wert
    else:
        raise ValueError(f"Unbekannte Angabe: {attr}")
    return li


def karten_ergaenzen(wd, anzahl: int) -> int:
    """Hängt Karteikarten an, bis mindestens 'anzahl' vorhanden sind. Rückgabe: Zahl neuer Karten."""
    ks = karten(wd)
    if not ks:
        return 0
    neu = 0
    while len(ks) < anzahl:
        last = ks[-1]
        kopie = copy.deepcopy(last)
        karte_schreiben(kopie, ["", "", "", ""])
        karte_x_schreiben(kopie, karte_x_soll(None, [], kopie))
        nr = _zelle(kopie, 0)
        if nr is not None:
            from .bericht import _set_cell
            _set_cell(nr, str(len(ks) + 1))
        sep = last.makeelement(W("w:p"), {})
        last.addnext(sep)
        sep.addnext(kopie)
        ks.append(kopie)
        neu += 1
    return neu


def relevant_fuer(s: dict, i: int) -> bool:
    """Ist der Standort für Standard i relevant (Zertifikatsbestellung, Anzahl Standorte)? Der Sitz immer.
    Bens Haken gelten vor der Vorbelegung: Stunden für Standard i eingetragen; ohne Stunden für irgendeinen Standard
    gilt der Standort für alle (Ben, 17.12.2026)."""
    if s.get("zentrale"):
        return True
    if s.get("standards_hand"):
        return int(i) in (s.get("standards") or [])
    h = {k: _zahl_oder_0(s.get(f"dauer{k}")) for k in range(1, 5)}
    return h[int(i)] > 0 if any(h.values()) else True


def weitere(sd: dict, si: int | None = None) -> list[dict]:
    """Standorte für die Karteikarten: alle außer der Zentrale; mit si nur die für Standard si relevanten."""
    return [s for s in fuer_dokumente(sd) if not s.get("zentrale") and (si is None or relevant_fuer(s, si))]


def anzahl_je_standard(sd: dict) -> dict:
    """nStandorte{i} je aktivem Standard: Sitz + relevante weitere Standorte."""
    st = fuer_dokumente(sd)
    if not st:
        return {}
    out = {}
    for i in range(1, 5):
        v = str(sd.get(f"Standard{i}") or "").strip()
        if not v or re.fullmatch(r"[-–—.\s]*", v):
            continue
        out[f"nStandorte{i}"] = str(sum(1 for s in st if relevant_fuer(s, i)))
    return out
