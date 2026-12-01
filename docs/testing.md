# Testing and debugging

## Tests

```shell
uv run --with pytest pytest            # everything
uv run --with pytest pytest -k c15     # tests whose id matches
```

pytest settings are in `pyproject.toml`:

- `testpaths = ["tests"]`;
- `pythonpath` adds the checkout, so nothing needs to be installed.

### `tests/test_roundtrip.py`: bytecode equivalence (macOS)

For each `tests/fixtures/*.applescript`:

1. compile it run-only: `osacompile -x`;
2. decompile it with `run_decompiler`;
3. recompile the decompiled source run-only, which must succeed;
4. compare both builds through `canonical_script()`:
   - per handler: code bytes, literals, local names, positional and labeled
     parameters, and name;
   - per script: member names and values, script objects and their parents.

The compiler does the normalising, so the test doesn't depend on output
formatting: equivalent spellings and extra parentheses compile identically.
The decompiled output does have to keep variable names, since run-only
files keep them.

**Scripts are never executed.** Fixtures may do anything, such as
`do shell script` or controlling apps, because they are only compiled.

Fixture groups:

| Prefix | Contents |
| --- | --- |
| `c01`–`c25` | one language feature each (if/else, repeat forms, try, considering, script objects, …) |
| `x01`–`x40` | regressions for specific decompiler bugs; `x22` is the demo script |
| `objc_use_*` | AppleScriptObjC (`use framework`, `current application's NSString`) |
| `e2e_*` | large realistic scripts (nested script objects, closures, ObjC, error handling); their run-only `.scpt` builds are checked in |

Markers: a fixture whose first lines are `-- test: …` gets per-fixture
options. `-- test: xfail <reason>` is a known gap. The xfail is strict, so the
test fails once the gap is fixed; remove the marker then.

Adding a fixture:

1. Write the script. It should exercise the bug and fail before the fix.
2. Format it with AppleScript's own formatter, so the fixture is what
   Script Editor would show:

   ```shell
   osacompile -o /tmp/f.scpt f.applescript && osadecompile /tmp/f.scpt > tests/fixtures/xNN_name.applescript
   ```

### `tests/test_ast_api.py`: library API (any OS)

[AEMonitor](https://github.com/pberba/AEMonitor) builds AST nodes directly
(`CommandCall`, `BinaryOp`, `Keyword`, …) and calls `.to_source()` to print
Apple Events as AppleScript. These tests pin that usage:

- constructor signatures;
- printed output;
- enum values (`BinaryOpKind.GET_INDEXED == 16`, …).

New enum members go at the end.

### `tests/test_jxa.py`: JXA extraction

- The checked-in run-only build `tests/fixtures/jxa/*.scpt` must yield its
  `.js` source (any OS).
- Fresh `.scpt` and `.scptd` builds, and the CLI output, are checked on macOS.

### `tests/test_loading.py`: scripts from memory and zips

Loading from bytes must give the same AST as loading the file, and
`osatool decompile` on an encrypted zip must print what it prints for
the script itself (compiled, JXA, or source text). Uses checked-in builds and
the `zip` command; no `osacompile`.

### `tests/test_emulator.py`: emulator (any OS)

Small scripts are compiled run-only, decompiled and emulated; the tests check
the trace, the report and the final variables. Nothing is executed.

- **Without `osacompile`** (Linux, Windows) the same scripts go through the
  [offline compiler](compiler.md) instead, so the tests run anywhere. On
  macOS, `EMULATOR_TESTS_OFFLINE=1` does the same; run both when changing
  the parser or the interpreter:

  ```shell
  EMULATOR_TESTS_OFFLINE=1 uv run --with pytest pytest tests/test_emulator.py
  ```

- **Models run strict** (`tests/conftest.py` sets
  `Emulator.STRICT_MODELS`): an unexpected error inside a model fails the
  test, where a normal run records a `model_error` and carries on. So does
  a node the printer can't print (`render.STRICT`), which a normal run
  shows as `<NodeName>`.
- **What a model may use of the interpreter** is pinned by a test: the
  public names (`render`, `fold`, `event`, `model_error`, `run_nested`, …),
  not its private ones.

### `tests/test_emulator_differential.py`: emulator vs AppleScript (opt-in)

```shell
RUN_OSASCRIPT=1 uv run --with pytest pytest tests/test_emulator_differential.py
```

This is the only test that runs AppleScript. Each case computes something
(text, numbers, lists, records, handlers, script objects, errors) and
returns it. `osascript -s s` and the emulator must return the same value, or
fail with the same error number. `tests/differential.py` checks every case
against a denylist (shell, applications, files, dialogs, nested scripts)
before compiling it. Add a case whenever the emulator's semantics change. To
find out what AppleScript really does, ask `osascript -s s -e 'return …'`
rather than the docs.

### The other test files

| File | Checks |
| --- | --- |
| `tests/test_compiler.py` | the [offline compiler](compiler.md) against `osacompile`: each fixture parsed offline gives the AST the decompiler gives for its compiled build (macOS), plus the forms the compiler stores differently than written (any OS) |
| `tests/test_osatool.py` | the `osatool` command and its subcommands, the `--json` levels of `osatool emulate`, and the old names: the old commands, `applescript_decompiler.*` imports, `python -m applescript_decompiler.decompiler` |
| `tests/test_loader.py` | the loader on object streams built in memory, which `osacompile` doesn't produce |
| `tests/test_literal_indices.py` | index operands read as unsigned 16-bit words, on a handler built in memory |
| `tests/test_literal_values.py` | literal values that can't be compiled here: Office enumerators whose code isn't text, styled text from old Script Editor files |

## Debugging

- `osatool decompile -d script.scpt` prints the disassembly while
  decompiling. `-c` adds per-instruction comments to the output.
- `osatool disassemble script.scpt` prints the disassembler's listing.
- The decompiled source goes to stdout; warnings go to stderr.
  `-v`/`--verbose` also prints header comments to stderr: the path, each
  handler's signature (`-- Function: name(args)`) and properties, which
  show how far decompiling got. `osatool decompile -v x.scpt >
  x.applescript` writes only the source; add `2> diag.txt` to keep the
  diagnostics.
- To find what a decompiled script gets wrong, recompile it with
  `osacompile -x`. Then compare the two disassemblies handler by handler;
  the first differing instruction is usually the bug.
- `-f`/`--force` keeps decompiling the remaining handlers after an error.
