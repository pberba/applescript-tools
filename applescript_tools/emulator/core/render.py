"""Turn emulator values back into AST nodes and AppleScript text, so trace
events read like the script (`tell application "Finder" to delete file ...`)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from applescript_tools import ast as A
from applescript_tools.emulator.core import values as V


@dataclass
class RawText(A.Expression):
    """Printed as is: placeholders such as «do shell script "whoami"»."""

    text: str


class _RawAnalyzer:
    def __init__(self, printer):
        self.printer = printer

    def visit_RawText(self, node, indent=0):
        return node.text


def print_node(node, target=None) -> str:
    """AppleScript source for an AST node; `target` names the application
    whose dictionary resolves its terms."""
    printer = A.AppleScriptPrinter(analyzer=_RawAnalyzer)
    if target and target in A.SDEFS:
        printer.target = target
    try:
        return printer.visit(node)
    except Exception:  # an odd node shape; never let printing stop a run
        if STRICT:
            raise
        return f"<{type(node).__name__}>"


STRICT = False  # tests: a node the printer can't print is a bug, not a placeholder


def clean_source(src: str) -> str:
    """Printed specifier text in a canonical form for matching answers:
    single spaces, no redundant outer parentheses."""
    src = re.sub(r"\s+", " ", src).strip()
    while src.startswith("(") and src.endswith(")") and _balanced(src[1:-1]):
        src = src[1:-1].strip()
    src = re.sub(r"\((every [^()]*)\)", r"\1", src)
    return src


def _balanced(s: str) -> bool:
    depth, quoted = 0, False
    for ch in s:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch == "(":
            depth += 1
        elif not quoted and ch == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


def term_name(code: str, target=None) -> str:
    return print_node(A.Keyword(value=code), target)


def value_to_node(v):
    """An AST node that prints as the value `v`."""
    if isinstance(v, V.ItemRef):
        v = v.get()
    if isinstance(v, bool):
        return A.BooleanLiteral(value=v)
    if isinstance(v, (int, float)):
        return A.NumberLiteral(value=v)
    if isinstance(v, str):
        return A.StringLiteral(value=v)
    if isinstance(v, V.SymText):
        parts = [A.StringLiteral(value=p) if isinstance(p, str) else RawText(p.render()) for p in v.parts]
        node = parts[0]
        for p in parts[1:]:
            node = A.BinaryOp(op=A.BinaryOpKind.CONCAT, left=node, right=p)
        return node
    if isinstance(v, V.Unknown):
        return RawText(v.render())
    if isinstance(v, list):
        return A.ListLiteral(elements=[value_to_node(e) for e in v])
    if isinstance(v, V.Record):
        return A.RecordLiteral(
            fields=[A.RecordField(label=_label_node(k), value=value_to_node(x)) for k, x in v.fields.items()]
        )
    if isinstance(v, V.Constant):
        return A.Keyword(value=v.code)
    if v is V.MISSING:
        return A.MissingValueLiteral()
    if isinstance(v, V.FileRef):
        return RawText(f'POSIX file "{v.path}"')
    if isinstance(v, V.AppObject):
        return A.AppRef(name=v.name)
    if isinstance(v, V.Specifier):
        return v.node
    if isinstance(v, V.ScriptObject):
        return RawText(f"«script {v.name}»")
    if isinstance(v, V.RawData):
        return A.RawDataLiteral(type=v.type, data=v.data)
    if isinstance(v, V.ASDate):
        return RawText(f'date "{format_date(v.value)}"')
    if isinstance(v, V.ObjCRef):
        if v.value is not None and not isinstance(v.value, bytes):
            return value_to_node(v.value)
        return RawText(v.label)
    if isinstance(v, V.HandlerValue):
        return RawText(f"«handler {v.handler.name}»")
    return RawText(repr(v))


def is_term_code(key: str) -> bool:
    """A record key stored as a four-character term code (`pnam`), not a
    user label (`age`)."""
    return len(key) == 4 and term_name(key) != key


def _label_node(key: str):
    return A.Keyword(value=key) if is_term_code(key) else A.VariableRef(name=key)


def to_source(v) -> str:
    return print_node(value_to_node(v))


def format_date(d) -> str:
    return d.strftime("%A, %B ") + str(d.day) + d.strftime(", %Y at ") + d.strftime("%I:%M:%S %p").lstrip("0")


def to_json(v, depth=0):
    """A JSON-friendly form of a value, for traces and variable dumps."""
    if depth > 6:
        return "…"
    if isinstance(v, V.ItemRef):
        v = v.get()
    if isinstance(v, (bool, int, float, str)) or v is None:
        return v
    if isinstance(v, (V.SymText, V.Unknown, V.Specifier)):
        return {"unknown": v.render()}
    if isinstance(v, list):
        return [to_json(e, depth + 1) for e in v[:200]]
    if isinstance(v, V.Record):
        return {term_name(k) if is_term_code(k) and not isinstance(k, V.TextKey) else k: to_json(x, depth + 1)
                for k, x in v.fields.items()}
    if isinstance(v, V.FileRef):
        return {"file": v.path}
    if isinstance(v, V.RawData):
        return {"data": v.type, "hex": v.data[:256].hex()}
    if isinstance(v, V.ScriptObject):
        return {"script": v.name}
    if isinstance(v, V.ObjCRef):
        if isinstance(v.value, bytes):
            return {"objc": v.cls, "data": v.value[:256].hex(), "size": len(v.value)}
        return {"objc": v.cls or v.label, "value": to_json(v.value, depth + 1)} if v.value is not None else {"objc": v.label}
    return to_source(v)
