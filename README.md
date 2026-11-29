# AppleScript Decompiler

Tools for analysing AppleScript malware, including run-only scripts, without
a Mac VM:

- **`applescript_decompile`** turns compiled, run-only `.scpt` files back into
  source. It's built on top of
  [Jinmo/applescript-disassembler](https://github.com/Jinmo/applescript-disassembler);
  see the [blog post](https://pberba.github.io/security/2025/12/14/decompiling-run-only-applescripts/)
  for how it works.
- **`applescript_emulate`** triages a sample: it emulates the script with a
  fake Mac and reports the commands it runs, what it downloads and uploads,
  the files it reads and drops, and the IOCs. Nothing is executed.
- **An offline compiler** (`applescript_decompiler.compiler`) parses
  AppleScript source into the same AST, so source text and compiled
  scripts are handled alike, on any OS.

## Installation

```shell
pip install git+https://github.com/pberba/applescript-decompiler
```

or, from a checkout, with uv:

```shell
git clone https://github.com/pberba/applescript-decompiler
cd applescript-decompiler
uv sync
uv run applescript_emulate --help
```

## Triage a sample

```shell
applescript_emulate ~/Downloads/<sha256>.zip   # a VirusTotal/MalwareBazaar zip (password "infected"), read in memory
```

The report ends with the IOCs (each tagged with where it came from: the
script, or a value of the fake Mac), the questions nothing answered, and
the next steps for this sample. Typically:

```shell
applescript_emulate sample.zip --brute-force --assume-files   # past anti-VM checks, into a stealer's target list
applescript_emulate sample.zip --answers a.toml --update-answers   # unanswered questions go in a.toml as "?"…
# …replace the ones you know, and run it again
applescript_emulate sample.zip -i                             # or answer on the terminal
```

See [docs/emulator.md](docs/emulator.md).

## Decompile a script

```shell
applescript_decompile sample.scpt > sample.applescript
applescript_decompile ~/Downloads/<sha256>.zip     # a VirusTotal/MalwareBazaar zip, read in memory
```

```
usage: applescript_decompile [-h] [--zip-password ZIP_PASSWORD] [--zip-file PATH]
                             [-c] [-f] [-d] [-v] [--analyzer ANALYZER] scpt

positional arguments:
  scpt                 Path to a compiled .scpt file (AppleScript or JXA), a .scptd/.app bundle,
                       or a zip holding one (e.g. from VirusTotal or MalwareBazaar, read in memory)

options:
  --zip-password ZIP_PASSWORD
                       Password of an encrypted zip (default 'infected'); AES zips need pyzipper
  --zip-file PATH      The script inside a zip, when it holds several
  -c, --comments       Include comments in the decompiled output
  -f, --force          Ignore errors and keep decompiling the remaining handlers
  -d, --debug          Prints out the disassembled code while decompiling (implies -v)
  -v, --verbose        Print header comments (path, handler signatures, properties) to stderr
  --analyzer ANALYZER  Dotted path to analyzer class like applescript_decompiler.OSAMinerDecryptAnalyzer,
                       applescript_decompiler.NaiveStringAnalyzer, or local.MyAnalyzer (for a file in local.py)
```

The output compiles, and recompiles to the same bytecode as the original.

**JXA:** a compiled JavaScript for Automation script (`osacompile -l
JavaScript`, even with `-x`) stores its source as text, so it's printed as
is. The AppleScript options don't apply. `.scptd` and `.app` bundles work for
both languages.

### Demo

```shell
osacompile -x -o demo/demo_runonly.scpt demo/demo_source.applescript   # compile run-only
osadecompile demo/demo_runonly.scpt                                    # errOSASourceNotAvailable (-1756)
applescript_decompile demo/demo_runonly.scpt > demo/demo_output.out
applescript_emulate demo/demo_runonly.scpt -k
```

## Documentation

| Document | Covers |
| --- | --- |
| [emulator.md](docs/emulator.md) | triaging with `applescript_emulate`: the report, getting further, inputs, options |
| [answers-file.md](docs/answers-file.md) | answering what the emulator can't, and changing the fake Mac |
| [emulation-model.md](docs/emulation-model.md) | what the emulator models (paths, shell, network, apps, ObjC), its limits, and where each IOC comes from |
| [compiler.md](docs/compiler.md) | the offline compiler |
| [how-it-works.md](docs/how-it-works.md) | how the decompiler rebuilds source from bytecode |
| [library-usage.md](docs/library-usage.md), [analyzers.md](docs/analyzers.md), [scripting-dictionaries.md](docs/scripting-dictionaries.md) | using the package as a library, rewriting its output, adding app dictionaries |
| [development.md](docs/development.md), [testing.md](docs/testing.md) | setup, the test suite and fixtures |
