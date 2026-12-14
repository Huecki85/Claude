"""Anbindung Adobe Acrobat Sign (REST API v6) für den Reiter „Digitale Unterschriften“.

Ben, 14.12.2026: Für jedes ausgewählte Dokument möglichst alles in der App erledigen, Adobe läuft im Hintergrund.

- Zugang: Integrationsschlüssel aus Acrobat Sign (Konto → Acrobat Sign API → API-Informationen → Integrationsschlüssel,
  Berechtigungen agreement_read, agreement_write, agreement_send, user_read). Der Schlüssel liegt nur im Datenordner
  (Datei adobe_sign_key, nur für den Benutzer lesbar) und wird nie an die Oberfläche zurückgegeben.
- Daten gehen nur an Adobe, wenn Ben im Reiter ausdrücklich „Zur Unterschrift senden“ bestätigt; abgefragt werden
  danach nur Status, Unterschrift und Prüfprotokoll dieser Vereinbarungen.
- Nur Standardbibliothek (urllib); Zertifikate aus certifi, falls installiert (python.org-Python auf dem Mac).
"""
from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from . import audits, config

START_URL = "https://api.adobesign.com/api/rest/v6/baseUris"
ZEITLIMIT = 60
# Status einer Vereinbarung -> (Text, abgeschlossen?)
STATUS = {
    "OUT_FOR_SIGNATURE": ("wartet auf Unterschrift", False),
    "OUT_FOR_APPROVAL": ("wartet auf Genehmigung", False),
    "OUT_FOR_ACCEPTANCE": ("wartet auf Annahme", False),
    "OUT_FOR_FORM_FILLING": ("wartet auf Ausfüllen", False),
    "OUT_FOR_DELIVERY": ("wird zugestellt", False),
    "IN_PROCESS": ("wird verarbeitet", False),
    "AUTHORING": ("in Vorbereitung", False),
    "DRAFT": ("Entwurf", False),
    "WAITING_FOR_VERIFICATION": ("wartet auf Bestätigung", False),
    "WAITING_FOR_AUTHORING": ("in Vorbereitung", False),
    "WAITING_FOR_PREFILL": ("in Vorbereitung", False),
    "SIGNED": ("vollständig unterschrieben", True),
    "APPROVED": ("genehmigt", True),
    "ACCEPTED": ("angenommen", True),
    "DELIVERED": ("zugestellt", True),
    "FORM_FILLED": ("ausgefüllt", True),
    "CANCELLED": ("abgebrochen", True),
    "EXPIRED": ("abgelaufen", True),
    "ARCHIVED": ("archiviert", True),
}
FERTIG_UNTERSCHRIEBEN = {"SIGNED", "APPROVED", "ACCEPTED", "FORM_FILLED", "DELIVERED"}


class Fehler(audits.Fehler):
    pass


# ------------------------------------------------------------------ Schlüssel und Verbindung

def _schluessel_datei() -> Path:
    return config.data_dir() / "adobe_sign_key"


def _verbindung_datei() -> Path:
    return config.data_dir() / "adobe_sign.json"


def _schreiben_privat(p: Path, text: str) -> None:
    fd = os.open(str(p), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(str(p), 0o600)


def _schluessel() -> str:
    p = _schluessel_datei()
    return p.read_text(encoding="utf-8").strip() if p.is_file() else ""


def _verbindung() -> dict:
    try:
        return json.loads(_verbindung_datei().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def info() -> dict:
    v = _verbindung()
    return {"verbunden": bool(_schluessel() and v.get("api")), "konto": v.get("konto", ""), "name": v.get("name", ""),
            "web": v.get("web", "")}


def trennen() -> dict:
    for p in (_schluessel_datei(), _verbindung_datei()):
        if p.is_file():
            _schreiben_privat(p, "")
    return info()


def _ssl_kontext():
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _http(methode: str, url: str, schluessel: str, daten: bytes | None = None, typ: str = "", roh: bool = False):
    kopf = {"Authorization": f"Bearer {schluessel}", "Accept": "*/*" if roh else "application/json"}
    if typ:
        kopf["Content-Type"] = typ
    req = urllib.request.Request(url, data=daten, method=methode, headers=kopf)
    try:
        with urllib.request.urlopen(req, timeout=ZEITLIMIT, context=_ssl_kontext()) as r:
            inhalt = r.read()
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read().decode("utf-8", "replace"))
            code, text = d.get("code", ""), d.get("message", "")
        except Exception:
            code, text = "", ""
        if e.code == 401 or code in ("INVALID_ACCESS_TOKEN", "NO_AUTHORIZATION_HEADER"):
            raise Fehler("Adobe Sign lehnt den Integrationsschlüssel ab (ungültig oder widerrufen).", 401)
        if e.code == 403 or code in ("PERMISSION_DENIED", "INVALID_API_ACCESS_POINT"):
            raise Fehler("Adobe Sign verweigert den Zugriff – fehlt dem Schlüssel eine Berechtigung "
                         "(agreement_read/write/send, user_read) oder hat das Konto keinen API-Zugang?", 403)
        raise Fehler(f"Adobe Sign meldet einen Fehler ({e.code}{' ' + code if code else ''}): {text or e.reason}", 502)
    except urllib.error.URLError as e:
        raise Fehler(f"Adobe Sign ist nicht erreichbar: {e.reason}", 502)
    if roh:
        return inhalt
    return json.loads(inhalt.decode("utf-8")) if inhalt else {}


def verbinden(schluessel: str) -> dict:
    """Integrationsschlüssel prüfen (Basisadresse + eigenes Konto abfragen) und erst dann speichern."""
    schluessel = (schluessel or "").strip()
    if not schluessel:
        raise Fehler("Bitte den Integrationsschlüssel einfügen.")
    b = _http("GET", START_URL, schluessel)
    api = str(b.get("apiAccessPoint") or "").rstrip("/")
    if not api.startswith("https://"):
        raise Fehler("Adobe Sign hat keine gültige API-Adresse geliefert.", 502)
    ich = _http("GET", f"{api}/api/rest/v6/users/me", schluessel)
    name = " ".join(filter(None, [ich.get("firstName"), ich.get("lastName")]))
    _schreiben_privat(_schluessel_datei(), schluessel)
    _schreiben_privat(_verbindung_datei(), json.dumps({"api": api, "web": str(b.get("webAccessPoint") or ""),
                                                       "konto": ich.get("email", ""), "name": name}))
    return info()


# ------------------------------------------------------------------ Aufrufe

def _api(methode: str, pfad: str, body: dict | None = None, roh: bool = False):
    s, v = _schluessel(), _verbindung()
    if not s or not v.get("api"):
        raise Fehler("Adobe Sign ist nicht verbunden (Integrationsschlüssel im Reiter „Digitale Unterschriften“ eintragen).", 409)
    daten = json.dumps(body).encode("utf-8") if body is not None else None
    return _http(methode, f"{v['api']}/api/rest/v6{pfad}", s, daten, "application/json" if body is not None else "", roh)


def _hochladen(pdf: Path) -> str:
    s, v = _schluessel(), _verbindung()
    if not s or not v.get("api"):
        raise Fehler("Adobe Sign ist nicht verbunden.", 409)
    grenze = uuid.uuid4().hex
    name = pdf.name.replace('"', "'")
    teil = (f'--{grenze}\r\nContent-Disposition: form-data; name="File-Name"\r\n\r\n{name}\r\n'
            f'--{grenze}\r\nContent-Disposition: form-data; name="File"; filename="{name}"\r\n'
            f"Content-Type: application/pdf\r\n\r\n").encode("utf-8")
    daten = teil + pdf.read_bytes() + f"\r\n--{grenze}--\r\n".encode("utf-8")
    r = _http("POST", f"{v['api']}/api/rest/v6/transientDocuments", s, daten, f"multipart/form-data; boundary={grenze}")
    if not r.get("transientDocumentId"):
        raise Fehler("Adobe Sign hat das Dokument nicht angenommen.", 502)
    return r["transientDocumentId"]


class AdobeSign:
    """Signaturdienst nach der Schnittstelle unterschriften.SignaturDienst."""
    name = "Adobe Acrobat Sign"

    def versenden(self, audit_id: str, pdf: Path, empfaenger: list[dict], titel: str = "", nachricht: str = "",
                  nacheinander: bool = True) -> dict:
        signer = [e for e in empfaenger if str(e.get("email") or "").strip()]
        if not signer:
            raise Fehler("Keine Empfänger mit E-Mail-Adresse.")
        tid = _hochladen(pdf)
        sets = [{"memberInfos": [{"email": e["email"].strip()}], "order": (i + 1) if nacheinander else 1, "role": "SIGNER"}
                for i, e in enumerate(signer)]
        body = {"fileInfos": [{"transientDocumentId": tid}], "name": (titel or pdf.stem)[:255],
                "participantSetsInfo": sets, "signatureType": "ESIGN", "state": "IN_PROCESS"}
        if nachricht.strip():
            body["message"] = nachricht.strip()[:10000]
        r = _api("POST", "/agreements", body)
        if not r.get("id"):
            raise Fehler("Adobe Sign hat keine Vereinbarung angelegt.", 502)
        return {"id": r["id"]}

    def status(self, audit_id: str, vorgang: str) -> dict:
        a = _api("GET", f"/agreements/{urllib.parse.quote(vorgang)}")
        st = str(a.get("status") or "")
        try:
            m = _api("GET", f"/agreements/{urllib.parse.quote(vorgang)}/members")
        except Fehler:
            m = {}
        personen = []
        for ps in m.get("participantSets") or []:
            for mi in ps.get("memberInfos") or []:
                personen.append({"email": mi.get("email", ""), "name": mi.get("name", ""),
                                 "status": ps.get("status", ""), "order": ps.get("order")})
        text, fertig = STATUS.get(st, (st.replace("_", " ").lower() or "unbekannt", False))
        return {"status": st, "text": text, "abgeschlossen": fertig, "unterschrieben": st in FERTIG_UNTERSCHRIEBEN,
                "personen": personen}

    def erinnern(self, audit_id: str, vorgang: str) -> dict:
        m = _api("GET", f"/agreements/{urllib.parse.quote(vorgang)}/members")
        ids = []
        for ps in m.get("participantSets") or []:
            if str(ps.get("status") or "").startswith("WAITING_FOR_MY"):
                ids += [mi["id"] for mi in ps.get("memberInfos") or [] if mi.get("id")]
        if not ids:
            raise Fehler("Niemand wartet gerade auf eine Erinnerung (alle haben unterschrieben oder sind noch nicht an der Reihe).")
        _api("POST", f"/agreements/{urllib.parse.quote(vorgang)}/reminders",
             {"recipientParticipantIds": ids, "status": "ACTIVE"})
        return {"erinnert": len(ids)}

    def herunterladen(self, audit_id: str, vorgang: str, ziel: Path) -> Path:
        daten = _api("GET", f"/agreements/{urllib.parse.quote(vorgang)}/combinedDocument", roh=True)
        if not daten.startswith(b"%PDF"):
            raise Fehler("Adobe Sign hat keine PDF geliefert.", 502)
        ziel.write_bytes(daten)
        return ziel

    def protokoll(self, audit_id: str, vorgang: str, ziel: Path) -> Path:
        daten = _api("GET", f"/agreements/{urllib.parse.quote(vorgang)}/auditTrail", roh=True)
        if not daten.startswith(b"%PDF"):
            raise Fehler("Adobe Sign hat kein Prüfprotokoll geliefert.", 502)
        ziel.write_bytes(daten)
        return ziel

    def abbrechen(self, audit_id: str, vorgang: str, grund: str = "") -> dict:
        _api("PUT", f"/agreements/{urllib.parse.quote(vorgang)}/state",
             {"state": "CANCELLED", "agreementCancellationInfo": {"comment": grund or "Abgebrochen", "notifyOthers": True}})
        return {"ok": True}
