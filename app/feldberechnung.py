"""Berechnete Word-Felder selbst aktualisieren (REF, IF, =Formel, DOCVARIABLE).

Word aktualisiert diese Felder erst beim Drucken bzw. mit F9; die Vorlagen haben das früher per Makro
erledigt. Damit überall die gewählten Standards statt „--- : ---“ stehen, rechnet die App die Ergebnisse
nach jedem Schreiben selbst aus und setzt das angezeigte Ergebnis. Unbekannte Feldarten (PAGE,
MACROBUTTON, FILENAME …) bleiben unverändert.
"""
from __future__ import annotations

import ast
import operator
import re

from . import wordsync

W = wordsync.W


class _Node:
    __slots__ = ("begin", "sep", "end", "instr", "result", "parent", "nested_result", "simple")

    def __init__(self, begin, parent):
        self.begin = begin
        self.sep = None
        self.end = None
        self.instr: list = []
        self.result: list = []
        self.parent = parent
        self.nested_result = False
        self.simple = None  # w:fldSimple-Element bei einfachen Feldern im Feldbefehl


def _baum(root) -> list[_Node]:
    """Alle Felder eines Teils, Kinder vor Eltern."""
    stack: list[_Node] = []
    done: list[_Node] = []
    for run in root.iter(W("w:r"), W("w:fldSimple")):
        if run.tag == W("w:fldSimple"):
            # einfaches Feld (z. B. REF Standard1) mitten im Befehl eines anderen Feldes
            if stack and stack[-1].sep is None:
                n = _Node(run, stack[-1])
                n.simple = run
                n.instr.append(run.get(W("w:instr")) or "")
                stack[-1].instr.append(n)
            continue
        fc = run.find(W("w:fldChar"))
        if fc is not None:
            t = fc.get(W("w:fldCharType"))
            if t == "begin":
                parent = stack[-1] if stack else None
                n = _Node(run, parent)
                if parent is not None:
                    if parent.sep is None:
                        parent.instr.append(n)
                    else:
                        parent.nested_result = True
                stack.append(n)
            elif t == "separate" and stack:
                stack[-1].sep = run
            elif t == "end" and stack:
                n = stack.pop()
                n.end = run
                done.append(n)
            continue
        it = run.find(W("w:instrText"))
        if it is not None:
            if stack and stack[-1].sep is None:
                stack[-1].instr.append(it.text or "")
            continue
        if stack and stack[-1].sep is not None:
            stack[-1].result.append(run)
    return done


def _anzeige(n: _Node) -> str:
    if n.simple is not None:
        return "".join(t.text or "" for t in n.simple.iter(W("w:t")))
    return "".join(t.text or "" for r in n.result for t in r.iter(W("w:t")))


# ------------------------------------------------------------------ Auswertung

_TOKEN = re.compile(r'<>|>=|<=|=|<|>')


def _tokens(parts: list) -> list[str]:
    """Zerlegt den Feldbefehl; Ergebnisse verschachtelter Felder sind unteilbare Bausteine,
    Text in Anführungszeichen (auch mit eingebetteten Feldern) ist ein Baustein."""
    toks: list[str] = []
    cur = ""
    have = False
    in_q = False
    for p in parts:
        if isinstance(p, tuple):  # ('feld', wert)
            cur += p[1]
            have = True
            continue
        i = 0
        while i < len(p):
            ch = p[i]
            if in_q:
                if ch == '"':
                    in_q = False
                else:
                    cur += ch
                i += 1
                continue
            if ch == '"':
                in_q = True
                have = True
                i += 1
                continue
            if ch.isspace():
                if have:
                    toks.append(cur)
                    cur, have = "", False
                i += 1
                continue
            m = _TOKEN.match(p, i)
            if m:
                if have:
                    toks.append(cur)
                    cur, have = "", False
                toks.append(m.group(0))
                i = m.end()
                continue
            cur += ch
            have = True
            i += 1
    if have:
        toks.append(cur)
    return toks


def _zahl(s):
    s = str(s).strip().replace(" ", "")
    if not s:
        return 0.0
    try:
        return float(s.replace(".", "").replace(",", ".")) if "," in s else float(s)
    except ValueError:
        return None


def _vergleich(a: str, op: str, b: str) -> bool:
    na, nb = _zahl(a), _zahl(b)
    if na is not None and nb is not None and a.strip() and b.strip():
        x, y = na, nb
    else:
        x, y = a.strip(), b.strip()
        if op in ("=", "<>") and ("*" in y or "?" in y):
            rx = "^" + re.escape(y).replace(r"\*", ".*").replace(r"\?", ".") + "$"
            hit = re.match(rx, x, re.I) is not None
            return hit if op == "=" else not hit
    return {"=": x == y, "<>": x != y, ">": x > y, "<": x < y, ">=": x >= y, "<=": x <= y}[op]


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _rechne(expr: str):
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            r = ev(n.right)
            if isinstance(n.op, ast.Div) and r == 0:
                return 0
            return _OPS[type(n.op)](ev(n.left), r)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        raise ValueError("nicht unterstützt")
    return ev(ast.parse(expr, mode="eval"))


def _format(v: float, fmt: str | None) -> str:
    if not fmt:
        return ("%f" % v).rstrip("0").rstrip(".").replace(".", ",") if v != int(v) else str(int(v))
    fmt = fmt.strip('"')
    dec = len(fmt.split(",")[1]) if "," in fmt else 0
    s = f"{v:,.{dec}f}"  # 1,234.50
    s = s.replace(",", "X").replace(".", ",").replace("X", ".")
    if "." not in fmt:
        s = s.replace(".", "")
    return s


class Rechner:
    def __init__(self, wd):
        self.wd = wd
        self.docvars = wd.get_docvars()

    def formfeld(self, name: str):
        ffs = self.wd.formfields.get(name)
        if not ffs:
            return None
        ff = ffs[0]
        raw = ff.get_raw()
        if ff.kind == "dropdown":
            return raw.get("text", "")
        if ff.kind == "checkbox":
            return None
        return raw or ""

    def wert(self, n: _Node, cache: dict):
        if id(n) in cache:
            return cache[id(n)]
        parts = []
        for p in n.instr:
            if isinstance(p, _Node):
                v = self.wert(p, cache)
                parts.append(("feld", _anzeige(p) if v is None else v))
            else:
                parts.append(p)
        v = self._auswerten(parts)
        cache[id(n)] = v
        return v

    def _auswerten(self, parts):
        text = "".join(p[1] if isinstance(p, tuple) else p for p in parts).strip()
        head = parts[0] if parts and not isinstance(parts[0], tuple) else ""
        kw = (head.strip().split() or [""])[0].upper()
        if kw.startswith("="):
            kw = "="
        try:
            if kw in ("FORMTEXT", "FORMDROPDOWN", "FORMCHECKBOX"):
                return None
            if kw == "REF":
                m = re.match(r"^\s*REF\s+(\S+)", text, re.I)
                return self.formfeld(m.group(1)) if m else None
            if kw == "DOCVARIABLE":
                m = re.match(r"^\s*DOCVARIABLE\s+(\S+)", text, re.I)
                return self.docvars.get(m.group(1)) if m else None
            if kw == "IF":
                toks = _tokens(parts)
                toks = [t for t in toks if not t.startswith("\\")]
                if toks and toks[0].upper() == "IF":
                    toks = toks[1:]
                # Schalter wie \* MERGEFORMAT entfernen
                cleaned = []
                skip = False
                for t in toks:
                    if skip:
                        skip = False
                        continue
                    if t in ("\\*", "\\#", "\\@"):
                        skip = True
                        continue
                    cleaned.append(t)
                toks = cleaned
                if len(toks) >= 3 and toks[1] in ("=", "<>", ">", "<", ">=", "<="):
                    a, op, b = toks[0], toks[1], toks[2]
                    t = toks[3] if len(toks) > 3 else ""
                    f = toks[4] if len(toks) > 4 else ""
                    return t if _vergleich(a, op, b) else f
                if len(toks) == 2 and toks[1] in ("=", "<>", ">", "<", ">=", "<="):
                    return None
                return None
            if kw == "=":
                m = re.match(r"^\s*=(.*?)(?:\\#\s*(\"[^\"]*\"|\S+))?(?:\\\*.*)?$", text, re.S)
                if not m:
                    return None
                expr, fmt = m.group(1), m.group(2)

                def name(mm):
                    v = self.formfeld(mm.group(0))
                    if v is None:
                        raise ValueError(mm.group(0))
                    z = _zahl(v)
                    if z is None:
                        raise ValueError(v)
                    return repr(z)
                expr = re.sub(r"[A-Za-z_][A-Za-z0-9_]*", name, expr)
                expr = re.sub(r"(\d),(\d)", r"\1.\2", expr)
                if not expr.strip():
                    return None
                return _format(_rechne(expr), fmt)
        except Exception:
            return None
        return None


def aktualisieren(wd) -> int:
    """Rechnet REF-, IF- und Formelfelder neu und setzt ihr angezeigtes Ergebnis. Rückgabe: Anzahl Änderungen."""
    r = Rechner(wd)
    n = 0
    for _, root in wordsync._parts(wd.doc):
        cache: dict = {}
        for node in _baum(root):
            if node.sep is None or node.end is None or node.nested_result:
                continue
            v = r.wert(node, cache)
            if v is None:
                continue
            if _anzeige(node) == v:
                continue
            cf = wordsync.ComplexField(node.begin)
            cf.sep_run, cf.end_run, cf.result = node.sep, node.end, list(node.result)
            cf.set_display(v)
            node.result = cf.result
            n += 1
    return n


# ------------------------------------------------------------------ Warnhinweis Von/Bis (A00F200)

def _bookmark_runs(root, name):
    runs, inside, bid = [], False, None
    for el in root.iter():
        if el.tag == W("w:bookmarkStart") and el.get(W("w:name")) == name:
            inside, bid = True, el.get(W("w:id"))
        elif el.tag == W("w:bookmarkEnd") and inside and el.get(W("w:id")) == bid:
            break
        elif inside and el.tag == W("w:r"):
            runs.append(el)
    return runs


_NACH_VANISH = {W("w:" + t) for t in (
    "webHidden", "color", "spacing", "w", "kern", "position", "sz", "szCs", "highlight", "u", "effect", "bdr", "shd",
    "fitText", "vertAlign", "rtl", "cs", "em", "lang", "eastAsianLayout", "specVanish", "oMath")}


def datumswarnung(wd, ok: bool, name: str = "DateWarning") -> bool:
    """Blendet den roten Hinweis „ACHTUNG! Fehler bei Von/Bis“ aus, wenn die Daten stimmen."""
    runs = _bookmark_runs(wd.doc.element.body, name)
    changed = False
    for r in runs:
        rpr = r.find(W("w:rPr"))
        if rpr is None:
            rpr = r.makeelement(W("w:rPr"), {})
            r.insert(0, rpr)
        v = rpr.find(W("w:vanish"))
        if ok and v is None:
            neu = rpr.makeelement(W("w:vanish"), {})
            nach = next((c for c in rpr if c.tag in _NACH_VANISH), None)
            if nach is not None:
                nach.addprevious(neu)
            else:
                rpr.append(neu)
            changed = True
        elif not ok and v is not None:
            rpr.remove(v)
            changed = True
    return changed
