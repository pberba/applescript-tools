"""applescript_decompiler.loading, shared by the decompiler and the emulator:
scripts from memory and from encrypted sample zips. Uses checked-in builds
only (no osacompile), and never runs a script."""

import contextlib
import io
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from applescript_decompiler import loading

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo" / "demo_runonly.scpt"
JXA = sorted((ROOT / "tests" / "fixtures" / "jxa").glob("*.js"))[0]


def _zip(tmp_path, password, *members):
    """A zip encrypted the standard way (as `zip -P` does)."""
    if not shutil.which("zip"):
        pytest.skip("needs the zip command")
    for name, data in members:
        dst = tmp_path / "content" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
    out = tmp_path / "sample.zip"
    subprocess.run(["zip", "-q", "-r", "-P", password, str(out), "."], cwd=tmp_path / "content", check=True)
    return out


def _decompile(*argv):
    """stdout of applescript_decompile."""
    from applescript_decompiler.decompiler import cli

    out, saved = io.StringIO(), sys.argv
    sys.argv = ["applescript_decompile", *map(str, argv)]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli()
    finally:
        sys.argv = saved
    return out.getvalue()


def test_bytes_load_like_files():
    from jinmo_applescript_disassembler.engine.fasparser import Loader
    from applescript_decompiler.decompiler import decompile_script

    with contextlib.redirect_stderr(io.StringIO()):
        from_file = decompile_script(Loader().load(str(DEMO))[-1], []).to_source()
    assert loading.decompile_bytes(DEMO.read_bytes()).to_source() == from_file


def test_read_zip_picks_the_script(tmp_path):
    z = _zip(tmp_path, "infected", ("Demo.app/Contents/Resources/Scripts/main.scpt", DEMO.read_bytes()),
             ("Demo.app/Contents/Resources/notes.txt", b"hello"))
    sample = loading.read_zip(str(z))
    assert sample.member.endswith("main.scpt") and loading.is_compiled(sample.data)
    assert sample.files["Demo.app/Contents/Resources/notes.txt"] == b"hello"
    with pytest.raises(SystemExit, match="cannot decrypt"):
        loading.read_zip(str(z), password="wrong")


def test_decompile_a_zip(tmp_path):
    z = _zip(tmp_path, "infected", ("sample.scpt", DEMO.read_bytes()))
    assert _decompile(z) == _decompile(DEMO)


def test_decompile_a_zip_with_several_scripts(tmp_path):
    z = _zip(tmp_path, "secret", ("a.scpt", DEMO.read_bytes()), ("b.scpt", JXA.with_suffix(".scpt").read_bytes()))
    with pytest.raises(SystemExit, match="--zip-file"):
        _decompile(z, "--zip-password", "secret")
    assert _decompile(z, "--zip-password", "secret", "--zip-file", "b.scpt") == JXA.read_text() + "\n"


def test_decompile_a_zipped_source_text(tmp_path):
    z = _zip(tmp_path, "infected", ("sample.applescript", b'display dialog "hi"\n'))
    assert _decompile(z) == 'display dialog "hi"\n'
