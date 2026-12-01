# AGENTS.md

applescript-tools: tools for analysing AppleScript, written in Python, with
one command, `osatool`:

- `osatool decompile`: run-only (compiled, source-stripped) `.scpt` back to
  source; JXA scripts keep their source, which is extracted;
- `osatool disassemble`: the bytecode;
- `osatool emulate`: runs a script with a fake Mac and reports what it does,
  nothing executed;
- an offline compiler: source text to the same AST, without `osacompile`.

More detail:

- [docs/development.md](docs/development.md): setup and an index to the rest
  of the docs, by tool (emulator, decompiler, disassembler, compiler,
  library, testing).

## Layout

```
applescript_tools/             everything (distribution: applescript-tools)
  cli.py                       `osatool` and its subcommands
  decompiler.py                bytecode -> AST, CLI (`osatool decompile`)
  ast.py                       AST nodes, AppleScript printer, literal conversion
  analyzer.py                  optional printer overrides (deobfuscation helpers)
  jxa.py                       JXA detection/extraction, .scptd/.app bundle paths
  loading.py                   scripts from bytes and sample zips (shared by
                               the three commands)
  utils.py                     loads the terminology in data/
  compiler/                    offline compiler: source text -> the same AST,
                               no osacompile (docs/compiler.md)
  emulator/                    `osatool emulate`: runs the AST with fake
                               answers, nothing executed (docs/emulator.md)
    core/                      the AppleScript language only: interpreter,
                               operators, values
    mac/                       the fake Mac every model shares: disk, clock,
                               clipboard, network, answers, default_mac.toml
    models/                    what scripts talk to: standard_additions.py,
                               shell/ (do shell script), apps/ (tell
                               application: one class per app, a router and a
                               generic fallback), objc/ (AppleScriptObjC)
    analysis/                  the report, IOC origins, brute force
  data/                        all terminology: *.sdef (app dictionaries),
                               core_aeut.json (AppleScript's own terms),
                               term_overrides.json (names neither gives)
  disassembler/                vendored Jinmo/applescript-disassembler: FAS
                               loader, opcode table, `osatool disassemble`
                               (own CHANGELOG.md)
applescript_decompiler/        the old import name: an alias of applescript_tools
tests/                         pytest suite; fixtures in tests/fixtures
demo/                          demo source, its run-only build, decompiled output
```

## Setup and commands

Python 3.10+. Most tests and anything that compiles AppleScript need macOS
(`osacompile`, `osadecompile`).

```shell
uv run --with pytest pytest                      # all tests
uv run --with pytest pytest -k x24               # one fixture
uv run osatool decompile demo/demo_runonly.scpt
```

Without uv: `pip install -e . pytest`. pytest needs no install:
`pyproject.toml` puts the checkout on `sys.path`.

## Tests

- `tests/test_roundtrip.py` (macOS): each `tests/fixtures/*.applescript` is
  compiled run-only, decompiled, recompiled, and compared **as bytecode**
  (code bytes, literals, local names, parameters, properties) with the
  original. Comments, whitespace and parentheses don't matter; a wrong
  operator, a lost statement or a renamed variable does.
- **Never run fixtures or decompiled scripts.** Fixtures may have side
  effects; the tests only compile. The one exception is opt-in:
  `tests/test_emulator_differential.py` runs small pure-computation scripts
  with osascript (only with `RUN_OSASCRIPT=1`) to check the emulator against
  real AppleScript; `tests/differential.py` refuses any case that could reach
  outside the process.
- **No malware-like content in tests, fixtures or docs**, not even inert or
  encoded: EDR on the machine of anyone who clones or tests the repo could
  flag it. Test obfuscation techniques (ciphers, `character id`, text item
  delimiters, decoder handlers, `run script` stages) with harmless payloads
  (`echo`, `/tmp` paths, `.invalid` URLs). No password prompts, credential or
  keychain access, uploads, download-and-run, persistence or sandbox checks.
  Keep real samples outside the repo.
- `tests/test_ast_api.py`: the AST is used as a library
  ([AEMonitor](https://github.com/pberba/AEMonitor) builds nodes and calls
  `.to_source()`). Keep that API and its printed output stable.
- `tests/test_jxa.py`: JXA extraction from checked-in and fresh builds.

Every decompiler fix gets a fixture that fails without it. Format new
fixtures with AppleScript's own formatter:

```shell
osacompile -o /tmp/f.scpt f.applescript && osadecompile /tmp/f.scpt > tests/fixtures/f.applescript
```

A known, not yet fixed gap is marked with a first line
`-- test: xfail <reason>`. It is strict, so remove the marker once the gap
is fixed.

## Conventions

- **Keep changes minimal.** Fix bugs as small patches on the existing code
  structure. Don't reorganise or rewrite functions unless the fix needs it.
  Make one commit per fix, with its fixture.
- **Keep enum values stable.** Add new `BinaryOpKind`/`UnaryOpKind` members at
  the end; their values appear in node reprs used by library users.
- **Disassembler changes** go in `applescript_tools/disassembler/CHANGELOG.md`.
- **Keep the old names working.** `applescript_decompiler.*` and the
  `applescript_decompile`, `applescript_disassemble`, `applescript_emulate`
  commands are aliases
  (`applescript_tools/_compat.py`, `pyproject.toml`); library users rely on
  them.
- **Regenerate the demo** after output changes:
  `osatool decompile demo/demo_runonly.scpt > demo/demo_output.out`.
  The output must still recompile to the original bytecode.
- **Print valid AppleScript.** The output must compile. Bar identifiers that
  clash with terms (`|name|`, `|count|`) and parenthesise where AppleScript's
  parser would bind differently.
