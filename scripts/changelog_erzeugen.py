#!/usr/bin/env python3
"""Change Log der App aus der Git-Historie erzeugen (Ben, 16.12.2026).

Schreibt app/changelog/changelog.json (neueste Änderung zuerst) und je Änderung den Code als
app/changelog/diffs/<hash>.diff.gz. Wird in der Entwicklungsumgebung nach jedem Commit ausgeführt; auf dem Mac gibt es
kein Git, dort liest die App nur die erzeugten Dateien. Commits „Change Log aktualisiert“ erscheinen nicht im Log.
"""
from __future__ import annotations

import gzip
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZIEL = ROOT / "app" / "changelog"
EIGEN = "Change Log aktualisiert"


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, text=True).stdout


def _ortszeit(iso: str) -> str:
    """UTC/beliebige Zone → deutsche Zeit (MEZ/MESZ, letzte Sonntage im März/Oktober)."""
    t = datetime.fromisoformat(iso).astimezone(timezone.utc)

    def letzter_sonntag(jahr: int, monat: int) -> datetime:
        d = datetime(jahr, monat + 1, 1, tzinfo=timezone.utc) - timedelta(days=1)
        return d - timedelta(days=(d.weekday() + 1) % 7)
    beginn = letzter_sonntag(t.year, 3).replace(hour=1)
    ende = letzter_sonntag(t.year, 10).replace(hour=1)
    versatz = 2 if beginn <= t < ende else 1
    return (t + timedelta(hours=versatz)).strftime("%Y-%m-%dT%H:%M")


def main() -> int:
    trenner = "\x1e"
    roh = git("log", f"--format={trenner}%H%x1f%h%x1f%cI%x1f%s%x1f%b", "--numstat")
    eintraege = []
    (ZIEL / "diffs").mkdir(parents=True, exist_ok=True)
    for block in roh.split(trenner)[1:]:
        kopf, _, rest = block.partition("\n")
        teile = kopf.split("\x1f")
        voll, kurz, datum, titel = teile[0], teile[1], teile[2], teile[3]
        body_und_stat = (teile[4] if len(teile) > 4 else "") + "\n" + rest
        if titel.startswith(EIGEN):
            continue
        text, dateien = [], []
        for zeile in body_und_stat.splitlines():
            st = zeile.split("\t")
            if len(st) == 3 and (st[0].isdigit() or st[0] == "-") and (st[1].isdigit() or st[1] == "-"):
                dateien.append({"pfad": st[2], "plus": int(st[0]) if st[0].isdigit() else 0,
                                "minus": int(st[1]) if st[1].isdigit() else 0})
            elif not zeile.startswith(("Co-Authored-By:", "Claude-Session:")):
                text.append(zeile)
        dateien = [d for d in dateien if not d["pfad"].startswith("app/changelog/")]
        diff_datei = ZIEL / "diffs" / f"{kurz}.diff.gz"
        if not diff_datei.exists():
            diff = git("show", "--format=", "--patch", "--no-color", voll, "--", ".", ":(exclude)app/changelog")
            with gzip.open(diff_datei, "wt", encoding="utf-8") as fh:
                fh.write(diff)
        eintraege.append({"hash": kurz, "datum": _ortszeit(datum), "titel": titel, "text": "\n".join(text).strip(),
                          "dateien": dateien})
    (ZIEL / "changelog.json").write_text(json.dumps({"stand": eintraege[0]["datum"] if eintraege else "",
                                                     "eintraege": eintraege}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(eintraege)} Einträge")
    return 0


if __name__ == "__main__":
    sys.exit(main())
