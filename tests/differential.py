"""Differential testing of the emulator against real AppleScript.

Each case is a pure-computation script (no shell, applications, files,
dialogs or nested scripts: `check_pure` refuses those) that returns a value.
It runs twice: through `osascript -s s`, which prints the result as
AppleScript source, and through the emulator. Both results are converted to
the same canonical Python form and compared.

Used by tests/test_emulator_differential.py, which only runs when
RUN_OSASCRIPT=1 is set, because it executes AppleScript.
"""

from __future__ import annotations

import contextlib
import io
import math
import re
import subprocess
from pathlib import Path

from applescript_decompiler.emulator import Emulator
from applescript_decompiler.emulator.core import values as V
from applescript_decompiler.emulator.core.render import is_term_code, term_name

# Anything that could reach outside the AppleScript process.
_FORBIDDEN = re.compile(
    r"(?i)\b(do shell script|tell\b|application|open for access|write|read|run script|load script|"
    r"store script|display|choose|say|open location|delay|path to|system info|system attribute|"
    r"clipboard|do JavaScript|activate|launch|quit|beep|current application|use framework|"
    r"info for|list folder|mount|set volume|POSIX file|alias|file)\b"
)


def check_pure(source: str):
    m = _FORBIDDEN.search(source)
    if m:
        raise ValueError(f"not a pure-computation script: {m.group(0)!r}")


def run_real(scpt: Path, argv=()) -> tuple:
    """('ok', value) or ('error', number) from osascript, with `argv` passed
    to the script's run handler."""
    r = subprocess.run(["osascript", "-s", "s", str(scpt), *argv], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        m = re.search(r"\((-?\d+)\)\s*$", r.stderr.strip())
        return ("error", int(m.group(1)) if m else r.stderr.strip())
    return ("ok", parse_result(r.stdout.rstrip("\n")))


def run_emulated(scpt: Path, argv=None) -> tuple:
    from jinmo_applescript_disassembler.engine.fasparser import Loader
    from applescript_decompiler.decompiler import decompile_script

    with contextlib.redirect_stderr(io.StringIO()):
        script = decompile_script(Loader().load(str(scpt))[-1], [])
    emu = Emulator(max_steps=100_000)
    result = emu.run(script, args=None if argv is None else list(argv))
    if emu.status != "completed":
        ev = next((e for e in reversed(emu.trace) if e["kind"] in ("uncaught_error", "emulator_error", "stop")), {})
        if ev.get("kind") == "uncaught_error":
            return ("error", ev["number"])
        return ("crash", ev.get("error") or ev.get("reason") or emu.status)
    return ("ok", canon(result))


def compile_runonly(source: str, out: Path) -> Path:
    check_pure(source)
    src = out.with_suffix(".applescript")
    src.write_text(source)
    r = subprocess.run(["osacompile", "-x", "-o", str(out), str(src)], capture_output=True, text=True)
    if r.returncode:
        raise ValueError(r.stderr)
    return out


# ---- canonical values ----------------------------------------------------------


class Const(str):
    """A class or constant (`text`, `integer`)."""


def canon(v):
    if isinstance(v, bool) or isinstance(v, (int, float)) or v is None:
        return v
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return [canon(x) for x in v]
    if isinstance(v, V.Record):
        return {(term_name(k) if is_term_code(k) else k).lower(): canon(x) for k, x in v.fields.items()}
    if isinstance(v, V.Constant):
        return Const(term_name(v.code))
    if v is V.MISSING:
        return Const("missing value")
    if isinstance(v, (V.Unknown, V.SymText, V.Specifier)):
        return ("UNKNOWN", v.render())
    return ("OTHER", repr(v))


def same(a, b) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        return (
            isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool)
            and not isinstance(b, bool) and type(a) is type(b)
            and (a == b or math.isclose(a, b, rel_tol=1e-12))
        )
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


# ---- osascript -s s output parser --------------------------------------------


def parse_result(text: str):
    p = _Parser(text)
    v = p.value()
    p.ws()
    if p.i != len(p.s):
        raise ValueError(f"trailing text in {text!r} at {p.i}")
    return v


class _Parser:
    def __init__(self, s):
        self.s, self.i = s, 0

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1

    def peek(self, t):
        return self.s.startswith(t, self.i)

    def value(self):
        self.ws()
        s = self.s
        if self.peek('"'):
            return self.string()
        if self.peek("{"):
            return self.collection()
        m = re.compile(r"-?(\d+\.\d*|\d*\.\d+|\d+)(E[+-]?\d+)?").match(s, self.i)
        if m and m.group(0) not in ("-", ""):
            self.i = m.end()
            t = m.group(0)
            return float(t) if ("." in t or "E" in t) else int(t)
        for word, val in (("true", True), ("false", False)):
            if self.peek(word) and not s[self.i + len(word):self.i + len(word) + 1].isalnum():
                self.i += len(word)
                return val
        if self.peek("«"):
            j = s.index("»", self.i)
            t = s[self.i:j + 1]
            self.i = j + 1
            return Const(t)
        m = re.compile(r"[A-Za-z][A-Za-z ]*[A-Za-z]|[A-Za-z]").match(s, self.i)
        if m:
            self.i = m.end()
            return Const(m.group(0))
        raise ValueError(f"cannot parse {s[self.i:self.i + 30]!r}")

    def string(self):
        self.i += 1
        out = []
        while self.s[self.i] != '"':
            ch = self.s[self.i]
            if ch == "\\":
                nxt = self.s[self.i + 1]
                out.append({"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}.get(nxt, "\\" + nxt))
                self.i += 2
            else:
                out.append(ch)
                self.i += 1
        self.i += 1
        return "".join(out)

    def collection(self):
        self.i += 1
        self.ws()
        if self.peek("}"):
            self.i += 1
            return []
        m = re.compile(r"(\|[^|]*\||[A-Za-z_][A-Za-z0-9_ ]*?)\s*:").match(self.s, self.i)
        if m:
            rec = {}
            while True:
                self.ws()
                m = re.compile(r"(\|[^|]*\||[A-Za-z_][A-Za-z0-9_ ]*?)\s*:").match(self.s, self.i)
                self.i = m.end()
                rec[m.group(1).strip("|").lower()] = self.value()
                self.ws()
                if self.peek("}"):
                    self.i += 1
                    return rec
                assert self.peek(","), self.s[self.i:]
                self.i += 1
        items = []
        while True:
            items.append(self.value())
            self.ws()
            if self.peek("}"):
                self.i += 1
                return items
            assert self.peek(","), self.s[self.i:]
            self.i += 1
