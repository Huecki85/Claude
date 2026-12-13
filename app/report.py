"""Zusammenführung der Ergebnisse: Auditdokumentation (Word) und NK-Formulare."""
from __future__ import annotations

import shutil
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from . import audits, config, db, wordsync


def de_date(s) -> str:
    d = wordsync.parse_date(str(s or ""))
    return d.strftime("%d.%m.%Y") if d else (s or "")


def items(audit_id: str, kind: str) -> list[dict]:
    rows = db.conn().execute("SELECT * FROM items WHERE audit_id=? AND kind=? ORDER BY position, id",
                             (audit_id, kind)).fetchall()
    out = []
    for r in rows:
        d = db.pj(r["data"], {})
        d["_id"] = r["id"]
        out.append(d)
    return out


def _table(doc, header, rows):
    t = doc.add_table(rows=1, cols=len(header))
    t.style = "Table Grid"
    for i, h in enumerate(header):
        cell = t.rows[0].cells[i]
        cell.text = ""
        run = cell.paragraphs[0].add_run(h)
        run.bold = True
        run.font.size = Pt(9)
    for row in rows:
        cells = t.add_row().cells
        for i, v in enumerate(row):
            cells[i].text = ""
            run = cells[i].paragraphs[0].add_run(str(v or ""))
            run.font.size = Pt(9)
    doc.add_paragraph()
    return t


def build_report(audit_id: str) -> dict:
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder:
        raise audits.Fehler("Die Auditdokumentation kann erst nach dem Anlegen erstellt werden.", 409)
    sd = a["stammdaten"]
    fmap = audits.fields()
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name = "Arial"
    st.font.size = Pt(10)

    h = doc.add_heading("Auditdokumentation", 0)
    p = doc.add_paragraph()
    p.add_run(f"{sd.get('Organisation', '')} – {sd.get('Auditname', '')}").bold = True
    p.add_run(f"\nAuditzeitraum: {de_date(sd.get('Von'))} bis {de_date(sd.get('Bis'))}"
              f"\nErstellt am {date.today().strftime('%d.%m.%Y')} aus dem Auditmanager")

    doc.add_heading("1 Stammdaten", 1)
    groups: dict[str, list] = {}
    for f in config.field_defs():
        v = sd.get(f["key"])
        if audits.is_empty(f, v) or (f.get("typ") == "checkbox" and not v):
            continue
        if f.get("typ") == "datum":
            v = de_date(v)
        if f.get("typ") == "checkbox":
            v = "ja"
        groups.setdefault(f.get("gruppe", ""), []).append((f["label"], v))
    for g, rows in groups.items():
        doc.add_paragraph(g).runs[0].bold = True
        _table(doc, ["Angabe", "Wert"], rows)

    k = items(audit_id, "kontakt")
    doc.add_heading("2 Ansprechpartner", 1)
    if k:
        _table(doc, ["Name", "Funktion", "E-Mail", "Telefon", "Bemerkung"],
               [(x.get("name"), x.get("funktion"), x.get("email"), x.get("telefon"), x.get("bemerkung")) for x in k])
    else:
        doc.add_paragraph("Keine Einträge.")

    pb = items(audit_id, "pruefbereich")
    doc.add_heading("3 Prüfbereiche, Kriterien und Checkliste", 1)
    if pb:
        _table(doc, ["Bereich / Prozess", "Kriterium", "Anforderung / Frage", "Ergebnis", "Bemerkung / Nachweis"],
               [(x.get("bereich"), x.get("kriterium"), x.get("frage"), x.get("status"),
                 "\n".join(filter(None, [x.get("bemerkung"), x.get("nachweis")]))) for x in pb])
    else:
        doc.add_paragraph("Keine Einträge.")

    nw = items(audit_id, "nachweis")
    doc.add_heading("4 Nachweise und Dokumentverweise", 1)
    if nw:
        _table(doc, ["Nachweis", "Kriterium", "Datei / Verweis", "Bemerkung"],
               [(x.get("titel"), x.get("kriterium"), x.get("datei"), x.get("bemerkung")) for x in nw])
    else:
        doc.add_paragraph("Keine Einträge.")

    fs = items(audit_id, "feststellung")
    ms = items(audit_id, "massnahme")
    doc.add_heading("5 Feststellungen", 1)
    if fs:
        counts: dict[str, int] = {}
        for x in fs:
            counts[x.get("einstufung") or "ohne Einstufung"] = counts.get(x.get("einstufung") or "ohne Einstufung", 0) + 1
        doc.add_paragraph("Übersicht: " + "; ".join(f"{k}: {v}" for k, v in counts.items()))
        for i, x in enumerate(fs, 1):
            doc.add_heading(f"5.{i} {x.get('einstufung') or 'Feststellung'} – {x.get('bereich') or ''}", 2)
            _table(doc, ["Angabe", "Inhalt"], [
                ("Nr.", x.get("nr") or i), ("Standard", x.get("standard")), ("Kriterium / Normbezug", x.get("kriterium")),
                ("Sachverhalt", x.get("sachverhalt")), ("Objektiver Nachweis", x.get("nachweis")),
            ])
            rel = [m for m in ms if str(m.get("feststellung")) == str(x["_id"])]
            if rel:
                _table(doc, ["Maßnahme", "Verantwortlich", "Frist", "Status"],
                       [(m.get("massnahme"), m.get("verantwortlich"), de_date(m.get("frist")), m.get("status")) for m in rel])
    else:
        doc.add_paragraph("Keine Feststellungen.")

    doc.add_heading("6 Maßnahmen", 1)
    if ms:
        fs_by = {str(x["_id"]): x for x in fs}
        _table(doc, ["Feststellung", "Maßnahme", "Verantwortlich", "Frist", "Status"],
               [((fs_by.get(str(m.get("feststellung")), {}).get("nr") or ""), m.get("massnahme"), m.get("verantwortlich"),
                 de_date(m.get("frist")), m.get("status")) for m in ms])
    else:
        doc.add_paragraph("Keine Maßnahmen.")

    nt = items(audit_id, "notiz")
    doc.add_heading("7 Auditnotizen und Gesprächsprotokolle", 1)
    if nt:
        for x in nt:
            doc.add_paragraph(f"{x.get('typ') or 'Notiz'} – {de_date(x.get('datum'))} – {x.get('bereich') or ''}").runs[0].bold = True
            if x.get("beteiligte"):
                doc.add_paragraph("Beteiligte: " + x["beteiligte"])
            doc.add_paragraph(x.get("text") or "")
    else:
        doc.add_paragraph("Keine Notizen.")

    name = audits.safe_name(f"Auditdokumentation {date.today().strftime('%Y-%m-%d')}") + ".docx"
    target = audits._unique(folder / name)
    doc.save(str(target))
    rel = target.relative_to(folder).as_posix()
    with db.tx() as con:
        con.execute("INSERT OR IGNORE INTO documents(audit_id, rel_path, origin, managed, sync_status) VALUES (?,?,?,?,?)",
                    (audit_id, rel, "bericht", 1, "neu"))
        db.log(con, audit_id, "Auditdokumentation erstellt", rel)
    d = db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND rel_path=?", (audit_id, rel)).fetchone()
    audits.sync_document(audit_id, d["id"], initial=True)
    return {"datei": rel}


NK_MAP = {"einstufung": "Einstufung", "sachverhalt": "Sachverhalt", "bereich": "NCBereich",
          "kriterium": "Anforderungen", "nachweis": "ObjNachweise"}


def build_nk_forms(audit_id: str) -> dict:
    """Füllt je Abweichung (NC A / NC B) eine Kopie des NK-Formulars (Vorlage mit Feld 'Sachverhalt')."""
    a = audits.get_audit(audit_id)
    folder = audits.audit_folder(a)
    if a["phase"] != "angelegt" or not folder:
        raise audits.Fehler("NK-Formulare können erst nach dem Anlegen erstellt werden.", 409)
    pattern = config.load().get("nk_vorlage", "A00F241")
    root = audits.template_root()
    cands = [p for p in root.rglob("*.docx") if pattern.lower() in p.name.lower() and not p.name.startswith("~$")] if root.exists() else []
    if not cands:
        raise audits.Fehler(f"Keine NK-Vorlage gefunden (Dateiname enthält „{pattern}“) im Vorlagenordner.", 404)
    tpl = sorted(cands)[0]
    fs = [x for x in items(audit_id, "feststellung") if (x.get("einstufung") or "").startswith("NC")]
    if not fs:
        raise audits.Fehler("Es gibt keine Feststellungen mit Einstufung NC A oder NC B.", 400)
    ms = items(audit_id, "massnahme")
    out = []
    for i, x in enumerate(fs, 1):
        nr = x.get("nr") or str(i)
        target = folder / f"{tpl.stem} – NC {audits.safe_name(nr, 20)}.docx"
        if target.exists():
            out.append({"datei": target.name, "status": "bereits vorhanden – nicht überschrieben"})
            continue
        shutil.copyfile(tpl, target)
        wd = wordsync.WordDoc(target)
        einst = "NC A  (\"major\")" if x.get("einstufung", "").startswith("NC A") else "NC B  (\"minor\")"
        frist = next((m.get("frist") for m in ms if str(m.get("feststellung")) == str(x["_id"]) and m.get("frist")), "")
        vals = {"Sachverhalt": x.get("sachverhalt", ""), "NCBereich": x.get("bereich", ""),
                "Anforderungen": x.get("kriterium", ""), "ObjNachweise": x.get("nachweis", ""),
                "nNC": nr, "nNCtotal": str(len(fs)), "Ausgestellt": date.today().isoformat(), "Frist01": frist,
                "NCBezug1": x.get("kriterium", "") if x.get("standard") in ("", None, a["stammdaten"].get("Standard1")) else ""}
        local = {k: {"typ": "datum" if k in ("Ausgestellt", "Frist01") else "text"} for k in vals}
        wordsync.write_values(wd, local, vals)
        for ff in wd.formfields.get("Einstufung", []):
            ents = ff.entries()
            if einst in ents:
                ff.set_index(ents.index(einst))
            else:
                ff.set_index(0 if "A" in einst[:4] else min(1, len(ents) - 1))
        wd.save()
        rel = target.relative_to(folder).as_posix()
        with db.tx() as con:
            con.execute("INSERT OR IGNORE INTO documents(audit_id, rel_path, origin, managed, sync_status) VALUES (?,?,?,?,?)",
                        (audit_id, rel, "nk-formular", 1, "neu"))
            db.log(con, audit_id, "NK-Formular erstellt", rel)
        d = db.conn().execute("SELECT id FROM documents WHERE audit_id=? AND rel_path=?", (audit_id, rel)).fetchone()
        audits.sync_document(audit_id, d["id"], initial=True)
        out.append({"datei": rel, "status": "erstellt"})
    return {"formulare": out, "vorlage": tpl.name}
