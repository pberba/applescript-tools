"""Tests for the offline compiler (applescript_tools.compiler).

The oracle test (macOS) compiles each fixture with osacompile, decompiles
it, and requires the parser to produce the same AST, statement by
statement. Nothing is executed.
"""

import sys
from pathlib import Path

import pytest

from applescript_tools import ast as A
from applescript_tools.compiler import ParseError, parse, parse_lenient

HERE = Path(__file__).parent
FILES = sorted((HERE / "fixtures").glob("*.applescript")) + sorted((HERE / "compiler").glob("*.applescript"))

# known differences between the parser and this branch's decompiler (strict:
# remove an entry once it matches)
KNOWN = {}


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
    from applescript_tools.emulator import emulate_file

    src = tmp_path / "s.applescript"
    src.write_text('#!/usr/bin/osascript\nset h to do shell script "echo aGk= | base64 -D"\n'
                   'set r to run script "return \\"nested \\" & (6 * 7)"\n')
    r = emulate_file(str(src))
    v = r["variables"]["globals"]
    assert (v["h"], v["r"]) == ("hi", "nested 42")  # no osacompile involved


def test_date_and_file_properties(tmp_path):
    from applescript_tools.emulator import emulate_file

    src = tmp_path / "d.applescript"
    src.write_text('set d to short date string of (current date)\nset y to year of (current date)\n'
                   'tell application "Finder" to set c to container of (POSIX file "/tmp/emu/a.txt")\n'
                   'set c to POSIX path of c\n'
                   'set x to name extension of (POSIX file "/tmp/emu/a.txt")\n'
                   'set a to name of application "Notes"\n')
    v = emulate_file(str(src))["variables"]["globals"]
    assert (v["d"], v["y"], v["c"], v["x"]) == ("1/5/26", 2026, "/tmp/emu/", "txt")


def test_a_dictionary_added_after_import_is_read_by_the_decompiler_and_the_parser(tmp_path, monkeypatch):
    """APPLESCRIPT_DECOMPILER_SDEF_DIR is read at each call, and the parser
    knows the terms the decompiler prints from it."""
    from applescript_tools import utils
    from applescript_tools.compiler import terms

    (tmp_path / "Example App.sdef").write_text(
        '<dictionary><suite name="Example" code="exmp">'
        '<command name="spin" code="exmpspnr"/>'
        '<class name="widget" code="wdgt"><property name="spin rate" code="spnr" type="integer"/></class>'
        '</suite></dictionary>')
    assert "Example App" not in utils.get_event_code_mapping() and terms.app("Example App") is None
    monkeypatch.setenv(utils.SDEF_DIR_ENV, str(tmp_path))
    # the property's name, not the command's that ends in the same code
    assert utils.get_event_code_mapping()["Example App"] == {"wdgt": "widget", "spnr": "spin rate"}
    assert utils.load_package_sdefs()[0]["Example App"]["exmpspnr"]["name"] == "spin"
    # (the printer names terms from the tables read at import: codes here)
    script = parse('tell application "Example App" to get spin rate of widget 1\n')
    assert "spnr of wdgt 1" in script.to_source()
    assert [t.code for t in terms.lookup(["widget"], 0, "Example App")] == ["wdgt"]
    # a file added to the directory, or changed in it, is read by the next call
    (tmp_path / "Other App.sdef").write_text(
        '<dictionary><suite name="Other" code="othr"><class name="gadget" code="gdgt"/></suite></dictionary>')
    assert "Other App" in utils.load_package_sdefs()[0]
    assert [t.code for t in terms.lookup(["gadget"], 0, "Other App")] == ["gdgt"]
    (tmp_path / "Other App.sdef").write_text(
        '<dictionary><suite name="Other" code="othr"><class name="big gadget" code="bgdg"/></suite></dictionary>')
    assert utils.get_event_code_mapping()["Other App"] == {"bgdg": "big gadget"}
    assert [t.code for t in terms.lookup(["big", "gadget"], 0, "Other App")] == ["bgdg"]
    monkeypatch.delenv(utils.SDEF_DIR_ENV)
    assert "Example App" not in utils.get_event_code_mapping() and terms.app("Example App") is None


def test_event_handlers_print_as_event_handlers():
    """A parsed `on run` is the run handler when printed too, not a user
    handler called `run` (which is `on |run|()`)."""
    for source in ("on run argv\n\treturn argv\nend run", "on run {x}\n\treturn x\nend run",
                   "on idle\n\treturn 5\nend idle", "on open location theURL\n\treturn theURL\nend open location",
                   "on |run|()\n\treturn 1\nend |run|"):
        printed = parse(source).to_source()
        assert parse(printed) == parse(source), printed
    assert parse("on run argv\n\treturn argv\nend run").to_source().startswith("on run")
    assert parse("on run {x}\n\treturn x\nend run").to_source().startswith("on run {x}")
    assert parse("on |run|()\n\treturn 1\nend |run|").to_source().startswith("on |run|()")


def test_forms_the_compiler_stores_differently_than_written(tmp_path):
    """What the oracle checks on macOS, here on any OS."""
    from applescript_tools.emulator import emulate_file

    # a reference to a variable is stored as one to `my x`
    assert "a reference to (my L)" in parse("set L to {1, 2}\nset N to a reference to L").to_source()
    assert "(my " not in parse("set N to a reference to item 1 of L").to_source()
    # `me` is the node the decompiler gives for it, which is the one the emulator knows
    assert parse("set p to path to me").handlers[-1].body[0].value.arguments == [A.VariableRef("my")]
    # `as alias` is the class, though Standard Additions has a property `alias`
    script = parse('tell application "Finder"\n\tset d to desktop as alias\nend tell')
    assert script.handlers[-1].body[0].body[0].value.right == A.Keyword("alis")
    # a script object built in a handler keeps `parent` as a property; a top-level one has a parent
    source = ('script Base\n\ton hello()\n\t\treturn "hi"\n\tend hello\nend script\n'
              'on make_one()\n\tscript One\n\t\tproperty parent : Base\n\tend script\n\treturn One\nend make_one\n'
              'script Two\n\tproperty parent : Base\nend script\n'
              'set r to {make_one()\'s hello(), Two\'s hello()}\n')
    script = parse(source)
    one = next(h for h in script.handlers if getattr(h, "name", "") == "make_one").body[0]
    two = next(h for h in script.handlers if getattr(h, "name", "") == "Two")
    assert one.parent is None and [p.name for p in one.script.properties] == ["parent"]
    assert two.parent == "Base" and not two.script.properties
    src = tmp_path / "parents.applescript"
    src.write_text(source)
    assert emulate_file(str(src))["variables"]["globals"]["r"] == ["hi", "hi"]  # both inherit when emulated


def test_the_parser_reads_the_override_names():
    from applescript_tools.compiler import terms

    found = {t.kind: t.code for t in terms.lookup(["folder", "action"], 0, "System Events")}
    assert found == {"class": "foac", "prop": "foac"}
