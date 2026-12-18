"""DQS: Managementsystem und seine Prozesse (Ben, 15.12.2026).

Der DQS Audit-Manager exportiert/importiert je Audit eine Tabelle „Prozesse_<AZ>_<Datum>.xlsx“ (Blatt „Prozesse“: Nr.,
Prozess, Neu, Standard, Referenz, Eigner/Verantwortlicher, Referenzdokumente, Relevante Anforderungen; dazu das Blatt
„Prozess KPIs“). Die Datei lässt sich mit openpyxl nicht öffnen (ungültige Datenüberprüfung) – gelesen und gefüllt wird
per XML wie beim Auditzeitplan.

- Ben: oben Haken für ISO 27001, § 11 Abs. 1a und § 11 Abs. 1b EnWG.
- Abgelegte Prozess-Tabellen werden konsolidiert: in den Vorlagen steht jedes Thema doppelt (einmal 27001, einmal
  1a/1b); in der Import/Export-Tabelle steht jeder Prozess genau einmal.
- Referenz wie in der Auditplanung: Zeile 1 Controls ISO 27001:2022, Absatz, Zeile 2 die zugehörigen ISO 27019-Controls,
  Absatz, Zeile 3 die Punkte des IT-Sicherheitskatalogs (nur bei 1a/1b). Je Zeile Kapitelnummern mit „;“ getrennt.
- Vollständigkeit: bei 27001 alle Kapitel 4–10 und Controls aus Anhang A; bei 1a/1b zusätzlich alle ISO 27019-Controls und
  Katalogpunkte der Themenliste. Fehlendes kommt in den Prozess des passenden Themas der Auditplanung (sonst neuer
  Prozess mit dem Namen des Themas, „Neu“ = Ja).
Zuordnung der 27019-Controls und Katalogpunkte über die Themenliste (Regel von Claude, Ben noch nicht bestätigt).
"""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from . import audits, config, db, dqs_bestellung, dqs_prozessmodell, dqs_zeitplan, normkatalog, planung, wordsync

KIND = "dqsprozesse"        # abgelegte Prozess-Tabellen (je Datei)
KIND_STAND = "msprozesse"   # Stand im Reiter (Haken, Prozessliste)
BLATT = "Prozesse"
KOPF = ["Nr.", "Prozess", "Neu", "Standard", "Referenz", "Eigner/Verantwortlicher",
        "Referenzdokumente (Verfahren, Prozesse, Beschreibungen usw.)",
        "Relevante gesetzliche oder sonstige Anforderungen (falls zutreffend), Genehmigungen usw."]
HAKEN = ("iso27001", "1a", "1b")
# Ben (15.12.2026): Kennungen aus den DQS-Tabellen bleiben (K1–K4, P1–P18); selbst ergänzte Prozesse bekommen eine
# eigene Kennung „E.01“, „E.02“ … (ergänzt)
EIGEN = "E."
STANDARD_NAME = {"iso27001": "ISO/IEC 27001:2022", "1a": planung.SPALTEN_TITEL["ITSiKat 1a"],
                 "1b": planung.SPALTEN_TITEL["ITSiKat 1b"]}
HAKEN_TEXT = {"iso27001": "ISO/IEC 27001:2022", "1a": "§ 11 Abs. 1a EnWG", "1b": "§ 11 Abs. 1b EnWG"}


# ------------------------------------------------------------------ Kennungen

def norm_id(c: str) -> str:
    """„A.5.01“ → „A.5.1“, „5.01“ (Anhang-Nummer ohne A.) bleibt Kapitel."""
    c = str(c or "").strip().rstrip(".")
    c = re.sub(r"\s+", "", c)
    return re.sub(r"(?<=\.)0+(\d)", r"\1", c)


def dqs_id(c: str) -> str:
    """Schreibweise der DQS: Anhang-A-Controls zweistellig („A.5.01“), Kapitel unverändert („4.1“)."""
    m = re.fullmatch(r"(A\.\d+)\.(\d+)", c)
    return f"{m.group(1)}.{int(m.group(2)):02d}" if m else c


def _sortiert(werte) -> list[str]:
    return sorted(dict.fromkeys(werte), key=planung._control_schluessel)


# Kapitel 4–10 der ISO/IEC 27001:2022 (nur Nummern)
KAPITEL = ["4.1", "4.2", "4.3", "4.4", "5.1", "5.2", "5.3", "6.1", "6.2", "6.3", "7.1", "7.2", "7.3", "7.4", "7.5",
           "8.1", "8.2", "8.3", "9.1", "9.2", "9.3", "10.1", "10.2"]


def iso27001_alle() -> list[str]:
    return _sortiert(KAPITEL + [c for c in normkatalog.ANHANG_A if re.fullmatch(r"A\.\d+\.\d+", c)])


def _kapitel(c: str) -> str:
    return c.rsplit(".", 1)[0] if c.startswith("A.") else c.split(".")[0] + "."


def _katalog():
    """Fachliche Themen mit ihren Controls je Spalte (ISO 27001, ISO 27019, ITSiKat)."""
    out = []
    for t in planung.themen():
        if t.get("art") == "ablauf":
            continue
        n = t.get("norm") or {}
        out.append({"thema": t["thema"], "iso27001": [norm_id(x) for x in n.get("ISO 27001") or []],
                    "iso27019": [norm_id(x) for x in n.get("ISO 27019") or [] if re.fullmatch(r"A\.\d+\.\d+", norm_id(x))],
                    "itsikat": [str(x).strip() for x in n.get("ITSiKat") or [] if str(x).strip()]})
    return out


def _haken_aus(text: str) -> str:
    t = str(text or "")
    if re.search(r"1\s*b\b|Absatz 1b|Abs\.\s*1b", t):
        return "1b"
    if re.search(r"1\s*a\b|Absatz 1a|Abs\.\s*1a", t):
        return "1a"
    if "27001" in t:
        return "iso27001"
    return ""


# ------------------------------------------------------------------ Lesen

def ist_prozesse(name: str, roh: bytes) -> bool:
    if Path(name).suffix.lower() not in (".xlsx", ".xlsm"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(roh)) as z:
            b = dqs_zeitplan._blaetter(z)
            if BLATT not in b:
                return False
            kopf = [str(x).strip().lower() for x in (dqs_zeitplan._zeilen(z, b[BLATT])[:1] or [[]])[0]]
    except Exception:
        return False
    return len(kopf) >= 5 and kopf[1] == "prozess" and kopf[4].startswith("referenz")


def lesen(roh: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(roh)) as z:
        b = dqs_zeitplan._blaetter(z)
        rows = dqs_zeitplan._zeilen(z, b[BLATT])
        xml = z.read(b[BLATT]).decode("utf-8", "replace")
    standards = []
    m = re.search(r'sqref="D2[^"]*"\s*>\s*<formula1>&quot;(.*?)&quot;</formula1>', xml, re.S) or \
        re.search(r'<dataValidation[^>]*sqref="D[^"]*"[^>]*>\s*<formula1>"?&quot;(.*?)&quot;', xml, re.S)
    if m:
        standards = [s.strip() for s in m.group(1).split(",") if s.strip()]
    zeilen = []
    for r in rows[1:]:
        r = [str(x).strip() if x is not None else "" for x in r] + [""] * 8
        if not r[1]:
            continue
        zeilen.append({"nr": r[0], "prozess": r[1], "neu": r[2] or "Nein", "standard": r[3],
                       "haken": _haken_aus(r[3]), "referenz": [norm_id(x) for x in re.split(r"[;\n,]", r[4]) if x.strip()],
                       "eigner": r[5], "refdok": r[6], "anforderungen": r[7]})
    return {"zeilen": zeilen, "standards": standards}


# ------------------------------------------------------------------ Stand im Reiter

def _stand(audit_id: str) -> dict:
    l = planung._items(audit_id, KIND_STAND)
    return l[0] if l else {}


def _speichern(audit_id: str, d: dict) -> None:
    daten = {k: v for k, v in d.items() if not k.startswith("_")}
    with db.tx() as con:
        alt = con.execute("SELECT id FROM items WHERE audit_id=? AND kind=?", (audit_id, KIND_STAND)).fetchone()
        if alt:
            con.execute("UPDATE items SET data=?, updated_at=? WHERE id=? AND audit_id=?", (db.j(daten), db.now(), alt["id"], audit_id))
        else:
            con.execute("INSERT INTO items(audit_id, kind, data, position, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                        (audit_id, KIND_STAND, db.j(daten), 1, db.now(), db.now()))


def haken_vorgabe(sd: dict, dateien: list[dict]) -> dict:
    out = {k: False for k in HAKEN}
    for i in range(1, 5):
        h = _haken_aus(sd.get(f"Standard{i}"))
        if h:
            out[h] = True
    for d in dateien:
        for z in d.get("zeilen") or []:
            if z.get("haken"):
                out[z["haken"]] = True
    if not any(out.values()):
        out["iso27001"] = True
    return out


def ablegen(audit_id: str, dateien: list[dict]) -> dict:
    import base64
    neu, abgelehnt = [], []
    for f in dateien:
        name = Path(str(f.get("name") or "Prozesse.xlsx")).name
        roh = base64.b64decode(f.get("daten") or "")
        if not ist_prozesse(name, roh):
            abgelehnt.append(name)
            continue
        d = lesen(roh)
        dqs_bestellung.speichern(audit_id, name, roh, {"art": name, "zeilen": d["zeilen"], "standards": d["standards"]},
                                 kind=KIND, schluessel="art", titel="DQS-Prozesse (Excel)")
        neu.append({"datei": name, "prozesse": len(d["zeilen"])})
    st = _stand(audit_id)
    if neu:   # neue Quelle: Prozessliste neu konsolidieren (eigene Angaben zu gleichnamigen Prozessen bleiben)
        st.pop("prozesse_basis", None)
        _speichern(audit_id, st)
    return {"neu": neu, "abgelehnt": abgelehnt}


# ------------------------------------------------------------------ Konsolidieren

def _schluessel(name: str) -> str:
    return re.sub(r"[^a-z0-9äöüß]+", " ", str(name or "").lower()).strip()


def _variante(z: dict, datei: dict | None = None) -> str:
    """§ 11 Abs. 1a / 1b, für die eine Zeile gilt (Spalte „Anforderungen“, sonst Dateiname)."""
    v = _haken_aus(z.get("anforderungen"))
    if v in ("1a", "1b"):
        return v
    v = _haken_aus(re.sub(r"[_\-]+", " ", str((datei or {}).get("art") or (datei or {}).get("datei") or "")))
    return v if v in ("1a", "1b") else ""


def _kern(nr: str) -> bool:
    """Kern- und Prozess-Kennungen der DQS-Tabellen (K01…, P01…) gelten für jede Variante."""
    return bool(re.fullmatch(r"[KP]\.?\s*\d+", str(nr or "").strip(), re.I))


def konsolidieren(dateien: list[dict], haken: dict | None = None) -> list[dict]:
    """Prozesse aller abgelegten Tabellen, jeder Prozess genau einmal (Referenzen vereinigt).

    Zeilen einer Variante (§ 11 Abs. 1a/1b), die nicht angehakt ist: Sonderzeilen (z. B. „S1“, „EA“)
    entfallen, bei K/P-Prozessen zählen nur die Referenzen, Texte kommen aus der angehakten Variante."""
    haken = haken or {}
    sikat = haken.get("1a") or haken.get("1b")
    out: dict[str, dict] = {}
    for d in dateien:
        for z in d.get("zeilen") or []:
            v = _variante(z, d)
            fremd = bool(v) and not haken.get(v)
            if fremd and not _kern(z.get("nr")):
                continue
            k = _schluessel(z["prozess"])
            p = out.setdefault(k, {"prozess": z["prozess"], "nr": z.get("nr") or "", "neu": z.get("neu") or "Nein",
                                   "eigner": "", "refdok": "", "anforderungen": "", "controls": [], "quelle": "datei"})
            if not p["nr"] and z.get("nr"):
                p["nr"] = z["nr"]
            for c in z.get("referenz") or []:
                if c not in p["controls"]:
                    p["controls"].append(c)
            for f in ("eigner", "refdok", "anforderungen"):
                if not z.get(f) or z[f] in p[f]:
                    continue
                if fremd and (sikat or p[f]):   # Text der nicht gewählten Variante nur, wenn sonst nichts da ist
                    continue
                if f == "anforderungen" and v and p.get("_text_fremd"):
                    p[f] = ""
                p[f] = (p[f] + "\n" + z[f]).strip()
                if f == "anforderungen":
                    p["_text_fremd"] = fremd
            if z.get("neu") == "Nein":
                p["neu"] = "Nein"
    for p in out.values():
        p.pop("_text_fremd", None)
    return list(out.values())


def _bestes_thema(p: dict, kat: list[dict]) -> dict | None:
    k = _schluessel(p["prozess"])
    for t in kat:
        if _schluessel(t["thema"]) == k:
            return t
    beste, wert = None, 0
    s = set(p.get("iso27001") or [])
    for t in kat:
        n = len(s & set(t["iso27001"]))
        if n > wert:
            beste, wert = t, n
    return beste


def aufbauen(audit_id: str) -> dict:
    """Prozessliste mit Referenzen je Haken und Prüfung auf Vollständigkeit."""
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    dateien = dqs_bestellung.liste(audit_id, KIND)
    st = _stand(audit_id)
    haken = st.get("haken") or haken_vorgabe(sd, dateien)
    eigen = {_schluessel(p.get("prozess")): p for p in st.get("eigene") or []}   # Angaben von Ben je Prozess
    weg = set(st.get("entfernt") or [])
    kat = _katalog()
    alle27001 = set(iso27001_alle())
    kat27019 = _sortiert(c for t in kat for c in t["iso27019"])
    katsikat = _sortiert(c for t in kat for c in t["itsikat"])
    sikat = haken.get("1a") or haken.get("1b")

    basis = konsolidieren(dateien, haken)
    if not basis:   # ohne abgelegte Tabelle: DQS-Prozessmodell K01–K04, P01–P14 (Ben, 18.12.2026; vorher Themenliste)
        basis = [{"prozess": name, "nr": nr, "neu": "Ja", "eigner": "", "refdok": "", "anforderungen": "",
                  "controls": list(cs), "quelle": "modell"} for nr, name, cs in dqs_prozessmodell.MODELL]
    prozesse = []
    for p in basis:
        if _schluessel(p["prozess"]) in weg:
            continue
        cs = [c for c in p["controls"]]
        # Unterabschnitte der Kapitel (z. B. 7.5.3) bleiben so stehen, wie sie in der Datei stehen
        unter = [c for c in cs if c not in alle27001 and re.fullmatch(r"(\d+\.\d+)\.\d+", c) and c.rsplit(".", 1)[0] in KAPITEL]
        p = {**p, "iso27001": [c for c in cs if c in alle27001 or c in unter], "iso27019": [], "itsikat": []}
        # Controls, die es in ISO 27001 nicht gibt (z. B. ENR-Controls), sind 27019-Controls
        p["iso27019"] = [c for c in cs if c not in alle27001 and c in kat27019]
        prozesse.append(p)
    for p in prozesse:
        t = _bestes_thema(p, kat)
        p["thema"] = t["thema"] if t else ""
        z19 = set(p["iso27019"]) | {c for c in kat27019 if c in p["iso27001"]}
        if t and _schluessel(t["thema"]) == _schluessel(p["prozess"]):
            z19 |= set(t["iso27019"])
            p["iso27001"] = _sortiert(p["iso27001"] + [c for c in t["iso27001"] if c in alle27001])
            z19 |= {c for c in t["iso27001"] if c not in alle27001 and c in kat27019}
        p["iso27019"] = _sortiert(z19)
        p["itsikat"] = _sortiert(t["itsikat"]) if t else []
    # Vollständigkeit: Fehlendes zum Prozess des passenden Themas, sonst neuer Prozess je Thema
    benoetigt = [("iso27001", sorted(alle27001, key=planung._control_schluessel))]
    if sikat:
        benoetigt += [("iso27019", kat27019), ("itsikat", katsikat)]
    ergaenzt = []
    for feld, liste in benoetigt:
        da = {c for p in prozesse for c in p[feld]}
        for c in liste:
            if c in da:
                continue
            t = next((t for t in kat if c in t[feld]), None)
            if t is None and feld == "iso27001":   # z. B. 8.2/8.3 oder 10.1: Thema mit Controls desselben Kapitels
                t = next((t for t in kat if any(_kapitel(x) == _kapitel(c) or x.startswith(_kapitel(c)) for x in t[feld])), None)
            ziel = None
            # Ben (18.12.2026): Prozesse nach dem DQS-Prozessmodell (K01–K04, P01–P14) statt nach Themen der Auditplanung
            m = dqs_prozessmodell.prozess_fuer(c) if feld == "iso27001" else \
                (dqs_prozessmodell.bester(t["iso27001"]) if t else None)
            if m:
                ziel = next((p for p in prozesse if dqs_prozessmodell.nr_norm(p.get("nr")) == m), None)
                name = dqs_prozessmodell.NR[m][0]
                if ziel is None and _schluessel(name) not in weg:
                    ziel = next((p for p in prozesse if _schluessel(p["prozess"]) == _schluessel(name)), None)
                    if ziel is None:
                        ziel = {"prozess": name, "nr": m, "neu": "Ja", "eigner": "", "refdok": "", "anforderungen": "",
                                "iso27001": [], "iso27019": [], "itsikat": [], "thema": "", "quelle": "modell"}
                        prozesse.append(ziel)
            if ziel is None and t:
                ziel = next((p for p in prozesse if p.get("thema") == t["thema"]), None)
                if ziel is None and _schluessel(t["thema"]) not in weg:
                    ziel = {"prozess": t["thema"], "nr": "", "neu": "Ja", "eigner": "", "refdok": "", "anforderungen": "",
                            "iso27001": [], "iso27019": [], "itsikat": [], "thema": t["thema"], "quelle": "ergaenzt"}
                    prozesse.append(ziel)
            if ziel is None:
                ziel = next((p for p in prozesse if p.get("quelle") == "weitere"), None)
                if ziel is None:
                    ziel = {"prozess": "Weitere Anforderungen des Managementsystems", "nr": "", "neu": "Ja", "eigner": "",
                            "refdok": "", "anforderungen": "", "iso27001": [], "iso27019": [], "itsikat": [], "thema": "",
                            "quelle": "weitere"}
                    prozesse.append(ziel)
            ziel[feld] = _sortiert(ziel[feld] + [c])
            ergaenzt.append((feld, c, ziel["prozess"]))
    # Nummern, eigene Angaben, Referenztext
    belegt = {p["nr"] for p in prozesse if p.get("nr")}
    alt = _alte_angaben(eigen, prozesse, st, kat)
    n = 0
    for p in prozesse:
        e = eigen.get(_schluessel(p["prozess"])) or {}
        for f in ("eigner", "refdok", "anforderungen", "neu", "referenz_eigen"):
            if f in e:
                p[f] = e[f]
        for a in alt.get(dqs_prozessmodell.nr_norm(p.get("nr")), []):   # Angaben zu früheren Themen-Prozessen
            for f in ("eigner", "refdok", "anforderungen"):
                if f in e or not str(a.get(f) or "").strip():
                    continue
                if f == "eigner":
                    if not str(p.get(f) or "").strip():
                        p[f] = a[f]
                    continue
                zeilen = [z for z in str(p.get(f) or "").splitlines() if z.strip()]
                p[f] = "\n".join(zeilen + [z for z in str(a[f]).splitlines() if z.strip() and z not in zeilen])
        if not p.get("nr"):
            while True:
                n += 1
                if f"{EIGEN}{n:02d}" not in belegt:
                    break
            p["nr"] = f"{EIGEN}{n:02d}"
            belegt.add(p["nr"])
        p["referenz"] = p.get("referenz_eigen") or referenz(p, haken)
    for e in st.get("neue") or []:   # von Ben ergänzte Prozesse
        if _schluessel(e.get("prozess")) in weg or not str(e.get("prozess") or "").strip():
            continue
        p = {"prozess": e["prozess"], "nr": e.get("nr") or "", "neu": e.get("neu") or "Ja", "eigner": e.get("eigner", ""),
             "refdok": e.get("refdok", ""), "anforderungen": e.get("anforderungen", ""), "iso27001": [], "iso27019": [],
             "itsikat": [], "thema": "", "quelle": "eigen", "referenz_eigen": e.get("referenz_eigen", "")}
        if not p["nr"]:
            n += 1
            p["nr"] = f"{EIGEN}{n:02d}"
        p["referenz"] = p["referenz_eigen"]
        prozesse.append(p)
    prozesse.sort(key=_nr_schluessel)
    fehlend = {}
    for feld, liste in benoetigt:
        da = {c for p in prozesse for c in p[feld]}
        fehlend[feld] = [c for c in liste if c not in da]
    return {"haken": haken, "prozesse": prozesse, "dateien": [{"datei": d.get("datei"), "art": d.get("art"),
                                                                "prozesse": len(d.get("zeilen") or []),
                                                                "eingelesen": d.get("eingelesen")} for d in dateien],
            "standard": standard_name(haken, dateien), "ergaenzt": len(ergaenzt), "fehlend": fehlend,
            "abdeckung": {"iso27001": len(alle27001), "iso27019": len(kat27019) if sikat else 0,
                          "itsikat": len(katsikat) if sikat else 0}}


def _alte_angaben(eigen: dict, prozesse: list[dict], st: dict, kat: list[dict]) -> dict:
    """Angaben (Eigner, Referenzdokumente), die Ben zu Prozessen der früheren Themen-Liste gemacht hat
    („Zugangssteuerung“, Kennung E.xx), gehören jetzt zum passenden Prozess des DQS-Modells (Nr. → Angaben)."""
    da = {_schluessel(p["prozess"]) for p in prozesse} | {_schluessel(e.get("prozess")) for e in st.get("neue") or []}
    out: dict = {}
    for k, e in eigen.items():
        if k in da:
            continue
        t = next((t for t in kat if _schluessel(t["thema"]) == k), None)
        m = dqs_prozessmodell.bester(t["iso27001"]) if t else None
        if m is None:
            m = next((nr for nr, name, _ in dqs_prozessmodell.MODELL if _schluessel(name) == k), None)
        if m:
            out.setdefault(m, []).append(e)
    return out


def _nr_schluessel(p: dict):
    nr = str(p.get("nr") or "")
    m = re.match(r"([A-Za-z]+)\.?\s*(\d+)", nr)
    if not m:
        return (3, nr, 0)
    rang = {"K": 0, "P": 1}.get(m.group(1).upper(), 4 if nr.startswith(EIGEN) else 2)
    return (rang, m.group(1).upper(), int(m.group(2)))


def referenz(p: dict, haken: dict) -> str:
    teile = [";".join(dqs_id(c) for c in p["iso27001"])]
    if haken.get("1a") or haken.get("1b"):
        teile += [";".join(dqs_id(c) for c in p["iso27019"]), ";".join(p["itsikat"])]
    return "\n".join(t for t in teile if t)


def standard_name(haken: dict, dateien: list[dict]) -> str:
    erlaubt = [s for d in dateien for s in d.get("standards") or []]
    for k in ("1b", "1a", "iso27001"):
        if haken.get(k):
            name = STANDARD_NAME[k]
            return next((s for s in erlaubt if _haken_aus(s) == k), name)
    return STANDARD_NAME["iso27001"]


# ------------------------------------------------------------------ Bearbeiten

def aendern(audit_id: str, daten: dict) -> dict:
    st = _stand(audit_id)
    if "haken" in daten:
        st["haken"] = {k: bool((daten["haken"] or {}).get(k)) for k in HAKEN}
    if "prozess" in daten:   # Angaben zu einem Prozess: {prozess, eigner?, refdok?, anforderungen?, neu?, referenz_eigen?}
        p = daten["prozess"] or {}
        k = _schluessel(p.get("prozess"))
        neue = st.get("neue") or []
        ziel = next((e for e in neue if _schluessel(e.get("prozess")) == k), None)
        if ziel is None:
            eigene = st.setdefault("eigene", [])
            ziel = next((e for e in eigene if _schluessel(e.get("prozess")) == k), None)
            if ziel is None:
                ziel = {"prozess": p.get("prozess")}
                eigene.append(ziel)
        for f in ("eigner", "refdok", "anforderungen", "neu", "referenz_eigen"):
            if f in p:
                ziel[f] = str(p[f] or "")
    if daten.get("neu"):
        name = str(daten["neu"]).strip()
        st.setdefault("neue", []).append({"prozess": name, "neu": "Ja"})
        st["entfernt"] = [x for x in st.get("entfernt") or [] if x != _schluessel(name)]
    if daten.get("entfernen"):
        k = _schluessel(daten["entfernen"])
        st["neue"] = [e for e in st.get("neue") or [] if _schluessel(e.get("prozess")) != k]
        if k not in (st.get("entfernt") or []):
            st.setdefault("entfernt", []).append(k)
    if daten.get("wiederherstellen"):
        st["entfernt"] = []
    _speichern(audit_id, st)
    return aufbauen(audit_id)


# ------------------------------------------------------------------ Export

def _vorlage_bytes(audit_id: str, standard: str = "") -> bytes | None:
    """Zuletzt abgelegte DQS-Datei, deren Auswahlliste „Standard“ den gewählten Standard enthält (sonst die letzte)."""
    l = dqs_bestellung.liste(audit_id, KIND)
    if not l:
        return None
    g = next((x for x in reversed(l) if standard in (x.get("standards") or [])), l[-1])
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    for p in ([folder / g["ablage"]] if folder and g.get("abgelegt") == "auditordner" else []) + \
             [dqs_bestellung._warte_ordner(audit_id) / g.get("datei", "")]:
        if p and p.is_file():
            return p.read_bytes()
    return None


def _xml_ausfuellen(roh: bytes, rows: list[list]) -> bytes:
    zin = zipfile.ZipFile(io.BytesIO(roh))
    pfad = dqs_zeitplan._blaetter(zin)[BLATT]
    s = zin.read(pfad).decode("utf-8")
    stil = {}
    m = re.search(r'<row r="2"[^>]*>(.*?)</row>', s, re.S)
    for c in re.finditer(r'<c r="([A-Z]+)2" s="(\d+)"', m.group(1) if m else ""):
        stil[c.group(1)] = c.group(2)
    spalten = "ABCDEFGH"

    def zeile(n: int, werte: list) -> str:
        zellen = []
        for i, w in enumerate(werte):
            col = spalten[i]
            st = f' s="{stil[col]}"' if col in stil else ""
            if w in ("", None):
                if col in stil:
                    zellen.append(f'<c r="{col}{n}"{st}/>')
                continue
            zellen.append(f'<c r="{col}{n}"{st} t="inlineStr"><is><t xml:space="preserve">{escape(str(w))}</t></is></c>')
        return f'<row r="{n}" spans="1:8">{"".join(zellen)}</row>'

    alte = {int(x.group(1)): x.group(0) for x in re.finditer(r'<row r="(\d+)"[^>]*?(?:/>|>.*?</row>)', s, re.S)}
    letzte = max([1, *alte.keys()])
    neu = [alte.get(1, "")]
    for n in range(2, max(letzte, len(rows) + 1) + 1):
        if n - 2 < len(rows):
            neu.append(zeile(n, rows[n - 2]))
        elif n in alte:
            neu.append(zeile(n, [""] * 8))
    s = re.sub(r"<sheetData>.*?</sheetData>|<sheetData/>", lambda _: "<sheetData>" + "".join(neu) + "</sheetData>", s, count=1, flags=re.S)
    s = re.sub(r'<dimension ref="[^"]*"/>', f'<dimension ref="A1:H{max(letzte, len(rows) + 1)}"/>', s, count=1)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for info in zin.infolist():
            zout.writestr(info, s.encode("utf-8") if info.filename == pfad else zin.read(info.filename))
    return out.getvalue()


def _neu(rows: list[list], standard: str) -> bytes:
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = BLATT
    ws.append(KOPF)
    for c in ws[1]:
        c.font = Font(bold=True)
    ws["E1"].comment = Comment("Referenz, bitte keinen Text eintragen und Kapitelnummern mit einem Semikolon trennen (4.1; 4.2)", "Author")
    for col, breite in zip("ABCDEFGH", [9, 40, 9, 40, 40, 40, 40, 40]):
        ws.column_dimensions[col].width = breite
    for r in rows:
        ws.append(r)
        for c in ws[ws.max_row]:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    dv = DataValidation(type="list", formula1='"Ja,Nein"')
    dv.add("C2:C150")
    ws.add_data_validation(dv)
    dv = DataValidation(type="list", formula1=f'"{standard}"')
    dv.add("D2:D150")
    ws.add_data_validation(dv)
    k = wb.create_sheet("Prozess KPIs")
    k.append(["Prozess", "KPI", "Aktuelles Ziel", "Ziele erreicht", "Trend"])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def exportieren(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    r = aufbauen(audit_id)
    rows = [[p["nr"], p["prozess"], p.get("neu") or "Nein", r["standard"], p["referenz"], p.get("eigner", ""),
             p.get("refdok", ""), p.get("anforderungen", "")] for p in r["prozesse"]]
    hinweise = []
    vorlage = _vorlage_bytes(audit_id, r["standard"])
    daten = None
    if vorlage:
        try:
            daten = _xml_ausfuellen(vorlage, rows)
        except Exception:
            hinweise.append("Die abgelegte DQS-Datei ließ sich nicht ausfüllen – die Datei wurde im selben Aufbau neu erzeugt.")
    if daten is None:
        daten = _neu(rows, r["standard"])
    org = re.sub(r'[\\/:*?"<>|]+', "_", str(sd.get("Organisation") or "Audit")).strip() or "Audit"
    name = f"Prozesse_DQS-Import_{org}.xlsx"
    folder = audits.audit_folder(a)
    if a["phase"] == "angelegt" and folder and folder.exists():
        ziel = folder / name
    else:
        ziel = config.data_dir() / "eigene" / audit_id / "export" / name
        hinweise.append("Der Auditordner ist noch nicht angelegt – die Datei liegt vorerst im Datenordner der App.")
    ziel.parent.mkdir(parents=True, exist_ok=True)
    if ziel.exists():
        if ziel.read_bytes() == daten:
            daten = None
        else:
            sich = (folder / audits.MANAGED_DIR / "sicherungen") if folder and ziel.parent == folder else ziel.parent / ".sicherungen"
            wordsync.backup_file(ziel, sich, ziel.name)   # frühere Fassung aufbewahren
    if daten is not None:
        tmp = ziel.with_suffix(".tmp")
        tmp.write_bytes(daten)
        tmp.replace(ziel)
    with db.tx() as con:
        db.log(con, audit_id, "DQS-Prozesse exportiert", f"{name}, {len(rows)} Prozess(e)")
    audits.open_path(ziel, reveal=True)
    if any(r["fehlend"].values()):
        hinweise.append("Nicht alle Anforderungen sind einem Prozess zugeordnet.")
    return {"datei": name, "pfad": str(ziel), "prozesse": len(rows), "hinweise": hinweise, "aus_vorlage": bool(vorlage)}
