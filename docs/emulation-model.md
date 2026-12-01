# How the emulator models a Mac

`osatool emulate` never runs anything. Whenever a script asks the
machine for something (a command's output, a file, a web page, an app's
reply), the emulator answers from one of these sources:

- **the script itself:** values computed from its own literals and logic;
- **the fake Mac:** [`default_mac.toml`](../applescript_tools/emulator/mac/data/default_mac.toml),
  or your changes to it;
- **your answers:** an answers file, or replies typed in `--interactive` mode;
- **an assumption:** `--assume-files`, an unknown `if`, a brute-forced branch;
- **an invented value:** random numbers and UUIDs, from a seeded generator so
  runs repeat.

Every reply is recorded in the trace with its source (`answered_by`), and
every IOC says where it came from ([Reading the IOCs](#reading-the-iocs)).
This page describes each part of the model and its limits. Using the
emulator is in [emulator.md](emulator.md), and changing its answers in
[answers-file.md](answers-file.md).

## The fake Mac

`default_mac.toml` describes an ordinary, physical MacBook Air, so most
scripts run with no answers file, and anti-VM checks see nothing unusual.
Print it with `osatool emulate --print-defaults`, and change any of it
in an answers file ([Changing the fake Mac](answers-file.md#changing-the-fake-mac)).

| Section | What |
| --- | --- |
| `clock` | the date and time `current date` and `date` start at |
| `[profile]` | user, hostname, macOS version, hardware (model, serial, UUID), network (local and public IP, location), running processes, installed apps, the clipboard, and the text typed into dialogs |
| `[filesystem]` | the folders (`folders`) and files (`[filesystem.files]`) that exist on the virtual disk. `~` is the home folder, `/Users/<user>` |
| `[sysctl]` | what `sysctl NAME` prints, filled in from `[profile]` |
| `[assume_files]` | the placeholder entries `--assume-files` puts in unknown folders |

The addresses are documentation ranges (RFC 5737), and the serial and UUID
are made up. Nothing in the profile identifies a real machine.

## Paths and files

There is one **virtual disk**, in memory. Nothing is read from or written
to the real disk.

- **Paths:**
  - Paths are POSIX. HFS paths (`Macintosh HD:Users:user:file`) are converted
    with the profile's `boot_volume`; other volumes are under `/Volumes`.
  - `~` and `$HOME` are the profile's home folder.
  - `/private/tmp` is `/tmp`, as on macOS.
- **Writes:** `write`, shell `>`/`>>`, `cp`, `mv`, `mkdir`, `touch`, Finder
  `duplicate`/`make`, `NSData writeToFile:`, … change the disk.
  - Files the script created or changed are its **dropped files**: listed
    with their content when known, a sha256 and a type.
  - A file the script wrote and then deleted (`rm`, Finder `delete`,
    `removeItemAtPath:`) stays a dropped file, with what it held when it
    was deleted. `--dump-dir` saves it with `.deleted` after its name.
  - A file whose content can't be known (a download nobody answered) has an
    unknown content.
- **Reads:** `read`, `cat`, `< file`, and the source of every copy count as
  reads (`files_read`). A read of a file that isn't on the disk is still
  listed, because the attempt shows what the script goes after. Its content
  is unknown, and it's a question (`file`) in the unanswered list.
- **Probes:** folder listings (`list folder`, `ls`, `contentsOfDirectoryAtPath:`)
  and existence checks (`[ -f … ]`, Finder `exists`, `fileExistsAtPath:`) are
  `paths_probed`. For a stealer, that's its target list.
- **`--assume-files`:**
  - Every path the script looks for exists, unless the script deleted it.
  - A folder the disk doesn't have lists the entries of the first matching
    `[[assume_files.rules]]` glob, else
    `default_entry` (`emulated`).
  - The contents of assumed files are unknown. IOCs reached through an
    assumed path are tagged `assumed`.
  - Placeholders come to an end: a default entry is a file with nothing
    inside, and an entry from a rule is a folder holding one default entry.
    A script that walks folders recursively finishes.
  - Scripts often filter listings by name (only `*.log`, only `config.json`).
    Add a rule with those names, in your own answers file, to make the
    script take that path.

## The shell (`do shell script`)

Shell commands go to a small **mini shell** written in Python, which
evaluates as much as it can without running a program:

- **Syntax:**
  - `;`, `&&`, `||`, pipes, `&` (background jobs report success at once);
  - `{ …; }` and `( … )`, `for`, `while`/`until`, `if`, `case`, `break`,
    `continue`;
  - variables, `$(…)` and backticks, `${var%%pat}`-style expansion, `$?`;
  - `[ … ]`/`test`, here-documents, and redirections (`>`, `>>`, `<`, `2>`,
    `>/dev/null`).
- **Text tools** run in Python: `echo`, `printf`, `base64`, `xxd`, `tr`,
  `rev`, `cat`, `grep`, `head`, `tail`, `wc`, `cut`, `sort`, `uniq`, `date`
  (from the clock) and `uuidgen` (invented).
  - `awk` runs one-line programs: `-F`, `/regex/`, `NR==n` and `$n == "x"`
    patterns, `print` of fields, `NF`, `NR` and strings, `next` and `exit`.
  - `sed` runs `s///` (with `g`, `I`, `&`, `\1`) and `d` commands, with
    line or `/regex/` addresses.
  - Anything else in an `awk` or `sed` script (`BEGIN`, variables, `-n`,
    `-i`) makes that command a question.
- **File tools** act on the virtual disk: `mkdir`, `touch`, `cp`, `mv`,
  `ditto`, `rm`, `chmod`, `mktemp`, `ls`.
- **Machine queries** are answered from the profile: `whoami`, `id`,
  `hostname`, `scutil --get`, `sw_vers`, `uname`, `sysctl`, `ioreg`,
  `system_profiler` (text or `-json`), `defaults read -g`, `locale`, `csrutil`, `spctl`, `ps`,
  `pgrep`, `ifconfig`, `networksetup`, `dscl . -list /Users`, `who`,
  `groups`, `df`, and `which` (for the programs a stock macOS has). These
  are marked `[profile]` in the trace.
  `--no-defaults` makes them questions instead, and with `-i` the profile's
  answer is the pre-filled reply.
- **Interpreters:** `sh -c`/`bash`/`zsh` (including a script piped in, as in
  `… | base64 -d | bash`) and `osascript` (`-e`, a file, or stdin) are
  emulated recursively. `osascript`'s arguments are passed to the script's
  run handler, as AppleScript does: `on run argv` gets them as a list (`{}`
  when there are none), and `on run {x, y}` one each. The script they were given is in the trace as
  `decoded`.
- **Anything else** is a program the emulator can't run. It becomes a
  question for that command alone, e.g. `some-tool --flag` or a file the script dropped.
  Running a file is also an `execute` event. Its output is unknown, and so
  is its exit status: `prog || fallback` stays unknown until `prog` is
  answered.
- **Unknown parts:** a command with unknown parts (`"curl " & «unknown»`) is
  still parsed for its IOCs, with nothing run or written. Its events are
  marked `partial`.
  - `echo`, `printf`, `cat`, the interpreters and `curl` pass an unknown
    part of their input through.
  - A tool that transforms its input (`base64`, `tr`, `cut`, `sed`, …)
    can't compute on one: its output is unknown, rather than the decoding
    of a placeholder.
- **Bytes:** `printf '\xHH'` and `echo -e` escapes produce bytes, so a
  payload written as hex or octal escapes is decoded as the shell would.

Each shell event records the command as the script ran it (`command`), and,
where they differ, after variables and `$(…)` were expanded (`expanded`)
and the scripts it fed to an interpreter (`decoded`). That's why the URLs
and paths in IOCs are the real ones, not `https://$e/$p`.

## Network (`curl`, `open location`, NSURL)

Nothing is fetched.

- **`curl`/`wget`** record a `network` event with the URL, method, headers,
  POST fields and user agent. The body is:
  - the `[[urls]]` answer for that URL, if there is one;
  - for public-IP and geolocation services (`api.ipify.org`, `ifconfig.me`,
    `ipinfo.io`, `ip-api.com`, …), the profile's `public_ip` and location;
  - otherwise unknown, and the URL is a question.

  `-o file` writes that body (or unknown content) to the virtual disk.
- **`NSData dataWithContentsOfURL:`, `NSURLConnection` and `NSString
  stringWithContentsOfURL:`** work the same way.
- **`open location`** and **`NSWorkspace openURL:`** are only recorded.

An unanswered request is taken to **succeed with content nobody knows**:
`curl -o` reports success, `NSURLConnection` returns no error, and the body
is never `missing value`. So `if recvData is missing value` is false, not
an assumption, and the script goes on as it would when its server answers.
The same holds for `do shell script`, whose result is always text. To see
what the script does with the real content, answer the URL.

## Applications and Apple events

Every command sent to an application is recorded (`apple_event`), with its
arguments printed as AppleScript. Nothing reaches the app. Three apps are
also modelled:

| Application | Commands | Effect |
| --- | --- | --- |
| Finder | `duplicate`, `move`, `delete`, `make new folder`/`file` | act on the virtual disk (`file_copy`, `file_delete`, `mkdir`, `file_write`) |
| Finder | `exists`, `name of every file of …` | answered from the virtual disk |
| Finder | `open`, `empty trash` | recorded |
| System Events | `keystroke`, `key code` | a `keystroke` event; `⌘V` records what it pastes (the clipboard). `name of every process` comes from the profile |
| Terminal | `do script` | runs through the mini shell, like `do shell script` |

Finder items (`file "a.txt" of folder "Documents" of home`, `desktop`,
`startup disk`, HFS and POSIX paths) are resolved to POSIX paths. Other
properties (`get name of front window`) come from the answers file's
`[apps]`. Otherwise they stay references: printed as AppleScript where
they're passed on, unknown where they're used as values.

## AppleScriptObjC

Every call is recorded (`objc_call`). These classes are modelled:

| Class | Effect |
| --- | --- |
| `NSString`, `NSArray`, `NSDictionary` (and mutable variants) | real values, so `… as text` / `as list` give text and lists |
| `NSData` | base64, encodings, `writeToFile:` (virtual disk), `dataWithContentsOfURL:` (`[[urls]]` answers) |
| `NSJSONSerialization` | JSON to and from dictionaries, arrays and strings. Unknown parts are written as `«…»` placeholders, so the structure of an upload still shows |
| `NSURL`, `NSURLRequest`, `NSURLConnection` | downloads and requests use the `[[urls]]` answers; a request's method, headers and body are in its `network` event |
| `NSDate`, `NSDateFormatter` | the emulated clock, formatted with the date pattern |
| `NSTask`, `NSPipe` | the command runs through the mini shell; its output comes back through the pipe |
| `NSFileManager` | file operations on the virtual disk |
| `NSWorkspace` | `openURL:`, `openFile:`, `launchApplication:` are recorded |
| `NSPasteboard` | the emulated clipboard |
| `NSProcessInfo` | environment, host name, OS version from the profile |
| `NSAppleScript` | emulated as a nested script |

Also modelled: `NSHomeDirectory()`, `NSUserName()`, `NSTemporaryDirectory()`
and constants such as `NSUTF8StringEncoding`.

- **Class names** work either way: `current application's NSString` or
  `current application's class "NSString"`.
- **Out parameters:** a `reference` argument (`error:(reference)`) makes the
  call return `{result, out…}`, as in AppleScriptObjC, with `missing value`
  (no error) for the calls the emulator models.
- **`performSelector…` on the script itself** (`my
  performSelectorOnMainThread:"f:" withObject:x waitUntilDone:true`) calls
  the script's handler `f:` with the `withObject:` arguments
  (`perform_selector`), at once: threads, waits and delays aren't emulated.
- **Anything else** returns an unknown object, and calls on it are
  recorded. Used as a boolean (`if not (fm's someCheck())`), it is an
  unknown condition.

## Everything else the script asks

| What | Answer |
| --- | --- |
| `display dialog`, `choose from list`, … | the answers file's `[[dialogs]]`. Otherwise the default answer, or the profile's `dialog_text`, and the default button |
| `system info`, `system attribute`, `path to` | the profile (`path to frontmost application` is the profile's `frontmost_app`) |
| `the clipboard` | the profile's `clipboard`, and whatever the script put there |
| `current date`, `delay`, `sleep` | the fixed `clock`; delays advance it without waiting |
| `random number` | a seeded generator: the same numbers every run, tagged `emulator: random` |
| `run script`, `osascript -e`, `load script` | parsed with the [offline compiler](compiler.md), or decompiled, and emulated. `with parameters` are passed to the run handler like `osascript`'s arguments |

## Assumptions about control flow

- **An unknown `if` condition** takes the `then` branch, logged as an
  `assumption`. With `-i` it's asked; with `[[conditions]]` it's answered;
  `--brute-force` tries both.
  - **A guard is the exception:** when the `then` branch is only an `error`
    statement (`if reply is "" then error "no reply"`), the unknown
    condition is assumed false. Taking it would end that path on a guess;
    the script carries on as if the check passed. The rule holds inside
    a `try` as well, so its `on error` block isn't run on that guess:
    `--brute-force` or a `[[conditions]]` answer shows it.
- **A guessed way out of a loop** isn't taken while the loop does new
  things. In a loop over a list or a count, an `exit repeat` reached only
  because an unknown condition was assumed true (`if reply is not "" then
  exit repeat`) is skipped, with an `assumption` event, as long as the pass
  did something the earlier ones didn't. So a script trying a list of
  servers shows all of them, not only the first. A retry loop, whose passes
  repeat, ends on its second pass. A condition you answer, or one that is
  known, exits as written.
- **A loop that only repeats** is cut once 30 iterations in a row produce
  only actions it has already produced (asking for the same dialog until the
  reply is accepted, polling the same command). The trace gets a `loop_cut`
  event, and emulation continues after the loop. A loop that produces no
  actions at all, like a string decoder, always runs to the end, and
  `--max-steps` stops anything else.
- **A polling loop** is cut after 5 passes: a `repeat`, `repeat while` or
  `repeat until` whose every pass waits (`delay`) and runs the statements
  it already ran, even when their text differs each time (a timestamp, a
  new message). So is a handler that polls by calling itself. Loops over a
  list or a count are never cut this way: they end by themselves.
  - A polling loop that was cut and is entered again (a supervisor loop
    restarts the handler that polls) is cut on its first repeating pass.
- **`--brute-force`** inverts `if` decisions over several runs and reports
  the deepest. IOCs that only appear after a flipped branch are tagged
  `forced`. See [brute-force.md](brute-force.md).
- **`-k`** skips statements whose errors nothing catches; the real script
  would stop there. Without it, the emulator raises errors where
  AppleScript would (undefined variable, bad index, failed coercion).
- **No run handler:** each event handler is emulated in turn, with unknown
  parameters (`event_handler` events).

## The language

- **Statements:** variables, globals and properties; handlers with
  positional, labeled and `given` parameters; script objects with `parent`
  inheritance and `continue`, including script objects defined in handlers;
  `if`, every `repeat` form, `try`/`on error`, `error`, `tell`,
  `considering`/`ignoring case`, `with timeout`.
- **Values:** text with `text item delimiters` and case-insensitive
  comparison; characters, words, paragraphs and text items, with ranges and
  negative indexes; lists and records; integer and real arithmetic, `div`,
  `mod`, `^`; coercions, `character id`, `ASCII character` (Mac Roman),
  `quoted form`; dates. When integers turn into reals, and how reals print
  as text, are checked against `osascript` by an opt-in differential test.
- **Standard Additions:** `do shell script`, `display dialog`/`alert`/
  `notification`, `choose from list`/`file`/`folder`, `path to`, `system
  info`, `system attribute`, `current date`, `delay`, `the clipboard`, `open
  location`, `offset`, `random number`, `round`, `open for
  access`/`read`/`write`/`close access`/`get eof`/`set eof`, `run script`,
  `load script`, `store script`, `log`, `say`.

## Limits

- **Emulator bugs:** an unexpected error inside a model (a shell built-in,
  an app, an ObjC class, a Standard Additions command) doesn't end the run.
  It's recorded as a `model_error` event, the call's result is unknown, and
  *Next steps* (`-vv`) says so. The results after it may be incomplete.
- **AppleScriptObjC** beyond the classes above returns unknown objects.
  Delegates, blocks and asynchronous APIs (`NSURLSession` tasks) are not
  modelled.
- **JXA** is not emulated. `run script … in "JavaScript"` and `osascript -l
  JavaScript` are recorded with their source.
- **Shell:** functions, arrays and arithmetic (`$(( ))`) are not supported;
  a script using them is asked as one question, with its decoded text in the
  trace. Unquoted `$(…)` results are split into words only in `for` lists.
  `ps -o` column formats aren't followed.
- **`whose` clauses** on local lists, `considering` attributes other than
  case, and date parsing are approximations.
- **Source text** goes through the [offline compiler](compiler.md), which
  approximates Apple's (see
  [Exact compilation](emulator.md#exact-compilation-with-osacompile)).

## Reading the IOCs

Every URL, domain, IP and file path in the report says where it came from.
In the text report it's the column after each IOC (`-vv` shows `script` and
`forced` too); in the JSON it's
`ioc_provenance`, mapping `{value: {"generic", "from"}}`.

| Tag | Meaning |
| --- | --- |
| `script` | contains nothing the emulator or you supplied: it comes from the script's own literals and logic |
| `profile: <field>` | contains a value of the fake Mac, e.g. `profile: hostname` in `https://c2.example.invalid/?h=test-mac`. The script would send the victim's real hostname there |
| `answers`, `interactive` | contains a reply you gave (a command's output, a URL body, a dialog reply) |
| `assumed` | goes through a placeholder entry of `--assume-files` |
| `emulator: random`, `emulator: uuid` | contains a value the emulator made up |
| `forced` | only appeared after a brute-forced branch, so the real script might never get there |

**Generic forms.** Paths are shown the way the script wrote them:
- the fake home folder is `~`, so `/Users/user/Documents/notes.txt` is
  `~/Documents/notes.txt`, tagged `script`;
- invented values are placeholders, so `/tmp/48213/FileGrabber/x` is
  `/tmp/{random}/FileGrabber/x`.

**Strings still being built.** A URL that another URL continues in the
middle of a word (`http://www.exam` on the way to
`http://www.example.invalid/x`) is a string the script was still putting
together, and is left out. A longer URL that continues after `/`, `?` or
`&` is another address: both are listed. So is a URL the script did
something with (it is in a command, a request or another event): `…/up`
next to `…/upload` are two addresses.

**Limits.** Tags are found by looking for the supplied values inside each
IOC:
- A script that happens to contain the same text as a profile value (say
  it hard-codes `test-mac`) is tagged with that profile field.
- A value the script derives from a profile value in another form (the
  hostname upper-cased, or base64-encoded) isn't recognised.

When it matters, the trace shows how each value was built: the `source`
statement, and the `decoded` and `expanded` shell commands.

## Code layout

```
applescript_tools/emulator/
  cli.py                   osatool emulate
  core/                    the AppleScript language, and nothing about the Mac
    interpreter.py         statements, handlers, script objects, tell, nested
                           scripts; routes each command to a model
    operators.py           arithmetic, comparison, coercion, text and elements
    values.py, render.py   value types; printing values as AppleScript
  mac/                     the fake Mac, shared by every model
    machine.py             disk, clock, random numbers, clipboard, environment
    network.py             downloads: [[urls]] answers, IP lookups, -i
    vfs.py, answers.py     the virtual disk; the answers file and prompts
    data/default_mac.toml  the defaults
  models/                  what scripts talk to
    events.py              @command(code): how a model registers Apple events
    standard_additions.py  display dialog, path to, read/write, run script, …
    shell/                 do shell script: minishell.py (parsing, expansion),
                           builtins.py (text and file tools, curl),
                           recon.py (machine queries), textutils.py (awk, sed),
                           common.py (ShellResult, Unhandled)
    apps/                  tell application: base.py, router.py, generic.py,
                           finder.py, system_events.py, terminal.py
    objc/                  AppleScriptObjC: bridge.py, runtime.py (classes,
                           constants), and foundation.py, network.py,
                           process.py, files.py, appkit.py, scripting.py
  analysis/                report.py (report, IOC origins, defanging),
                           explore.py (--brute-force: brute-force.md)
```

A command in the script goes to the first of these that takes it: the
language itself (`error`, `log`, `count`, `get`), Standard Additions, then,
as an Apple event, the app router. The router checks the answers file's
`[apps]` first, then the app's model, else `GenericApp`.

Models reach the rest of the emulator through a few things only: `emu.mac`
(the fake Mac), `emu.answers`, `emu.event()` and `emu.update_event()` (the
trace), `emu.as_text()`, `emu.render()` and `emu.render_text()` (values as
text), `emu.shell.run()` and `emu.run_source()` (nested commands and
scripts).

Exceptions the emulator raises on purpose derive from
`values.EmulatorSignal` (an AppleScript error, `Unhandled`, the step
budget…). Anything else raised inside a model is a bug: the boundary records
it with `emu.model_error()` and returns unknown. Tests run with
`strict_models` on (`tests/conftest.py`), where such a bug ends the run as
`emulator_error`.

**How a model is found.** Apple event codes aren't names, so the models
that answer them (Standard Additions, the applications) register a method
per code with the same `@command(code)` (`models/events.py`). Shell
commands and ObjC selectors are names already, so those models are looked
up by method name.

**Adding a model:**

- **An application:** a subclass of `App` in `models/apps/`, with the names
  and bundle ids it answers to, a method per command registered with
  `@command("coreclon")`, and optionally `get(src, node)` for properties.
  Add it to `MODELS` in `router.py`. Commands it doesn't define get the
  generic replies.
- **An ObjC class:** methods on the mixin for its area in `models/objc/`,
  named by role: `c_NSFoo_bar_` (class method `bar:`), `i_NSFoo_bar_`
  (instance method), `init_NSFoo_initWithBar_`. Mutable subclasses fall back
  to their base class (`_BASE` in `runtime.py`).
- **A shell command:** `cmd_name(self, args, stdin)` returning a
  `ShellResult` in `builtins.py`, or in `recon.py` if it's answered from the
  fake Mac (add it to `PROFILE_COMMANDS`). Raise `recon.Unknown` for a
  variant you don't model, so it becomes a question.
- **A Standard Additions command:** a method registered with
  `@command(code)` in `standard_additions.py`.
