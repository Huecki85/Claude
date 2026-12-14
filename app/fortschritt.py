"""Fortschritt laufender Hintergrundaufgaben.

Der Server setzt für den Thread einer Hintergrundaufgabe das Aufgaben-Dict; lange Abläufe
(z. B. Transkript-Auswertung in Abschnitten) melden hier ihren Stand. Ohne Aufgabe passiert nichts.
"""
from __future__ import annotations

import threading
import time

_lokal = threading.local()
starter = None   # vom Server gesetzt: registriert eine Aufgabe für die Anzeige „läuft im Hintergrund“


def als_job(titel: str, audit_id: str, ziel: str, schluessel: str, fn):
    """fn im aktuellen Thread ausführen und dabei als Hintergrundaufgabe anzeigen (mit Fortschritt)."""
    job = starter(titel, audit_id, ziel, schluessel) if starter else None
    alt = getattr(_lokal, "job", None)
    setzen(job)
    try:
        r = fn()
        if job is not None:
            job.update(status="fertig", ergebnis=None)
        return r
    except Exception as e:
        if job is not None:
            job.update(status="fehler", fehler=str(e), code=500)
        raise
    finally:
        if job is not None:
            job["ende"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        setzen(alt)


def setzen(job: dict | None) -> None:
    _lokal.job = job
    _lokal.praefix = ""
    _lokal.text = ""


def praefix(text: str) -> None:
    """Vorsatz für folgende Meldungen, z. B. „Transkript 2 von 3: “."""
    _lokal.praefix = text


def melden(text: str, teil: int | None = None, gesamt: int | None = None) -> None:
    job = getattr(_lokal, "job", None)
    if job is None:
        return
    _lokal.text = str(text)
    job["fortschritt"] = (getattr(_lokal, "praefix", "") + str(text))[:200]
    if teil is not None and gesamt:
        job["anteil"] = round(max(0.0, min(1.0, teil / gesamt)), 3)
        t0 = job.get("t0")
        if t0 and 0.02 <= job["anteil"] < 1:   # Restzeit aus bisheriger Dauer hochgerechnet
            job["rest_s"] = int((time.time() - t0) / job["anteil"] * (1 - job["anteil"]))
        elif job["anteil"] >= 1:
            job["rest_s"] = 0


def detail(text: str) -> None:
    """Zusatz zum letzten Stand, z. B. „KI schreibt … 1.234 Zeichen“ (ersetzt den vorigen Zusatz)."""
    job = getattr(_lokal, "job", None)
    if job is None:
        return
    basis = getattr(_lokal, "text", "").rstrip(" …")
    job["fortschritt"] = (getattr(_lokal, "praefix", "") + (basis + " – " if basis else "") + str(text))[:200]
