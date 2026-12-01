# Decompiler

`osatool decompile` turns compiled AppleScript, including run-only scripts
whose source was stripped, back into source.

```shell
osatool decompile sample.scpt > sample.applescript
osatool decompile ~/Downloads/<sha256>.zip     # a VirusTotal/MalwareBazaar zip (password "infected"), read in memory
```

The output compiles, and recompiles to the same bytecode as the original:
the tests check this for every fixture ([testing.md](testing.md)). The
source goes to stdout and diagnostics to stderr, so `> x.applescript` writes
a script that compiles as is.

## Inputs

- **Compiled scripts:** `.scpt` files and `.scptd`/`.app` bundles (the
  script is `Contents/Resources/Scripts/main.scpt`).
- **Sample zips:** read in memory, never extracted. `--zip-password` sets a
  password other than `infected`; `--zip-file` picks the script when the zip
  holds several. AES-encrypted zips need `pyzipper`.
- **JXA:** a compiled JavaScript for Automation script (`osacompile -l
  JavaScript`, even with `-x`) stores its source as text, so it's printed as
  is. The AppleScript options don't apply.
- **Source text** in a zip is printed as it is.

## Options

| Option | Effect |
| --- | --- |
| `-v`, `--verbose` | header comments on stderr: the path, each handler's signature and the properties |
| `-c`, `--comments` | per-instruction comments in the output |
| `-d`, `--debug` | the disassembly while decompiling (implies `-v`) |
| `-f`, `--force` | keep decompiling the remaining handlers after an error |
| `--zip-password`, `--zip-file` | see [Inputs](#inputs) |
| `--analyzer` | deprecated, see [Analyzers](#analyzers-deprecated) |

Terms of applications the bundled dictionaries don't cover print as raw
codes (`«event abcdefgh»`); add the app's dictionary to get names
([scripting-dictionaries.md](scripting-dictionaries.md)). For obfuscated
scripts, decompile to read the code, and [emulate](emulator.md) to see what
it decodes to and does.

## How decompilation works

```
.scpt ──Loader──> object tree ──decompile_script──> AST ──AppleScriptPrinter──> source
       (disassembler)            (decompiler.py)          (ast.py)
```

1. **Load.** `applescript_tools.disassembler.engine.fasparser.Loader().load(path)`
   parses the file into nested Python lists and runtime objects. The result
   is the top-level script object; its last element is the script body.
2. **Decompile** (`decompiler.py`):
   - `decompile_script()` walks the script body:
     - a handler becomes a `Handler`;
     - another value becomes a `PropertyDecl`;
     - a script object becomes a `ScriptBlock`, decompiled recursively;
     - the `pimr` value becomes the `use` clauses.
   - The inner `decompile()` symbolically executes one handler's bytecode:
     - Push opcodes put expressions on a stack.
     - Operators and object specifiers build `BinaryOp`/`UnaryOp` nodes.
     - `StoreResult`, `Pop*`/`Pop*Variable` and branch ends turn the stack top
       into statements.
     - Block opcodes (`Tell`, `TestIf`, `ErrorHandler`, `Repeat*`, `Consider`,
       `BeginTimeout` and their ends or jump targets) open and close entries on
       a `block_stack`.
   - Assignments are tracked through `_var`, the pending target of the next
     statement, and `_pattern`, the pending targets of `set {a, b} to …`.
   - A statement that ends without `StoreResult` goes through
     `ending_statement()`. This happens to the last statement of a handler,
     branch or `try` body.
3. **Print** (`ast.py`). `AppleScriptPrinter` turns the AST into AppleScript:
   - Four-character codes become terms, using `EVENT_CODES` (AppleScript's
     own terminology, `data/core_aeut.json`) and the bundled `.sdef`
     dictionaries in `applescript_tools/data/` (`SDEFS`, `ENUMERATORS`).
   - `convert_literal()` maps loaded literal values to AST nodes.
JXA scripts skip all of this: `jxa.py` reads the source text straight out
of the file.

### Reconstructing the source

Run-only strips the syntax tree but keeps the bytecode, the literal table
and the variable names. The decompiler
rebuilds the source from those. The approach, and the write-up it follows,
are in the blog post
[Decompiling run-only AppleScripts](https://pberba.github.io/security/2025/12/14/decompiling-run-only-applescripts/).

The core idea is a **symbolic stack machine**. `decompile()` runs each
handler's bytecode the way the AppleScript VM would, but instead of
computing values it builds AST nodes:

- **Expressions.** A push puts a value on the stack; `PushLiteral` resolves
  it through the literal table. An operator pops its operands and pushes a
  node (`BinaryOp`, `UnaryOp`, `CommandCall`, …) rather than a result, so
  the whole expression is retained as a tree. Lists and records are built
  from their pushed elements and a count (`MakeVector`, `MakeRecord`).
- **Statements.** `StoreResult` ends a statement: if a `Pop*Variable` set
  the pending target just before it, the statement is a `SetStatement`,
  otherwise the top-of-stack expression stands on its own. The last
  statement of a handler or branch ends without `StoreResult`, handled by
  `ending_statement()`.
- **Blocks and control flow.** The structure of `if`/`else`, `repeat`,
  `try` and `tell` isn't stored, so it is recovered from jump and
  error-handler targets. Open blocks are tracked on a `block_stack` and
  closed when the instruction pointer reaches their end address. Because a
  `Jump` serves both loops (backward) and `if`/`else` (forward), the
  direction and the enclosing block decide which it is; `if`-`else if`-`else`
  is read as an `if` nested in the `else` branch.
- **Terminology.** Commands, parameter keywords, classes and enumerators
  are stored as four-character codes. The printer maps them back to readable
  terms with AppleScript's own terminology and the bundled scripting
  dictionaries (see [scripting-dictionaries.md](scripting-dictionaries.md)).

Control-flow recovery is the least certain part: when a decompiled script
recompiles to different bytecode, the mismatch is almost always here. See
[Debugging](testing.md#debugging) for how to find it.

## Analyzers (deprecated)

An analyzer was a hook for deobfuscating the decompiled output: a class
with `visit_<NodeClass>` methods that the printer calls instead of its own
(`--analyzer`, or `to_source(analyzer=…)` in the library). The two built-in
ones fold `ASCII character` strings (`NaiveStringAnalyzer`) and decrypt
OSAMiner's strings (`OSAMinerDecryptAnalyzer`).

They still work, but they're no longer the way to deobfuscate:
`osatool emulate` runs the script's own decoders, whatever they are, and
reports the decoded strings, commands and IOCs ([emulator.md](emulator.md)).
`--analyzer` prints a reminder of this.
