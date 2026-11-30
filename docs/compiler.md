# Offline compiler

`applescript_tools.compiler` parses AppleScript **source text** into the
same AST that `decompile_script()` builds from compiled bytecode. Anything
that works on the AST (the emulator, IOC extraction, hashing) then works the
same on plain-text and compiled scripts.

It doesn't use `osacompile`, so it runs on any OS. It also never loads an
application's dictionary, so it never launches an app or prompts for a
missing one. Compiling with `osacompile` can do both (see
[emulator.md](emulator.md#exact-compilation-with-osacompile)).

It is an approximation of Apple's compiler: close, and checked against it
(see [Accuracy](#accuracy)), but not exact. When the exact result matters,
compile with `osacompile` and decompile the result instead.

```python
from applescript_tools.compiler import parse, parse_lenient, ParseError

script = parse(source)                      # an applescript_tools.ast.Script
print(script.to_source())                   # printed like decompiled output

script, unparsed = parse_lenient(source)    # skip lines it can't read
for line, text, error in unparsed:
    ...
```

## How terms are resolved

Words become Apple event codes the way the compiler does it, by looking them
up in dictionaries, longest match first:

1. **The `tell` target's dictionary:** the `.sdef` for that app in
   `applescript_tools/data/` or in an `APPLESCRIPT_DECOMPILER_SDEF_DIR`
   directory, with the names `term_overrides.json` adds: the files the
   decompiler prints terms from (see
   [scripting-dictionaries.md](scripting-dictionaries.md); add a dictionary
   there for an app that's missing).
2. **Standard Additions** (`data/StandardAdditions.sdef`).
3. **AppleScript's core terminology:** `data/core_aeut.json`,
   extracted from the `aeut` resource of `AppleScript.component`.

A term the tell target's app defines but that has no bundled `.sdef` stays an
identifier. The real compiler would have looked it up in the app's own
dictionary.

## Files

| File | What |
| --- | --- |
| `compiler/lexer.py` | tokenizer: strings, `«raw codes»`, `\|barred\|` identifiers, comments, `¬` continuations, `'s` |
| `compiler/terms.py` | name → code tables from the sources above, and the handler prepositions (`on f from a thru b`) |
| `compiler/parser.py` | recursive-descent parser that builds `applescript_tools.ast` nodes |
| `data/core_aeut.json` | AppleScript's core terminology (in the package's shared `data/` folder) |

## Accuracy

The parser is checked against `osacompile` itself.
`tests/test_compiler.py` compiles every fixture with `osacompile -x`,
decompiles it, and requires the parser to produce the same AST, statement
by statement. Jump positions are ignored, and so are `global` lines: a
compiled script doesn't keep them, so the decompiler rebuilds only the ones
it needs, where it needs them, and the parser keeps them as written. Known
differences are listed in the test as strict expected failures (`KNOWN`);
today there are none, and all 80 files match. The test needs macOS; parsing
itself doesn't.

## Used by

- **`osatool emulate`** emulates source text directly
  (`.applescript`, `#!/usr/bin/osascript` files, text members of a zip). It
  also emulates nested `run script "…"`, `osascript -e` and NSAppleScript
  source without `osacompile`. It never calls `osacompile`; to emulate the
  exact compiled form, compile the source yourself and pass the `.scpt`.
