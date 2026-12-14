"""Fortschritt laufender Hintergrundaufgaben.

Der Server setzt für den Thread einer Hintergrundaufgabe das Aufgaben-Dict; lange Abläufe
(z. B. Transkript-Auswertung in Abschnitten) melden hier ihren Stand. Ohne Aufgabe passiert nichts.
"""
from __future__ import annotations

import threading

_lokal = threading.local()


def setzen(job: dict | None) -> None:
    _lokal.job = job
    _lokal.praefix = ""


def praefix(text: str) -> None:
    """Vorsatz für folgende Meldungen, z. B. „Transkript 2 von 3: “."""
    _lokal.praefix = text


def melden(text: str, teil: int | None = None, gesamt: int | None = None) -> None:
    job = getattr(_lokal, "job", None)
    if job is None:
        return
    job["fortschritt"] = (getattr(_lokal, "praefix", "") + str(text))[:200]
    if teil is not None and gesamt:
        job["anteil"] = round(max(0.0, min(1.0, teil / gesamt)), 3)
