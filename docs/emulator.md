# Emulator

`osatool emulate` triages AppleScript malware without a Mac VM. It reads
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
osatool emulate ~/Downloads/<sha256>.zip     # a VirusTotal/MalwareBazaar zip, password "infected"
osatool emulate sample.scpt                  # compiled or run-only
osatool emulate sample.applescript           # source text
```

The IOCs come last, so they are what's on the terminal when it finishes
(with `-vv`, only the unanswered questions and the next steps follow). By
default the text report has two sections:

| Section | What |
| --- | --- |
| Dropped files | files it created, with sha256, type and a peek at the content. A file it deleted afterwards (a stage it ran and cleaned up) is listed too, marked as deleted |
| IOCs | every distinct shell command (the ones with a part the emulator doesn't know, shown as `«…»`, in a list of their own), then URLs, domains, IPs, files written, read, executed and probed, apps. With `--brute-force`, those of every explored path |

`-v` puts the trace before them, and `-vv` adds the rest (the last line of
the report says how much there is):

| Section | With | What |
| --- | --- | --- |
| Trace | `-v` | every event in order: shell commands (with what they decoded to), downloads, file reads and writes, Apple events, ObjC calls, assumptions. With `--brute-force`, the trace of the run that got furthest. `-vv` shows every event, with the handler it happened in |
| Decoded strings | `-vv` | text the script computed, i.e. its deobfuscated strings |
| Unanswered | `-vv` | questions nothing answered: commands, URLs, files, conditions |
| Next steps | `-vv` | the options that would get this sample further |

Control characters in a script's own text (an obfuscated string, an escape
sequence) are printed as escapes (`\x84`, `\x1b`), so they can't move the
cursor or hide text on your terminal.

The **origin** after an IOC tells what the script itself produced from
what the emulator supplied. `script` and `forced` are only shown with `-vv`:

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

`--json` prints the report as JSON, at the same levels: the status, the
dropped files and the IOCs, then the trace with `-v` and everything with
`-vv` (see [JSON report](#json-report)). `-o FILE` writes the whole report
to a file whatever the level, and `--dump-dir DIR` saves it with the
dropped files and nested scripts.

## Getting further

A plain run is faithful: every IOC it shows is one the script reaches on a
stock Mac. When a sample stops early, the *Next steps* section (`-vv`) says why and
what to try.

### Exploration options

| Option | Use when | Cost |
| --- | --- | --- |
| [`--brute-force`](brute-force.md) | conditions were unknown, or an anti-VM, geo or sandbox check ended the script | runs up to 40 times (seconds); IOCs only seen this way are `forced` |
| `--assume-files` | the script looks for files and folders the fake disk doesn't have (a stealer's target list) | those paths exist with unknown content; IOCs through them are `assumed` |
| `-k` | it stopped at an error nothing caught | goes on past it, though the real script would stop |

They combine: `--brute-force --assume-files -k` gets the most out of a
stealer, with every IOC tagged by how it was reached.

**How brute force searches.** It runs normally, then runs again with one
`if` at a time taken the other way, keeps the run that shows the most
(distinct IOCs, then events), and repeats from it until no flip helps or
`--max-runs` (default 40) is spent. Flips that can't reach anything new are
not tried. The report is the deepest run, with its flipped branches as
`forced_branch` events, plus the IOCs every other run found.
[brute-force.md](brute-force.md) explains the search and how to read its
results.

### Answering the questions

```shell
osatool emulate sample.zip --answers answers.toml --update-answers
# replace the "?" values you know: a command's output, a download's body, a file's text
osatool emulate sample.zip --answers answers.toml --update-answers   # again
```

`--update-answers` adds the questions nothing answered to the answers file
(creating it), each with the value `"?"`, which means not answered yet.
Each run gets further, and its new questions are added to the same file.
The answers file can also change the fake Mac (user, hostname, hardware, the
files on its disk). See [answers-file.md](answers-file.md).

### Answering interactively

```shell
osatool emulate sample.zip -i                     # shell commands, downloads, unknown ifs
osatool emulate sample.zip --ask all              # also dialogs and app properties
osatool emulate sample.zip --ask all-conditionals # every if, also the ones it can evaluate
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
- **JXA** is not emulated; `osatool decompile` prints its source.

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
  osatool emulate sample.zip`, or the `zip` extra.

### Exact compilation with osacompile

The offline compiler is an approximation of Apple's. It's checked against
`osacompile` ([compiler.md](compiler.md#accuracy)), but it has known gaps,
and it can't resolve the terms of an app it has no `.sdef` for. When you
need to be sure the AST is exactly what AppleScript would build, compile the
source with `osacompile` yourself and emulate the compiled script:

```shell
osacompile -o /tmp/sample.scpt sample.applescript
osatool emulate /tmp/sample.scpt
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
| output | `--json`, `-o FILE`, `--dump-dir DIR` | the JSON report on stdout (as much of it as `-v` asks for) or whole in a file; dropped files and nested scripts in a folder |
| | `--defang iocs\|all\|none` | defang URLs, domains and IPs (`hxxps://x[.]example`) in the IOC section and in what the dropped files hold (default), everywhere (for pasting into tickets), or nowhere. JSON keeps raw values; the whole report (`-vv`, `-o`, `--dump-dir`) adds `iocs_defanged` |
| | `-v`, `-vv` | `-v`: the trace and the list of [what isn't emulated](#what-isnt-emulated) too. `-vv`: also the decoded strings, the unanswered questions, the next steps and every IOC's origin; every trace event, with the calling handler. The same for `--json`: `not_emulated` and `events` with `-v`, every key with `-vv` |
| advanced | `--entry HANDLER` | start from a user handler, or `open`, `idle`, `quit` |
| | `--no-defaults` | don't answer recon commands and IP lookups from the fake Mac: make them questions |
| | `--max-steps N` | statement budget (default 200000), so endless loops stop |
| | `--max-runs N` | run budget for `--brute-force` (default 40) |

The exit status is 0 when the script completed, 1 otherwise.

## JSON report

`--json` prints `status`, `steps`, `warnings`, `dropped_files` (without
their content) and `iocs`. `-v` adds `not_emulated` and `events`, and `-vv` prints the whole report, which is
also what `-o FILE` and `--dump-dir` write. `emulate_file()` returns the
same report before it is made JSON-safe: dropped files hold `data` (bytes)
and there is no `iocs_defanged`; `report_json(report)` converts it.

| Key | Contents |
| --- | --- |
| `status` | `completed`, `error` (an AppleScript error nothing caught), `stopped: …` (a step or recursion limit, or you stopped it) or `emulator_error` |
| `steps` | statements executed |
| `warnings` | a line or two saying that something the script used isn't emulated (the `warning:` lines of the short text report). Empty when there is nothing |
| `not_emulated` | what that is: `shell`, `objc`, `apps` and `errors`, each a list of `{name, count}` (`apps` is keyed by application). See [What isn't emulated](#what-isnt-emulated) |
| `result` | what the script returned |
| `home` | the fake home folder, which `~` stands for in the IOCs |
| `events` | the trace. Each event has `seq`, `kind`, the handler stack and the statement (`source`) that caused it. Shell events add `decoded` (scripts fed to sh/bash/zsh) and `expanded` (each command after expansion); network events add `method`, `headers`, `data`, `form`, `user_agent` |
| `iocs` | `urls`, `domains`, `ips`, `shell_commands`, `shell_commands_partial` (commands with a part the emulator doesn't know, `«…»`), `apps`, `files_written`, `files_read` (also copy sources and attempted reads of missing files), `files_executed`, `paths_probed` (folders listed and paths checked), `dropped_sha256`. Raw values |
| `iocs_defanged` | the URLs, domains and IPs, defanged |
| `ioc_provenance` | for each IOC: its generic form and where it came from |
| `next_steps` | the hints at the end of the text report |
| `dropped_files` | files the script created or changed, with `size`, `sha256`, a `type` from the magic bytes, the `events` that wrote it and its content as `text` (`hex` when it isn't UTF-8; `content.unknown` when the emulator doesn't know it); `deleted` is true for one the script deleted afterwards (its content is what it held then) |
| `decoded_strings` | text the script computed, not literals |
| `nested_scripts` | the source of scripts reached through `run script`, `load script` and `osascript` |
| `unanswered` | questions nothing answered (what `--update-answers` adds to the answers file) |
| `variables` | final values of the run handler's variables, globals and properties |
| `apps` | the applications the script talked to |
| `answered_interactively` | the replies typed with `-i` |

Event kinds include `shell`, `network`, `dialog`, `apple_event`,
`keystroke`, `file_read`, `file_write`, `file_copy`, `file_check`,
`list_folder`, `execute`, `objc_call`, `perform_selector`, `run_script`,
`event_handler`, `assumption`, `forced_branch`, `loop_cut`,
`caught_error`, `uncaught_error` and `model_error` (an emulator bug inside a
model, treated as unknown).

### What isn't emulated

A report can look complete when the script took a path only because the
emulator had no model for something. So when the script used any of the
things below, the short report ends with a `warning:` line that counts them
(`warnings` in the JSON), and `-v` lists them in a `== Not emulated ==`
section (`not_emulated` in the JSON):

| Group | What it lists |
| --- | --- |
| `shell` | programs and shell syntax the mini shell doesn't model. Not downloads, files the script dropped and ran, or commands left unanswered only because their input was unknown |
| `objc` | AppleScriptObjC methods with no rule, as `Class method`. Not calls on an object that was already unknown |
| an application's name | commands and properties of it that nothing answered |
| errors that may be emulator gaps | errors the emulator raises when it has no rule for what the script did: setting or getting a property of a value it doesn't model, counting one, a variable it doesn't know |

Their results are unknown, so the script may do more on a real Mac than the
report shows. An answers file can supply the shell and application replies.

The errors matter most when the script's own `try` catches them, because the
script then silently takes its error path. Every error a `try` catches is a
`caught_error` event (`-v` shows it) with its message and number; the ones
listed here have `gap: true` and print as `(may be an emulator gap)`. It is a
hint, not proof: a script can also rely on such an error. An error a Mac
raises too (`error "…"` in the script, an item out of range, a record
without that field, a coercion AppleScript doesn't have) is not listed. Please report the ones that are gaps.

## Library use

```python
from applescript_tools.emulator import Emulator, emulate_file, load_answers

report = emulate_file("sample.zip", answers=load_answers("answers.toml"), brute_force=True)
for event in report["events"]:
    print(event["kind"], event.get("command"))
```

`emulate_file` takes the same options as the command line, as keyword
arguments (`assume_files`, `keep_going`, `max_steps`, …).
Pass an optional [`EmulationObserver`](../applescript_tools/emulator/observer.py)
as `observer=` to collect loaded scripts, replaced or assumed branch
outcomes, and resolved handler calls. Every exploration attempt uses the
same observer. The callbacks receive the AST objects used by the emulator.

`Emulator(...).run(script_ast)` emulates a `Script` from `decompile_script()`
or the offline compiler, and `emu.report()` builds the report. Values the
emulator couldn't compute are `values.Unknown` placeholders
(`applescript_tools.emulator.core.values`); text containing one is a
`values.SymText`, and an app object it couldn't `get` is a
`values.Specifier`. `values.is_unknown` is true for all three. How the code
is laid out, and how to add a model, is in
[emulation-model.md](emulation-model.md#code-layout).
