"""Vereinfachte HTML-Vorschau eines Word-Dokuments für den Dokument-Reiter.

Rein lokal, ohne Zusatzprogramme: Absätze, Tabellen (mit verbundenen Zellen und Schattierung),
Schriftauszeichnung und die Kopfzeile. Formularfelder werden als markierte Stellen mit ihrem Namen
(data-n) ausgegeben, damit die App zwischen Vorschau und Eingabefeld springen kann.
Eingebettete Bilder (z. B. Screenshots in den Notizen) werden verkleinert angezeigt; Seitenumbrüche und exakte
Abstände werden nicht nachgebildet.
"""
from __future__ import annotations

from html import escape
from pathlib import Path

from . import wordsync

W = wordsync.W
_cache: dict = {}


def _val(el, tag, attr="w:val"):
    if el is None:
        return None
    e = el.find(W(tag))
    return None if e is None else e.get(W(attr))


class _Renderer:
    def __init__(self, wd: wordsync.WordDoc):
        self.part = wd.doc.part
        self.ff = {}
        for name, lst in wd.formfields.items():
            for cf in lst:
                self.ff[id(cf.begin_run)] = cf
        self.stack: list[str] = []      # 'instr' | 'result' je offenem Feld
        self.zellnamen = {}             # Kartenzellen der Zertifikatsbestellung (A00F261), Name je Zelle
        self._zellen = []               # Verweise halten, damit id() der Zellen stabil bleibt
        try:
            from . import standorte
            for name, tc in standorte.karten_zellen(wd):
                self._zellen.append(tc)
                self.zellnamen[id(tc)] = name
        except Exception:
            pass
        self.skip_until = None          # Ende eines bereits ausgegebenen Formularfelds

    # ---------------------------------------------------------------- Blöcke
    def blocks(self, parent) -> str:
        out = []
        for el in parent:
            if el.tag == W("w:p"):
                out.append(self.para(el))
            elif el.tag == W("w:tbl"):
                out.append(self.table(el))
            elif el.tag == W("w:sdt"):
                c = el.find(W("w:sdtContent"))
                if c is not None:
                    out.append(self.blocks(c))
        return "".join(out)

    def para(self, p) -> str:
        ppr = p.find(W("w:pPr"))
        style = _val(ppr, "w:pStyle") or ""
        jc = _val(ppr, "w:jc")
        css = []
        if jc in ("center", "right"):
            css.append(f"text-align:{jc}")
        elif jc == "both":
            css.append("text-align:justify")
        cls = "h" if style.lower().startswith(("berschrift", "heading", "überschrift", "titel", "title")) else ""
        num = ppr is not None and ppr.find(W("w:numPr")) is not None
        inner = self.inline(p)
        mark = ppr.find(W("w:rPr")) if ppr is not None else None
        mv = mark.find(W("w:vanish")) if mark is not None else None
        if mv is not None and mv.get(W("w:val")) not in ("0", "false") and not inner.strip():
            return ""   # ausgeblendeter Absatz (z. B. Ausfüllhinweise als Aufzählung): in Word unsichtbar, hier auch
        if num:
            inner = "• " + inner
        if not inner.strip():
            inner = "&nbsp;"
        a = ' class="h"' if cls else ""
        if css:
            a += ' style="' + ";".join(css) + '"'
        return "<p" + a + ">" + inner + "</p>"

    def table(self, tbl) -> str:
        open_cols: dict[int, dict] = {}
        zell_kennung: dict[int, str] = {}
        rows = []
        for tr in tbl.findall(W("w:tr")):
            cells = []
            for c in tr:
                if c.tag == W("w:tc"):
                    cells.append(c)
                elif c.tag == W("w:sdt"):
                    sc = c.find(W("w:sdtContent"))
                    if sc is not None:
                        # Kontrollkästchen als Inhaltssteuerelement um eine ganze Zelle: Kennung an die Zelle hängen
                        pr = c.find(W("w:sdtPr"))
                        cb = pr is not None and any(x.tag.endswith("}checkbox") for x in pr)
                        key = wordsync._sdt_key(c) if cb else None
                        for x in sc:
                            if x.tag == W("w:tc"):
                                cells.append(x)
                                if key:
                                    zell_kennung[id(x)] = key
            col = 0
            row = []
            for tc in cells:
                tcpr = tc.find(W("w:tcPr"))
                span = int(_val(tcpr, "w:gridSpan") or 1)
                vm = tcpr.find(W("w:vMerge")) if tcpr is not None else None
                if vm is not None and vm.get(W("w:val")) != "restart":
                    rec = open_cols.get(col)
                    if rec:
                        rec["rowspan"] += 1
                        col += span
                        continue
                rec = {"tc": tc, "span": span, "rowspan": 1}
                row.append(rec)
                if vm is not None:
                    open_cols[col] = rec
                else:
                    open_cols.pop(col, None)
                col += span
            rows.append(row)
        html = ["<table>"]
        for row in rows:
            html.append("<tr>")
            for rec in row:
                tcpr = rec["tc"].find(W("w:tcPr"))
                fill = _val(tcpr, "w:shd", "w:fill")
                attrs = ""
                if rec["span"] > 1:
                    attrs += f' colspan="{rec["span"]}"'
                if rec["rowspan"] > 1:
                    attrs += f' rowspan="{rec["rowspan"]}"'
                if fill and fill.lower() not in ("auto", "ffffff"):
                    attrs += f' style="background:#{escape(fill)}"'
                inner = self.blocks(rec["tc"])
                key = zell_kennung.get(id(rec["tc"]))
                kn = self.zellnamen.get(id(rec["tc"]))
                if kn:
                    inner = f'<div class="ff karte" data-n="{escape(kn)}">{inner}</div>'
                elif key:
                    inner = f'<div class="ff" data-n="{escape(key)}">{inner}</div>'
                html.append(f"<td{attrs}>{inner}</td>")
            html.append("</tr>")
        html.append("</table>")
        return "".join(html)

    # ---------------------------------------------------------------- Text
    def inline(self, parent) -> str:
        out = []
        for el in parent:
            tag = el.tag
            if tag == W("w:r"):
                out.append(self.run(el))
            elif tag in (W("w:hyperlink"), W("w:smartTag"), W("w:customXml"), W("w:ins"), W("w:fldSimple")):
                out.append(self.inline(el))
            elif tag == W("w:sdt"):
                c = el.find(W("w:sdtContent"))
                if c is not None:
                    key = wordsync._sdt_key(el)
                    inner = self.inline(c)
                    out.append(f'<span class="ff" data-n="{escape(key)}">{inner}</span>' if key else inner)
        return "".join(out)

    def run(self, r) -> str:
        if self.skip_until is not None:
            if r is self.skip_until:
                self.skip_until = None
            return ""
        fc = r.find(W("w:fldChar"))
        if fc is not None:
            t = fc.get(W("w:fldCharType"))
            if t == "begin":
                cf = self.ff.get(id(r))
                if cf is not None and cf.end_run is not None:
                    self.skip_until = cf.end_run
                    return self.formfield(cf)
                self.stack.append("instr")
            elif t == "separate" and self.stack:
                self.stack[-1] = "result"
            elif t == "end" and self.stack:
                self.stack.pop()
            return ""
        if "instr" in self.stack:
            return ""
        rpr = r.find(W("w:rPr"))
        if rpr is not None and rpr.find(W("w:vanish")) is not None:
            return ""
        txt = []
        for e in r:
            if e.tag == W("w:t"):
                txt.append(escape(e.text or ""))
            elif e.tag == W("w:tab"):
                txt.append("&emsp;")
            elif e.tag in (W("w:br"), W("w:cr")):
                txt.append("<br>")
            elif e.tag == W("w:sym"):
                txt.append("☐")
            elif e.tag == W("w:drawing"):
                txt.append(self.bild(e))
        s = "".join(txt).replace(" ", " ")
        if not s:
            return ""
        return self.fmt(rpr, s)

    def bild(self, drawing) -> str:
        import base64
        A = "{http://schemas.openxmlformats.org/drawingml/2006/main}blip"
        R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
        blip = next(drawing.iter(A), None)
        rid = blip.get(R) if blip is not None else None
        try:
            teil = self.part.related_parts[rid]
        except Exception:
            return ""
        ext = next(drawing.iter("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}extent"), None)
        breite = round(int(ext.get("cx")) / 9525) if ext is not None and str(ext.get("cx") or "").isdigit() else 300
        typ = getattr(teil, "content_type", "") or "image/png"
        if not typ.startswith("image/") or len(teil.blob) > 15_000_000:
            return ""
        return (f'<img class="vs-bild" style="max-width:min({breite}px,100%)" alt="" '
                f'src="data:{escape(typ)};base64,{base64.b64encode(teil.blob).decode()}">')

    def fmt(self, rpr, s: str) -> str:
        if rpr is None:
            return s
        css = []
        if rpr.find(W("w:b")) is not None and _val(rpr, "w:b") not in ("0", "false"):
            css.append("font-weight:600")
        if rpr.find(W("w:i")) is not None and _val(rpr, "w:i") not in ("0", "false"):
            css.append("font-style:italic")
        if rpr.find(W("w:u")) is not None and _val(rpr, "w:u") not in ("none", None):
            css.append("text-decoration:underline")
        col = _val(rpr, "w:color")
        if col and col.lower() not in ("auto", "000000"):
            css.append(f"color:#{escape(col)}")
        sz = _val(rpr, "w:sz")
        if sz and sz.isdigit():
            css.append(f"font-size:{int(sz) / 2:g}pt")
        return f'<span style="{";".join(css)}">{s}</span>' if css else s

    def formfield(self, cf) -> str:
        n = escape(cf.name or "")
        raw = cf.get_raw()
        if cf.kind == "checkbox":
            return f'<span class="ff cb" data-n="{n}">{"☒" if raw else "☐"}</span>'
        if cf.kind == "dropdown":
            txt = raw.get("text", "") if isinstance(raw, dict) else ""
        else:
            txt = raw or ""
        if not str(txt).strip() or str(txt).strip() in ("---",):
            return f'<span class="ff leer" data-n="{n}" title="{n}">&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;</span>'
        return f'<span class="ff" data-n="{n}">{escape(str(txt)).replace(chr(10), "<br>")}</span>'


def html(path: Path) -> str:
    st = path.stat()
    key = (str(path), st.st_mtime, st.st_size)
    if key in _cache:
        return _cache[key]
    wd = wordsync.WordDoc(path)
    r = _Renderer(wd)
    head = ""
    try:
        sec = wd.doc.sections[0]
        if not sec.header.is_linked_to_previous:
            r.part = sec.header.part
            head = r.blocks(sec.header._element)
            r.part = wd.doc.part
    except Exception:
        head = ""
    r.stack, r.skip_until = [], None
    body = r.blocks(wd.doc.element.body)
    out = (f'<div class="vs-kopf">{head}</div>' if head else "") + f'<div class="vs-body">{body}</div>'
    if len(_cache) > 50:
        _cache.clear()
    _cache[key] = out
    return out
