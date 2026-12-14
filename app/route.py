"""Autoroute für „Reise eingeben“ (Auditabrechnung): echte Entfernung und Fahrzeit aus einem Routendienst statt einer
KI-Schätzung (Ben, 14.12.2026: die lokale KI hatte Leopoldshöhe → Hamburg mit 450 km geschätzt).

Dienste (Auswahl einmalig durch Ben, config „routendienst“):
- "apple": Apple Karten über MapKit (kleines Swift-Programm im Datenordner/werkzeuge, nur macOS mit Command Line Tools).
  Start und Ziel gehen an Apple. Findet auch Orte wie „Novotel Hamburg Hbf“.
- "osm": OpenStreetMap – Adresssuche über Nominatim, Route über den öffentlichen OSRM-Server. Start und Ziel gehen an
  diese Dienste.
- "ki": keine Routensuche, nur die Schätzung der gewählten KI (ungenau).
Die KI liefert in jedem Fall nur noch Verkehrslage und Aufschlag.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import config

DIENSTE = {"apple": "Apple Karten", "osm": "OpenStreetMap", "ki": "nur KI-Schätzung"}
AGENT = "Auditmanager/1.0 (lokale Desktop-App)"


class RoutenFehler(Exception):
    pass


def dienst() -> str:
    v = str(config.load().get("routendienst") or "").strip()
    return v if v in DIENSTE else ""


def apple_moeglich() -> bool:
    return sys.platform == "darwin" and Path("/usr/bin/xcrun").exists()


# ------------------------------------------------------------------ OpenStreetMap

def _json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Language": "de"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _suchen_osm(q: str) -> tuple[float, float, str]:
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({"q": q, "format": "jsonv2", "limit": 1})
    d = _json(url)
    if not d:
        raise RoutenFehler(f"„{q}“ wurde in OpenStreetMap nicht gefunden – bitte genauer angeben (Straße, PLZ, Ort).")
    return float(d[0]["lat"]), float(d[0]["lon"]), str(d[0].get("display_name") or q)


def osm(start: str, ziel: str) -> dict:
    a = _suchen_osm(start)
    time.sleep(1.1)   # Nutzungsregeln von Nominatim: höchstens eine Anfrage je Sekunde
    b = _suchen_osm(ziel)
    url = (f"https://router.project-osrm.org/route/v1/driving/{a[1]:.6f},{a[0]:.6f};{b[1]:.6f},{b[0]:.6f}"
           "?overview=false&alternatives=false")
    d = _json(url)
    if d.get("code") != "Ok" or not d.get("routes"):
        raise RoutenFehler("OpenStreetMap hat keine Autoroute gefunden.")
    r = d["routes"][0]
    return {"km": round(r["distance"] / 1000, 1), "fahrzeit_min": round(r["duration"] / 60),
            "start_gefunden": a[2], "ziel_gefunden": b[2], "dienst": "osm"}


# ------------------------------------------------------------------ Apple Karten (MapKit)

SWIFT = r'''
import Foundation
import MapKit

func ausgabe(_ d: [String: Any], _ code: Int32) -> Never {
    let data = try! JSONSerialization.data(withJSONObject: d, options: [])
    FileHandle.standardOutput.write(data)
    exit(code)
}
let args = CommandLine.arguments
if args.count < 3 { ausgabe(["fehler": "Start und Ziel fehlen"], 1) }

func suchen(_ q: String, _ fertig: @escaping (MKMapItem?) -> Void) {
    let req = MKLocalSearch.Request()
    req.naturalLanguageQuery = q
    MKLocalSearch(request: req).start { resp, _ in fertig(resp?.mapItems.first) }
}
func beschreibung(_ m: MKMapItem) -> String {
    let p = m.placemark
    var strasse: String? = p.thoroughfare
    if let s = strasse, let nr = p.subThoroughfare { strasse = s + " " + nr }
    let teile: [String?] = [m.name, strasse, p.postalCode, p.locality]
    return teile.compactMap { x in x }.joined(separator: ", ")
}
suchen(args[1]) { a in
    guard let a = a else { ausgabe(["fehler": "Start nicht gefunden: " + args[1]], 2) }
    suchen(args[2]) { b in
        guard let b = b else { ausgabe(["fehler": "Ziel nicht gefunden: " + args[2]], 2) }
        let req = MKDirections.Request()
        req.source = a
        req.destination = b
        req.transportType = .automobile
        MKDirections(request: req).calculate { resp, err in
            guard let r = resp?.routes.first else {
                ausgabe(["fehler": "Keine Autoroute gefunden" + (err.map { ": " + $0.localizedDescription } ?? "")], 3)
            }
            ausgabe(["km": r.distance / 1000.0, "fahrzeit_min": r.expectedTravelTime / 60.0,
                     "start_gefunden": beschreibung(a), "ziel_gefunden": beschreibung(b)], 0)
        }
    }
}
RunLoop.main.run(until: Date(timeIntervalSinceNow: 45))
ausgabe(["fehler": "Apple Karten hat nicht rechtzeitig geantwortet"], 4)
'''


def _apple_programm() -> Path:
    if not apple_moeglich():
        raise RoutenFehler("Apple Karten ist nur auf dem Mac verfügbar.")
    try:
        if subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=10).returncode != 0:
            raise RoutenFehler("Für Apple Karten fehlen die Command Line Tools (Terminal: xcode-select --install).")
    except subprocess.TimeoutExpired:
        raise RoutenFehler("Die Command Line Tools antworten nicht.")
    ordner = config.data_dir() / "werkzeuge"
    ordner.mkdir(parents=True, exist_ok=True)
    kenn = hashlib.sha256(SWIFT.encode()).hexdigest()[:12]
    prog = ordner / f"route_{kenn}"
    if prog.is_file():
        return prog
    quelle = ordner / f"route_{kenn}.swift"
    quelle.write_text(SWIFT, encoding="utf-8")
    r = subprocess.run(["/usr/bin/xcrun", "swiftc", "-O", str(quelle), "-o", str(prog)], capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not prog.is_file():
        print(f"Routenprogramm (Swift) nicht übersetzbar: {r.stderr[-800:]}", file=sys.stderr)
        raise RoutenFehler("Apple Karten konnte nicht eingerichtet werden.")
    return prog


def apple(start: str, ziel: str) -> dict:
    prog = _apple_programm()
    try:
        r = subprocess.run([str(prog), start, ziel], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        raise RoutenFehler("Apple Karten hat nicht rechtzeitig geantwortet.")
    try:
        d = json.loads(r.stdout or "{}")
    except ValueError:
        d = {}
    if d.get("fehler") or "km" not in d:
        raise RoutenFehler(str(d.get("fehler") or "Apple Karten hat keine Route geliefert."))
    return {"km": round(float(d["km"]), 1), "fahrzeit_min": round(float(d["fahrzeit_min"])),
            "start_gefunden": d.get("start_gefunden") or "", "ziel_gefunden": d.get("ziel_gefunden") or "", "dienst": "apple"}


def berechnen(start: str, ziel: str, wahl: str) -> dict:
    """Route mit dem gewählten Dienst; Apple fällt bei Fehlern nicht still auf einen anderen Dienst zurück."""
    if wahl == "apple":
        return apple(start, ziel)
    if wahl == "osm":
        try:
            return osm(start, ziel)
        except RoutenFehler:
            raise
        except Exception as e:
            raise RoutenFehler(f"OpenStreetMap ist nicht erreichbar ({e}).")
    raise RoutenFehler("Kein Routendienst gewählt.")
