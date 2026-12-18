"""Keine Normverweise im Text von Nichtkonformitäten und Verbesserungspotenzialen (Ben, 18.12.2026).

Ben: „Im Text der Feststellung selber sollen keine Normenverweise stehen. Dafür gibt es ja die Verweise in den anderen
Datenfeldern.“ Hauptbezug (kriterium) und „Weitere betroffene Kapitel / Controls“ (kriterium_weitere) tragen die Norm.

- Gilt für NC A, NC B, Verbesserungspotenzial und Identifizierte Schwachstelle; Anmerkungen und positive Feststellungen
  bleiben unverändert (Ben hat nur VP und NC genannt).
- Künftig: die Regel NORMFREI_REGEL hängt an jedem Feststellungs-Prompt dieser Einstufungen; was die KI trotzdem schreibt,
  entfernt entfernen() aus der Antwort.
- Bestehende Texte: fs_ki.nachziehen ruft anwenden() für jeden Eintrag auf. Vorher übernimmt fs_norm die im Text
  genannten Punkte in Hauptbezug/weitere, damit nichts verloren geht. Der alte Text bleibt in sachverhalt_vorher
  („Vorigen Text wiederherstellen“).
- Die Verweise werden mit Präposition und Anhang entfernt („gemäß ISO 27001, Kapitel 6.1,“; „im Hinblick auf die
  Anforderungen der ISO 27001, Kapitel 6.1.3, 8.1 und 9.1“; „(A.5.29)“), Kommas und Großschreibung werden geglättet.
  Bleibt danach ein Satz holprig oder ein Verweis stehen und ist eine KI gewählt, glättet die KI nur diese Stellen.
"""
from __future__ import annotations

import hashlib
import re

# ---------------------------------------------------------------- Muster

_NORM = (r"(?:DIN\s+)?(?:EN\s+)?ISO(?:\s*/\s*IEC)?\s*\d{4,5}(?:-\d+)?(?:\s*:\s*\d{4})?(?:\s*\+\s*A(?:MD)?\s*\d+(?::\d{4})?)?"
         r"|IT-?Sicherheitskatalog(?:e?s)?(?:\s+(?:gem(?:ä|ae)(?:ß|ss)|nach)\s+§\s*11\s*(?:Abs\.\s*1[ab]\s*)?EnWG)?"
         r"|IT-?SiKat(?:\s*1[ab])?|ITSiKat(?:\s*1[ab])?"
)
_NORM_GEN = r"(?:der|dieser|jener)\s+Norm|des\s+Standards|(?:der|des)\s+(?:Anhangs?|Annex(?:es)?)\s+A"   # nur mit Nummer
_WORT = (r"(?:Normkapitel|Normabschnitt|Normpunkt(?:e|en)?|Kapitel[ns]?|Kap\.|Abschnitt(?:e|en|s)?|Abschn\.|Ziffer[n]?|Ziff\.|"
         r"Klausel[n]?|Clauses?|Controls?|Ma(?:ß|ss)nahmen?|Anforderungen?|Anhang\s+A|Annex\s+A|Anh\.\s*A)")
_SUFFIX = r"(?![\d,]\d|\.\d)(?:\s?[a-i]\)?(?!\w))?(?:\s+ENR)?"
_NUM1 = rf"(?:A\s?\.?\s?\d{{1,2}}(?:\.\d{{1,2}}){{0,3}}|\d{{1,2}}(?:\.\d{{1,2}}){{1,3}}){_SUFFIX}"   # erste Nummer: gegliedert oder A…
_NUM = rf"(?:A\s?\.?\s?\d{{1,2}}(?:\.\d{{1,2}}){{0,3}}|\d{{1,2}}(?:\.\d{{1,2}}){{1,3}}|\d{{1,2}}){_SUFFIX}"
_KAPWORT = r"(?:Normkapitel|Normabschnitt|Kapitel[ns]?|Kap\.|Abschnitt(?:e|en|s)?|Abschn\.|Ziffer[n]?|Ziff\.|Klausel[n]?|Clauses?)"
_SEP = r"\s*(?:,|;|/|–|-|und|sowie|bzw\.|oder|bis)\s*"
# ein Verweis: Norm [, Kapitel 6.1 …] | Kapitel 6.1 … [der ISO 27001] | A.5.29 …
_EIN = (rf"(?:(?:{_NORM})(?:\s*,?\s*(?:(?:{_WORT})\s*)?{_NUM}(?:{_SEP}(?:{_WORT}\s*)?{_NUM}(?![\w-]))*)?"
        rf"|(?:{_NORM_GEN})\s*,?\s*(?:(?:{_WORT})\s*)?{_NUM}(?:{_SEP}(?:{_WORT}\s*)?{_NUM}(?![\w-]))*"
        rf"|(?:{_WORT}\s*{_NUM1}|{_KAPWORT}\s*{_NUM})(?:{_SEP}(?:{_WORT}\s*)?{_NUM}(?![\w-]))*(?:\s*,?\s*(?:der|des|aus\s+der|aus\s+dem|in\s+der|nach)\s+(?:{_NORM}|{_NORM_GEN}))?"
        rf"|A\s?\.\s?\d{{1,2}}\.\d{{1,2}}(?:{_SEP}(?:{_WORT}\s*)?{_NUM}(?![\w-]))*)")
_VERWEIS = rf"(?:{_EIN})(?:\s*(?:,|;|und|sowie|bzw\.|oder)\s*(?:{_EIN}))*"
_GEGENST = r"(?:normativen\s+|einschlägigen\s+|entsprechenden\s+|jeweiligen\s+|genannten\s+)?(?:Anforderungen|Anforderung|Vorgaben|Vorgabe|Forderungen|Forderung|Regelungen)"
_PRAEP = (r"(?:gem(?:ä|ae)(?:ß|ss)|gem\.|entsprechend|laut|lt\.|im\s+Sinne(?:\s+(?:von|der|des))?|i\.\s?S\.\s?(?:v\.|d\.)|"
          r"in\s+Bezug\s+auf|mit\s+Bezug\s+auf|bezogen\s+auf|unter\s+Bezug\s+auf|im\s+Hinblick\s+auf|mit\s+Blick\s+auf|"
          r"hinsichtlich|bezüglich|bzgl\.|vgl\.|siehe|wie\s+(?:in|von|nach)|nach|gemäss|im\s+Rahmen\s+(?:von|der|des)|"
          r"zur\s+Erfüllung|zu|zur|zum|an|aus|in|von|unter)")
_ART = r"(?:der|die|das|den|dem|des)"

_RX_KLAMMER = re.compile(rf"\s*\(\s*(?:{_PRAEP}\s+)?(?:{_ART}\s+)?(?:{_GEGENST}\s+(?:{_ART}\s+|aus\s+(?:{_ART}\s+)?)?)?{_VERWEIS}\s*\)", re.I)
# „im Hinblick auf die Anforderungen der ISO 27001, Kapitel 6.1.3“ / „gemäß ISO 27001 A.5.29“ / „nach Kapitel 8.1“
_RX_PRAEP = re.compile(rf"(?<![\w-])(?:{_PRAEP})\s+(?:{_ART}\s+)?(?:{_GEGENST}\s+(?:{_ART}\s+|aus\s+(?:{_ART}\s+)?|nach\s+|gemäß\s+)?)?{_VERWEIS}", re.I)
# „die Anforderung aus ISO 27001 Kapitel 8.1“ → „die Anforderung“
_RX_GEGENST = re.compile(rf"(?<=\w)(\s+)(?:(?:{_ART}|aus|nach|gemäß|in|an)\s+)(?:{_ART}\s+)?{_VERWEIS}", re.I)
_RX_SUBJEKT = re.compile(rf"(?:(?<=^)|(?<=[.!?,;:]\s))()(?:{_NORM})(?=\s+(?:fordert|verlangt|sieht|schreibt|regelt|gibt|setzt|erfordert)\b)", re.I)
_VERBEN = r"(?:muss|müssen|ist|sind|wird|werden|sollte|sollten|soll|sollen|hat|haben|kann|können|darf|dürfen)"
# „Gemäß ISO 27001, Kapitel 7.5.3 muss die Organisation …“ → „Gemäß der Norm muss die Organisation …“ (Verb an 2. Stelle)
_RX_ANFANG = re.compile(rf"(^|[.!?]\s+)(?i:(?:{_PRAEP})\s+(?:{_ART}\s+)?(?:{_GEGENST}\s+(?:{_ART}\s+)?)?{_VERWEIS})\s*,?\s*(?=[a-zäöü])")
_RX_NACKT = re.compile(rf"(?<![\w-]){_VERWEIS}", re.I)

_SATZANFANG = {"der", "die", "das", "dass", "da", "weil", "wobei", "wodurch", "womit", "worin", "welche", "welcher", "welches",
               "so", "sodass", "jedoch", "aber", "sondern", "und", "oder", "wenn", "falls", "obwohl", "obgleich", "um", "wie",
               "was", "zumal", "indem", "ohne", "während", "nachdem", "bevor", "sofern", "soweit", "insbesondere", "d.", "z.",
               "dies", "diese", "dieser", "dieses", "es", "sie", "er", "man", "denn", "doch", "also", "allerdings", "zudem"}


def betroffen(einstufung) -> bool:
    """Ben (18.12.2026): zuerst NC/VP/IS, am Mittag erweitert auf positive Aspekte und Anmerkungen – also alle Einstufungen."""
    return True


def ist_anmerkung(einstufung) -> bool:
    return bool(re.match(r"\s*(anm|hinweis)", str(einstufung or ""), re.I))


# Ben (18.12.2026): „Bei den Anmerkungen muss immer mit dabei stehen, dass Aufgabe dazu erfasst und alles innerhalb der von
# der Organisation definierten Fristen, daher in Ordnung. Aktueller Stand im Audit geprüft.“
ANMERKUNG_ZUSATZ = ("Eine Aufgabe dazu ist erfasst; die Umsetzung liegt innerhalb der von der Organisation definierten Fristen "
                    "und ist daher in Ordnung. Der aktuelle Stand wurde im Audit geprüft.")
_ZUSATZ_DA = re.compile(r"(?i)definierten\s+Fristen")


def mit_zusatz(text, einstufung) -> str:
    """Anmerkung: den festen Zusatz anhängen (einmal)."""
    t = str(text or "").rstrip()
    if not ist_anmerkung(einstufung) or not t or _ZUSATZ_DA.search(t):
        return str(text or "")
    if t[-1] not in ".!?":
        t += "."
    return t + " " + ANMERKUNG_ZUSATZ


ANMERKUNG_REGEL = ("Den Satz, dass eine Aufgabe erfasst ist, die Umsetzung innerhalb der von der Organisation definierten Fristen "
                   "liegt und der aktuelle Stand im Audit geprüft wurde, ergänzt die App selbst – schreibe ihn nicht.")


NORMFREI_REGEL = ("KEINE NORMVERWEISE IM TEXT (gilt vor allen anderen Vorgaben): Nenne im Text weder Normen oder Standards "
                  "(z. B. ISO 27001, ISO 27019, IT-Sicherheitskatalog) noch Kapitel-, Abschnitts-, Anhang- oder Control-"
                  "Nummern (z. B. 6.1.3, A.5.29). Diese stehen in eigenen Feldern (Hauptbezug, weitere Kapitel/Controls). "
                  "Beschreibe die Anforderung nur inhaltlich, in ganzen, grammatisch vollständigen Sätzen.")


def hat_verweis(text) -> bool:
    t = str(text or "")
    return bool(re.search(_NORM, t, re.I) or re.search(rf"(?<![\w-])(?:{_WORT}\s*{_NUM1}|{_KAPWORT}\s*{_NUM})", t, re.I)
                or re.search(r"(?<![\w.-])A\s?\.\s?\d{1,2}\.\d{1,2}\b", t))


def _komma_danach(t: str, pos: int, vorher_komma: bool) -> str:
    """Nach einer entfernten Stelle steht „, “: bei eingeschobenem Verweis fällt es weg (Ben: „Risikomanagements gemäß
    ISO 27001, Kapitel 6.1, bereits …“), vor einem Nebensatz/neuen Satzteil bleibt es."""
    m = re.match(r"\s*,\s*(\S+)", t[pos:])
    if not m:
        return t
    wort = m.group(1).strip(".,;:()").lower()
    if vorher_komma or (m.group(1)[:1].islower() and wort not in _SATZANFANG):
        return t[:pos] + " " + t[pos + m.end(0) - len(m.group(1)):]
    return t


def _ersetzen(rx, t: str, behalte_gruppe: bool = False) -> str:
    while True:
        m = rx.search(t)
        if not m:
            return t
        a, e = m.start(), m.end()
        rein = m.group(1) if behalte_gruppe and m.lastindex else ""
        vorher_komma = bool(re.search(r",\s*$", t[:a]))
        t2 = t[:a] + rein + t[e:]
        t2 = _komma_danach(t2, a + len(rein), vorher_komma)
        if vorher_komma and re.match(r"\s*[.;:!?]", t2[a + len(rein):]):
            t2 = re.sub(r",\s*$", "", t2[:a]) + t2[a:]
        if t2 == t:
            return t
        t = t2


def _glaetten(t: str) -> str:
    t = re.sub(r"\(\s*[,;]?\s*\)", "", t)
    t = re.sub(r"[ \t]+([,.;:!?)])", r"\1", t)
    t = re.sub(r"\(\s+", "(", t)
    t = re.sub(r",\s*,", ",", t)
    t = re.sub(r"[,;]\s*([.;:!?])", r"\1", t)
    t = re.sub(r"([.!?])\s*,\s*", r"\1 ", t)
    t = re.sub(r"^\s*[,;:]\s*", "", t, flags=re.M)
    t = re.sub(r"([.!?])\s*[:;]\s*", r"\1 ", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    # Satzanfang groß (nach dem Entfernen von „Gemäß ISO 27001 …“)
    t = t.strip()
    t = re.sub(r"(^|[.!?]\s+|\n)([a-zäöü])", lambda m: m.group(1) + m.group(2).upper(), t)
    return t.strip()


def entfernen(text) -> str:
    """Normverweise aus dem Text entfernen, Satzzeichen glätten (ohne KI)."""
    t = str(text or "")
    if not hat_verweis(t):
        return t
    # „…, ISO 27001 fordert …“ → „…, die Norm fordert …“ (Norm als Satzgegenstand)
    t = _RX_SUBJEKT.sub(lambda m: "die \x02" if m.string[:m.start()].rstrip()[-1:] in (",", ";", ":") else "Die \x02", t)
    t = _RX_ANFANG.sub(lambda m: m.group(1) + "Gemäß \x01 ", t)
    t = _ersetzen(_RX_KLAMMER, t)
    t = _ersetzen(_RX_PRAEP, t)
    t = _ersetzen(_RX_GEGENST, t, behalte_gruppe=True)
    t = _ersetzen(_RX_NACKT, t)
    return _glaetten(t.replace("\x01", "der Norm").replace("\x02", "Norm"))


def holprig(text) -> bool:
    """Bleibt ein Verweis stehen oder beginnt ein Satz mit einem Verb (z. B. nach „Gemäß ISO 27001 muss …“)?"""
    t = str(text or "")
    if hat_verweis(t) or re.search(r"(?i)\bgemäß der Norm\b", t):
        return True   # Verweis übrig bzw. Notlösung „Gemäß der Norm …“ → KI glättet, wenn gewählt
    for s in re.split(r"(?<=[.!?])\s+", t):
        w = (s.split() or [""])[0].lower()
        if w in {"muss", "müssen", "ist", "sind", "wird", "werden", "wurde", "wurden", "sollte", "sollten", "soll", "sollen",
                 "fordert", "verlangt", "fehlt", "fehlen", "war", "waren", "hat", "haben", "kann", "können"}:
            return True
    return False


def _ki_glaetten(original: str, entwurf: str, zweck: str) -> str | None:
    from . import ki
    try:
        if not ki.status(zweck).get("bereit"):
            return None
        p = ("Entferne aus dem folgenden Feststellungstext alle Normverweise (Normen/Standards wie ISO 27001, "
             "Kapitel-, Abschnitts-, Anhang- und Control-Nummern). Ändere sonst nichts: gleiche Aussage, gleiche Wörter, "
             "nur so viel umstellen, dass jeder Satz grammatisch vollständig ist. Nichts ergänzen.\n\n"
             f"TEXT:\n{original}\n\nENTWURF OHNE VERWEISE (ggf. holprig):\n{entwurf}\n\n"
             'JSON-Format: {"text": "..."}')
        r = ki.frage(ki.system(), p, zweck, ki.SCHEMA_TEXT) or {}
        out = ki.sachverhalt_bereinigen(str(r.get("text") or "").strip())
        out = entfernen(out)
        return out or None
    except Exception:
        return None


def bereinigen(text, einstufung, mit_ki: bool = True) -> str:
    """Text ohne Normverweise (bei holprigem Ergebnis und gewählter KI von der KI geglättet); Anmerkungen mit Zusatz."""
    t = str(text or "")
    if betroffen(einstufung) and hat_verweis(t):
        neu = entfernen(t)
        if mit_ki and holprig(neu):
            k = _ki_glaetten(t, neu, f"feststellung_{str(einstufung or '').strip()}")
            if k and not hat_verweis(k):
                neu = k
        t = neu
    return mit_zusatz(t, einstufung)


def stempel(text) -> str:
    return "nf2" + hashlib.sha1(re.sub(r"\s+", " ", str(text or "")).strip().encode()).hexdigest()[:12]


def anwenden(d: dict, stds: list, mit_ki: bool = True, geschuetzt: bool = False) -> bool:
    """Sachverhalt eines Eintrags normfrei machen, Anmerkungen mit Zusatz (bestehende und neue Texte). True = geändert.
    Vorher übernimmt fs_norm die genannten Punkte in Hauptbezug/weitere.
    geschuetzt: steht schon im DQS Audit-Manager (Finding übertragen bzw. Anmerkung im Textfeld) – nicht anfassen."""
    from . import fs_norm
    sv = str(d.get("sachverhalt") or "")
    if not sv.strip() or not betroffen(d.get("einstufung")) or d.get("normfrei_aus") == stempel(sv):
        return False
    if d.get("dqs_uebertragen") or geschuetzt:
        return False   # Ben (18.12.2026): schon im DQS Audit-Manager – nicht automatisch umschreiben (sonst wieder eingeblendet)
    if not hat_verweis(sv) and mit_zusatz(sv, d.get("einstufung")) == sv:
        d["normfrei_aus"] = stempel(sv)
        return True
    if hat_verweis(sv):
        fs_norm.anwenden(d, stds)
    neu = bereinigen(sv, d.get("einstufung"), mit_ki)
    if neu.strip() and neu != sv:
        d["sachverhalt_vorher"] = sv
        d["sachverhalt"] = neu
        d["norm_aus"] = fs_norm.stempel(neu)   # Punkte sind schon übernommen
    d["normfrei_aus"] = stempel(d.get("sachverhalt"))
    return True
