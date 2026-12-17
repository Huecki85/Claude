"""Anonymisierte Testdateien für den Dokumentenimport (Ben, 17.12.2026). Aufbau der Excel-Pläne wie in Bens Vorlagen
(klassisch: geprüft an „Auditplan_vorlage_2026.xlsx“; optimiert: nach Bens Beschreibung nachgebaut)."""
from __future__ import annotations
import datetime as dt
import zlib
from pathlib import Path


def text_pdf(path: Path, seiten: list) -> None:
    """Einfaches PDF mit Textebene (Helvetica, WinAnsi); seiten = [[Zeile, …], …]."""
    objs = []

    def add(b: bytes) -> int:
        objs.append(b)
        return len(objs)
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    kids = []
    pages_id = len(objs) + 1 + 2 * len(seiten)
    for zeilen in seiten:
        st = b"BT /F1 10 Tf 50 800 Td 14 TL "
        for z in zeilen:
            t = z.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").encode("cp1252", "replace")
            st += b"(" + t + b") Tj T* "
        st += b"ET"
        c = zlib.compress(st)
        cid = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(c) + c + b"\nendstream")
        pid = add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 595 842] /Contents %d 0 R /Resources << /Font << /F1 %d 0 R >> >> >>"
                  % (pages_id, cid, font))
        kids.append(pid)
    add(b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids))
    root = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
    out = b"%PDF-1.4\n"
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root %d 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, root, x)
    path.write_bytes(out)


def docx_tabelle(path: Path, titel: str, paare: list, kopf: str = "") -> None:
    from docx import Document
    d = Document()
    if kopf:
        d.sections[0].header.paragraphs[0].text = kopf
    d.add_heading(titel, 1)
    t = d.add_table(rows=0, cols=2)
    for a, b in paare:
        r = t.add_row().cells
        r[0].text, r[1].text = a, b
    d.save(path)


def _tabelle(ws, name: str, ref: str):
    from openpyxl.worksheet.table import Table
    ws.add_table(Table(displayName=name, ref=ref))


NORM_KOEPFE = ["Schwerpunkt /\nNormforderungen /\nAngabe der Abschn.-Nr    ISO27001:2022",
               "Schwerpunkt /\nNormforderungen /\nAngabe der Abschn.-Nr IT-SiKat §11 Abs.1a/b EnWG",
               "Schwerpunkt /\nNormforderungen /\nAngabe der Abschn.-Nr ISO27017:2015",
               "Schwerpunkt /\nNormforderungen /\nAngabe der Abschn.-Nr ISO27018:2015",
               "Schwerpunkt /\nNormforderungen /\nAngabe der Abschn.-Nr ISO27019:2024",
               "Schwerpunkt /\nNormforderungen /\nKonkretisierung der Anforderungen§8a BSiG",
               "Schwerpunkt /\nNormforderungen /\nSysteme zur Angriffserkennung",
               "Schwerpunkt /\nNormforderungen /\nISO9001:2015", "Schwerpunkt /\nNormforderungen /\nB3S SAE"]


def _hilfsblaetter(wb, team, soll_h=None, vn_h=None):
    au = wb.create_sheet("Auditaufteilung", 0)
    au["B2"], au["B3"] = "Feld manuell eintragen", "berechnetes Feld"
    au["B5"], au["M5"], au["N5"] = "Auditor", "Auditzeit gemäß Beauftragung", "V/N Zeit gemäß Beauftragung"
    for c, t in zip("ABCDEGHIJL", ["Nr", "Vorname", "Nachname", "Initialen", "Zähler Auditor", "%-Anteil", "Auditzeit", "V/N Zeit",
                                    "Gesamtzeit", "Soll-Zeit"]):
        au[f"{c}6"] = t
    if soll_h is not None:
        au["M6"] = dt.timedelta(hours=soll_h)
    if vn_h is not None:
        au["N6"] = dt.timedelta(hours=vn_h)
    au["L7"], au["L8"] = "Ist-Zeit", "Differenz"
    for i, (vor, nach, kz) in enumerate(team, 7):
        au[f"A{i}"], au[f"B{i}"], au[f"C{i}"], au[f"D{i}"] = i - 6, vor, nach, kz
        au[f"I{i}"] = dt.timedelta(hours=2)
    th = wb.create_sheet("Themen")
    th["A1"], th["B1"] = "Standort/Schicht/\nOrganisationseinehit", "Prozesse (optional)"
    th["A3"], th["A4"] = "Eröffnungsgespräch", "Kontext und ISMS"   # Referenzliste, keine Termine
    df = wb.create_sheet("Datenfelder")
    df["A1"], df["C1"] = "Thema", "Audit Stufe"
    for i, (a, c) in enumerate([("Vorgespräch", "Voraudit"), ("Pause", "Zertifizierungsaudit Stufe 1"),
                                ("Auditorenzeit", "Zertifizierungsaudit Stufe 2"), ("Transferzeit", "Überwachungsaudit Year 1")], 2):
        df[f"A{i}"], df[f"C{i}"] = a, c


def excel_klassisch(path: Path, zeilen: list, team=(("Ben", "Beispiel", "BB"), ("Paula", "Test", "PT")), soll_h=None) -> None:
    """zeilen: dicts mit nr, stufe, datum (date|None), beginn (time), dauer_min, ort, prozess, norm {Index: Text}, auditor, partner."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Auditplan"
    kopf = ["Nr.", "Auditstufe", "Datum", "Beginn", "Ende", "Dauer", "Standort/Schicht/Org. Einheit", "Prozess", "Bemerkungen",
            "Maßnahmen"] + NORM_KOEPFE + ["Auditor (Initialen)", "Gesprächspartner", "Sessionzähler Auditsessions"] + \
           [f"Zähler Auditor {i}" for i in range(1, 7)] + [f"Zeit Auditor {i}" for i in range(1, 7)]
    ws.append(kopf)
    for i, z in enumerate(zeilen, 2):
        r = [z.get("nr"), z.get("stufe"), z.get("datum"), z.get("beginn"), f"=D{i}+F{i}",
             dt.time(z["dauer_min"] // 60, z["dauer_min"] % 60) if z.get("dauer_min") is not None else None,
             z.get("ort"), z.get("prozess"), z.get("bemerkung"), f'=VLOOKUP(H{i},Themen!$A$3:$L$70,2,)']
        r += [z.get("norm", {}).get(k, f'=VLOOKUP(H{i},Themen!$A$3:$L$70,{k + 3},)') for k in range(9)]
        r += [z.get("auditor"), z.get("partner"), f"=COUNTIF(H:H,H{i})"] + [f'=LEN(T{i})' for _ in range(6)] + [f"=F{i}*W{i}" for _ in range(6)]
        ws.append(r)
    n = len(zeilen) + 2
    ws.cell(row=n, column=1, value="Ergebnis")
    from openpyxl.utils import get_column_letter
    _tabelle(ws, "Tabelle10", f"A1:{get_column_letter(len(kopf))}{n}")
    _hilfsblaetter(wb, team, soll_h=soll_h)
    wb.save(path)


OPT_PLAN = ["Session-ID", "Auditphase", "Datum", "Beginn", "Ende", "Gesamtdauer (h)", "Zeitkategorie", "Standort", "Format",
            "Remoteanteil bei Hybrid", "Thema oder Asset", "Session-Schwerpunkt", "Prüffokus oder Stichprobe",
            "Kriterien oder Normbezug"] + [f"Auditor {i}" for i in range(1, 7)] + \
           ["Gesprächspartner", "Hinweise oder Notizen", "Auditzeit (min)", "Remotezeit (min)", "Vor-Ort-Zeit (min)", "Anzahl Auditoren",
            "Zugeordnete Control-Minuten", "Offene Control-Minuten", "Zeitstatus", "Standortstatus"]
OPT_MAP = ["Session-ID", "Thema oder Asset", "Prozess oder Auditbereich", "Prüfziele", "Norm- oder Anforderungsbezug", "Datum",
           "Standort", "Zugeordnete Minuten", "Auditstatus", "Stichprobe oder Nachweis", "Ergebnis oder Feststellung", "Auditor", "Hinweise"]


def excel_optimiert(path: Path, sessions: list = (), mappings: list = (), team=(("Ben", "Beispiel", "BB"), ("Paula", "Test", "PT"))) -> None:
    """Optimierte Vorlage: Kopf Zeile 4, 250 vorbereitete Sessionzeilen und 500 Mappingzeilen (Formeln ohne Eingabe)."""
    import openpyxl
    from openpyxl.utils import get_column_letter
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Auditplan"
    ws["A1"] = "Auditplan – Sessions"
    ws["A2"] = "Hilfsbereich: Summe"   # Werte außerhalb der Sessiontabelle sind keine Termine
    ws["C2"] = dt.date(2027, 3, 1)
    for c, t in enumerate(OPT_PLAN, 1):
        ws.cell(row=4, column=c, value=t)
    for i in range(250):
        r = 5 + i
        ws.cell(row=r, column=5, value=f'=IF(D{r}="","",D{r}+F{r}/24)')
        ws.cell(row=r, column=23, value=f'=IF(F{r}="","",F{r}*60)')
    for i, s in enumerate(sessions):
        r = 5 + i
        werte = [s.get("id"), s.get("phase"), s.get("datum"), s.get("beginn"), None, s.get("dauer_h"), s.get("kategorie", "Auditzeit"),
                 s.get("standort"), s.get("format", "Vor Ort"), s.get("remote"), s.get("thema"), s.get("schwerpunkt"), s.get("fokus"),
                 s.get("kriterien")] + list(s.get("auditoren", [])) + [None] * (6 - len(s.get("auditoren", []))) + [s.get("partner"), s.get("notiz")]
        for c, v in enumerate(werte, 1):
            if v is not None:
                ws.cell(row=r, column=c, value=v)
    _tabelle(ws, "AuditplanSessions", f"A4:{get_column_letter(len(OPT_PLAN))}254")
    cm = wb.create_sheet("Control-Mapping")
    for c, t in enumerate(OPT_MAP, 1):
        cm.cell(row=4, column=c, value=t)
    for i in range(500):
        cm.cell(row=5 + i, column=6, value=f'=IFERROR(VLOOKUP(A{5 + i},AuditplanSessions[[Session-ID]:[Datum]],3,FALSE),"")')
    for i, m in enumerate(mappings):
        r = 5 + i
        for c, k in enumerate(["id", "thema", "prozess", "ziele", "norm", None, "standort", "minuten", "status", "stichprobe", "ergebnis",
                               "auditor", "hinweise"], 1):
            if k and m.get(k) is not None:
                cm.cell(row=r, column=c, value=m[k])
    _tabelle(cm, "ControlMappings", f"A4:{get_column_letter(len(OPT_MAP))}504")
    _hilfsblaetter(wb, team)
    wb.save(path)
