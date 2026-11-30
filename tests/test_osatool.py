"""`osatool` and the names from before the rename to applescript-tools.
Uses the checked-in demo build; nothing is run."""

import json
import sys
from pathlib import Path

import pytest

from applescript_tools.cli import main

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo" / "demo_runonly.scpt"


def test_help_lists_the_commands(capsys):
    assert main(["--help"]) == 0
    out = capsys.readouterr().out
    assert all(name in out for name in ("decompile", "disassemble", "emulate"))
    assert main([]) == 2  # no command: the usage, and a failure status
    assert main(["frobnicate"]) == 2


def test_subcommands(capsys):
    main(["decompile", str(DEMO)])
    assert capsys.readouterr().out == (ROOT / "demo" / "demo_output.out").read_text()
    main(["disassemble", str(DEMO)])
    assert "=== data offset" in capsys.readouterr().out
    assert main(["emulate", str(DEMO), "-k", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "completed"


def test_emulate_json_follows_the_verbosity_of_the_text_report(tmp_path, capsys):
    """--json prints the status, the dropped files and the IOCs; -v adds the
    trace, -vv the rest. -o FILE always has the whole report."""
    src = tmp_path / "levels.applescript"
    src.write_text('do shell script "echo hi > /tmp/emu_levels.txt"\n')

    def printed(*options):
        assert main(["emulate", str(src), "--json", *options]) == 0
        return json.loads(capsys.readouterr().out)

    brief = printed("-o", str(tmp_path / "full.json"))
    assert list(brief) == ["status", "steps", "warnings", "dropped_files", "iocs"] and brief["warnings"] == []
    assert brief["iocs"]["shell_commands"] == ["echo hi > /tmp/emu_levels.txt"]
    dropped = brief["dropped_files"]
    assert [sorted(f) for f in dropped] == [["path", "sha256", "size", "type"]] and dropped[0]["size"] == 3
    trace = printed("-v")
    assert list(trace) == ["status", "steps", "warnings", "not_emulated", "events", "dropped_files", "iocs"]
    assert [e["kind"] for e in trace["events"]] == ["shell", "file_write"]
    assert trace["dropped_files"][0]["events"] == [trace["events"][1]["seq"]] and "text" not in trace["dropped_files"][0]
    everything = printed("-vv")
    full = json.loads((tmp_path / "full.json").read_text())
    assert everything == full and full["dropped_files"][0]["text"] == "hi\n"
    assert {"decoded_strings", "unanswered", "next_steps", "ioc_provenance", "iocs_defanged", "variables"} <= set(full)


def test_subcommand_help_names_osatool(capsys):
    with pytest.raises(SystemExit):
        main(["emulate", "--help"])
    assert capsys.readouterr().out.startswith("usage: osatool emulate")


def test_old_import_names_are_the_same_modules():
    import applescript_decompiler
    import applescript_decompiler.ast as old_ast
    import applescript_tools.ast as new_ast
    from applescript_decompiler.decompiler import decompile_script
    from applescript_decompiler.emulator.core.values import Unknown

    import applescript_tools.decompiler
    import applescript_tools.emulator.core.values

    assert old_ast is new_ast and old_ast.Script is new_ast.Script
    assert decompile_script is applescript_tools.decompiler.decompile_script
    assert Unknown is applescript_tools.emulator.core.values.Unknown
    assert applescript_decompiler.OSAMinerDecryptAnalyzer is applescript_tools.OSAMinerDecryptAnalyzer
    # what AEMonitor does: build nodes with the old name and print them
    node = old_ast.CommandCall(command_name="sysodlog", arguments=[old_ast.StringLiteral(value="hi")])
    assert node.to_source() == '(display dialog "hi")'  # an expression: parenthesised


def test_old_module_names_run_with_python_m_and_keep_their_package_data():
    import subprocess
    from importlib import resources

    for module in ("applescript_decompiler.decompiler", "applescript_decompiler.emulator"):
        out = subprocess.run([sys.executable, "-m", module, "--help"], cwd=ROOT, capture_output=True, text=True)
        assert out.returncode == 0 and out.stdout.startswith("usage: "), out.stderr
    import applescript_decompiler.data  # noqa: F401
    import applescript_decompiler.utils
    import applescript_tools.utils

    # the module keeps its own spec, which is what finds its files
    assert applescript_tools.utils.__spec__.name == "applescript_tools.utils"
    assert any(f.name == "Finder.sdef" for f in resources.files("applescript_tools.data").iterdir())
    assert any(f.name == "Finder.sdef" for f in resources.files("applescript_decompiler.data").iterdir())


def test_old_commands_are_installed():
    scripts = (ROOT / "pyproject.toml").read_text()
    for name in ("osatool", "applescript_decompile", "applescript_disassemble", "applescript_emulate"):
        assert f"\n{name} = " in scripts
