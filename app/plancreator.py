"""Auditplan Creator (Ben, 19.12.2026).

In der Auditplanung öffnet der Knopf „Auditplan Creator“ ein Fenster mit Voreinstellungen, die Ben anpassen kann:

- Tagesbeginn und Tagesende je Audittag.
- Auditzeit je Standort, aufgeteilt nach Standard (Vorbelegung aus der Standortliste der Stammdaten bzw. der
  Kalkulation). Jeder Wert wird auf halbe Stunden gerundet. Damit die Gesamtauditzeit laut Beauftragung je Standard
  gleich bleibt, wird beim Aufrunden an anderer Stelle abgezogen (z. B. 2,11 Tage = 16,88 h → 17 h, die 0,12 h fehlen dann
  bei einem anderen Standort, der dafür abgerundet wird). Was übrig bleibt (Kalkulation < Beauftragung), steht als
  Restsumme im Fenster und wird von Ben per Drag & Drop auf einen oder mehrere Standorte verteilt.
- Daraus entsteht der Auditplan: Das Audit beginnt immer am Hauptstandort (Sitz). Die weiteren Standorte folgen in einer
  sinnvollen Reihenfolge (nächster Standort nach Postleitzahl, als einfache Näherung für die Entfernung). Wechselt der
  Standort innerhalb eines Tages, steht dazwischen eine Fahrt (nicht anrechenbar).

Rahmen je Tag wie im Auditplanvorschlag (app/planvorschlag.py): Abstimmung des Audittages, am ersten Tag Eröffnungsgespräch,
bei mehreren Auditoren Auditorenzeit, Tagesabschlussgespräch bzw. am letzten Tag Abschlussgespräch, Ende des Audittages,
Mittagspause bei Tagen über 6 Stunden. Die Rahmensessions zählen zur Auditzeit des Standorts, an dem sie stattfinden.
"""
from __future__ import annotations

import math
import re
import uuid
from datetime import date

from . import audits, db, eigennotizen, planung, planvorschlag, standorte, wordsync

RASTER = 0.5          # Stunden
SESSION_MAX = 120     # Minuten je fachlicher Session
SESSION_MAX_FUELLER = 480   # länger nur, damit keine Lückenfüller entstehen (Ben, 20.12.2026: nur Prozesse der Liste)
KLAERUNG = "Klärung offener Punkte"
FAHRZEIT = 30         # Minuten zwischen zwei Standorten am selben Tag
EPS = 1e-6
RAHMEN = planvorschlag.RAHMEN
AUDITORENZEIT = planvorschlag.AUDITORENZEIT


# ------------------------------------------------------------------ Rundung auf halbe Stunden

def _auf_raster(v: float) -> float:
    return math.floor(v / RASTER + 0.5 + EPS) * RASTER


def runden(werte: list[float], soll: float | None) -> tuple[list[float], float]:
    """Jeden Wert auf halbe Stunden runden, ohne die Summe über das Soll steigen zu lassen.

    Erst kaufmännisch auf 0,5 h; liegt die Summe dann über dem Soll, wird dort wieder abgerundet, wo das Aufrunden am
    wenigsten begründet war (kleinster Bruchteil über dem Raster). Ergebnis: (gerundete Werte, Rest = Soll − Summe).
    Ein positiver Rest wird von Ben verteilt; ein negativer bleibt nur, wenn schon die Kalkulation über dem Soll liegt
    oder das Soll selbst kein Vielfaches von 0,5 h ist."""
    r = [_auf_raster(max(v, 0.0)) if v > EPS else 0.0 for v in werte]
    if soll is None:
        return r, 0.0
    while sum(r) - soll >= RASTER - EPS:
        kand = [i for i, x in enumerate(r) if x >= RASTER - EPS and r[i] - werte[i] > -RASTER + EPS]
        if not kand:
            break
        # wo das Aufrunden am meisten zugelegt hat (bzw. am wenigsten abgerundet wurde)
        i = max(kand, key=lambda i: (round(r[i] - werte[i], 6), -werte[i]))
        r[i] -= RASTER
    return r, round(soll - sum(r), 2)


# ------------------------------------------------------------------ Standorte und Vorbelegung

def _schluessel(s: dict) -> str:
    return "|".join(standorte._n(s.get(k)) for k in ("name", "plz", "ort"))


def _plz_zahl(s: dict) -> int | None:
    m = re.match(r"\s*(\d{4,6})", str(s.get("plz") or ""))
    return int(m.group(1)[:5].ljust(5, "0")) if m else None


def reihenfolge(liste: list[dict]) -> list[dict]:
    """Hauptstandort zuerst, danach jeweils der nächste Standort nach Postleitzahl (Standorte ohne PLZ zum Schluss,
    in der Reihenfolge der Liste)."""
    if not liste:
        return []
    haupt = next((s for s in liste if s.get("haupt")), liste[0])
    offen = [s for s in liste if s is not haupt]
    out = [haupt]
    while offen:
        ref = _plz_zahl(out[-1])
        mit = [s for s in offen if _plz_zahl(s) is not None]
        if ref is not None and mit:
            n = min(mit, key=lambda s: abs(_plz_zahl(s) - ref))
        elif mit:
            n = mit[0]
        else:
            n = offen[0]
        out.append(n)
        offen.remove(n)
    return out


def basis(audit_id: str, spalten: list[dict]) -> dict:
    """Vorbelegung des Fensters. spalten: [{key: "1".."4" | "gesamt" | "sonst", name, soll (h) | None, s1 (h, bei
    Erstzertifizierung: Stufe-1-Anteil dieses Standards)}]. Werte je Standort in Stunden."""
    sd = audits.get_audit(audit_id)["stammdaten"]
    st = standorte.fuer_dokumente(sd)
    hinweise = []
    if not st:
        st = [{"name": str(sd.get("Organisation") or "Hauptstandort"), "zentrale": True,
               **{k: str(sd.get(f) or "") for k, f in standorte.SITZ.items() if k != "name"}}]
        hinweise.append("Im Stammdatenblatt ist keine Standortliste gepflegt – geplant wird nur am Hauptstandort.")
    orte = []
    namen = [standorte._n(s.get("name")) for s in st]
    keys_gesehen = set()
    for i, s in enumerate(st):
        d = {k: standorte._zahl_oder_0(s.get(f"dauer{k}")) for k in range(1, 5)}
        ges = sum(d.values()) or standorte._zahl_oder_0(s.get("dauer"))
        kalk = {}
        for sp in spalten:
            k = str(sp.get("key"))
            kalk[k] = d.get(int(k), 0.0) if k in ("1", "2", "3", "4") else (ges if k == "gesamt" else 0.0)
        # Ben (20.12.2026, METZ CONNECT): mehrere Standorte mit gleicher Firmierung am selben Ort fielen über den Schlüssel
        # (Name|PLZ|Ort) zu einer Zeile zusammen. Dann zählen auch Straße und AZ; eindeutige Schlüssel bleiben unverändert,
        # damit gemerkte Werte anderer Audits gültig bleiben.
        key = _schluessel(s) or f"s{i}"
        if sum(1 for x in st if _schluessel(x) == _schluessel(s)) > 1:
            key = "|".join([key, standorte._n(s.get("strasse")), standorte._n(s.get("az"))])
        if key in keys_gesehen:
            key = f"{key}#{i}"
        keys_gesehen.add(key)
        name = str(s.get("name") or "").strip() or f"Standort {i + 1}"
        if namen.count(standorte._n(s.get("name"))) > 1 and str(s.get("strasse") or "").strip():
            name = f"{name} ({str(s.get('strasse')).strip()})"   # gleiche Firmierung: Straße unterscheidet
        orte.append({"key": key, "name": name, "adresse": standorte.adresse_umbrochen(s),
                     "ort": ", ".join(filter(None, [str(s.get("strasse") or "").strip(),
                                                    " ".join(filter(None, [s.get("plz"), s.get("ort")]))])),
                     "plz": s.get("plz") or "", "haupt": bool(s.get("zentrale")) or i == 0, "kalk": kalk})
    # nur ein Hauptstandort
    gesehen = False
    for o in orte:
        o["haupt"] = o["haupt"] and not gesehen
        gesehen = gesehen or o["haupt"]
    rest, gerundet = {}, {o["key"]: {} for o in orte}
    for sp in spalten:
        k = str(sp.get("key"))
        soll = sp.get("soll")
        soll = float(soll) if soll not in (None, "") else None
        werte = [o["kalk"][k] for o in orte]
        s1 = float(sp.get("s1") or 0)
        # Erstzertifizierung: enthält die Kalkulation die Stufe 1, findet sie am Hauptstandort statt
        if s1 and soll is not None and abs(sum(werte) - (soll + s1)) < 0.05:
            werte[0] = max(werte[0] - s1, 0.0)
            hinweise.append(f"{sp.get('name') or k}: Stufe 1 ({_h(s1)} h) vom Hauptstandort abgezogen – sie ist eigens geplant.")
        r, rk = runden(werte, soll)
        for o, x in zip(orte, r):
            gerundet[o["key"]][k] = x
        rest[k] = rk
        if soll is not None and rk < -EPS:
            hinweise.append(f"{sp.get('name') or k}: Die Zeiten der Standorte liegen um {_h(-rk)} h über der beauftragten "
                            "Auditzeit – bitte an einem Standort kürzen (Rest auf den Standort ziehen).")
    for o in orte:
        o["gerundet"] = gerundet[o["key"]]
    folge = reihenfolge(orte)
    return {"standorte": folge, "rest": rest, "hinweise": hinweise}


def _h(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(",.").replace(".", ",") if x != int(x) else str(int(x))


# ------------------------------------------------------------------ Plan bauen

def _min(s: str, vorgabe: int) -> int:
    m = re.match(r"\s*(\d{1,2})[:.](\d{2})", s or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else vorgabe


def _team(sd: dict) -> tuple[list[str], list[str]]:
    team = [planung.kuerzel(x) for x in planung.team(sd)]
    keys = ["Auditleiter"] + [f"Auditor{i}" for i in range(1, 7)]
    lanes = [planung.kuerzel(str(sd.get(k)).strip()) for k in keys if str(sd.get(k) or "").strip() not in ("", "---")]
    lanes = list(dict.fromkeys(lanes)) or team[:1] or [""]
    return team, lanes


def _stuecke(w: int, laenge: int = SESSION_MAX) -> list[int]:
    """w Minuten (je Auditor) in Sessions von höchstens laenge Minuten, im 15-Minuten-Raster."""
    if w <= 0:
        return []
    n = max(1, math.ceil(w / laenge))
    return [x for x in planvorschlag._aufteilen(w, n) if x > 0]


# Ben (20.12.2026): „Ich möchte erst mal mit dem Managementrahmen starten, also alles aus Kapitel 4–10, und das auch alles
# zusammen. Da soll keine Auditorentrennung stattfinden … trennen können wir bei technischen Dingen, bei Personal und
# Einkauf usw.“ – Themen des Managementrahmens kommen zuerst und werden vom ganzen Team gemeinsam auditiert.
RX_MANAGEMENTRAHMEN = re.compile(
    r"(?i)kontext|anwendungsbereich|interessierte|\bführung|leitlinie|politik|\bziele|\bisms\b|managementsystem|"
    r"risiko|ressourcen|kompetenz|bewusstsein|sensibilis|kommunikation|dokumentenlenkung|dokumentierte|lenkung|"
    r"überwachung|messung|kennzahl|internes audit|interne audits|managementbewertung|management-?review|verbesserung|"
    r"korrektur|nichtkonform|rollen|verantwortlichkeit")


def ist_managementrahmen(session) -> bool:
    """Thema aus ISO 27001 Kapitel 4–10 (Normbezug der Themenliste, sonst Name)."""
    if not isinstance(session, str):
        return False
    name = planung.ohne_prozessnummer(session)[0]
    if name.startswith(("Begehung ", "Fahrt ", "Dokumentenprüfung")) or name in RAHMEN:
        return False
    t = next((x for x in planung.themen() if x["thema"] == session or x["thema"] == name), None)
    kap = [str(k) for k in ((t or {}).get("norm") or {}).get("ISO 27001") or []]
    if kap:
        return all(re.match(r"(4|5|6|7|8|9|10)(\.|$)", k) for k in kap)
    return bool(RX_MANAGEMENTRAHMEN.search(name))


def _gemeinsam_anteil(tage: list[dict], extra_min: int = 0) -> tuple[int, int]:
    """(gemeinsam auditierte Auditorenminuten, Auditorenminuten gesamt) wie in der Prüfung Auditplan (Kriterium 3)."""
    ges = gem = 0
    for t in tage:
        for z in t.get("zeilen") or []:
            if z.get("anrechenbar") is False or not z.get("dauer") or z["prozess"].startswith("Fahrt ") \
                    or z["prozess"] == "Pause":
                continue
            n = len([x for x in str(z.get("auditor") or "").split(",") if x.strip()])
            if not n:
                continue
            ges += z["dauer"] * n
            if n > 1:
                gem += z["dauer"] * n
    return gem, ges + extra_min


RX_BEGEHUNG = re.compile(r"(?i)physisch|gebäude|umgebung|produktion|betrieb|werk|netz|infrastruktur|technik|"
                         r"lager|logistik|rechenzentrum|server|arbeitsplatz")


def _name(x) -> str:
    return x["prozess"] if isinstance(x, dict) else str(x)


def bauen(tage: list[dict], orte: list[dict], sd: dict, sessions: list[str], fahrzeit: int = FAHRZEIT,
          dqs: bool = False, dqs_orte: list[str] | None = None, extra_min: int = 0) -> dict:
    """Ben (20.12.2026, zweimal und dann viermal „Klärung offener Punkte“): Die Sessionlänge wird so gewählt, dass die
    Themen bis zum Ende reichen – sind sie vorher aufgebraucht, wird mit längeren Sessions neu geplant (bis 4 h), solange
    dabei kein Thema herausfällt. Was dann noch fehlt, verlängert die Themen davor; „Klärung offener Punkte“ steht
    höchstens einmal im Plan."""
    # Managementrahmen (Kapitel 4–10) zuerst, gemeinsam (Ben, 20.12.2026)
    sessions = [x for x in sessions if ist_managementrahmen(x)] + [x for x in sessions if not ist_managementrahmen(x)]
    r = _bauen(tage, orte, sd, sessions, fahrzeit, dqs)
    if r["n_fueller"] and not r["n_offen"]:
        lg = r["laenge"]
        while lg < SESSION_MAX_FUELLER:
            lg += 15
            r2 = _bauen(tage, orte, sd, sessions, fahrzeit, dqs, laenge=lg)
            if r2["n_offen"]:
                break
            if r2["n_fueller"] < r["n_fueller"]:
                r = r2
            if not r["n_fueller"]:
                break
    # Prüfung Auditplan (Ben, 20.12.2026), Kriterium 3: bei mehreren Auditoren höchstens 50 % gemeinsam – sonst werden
    # weniger Themen des Managementrahmens gemeinsam geplant (die übrigen dann getrennt)
    gem, ges = _gemeinsam_anteil(r["tage"], extra_min)
    if ges and gem > ges / 2:
        for mg in range(r["n_gem"] - 1, -1, -1):
            r2 = _bauen(tage, orte, sd, sessions, fahrzeit, dqs, laenge=r["laenge"], max_gem=mg)
            g2, s2 = _gemeinsam_anteil(r2["tage"], extra_min)
            if g2 <= s2 / 2 or mg == 0:
                r = r2
                if mg < len([x for x in sessions if ist_managementrahmen(x)]):
                    r["hinweise"].append("Prüfung Auditplan: höchstens 50 % der Auditzeit gemeinsam – deshalb werden "
                                         f"nur {mg} Themen des Managementrahmens gemeinsam auditiert, die übrigen getrennt.")
                break
    einmal_klaerung(r["tage"])
    erlaubt = {_name(x) for x in sessions}
    if nur_prozesse(r["tage"], erlaubt):
        r["hinweise"].append("Einzelne Sessions haben keinen Prozess der Liste – bitte im Plan einen Prozess zuordnen.")
    return r


def _bauen(tage: list[dict], orte: list[dict], sd: dict, sessions: list[str], fahrzeit: int = FAHRZEIT,
           dqs: bool = False, laenge: int | None = None, max_gem: int | None = None) -> dict:
    """tage: [{datum, beginn, ende}] (sortiert), orte: [{name, minuten (Auditorenminuten), haupt}] in Planreihenfolge.
    Ergebnis {tage: [{datum, beginn, zeilen}], hinweise, je_standort}."""
    team, lanes = _team(sd)
    L, k_team = len(lanes), max(len(team), 1)
    alle = ", ".join(team)
    day_lanes = lanes
    hinweise = []
    offen = list(sessions)
    n = len(tage)
    budget = [int(round(o["minuten"])) for o in orte]
    geplant = [0] * len(orte)

    def zeile(prozess, dauer, auditor, oi=None, **extra):
        z = {"uid": uuid.uuid4().hex[:10], "prozess": prozess, "dauer": int(dauer), "auditor": auditor, "vorschlag": True,
             "aus_creator": True, **extra}
        if oi is not None:   # Ben (20.12.2026): Anschrift statt Firmierung, umbrochen auf 20 Zeichen
            z["standort" if dqs else "ort"] = orte[oi].get("adresse") or orte[oi]["name"]
        if prozess in ("Pause",) or prozess.startswith("Fahrt "):
            z["auditor"] = alle if dqs else ""
            if dqs:
                z["anrechenbar"] = False
        if tag_remote and prozess not in ("Pause", "Ende des Audittages"):
            z["remote"] = True   # Ben (20.12.2026): Haken „Remote“ am Audittag
        return z

    def buchen(oi, pm):
        budget[oi] -= pm
        geplant[oi] += pm

    # Sessionlänge so, dass möglichst alle Themen (und je weiterem Standort eine Begehung) Platz finden: 45–120 min
    fach_w = sum(budget) / L - sum(RAHMEN["Abstimmung des Audittages"] + RAHMEN["Tagesabschlussgespräch"]
                                   + (AUDITORENZEIT if L > 1 else 0) for _ in tage) * k_team / L
    n_gem = len([x for x in sessions if ist_managementrahmen(x)]) if L > 1 else 0
    anzahl = (n_gem + math.ceil((len(sessions) - n_gem + max(len(orte) - 1, 0) * L) / L)) or 1
    # Stufe 1 (Sessions mit Normbezug): kürzere Sessions erlaubt, damit alle Pflichtpunkte nach ISO/IEC 17021-1 Platz finden
    untergrenze = 30 if any(isinstance(x, dict) for x in sessions) else 45
    if laenge is None:
        laenge = int(min(SESSION_MAX, max(untergrenze, fach_w / anzahl)) // 15 * 15)
    n_fueller = 0
    n_gem = 0
    tag_remote = False

    # Ben (20.12.2026): jede Begehung bekommt einen Prozess der Liste (passend zum Standort, sonst der nächste) –
    # vorab zurückgelegt, damit er nicht schon an den Tagen davor verplant ist
    reserviert = {}
    if not all(t.get("remote") for t in tage):
        for oi_r, o in enumerate(orte):
            if o.get("haupt") or o["minuten"] <= 0:
                continue
            i_b = next((i for i, x in enumerate(offen) if isinstance(x, str) and not ist_managementrahmen(x)
                        and RX_BEGEHUNG.search(x)), None)
            if i_b is None:
                i_b = next((i for i in range(len(offen) - 1, -1, -1) if isinstance(offen[i], str)
                            and not ist_managementrahmen(offen[i])), None)
            if i_b is not None:
                reserviert[oi_r] = offen.pop(i_b)
    oi = 0
    out = []
    begehung = set()
    ueberlauf = 0
    for di, tag in enumerate(tage):
        # Ben (19.12.2026): welcher Auditor an welchem Tag verfügbar ist (Kürzel); ohne Angabe alle
        verf = tag.get("auditoren")
        verf = None if verf is None else {planung.kuerzel(x) if " " in str(x) else str(x).strip() for x in verf}
        day_team = [k for k in team if verf is None or k in verf]
        if not day_team:
            day_team = list(team)
            hinweise.append(f"{date.fromisoformat(tag['datum']):%d.%m.%Y}: Kein Auditor als verfügbar markiert – alle eingeplant.")
        tag_remote = bool(tag.get("remote"))
        fz = 0 if tag_remote else fahrzeit   # remote: keine Fahrt zwischen den Standorten
        day_lanes = [k for k in lanes if k in day_team] or day_team[:1]
        L, k_team = len(day_lanes), max(len(day_team), 1)
        alle = ", ".join(day_team)
        beginn, ende = _min(tag.get("beginn"), 9 * 60), _min(tag.get("ende"), 17 * 60 + 30)
        if ende <= beginn:
            ende = beginn + 8 * 60 + 30
        letzter = di == n - 1
        vor = ["Abstimmung des Audittages"] + (["Eröffnungsgespräch"] if di == 0 else [])
        nach = (["Auditorenzeit"] if L > 1 else []) + (["Abschlussgespräch"] if letzter else ["Tagesabschlussgespräch"])
        nach_w = sum(RAHMEN[x] for x in nach)
        while oi < len(orte) - 1 and budget[oi] <= 0:
            oi += 1
        zl = []
        for x in vor:
            zl.append(zeile(x, RAHMEN[x], alle, oi))
            buchen(oi, RAHMEN[x] * k_team)
        cur = beginn + sum(RAHMEN[x] for x in vor)
        lang = ende - beginn > 6 * 60
        pause_da = not lang

        def pause_pruefen(d):
            nonlocal cur, pause_da
            if not pause_da and cur >= 11 * 60 and (cur >= 12 * 60 or cur + d > 12 * 60 + 45):
                zl.append(zeile("Pause", planvorschlag.PAUSE, "", oi))
                cur += planvorschlag.PAUSE
                pause_da = True

        while True:
            frei = ende - nach_w - cur - (0 if pause_da else planvorschlag.PAUSE)
            if letzter:
                frei = 10 ** 6   # am letzten Tag muss alles hinein (Hinweis, wenn das Tagesende überschritten wird)
            if frei < 15:
                break
            if budget[oi] <= 0:
                if oi + 1 >= len(orte):
                    break
                if fz and frei <= fz + 30 and not letzter:
                    break   # lohnt sich heute nicht mehr – der nächste Standort beginnt am nächsten Tag
                oi += 1
                if fz:
                    pause_pruefen(fz)
                    zl.append(zeile(f"Fahrt zum Standort {orte[oi]['name']}", fz, "", oi))
                    cur += fz
                continue
            # Endet der Tag an diesem Standort, gehören die Abschlusssessions des Tages zu seiner Zeit
            rest_pm = budget[oi]
            letzter_ort = all(b <= 0 for b in budget[oi + 1:])
            bedarf_w = math.ceil(rest_pm / L)
            reise_min = fz + 30 if fz else 15
            if letzter_ort or bedarf_w >= frei or (not letzter and frei - bedarf_w <= reise_min):
                bedarf_w = math.ceil(max(rest_pm - nach_w * k_team, 0) / L)
            w = min(bedarf_w, frei)
            w = w - w % 5 if w < bedarf_w else w
            if w <= 0:
                if letzter_ort or oi + 1 >= len(orte):
                    break
                # der Rest reicht nur noch für den Abschluss – der nächste Standort beginnt am nächsten Tag
                break
            for d in _stuecke(w, laenge):
                pause_pruefen(d)
                begehung_faellig = not orte[oi].get("haupt") and oi not in begehung and not tag_remote
                if (len(day_lanes) > 1 and offen and not begehung_faellig and ist_managementrahmen(offen[0])
                        and (max_gem is None or n_gem < max_gem)):
                    n_gem += 1
                    # Managementrahmen: eine Session für das ganze Team, keine Auditorentrennung
                    zl.append(zeile(offen.pop(0), d, ", ".join(day_lanes), oi, gemeinsam=True))
                    buchen(oi, d * L)
                    cur += d
                    continue
                for j, k in enumerate(day_lanes):
                    extra = {}
                    if j == 0 and not orte[oi].get("haupt") and oi not in begehung and not tag_remote:
                        # Ben (20.12.2026): „Begehung Standort …“ als Zusammenfassung vorn, darunter passende Prozesse
                        begehung.add(oi)
                        name = reserviert.pop(oi, None) or (offen.pop(0) if offen else f"Begehung Standort {orte[oi]['name']}")
                        extra = {"oberthema": f"Begehung Standort {orte[oi]['name']}"}
                    else:   # getrennte Sessions: möglichst kein Thema des Managementrahmens (das gehört zusammen)
                        i_n = next((i for i, x in enumerate(offen) if not ist_managementrahmen(x)), 0) \
                            if len(day_lanes) > 1 else 0
                        name = offen.pop(i_n) if offen else None
                    if name is None:   # Themen aufgebraucht – Lückenfüller, wird unten mit der Session davor verbunden
                        name = (f"Stichproben am Standort {orte[oi]['name']}" if not orte[oi].get("haupt")
                                else "Klärung offener Punkte")
                        extra = {"_fueller": True}
                        n_fueller += 1
                    if isinstance(name, dict):   # Stufe 1: Session mit Normbezug (app/stufe1.py)
                        if name.get("norm"):
                            extra = {**extra, **({"norm_dqs": name["norm"]} if dqs else {"norm": name["norm"]})}
                        name = name["prozess"]
                    z = zeile(name, d, k, oi, **extra)
                    if j:
                        z["parallel"] = True
                    zl.append(z)
                buchen(oi, d * L)
                cur += d
            if w < bedarf_w:
                break
            if letzter_ort:
                break
        if not pause_da:
            zl.append(zeile("Pause", planvorschlag.PAUSE, "", oi))
            cur += planvorschlag.PAUSE
        for x in nach:
            zl.append(zeile(x, RAHMEN[x], alle, oi))
            buchen(oi, RAHMEN[x] * k_team)
            cur += RAHMEN[x]
        zl.append(zeile("Ende des Audittages", 0, "", oi))
        zl = fueller_verbinden(zl)
        _auditorenzeit_begrenzen(zl)
        if letzter:
            ueberlauf = cur - ende
        if cur > ende + 1:
            hinweise.append(f"{date.fromisoformat(tag['datum']):%d.%m.%Y}: Der Tag endet erst um {cur // 60:02d}:{cur % 60:02d} "
                            f"statt {ende // 60:02d}:{ende % 60:02d} – Tagesende verlängern oder einen weiteren Tag wählen.")
        out.append({"datum": tag["datum"], "beginn": f"{beginn // 60:02d}:{beginn % 60:02d}", "zeilen": zl})
    # Rundungsreste (z. B. bei drei Auditoren) auf die letzte fachliche Session des letzten Tages
    diff = sum(budget)
    if diff and out:
        fach = [z for z in out[-1]["zeilen"] if z["prozess"] not in RAHMEN and z.get("auditor")
                and not z["prozess"].startswith("Fahrt ")]
        if fach and diff % L == 0 or (fach and L == 1):
            gruppe = fach[-L:] if len(fach) >= L else fach
            for z in gruppe:
                z["dauer"] = max(z["dauer"] + diff // L, 0)
            out[-1]["zeilen"] = [z for z in out[-1]["zeilen"] if z["dauer"] > 0 or z["prozess"] in RAHMEN]
            oi_last = len(orte) - 1
            while oi_last > 0 and geplant[oi_last] == 0:
                oi_last -= 1
            geplant[oi_last] += diff
            budget = [0] * len(budget)
            diff = 0
    if diff:
        hinweise.append(f"{_h(abs(diff) / 60)} h Auditzeit konnten nicht genau verteilt werden – bitte im Plan nachtragen.")
    if offen:
        hinweise.append(f"{len(offen)} Thema/Themen passen zeitlich nicht mehr hinein: "
                        + ", ".join(x["prozess"] if isinstance(x, dict) else x for x in offen))
    leer = [o["name"] for o, g in zip(orte, geplant) if o["minuten"] > 0 and g <= 0]
    if leer:
        hinweise.append("Ohne Zeit im Plan: " + ", ".join(leer))
    return {"tage": out, "hinweise": hinweise, "ueberlauf": ueberlauf, "n_fueller": n_fueller,
            "n_offen": len(offen) + len(reserviert),
            "n_gem": n_gem,
            "laenge": laenge,
            "je_standort": [{"name": o["name"], "soll_h": round(o["minuten"] / 60, 2), "geplant_h": round(g / 60, 2)}
                            for o, g in zip(orte, geplant)]}


def _ort_von(z: dict) -> str:
    return str(z.get("standort") or z.get("ort") or "")


def _auditorenzeit_begrenzen(zl: list[dict]) -> None:
    """Prüfung Auditplan (Ben, 20.12.2026), Kriterium 5: „Auditorenabstimmung“ (bei uns „Auditorenzeit“) höchstens 10 %
    der für den Tag geplanten Auditorenzeit. An kurzen Tagen wird sie gekürzt (5-min-Raster, unter 10 min entfällt sie);
    die frei gewordene Zeit bekommt die fachliche Session davor (gleiche Auditoren), die Summe bleibt gleich."""
    az = next((z for z in zl if z["prozess"] == "Auditorenzeit"), None)
    if az is None:
        return
    n = lambda z: len([x for x in str(z.get("auditor") or "").split(",") if x.strip()])
    ges = sum(z["dauer"] * n(z) for z in zl if z.get("anrechenbar") is not False and n(z)
              and z["prozess"] != "Pause" and not z["prozess"].startswith("Fahrt "))
    if az["dauer"] * n(az) <= ges * 0.1:
        return
    neu = int(ges * 0.1 / max(n(az), 1)) // 5 * 5
    if neu < 10:
        neu = 0
    frei = az["dauer"] - neu
    i = zl.index(az)
    # letzte fachliche Gruppe davor: eine gemeinsame Session oder Session + parallele Sessions
    j = i - 1
    while j >= 0 and (zl[j]["prozess"] in RAHMEN or zl[j]["prozess"].startswith("Fahrt ")):
        j -= 1
    if j < 0:
        return
    k = j
    while k > 0 and zl[k].get("parallel"):
        k -= 1
    gruppe = zl[k:j + 1]
    if sum(n(z) for z in gruppe) != n(az):
        return   # Auditoren passen nicht zusammen – lieber nichts verschieben
    for z in gruppe:
        z["dauer"] += frei
    if neu:
        az["dauer"] = neu
    else:
        zl.remove(az)


def fueller_verbinden(zl: list[dict]) -> list[dict]:
    """Ben (20.12.2026): „zweimal Klärung offener Punkte geht nicht“. Sind die Themen aufgebraucht, verlängert die
    restliche Zeit die Session unmittelbar davor (gleicher Standort, gleiche Auditoren); Uhrzeiten und Summen bleiben
    gleich, weil nur Dauer umgehängt wird; die Zeit wird gleichmäßig auf die Themen davor (über die Pause hinweg, bis
    zum Rahmen bzw. Standortwechsel) verteilt. Geht das nicht (z. B. nach der Pause), werden aufeinanderfolgende Lückenfüller
    zu einer Session zusammengefasst; ein Lückenfüller neben einem Thema heißt „Vertiefung: <Thema>“."""
    gruppen: list[list[dict]] = []
    for z in zl:
        if z.get("parallel") and gruppen:
            gruppen[-1].append(z)
        else:
            gruppen.append([z])
    out: list[list[dict]] = []

    def fachlich(z):   # „Klärung offener Punkte“ steht auch im Rahmenkatalog – als Lückenfüller zählt sie fachlich
        return z.get("_fueller") or (z["prozess"] not in RAHMEN and not z["prozess"].startswith(("Fahrt ", "Begehung ")))

    def passt(vor, g):
        return (len(vor) == len(g) and _ort_von(vor[0]) == _ort_von(g[0])
                and [z.get("auditor") for z in vor] == [z.get("auditor") for z in g] and all(fachlich(z) for z in vor))

    def ist_pause(v):
        return len(v) == 1 and v[0]["prozess"] == "Pause"

    for g in gruppen:
        fb = [z.get("_fueller") for z in g]
        vor = next((v for v in reversed(out) if not ist_pause(v)), None)   # über die Pause hinweg
        if all(fb) and vor is not None and passt(vor, g):
            # die Zeit auf die Themen davor (bis zur Pause / zum Rahmen) verteilen, im 15-Minuten-Raster
            kand = []   # von hinten: Themen desselben Standorts und Teams, über die Pause hinweg bis zum Rahmen
            for v in reversed(out):
                if ist_pause(v):
                    continue
                if not passt(v, g) or v[0].get("_fueller"):
                    break
                kand.append(v)
            kand = kand or [vor]
            d = g[0]["dauer"]
            for i in range(d // 15):
                for a in kand[i % len(kand)]:
                    a["dauer"] += 15
            for a in kand[0]:
                a["dauer"] += d % 15
            continue
        if any(fb) and not all(fb):
            for z in g:
                if z.get("_fueller"):
                    thema = next((a["prozess"] for a in (vor or []) if a.get("auditor") == z.get("auditor")
                                  and not a.get("_fueller") and a["prozess"] not in RAHMEN), "")
                    if thema and not thema.startswith(("Fahrt ", "Begehung ", "Vertiefung: ")) and thema != "Pause":
                        z["prozess"] = f"Vertiefung: {thema}"
                    z.pop("_fueller", None)
        out.append(g)
    for g in out:
        for z in g:
            z.pop("_fueller", None)
    return [z for g in out for z in g]


def nur_prozesse(tage: list[dict], erlaubt: set) -> int:
    """Ben (20.12.2026): „Stelle sicher, dass in jeder Session auch Prozesse auditiert werden. Keine Sachen
    reinschreiben, die nicht in der Prozessliste stehen.“ Fachliche Zeilen ohne Prozess der Liste (Lückenfüller wie
    „Vertiefung: …“, „Stichproben …“, „Klärung offener Punkte“, Begehung ohne Prozess) werden aufgelöst: läuft parallel
    ein Prozess, kommt der Auditor dazu; sonst verlängert die Zeit die Prozess-Session davor (über die Pause hinweg),
    sonst die danach – Uhrzeiten und Auditzeit bleiben gleich. Ergebnis: Anzahl der Zeilen, die nicht aufgelöst wurden."""
    def fach(z):
        p = str(z.get("prozess") or "")
        return p and p not in RAHMEN and p != "Pause" and not p.startswith("Fahrt ") and p != "Ende des Audittages" \
            or p == KLAERUNG

    def ok(z):
        return str(z.get("prozess") or "") in erlaubt

    offen = 0
    for t in tage:
        gruppen: list[list[dict]] = []
        for z in t.get("zeilen") or []:
            if z.get("parallel") and gruppen:
                gruppen[-1].append(z)
            else:
                gruppen.append([z])
        i = 0
        while i < len(gruppen):
            g = gruppen[i]
            schlecht = [z for z in g if fach(z) and not ok(z)]
            if not schlecht:
                i += 1
                continue
            gut = [z for z in g if fach(z) and ok(z)]
            if gut:   # parallel läuft ein Prozess: der Auditor kommt dazu
                for z in schlecht:
                    ziel = gut[0]
                    ziel["auditor"] = ", ".join(dict.fromkeys(
                        [x.strip() for x in (str(ziel.get("auditor") or "") + "," + str(z.get("auditor") or "")).split(",")
                         if x.strip()]))
                    g.remove(z)
                g[0]["parallel"] = False
                g[0]["dauer"] = max(int(x.get("dauer") or 0) for x in [g[0]] + gut)
                for x in g[1:]:
                    x["parallel"] = True
                i += 1
                continue
            if len(schlecht) != len([z for z in g if fach(z)]):
                i += 1
                offen += len(schlecht)
                continue
            d = int(g[0].get("dauer") or 0)
            aud = sorted(x.strip() for z in g for x in str(z.get("auditor") or "").split(",") if x.strip())

            def passt(h):
                return h and all(fach(z) and ok(z) for z in h) and \
                    sorted(x.strip() for z in h for x in str(z.get("auditor") or "").split(",") if x.strip()) == aud

            ziel = None
            for j in range(i - 1, -1, -1):   # davor, über die Pause hinweg
                if passt(gruppen[j]):
                    ziel = gruppen[j]
                    break
                if not (len(gruppen[j]) == 1 and gruppen[j][0]["prozess"] == "Pause"):
                    break
            if ziel is None:
                for j in range(i + 1, len(gruppen)):
                    if passt(gruppen[j]):
                        ziel = gruppen[j]
                        break
                    if not (len(gruppen[j]) == 1 and gruppen[j][0]["prozess"] == "Pause"):
                        break
            if ziel is None:
                offen += len(schlecht)
                i += 1
                continue
            for z in ziel:
                z["dauer"] = int(z.get("dauer") or 0) + d
            gruppen.pop(i)
        t["zeilen"] = [z for g in gruppen for z in g]
    return offen


def einmal_klaerung(tage: list[dict]) -> None:
    """Kein fachliches Thema doppelt im ganzen Plan (Ben, 20.12.2026: „zweimal Klärung offener Punkte geht nicht“,
    „wichtig ist nur, dass da nichts doppelt erscheint“). Gilt für „Klärung offener Punkte“, „Stichproben am Standort …“
    und jedes andere Thema. Eine weitere Zeile gleichen Namens wird mit der fachlichen Session davor (gleicher Auditor,
    gleicher Tag, auch über die Pause) zusammengelegt; geht das nicht, heißt sie „Vertiefung: <Thema davor>“ (ein noch
    nicht benutztes). Uhrzeiten und Auditzeit bleiben gleich. Fahrten und Rahmensessions sind ausgenommen."""
    def fachlich(p: str) -> bool:
        return bool(p) and (p == KLAERUNG or p not in RAHMEN) and not p.startswith("Fahrt ")

    benutzt: set = set()
    themen: dict[str, list[str]] = {}   # je Auditor: bisherige Themen, neuestes zuletzt
    teil = 0
    for t in tage:
        zl = t.get("zeilen") or []
        neu = []
        for i, z in enumerate(zl):
            p = str(z.get("prozess") or "").strip()
            if not fachlich(p) or p not in benutzt:
                if fachlich(p):
                    benutzt.add(p)
                    if not p.startswith(("Begehung ", "Vertiefung: ", "Stichproben ")) and p != KLAERUNG:
                        themen.setdefault(str(z.get("auditor")), []).append(p)
                neu.append(z)
                continue
            # direkt davor (über die Pause) eine fachliche Session desselben Auditors? Dann dort anhängen – nur ohne
            # Parallelsessions, damit die Uhrzeiten der anderen Auditoren stimmen
            j = len(neu) - 1
            while j >= 0 and neu[j]["prozess"] == "Pause":
                j -= 1
            v = neu[j] if j >= 0 else None
            einzeln = not z.get("parallel") and not (i + 1 < len(zl) and zl[i + 1].get("parallel"))
            if (v is not None and einzeln and not v.get("parallel") and v.get("auditor") == z.get("auditor")
                    and not (j + 1 < len(neu) and neu[j + 1].get("parallel"))
                    and fachlich(v["prozess"]) and not v["prozess"].startswith("Begehung ")
                    and isinstance(v.get("dauer"), int) and isinstance(z.get("dauer"), int)):
                v["dauer"] += z["dauer"]
                continue
            name = next((f"Vertiefung: {x}" for x in reversed(themen.get(str(z.get("auditor")), []))
                         if f"Vertiefung: {x}" not in benutzt), None)
            while name is None:
                teil += 1
                name = f"Stichproben zu den auditierten Themen (Teil {teil})"
                if name in benutzt:
                    name = None
            z["prozess"] = name
            benutzt.add(name)
            neu.append(z)
        t["zeilen"] = neu


def _fachlich(tag: dict) -> bool:
    return any(z["prozess"] not in RAHMEN and z.get("auditor") and not z["prozess"].startswith("Fahrt ")
               for z in tag["zeilen"])


def _gekuerzt(tage: list[dict], f: float) -> list[dict]:
    out = []
    for t in tage:
        b, e = _min(t.get("beginn"), 9 * 60), _min(t.get("ende"), 17 * 60 + 30)
        if e <= b:
            e = b + 8 * 60 + 30
        e2 = b + int(round((e - b) * f / 15)) * 15
        out.append({**t, "ende": f"{e2 // 60:02d}:{e2 % 60:02d}"})
    return out


def bauen_tage(tage: list[dict], orte: list[dict], sd: dict, sessions: list[str], fahrzeit: int = FAHRZEIT,
               dqs: bool = False, dqs_orte: list[str] | None = None, extra_min: int = 0) -> dict:
    """Wie bauen, aber alle von Ben gewählten Tage werden genutzt: Braucht die Auditzeit weniger als die Zeitfenster,
    enden die Tage gleichmäßig früher (statt dass die letzten Tage leer bleiben). Nur wenn das nicht reicht, entfallen
    leere Tage am Ende (mit Hinweis)."""
    r = bauen(tage, orte, sd, sessions, fahrzeit, dqs, dqs_orte, extra_min)
    if len(tage) > 1 and not _fachlich(r["tage"][-1]):
        lo, hi, best = 0.2, 1.0, None
        for _ in range(14):
            f = (lo + hi) / 2
            rf = bauen(_gekuerzt(tage, f), orte, sd, sessions, fahrzeit, dqs, dqs_orte, extra_min)
            if rf["ueberlauf"] <= 0 and all(_fachlich(t) for t in rf["tage"]):
                best, hi = rf, f
            elif rf["ueberlauf"] > 0:
                lo = f
            else:
                hi = f
        if best is not None:
            best["hinweise"] = [h for h in best["hinweise"] if "endet erst" not in h]
            best["hinweise"].insert(0, "Die beauftragte Auditzeit füllt die eingestellten Tageszeiten nicht ganz – "
                                    "die Audittage enden deshalb gleichmäßig früher.")
            return best
    weg = []
    while True:
        leer = 0
        for t in reversed(r["tage"]):
            if _fachlich(t):
                break
            leer += 1
        if not leer or len(tage) - leer < 1:
            break
        weg = tage[len(tage) - leer:] + weg
        tage = tage[:len(tage) - leer]
        r = bauen(tage, orte, sd, sessions, fahrzeit, dqs, dqs_orte, extra_min)
    if weg:
        r["hinweise"].insert(0, "Die Auditzeit wird an diesen Tagen nicht gebraucht – sie sind nicht eingeplant: "
                             + ", ".join(f"{date.fromisoformat(t['datum']):%d.%m.%Y}" for t in weg))
    return r


def _mit_dokpruefung(tl: list[dict], orte: list[dict], sd: dict, sessions: list, fahrzeit: int, dqs: bool,
                     dqs_orte, haupt: dict) -> dict:
    """Ben (20.12.2026): Tage mit Haken „Dokumentenprüfung“ bekommen die Themen, für die die Norm dokumentierte
    Information fordert (dazu Asset- und Risikomanagement); diese Themen fallen aus den Vor-Ort-Tagen heraus."""
    from . import dokpruefung
    dok = [t for t in tl if t.get("dokpruefung")]
    vor_ort = [t for t in tl if not t.get("dokpruefung")]
    orte = [dict(o) for o in orte if o["minuten"] > 0]
    if not dok:
        return bauen_tage(tl, orte, sd, sessions, fahrzeit, dqs, dqs_orte)
    gesamt = sum(o["minuten"] for o in orte)
    _, lanes = _team(sd)

    def n_lanes(t):
        verf = t.get("auditoren")
        verf = None if verf is None else {planung.kuerzel(x) if " " in str(x) else str(x).strip() for x in verf}
        return len([k for k in lanes if verf is None or k in verf]) or 1

    # Schätzung, wie viel an die Tage vor Ort passt (genau ermittelt wird es unten durch Probieren)
    vor_ort_kap = 0
    for t in vor_ort:
        b, e = _min(t.get("beginn"), 9 * 60), _min(t.get("ende"), 17 * 60 + 30)
        vor_ort_kap += max(e - b - (30 if e - b > 6 * 60 else 0), 0) * n_lanes(t)
    vor_ort_kap -= max(len(orte) - 1, 0) * fahrzeit * max(len(lanes), 1)
    vor_ort_kap = max(vor_ort_kap, 0)
    # Themen für die Tage vor Ort: etwa eine Session von SESSION_MAX je Auditor und Zeitblock
    # Ben (20.12.2026): nur Prozesse der Liste – anteilig zur Zeit, mindestens einer je Dokumentenprüfungstag; der
    # Managementrahmen bleibt für die gemeinsamen Sessions vor Ort
    dok_tage_min = sum(max(_min(t.get("ende"), 17 * 60 + 30) - _min(t.get("beginn"), 9 * 60) - 30, 0) * n_lanes(t) for t in dok)
    anteil = min(dok_tage_min / gesamt, 1.0) if gesamt else 1.0
    n_dok = max(len(dok), round(len([x for x in sessions if not ist_managementrahmen(x)]) * anteil))
    n_dok = min(n_dok, max(len(sessions) - (1 if vor_ort else 0), 0))
    kand, rest = dokpruefung.auswahl(sessions, n_dok, ausnehmen=ist_managementrahmen if vor_ort else None)
    adresse = (haupt or {}).get("adresse") or ""
    dok_kap = dokpruefung.bauen(dok, kand, sd, adresse, dqs)["minuten"]

    def vor_ort_bauen(rd):
        nicht = [k["quelle"] for k in kand if k not in rd["genutzt"] and k["quelle"] is not None]
        rest_sessions = [s for s in sessions if s in rest or s in nicht]
        o2 = [dict(o) for o in orte]
        m = rd["minuten"]
        # Zeit der Dokumentenprüfung abziehen (Ben, 20.12.2026): am Hauptstandort bleibt genug für den Managementrahmen
        # (gemeinsam, mittlere Sessionlänge je Thema und Auditor, dazu Eröffnung), der Rest kommt anteilig von den weiteren
        # Standorten; reicht das nicht, wieder vom Hauptstandort (30-min-Raster)
        n_mr = len([x for x in rest_sessions if ist_managementrahmen(x)])
        L_ = max(len(lanes), 1)
        slots = n_mr * L_ + max(len(rest_sessions) - n_mr, 0) + 1
        dauer_est = max(sum(o["minuten"] for o in o2) - m, 0) / slots   # mittlere Sessionlänge vor Ort
        reserve = int((n_mr * dauer_est + 2 * 60) * L_)
        for o in o2:
            o["dok"] = 0
        h = next((o for o in o2 if o.get("haupt")), o2[0] if o2 else None)
        andere = [o for o in o2 if o is not h]
        frei_h = max(h["minuten"] - reserve, 0) if h else 0
        vom_h = min(frei_h, m)
        summe = sum(o["minuten"] for o in andere)
        rest_m = m - vom_h
        for o in andere:
            o["dok"] = min(o["minuten"], int(rest_m * o["minuten"] / summe) // 30 * 30) if summe else 0
        rest_m = m - vom_h - sum(o["dok"] for o in andere)
        if h:
            h["dok"] = min(h["minuten"], vom_h + rest_m)
            rest_m -= h["dok"] - vom_h
        for o in andere:
            zus = min(o["minuten"] - o["dok"], max(rest_m, 0))
            o["dok"] += zus
            rest_m -= zus
        for o in o2:
            o["minuten"] -= o["dok"]
        if vor_ort and any(o["minuten"] > 0 for o in o2):
            r = bauen_tage(vor_ort, [o for o in o2 if o["minuten"] > 0], sd, rest_sessions, fahrzeit, dqs, dqs_orte,
                           extra_min=rd["minuten"])
        else:
            r = {"tage": [], "hinweise": [], "je_standort": []}
        # Abweichung vom Zeitfenster (Auditorenminuten): > 0 = Tage enden zu spät, < 0 = Fenster bleibt frei
        diff = 0
        fenster = {t["datum"]: t for t in vor_ort}
        for t in r["tage"]:
            f = fenster.get(t["datum"])
            if not f:
                continue
            ende = _min(t.get("beginn"), 9 * 60) + sum(int(z.get("dauer") or 0) for z in t["zeilen"] if not z.get("parallel"))
            diff += (ende - _min(f.get("ende"), 17 * 60 + 30)) * n_lanes(f)
        for f in vor_ort:   # nicht eingeplante Tage bleiben ganz frei
            if f["datum"] not in {t["datum"] for t in r["tage"]}:
                diff -= (_min(f.get("ende"), 17 * 60 + 30) - _min(f.get("beginn"), 9 * 60)) * n_lanes(f)
        return r, o2, diff

    # Ben (20.12.2026): „Es soll nichts frei bleiben, er soll die Zeitfenster planen, die ich angegeben habe.“
    # Die Dokumentenprüfungstage werden voll geplant (Auditzeit von der Uhr nehmen), die Tage vor Ort bekommen den Rest;
    # vor Ort bleiben aber mindestens rund 3 h je Auditor und Tag. Passt der Rest nicht an die Tage vor Ort, nimmt die
    # Dokumentenprüfung mehr auf – probieren, bis es aufgeht.
    min_vor_ort = sum(3 * 60 * n_lanes(t) for t in vor_ort)
    ziel = min(dok_kap, max(gesamt - min_vor_ort, 0))
    best = None
    for _ in range(8):
        rd = dokpruefung.bauen(dok, kand, sd, adresse, dqs, ziel)
        r, o2, diff = vor_ort_bauen(rd)
        if best is None or abs(diff) < abs(best[3]):
            best = (rd, r, o2, diff)
        if abs(diff) < 15 or not vor_ort:
            break
        if diff < 0 and ziel >= min(dok_kap, max(gesamt - min_vor_ort, 0)):
            break   # vor Ort bleibt Zeit frei, die Dokumentenprüfung ist schon so voll wie möglich
        neu = min(max(ziel + int(math.ceil(diff / 15)) * 15, 0), dok_kap)
        if neu == ziel:
            break
        ziel = neu
    rd, r, orte, diff = best
    hinweise = list(rd["hinweise"])
    if vor_ort and not r["tage"]:
        hinweise.append("Die Dokumentenprüfung braucht die ganze Auditzeit – für die Tage vor Ort bleibt nichts.")
    if rd["minuten"] < dok_kap - 15:
        hinweise.append(f"Die beauftragte Auditzeit reicht nicht für alle Zeitfenster – die Dokumentenprüfungstage sind "
                        f"zusammen {_h((dok_kap - rd['minuten']) / 60)} h kürzer, damit vor Ort je Auditor und Tag "
                        f"mindestens 3 h bleiben.")
    elif diff < -15:
        hinweise.append(f"Die beauftragte Auditzeit reicht nicht für alle Zeitfenster – die Tage vor Ort enden "
                        f"gleichmäßig früher (zusammen {_h(-diff / 60)} h Auditorenzeit).")
    r["je_standort"] = list(r.get("je_standort") or [])
    dok_h = {o["name"]: o.get("dok", 0) / 60 for o in orte}
    for name, h in dok_h.items():
        x = next((y for y in r["je_standort"] if y["name"] == name), None)
        if x is None and h:
            x = {"name": name, "soll_h": 0, "geplant_h": 0}
            r["je_standort"].append(x)
        if x is not None:
            x["soll_h"] = round(x["soll_h"] + h, 2)
            x["geplant_h"] = round(x["geplant_h"] + h, 2)
    if rd["tage"]:
        hinweise.insert(0, f"Dokumentenprüfung: {len(rd['genutzt'])} Themen an {len(rd['tage'])} Tag(en), "
                           f"{_h(rd['minuten'] / 60)} h Auditzeit (anteilig von den Standorten abgezogen).")
    r["tage"] = sorted(rd["tage"] + r["tage"], key=lambda t: t["datum"])
    r["hinweise"] = hinweise + list(r.get("hinweise") or [])
    return r


# Prüfung Auditplan (DQS-Prüfprotokoll, Ben 18.12.2026; im Creator berücksichtigt seit 20.12.2026) – dieselben
# Kriterien wie die Lampen in der Gesamtübersicht (app.js planPruefung)
RX_ABSTIMMUNG = re.compile(r"(?i)auditorenabstimmung|auditorenzeit|auditorenbesprechung|teambesprechung|"
                           r"interne\s+abstimmung|abstimmung\s+(im|des)\s+auditteam")
RX_ABSCHLUSS_VORB = re.compile(r"(?i)vorbereitung\s+(der|des|zur|zum)?\s*abschluss")
RX_PAUSE_REISE = re.compile(r"(?i)pause|mittag|reise|fahrt|transfer")


def pruefung(tage: list[dict], soll_min: int | None, von: str = "", bis: str = "") -> list[dict]:
    """[{text, ok, info}] für die 7 Kriterien; ok None = nicht prüfbar."""
    def n(z):
        return len([x for x in str(z.get("auditor") or "").split(",") if x.strip()])

    def zaehlt(z):
        return int(z.get("dauer") or 0) > 0 and z.get("anrechenbar") is not False and n(z) > 0

    tag = lambda t: f"{date.fromisoformat(t['datum']):%d.%m.%Y}"
    summe = sum(z["dauer"] * n(z) for t in tage for z in t["zeilen"] if zaehlt(z))
    out = [{"text": "Gesamtzeit = beauftragte Zeit", "ok": None if soll_min is None else abs(summe - soll_min) < 1,
            "info": f"Plan {_h(summe / 60)} h, beauftragt {_h((soll_min or 0) / 60)} h"}]
    zuviel = []
    for t in tage:
        m = {}
        for z in t["zeilen"]:
            if zaehlt(z):
                for k in [x.strip() for x in z["auditor"].split(",") if x.strip()]:
                    m[k] = m.get(k, 0) + z["dauer"]
        zuviel += [f"{k} am {tag(t)}: {_h(v / 60)} h" for k, v in m.items() if v > 600]
    out.append({"text": "höchstens 10 h Auditzeit je Auditor und Tag", "ok": not zuviel, "info": "; ".join(zuviel)})
    gem = sum(z["dauer"] * n(z) for t in tage for z in t["zeilen"] if zaehlt(z) and n(z) > 1)
    mehrere = len({x.strip() for t in tage for z in t["zeilen"] if zaehlt(z) for x in z["auditor"].split(",")}) > 1
    out.append({"text": "bei mehreren Auditoren höchstens 50 % gemeinsam", "ok": not mehrere or gem <= summe / 2 + 0.5,
                "info": f"gemeinsam {_h(gem / 60)} h von {_h(summe / 60)} h"})
    daten = sorted(t["datum"] for t in tage)
    out.append({"text": "erster bis letzter Audittag = Auditzeitraum im Stammdatenblatt",
                "ok": None if not von or not daten else (daten[0] == von and daten[-1] == (bis or von)),
                "info": f"Plan {daten[0] if daten else '–'} – {daten[-1] if daten else '–'}, Stammdaten {von or '–'} – {bis or von or '–'}"})
    abst = []
    for t in tage:
        ges = sum(z["dauer"] * n(z) for z in t["zeilen"] if zaehlt(z))
        ab = sum(z["dauer"] * max(n(z), 1) for z in t["zeilen"] if RX_ABSTIMMUNG.search(z["prozess"]))
        if ab and ab > ges * 0.1 + 0.5:
            abst.append(f"{tag(t)}: {_h(ab / 60)} h von {_h(ges / 60)} h")
    out.append({"text": "Auditorenabstimmung höchstens 10 % des Tages", "ok": not abst, "info": "; ".join(abst)})
    vorb = sum(z["dauer"] * max(n(z), 1) for t in tage for z in t["zeilen"] if RX_ABSCHLUSS_VORB.search(z["prozess"]))
    out.append({"text": "Vorbereitung der Abschlussbesprechung höchstens 10 % der Auditzeit",
                "ok": vorb <= summe * 0.1 + 0.5, "info": ""})
    anr = [f"{tag(t)}: {z['prozess']}" for t in tage for z in t["zeilen"] if RX_PAUSE_REISE.search(z["prozess"]) and zaehlt(z)]
    out.append({"text": "Mittagspause und Reisen nicht anrechenbar", "ok": not anr, "info": "; ".join(anr)})
    return out


def _zehn_stunden(tl: list[dict], hinweise: list) -> None:
    """Kriterium 2: höchstens 10 h Auditzeit je Auditor und Tag – längere Zeitfenster werden gekürzt (mit Hinweis)."""
    for t in tl:
        b, e = _min(t.get("beginn"), 9 * 60), _min(t.get("ende"), 17 * 60 + 30)
        pause = 30 if e - b > 6 * 60 else 0
        if e - b - pause > 600:
            e = b + 600 + pause
            t["ende"] = f"{e // 60:02d}:{e % 60:02d}"
            hinweise.append(f"{date.fromisoformat(t['datum']):%d.%m.%Y}: Zeitfenster auf 10 h Auditzeit begrenzt "
                            f"(Ende {t['ende']}) – Prüfung Auditplan: höchstens 10 h je Auditor und Tag.")


def erstellen(audit_id: str, tage: list[dict], orte: list[dict], soll_s1: float | None = None,
              fahrzeit: int = FAHRZEIT, ersetzen: bool = False, stufe1_themen: list | None = None) -> dict:
    """tage: [{datum, beginn, ende, stufe: "stufe1"|"audit"}]; orte: [{name, stunden, haupt}] in Planreihenfolge
    (Stufe 2 bzw. Audit). Stufe 1 findet komplett am Hauptstandort statt (soll_s1 Stunden)."""
    a = audits.get_audit(audit_id)
    sd = a["stammdaten"]
    tage = [dict(t) for t in (tage or []) if wordsync.parse_date(str(t.get("datum") or ""))]
    for t in tage:
        t["datum"] = wordsync.parse_date(str(t["datum"])).isoformat()
        t["stufe"] = "stufe1" if t.get("stufe") == "stufe1" else "audit"
    if not tage:
        raise audits.Fehler("Bitte zuerst die Audittage auswählen.")
    orte = [{"name": str(o.get("name") or "").strip() or "Standort", "haupt": bool(o.get("haupt")),
             "adresse": str(o.get("adresse") or "").strip(),
             "minuten": int(round(float(o.get("stunden") or 0) * 60))} for o in (orte or [])]
    if any(o["haupt"] for o in orte):   # Ben: das Audit beginnt immer am Hauptstandort
        orte.sort(key=lambda o: not o["haupt"])
    elif orte:
        orte[0]["haupt"] = True
    for o in orte:   # Ben (20.12.2026): in der Spalte „Standort“ steht die Anschrift, umbrochen auf 20 Zeichen
        if o["adresse"]:
            continue
        s = standorte.sitz(sd) if o["haupt"] else standorte.standort_zu(sd, o["name"])
        o["adresse"] = standorte.adresse_umbrochen(s) if s else o["name"]
    noetig, _ = planung.stufe1_noetig(sd)
    stufen = {}
    for t in tage:
        stufen.setdefault(t["stufe"] if noetig else "audit", []).append(t)
    vorhanden = [t for t in planung.tage(audit_id) if t.get("zeilen")]
    betroffen = [t for t in vorhanden if (bool(t.get("stufe1")) and noetig and "stufe1" in stufen)
                 or (not (t.get("stufe1") and noetig) and "audit" in stufen)]
    if betroffen and not ersetzen:
        return {"rueckfrage": f"Es sind schon {len(betroffen)} Audittag(e) geplant. Durch den Plan aus dem Auditplan Creator "
                              "ersetzen? (Die bisherige Planung wird aufbewahrt.)"}
    dqs = audits.stelle_von(audit_id) == "DQS"
    dqs_orte = None
    if dqs:
        from . import dqs_zeitplan
        dqs_orte = dqs_zeitplan.standorte(audit_id, sd)
    sessions, herkunft = planvorschlag.sessions_vorschlag(audit_id, sd)
    haupt = next((o for o in orte if o["haupt"]), {"name": str(sd.get("Organisation") or "Hauptstandort"), "haupt": True,
                                                   "adresse": standorte.adresse_umbrochen(standorte.sitz(sd))})
    ergebnis, hinweise = {}, []
    pruef = {}
    for st, tl in stufen.items():
        tl = sorted(tl, key=lambda t: t["datum"])
        vorab = []
        _zehn_stunden(tl, vorab)
        if st == "stufe1":
            min_s1 = int(round(float(soll_s1) * 60)) if soll_s1 not in (None, "") else 8 * 60 * len(tl)
            # Ben (20.12.2026): Stufe 1 = Pflichtpunkte nach ISO/IEC 17021-1 9.3.1.2.2 + gewählte Ergänzungen
            from . import stufe1
            s1_sessions = stufe1.sessions(stufe1_themen or [])
            r = bauen_tage(tl, [{**haupt, "minuten": min_s1}], sd, s1_sessions, fahrzeit, dqs, dqs_orte)
        else:
            if not orte or sum(o["minuten"] for o in orte) <= 0:
                raise audits.Fehler("Keine Auditzeit je Standort – bitte im Auditplan Creator die Stunden eintragen.")
            r = _mit_dokpruefung(tl, orte, sd, sessions, fahrzeit, dqs, dqs_orte, haupt)
        # Hinweis, wenn ein Auditor in dieser Stufe keine Zeit hat (z. B. an keinem Tag als verfügbar markiert)
        team_namen = planung.team(sd)
        minuten = {planung.kuerzel(n): 0 for n in team_namen}
        for t in r["tage"]:
            for z in t["zeilen"]:
                for k in [x.strip() for x in str(z.get("auditor") or "").split(",") if x.strip()]:
                    if k in minuten:
                        minuten[k] += int(z.get("dauer") or 0)
        for n in team_namen:
            # Ben (20.12.2026): bewusst nicht angehakt = nicht dabei, dann kein Hinweis
            abgewaehlt = all(t.get("auditoren") is not None and planung.kuerzel(n) not in t["auditoren"] for t in tl)
            if not minuten[planung.kuerzel(n)] and not abgewaehlt:
                r["hinweise"].append(f"{n} hat in {'Stufe 1' if st == 'stufe1' else 'diesem Audit'} keine Auditzeit, "
                                     "obwohl als verfügbar markiert.")
        # Prüfung Auditplan wie in der Gesamtübersicht – was rot wäre, steht als Hinweis da
        soll = min_s1 if st == "stufe1" else sum(o["minuten"] for o in orte)
        von, bis = planung.zeitraum(sd, st == "stufe1" and noetig)
        pruef[st] = pruefung(r["tage"], soll, von, bis)
        r["hinweise"] = vorab + r["hinweise"] + [f"Prüfung Auditplan nicht erfüllt: {k['text']}" + (f" ({k['info']})" if k["info"] else "")
                                                 for k in pruef[st] if k["ok"] is False]
        ergebnis[st] = r
        hinweise += [(("Stufe 1: " if st == "stufe1" else "Stufe 2: ") if len(stufen) > 1 else "") + h for h in r["hinweise"]]
    if betroffen:
        eigennotizen._neu(audit_id, "plansicherung", {"zeit": db.now(), "grund": "Auditplan Creator",
                                                       "tage": [{k: v for k, v in t.items() if k != "_id"} for t in betroffen]})
        with db.tx() as con:
            for t in betroffen:
                con.execute("DELETE FROM items WHERE id=? AND audit_id=? AND kind='audittag'", (t["_id"], audit_id))
    n_tage = n_zeilen = 0
    for st, r in ergebnis.items():
        for t in r["tage"]:
            planung.prozessnummern_abtrennen(t["zeilen"])   # Ben: Prozessnummern nicht im Auditplan
            eigennotizen._neu(audit_id, "audittag", {**t, "stufe1": st == "stufe1", "aus_vorschlag": True})
            n_tage += 1
            n_zeilen += len(t["zeilen"])
    with db.tx() as con:
        db.log(con, audit_id, "Auditplan Creator", f"{n_tage} Audittag(e), {len(orte)} Standort(e), Themen aus: {herkunft}"
               + (f", {len(betroffen)} bisherige(r) Tag(e) ersetzt" if betroffen else ""))
    audits.write_snapshot(audit_id)
    hinweise = [planung.ohne_prozessnummern_text(h) for h in hinweise]
    return {"tage": n_tage, "zeilen": n_zeilen, "ersetzt": len(betroffen), "herkunft": herkunft, "hinweise": hinweise,
            "je_standort": (ergebnis.get("audit") or {}).get("je_standort") or [], "pruefung": pruef}
