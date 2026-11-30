# Development

## Setup

The project is one Python package, `applescript_tools` (distribution
`applescript-tools`), with one command, `osatool`:

| Part | Directory | Command |
| --- | --- | --- |
| decompiler, AST, printer | `applescript_tools/` (`decompiler.py`, `ast.py`) | `osatool decompile` |
| disassembler, FAS loader | `applescript_tools/disassembler/` | `osatool disassemble` |
| emulator | `applescript_tools/emulator/` | `osatool emulate` |
| offline compiler | `applescript_tools/compiler/` | (used by the emulator) |

The disassembler is a vendored copy of
[Jinmo/applescript-disassembler](https://github.com/Jinmo/applescript-disassembler)
with bug fixes (see its `CHANGELOG.md`). `applescript_decompiler/` only
aliases the old import name to the new modules.

```shell
# uv
uv run osatool decompile path/to/script.scpt
uv run --with pytest pytest

# pip
pip install -e . pytest
osatool decompile path/to/script.scpt
python -m pytest
```

Requirements:

- Python 3.10 or later.
- macOS for anything that compiles AppleScript (`osacompile`, `osadecompile`),
  which includes most of the tests.
- Decompiling an existing file works on any OS.

## Releasing

The package is published on PyPI as `applescript-tools`. The wheel has the
package and its data (`data/*.sdef`, `data/*.json`, the fake Mac's TOML);
the source distribution is the whole project (`MANIFEST.in`).

1. Set `version` in `pyproject.toml`, and date the release's section in
   `CHANGELOG.md`.
2. Run the tests on macOS, so that the ones that compile AppleScript run:
   `uv run --with pytest pytest`.
3. Build, check, and try the wheel in a clean environment:

   ```shell
   rm -rf dist && uv build
   uvx twine check dist/*
   uv venv /tmp/osatool-try && uv pip install --python /tmp/osatool-try/bin/python dist/*.whl
   /tmp/osatool-try/bin/osatool emulate demo/demo_runonly.scpt -k
   ```

4. Tag the release and upload it (`uv publish` takes a PyPI API token from
   `--token` or `UV_PUBLISH_TOKEN`):

   ```shell
   git tag v3.0.0 && git push origin v3.0.0
   uv publish
   ```

## Documentation

| Tool | Document | Covers |
| --- | --- | --- |
| emulator | [emulator.md](emulator.md) | triaging with `osatool emulate`: the report, getting further, inputs, options |
| | [answers-file.md](answers-file.md) | answering what the emulator can't, and changing the fake Mac |
| | [brute-force.md](brute-force.md) | `--brute-force`: how both sides of `if`s are explored, which run is reported, and how to read it |
| | [emulation-model.md](emulation-model.md) | what the emulator models, its limits, where each IOC comes from, and the code layout |
| decompiler | [decompiler.md](decompiler.md) | `osatool decompile`, and how decompilation works: load, decompile, print |
| | [scripting-dictionaries.md](scripting-dictionaries.md) | adding your own `.sdef` so an app's terms resolve |
| disassembler | [disassembler.md](disassembler.md) | `osatool disassemble` and its listing |
| compiler | [compiler.md](compiler.md) | the offline compiler: AppleScript source → the AST, without `osacompile` |
| library | [library-usage.md](library-usage.md) | using `applescript_tools` from Python, and keeping the AST API stable |
| development | [testing.md](testing.md) | the test suite, fixtures, and debugging a wrong decompilation |
