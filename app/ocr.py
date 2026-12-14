"""Texterkennung für PDFs ohne lesbare Textebene.

Manche PDFs enthalten den Text nur als Bild (Scan) oder als Kurven (z. B. nach einer elektronischen Signatur,
die das Dokument „plattdrückt“). Dann liefert pdfplumber keinen Text. Hier wird der Text erkannt – alles lokal:

1. macOS-Texterkennung (Vision, wie „Live Text“), über ein kleines Swift-Programm, das beim ersten Bedarf
   übersetzt und im Datenordner abgelegt wird (braucht die Command Line Tools, die Homebrew ohnehin installiert).
2. Tesseract, falls installiert.
3. Lokale Bild-KI (Ollama) – liefert nur den Text, keine Positionen.

Ergebnis je Seite: {"breite", "hoehe", "woerter": [{text, x0, x1, top, bottom}]} in PDF-Punkten, top von oben
(wie pdfplumber). Bei der KI fehlen die Wörter; dann steht der Text in "text".
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import config, fortschritt

SWIFT = r'''
import Foundation
import PDFKit
import Vision

let args = CommandLine.arguments
guard args.count > 1, let doc = PDFDocument(url: URL(fileURLWithPath: args[1])) else {
    FileHandle.standardError.write("PDF nicht lesbar\n".data(using: .utf8)!)
    exit(2)
}
var seiten: [[String: Any]] = []
for i in 0..<doc.pageCount {
    guard let page = doc.page(at: i) else { continue }
    let box = page.bounds(for: .mediaBox)
    let scale: CGFloat = 3.0
    let w = Int(box.width * scale), h = Int(box.height * scale)
    var woerter: [[String: Any]] = []
    if let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                           space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) {
        ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
        ctx.scaleBy(x: scale, y: scale)
        page.draw(with: .mediaBox, to: ctx)
        if let bild = ctx.makeImage() {
            let req = VNRecognizeTextRequest()
            req.recognitionLevel = .accurate
            req.usesLanguageCorrection = true
            req.recognitionLanguages = ["de-DE", "en-US"]
            try? VNImageRequestHandler(cgImage: bild, options: [:]).perform([req])
            for obs in req.results ?? [] {
                guard let kand = obs.topCandidates(1).first else { continue }
                let s = kand.string
                var start = s.startIndex
                for teil in s.split(separator: " ", omittingEmptySubsequences: true) {
                    guard let r = s.range(of: String(teil), range: start..<s.endIndex) else { continue }
                    start = r.upperBound
                    var bb = obs.boundingBox
                    if let rb = try? kand.boundingBox(for: r) { bb = rb.boundingBox }
                    woerter.append(["text": String(teil),
                                    "x0": Double(bb.minX * box.width), "x1": Double(bb.maxX * box.width),
                                    "top": Double((1 - bb.maxY) * box.height), "bottom": Double((1 - bb.minY) * box.height)])
                }
            }
        }
    }
    seiten.append(["breite": Double(box.width), "hoehe": Double(box.height), "woerter": woerter])
}
let daten = try! JSONSerialization.data(withJSONObject: ["seiten": seiten])
FileHandle.standardOutput.write(daten)
'''


class OcrFehler(Exception):
    pass


def textarm(roh: bytes) -> bool:
    """True, wenn das PDF (fast) keinen lesbaren Text hat – im Schnitt weniger als 80 Zeichen je Seite."""
    import pdfplumber
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        n = sum(len(re.sub(r"\s", "", p.extract_text() or "")) for p in pdf.pages)
        return n < 80 * max(1, len(pdf.pages))


def _swift_programm() -> Path | None:
    if not Path("/usr/bin/xcrun").exists():
        return None
    try:
        if subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=10).returncode != 0:
            return None   # ohne Command Line Tools würde xcrun einen Installationsdialog öffnen
    except Exception:
        return None
    ordner = config.data_dir() / "werkzeuge"
    ordner.mkdir(parents=True, exist_ok=True)
    kenn = hashlib.sha256(SWIFT.encode()).hexdigest()[:12]
    prog = ordner / f"pdf_ocr_{kenn}"
    if prog.is_file():
        return prog
    quelle = ordner / f"pdf_ocr_{kenn}.swift"
    quelle.write_text(SWIFT, encoding="utf-8")
    fortschritt.detail("Texterkennung wird eingerichtet (einmalig) …")
    r = subprocess.run(["/usr/bin/xcrun", "swiftc", "-O", str(quelle), "-o", str(prog)], capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not prog.is_file():
        print(f"Texterkennung (Swift) nicht übersetzbar: {r.stderr[-800:]}", file=sys.stderr)
        return None
    return prog


def _mit_vision(roh: bytes) -> list[dict] | None:
    """macOS-Texterkennung direkt aus Python (pyobjc), ohne Command Line Tools."""
    import sys
    if sys.platform != "darwin":
        return None
    try:
        import Quartz
        import Vision
        from Foundation import NSData
    except ImportError:
        return None
    doc = Quartz.PDFDocument.alloc().initWithData_(NSData.dataWithBytes_length_(roh, len(roh)))
    if doc is None:
        return None
    seiten = []
    for i in range(doc.pageCount()):
        fortschritt.detail(f"Texterkennung Seite {i + 1} …")
        page = doc.pageAtIndex_(i)
        box = page.boundsForBox_(Quartz.kPDFDisplayBoxMediaBox)
        b, h, f = float(box.size.width), float(box.size.height), 3.0
        ctx = Quartz.CGBitmapContextCreate(None, int(b * f), int(h * f), 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(),
                                           Quartz.kCGImageAlphaPremultipliedLast)
        Quartz.CGContextSetRGBFillColor(ctx, 1, 1, 1, 1)
        Quartz.CGContextFillRect(ctx, Quartz.CGRectMake(0, 0, b * f, h * f))
        Quartz.CGContextScaleCTM(ctx, f, f)
        page.drawWithBox_toContext_(Quartz.kPDFDisplayBoxMediaBox, ctx)
        bild = Quartz.CGBitmapContextCreateImage(ctx)
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        req.setUsesLanguageCorrection_(True)
        req.setRecognitionLanguages_(["de-DE", "en-US"])
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(bild, {})
        handler.performRequests_error_([req], None)
        woerter = []
        for obs in req.results() or []:
            kand = obs.topCandidates_(1)
            if not kand:
                continue
            kand = kand[0]
            text = str(kand.string())
            for m in re.finditer(r"\S+", text):
                bb = obs.boundingBox()
                try:
                    rb, _fehler = kand.boundingBoxForRange_error_((m.start(), m.end() - m.start()), None)
                    if rb is not None:
                        bb = rb.boundingBox()
                except Exception:
                    pass
                x, y, bw, bh = bb.origin.x, bb.origin.y, bb.size.width, bb.size.height
                woerter.append({"text": m.group(0), "x0": x * b, "x1": (x + bw) * b,
                                "top": (1 - y - bh) * h, "bottom": (1 - y) * h})
        seiten.append({"breite": b, "hoehe": h, "woerter": woerter})
    return seiten


def _mit_swift(roh: bytes) -> list[dict] | None:
    prog = _swift_programm()
    if not prog:
        return None
    with tempfile.TemporaryDirectory(prefix="auditmanager-ocr-") as tmp:
        p = Path(tmp) / "dok.pdf"
        p.write_bytes(roh)
        r = subprocess.run([str(prog), str(p)], capture_output=True, timeout=600)
    if r.returncode != 0:
        print(f"Texterkennung (macOS) fehlgeschlagen: {r.stderr.decode(errors='replace')[-500:]}", file=sys.stderr)
        return None
    return json.loads(r.stdout or b"{}").get("seiten")


def _bilder(roh: bytes, dpi: int):
    import pdfplumber
    with pdfplumber.open(io.BytesIO(roh)) as pdf:
        for p in pdf.pages:
            im = p.to_image(resolution=dpi).original
            yield float(p.width), float(p.height), im


def _mit_tesseract(roh: bytes) -> list[dict] | None:
    prog = shutil.which("tesseract") or next((x for x in ("/opt/homebrew/bin/tesseract", "/usr/local/bin/tesseract") if Path(x).exists()), None)
    if not prog:
        return None
    sprachen = subprocess.run([prog, "--list-langs"], capture_output=True, text=True, timeout=30).stdout.split()
    lang = "+".join(x for x in ("deu", "eng") if x in sprachen) or "eng"
    seiten, dpi = [], 300
    with tempfile.TemporaryDirectory(prefix="auditmanager-ocr-") as tmp:
        for n, (b, h, im) in enumerate(_bilder(roh, dpi)):
            fortschritt.detail(f"Texterkennung Seite {n + 1} …")
            bild = Path(tmp) / f"s{n}.png"
            im.save(bild)
            r = subprocess.run([prog, str(bild), "stdout", "-l", lang, "--psm", "3", "tsv"], capture_output=True, text=True, timeout=300)
            woerter, f = [], 72.0 / dpi
            for zeile in r.stdout.splitlines()[1:]:
                t = zeile.split("\t")
                if len(t) < 12 or not t[11].strip() or float(t[10] or -1) < 0:
                    continue
                x, y, w, hh = (int(t[6]), int(t[7]), int(t[8]), int(t[9]))
                if re.fullmatch(r"[|¦_—–-]+", t[11].strip()):   # Tabellenlinien, als Zeichen gelesen
                    continue
                woerter.append({"text": t[11].strip(), "x0": x * f, "x1": (x + w) * f, "top": y * f, "bottom": (y + hh) * f})
            seiten.append({"breite": b, "hoehe": h, "woerter": woerter})
    return seiten


def _mit_ki(roh: bytes) -> list[dict] | None:
    from . import ki
    if ki.wahl("vorjahr_auswerten") == "aus":
        return None
    seiten = []
    for n, (b, h, im) in enumerate(_bilder(roh, 150)):
        fortschritt.detail(f"KI liest Seite {n + 1} …")
        puffer = io.BytesIO()
        im.convert("RGB").save(puffer, "JPEG", quality=88)
        r = ki.frage("Du liest Dokumentseiten ab. Antworte nur mit JSON.",
                     "Schreibe den gesamten Text dieser Seite vollständig und wörtlich ab, Zeile für Zeile, "
                     "Tabellenzellen einer Zeile mit Leerzeichen getrennt. Angekreuzte Kästchen als [X], leere als [ ].",
                     "vorjahr_auswerten", {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
                     [(puffer.getvalue(), "image/jpeg")])
        seiten.append({"breite": b, "hoehe": h, "woerter": [], "text": str(r.get("text") or "")})
    return seiten


def erkennen(roh: bytes, positionen: bool = False) -> list[dict]:
    """Text erkennen. positionen=True: nur Wege mit Wortpositionen (zum Beschreiben des PDFs)."""
    fehler = []
    wege = [_mit_vision, _mit_swift, _mit_tesseract] + ([] if positionen else [_mit_ki])
    for weg in wege:
        try:
            s = weg(roh)
        except Exception as e:
            import sys
            print(f"Texterkennung {weg.__name__}: {e}", file=sys.stderr)
            fehler.append(f"{weg.__name__}: {e}")
            continue
        if s and any(x.get("woerter") or x.get("text") for x in s):
            return s
    raise OcrFehler("Das PDF enthält keinen lesbaren Text, und die Texterkennung war nicht möglich"
                    + (f" ({'; '.join(fehler)[:300]})" if fehler else "")
                    + ". Bitte das Installationsskript erneut ausführen (installiert die macOS-Texterkennung).")


def zeilen(woerter: list[dict]) -> list[list[dict]]:
    """Wörter zu Zeilen (gleiche Höhe), links nach rechts."""
    out: list[list[dict]] = []
    for w in sorted(woerter, key=lambda w: ((w["top"] + w["bottom"]) / 2, w["x0"])):
        mitte = (w["top"] + w["bottom"]) / 2
        if out:
            z = out[-1]
            zm = sum((x["top"] + x["bottom"]) / 2 for x in z) / len(z)
            if abs(mitte - zm) <= max(2.5, 0.45 * (w["bottom"] - w["top"])):
                z.append(w)
                continue
        out.append([w])
    return [sorted(z, key=lambda w: w["x0"]) for z in out]


def text(seiten: list[dict]) -> str:
    teile = []
    for s in seiten:
        if s.get("woerter"):
            teile.append("\n".join(" ".join(w["text"] for w in z) for z in zeilen(s["woerter"])))
        else:
            teile.append(str(s.get("text") or ""))
    return "\n".join(teile)


_FALTEN = str.maketrans("äöüÄÖÜ", "aouAOU")


def _falten(s: str) -> str:
    return s.translate(_FALTEN)


class Seite:
    """pdfplumber-Seite, deren Wörter aus der Texterkennung kommen (Linien und Kästchen bleiben vom PDF)."""

    def __init__(self, page, woerter: list[dict]):
        self._p = page
        self._w = [dict(w) for w in woerter]
        self.width, self.height = page.width, page.height

    def __getattr__(self, name):
        return getattr(self._p, name)

    def extract_words(self, *a, **k):
        return [dict(w) for w in self._w]

    def search(self, muster, regex=True, case=True, **k):
        # Texterkennung verliert gern Umlaut-Punkte („Uber“) – Umlaute beim Vergleich wie Grundbuchstaben behandeln
        rx = re.compile(_falten(muster if regex else re.escape(muster)), 0 if case else re.I)
        treffer = []
        for z in zeilen(self._w):
            s, pos = "", []
            for w in z:
                if s:
                    s += " "
                pos.append((len(s), len(s) + len(w["text"]), w))
                s += w["text"]
            for m in rx.finditer(_falten(s)):
                ws = [w for a, e, w in pos if e > m.start() and a < m.end()]
                if ws:
                    treffer.append({"text": m.group(0), "x0": min(w["x0"] for w in ws), "x1": max(w["x1"] for w in ws),
                                    "top": min(w["top"] for w in ws), "bottom": max(w["bottom"] for w in ws)})
        return sorted(treffer, key=lambda t: (t["top"], t["x0"]))


class Dokument:
    def __init__(self, pdf, seiten: list[dict]):
        self._pdf = pdf
        # Seiten mit eigener Textebene bleiben unverändert; nur textlose Seiten bekommen die erkannten Wörter
        self.pages = [p if len(re.sub(r"\s", "", p.extract_text() or "")) >= 80
                      else Seite(p, (seiten[i] if i < len(seiten) else {}).get("woerter") or []) for i, p in enumerate(pdf.pages)]
