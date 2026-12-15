"""Textvorlagen für Eröffnungs- und Abschlussgespräch, Ablauf-Themen ohne Notizen (Ben, 15.12.2026).

- Für Sessions, deren Thema in der Themenleiste unter „Ablauf“ steht (Pause, Vorgespräch, Transfer …), sind keine
  Auditnotizen nötig: Sie zählen in Meine Notizen und bei den Co-Auditoren nicht als fehlend.
- Ausnahme Eröffnungs- und Abschlussgespräch: Dafür steht in jedem Audit (TNC und DQS) eine feste Textvorlage im
  Notizen-Dokument. Sie weist die Pflichtpunkte nach ISO/IEC 17021-1 Abschnitt 9.4.2 (Eröffnung) und 9.4.7 (Abschluss)
  nach; diese decken sich Punkt für Punkt mit den TÜV-NORD-CERT-Checklisten A00F281 und A00F282.
  Die Vorlagen sind unter Einstellungen → Auditplanung bearbeitbar (config notiz_vorlagen).
  Platzhalter in geschweiften Klammern werden aus dem Stammdatenblatt gefüllt. Zeilen mit „- “ werden fortlaufend
  nummeriert. „[DQS] “ bzw. „[TNC] “ am Zeilenanfang: Zeile nur bei dieser Stelle; „[DQS: …]“ im Text: Einschub nur bei
  dieser Stelle. Die DQS-Punkte stammen aus der DQS-Präsentation K5_T001 „Eröffnungsbesprechung“ (Ben, 15.12.2026).
"""
from __future__ import annotations

import re

from . import config, planung

STANDARD = {
    "eroeffnung": (
        "Die Eröffnungsbesprechung wurde gemäß ISO/IEC 17021-1, Abschnitt 9.4.2, gemeinsam mit der Leitung von "
        "{Organisation} und den Verantwortlichen der zu auditierenden Funktionen und Prozesse durchgeführt. "
        "Folgende Punkte wurden behandelt:\n"
        "- Die Teilnehmer wurden vorgestellt, einschließlich einer kurzen Darstellung ihrer Rollen (siehe Teilnehmerliste).\n"
        "- Der Geltungsbereich der Zertifizierung wurde bestätigt: {Geltungsbereich}.\n"
        "[DQS] - Änderungen seit dem letzten Audit (Geltungsbereich, Zertifizierungsumfang) wurden abgefragt, ebenso ob "
        "sie der DQS vorab in den Basisdaten mitgeteilt wurden. Die aktuellen Basisdaten wurden bestätigt.\n"
        "- Der Auditplan wurde bestätigt, einschließlich Art des Audits ({Auditart}), Auditumfang, Auditzielen und "
        "Auditkriterien ({Standards}). Änderungen und sonstige Vereinbarungen, u. a. Termin der Abschlussbesprechung und "
        "etwaiger Zwischenbesprechungen, wurden abgestimmt.\n"
        "[DQS] - Auditziel ist die Verifizierung der Konformität zu den ausgewählten Normen sowie zu externen und internen "
        "Forderungen und der Wirksamkeit des Managementsystems, einschließlich der Feststellungen aus dem vorangegangenen Audit.\n"
        "- Die offiziellen Kommunikationswege zwischen Auditteam und Organisation wurden bestätigt.\n"
        "- Es wurde bestätigt, dass die vom Auditteam benötigten Ressourcen und Einrichtungen zur Verfügung stehen "
        "und die erforderlichen Teilnehmer und Ansprechpartner verfügbar sind.\n"
        "- Die Vertraulichkeit wurde bestätigt: Alle im Audit erlangten Informationen werden vertraulich behandelt.\n"
        "- Die für das Auditteam geltenden Arbeitsschutz-, Notfall- und Sicherheitsverfahren wurden bestätigt.\n"
        "- Verfügbarkeit, Rollen und Identitäten etwaiger Begleiter und Beobachter wurden bestätigt.\n"
        "- Die Methode der Berichterstattung einschließlich der Einstufung der Auditfeststellungen wurde erläutert.\n"
        "[DQS] - Die Einstufung erfolgt als Stärken, Verbesserungspotenziale, Nebenabweichungen und Hauptabweichungen; "
        "Verbesserungspotenziale bewertet die Organisation anschließend selbst auf ihre Umsetzbarkeit.\n"
        "- Die Bedingungen, die zu einem vorzeitigen Abbruch des Audits führen können, wurden erläutert.\n"
        "- Es wurde bestätigt, dass der Auditteamleiter ({Auditteamleiter}) und das Auditteam in Vertretung der "
        "Zertifizierungsstelle {Zertifizierungsstelle} die Verantwortung für das Audit tragen und die Ausführung des "
        "Auditplans einschließlich der Audittätigkeiten und des Auditpfads leiten.\n"
        "- Der Status der Auditfeststellungen aus der vorangegangenen Überprüfung bzw. dem vorangegangenen Audit wurde "
        "bestätigt, soweit zutreffend.\n"
        "- Die Methoden und Verfahren des stichprobenbasierten Auditierens (Interviews, Befragung und Beobachtung, "
        "Einholung objektiver Nachweise, prozessorientierter Ansatz) wurden erläutert.\n"
        "- Als Auditsprache wurde {Sprache} bestätigt.\n"
        "[DQS] - Die Organisation wurde über das Einspruchs- und Beschwerdeverfahren informiert.\n"
        "[DQS] - Es wurde darauf hingewiesen, dass die Nutzung des Zertifizierungslogos im Audit verifiziert wird.\n"
        "[DQS] - Auf die Pflicht zur Meldung schwerwiegender Vorfälle an die DQS (z. B. Arbeitsschutz nach ISO 45001, "
        "Umweltschutz nach ISO 14001) wurde hingewiesen, soweit zutreffend.\n"
        "- Es wurde bestätigt, dass die Organisation während des Audits über den Fortschritt und alle auftretenden "
        "Probleme auf dem Laufenden gehalten wird[DQS: (tägliche Tageszusammenfassungen)].\n"
        "- Die Organisation hatte Gelegenheit, Fragen zu stellen[DQS: und ihre Erwartungen an das Audit zu äußern]."
    ),
    "abschluss": (
        "Die Abschlussbesprechung wurde gemäß ISO/IEC 17021-1, Abschnitt 9.4.7, gemeinsam mit der Leitung von "
        "{Organisation} und den Verantwortlichen der auditierten Funktionen und Prozesse durchgeführt. Der Grad der "
        "Detaillierung entsprach der Vertrautheit der Organisation mit dem Auditprozess. Folgende Punkte wurden behandelt:\n"
        "- Es wurde darauf hingewiesen, dass die gesammelten Auditnachweise auf einer Stichprobe der Informationen "
        "beruhen und daher ein gewisses Unsicherheitselement enthalten.\n"
        "- Methode und Zeitrahmen der Berichterstattung einschließlich der Einstufung der Auditfeststellungen wurden erläutert.\n"
        "- Der Prozess der Zertifizierungsstelle {Zertifizierungsstelle} für die Behandlung von Nichtkonformitäten "
        "einschließlich möglicher Konsequenzen für den Zertifizierungsstatus wurde erläutert.\n"
        "- Der Zeitrahmen, innerhalb dessen die Organisation einen Plan für Korrekturen und Korrekturmaßnahmen zu den im "
        "Audit ermittelten Nichtkonformitäten vorlegen muss, wurde mitgeteilt.\n"
        "- Die nach dem Audit folgenden Tätigkeiten der Zertifizierungsstelle wurden erläutert.\n"
        "- Die Prozesse für die Behandlung von Beschwerden und Einsprüchen wurden erläutert.\n"
        "- Die Organisation hatte Gelegenheit, Fragen zu stellen.\n"
        "- Meinungsverschiedenheiten zwischen Auditteam und Organisation zu den Auditfeststellungen oder den "
        "Schlussfolgerungen des Audits wurden erörtert und, soweit möglich, ausgeräumt. Nicht gelöste "
        "Meinungsverschiedenheiten werden aufgezeichnet und an die Zertifizierungsstelle weitergeleitet."
    ),
}
NAMEN = {"eroeffnung": "Eröffnungsgespräch", "abschluss": "Abschlussgespräch"}
PLATZHALTER = ["Organisation", "Geltungsbereich", "Auditart", "Standards", "Auditteamleiter", "Zertifizierungsstelle", "Sprache"]
_ERSATZ = {"Geltungsbereich": "wie im Auditplan angegeben", "Sprache": "Deutsch"}

_EROEFFNUNG = re.compile(r"(?i)^\s*er[öo]ffnungs(gespr[äa]ch|besprechung|meeting)")
_ABSCHLUSS = re.compile(r"(?i)^\s*abschluss(gespr[äa]ch|besprechung|meeting)")
_ABLAUF_WORT = re.compile(r"(?i)^\s*(mittagspause|pause|ankunft|abreise|anreise|transfer|ende des audittages)\b")


def _teile(thema: str) -> list[str]:
    return [x.strip() for x in re.split(r"[;\n]", str(thema or "")) if x.strip()]


def art(thema: str) -> str:
    """„eroeffnung“ / „abschluss“, wenn die Session ein Eröffnungs- bzw. Abschlussgespräch ist, sonst „“."""
    for t in _teile(thema):
        if _EROEFFNUNG.match(t):
            return "eroeffnung"
        if _ABSCHLUSS.match(t):
            return "abschluss"
    return ""


def ist_ablauf(thema: str, kat: dict | None = None) -> bool:
    """Alle Teile des Themas stehen in der Themenleiste unter „Ablauf“ (oder sind Pause, Ankunft …)."""
    kat = kat if kat is not None else {t["thema"].lower(): t for t in planung.themen()}
    teile = _teile(thema)
    if not teile:
        return False
    return all(_ABLAUF_WORT.match(t) or art(t) or (kat.get(t.lower()) or {}).get("art") == "ablauf" for t in teile)


def vorlagen() -> dict:
    eigen = config.load().get("notiz_vorlagen") or {}
    return {k: (str(eigen.get(k) or "").strip() or v) for k, v in STANDARD.items()}


def werte(sd: dict, stelle: str = "") -> dict:
    arten = []
    for i in range(1, 5):
        v = str(sd.get(f"Auditart{i}") or "").strip()
        if v and not re.fullmatch(r"[-–—.\s]*", v) and v not in arten:
            arten.append(v)
    geltung = next((str(sd.get(k) or "").strip() for k in ("Vorgabe_Geltungsbereich", "Geltungsbereich1", "Geltungsbereich")
                    if str(sd.get(k) or "").strip()), "")
    return {"Organisation": str(sd.get("Organisation") or "").strip() or "der Organisation",
            "Geltungsbereich": geltung, "Auditart": ", ".join(arten), "Standards": ", ".join(planung.standards(sd)),
            "Auditteamleiter": str(sd.get("Auditleiter") or "").strip(), "Zertifizierungsstelle": stelle or "TNC",
            "Sprache": str(sd.get("Sprache") or "").strip()}


def text(was: str, sd: dict, stelle: str = "") -> str:
    v = werte(sd, stelle)
    roh = vorlagen().get(was, "")

    def ersetzen(m):
        k = m.group(1)
        if k not in v:
            return m.group(0)
        return v[k] or _ERSATZ.get(k, "–")
    st = (stelle or "TNC").upper()
    zeilen, n = [], 0
    for z in roh.split("\n"):
        m = re.match(r"^\s*\[(DQS|TNC)\]\s*", z)
        if m:
            if m.group(1) != st:
                continue
            z = z[m.end():]
        z = re.sub(r"\[(DQS|TNC):\s*([^\]]*)\]", lambda x: (" " + x.group(2).strip()) if x.group(1) == st else "", z)
        if re.match(r"^\s*-\s+", z):
            n += 1
            z = f"{n}. " + re.sub(r"^\s*-\s+", "", z)
        zeilen.append(z)
    t = re.sub(r"\{([A-Za-zÄÖÜäöüß]+)\}", ersetzen, "\n".join(zeilen))
    return re.sub(r"\s*\(–\)", "", t)
