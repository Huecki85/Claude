"""Anlage Zusatzaufwand: Formularfelder an den leeren Eingabestellen ergänzen (Wunsch Ben 15.12.2026).

Die Vorlage „Anlage_Zusatzaufwand“ hat außer „Land“ keine Formularfelder; die Eingabestellen sind leere
Tabellenzellen, „□“-Zeichen und Tabulatorlinien. Damit die App sie füllen und im Reiter anzeigen kann, bekommt die
Kopie im Auditordner (nie die Vorlage) benannte Word-Formularfelder an genau diesen Stellen. Erkannt wird das Dokument
an seinen Überschriften „Begründung des Zusatzaufwand“ und „Notwendiger Zusatzaufwand“, die Stellen an der
Beschriftung ihrer Zeile. Vorhandener Text wird nicht verändert, nur „□“ und der Strich „-“ als Platzhalter weichen
dem Feld. Felder, die es schon gibt, werden nicht ein zweites Mal angelegt.
"""
from __future__ import annotations

import copy
import re

from lxml import etree

from . import wordsync

W = wordsync.W

# Ableitungen für die neuen Felder (config → abgeleitete_felder)
ABLEITUNG = {
    "ZA_DatumVorOrt": "Von",
    "ZA_DatumAuditleiter": "Bis",
    "ZA_NameAuditleiter": "Auditleiter",
    "ZA_NameOrganisation": "Auditbeauftragter",
}

HILFE = {  # Beschriftung im Reiter und Statuszeile in Word
    "ZA_DatumVorOrt": "Im Audit vor Ort am (Datum)",
    "ZA_NCBearbeitung": "Zusatzaufwand: eine NC-Bearbeitung",
    "ZA_Nachaudit": "Zusatzaufwand: ein Nachaudit",
    "ZA_Allgemein": "Zusatzaufwand allgemein (Einweisungen/Schulungen)",
    "ZA_Einweisung": "Einweisung in interne Verfahren der Organisation",
    "ZA_AnzahlNC": "NC-Bearbeitung: Anzahl der NCs",
    "ZA_StundenNC": "NC-Bearbeitung: Aufwand in h (1 h pro NC)",
    "ZA_StundenNachaudit": "Nachaudit: Aufwand in h",
    "ZA_StundenAllgemein": "Zusatzaufwand allgemein: Aufwand in h",
    "ZA_DatumAuditleiter": "Unterschrift Auditteamleiter: Datum",
    "ZA_NameAuditleiter": "Unterschrift Auditteamleiter: Name",
    "ZA_DatumOrganisation": "Unterschrift Vertreter der Organisation: Datum",
    "ZA_NameOrganisation": "Unterschrift Vertreter der Organisation: Name",
    "PLZ": "PLZ",
    "Ort": "Ort",
}

ZEILEN = {  # Beschriftung (erste Zelle) -> Feld in der zweiten Zelle
    "name der organisation": "Organisation",
    "straße": "Strasse",
    "strasse": "Strasse",
    "ansprechpartner": "Auditbeauftragter",
}
KAESTCHEN = [  # Anfang der Beschriftung neben „□“ -> Kontrollkästchen
    ("eine nc bearbeitung", "ZA_NCBearbeitung"),
    ("ein nachaudit", "ZA_Nachaudit"),
    ("zusatzaufwand allgemein", "ZA_Allgemein"),
    ("einweisung in interne verfahren", "ZA_Einweisung"),
]


def _text(el) -> str:
    return wordsync._runs_text(el)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().rstrip(":").strip().lower()


def ist_zusatzaufwand(wd) -> bool:
    t = _text(wd.doc.element.body)
    return "Begründung des Zusatzaufwand" in t and "Notwendiger Zusatzaufwand" in t


class _Bau:
    def __init__(self, wd):
        self.wd = wd
        ids = [int(b.get(W("w:id"))) for b in wd.doc.element.body.iter(W("w:bookmarkStart"))
               if (b.get(W("w:id")) or "").lstrip("-").isdigit()]
        self.next_id = max(ids + [0]) + 1
        self.neu: list[str] = []

    def vorhanden(self, name: str) -> bool:
        return name in self.wd.formfields or name in self.neu

    def feld(self, name: str, art: str = "text", rpr=None, ttype: str | None = None, fmt: str | None = None,
             hilfe: str | None = None) -> list:
        """Runs (mit Textmarke) eines Word-Formularfelds."""
        self.neu.append(name)
        bid = str(self.next_id)
        self.next_id += 1
        bs = etree.Element(W("w:bookmarkStart"))
        bs.set(W("w:id"), bid)
        bs.set(W("w:name"), name)
        be = etree.Element(W("w:bookmarkEnd"))
        be.set(W("w:id"), bid)

        def run():
            r = etree.Element(W("w:r"))
            if rpr is not None:
                r.append(copy.deepcopy(rpr))
            return r

        begin = run()
        fc = etree.SubElement(begin, W("w:fldChar"))
        fc.set(W("w:fldCharType"), "begin")
        ffd = etree.SubElement(fc, W("w:ffData"))
        etree.SubElement(ffd, W("w:name")).set(W("w:val"), name)
        etree.SubElement(ffd, W("w:enabled"))
        etree.SubElement(ffd, W("w:calcOnExit")).set(W("w:val"), "0")
        hilfe = hilfe or HILFE.get(name)
        if hilfe:
            st = etree.SubElement(ffd, W("w:statusText"))
            st.set(W("w:type"), "text")
            st.set(W("w:val"), hilfe[:138])
        instr = run()
        it = etree.SubElement(instr, W("w:instrText"))
        it.set(wordsync.XML_SPACE, "preserve")
        if art == "checkbox":
            cb = etree.SubElement(ffd, W("w:checkBox"))
            etree.SubElement(cb, W("w:sizeAuto"))
            etree.SubElement(cb, W("w:default")).set(W("w:val"), "0")
            it.text = " FORMCHECKBOX "
            end = run()
            etree.SubElement(end, W("w:fldChar")).set(W("w:fldCharType"), "end")
            return [bs, begin, instr, end, be]
        ti = etree.SubElement(ffd, W("w:textInput"))
        if ttype:
            etree.SubElement(ti, W("w:type")).set(W("w:val"), ttype)
        if fmt:
            etree.SubElement(ti, W("w:format")).set(W("w:val"), fmt)
        it.text = " FORMTEXT "
        sep = run()
        etree.SubElement(sep, W("w:fldChar")).set(W("w:fldCharType"), "separate")
        res = run()
        t = etree.SubElement(res, W("w:t"))
        t.set(wordsync.XML_SPACE, "preserve")
        t.text = wordsync.EMPTY_FORMTEXT
        end = run()
        etree.SubElement(end, W("w:fldChar")).set(W("w:fldCharType"), "end")
        return [bs, begin, instr, sep, res, end, be]


def _rpr_bei(el):
    for r in el.iter(W("w:r")):
        rp = r.find(W("w:rPr"))
        if rp is not None:
            return rp
    return None


def _anhaengen(p, elemente):
    for e in elemente:
        p.append(e)


def _einfuegen_bei(p, offset: int, elemente) -> bool:
    """Elemente an Textposition `offset` des Absatzes einfügen (Run wird dort geteilt)."""
    pos = 0
    for r in [x for x in p if x.tag == W("w:r")]:
        if r.find(W("w:fldChar")) is not None or r.find(W("w:instrText")) is not None:
            continue
        kinder = [c for c in r if c.tag != W("w:rPr")]
        for i, c in enumerate(kinder):
            s = (c.text or "") if c.tag == W("w:t") else "\t" if c.tag == W("w:tab") else ""
            if pos + len(s) < offset or (not s and pos < offset):
                pos += len(s)
                continue
            # Teilen innerhalb oder vor c
            r2 = copy.deepcopy(r)
            k2 = [x for x in r2 if x.tag != W("w:rPr")]
            schnitt = offset - pos
            if c.tag == W("w:t") and 0 < schnitt < len(s):
                c.text = s[:schnitt]
                c.set(wordsync.XML_SPACE, "preserve")
                k2[i].text = s[schnitt:]
                k2[i].set(wordsync.XML_SPACE, "preserve")
                for x in kinder[i + 1:]:
                    r.remove(x)
                for x in k2[:i]:
                    r2.remove(x)
            else:
                vor = schnitt >= len(s) and s != ""
                grenze = i + 1 if vor else i
                for x in kinder[grenze:]:
                    r.remove(x)
                for x in k2[:grenze]:
                    r2.remove(x)
            ziel = r
            for e in elemente:
                ziel.addnext(e)
                ziel = e
            if len([x for x in r2 if x.tag != W("w:rPr")]):
                ziel.addnext(r2)
            if not len([x for x in r if x.tag != W("w:rPr")]):
                p.remove(r)
            return True
    _anhaengen(p, elemente)
    return True


def _erster_absatz(tc):
    p = tc.find(W("w:p"))
    if p is None:
        p = etree.SubElement(tc, W("w:p"))
    return p


def felder_einfuegen(wd) -> str | None:
    """Ergänzt die Formularfelder der Anlage Zusatzaufwand. Rückgabe: Beschreibung oder None."""
    if not ist_zusatzaufwand(wd):
        return None
    b = _Bau(wd)
    body = wd.doc.element.body
    datum = dict(ttype="date", fmt="dd.MM.yyyy")
    for tr in list(body.iter(W("w:tr"))):
        zellen = tr.findall(W("w:tc"))
        if not zellen:
            continue
        kopf = _norm(_text(zellen[0]))
        # Stammdaten der Organisation
        if len(zellen) >= 2 and kopf in ZEILEN:
            name = ZEILEN[kopf]
            if not b.vorhanden(name) and not _text(zellen[1]).strip():
                p = _erster_absatz(zellen[1])
                _anhaengen(p, b.feld(name, rpr=_rpr_bei(zellen[0])))
            continue
        if len(zellen) >= 2 and kopf.startswith("plz / ort"):
            if not b.vorhanden("PLZ") and not b.vorhanden("Ort"):
                p = _erster_absatz(zellen[1])
                rpr = _rpr_bei(zellen[1])
                if rpr is None:
                    rpr = _rpr_bei(zellen[0])
                el = b.feld("PLZ", rpr=rpr) + [wordsync._new_run(" ", rpr)] + b.feld("Ort", rpr=rpr) \
                    + [wordsync._new_run(" ", rpr)]
                _einfuegen_bei(p, 0, el)
            continue
        # Kontrollkästchen „□“
        if len(zellen) >= 2 and _text(zellen[0]).strip() == "□":
            rechts = _norm(_text(zellen[1]))
            name = next((n for a, n in KAESTCHEN if rechts.startswith(a)), None)
            if name and not b.vorhanden(name):
                for t in zellen[0].iter(W("w:t")):
                    if "□" in (t.text or ""):
                        r = t.getparent()
                        rpr = r.find(W("w:rPr"))
                        t.text = t.text.replace("□", "", 1)
                        t.set(wordsync.XML_SPACE, "preserve")
                        ziel = r
                        for e in b.feld(name, "checkbox", rpr):
                            ziel.addnext(e)
                            ziel = e
                        break
            continue
        # Tabelle „Notwendiger Zusatzaufwand“
        if kopf == "nc bearbeitung" and len(zellen) >= 3:
            if not b.vorhanden("ZA_AnzahlNC"):
                p = _erster_absatz(zellen[1])
                _anhaengen(p, b.feld("ZA_AnzahlNC", rpr=_rpr_bei(zellen[0]), ttype="number"))
            if not b.vorhanden("ZA_StundenNC") and not _text(zellen[2]).strip():
                p = _erster_absatz(zellen[2])
                _anhaengen(p, b.feld("ZA_StundenNC", rpr=_rpr_bei(zellen[0]), ttype="number"))
            continue
        if kopf in ("nachaudit", "zusatzaufwand allgemein") and len(zellen) >= 2:
            name = "ZA_StundenNachaudit" if kopf == "nachaudit" else "ZA_StundenAllgemein"
            inhalt = _text(zellen[1]).strip()
            if not b.vorhanden(name) and inhalt in ("", "-", "–"):
                if inhalt:
                    for t in zellen[1].iter(W("w:t")):
                        if (t.text or "").strip() in ("-", "–"):
                            t.text = ""
                p = _erster_absatz(zellen[1])
                _anhaengen(p, b.feld(name, rpr=_rpr_bei(zellen[0]), ttype="number"))
            continue
        # Unterschriften: „Datum:“ / „Name:“ links, Rolle rechts
        if len(zellen) >= 2 and "unterschrift" in _norm(_text(zellen[1])) and "datum" in kopf:
            rolle = _norm(_text(zellen[1]))
            wer = "Auditleiter" if "auditteamleiter" in rolle or "auditleiter" in rolle else \
                "Organisation" if "organisation" in rolle else None
            if not wer:
                continue
            for p in zellen[0].findall(W("w:p")):
                lab = _norm(_text(p))
                if lab == "datum" and not b.vorhanden(f"ZA_Datum{wer}"):
                    _anhaengen(p, b.feld(f"ZA_Datum{wer}", rpr=_rpr_bei(p), **datum))
                elif lab == "name" and not b.vorhanden(f"ZA_Name{wer}"):
                    _anhaengen(p, b.feld(f"ZA_Name{wer}", rpr=_rpr_bei(p)))
            continue
    # „Im Audit vor Ort am … wurden“
    if not b.vorhanden("ZA_DatumVorOrt"):
        for p in body.iter(W("w:p")):
            s = _text(p)
            m = re.search(r"vor Ort am\s", s)
            if m and "wurden" in s[m.end():]:
                _einfuegen_bei(p, m.end(), b.feld("ZA_DatumVorOrt", rpr=_rpr_bei(p), **datum))
                break
    if not b.neu:
        return None
    wd._scan()
    return f"Eingabefelder der Anlage Zusatzaufwand ergänzt ({len(b.neu)})"


def beschriftung(name: str):
    """(Beschriftung, Abschnitt) der von hier angelegten Felder für den Reiter, sonst None."""
    if not name.startswith("ZA_") or name not in HILFE:
        return None
    if name.startswith(("ZA_Datum", "ZA_Name")) and name != "ZA_DatumVorOrt":
        abschnitt = "Unterschriften"
    elif name.startswith(("ZA_Anzahl", "ZA_Stunden")):
        abschnitt = "Notwendiger Zusatzaufwand"
    else:
        abschnitt = "Begründung des Zusatzaufwands"
    return HILFE[name], abschnitt
