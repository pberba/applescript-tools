"""Tests for the offline compiler (applescript_decompiler.compiler).

The oracle test (macOS) compiles each fixture with osacompile, decompiles
it, and requires the parser to produce the same AST, statement by
statement. Nothing is executed.
"""

import sys
from pathlib import Path

import pytest

from applescript_decompiler import ast as A
from applescript_decompiler.compiler import ParseError, parse, parse_lenient

HERE = Path(__file__).parent
FILES = sorted((HERE / "fixtures").glob("*.applescript")) + sorted((HERE / "compiler").glob("*.applescript"))

# known differences between the parser and this branch's decompiler (strict:
# remove an entry once it matches)
KNOWN = {
    "e2e_algorithms": "a script object's `global` is placed differently",
    "e2e_inventory_report": "a script object's `global` is placed differently",
    "e2e_task_queue": "`global` in handlers that build script objects",
    "x10_properties": "globals declared next to properties",
    "x11_values": "one value form differs",
    "x22_demo": "a Finder statement differs",
}


def cases():
    for f in FILES:
        marks = [pytest.mark.xfail(reason=KNOWN[f.stem], strict=True)] if f.stem in KNOWN else []
        yield pytest.param(f, id=f.stem, marks=marks)


@pytest.mark.skipif(sys.platform != "darwin", reason="needs osacompile")
@pytest.mark.parametrize("path", list(cases()))
def test_parser_matches_the_decompiler(path):
    sys.path.insert(0, str(HERE))
    from compiler_oracle import differences

    assert differences(path) == []


def test_parse_produces_the_decompiler_ast():
    script = parse('set x to "a" & "b"\ntell application "Finder" to get name of startup disk\n')
    run = [h for h in script.handlers if isinstance(h, A.Handler)][-1]
    set_x, tell = run.body[0], run.body[1]
    assert isinstance(set_x, A.SetStatement) and set_x.value.op is A.BinaryOpKind.CONCAT
    assert isinstance(tell, A.TellBlock) and tell.target == A.AppRef(name="Finder")
    # terms resolve through the tell target's dictionary
    assert "startup disk" in script.to_source()


def test_parse_errors_and_lenient_mode():
    with pytest.raises(ParseError):
        parse('set x to (1 + \n')
    script, unparsed = parse_lenient('set a to 1\nset x to (1 + \nset b to 2\n')
    assert unparsed and "set b to 2" in script.to_source()


def test_emulating_source_text(tmp_path):
    from applescript_decompiler.emulator import emulate_file

    src = tmp_path / "s.applescript"
    src.write_text('#!/usr/bin/osascript\nset h to do shell script "echo aGk= | base64 -D"\n'
                   'set r to run script "return \\"nested \\" & (6 * 7)"\n')
    r = emulate_file(str(src))
    v = r["variables"]["globals"]
    assert (v["h"], v["r"]) == ("hi", "nested 42")  # no osacompile involved


def test_date_and_file_properties(tmp_path):
    from applescript_decompiler.emulator import emulate_file

    src = tmp_path / "d.applescript"
    src.write_text('set d to short date string of (current date)\nset y to year of (current date)\n'
                   'tell application "Finder" to set c to container of (POSIX file "/tmp/emu/a.txt")\n'
                   'set c to POSIX path of c\n'
                   'set x to name extension of (POSIX file "/tmp/emu/a.txt")\n'
                   'set a to name of application "Notes"\n')
    v = emulate_file(str(src))["variables"]["globals"]
    assert (v["d"], v["y"], v["c"], v["x"]) == ("1/5/26", 2026, "/tmp/emu/", "txt")
