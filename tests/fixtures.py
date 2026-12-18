"""Erzeugt kleine Testvorlagen im Stil der vorhandenen Formulare (Legacy-Formularfelder,
DOCVARIABLE-Kopfzeile), damit die Tests ohne die echten Vorlagen laufen."""
from pathlib import Path

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import qn

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _formtext(name, value="", fmt_type=None, fmt=None):
    ti = "<w:textInput>"
    if fmt_type:
        ti += f'<w:type w:val="{fmt_type}"/>'
    if fmt:
        ti += f'<w:format w:val="{fmt}"/>'
    ti += "</w:textInput>"
    shown = value or " " * 5
    return [
        f'<w:r {W}><w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="{name}"/><w:enabled/>'
        f'<w:calcOnExit w:val="0"/>{ti}</w:ffData></w:fldChar></w:r>',
        f'<w:r {W}><w:instrText xml:space="preserve"> FORMTEXT </w:instrText></w:r>',
        f'<w:r {W}><w:fldChar w:fldCharType="separate"/></w:r>',
        f'<w:r {W}><w:t xml:space="preserve">{shown}</w:t></w:r>',
        f'<w:r {W}><w:fldChar w:fldCharType="end"/></w:r>',
    ]


def _dropdown(name, entries):
    le = "".join(f'<w:listEntry w:val="{e}"/>' for e in entries)
    return [
        f'<w:r {W}><w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="{name}"/><w:enabled/>'
        f'<w:calcOnExit w:val="0"/><w:ddList>{le}</w:ddList></w:ffData></w:fldChar></w:r>',
        f'<w:r {W}><w:instrText xml:space="preserve"> FORMDROPDOWN </w:instrText></w:r>',
        f'<w:r {W}><w:fldChar w:fldCharType="separate"/></w:r>',
        f'<w:r {W}><w:fldChar w:fldCharType="end"/></w:r>',
    ]


def _checkbox(name):
    return [
        f'<w:r {W}><w:fldChar w:fldCharType="begin"><w:ffData><w:name w:val="{name}"/><w:enabled/>'
        f'<w:calcOnExit w:val="0"/><w:checkBox><w:sizeAuto/><w:default w:val="0"/></w:checkBox></w:ffData></w:fldChar></w:r>',
        f'<w:r {W}><w:instrText xml:space="preserve"> FORMCHECKBOX </w:instrText></w:r>',
        f'<w:r {W}><w:fldChar w:fldCharType="separate"/></w:r>',
        f'<w:r {W}><w:fldChar w:fldCharType="end"/></w:r>',
    ]


def _para(doc, label, runs):
    p = doc.add_paragraph(label + ": ")
    for r in runs:
        p._p.append(parse_xml(r))


def stammdatenblatt(path: Path):
    doc = Document()
    hdr = doc.sections[0].header
    hp = hdr.paragraphs[0]
    hp.text = "Organisation: "
    hp._p.append(parse_xml(f'<w:fldSimple {W} w:instr=" DOCVARIABLE Organisation \\* MERGEFORMAT "><w:r><w:t>Leer</w:t></w:r></w:fldSimple>'))
    hp.add_run("  Audits (ZA): ")
    hp._p.append(parse_xml(f'<w:fldSimple {W} w:instr=" DOCVARIABLE ZAListe \\* MERGEFORMAT "><w:r><w:t>Leer</w:t></w:r></w:fldSimple>'))
    doc.add_paragraph("Stammdatenblatt (Testvorlage)")
    _para(doc, "Organisation", _formtext("Organisation"))
    _para(doc, "Straße", _formtext("Strasse"))
    _para(doc, "Land", _formtext("Land", "Deutschland"))
    _para(doc, "Von", _formtext("Von", "", "date", "yyyy-MM-dd"))
    _para(doc, "Bis", _formtext("Bis", "", "date", "yyyy-MM-dd"))
    _para(doc, "Standard", _dropdown("Standard1", ["---", "ISO 9001", "ISO 14001"]))
    _para(doc, "Auditart", _dropdown("Auditart1", ["---", "Voraudit", "Zertifizierungsaudit", "1. Überwachungsaudit"]))
    _para(doc, "Stichprobe Nein", _checkbox("StichprobeAnwNein"))
    _para(doc, "Stichprobe Ja", _checkbox("StichprobeAnwJa"))
    _para(doc, "Mitarbeiter", _formtext("Mitarbeiter", "0", "number", "0"))
    _para(doc, "Auditleiter", _formtext("Auditleiter"))
    s = doc.settings.element
    s.append(parse_xml(f'<w:docVars {W}><w:docVar w:name="Organisation" w:val="Leer"/><w:docVar w:name="ZAListe" w:val="Leer"/></w:docVars>'))
    doc.save(path)


def notizen_englisch(path: Path):
    """Englische Variante: Auswahllisten mit anderen Texten in gleicher Reihenfolge."""
    doc = Document()
    _para(doc, "Organisation", _formtext("Organisation"))
    _para(doc, "Audit type", _dropdown("Auditart1", ["---", "Preaudit", "Certification audit", "1. Surveillance audit",
                                                    "2. Surveillance audit", "3. Surveillance audit", "4. Surveillance audit",
                                                    "5. Surveillance audit", "Re-certification audit", "Special audit",
                                                    "Extension audit", "Follow-up audit", "Transfer audit", "Short-notice audit"]))
    _para(doc, "Auditor", _formtext("Auditor"))
    doc.save(path)


def notizen_mit_sessions(path: Path):
    """Notizen mit „Kurze Zusammenfassung der Audit-Sessions“: Kopf-Tabelle, Daten in eigener Tabelle darunter."""
    doc = Document()
    _para(doc, "Auditor", _formtext("Auditor"))
    t = doc.add_table(rows=3, cols=3)
    t.cell(0, 0).text = "Kurze Zusammenfassung der Audit-Sessions"
    t.cell(1, 0).text = "Jeder Auditor muss eine kurze Zusammenfassung aufzeichnen."
    t.cell(2, 0).text = "Audit Session ID"
    t.cell(2, 1).text = "Beschreibung"
    t.cell(2, 2).text = "Zusätzlich auditierte Anforderungen"
    doc.add_paragraph("")
    doc.add_table(rows=1, cols=3)
    doc.save(path)


def ohne_kopfzeile(path: Path):
    doc = Document()
    doc.add_paragraph("Anlage ohne Kopfzeile. Organisation laut Platzhalter: {{Organisation}}.")
    doc.save(path)


def anlage_mit_leerer_kopftabelle(path: Path):
    doc = Document()
    hdr = doc.sections[0].header
    t = hdr.add_table(rows=2, cols=2, width=doc.sections[0].page_width - doc.sections[0].left_margin - doc.sections[0].right_margin)
    t.cell(0, 0).text = "Organisation"
    t.cell(1, 0).text = "Audits (ZA)"
    doc.add_paragraph("Betriebsstätten")
    doc.save(path)


def _cell_runs(cell, runs):
    p = cell.paragraphs[0]
    for r in runs:
        p._p.append(parse_xml(r))


def auditbericht(path: Path):
    """Auditbericht mit Ergebnistabelle (clause_/result_), NC-Zählung und VP/PA-Tabellen."""
    doc = Document()
    doc.add_paragraph("Auditbericht (Testvorlage)")
    t = doc.add_table(rows=28, cols=4)
    for i in range(28):
        for s in (1, 2):
            _cell_runs(t.cell(i, (s - 1) * 2), _formtext(f"clause_{i + 4}_{s}"))
            _cell_runs(t.cell(i, (s - 1) * 2 + 1), _formtext(f"result_{i + 4}_{s}"))
    _para(doc, "NC A", _formtext("nNCA1"))
    _para(doc, "NC B", _formtext("nNCB1"))
    _para(doc, "NK-Berichte", _formtext("nIssNCReports"))
    for kopf in ("VP (Verbesserungspotenzial)", "PA (Positive Aspekte / Good Practice)"):
        h = doc.add_table(rows=1, cols=4)
        for j, txt in enumerate(["Nr.", kopf, "Bereich / Prozess", "Norm: Forderung"]):
            h.cell(0, j).text = txt
        doc.add_paragraph()
        doc.add_table(rows=2, cols=4)
    doc.save(path)


def nk_formular(path: Path):
    doc = Document()
    doc.add_paragraph("Management einer Nichtkonformität (Testvorlage)")
    _para(doc, "Organisation", _formtext("Organisation"))
    _para(doc, "Nr.", _formtext("nNC"))
    _para(doc, "von", _formtext("nNCtotal"))
    _para(doc, "Einstufung", _dropdown("Einstufung", ['NC A  (&quot;major&quot;)', 'NC B  (&quot;minor&quot;)']))
    _para(doc, "Sachverhalt", _formtext("Sachverhalt"))
    _para(doc, "Anforderungen", _formtext("Anforderungen"))
    _para(doc, "Ausgestellt", _formtext("Ausgestellt", "", "date", "yyyy-MM-dd"))
    doc.save(path)


def zertifikatsbestellung(path: Path):
    doc = Document()
    doc.add_paragraph("Zertifikatsbestellung (Testvorlage)")
    _para(doc, "Organisation", _formtext("Organisation"))
    _para(doc, "Geltungsbereich", _formtext("Geltungsbereich"))
    _para(doc, "Weitere Sprache", _formtext("SpracheE"))
    _para(doc, "Geltungsbereich Englisch", _formtext("ScopeE"))
    doc.save(path)


def zertifikatsbestellung_sprachen(path: Path):
    """Wie A00F261: Hauptstandort mit fünf Sprachzeilen und zwei Karteikarten „Standort-Nr.:“ (synthetisch)."""
    doc = Document()
    doc.add_paragraph("Zertifikatsbestellung (Testvorlage mit Sprachen)")
    _para(doc, "Organisation", _formtext("Organisation"))
    _para(doc, "Erste Sprache", _formtext("Sprache") + _formtext("Geltungsbereich"))
    for spr, sc in (("SpracheE", "ScopeE"), ("Sprache3", "Scope3"), ("Sprache4", "Scope4"), ("Sprache5", "Scope5")):
        _para(doc, "Weitere Sprache", _formtext(spr) + _formtext(sc))
    _karten(doc, 2)
    doc.save(path)


def _karten(doc, anzahl):
    for nr in range(1, anzahl + 1):
        k = doc.add_table(rows=11, cols=5)
        k.cell(0, 2).text = "Registriernummer:"
        for r in range(1, 5):
            k.cell(r, 1).merge(k.cell(r, 4))
        for r, txt in enumerate(["Standort-Nr.:", "Firmierung:", "Straße:", "PLZ Ort", "Land:"]):
            k.cell(r, 0).text = txt
        for r, spr in ((5, "Deutsch"), (7, "Englisch"), (9, "")):
            k.cell(r, 0).text = "Geltungsbereich Sprache:"
            k.cell(r, 1).text = spr
            k.cell(r + 1, 0).merge(k.cell(r + 1, 4))
        k.cell(0, 1).text = str(nr)
        doc.add_paragraph()


def standortdokument(path: Path):
    """Tabelle mit Musterzeile „Standort“ (wie A00F200) und Karteikarten „Standort-Nr.:“ (wie A00F261)."""
    doc = Document()
    doc.add_paragraph("Standorte (Testvorlage)")
    t = doc.add_table(rows=3, cols=5)
    for j, txt in enumerate(["Standort", "Von", "Bis", "Personen", "Dauer"]):
        t.cell(0, j).text = txt
    _cell_runs(t.cell(1, 0), _formtext("Standort"))
    _cell_runs(t.cell(1, 1), _formtext("TextDate1", "", "date", "yyyy-MM-dd"))
    _cell_runs(t.cell(1, 2), _formtext("TextDate2", "", "date", "yyyy-MM-dd"))
    _cell_runs(t.cell(1, 3), _formtext("", "0", "number", "0"))
    _cell_runs(t.cell(1, 4), _formtext("", "0,00", "number", "0,00"))
    t.cell(2, 0).text = "Gesamt"
    _para(doc, "Anzahl Standorte", _formtext("nSites", "1"))
    for nr in (1, 2):
        # Aufbau wie die Karte in A00F261: Kopf mit Registriernummer (Zelle 4), Anschrift, je Sprache eine Zeile
        # (Sprache, PDF, A3, A4) und darunter eine Zeile über die ganze Breite für den Geltungsbereich
        k = doc.add_table(rows=11, cols=5)
        k.cell(0, 2).text = "Registriernummer:"
        for r in range(1, 5):
            k.cell(r, 1).merge(k.cell(r, 4))
        for r, txt in enumerate(["Standort-Nr.:", "Firmierung:", "Straße:", "PLZ Ort", "Land:"]):
            k.cell(r, 0).text = txt
        for r, spr in ((5, "Deutsch"), (7, "Englisch"), (9, "")):
            k.cell(r, 0).text = "Geltungsbereich Sprache:"
            k.cell(r, 1).text = spr
            k.cell(r + 1, 0).merge(k.cell(r + 1, 4))
        k.cell(0, 1).text = str(nr)
        doc.add_paragraph()
    doc.save(path)


def _complex(instr_parts, shown):
    """Verschachteltes Word-Feld: instr_parts = Text oder fertige XML-Elemente (z. B. fldSimple)."""
    rs = [f'<w:r {W}><w:fldChar w:fldCharType="begin"/></w:r>']
    for p in instr_parts:
        rs.append(p if p.startswith("<") else f'<w:r {W}><w:instrText xml:space="preserve">{p}</w:instrText></w:r>')
    rs += [f'<w:r {W}><w:fldChar w:fldCharType="separate"/></w:r>',
           f'<w:r {W}><w:t xml:space="preserve">{shown}</w:t></w:r>',
           f'<w:r {W}><w:fldChar w:fldCharType="end"/></w:r>']
    return rs


def _simple_ref(name, shown="---"):
    return f'<w:fldSimple {W} w:instr=" REF {name} \\* MERGEFORMAT "><w:r><w:t>{shown}</w:t></w:r></w:fldSimple>'


def berechnete_felder(path: Path):
    """Wie A00F200/A00F207: IF/REF-Felder mit Standards, Formel, roter Von/Bis-Hinweis (Textmarke DateWarning)."""
    doc = Document()
    _para(doc, "Standard", _dropdown("Standard1", ["---", "ISO 9001", "ISO 14001", "Sonstiges"]) + _formtext("Stand1"))
    _para(doc, "Von", _formtext("Von", "2100-12-31", "date", "yyyy-MM-dd") + _formtext("Bis", "2000-01-01", "date", "yyyy-MM-dd"))
    _para(doc, "NC", _formtext("nNCA1", "0", "number") + _formtext("nNCA2", "0", "number"))
    # IF {REF Standard1}="Sonstiges" {REF Stand1} "{REF Standard1} : {REF Stand1}"
    _para(doc, "Kopf", _complex([" IF ", _simple_ref("Standard1"), '="Sonstiges" ', _simple_ref("Stand1"), ' "',
                                  _simple_ref("Standard1"), " : ", _simple_ref("Stand1"), '" \\* MERGEFORMAT '], "--- : ---"))
    _para(doc, "Summe", _complex([" =nNCA1+nNCA2 \\# \"#.##0\" "], "   0"))
    p = doc.add_paragraph()
    p._p.append(parse_xml(f'<w:bookmarkStart {W} w:id="900" w:name="DateWarning"/>'))
    p._p.append(parse_xml(f'<w:r {W}><w:rPr><w:b/><w:color w:val="FF0000"/></w:rPr><w:t>ACHTUNG! Fehler bei Von/Bis</w:t></w:r>'))
    p._p.append(parse_xml(f'<w:bookmarkEnd {W} w:id="900"/>'))
    doc.save(path)


def freigabeprotokoll(path: Path):
    """Je Standard ein Exemplar: Felder ohne Nummer gehören zum jeweiligen Standard."""
    doc = Document()
    _para(doc, "Organisation", _formtext("Organisation"))
    _para(doc, "Standard/Norm", _formtext("Standard"))
    _para(doc, "Ausgabe", _formtext("Stand"))
    _para(doc, "Zertifikatsnummer (TP)", _formtext("ZNR"))
    _para(doc, "Audit-Nr. (ZA)", _formtext("ZA"))
    _para(doc, "Verantw. Auditor", _formtext("VerAuditor"))
    _para(doc, "NC A", _formtext("nNCA"))
    _para(doc, "Alle Standards", _formtext("Standard1") + _formtext("Standard2"))
    _para(doc, "Das Auditteam empfiehlt", _dropdown("TeamEmpfehlung", ["--- Bitte auswählen ---", "die Erteilung", "den Fortbestand"]))
    doc.save(path)


def auditplan(path: Path):
    """Plan-Tabelle wie in A00F206: Kopf „Audittag (Datum)“, Spaltenköpfe, Leerzeilen, Fußnote."""
    doc = Document()
    doc.add_paragraph("Auditplan (Testvorlage)")
    t = doc.add_table(rows=5, cols=7)
    t.rows[0].cells[0].text = "Audittag (Datum)"
    for c, txt in zip(t.rows[1].cells, ["Nr.", "Uhrzeit1)", "Standort", "Prozesse", "Auditor", "Gesprächspartner", "Normforderungen"]):
        c.text = txt
    t.rows[4].cells[0].text = "1) von  bis; Umstellungen sind möglich"
    doc.add_paragraph("Verteiler")
    doc.save(path)


def teilnehmerliste(path: Path):
    doc = Document()
    k = doc.add_table(rows=2, cols=4)
    k.rows[0].cells[0].text = "Teilnehmerliste"
    k.rows[1].cells[0].text = "Name"
    doc.add_paragraph("")
    doc.add_table(rows=1, cols=4)
    doc.save(path)


def unabhaengigkeit(path: Path):
    """Wie A00F202: oben unbenannte Datumsfelder, darunter Namensfelder Auditteam<n>."""
    doc = Document()
    doc.add_paragraph("Unabhängigkeitsbestätigung (Testvorlage)")
    t = doc.add_table(rows=2, cols=2)
    _cell_runs(t.cell(0, 0), _formtext("", "", "date", "yyyy-MM-dd"))
    _cell_runs(t.cell(0, 1), _formtext("", "", "date", "yyyy-MM-dd"))
    _cell_runs(t.cell(1, 0), _formtext("Auditteam2"))
    _cell_runs(t.cell(1, 1), _formtext("Auditteam3"))
    doc.save(path)


def assets_1b(path: Path, alt: bool = False):
    """Synthetische BNetzA-Anlage (Aufbau wie „Assets 1b“): Kennzeichnung, Abschnittstabelle mit leeren Zeilen,
    Bearbeitung. alt=True: Vorjahresfassung mit Daten (mehr Zeilen als die Vorlage)."""
    doc = Document()
    t = doc.add_table(rows=3, cols=2, style="Table Grid")
    t.cell(0, 0).merge(t.cell(0, 1)).text = "1.1 Kennzeichnung der Anlage"
    t.cell(1, 0).text = "Nummer"
    t.cell(2, 0).text = "Stand"
    if alt:
        t.cell(1, 1).text = "ANL-1"
        t.cell(2, 1).text = "01.01.2020"
    doc.add_paragraph("")
    t2 = doc.add_table(rows=7, cols=4, style="Table Grid")
    for i, h in enumerate(["1.3 Assets", "Anzahl", "(Re-)Zert 2024" if alt else "(Re-)Zert 2027", "ÜA 1"]):
        t2.cell(0, i).text = h
    t2.cell(1, 0).merge(t2.cell(1, 3)).text = "Informationssysteme"
    t2.cell(4, 0).merge(t2.cell(4, 3)).text = "Infrastruktur"
    if alt:
        t2.cell(2, 0).text, t2.cell(2, 1).text, t2.cell(2, 2).text = "SCADA", "2", "X"
        t2.cell(3, 0).text, t2.cell(3, 1).text = "Leitstelle", "1"
        t2.cell(5, 0).text, t2.cell(5, 1).text = "Router", "4"
        r = t2.add_row()  # dritte Zeile im Abschnitt Infrastruktur
        r.cells[0].text, r.cells[1].text = "Firewall", "2"
        r2 = t2.add_row()
        r2.cells[0].text = "Switch"
    doc.add_paragraph("")
    t3 = doc.add_table(rows=3, cols=2, style="Table Grid")
    t3.cell(0, 0).merge(t3.cell(0, 1)).text = "Bearbeitung"
    t3.cell(1, 0).text = "Datum"
    t3.cell(2, 0).text = "Bearbeiter"
    if alt:
        t3.cell(1, 1).text = "01.01.2020"
        t3.cell(2, 1).text = "Vorgänger"
    doc.save(path)


def _abschnittswechsel(doc, frei: bool):
    """Absatz mit fortlaufendem Abschnittswechsel; frei=True: Abschnitt ist vom Formularschutz ausgenommen."""
    from docx.oxml import OxmlElement
    p = doc.add_paragraph()
    ppr = p._p.get_or_add_pPr()
    sp = OxmlElement("w:sectPr")
    typ = OxmlElement("w:type")
    typ.set(qn("w:val"), "continuous")
    sp.append(typ)
    if frei:
        fp = OxmlElement("w:formProt")
        fp.set(qn("w:val"), "0")
        sp.append(fp)
    ppr.append(sp)
    return p


def _versteckt(doc, text):
    from docx.oxml import OxmlElement
    p = doc.add_paragraph()
    r = p.add_run(text)
    rpr = r._r.get_or_add_rPr()
    rpr.append(OxmlElement("w:vanish"))
    return p


def bericht_mit_freitext(path: Path):
    """Wie A00F207: Freitextabschnitte (formProt 0) „Firmenprofil“ und „Zusammenfassung“ mit ausgeblendeten
    Ausfüllhinweisen und Platzhalter; dazu ein freier Abschnitt unter einer Tabelle (keine Zusammenfassung)."""
    doc = Document()
    _para(doc, "Organisation", _formtext("Organisation"))
    doc.add_paragraph("Firmenprofil")
    _versteckt(doc, "Firmenprofil mit folgenden Angaben:")
    _versteckt(doc, "Produktpalette")
    _abschnittswechsel(doc, False)
    doc.add_paragraph("")
    doc.add_paragraph("<Beliebig bearbeitbarer Text>")
    _abschnittswechsel(doc, True)
    doc.add_paragraph("Zusammenfassung")
    _versteckt(doc, "Hervorzuhebende Aspekte des Audits")
    _abschnittswechsel(doc, False)
    doc.add_paragraph("<Beliebig bearbeitbarer Text>")
    _abschnittswechsel(doc, True)
    t = doc.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "Nr.", "VP (Verbesserungspotenzial)"
    _abschnittswechsel(doc, True)
    doc.add_paragraph("Schluss")
    doc.save(str(path))


def _cb_sdt():
    """Inhaltssteuerelement-Kontrollkästchen (w14:checkbox) wie in A00F500."""
    return parse_xml(
        '<w:sdt xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"><w:sdtPr>'
        '<w14:checkbox><w14:checked w14:val="0"/><w14:checkedState w14:val="2612" w14:font="MS Gothic"/>'
        '<w14:uncheckedState w14:val="2610" w14:font="MS Gothic"/></w14:checkbox></w:sdtPr>'
        '<w:sdtContent><w:r><w:t>☐</w:t></w:r></w:sdtContent></w:sdt>')


def _cbzelle(cell, text_davor=""):
    p = cell.paragraphs[0]
    if text_davor:
        p.add_run(text_davor)
    p._p.append(_cb_sdt())


def transfercheckliste(path: Path):
    """Synthetischer Nachbau des Aufbaus der Transfer-Checkliste (nur Beschriftungen, keine echten Inhalte)."""
    doc = Document()
    t = doc.add_table(rows=3, cols=4)
    t.cell(0, 0).text = "Firmenname:"; t.cell(1, 0).text = "Auftragsnummer:"; t.cell(1, 2).text = "ZA-Nummer"
    t.cell(2, 0).text = "Auditbeauftragter:"
    t = doc.add_table(rows=3, cols=4)
    t.cell(0, 0).text = "Pre-Transfer-Auditor:"; t.cell(0, 2).text = "Regelwerk:"
    t.cell(1, 0).text = "Datum des Pre-Transfer-Reviews:"; t.cell(1, 2).text = "Auditsprache:"
    t.cell(2, 0).text = "Bestätigung der Unabhängigkeit des Pre-Transfer-Auditors:"
    zeilen = ["Von der Organisation einzureichende Informationen", "Begründung des Antrages auf Transfer des Zertifikates:",
              "Auf welche Zertifizierungsstandards bezieht sich der angestrebte Transfer?",
              "Bestätigung, dass die Zertifizierung des Kunden in den akkreditierten Bereich fällt.",
              "Bestätigung, dass der akkreditierte Umfang in den MLA-Bereich fällt.", "Derzeitiger Geltungsbereich:",
              "IAF-/EA-Scope/Technischer Bereich", "Gibt es Ausschlüsse? Falls ja, welche?", "Ist das derzeitige Zertifikat gültig?",
              "ausgestellt von (Name der Zertifizierungsstelle):", "gültig bis:", "Für welche Standorte wird der Transfer durchgeführt?",
              "Liegen die Auditberichte aus der letzten Zertifizierungsperiode vor?", "Wurden alle wesentlichen Nichtkonformitäten geschlossen?",
              "Wurden die letzten Überwachungsaudits fristgerecht durchgeführt?", "Ist ein gültiges dokumentiertes (Q)M-System vorhanden?",
              "Gibt es ein eingeführtes System zum Umgang mit Beschwerden?", "Liegt das bisherige Auditprogramm vor?",
              "Liegen aktuelle Vereinbarungen der Organisation mit Behörden vor?"]
    t = doc.add_table(rows=len(zeilen), cols=4)
    mit_jn = {3, 4, 7, 8, 12, 13, 14, 15, 16, 17, 18}
    for i, z in enumerate(zeilen):
        t.cell(i, 0).text = z
        if i in (5, 8):
            t.cell(i, 1).text = "Hinweis: ggf. auf beiliegendes Zertifikat verweisen."
        if i == 12:
            c = t.cell(i, 1)
            c.text = "Hinweis: Falls nein, Neuzertifizierung."
            for art in ("(Re)-Zertifizierungsaudit", "Überwachungsaudit 1", "Überwachungsaudit 2"):
                p = c.add_paragraph()
                p._p.append(_cb_sdt())
                p.add_run(" " + art)
                c.add_paragraph("Bericht                     Datum: ")
        if i == 15:
            t.cell(i, 1).text = "Hinweis: Masterliste"
            t.cell(i, 1).add_paragraph("Dokument                 Rev.:")
        if i in mit_jn:
            _cbzelle(t.cell(i, 2)); _cbzelle(t.cell(i, 3))
    t = doc.add_table(rows=4, cols=3)
    t.cell(0, 1).text = "Die Auswertung der vorgelegten Nachweise lässt den Schluss zu, dass die Voraussetzungen gegeben sind."
    t.cell(1, 1).text = "Ja"; t.cell(1, 2).text = "Nein"
    t.cell(2, 0).text = "Transfer empfohlen"; _cbzelle(t.cell(2, 1)); _cbzelle(t.cell(2, 2))
    t.cell(3, 0).text = "Erteilung des Zertifikats"; _cbzelle(t.cell(3, 1)); _cbzelle(t.cell(3, 2))
    t = doc.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Falls der Transfer nicht empfohlen wird, bitte kurz begründen."
    t = doc.add_table(rows=5, cols=3)
    t.cell(0, 0).text = "Das Pre-Transfer-Review wurde nicht vor Ort durchgeführt, weil:"
    t.cell(3, 0).text = "Das Pre-Transfer-Review wurde vor Ort durchgeführt, weil:"
    for i, z in enumerate(["Die Organisation ist bekannt.", "Es besteht Kontakt.", "Sonstiges:", "Begründung:",
                           "Auditabrechnung beim Vor-Ort-Besuch erforderlich"]):
        _cbzelle(t.cell(i, 1)); t.cell(i, 2).text = z
    t = doc.add_table(rows=2, cols=3)
    t.cell(1, 0).text = "Ort / Datum"; t.cell(1, 2).text = "Name Pre-Transfer-Auditor"
    t = doc.add_table(rows=3, cols=3)
    t.cell(0, 1).text = "Ja"; t.cell(0, 2).text = "Nein"
    t.cell(1, 0).text = "Transfer akzeptiert"; _cbzelle(t.cell(1, 1)); _cbzelle(t.cell(1, 2))
    t.cell(2, 0).text = "Erteilung des Zertifikats"; _cbzelle(t.cell(2, 1)); _cbzelle(t.cell(2, 2))
    t = doc.add_table(rows=1, cols=2)
    t.cell(0, 0).text = "Falls der Transfer nicht akzeptiert wird, bitte kurz begründen."
    t = doc.add_table(rows=2, cols=3)
    t.cell(1, 0).text = "Ort / Datum"; t.cell(1, 2).text = "Name Freigeber"
    doc.save(str(path))


def anlage_zusatzaufwand(path: Path):
    """Nachbau der Struktur „Anlage Zusatzaufwand“: leere Zellen, „□“, Tabulatorlinien, nur „Land“ als Feld."""
    doc = Document()
    hdr = doc.sections[0].header
    t = hdr.add_table(rows=4, cols=2, width=doc.sections[0].page_width - doc.sections[0].left_margin - doc.sections[0].right_margin)
    t.cell(0, 0).text = "Zusatzaufwand"
    for i, lab in enumerate(("Organisation", "Audits (ZA):", "Stand:"), start=1):
        t.cell(i, 0).text = lab
    b = doc.add_table(rows=0, cols=2)

    def zeile(a, c=""):
        r = b.add_row()
        r.cells[0].text = a
        r.cells[1].text = c
        return r
    zeile("Stammdaten der Organisation")
    zeile("Name der Organisation")
    zeile("Straße")
    r = zeile("PLZ / Ort / Land", "/ ")
    _cell_runs(r.cells[1], _formtext("Land", "Deutschland"))
    zeile("Ansprechpartner")
    zeile("Begründung des Zusatzaufwand")
    zeile("Im Audit vor Ort am  wurden Abweichungen festgestellt, welche")
    zeile("□", "eine NC Bearbeitung")
    zeile("□", "ein Nachaudit")
    zeile("□", "Zusatzaufwand allgemein (z.B. durch Schulungen)")
    zeile("  □", "Einweisung in interne Verfahren der Organisation")
    n = doc.add_table(rows=0, cols=3)
    for werte in (("Notwendiger Zusatzaufwand", "", ""), ("Tätigkeit", "Anzahl der NCs", "1h Aufwand pro NC"),
                  ("NC Bearbeitung", "\t", ""), ("Nachaudit", "-", ""), ("Zusatzaufwand allgemein", "", "")):
        r = n.add_row()
        for i, w in enumerate(werte):
            r.cells[i].text = w
    u = doc.add_table(rows=2, cols=2)
    for i, rolle in enumerate(("Unterschrift Auditteamleiter", "Unterschrift Vertreter der Organisation")):
        c = u.cell(i, 0)
        c.text = "\tDatum:\t"
        c.add_paragraph("\tName:\t")
        u.cell(i, 1).text = rolle
    doc.save(path)


def dqs_remote_bewertung(path: Path):
    """Synthetische Nachbildung des DQS-Formulars CF33 (Bewertung Remote-Audit): 28 unbenannte Textfelder
    (eines mit doppeltem Namen und Textmarke hinter dem Feldbeginn) und 55 Kontrollkästchen ohne Kennung."""
    doc = Document()
    doc.add_paragraph("Risk assessment for remote audits")
    p = doc.add_paragraph("Organisation: ")
    p._p.append(parse_xml(f'<w:bookmarkStart {W} w:id="90" w:name="Firmenname"/>'))
    runs = _formtext("Text22")
    p._p.append(parse_xml(runs[0]))
    p._p.append(parse_xml(f'<w:bookmarkStart {W} w:id="91" w:name="Text22"/>'))
    for r in runs[1:]:
        p._p.append(parse_xml(r))
    p._p.append(parse_xml(f'<w:bookmarkEnd {W} w:id="91"/>'))
    for i in range(6):
        _para(doc, f"Kopf {i}", _formtext(""))
    doc.add_paragraph("Die Fernbewertung wird für reguläre Audits aus folgenden Gründen eingesetzt:")
    for i in range(55):
        doc.add_paragraph(f"Kästchen {i} ")._p.append(_cb_sdt())
    for i in range(21):
        _para(doc, f"Text {i}", _formtext("Text22" if i % 5 == 0 else ""))
    doc.save(path)


def _brief_sdt(tag: str, text: str, block: bool = False) -> str:
    inhalt = f'<w:r><w:t>{text}</w:t></w:r>'
    if block:
        inhalt = f'<w:p>{inhalt}</w:p>'
    return (f'<w:sdt {W}><w:sdtPr><w:alias w:val="{tag.title()}"/><w:tag w:val="{tag}"/><w:id w:val="{abs(hash(tag)) % 90000}"/>'
            f'{"" if block else "<w:text/>"}</w:sdtPr><w:sdtContent>{inhalt}</w:sdtContent></w:sdt>')


def geschaeftspapier(path: Path):
    """Synthetisches Geschäftspapier mit Inhaltssteuerelementen wie Bens Briefvorlage (Briefkopf, Betreff, Brieftext)."""
    doc = Document()
    doc.add_paragraph("Muster Consulting · Weg 1 · 12345 Musterstadt")
    for tag in ("FIRMA", "ANSPRECHPERSON", "STRASSE", "ORT", "LAND"):
        doc.add_paragraph()._p.append(parse_xml(_brief_sdt(tag, f"[{tag.title()}]")))
    p = doc.add_paragraph("Ihr Zeichen: ")
    p._p.append(parse_xml(_brief_sdt("REFERENZ", "[Referenz]")))
    p.add_run("\tMusterstadt, ")
    p._p.append(parse_xml(_brief_sdt("DATUM", "[Datum]")))
    doc.add_paragraph()._p.append(parse_xml(_brief_sdt("BETREFF", "[Betreff]")))
    doc.add_paragraph()._p.append(parse_xml(_brief_sdt("ANREDE", "Sehr geehrte Damen und Herren,")))
    doc.element.body.find(qn("w:sectPr")).addprevious(parse_xml(_brief_sdt("BRIEFTEXT", "[Brieftext]", block=True)))
    doc.add_paragraph("Mit freundlichen Grüßen")
    doc.add_paragraph()
    doc.add_paragraph("Max Muster")
    doc.add_paragraph()._p.append(parse_xml(_brief_sdt("ANLAGEN", "[Anlagen, falls vorhanden]")))
    doc.save(path)


def dqs_auditplan_docx(path: Path, stufe1: bool):
    """Synthetischer DQS-Auditplan (wird im Test per LibreOffice zu PDF): Kopf, je Tag „Auditdatum:“ + Zeitplan-Tabelle,
    Zusammenfassung der Auditzeit."""
    from docx.enum.section import WD_ORIENT
    from docx.shared import Cm, Pt
    doc = Document()
    sec = doc.sections[0]
    sec.orientation, sec.page_width, sec.page_height = WD_ORIENT.LANDSCAPE, Cm(29.7), Cm(21)
    sec.left_margin = sec.right_margin = Cm(1)
    doc.styles["Normal"].font.size = Pt(8)
    doc.add_paragraph("Auditplan")
    doc.add_paragraph("ISO 27001:2022")
    doc.add_paragraph("Stufe 1 Audit" if stufe1 else "Stufe 2-Audit")
    doc.add_paragraph("Auditdatum 10.02.2027 - 10.02.2027" if stufe1 else "Auditdatum 15.03.2027 - 16.03.2027")
    doc.add_paragraph("Auditteam Max Prüfer(Teamleiter)")
    doc.add_paragraph("Muster GmbH 01.01.2027 AuditPlan")
    doc.add_paragraph("DQS GmbH Musterzeile")
    doc.add_paragraph("Auditzeitplan")
    kopf = ["Zeit", "Ort", "Thema / Prozess", "Auditregelwerk(e)", "Referenz", "Abteilung", "Teilnehmer", "Auditor(en)", "Remote"]
    tage = ([("10.02.2027", [("09:00 - 10:00", "Kontext", "4.1; 4.2", "Nein"), ("10:00 - 10:30", "Mittagspause", "", "Nein"),
                             ("10:30 - 12:00", "Risikomanagement", "6.1; 8.2", "Ja")])] if stufe1 else
            [("15.03.2027", [("08:00 - 12:00", "Zugangssteuerung", "A.5.15; A.5.16", "Nein")]),
             ("16.03.2027", [("08:00 - 10:00", "Physische Sicherheit", "A.7.01", "Nein")])])
    for datum, zeilen in tage:
        doc.add_paragraph(f"Auditdatum: {datum}")
        t = doc.add_table(rows=1 + len(zeilen), cols=len(kopf))
        t.style = "Table Grid"
        for c, k in zip(t.rows[0].cells, kopf):
            c.text = k
        for r, (zeit, thema, ref, remote) in zip(t.rows[1:], zeilen):
            werte = [zeit, "4711\nMusterstadt", thema, "ISO 27001:2022" if ref else "", ref, "IT" if "Risiko" in thema else "",
                     "Frau Muster" if "Risiko" in thema else "", "Max\nPrüfer", remote]
            for c, v in zip(r.cells, werte):
                c.text = v
        doc.add_page_break()
    doc.add_paragraph("Zusammenfassung der Auditzeit")
    s = doc.add_table(rows=1 + len(tage), cols=2)
    s.style = "Table Grid"
    s.rows[0].cells[0].text, s.rows[0].cells[1].text = "Zusammenfassung der Auditzeit", "Max Prüfer (Auditleiter)"
    for r, (datum, zeilen) in zip(s.rows[1:], tage):
        r.cells[0].text, r.cells[1].text = datum, {"10.02.2027": "2.5 Stunden", "15.03.2027": "4 Stunden"}.get(datum, "2 Stunden")
    doc.save(path)


def dqs_iso_checkliste(path):
    """Nachbau der DQS-Checkliste ISMS_F003 (Aufbau wie das Original, nur drei Controls)."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Annex A"
    ws["B1"], ws["C1"], ws["E1"], ws["F1"] = "AZ/ Ref:", "123456", "Auditor", "Name Lead Auditor, ggf. Co-Auditor"
    ws["B2"], ws["C2"] = "Unternehmen/company:", "DQS GmbH"
    ws["B4"], ws["C4"], ws["B5"], ws["C5"] = "Monat/Month:", 1, "Jahr/Year:", 2026
    ws["D7"] = "Deutsch"
    zeilen = [("P01-01", "5.1", "A.5.01\nInformationssicherheitsrichtlinien", "Maßnahme: Informationssicherheitspolitik und Richtlinien",
               "P01 Steuerung der IS (Governance)", "P"),
              ("P09-01", "5.15", "A.5.15\nZugangssteuerung", "Maßnahme: Regeln zur Steuerung des Zugangs festlegen und umsetzen",
               "P09 Identitäts- und Zugangsverwaltung", "P"),
              ("P09-08", "8.5", "A.8.05\nSichere Authentifizierung", "Maßnahme: Sichere Authentifizierungstechnologien einsetzen",
               "P09 Identitäts- und Zugangsverwaltung", "O")]
    for i, (k, m, n, o, sp, _) in enumerate(zeilen, 9):
        ws[f"A{i}"] = f'=IF($D$7="Deutsch",S{i},T{i})'
        ws[f"K{i}"], ws[f"M{i}"], ws[f"N{i}"], ws[f"O{i}"], ws[f"S{i}"] = k, m, n, o, sp
        for c in "FGHI":
            ws[f"{c}{i}"] = f'=IF({c}$7="x","checked"," ")'
    ws["E106"], ws["G106"] = "Anzahl der Neben-Abweichungen:", '=COUNTIF(G9:G101,"nc2")'
    pp = wb.create_sheet("Prüfplan- Audit Cycle Plan ")
    for i, z in enumerate(zeilen, 9):
        pp[f"A{i}"] = f"='Annex A'!$A{i}"
        for c in "FHJL":
            pp[f"{c}{i}"] = z[5]
    wb.create_sheet("Parameter")["A1"] = "checked"
    wb.save(path)
