"""Live-Übertragung der Feststellungen in die Auditdokumente.

- Auditbericht: Tabelle „Auditergebnis“ (Formularfelder clause_<zeile>_<spalte> / result_<zeile>_<spalte>),
  NC-Zusammenfassung (nNCA<i>, nNCB<i>, nIssNCReports) und die Tabellen VP / PA / Anm / IS
  (Tabellen ohne Formularfelder, erkannt an ihrer Kopfzeile „Nr. | VP … | Bereich / Prozess | Norm: Forderung“).
- NK-Formular: je Nichtkonformität eine eigene Kopie der NK-Vorlage („… NC1.docx“, „… NC2.docx“ …),
  deren Felder aus der Feststellung befüllt und bei Änderungen nachgeführt werden.

Alle Schreibvorgänge laufen über audits.sync_document (Sicherung, Sperrdatei, mtime-Prüfung,
Erkennung von Änderungen in Word).
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import shutil
from datetime import date
from pathlib import Path

from docx.oxml.ns import qn

from . import config, db, normkatalog

W_P, W_R, W_T, W_TBL, W_TR, W_TC = (qn(x) for x in ("w:p", "w:r", "w:t", "w:tbl", "w:tr", "w:tc"))

NK_EINSTUFUNG = ['NC A  ("major")', 'NC B  ("minor")']


# ------------------------------------------------------------------ Feststellungen auswerten

def _items(audit_id: str, kind: str) -> list[dict]:
    rows = db.conn().execute("SELECT * FROM items WHERE audit_id=? AND kind=? ORDER BY position, id",
                             (audit_id, kind)).fetchall()
    out = []
    for r in rows:
        d = db.pj(r["data"], {})
        d["_id"] = r["id"]
        out.append(d)
    return out


def items_hash(audit_id: str) -> str:
    rows = db.conn().execute("SELECT id, kind, data FROM items WHERE audit_id=? AND kind IN ('feststellung','massnahme','audittag','teilnehmer','planungsinfo','eigennotiz','conotiz') "
                             "ORDER BY id", (audit_id,)).fetchall()
    return hashlib.md5(json.dumps([tuple(r) for r in rows], ensure_ascii=False).encode()).hexdigest()


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip().lower()


def is_nc(x: dict) -> bool:
    return _norm(x.get("einstufung")).startswith("nc")


def is_nc_a(x: dict) -> bool:
    return _norm(x.get("einstufung")).startswith("nc a")


NUR_STUFE1 = ("identifizierte",)   # „Hinweis“ gibt es nicht mehr, nur „Anmerkung“ (Ben, 16.12.2026)


def einstufungen(sd: dict | None = None) -> list[str]:
    """Erlaubte Einstufungen. Identifizierte Schwachstelle gibt es ausschließlich im Stufe-1-Verfahren
    (Ben, 14.12.2026); sonst Verbesserungspotenzial, positive Feststellung, Anmerkung und NC."""
    liste = list(config.load().get("listen", {}).get("einstufung") or [])
    if sd is None:
        return liste
    from . import planung
    if planung.stufe1_noetig(sd)[0]:
        return liste
    return [e for e in liste if not _norm(e).startswith(NUR_STUFE1)]


def stufe(x: dict) -> int:
    e = _norm(x.get("einstufung"))
    if e.startswith("nc"):
        return 3
    if e.startswith("verbesserung") or e.startswith("vp") or e.startswith("identifizierte"):
        return 2
    return 0


def kapitel_kandidaten(text) -> list[str]:
    """Mögliche Zeilen der Ergebnistabelle zu einem Kriterium, beste zuerst.
    'ISO 9001 Kap. 7.1.5' -> ['7.1']; 'A.5.38 ENR' / '5.38 ENR' / 'Anhang A 8.12' -> ['A5.38', 'A5']."""
    t = str(text or "")
    m = re.search(r"(?<!\d)(?<!\d\.)(\d{1,2})\.(\d{1,2})(?:\.\d+)*", t)
    if not m:
        m5 = re.search(r"\bA\.?\s?(\d{1,2})\b", t)
        if m5:
            return [f"A{int(m5.group(1))}"]
        m1 = re.search(r"(?<![\d.])(\d{1,2})(?![\d.])", t)  # nur Hauptkapitel, z. B. ISO 29993 „Kap. 11“
        return [m1.group(1).lstrip("0") or "0"] if m1 else []
    a, b = int(m.group(1)), int(m.group(2))
    anhang = bool(re.search(r"(\bA\.?\s?$|Anhang\s*A|Annex\s*A)", t[:m.start()], re.I)) or "ENR" in t.upper()
    if anhang:
        return [f"A{a}.{b}", f"A{a}"]
    return [f"{a}.{b}", f"{a}"]  # Hauptkapitel, falls die Tabelle es zusammenfasst (z. B. „10“)


def standard_mit_ausgabe(sd: dict, i: int) -> str:
    """„ISO 27001:2022“ – Standard mit Ausgabestand (Feld Stand, sonst Vorschlag aus standard_ausgaben)."""
    v = str(sd.get(f"Standard{i}") or "").strip()
    stand = str(sd.get(f"Stand{i}") or "").strip().lstrip(":").strip()
    if _norm(v) == "sonstiges":
        return re.sub(r"\s*:\s*", ":", stand) if stand else v
    if not stand:
        ausg = {k: x for k, x in config.load().get("standard_ausgaben", {}).items() if not k.startswith("_")}
        stand = ausg.get(v, "")
    if not stand or re.search(r":\s*\d{4}\s*$", v):
        return v
    if _norm(normkatalog._kurzname(stand)) == _norm(v):  # Stand enthält schon den Namen
        return re.sub(r"\s*:\s*", ":", stand)
    return f"{v}:{stand.split(':')[-1].strip()}"


def normtext(x: dict, sd: dict | None = None) -> str:
    """Spalte „Norm: Forderung“ / Anforderungen: je betroffenem Standard „ISO 27001:2022 5.3“ (eine Zeile je Standard).
    Ohne Stammdaten wie bisher Standard + Kriterium."""
    k = str(x.get("kriterium") or "").strip()
    if sd is None:
        if re.match(r"\s*(DIN|EN|ISO|IEC|IT-?SiKat|VDA|IATF|SCC|AZAV)", k, re.I):
            return k
        return " ".join(filter(None, [x.get("standard"), k]))
    st = _standards(sd)
    if not st:
        return " ".join(filter(None, [x.get("standard"), k]))
    teile = normkatalog.normbezug_teile(k, st)
    zeilen = []
    for i in sorted(teile):
        rest = teile[i].strip()
        if _norm(normkatalog._kurzname(rest)) == _norm(normkatalog._kurzname(st[i])):
            rest = ""  # nur der Standard genannt
        zeilen.append(" ".join(filter(None, [standard_mit_ausgabe(sd, i), rest])))
    if zeilen:
        return "\n".join(zeilen)
    i = next((j for j, v in st.items() if x.get("standard") and _norm(v) == _norm(x["standard"])), None)
    if i is None:
        if not k and not x.get("standard"):
            return ""
        i = min(st)
    return " ".join(filter(None, [standard_mit_ausgabe(sd, i), k]))


def kapitel_aus(text) -> str | None:
    k = kapitel_kandidaten(text)
    return k[0] if k else None


def zeile_fuer(x: dict, kaps: list[str], spalte: int | None = None, sd: dict | None = None) -> str | None:
    """Zeile (Kapitel) der Ergebnistabelle, zu der eine Feststellung gehört.
    Normbezug mit mehreren Standards („ISO 9001 8.4; ISO 27001 A.5.19“): je Spalte der passende Teil."""
    text = x.get("kriterium")
    if spalte is not None and sd is not None:
        teile = normkatalog.normbezug_teile(text, _standards(sd))
        if teile:
            text = teile.get(spalte, "")
    for k in kapitel_kandidaten(text):
        if k in kaps:
            return k
    return None


def kapitelliste(standard: str, c: dict) -> list[str] | None:
    n = _norm(standard)
    if not n or n == "---":
        return None
    tab = {k: v for k, v in c.get("ergebnis_kapitel", {}).items() if not k.startswith("_") and isinstance(v, list)}
    for k, v in tab.items():
        if _norm(k) == n:
            return v
    for k, v in tab.items():
        if _norm(k) in n or n in _norm(k):
            return v
    return None


def _standards(sd: dict) -> dict[int, str]:
    """Gewählte Standards je Spalte; bei „Sonstiges“ zählt der Eintrag im Feld Stand (z. B. ISO 27017)."""
    out = {}
    for i in range(1, 5):
        v = sd.get(f"Standard{i}")
        if not v or v == "---":
            continue
        if _norm(v) == "sonstiges" and sd.get(f"Stand{i}"):
            v = sd.get(f"Stand{i}")
        out[i] = v
    return out


def spalten_fuer(x: dict, sd: dict, c: dict) -> list[int]:
    """Welche Standard-Spalten (1–4) betrifft eine Feststellung?"""
    st = _standards(sd)
    teile = normkatalog.normbezug_teile(x.get("kriterium"), st)
    if teile:  # Normbezug nennt die betroffenen Standards selbst
        return sorted(teile)
    if x.get("standard"):
        hit = [i for i, s in st.items() if _norm(s) == _norm(x["standard"])]
        if hit:
            return hit[:1]
    kand = kapitel_kandidaten(x.get("kriterium"))
    for k in kand:  # genaueste Übereinstimmung zuerst (7.1 vor 7)
        hit = [i for i, s in st.items() if k in (kapitelliste(s, c) or [])]
        if hit:
            return hit
    return [min(st)] if st else [1]


def ergebnis_werte(audit_id: str, sd: dict) -> dict[str, str]:
    """Werte der Formularfelder in Ergebnistabelle und NC-Zusammenfassung."""
    c = config.load()
    fs = _items(audit_id, "feststellung")
    vals: dict[str, str] = {}
    st = _standards(sd)
    for s in range(1, 5):
        kaps = kapitelliste(st.get(s, ""), c) if s in st else None
        for i in range(28):
            r = i + 4
            if kaps and i < len(kaps):
                worst = 1
                for x in fs:
                    if stufe(x) and zeile_fuer(x, kaps, s, sd) == kaps[i] and s in spalten_fuer(x, sd, c):
                        worst = max(worst, stufe(x))
                vals[f"clause_{r}_{s}"] = kaps[i]
                vals[f"result_{r}_{s}"] = str(worst)
            else:
                vals[f"clause_{r}_{s}"] = ""
                vals[f"result_{r}_{s}"] = ""
    nc = [x for x in fs if is_nc(x)]
    for s in range(1, 5):
        if s in st:
            vals[f"nNCA{s}"] = str(sum(1 for x in nc if is_nc_a(x) and s in spalten_fuer(x, sd, c)))
            vals[f"nNCB{s}"] = str(sum(1 for x in nc if not is_nc_a(x) and s in spalten_fuer(x, sd, c)))
        else:
            vals[f"nNCA{s}"] = vals[f"nNCB{s}"] = ""
    vals["nIssNCReports"] = str(len(nc))
    return vals


def nk_werte(audit_id: str, rel_path: str) -> dict[str, str] | None:
    """Werte für ein NK-Formular, das mit einer Feststellung verknüpft ist."""
    from . import ki
    fs = _items(audit_id, "feststellung")
    x = next((f for f in fs if f.get("nk_datei") == rel_path), None)
    if not x:
        return None
    ms = _items(audit_id, "massnahme")
    frist = next((m.get("frist") for m in ms if str(m.get("feststellung")) == str(x["_id"]) and m.get("frist")), "")
    total = len([f for f in fs if f.get("nk_datei")])
    from . import audits, zweisprachig
    sd = audits.get_audit(audit_id)["stammdaten"]
    norm = normtext(x, sd)
    return {"Einstufung": NK_EINSTUFUNG[0] if is_nc_a(x) else NK_EINSTUFUNG[1],
            "Sachverhalt": zweisprachig.text(audit_id, sd, ki.ohne_transkript(x.get("sachverhalt", "")), rel_path),
            "NCBereich": x.get("bereich", ""), "Anforderungen": norm,
            "ObjNachweise": zweisprachig.text(audit_id, sd, ki.ohne_transkript(x.get("nachweis", "")), rel_path),
            "nNC": str(x.get("nk_nr") or ""), "nNCtotal": str(total), "Frist01": frist or "",
            "Ausgestellt": x.get("nk_ausgestellt") or ""}


def extra_felder(audit_id: str, sd: dict, rel_path: str) -> tuple[dict, dict]:
    """(Werte, Felddefinitionen) der aus den Feststellungen berechneten Felder für ein Dokument."""
    vals = ergebnis_werte(audit_id, sd)
    fdefs = {k: {"key": k, "typ": "text", "label": _label(k, vals, sd)} for k in vals}
    from . import standorte
    sv = standorte.feldwerte(sd, config.load())
    for k, v in sv.items():
        vals[k] = v
        fdefs[k] = {"key": k, "typ": standorte.feldtyp(k), "label": f"Standort: {k}", "herkunft": "standorte"}
    rv = remote_werte(audit_id, sd)
    for k, v in rv.items():
        vals[k] = v
        fdefs[k] = ({"key": k, "typ": "text", "label": "Remote-Anteil in % (aus der Auditplanung)", "herkunft": "auditplanung",
                     "leerwerte": ["0", ""]} if k == "RemotePercentage" else
                    {"key": k, "typ": "checkbox", "label": f"Remote-Audit: Eignung, Punkt {k[-2:].lstrip('0')} (angehakt, wenn Remote-Anteil > 0 %)",
                     "herkunft": "auditplanung"})
    nk = nk_werte(audit_id, rel_path)
    if nk:
        vals.update(nk)
        for k in nk:
            fdefs[k] = {"key": k, "typ": "text", "label": f"NK-Formular: {k}"}
        fdefs["Einstufung"] = {"key": "Einstufung", "typ": "auswahl", "optionen": NK_EINSTUFUNG,
                               "label": "NK-Formular: Einstufung"}
        fdefs["Frist01"]["typ"] = "datum"
        fdefs["Ausgestellt"]["typ"] = "datum"
    return vals, fdefs


REMOTE_PUNKTE = [f"RemotePoint{i:02d}" for i in range(1, 8)]


def remote_anteil(audit_id: str, sd: dict) -> int | None:
    """Remote-Anteil der Auditzeit in % wie in der Auditplanung (Kachel „Remote-Anteil“): je Session Dauer × Anzahl der
    eingeplanten Auditoren, davon die als remote markierten. None = noch keine Planung."""
    from . import planung
    team = planung._auditoren_kz(sd)
    kz = {k for _, k in team}
    gesamt = remote = 0
    for t in planung.tage(audit_id):
        for z in t.get("zeilen") or []:
            d = planung.dauer(z) or 0
            n = len([k for k in planung._session_kuerzel(z, team) if k in kz])
            gesamt += d * n
            if z.get("remote"):
                remote += d * n
    return round(remote / gesamt * 100) if gesamt else None


def remote_werte(audit_id: str, sd: dict) -> dict:
    """Auditbericht „Einzelheiten zum Remote-Audit“ (Ben, 14.12.2026): Anteil aus der Auditplanung; ist er größer 0 %,
    werden die Punkte zur Eignung des Remote-Audits angehakt."""
    pz = remote_anteil(audit_id, sd)
    if pz is None:
        return {}
    return {"RemotePercentage": str(pz), **{k: pz > 0 for k in REMOTE_PUNKTE}}


def _label(k: str, vals: dict, sd: dict) -> str:
    m = re.match(r"(clause|result)_(\d+)_(\d)", k)
    if m:
        kap = vals.get(f"clause_{m.group(2)}_{m.group(3)}") or f"Zeile {int(m.group(2)) - 3}"
        std = sd.get(f"Standard{m.group(3)}") or f"Standard {m.group(3)}"
        return f"Auditergebnis {std} {kap}" + (" (Kapitel)" if m.group(1) == "clause" else "")
    m = re.match(r"nNC([AB])(\d)", k)
    if m:
        return f"Anzahl NC {m.group(1)} {sd.get('Standard' + m.group(2)) or ''}".strip()
    if k == "nIssNCReports":
        return "Anzahl NK-Berichte"
    return k


# ------------------------------------------------------------------ Tabellen VP / PA / Anm / IS

def tabellen_zeilen(audit_id: str) -> dict[str, list[list[str]]]:
    c = config.load()
    fs = _items(audit_id, "feststellung")
    out = {}
    from . import ki, audits, zweisprachig
    sd = audits.get_audit(audit_id)["stammdaten"]
    for key, einst in c.get("bericht_tabellen", {}).items():
        muster = [_norm(e) for e in (einst if isinstance(einst, list) else [einst])]
        if key == "Anm" and _norm("Anmerkung") not in muster:
            muster.append(_norm("Anmerkung"))  # Tabelle „Anmerkungen“
        rows = []
        for x in fs:
            if any(_norm(x.get("einstufung")).startswith(m) for m in muster):
                norm = normtext(x, sd)
                sv = ki.ohne_transkript(str(x.get("sachverhalt") or "").strip())
                rows.append([zweisprachig.text(audit_id, sd, sv), str(x.get("bereich") or "").strip(), norm.strip()])
        out[key] = rows
    return out


def _cell_text(tc) -> str:
    paras = []
    for p in tc.iter(W_P):
        s = ""
        for el in p.iter():
            if el.tag == W_T:
                s += el.text or ""
            elif el.tag == qn("w:br"):
                s += "\n"
            elif el.tag == qn("w:tab"):
                s += "\t"
        paras.append(s)
    return "\n".join(paras).strip()


def finde_tabellen(wd) -> dict:
    """Kopf-Schlüssel -> Datentabelle (w:tbl direkt hinter der Kopftabelle)."""
    c = config.load()
    keys = list(c.get("bericht_tabellen", {}))
    body = wd.doc.element.body
    found = {}
    for tbl in body.iter(W_TBL):
        trs = tbl.findall(W_TR)
        if not trs:
            continue
        tcs = trs[0].findall(W_TC)
        if len(tcs) < 3 or _cell_text(tcs[0]).rstrip(".").lower() != "nr":
            continue
        head = _cell_text(tcs[1])
        key = next((k for k in keys if re.match(re.escape(k) + r"\b", head)), None)
        if not key or key in found:
            continue
        if len(trs) > 1:  # Kopf und Daten in einer Tabelle
            found[key] = (tbl, 1)
            continue
        nxt = tbl.getnext()
        hops = 0
        while nxt is not None and nxt.tag == W_P and not _cell_text(nxt) and hops < 3:
            nxt = nxt.getnext()
            hops += 1
        if nxt is not None and nxt.tag == W_TBL:
            found[key] = (nxt, 0)
    return found


def lies_tabelle(tbl, start: int) -> list[list[str]]:
    rows = []
    for tr in tbl.findall(W_TR)[start:]:
        tcs = tr.findall(W_TC)
        rows.append([_cell_text(tc) for tc in tcs[1:4]] + [""] * max(0, 3 - len(tcs[1:4])))
    while rows and not any(rows[-1]):
        rows.pop()
    return rows


def _set_cell(tc, text: str) -> None:
    ps = tc.findall(W_P)
    if not ps:
        p = tc.makeelement(W_P, {})
        tc.append(p)
        ps = [p]
    p = ps[0]
    for extra in ps[1:]:
        tc.remove(extra)
    ppr = p.find(qn("w:pPr"))
    for ch in list(p):
        if ch is not ppr:
            p.remove(ch)
    if not text:
        return
    r = p.makeelement(W_R, {})
    if ppr is not None and ppr.find(qn("w:rPr")) is not None:
        r.append(copy.deepcopy(ppr.find(qn("w:rPr"))))
    for i, line in enumerate(str(text).split("\n")):
        if i:
            r.append(r.makeelement(qn("w:br"), {}))
        t = r.makeelement(W_T, {})
        t.text = line
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        r.append(t)
    p.append(r)


def schreibe_tabelle(tbl, start: int, rows: list[list[str]]) -> None:
    trs = tbl.findall(W_TR)[start:]
    if not trs:
        return
    while len(trs) < len(rows):
        neu = copy.deepcopy(trs[-1])
        trs[-1].addnext(neu)
        trs.append(neu)
    for i, tr in enumerate(trs):
        tcs = tr.findall(W_TC)
        vals = rows[i] if i < len(rows) else ["", "", ""]
        for j, tc in enumerate(tcs[1:4]):
            _set_cell(tc, vals[j] if j < len(vals) else "")


def zeilen_text(rows) -> str:
    if not rows:
        return "(leer)"
    return "\n".join("• " + " | ".join(r) for r in rows)


# ------------------------------------------------------------------ NK-Formulare NC1, NC2 …

def nk_vorlage(template_root: Path) -> Path | None:
    pattern = config.load().get("nk_vorlage", "A00F241")
    if not template_root.exists():
        return None
    cands = [p for p in template_root.rglob("*.docx")
             if pattern.lower() in p.name.lower() and not p.name.startswith("~$")]
    return sorted(cands)[0] if cands else None


def naechste_nc_nummer(folder: Path, audit_id: str) -> int:
    used = [0]
    for p in folder.glob("*.docx"):
        m = re.search(r"NC(\d+)\.docx$", p.name)
        if m:
            used.append(int(m.group(1)))
    for x in _items(audit_id, "feststellung"):
        try:
            used.append(int(x.get("nk_nr") or 0))
        except ValueError:
            pass
    return max(used) + 1


def nk_anlegen(audit_id: str, item_id: int, folder: Path, template_root: Path) -> dict | None:
    """Legt für eine NC-Feststellung ohne NK-Formular sofort eine nummerierte Kopie an."""
    r = db.conn().execute("SELECT data FROM items WHERE id=? AND audit_id=?", (item_id, audit_id)).fetchone()
    if not r:
        return None
    x = db.pj(r["data"], {})
    if not is_nc(x):
        return None
    if x.get("nk_datei") and (folder / x["nk_datei"]).exists():
        return None
    tpl = nk_vorlage(template_root)
    if not tpl:
        return {"fehler": "Keine NK-Vorlage (A00F241) im Vorlagenordner gefunden – NC-Dokument nicht erstellt."}
    n = naechste_nc_nummer(folder, audit_id)
    target = folder / f"{tpl.stem} NC{n}.docx"
    while True:
        try:
            with open(tpl, "rb") as src, open(target, "xb") as dst:  # nie überschreiben
                shutil.copyfileobj(src, dst)
            break
        except FileExistsError:
            n += 1
            target = folder / f"{tpl.stem} NC{n}.docx"
    rel = target.relative_to(folder).as_posix()
    x["nk_datei"] = rel
    x["nk_nr"] = n
    x["nk_ausgestellt"] = date.today().isoformat()
    with db.tx() as con:
        con.execute("UPDATE items SET data=? WHERE id=? AND audit_id=?", (db.j(x), item_id, audit_id))
        con.execute("INSERT OR IGNORE INTO documents(audit_id, rel_path, origin, managed, sync_status) VALUES (?,?,?,?,?)",
                    (audit_id, rel, "nk-formular", 1, "neu"))
        db.log(con, audit_id, "NC-Dokument erstellt", f"{rel} (Feststellung {x.get('nr') or item_id})")
    return {"datei": rel, "nr": n}
