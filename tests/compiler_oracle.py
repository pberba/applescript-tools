"""The offline compiler's oracle: `parse(source)` must give the AST that
decompiling `osacompile -x source` gives, statement by statement (after
dropping jump positions). macOS only; nothing is executed."""

import contextlib
import dataclasses
import enum
import io
import os
import re
import subprocess
import tempfile

from jinmo_applescript_disassembler.engine.fasparser import Loader

from applescript_decompiler.ast import (
    EmptyStatement, Handler, PropertyDecl, ScriptBlock, UseStatement, VariableDeclaration,
)
from applescript_decompiler.compiler import parse
from applescript_decompiler.decompiler import decompile_script

_DROP = {"else_pos", "end_if_pos", "end_repeat_pos", "end_try_pos", "right_end_pos", "is_done"}
_EVENT_NAMES = (("oapp", "run"), ("odoc", "open"), ("rapp", "reopen"), ("quit", "quit"), ("idle", "idle"))


def norm(n):
    if dataclasses.is_dataclass(n):
        return (type(n).__name__,) + tuple(
            (f.name, norm(getattr(n, f.name)) if not (f.name.endswith("_block") and getattr(n, f.name) is None) else ())
            for f in dataclasses.fields(n) if f.name not in _DROP
        )
    if isinstance(n, (list, tuple)):
        return tuple(norm(x) for x in n)
    if isinstance(n, enum.Enum):
        return n.name
    if hasattr(n, "value") and not isinstance(n, (str, bytes, int, float, bool)):  # an event handler's name
        r = repr(n)
        for code, name in _EVENT_NAMES:
            if f"b'{code}'" in r:
                return name
        m = re.search(r"event_identifier value=b'(.{4})'-b'(.{4})'", r)
        return f"event:{m.group(1)}{m.group(2)}" if m else r
    return n


def decompiled(path):
    fd, out = tempfile.mkstemp(suffix=".scpt")
    os.close(fd)
    try:
        r = subprocess.run(["osacompile", "-x", "-o", out, str(path)], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(r.stderr.strip())
        with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            return decompile_script(Loader().load(out)[-1], [])
    finally:
        os.unlink(out)


def units(script, prefix=""):
    """{statement key: normalized node}"""
    out = {}
    skip = (EmptyStatement, PropertyDecl, VariableDeclaration, ScriptBlock, Handler, UseStatement)
    for i, s in enumerate(x for x in script.body if not isinstance(x, skip)):
        out[f"{prefix}run#{i}"] = norm(s)
    rest = [x for x in script.body if isinstance(x, skip[1:])]
    for item in list(script.handlers) + list(script.properties) + rest:
        if isinstance(item, Handler):
            name = norm(item.name)
            out[f"{prefix}{name}()"] = norm(Handler(name=name, parameters=item.parameters, labeled=item.labeled))
            for i, s in enumerate(s for s in item.body if not isinstance(s, EmptyStatement)):
                out[f"{prefix}{name}#{i}"] = norm(s)
        elif isinstance(item, ScriptBlock):
            out[f"{prefix}script {item.name}"] = item.parent
            out.update(units(item.script, f"{prefix}{item.name}."))
        elif isinstance(item, PropertyDecl):
            out[f"{prefix}property {item.name}"] = norm(item)
        elif isinstance(item, VariableDeclaration):
            for n in item.names:
                out[f"{prefix}global {n}"] = ("global", n)
        elif isinstance(item, UseStatement):
            out[f"{prefix}use {item.text}"] = norm(item)
    return out


def differences(path):
    """[statement keys where the parser and the decompiler disagree]"""
    want = units(decompiled(path))
    with open(path, encoding="utf-8") as f:
        got = units(parse(f.read()))
    diffs = [k for k, v in want.items() if got.get(k) != v]
    return diffs + [f"extra {k}" for k in got if k not in want]
