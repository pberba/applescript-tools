# Emulator

`applescript_emulate` triages AppleScript malware without a Mac VM. It reads
a sample (compiled, run-only, source text, or a VirusTotal zip), walks its
AST, and reports what it would do: the commands it runs, what it downloads
and uploads, the files it reads and drops, and the IOCs.

Nothing reaches the system:

- `do shell script` never starts a shell: a mini shell in Python evaluates
  what it can (decoding, variables, pipes) and runs no program;
- downloads are never fetched, dialogs never shown, Apple events never sent;
- files are read from and written to an in-memory disk.

Whenever the script asks its environment for something, the answer comes
from a fake Mac, from you, or stays unknown, and the report says which.
How each part of the Mac is modelled is in
[emulation-model.md](emulation-model.md); the answers file is in
[answers-file.md](answers-file.md).

## Quick start

```shell
applescript_emulate ~/Downloads/<sha256>.zip     # a VirusTotal/MalwareBazaar zip, password "infected"
applescript_emulate sample.scpt                  # compiled or run-only
applescript_emulate sample.applescript           # source text
```

The text report has the trace first and the summary last, so the summary is
what's on the terminal when it finishes:

| Section | What |
| --- | --- |
| Trace | every event in order: shell commands (with what they decoded to), downloads, file reads and writes, Apple events, ObjC calls, assumptions |
| Decoded strings | text the script computed, i.e. its deobfuscated strings |
| Dropped files | files it created, with sha256, type and a peek at the content |
| Brute force | with `--brute-force`: the runs, and IOCs only other paths reached |
| IOCs | URLs, domains, IPs, files written, read, executed and probed, apps, each with where it came from |
| Unanswered | questions nothing answered: commands, URLs, files, conditions |
| Next steps | the options that would get this sample further |

The **origin** after each IOC tells what the script itself produced from
what the emulator supplied:

| Origin | Meaning |
| --- | --- |
| `script` | from the script's own literals and logic |
| `profile: <field>` | contains a value of the fake Mac, e.g. the hostname or serial in a C2 URL |
| `answers`, `interactive` | contains one of your replies |
| `assumed` | reached through an `--assume-files` placeholder |
| `emulator: random`, `emulator: uuid` | contains a value the emulator made up |
| `forced` | only on a branch `--brute-force` flipped: possible, not observed |

Paths are shown in a generic form: `~` for the fake home folder,
`{random}` for invented values. See
[Reading the IOCs](emulation-model.md#reading-the-iocs).

`--json` prints the whole report as JSON (`-o FILE` writes it alongside the
text), and `--dump-dir DIR` saves the dropped files and nested scripts.

## Getting further

A plain run is faithful: every IOC it shows is one the script reaches on a
stock Mac. When a sample stops early, the *Next steps* section says why and
what to try.

### Exploration options

| Option | Use when | Cost |
| --- | --- | --- |
| `--brute-force` | conditions were unknown, or an anti-VM, geo or sandbox check ended the script | runs up to 40 times (seconds); IOCs only seen this way are `forced` |
| `--assume-files` | the script looks for files and folders the fake disk doesn't have (a stealer's target list) | those paths exist with unknown content; IOCs through them are `assumed` |
| `-k` | it stopped at an error nothing caught | goes on past it, though the real script would stop |

They combine: `--brute-force --assume-files -k` gets the most out of a
stealer, with every IOC tagged by how it was reached.

**How brute force searches.** It runs normally, then tries flipping each
`if` the best run evaluated, one at a time, keeps the deepest run (the most
distinct IOCs, then events, then steps), and repeats from it until no single
flip helps or `--max-runs` (default 40) is spent. A decision is keyed by
its condition's text and how many times it was reached, so loops and nested
scripts work. Every run starts from the same answers and a fresh disk. The
report is the deepest run, with its flipped branches as `forced_branch`
events, plus the IOCs every other run found.

### Answering the questions

```shell
applescript_emulate sample.zip --answers answers.toml --update-answers
# replace the "?" values you know: a command's output, a download's body, a file's text
applescript_emulate sample.zip --answers answers.toml --update-answers   # again
```

`--update-answers` adds the questions nothing answered to the answers file
(creating it), each with the value `"?"`, which means not answered yet.
Each run gets further, and its new questions are added to the same file.
The answers file can also change the fake Mac (user, hostname, hardware, the
files on its disk). See [answers-file.md](answers-file.md).

### Answering interactively

```shell
applescript_emulate sample.zip -i                     # shell commands, downloads, unknown ifs
applescript_emulate sample.zip --ask all              # also dialogs and app properties
applescript_emulate sample.zip --ask all-conditionals # every if, also the ones it can evaluate
```

`-i` stops at each question nothing else answers, after printing the trace
since the last prompt, so you can see what led to it:

```
[shell] sysctl -n hw.model
    in decoded script: vm=0; hw=$(sysctl -n hw.model 2>/dev/null); …
  reply (Enter = 'Mac14,2', ? = unknown, !… = fails, Ctrl-D = stop):
```

| Input | Effect |
| --- | --- |
| Enter | the pre-filled default, with its exit status: the fake Mac's answer for recon commands and IP lookups, the branch the emulator would take for a condition, the default answer or button for a dialog, otherwise empty |
| any text | that reply (`\n` for a newline), reused whenever the same question comes up |
| `!` or `!text` | (shell) the command fails with exit status 1, e.g. a `pgrep` that finds nothing |
| `t` / `f` | (conditions) the then or else branch |
| `?` | leave the value unknown |
| Ctrl-D or Ctrl-C | stop, and print the summary so far |

`--ask` sets what is asked, comma-separated: `shell`, `url`, `dialog`,
`app`, `all-conditionals`, or `all`. The default is `shell,url`; unknown
conditions are always asked. With `--answers FILE --update-answers`, what
you type is saved in that file, so the next run replays it.
`-i` is ignored with `--brute-force`, which runs many times.

## Inputs

- **Compiled scripts:** `.scpt` (run-only or not), `.scptd` and `.app`
  bundles, decompiled.
- **AppleScript source:** `.applescript` files and `#!/usr/bin/osascript`
  scripts, parsed with the [offline compiler](compiler.md). The text may be
  UTF-8, UTF-16 or MacRoman. A line it can't parse (for example the terms of
  an app with no bundled dictionary) is skipped, listed in a
  `parse_skipped` event, and the rest is emulated.
- **Shell scripts** (`#!/bin/sh`, `bash`, `zsh`): run through the mini
  shell, including the AppleScript they pass to `osascript`.
- **Nested scripts:** `run script "…"`, `osascript -e`, NSAppleScript
  source, `load script` and `«data scpt…»` are parsed or decompiled and
  emulated in place.
- **Scripts with no run handler** (folder actions, droplets, AppleScript
  Studio apps): each event handler is emulated in turn, with unknown
  parameters. `--entry` starts from one handler instead.
- **JXA** is not emulated; `applescript_decompile` prints its source.

### Zips

Samples from VirusTotal and MalwareBazaar come as zips encrypted with the
password `infected`. Pass the zip itself: it's read in memory, and the
sample never touches the disk.

- The script is found by its contents, or as a bundle's `main.scpt`.
  `--zip-file` picks one when the zip holds several.
- The other members are on the fake disk as if the zip had been extracted
  into `~/Downloads/<zip name>/`, so `load script` and `path to resource`
  find them.
- `--zip-password` sets another password. AES-encrypted zips
  (MalwareBazaar's) need `pyzipper`: `uv run --with pyzipper
  applescript_emulate sample.zip`, or the `zip` extra.

### Exact compilation with osacompile

The offline compiler is an approximation of Apple's. It's checked against
`osacompile` ([compiler.md](compiler.md#accuracy)), but it has known gaps,
and it can't resolve the terms of an app it has no `.sdef` for. When you
need to be sure the AST is exactly what AppleScript would build, compile the
source with `osacompile` yourself and emulate the compiled script:

```shell
osacompile -o /tmp/sample.scpt sample.applescript
applescript_emulate /tmp/sample.scpt
```

For a nested script, take its source from the report (`nested_scripts`, or
`--dump-dir`), compile it the same way, and emulate it on its own.

`osacompile` doesn't run the script, but it isn't free of side effects. To
compile `tell application "X"` it loads X's scripting dictionary:

- **Static dictionary** (`OSAScriptingDefinition` in the app's `Info.plist`):
  read from disk, nothing launches. Finder, System Events, Terminal, Safari,
  Mail and most modern apps work this way.
- **Dynamic dictionary**, or none declared: the app is **launched** so it can
  be asked for its dictionary.
- **App not installed:** the compiler shows a "Where is X?" dialog, or fails.

So check which applications the source names before compiling it, and
compile samples on an analysis machine, not your own. The emulator never
calls `osacompile` itself.

## Options

| Group | Option | Effect |
| --- | --- | --- |
| input | `--zip-password PW`, `--zip-file PATH` | see [Zips](#zips) |
| answers | `-a`, `--answers FILE` | an answers file (`.toml` or `.json`) |
| | `--update-answers` | add the unanswered questions to the `--answers` file (created if missing) with the value `"?"`, and save replies typed with `-i` |
| | `-i`, `--interactive` | ask on the terminal ([Answering interactively](#answering-interactively)) |
| | `--ask KINDS` | what `-i` asks about; implies `-i` |
| | `--print-defaults` | print the fake Mac (`default_mac.toml`) and exit |
| exploration | `--brute-force`, `--assume-files`, `-k` | see [Exploration options](#exploration-options) |
| output | `--json`, `-o FILE`, `--dump-dir DIR` | the JSON report, on stdout or in a file; dropped files and nested scripts in a folder |
| | `--defang iocs\|all\|none` | defang URLs, domains and IPs (`hxxps://x[.]example`) in the IOC section (default), everywhere (for pasting into tickets), or nowhere. JSON keeps raw values and adds `iocs_defanged` |
| | `-v` | every trace event, with the calling handler |
| advanced | `--entry HANDLER` | start from a user handler, or `open`, `idle`, `quit` |
| | `--no-defaults` | don't answer recon commands and IP lookups from the fake Mac: make them questions |
| | `--max-steps N` | statement budget (default 200000), so endless loops stop |
| | `--max-runs N` | run budget for `--brute-force` (default 40) |

The exit status is 0 when the script completed, 1 otherwise.

## JSON report

| Key | Contents |
| --- | --- |
| `status` | `completed`, `error` (an AppleScript error nothing caught), `stopped: …` (a step or recursion limit, or you stopped it) or `emulator_error` |
| `events` | the trace. Each event has `seq`, `kind`, the handler stack and the statement (`source`) that caused it. Shell events add `decoded` (scripts fed to sh/bash/zsh) and `expanded` (each command after expansion); network events add `method`, `headers`, `data`, `form`, `user_agent` |
| `iocs` | `urls`, `domains`, `ips`, `shell_commands`, `apps`, `files_written`, `files_read` (also copy sources and attempted reads of missing files), `files_executed`, `paths_probed` (folders listed and paths checked), `dropped_sha256`. Raw values |
| `iocs_defanged` | the URLs, domains and IPs, defanged |
| `ioc_provenance` | for each IOC: its generic form and where it came from |
| `next_steps` | the hints at the end of the text report |
| `brute_force` | with `--brute-force`: the runs, the flips of the deepest one, and IOCs and questions of every explored path |
| `dropped_files` | files the script created or changed, with content, `sha256` and a type from the magic bytes |
| `decoded_strings` | text the script computed, not literals |
| `nested_scripts` | the source of scripts reached through `run script`, `load script` and `osascript` |
| `unanswered` | questions nothing answered (what `--update-answers` adds to the answers file) |
| `variables` | final values of the run handler's variables, globals and properties |

Event kinds include `shell`, `network`, `dialog`, `apple_event`,
`keystroke`, `file_read`, `file_write`, `file_copy`, `file_check`,
`list_folder`, `execute`, `objc_call`, `perform_selector`, `run_script`,
`event_handler`, `assumption`, `forced_branch`, `loop_cut` and
`uncaught_error`.

## Library use

```python
from applescript_decompiler.emulator import Emulator, emulate_file, load_answers

report = emulate_file("sample.zip", answers=load_answers("answers.toml"), brute_force=True)
for event in report["events"]:
    print(event["kind"], event.get("command"))
```

`emulate_file` takes the same options as the command line, as keyword
arguments (`assume_files`, `keep_going`, `max_steps`, …).
`Emulator(...).run(script_ast)` emulates a `Script` from `decompile_script()`
or the offline compiler, and `emu.report()` builds the report. Values the
emulator couldn't compute are `values.Unknown` placeholders
(`applescript_decompiler.emulator.core.values`); text containing one is a
`values.SymText`, and an app object it couldn't `get` is a
`values.Specifier`. `values.is_unknown` is true for all three. How the code
is laid out, and how to add a model, is in
[emulation-model.md](emulation-model.md#code-layout).
