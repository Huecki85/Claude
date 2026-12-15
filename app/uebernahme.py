"""Übernahme aus dem Audit eines verbundenen Unternehmens (Wunsch Ben, 15.12.2026).

Verbundene Unternehmen sind formal getrennt, werden aber faktisch gemeinsam auditiert. Auf den Seiten Teilnehmer,
Meine Notizen und Co-Auditoren-Notizen kann ein ausgefülltes Dokument (Word oder PDF) aus dem anderen Audit abgelegt
werden. Die Stammdaten kommen immer aus diesem Audit; übernommen werden nur Inhalte:
- Teilnehmerliste: Name und Funktion 1:1 (das Auditteam steht ohnehin aus dem Stammdatenblatt drin; vorhandene Namen
  werden nicht doppelt angelegt, nichts wird überschrieben).
- Meine Notizen: Inhalte den Sessions dieses Audits zuordnen und inhaltsgleich umformulieren (KI-Einsatzfall
  „notizen_uebernahme“); sie werden wie eine Transkript-Auswertung an die Notiz der Session angehängt.
- Co-Auditoren-Notizen: wie die normale Auswertung, der Text je Session wird zusätzlich inhaltsgleich umformuliert
  (app/coauditoren.py, Feld „verbunden“ an der Datei).
"""
from __future__ import annotations

import base64
import io
import re
import tempfile
from pathlib import Path

from . import audits, db, eigennotizen, fortschritt, ki, planung, wordsync

ENDUNGEN = (".docx", ".pdf")
ALLGEMEIN = eigennotizen.ALLGEMEIN


# ------------------------------------------------------------------ Teilnehmerliste

def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()


def _zeilen_docx(roh: bytes) -> list[list[str]]:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "tl.docx"
        p.write_bytes(roh)
        wd = wordsync.WordDoc(p)
        tn = planung.finde_teilnehmer(wd)
        if tn:
            return planung.lies_teilnehmer(*tn)
        # sonst: erste Tabelle mit Spalte „Name“
        from docx.oxml.ns import qn
        for tbl in wd.doc.element.body.iter(qn("w:tbl")):
            trs = tbl.findall(qn("w:tr"))
            for i, tr in enumerate(trs):
                zellen = [_norm(planung._cell_text(tc)) for tc in tr.findall(qn("w:tc"))]
                if zellen and zellen[0].lower() == "name":
                    return [[_norm(planung._cell_text(tc)) for tc in r.findall(qn("w:tc"))[:2]] for r in trs[i + 1:]]
    return []


def _zeilen_pdf(roh: bytes) -> list[list[str]]:
    import pdfplumber
    out = []
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        for page in pdf.pages:
            for t in page.extract_tables() or []:
                start = None
                for i, r in enumerate(t):
                    if r and _norm(r[0]).lower() == "name":
                        start = i + 1
                        break
                if start is None:
                    continue
                for r in t[start:]:
                    zellen = [_norm(x) for x in (r or [])]
                    if zellen:
                        out.append((zellen + ["", ""])[:2])
    return out


def teilnehmer_lesen(name: str, roh: bytes) -> list[list[str]]:
    ext = Path(name).suffix.lower()
    if ext == ".docx":
        rows = _zeilen_docx(roh)
    elif ext == ".pdf":
        rows = _zeilen_pdf(roh)
    else:
        raise audits.Fehler("Bitte die Teilnehmerliste als Word (.docx) oder PDF ablegen.")
    return [[_norm(a), _norm(b)] for a, b in ((r + ["", ""])[:2] for r in rows) if _norm(a)]


def teilnehmer_uebernehmen(audit_id: str, dateien: list[dict]) -> dict:
    """Teilnehmer (Name, Funktion) 1:1 übernehmen; Auditteam und schon vorhandene Namen werden übersprungen."""
    a = audits.get_audit(audit_id)
    team = {n.lower() for n, _ in planung.team_teilnehmer(a["stammdaten"])}
    vorhanden = {_norm(t.get("name")).lower() for t in planung._items(audit_id, "teilnehmer")}
    neu, uebersprungen, gelesen = 0, [], 0
    for f in dateien:
        name = Path(str(f.get("name") or "teilnehmer")).name
        rows = teilnehmer_lesen(name, base64.b64decode(f.get("daten") or ""))
        if not rows:
            raise audits.Fehler(f"In „{name}“ wurde keine Teilnehmerliste (Tabelle mit Spalte „Name“) gefunden.")
        gelesen += len(rows)
        for n, fkt in rows:
            k = n.lower()
            if k in team or fkt.lower() == "auditor":
                uebersprungen.append(f"{n} (Auditteam)")
                continue
            if k in vorhanden:
                uebersprungen.append(f"{n} (schon vorhanden)")
                continue
            vorhanden.add(k)
            eigennotizen._neu(audit_id, "teilnehmer", {"name": n, "funktion": fkt, "aus_verbundenem_audit": name})
            neu += 1
        with db.tx() as con:
            db.log(con, audit_id, "Teilnehmer aus verbundenem Audit übernommen", f"{name}: {neu} neu")
    if neu:
        audits.write_snapshot(audit_id)
    return {"gelesen": gelesen, "neu": neu, "uebersprungen": uebersprungen}


# ------------------------------------------------------------------ Daten in den Auditzeitraum (Ben, 15.12.2026)
# Notizen aus dem verbundenen Audit tragen dessen Audittage (z. B. 14.12.). Im Zielaudit müssen alle Audit- und
# Einsichtsdaten im eigenen Auditzeitraum liegen (z. B. 18.12.). Umgesetzt werden Daten in der Nähe des Auditzeitraums
# (±FENSTER Tage), die außerhalb liegen – der Reihe nach auf die Audittage dieses Audits. Versions-/Standdaten von
# Dokumenten („Version 1.3 vom 01.03.2026“, „Stand …“) bleiben unverändert.

FENSTER = 60
_DAT = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.((?:\d{4}|\d{2})(?!\d))?|(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_VERSION = re.compile(r"(?i)(version|vers\.|v\s?\d|rev(ision)?\.?|stand|gültig|freigabe|freigegeben|erstellt)\W*(\S+\s+){0,4}\S*$")


def audittage(audit_id: str, sd: dict) -> list:
    """Audittage dieses Audits: aus dem Auditplan, sonst Von–Bis."""
    from datetime import timedelta
    tage = sorted({d for d in (wordsync.parse_date(str(t.get("datum") or "")) for t in planung.tage(audit_id)) if d})
    if tage:
        return tage
    von = wordsync.parse_date(str(sd.get("Von") or ""))
    bis = wordsync.parse_date(str(sd.get("Bis") or sd.get("Von") or "")) or von
    if not von:
        return []
    return [von + timedelta(days=i) for i in range(max(0, (bis - von).days) + 1)][:31]


def _treffer(text: str, jahr: int):
    from datetime import date
    for m in _DAT.finditer(text):
        try:
            if m.group(4):
                d = date(int(m.group(4)), int(m.group(5)), int(m.group(6)))
            else:
                j = m.group(3)
                d = date(jahr if not j else (int(j) + 2000 if len(j) == 2 else int(j)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            continue
        yield m, d


def datumsplan(texte: list, tage: list) -> dict:
    """Quelldatum → Zieldatum für alle Daten in den Texten, die nahe am, aber außerhalb des Auditzeitraums liegen."""
    if not tage:
        return {}
    from collections import Counter
    von, bis = tage[0], tage[-1]
    zahl = Counter()
    for text in texte:
        for m, d in _treffer(str(text or ""), von.year):
            if _VERSION.search(str(text)[max(0, m.start() - 60):m.start()]):
                continue
            if not (von <= d <= bis) and abs((d - von).days) <= FENSTER:
                zahl[d] += 1
    if not zahl:
        return {}
    # Audittage des anderen Audits = die am häufigsten genannte Gruppe nah beieinanderliegender Daten (so lang wie
    # der eigene Auditzeitraum, plus Wochenende); einzelne andere Daten (z. B. „Protokoll vom 10.12.“) bleiben
    spanne = (bis - von).days + 2
    start = max(sorted(zahl), key=lambda c: (sum(n for d, n in zahl.items() if 0 <= (d - c).days <= spanne), zahl[c], -c.toordinal()))
    gruppe = sorted(d for d in zahl if 0 <= (d - start).days <= spanne)
    return {d: tage[min(i, len(tage) - 1)] for i, d in enumerate(gruppe)}


def datum_anpassen(text: str, plan: dict) -> str:
    """Daten laut datumsplan ersetzen; das Schreibformat (mit/ohne Jahr, ISO) bleibt erhalten."""
    if not plan or not text:
        return text
    jahr = min(plan.values()).year
    out, pos = [], 0
    for m, d in _treffer(text, jahr):
        if d not in plan or _VERSION.search(text[max(0, m.start() - 60):m.start()]):
            continue
        z = plan[d]
        if m.group(4):
            neu = z.isoformat()
        else:
            breite = len(m.group(1))
            neu = f"{z.day:0{breite}d}.{z.month:0{len(m.group(2))}d}."
            if m.group(3):
                neu += str(z.year) if len(m.group(3)) == 4 else f"{z.year % 100:02d}"
        out.append(text[pos:m.start()] + neu)
        pos = m.end()
    return "".join(out) + text[pos:]


# ------------------------------------------------------------------ Meine Notizen

def notizen_text(name: str, roh: bytes) -> str:
    """Text des Notizen-Dokuments (Absätze und Tabellenzeilen in Dokumentreihenfolge)."""
    from . import coauditoren
    bl = coauditoren.absaetze(coauditoren.bloecke(name, roh))
    return "\n".join(b["text"].strip() for b in bl if b["text"].strip())


def notizen_auswerten(audit_id: str, iid: int) -> dict:
    """Abgelegtes Notizen-Dokument aus dem verbundenen Audit: Sessions zuordnen, inhaltsgleich umformulieren und an die
    Notizen der Sessions anhängen (eine frühere Übernahme derselben Datei wird ersetzt, sofern unverändert)."""
    a = audits.get_audit(audit_id)
    d = eigennotizen._eintrag(audit_id, iid, "eigendatei")
    if d.get("art") != "uebernahme":
        raise audits.Fehler("Nur Dokumente aus einem verbundenen Audit können hier übernommen werden.")
    text = str(d.get("text") or "")
    if not text.strip():
        raise audits.Fehler(f"In „{d.get('name')}“ wurde kein Text gefunden (Scan ohne Text?).")
    st = ki.status("notizen_uebernahme")
    if not st["bereit"]:
        raise audits.Fehler("Für die Übernahme wird eine KI gebraucht (Einsatzfall „Notizen aus verbundenem Audit übernehmen“ "
                            "auf der Seite Prompts) – sie formuliert die Notizen inhaltsgleich um.")
    ss = eigennotizen.sessions(audit_id, a["stammdaten"])
    liste = [{"id": s["id"], "session": s.get("nr") or "", "thema": s["thema"] or s["label"], "datum": s.get("datum", ""),
              "zeit": s.get("zeit", ""), "auditoren": s["kuerzel"]} for s in ss]
    teile = ki.abschnitte(text, ki.abschnitt_groesse("notizen_uebernahme"))
    neue: dict = {}
    for i, teil in enumerate(teile, 1):
        fortschritt.melden(f"Abschnitt {i} von {len(teile)} wird übernommen …" if len(teile) > 1 else "Notizen werden übernommen …",
                           i - 1, len(teile))
        try:
            r = ki.notizen_uebernehmen(teil, liste, f"Abschnitt {i} von {len(teile)}" if len(teile) > 1 else "")
        except ki.KiFehler as e:
            raise audits.Fehler(f"KI: {e}")
        for x in r.get("sessions") or []:
            if not isinstance(x, dict):
                continue
            sid = eigennotizen._session_finden(x, ss) or ALLGEMEIN
            notiz = ki.ohne_transkript(str(x.get("notiz") or "").strip())
            doks = [str(y).strip() for y in (x.get("dokumente") or []) if str(y).strip()]
            if notiz or doks:
                alt = neue.setdefault(sid, ["", []])
                alt[0] = (alt[0] + "\n\n" + notiz).strip()
                alt[1] += doks
    # alle Daten in den Auditzeitraum dieses Audits (Ben, 15.12.2026)
    plan = datumsplan([text] + [n for n, _ in neue.values()], audittage(audit_id, a["stammdaten"]))
    for sid, (notiz, doks) in neue.items():
        neue[sid] = [datum_anpassen(notiz, plan), [datum_anpassen(x, plan) for x in doks]]
    eigennotizen._transkript_teile_entfernen(audit_id, iid, sessions_ausser=set(neue))
    hinweise = []
    for sid, (notiz, doks) in neue.items():
        h = eigennotizen._transkript_teil_setzen(audit_id, sid, iid, d["name"], notiz, doks)
        if h:
            hinweise.append(f"Session {next((s.get('nr') or 'allgemein' for s in ss if s['id'] == sid), sid)}: {h}.")
    d = eigennotizen._eintrag(audit_id, iid, "eigendatei")
    d.update(analysiert_am=db.now(), modus=st["anbieter"], sessions=sorted(set(neue)))
    eigennotizen._speichern(audit_id, iid, {k: v for k, v in d.items() if not k.startswith("_")})
    eigennotizen._wachsen(audit_id)
    if plan:
        hinweise.append("Daten in den Auditzeitraum übernommen: " + ", ".join(
            f"{q:%d.%m.} → {z:%d.%m.%Y}" for q, z in sorted(plan.items())) + ".")
    return {"ok": True, "sessions": len(set(neue) - {ALLGEMEIN}), "allgemein": ALLGEMEIN in neue, "hinweise": hinweise,
            "modus": st["anbieter"]}
