# Answers file

An answers file is how you handle what the emulator can't work out on its
own: a command it doesn't know, a download, a file that isn't on the fake
disk, a check that should go the other way. It can also change the fake
Mac itself.

```shell
applescript_emulate sample.zip --answers answers.toml --update-answers
# answers.toml now lists the questions nothing answered, each with the value "?":
# replace the ones you know, then run the same command again
```

`--update-answers` adds the questions nothing answered to the `--answers`
file, creating it if needed. Each run gets further, and its new questions
are added to the same file. A value of `"?"` means *not answered yet*, as
`?` does at the `-i` prompt: the question stays open until you replace it,
and it isn't added again. Without `--update-answers`, the file is only read.

The file is TOML (read with `tomllib`, or the `tomli` backport on Python
3.10). A `.json` file with the same structure works too. Every section is
optional.

## Where answers come from

Each question (a command's output, a download, a dialog reply, an app
property, a file) is answered by the first of these that has a reply:

1. **The answers file** (`--answers`).
2. **The emulator itself:** the mini shell's built-in commands and the
   models of apps and Cocoa classes ([emulation-model.md](emulation-model.md)).
3. **The fake Mac** ([`default_mac.toml`](../applescript_decompiler/emulator/mac/data/default_mac.toml)):
   recon commands, IP lookups, the user, the disk. With `-i` these are only
   the pre-filled reply.
4. **An interactive prompt** (`-i`, see
   [emulator.md](emulator.md#answering-interactively)).
5. **Nothing:** the value becomes unknown. It remembers where it came from
   and flows through the rest of the script (`"/Users/" & «do shell script
   "whoami"»`), and the question is listed under *Unanswered*.

Every event records which of these answered it (`answered_by`), and every
IOC that contains one of your replies is tagged `answers` or `interactive`.

## What a question is

A question is always the innermost thing that needs an answer, not the
encoded command around it:

- **An unknown program** (`some-tool --flag`) is asked on its own, so one
  answer serves every command that uses it.
- **A download** is asked as its URL.
- **A file** the script reads that isn't on the fake disk is asked as its
  path.
- **A decoded script using syntax the mini shell doesn't run** is asked as
  that script.

Rules match the *evaluated* text, after the script decoded it, so
obfuscation doesn't matter. Let `--update-answers` write the text, or copy
it from the trace, rather than writing it by hand.

## Matching

Every rule has a `match`:

| Form | Matches |
| --- | --- |
| `"sw_vers -productVersion"` | that text exactly |
| `"curl *docs.example.invalid*"` | a glob (`*`, `?`, `[…]`) |
| `'/^ls (\w+)$/i'` | a regex, between slashes, with optional flags. In TOML `'…'` needs no escaping |
| `exact = true` | (with any `match`) the text literally, with no glob or regex |

The first matching rule wins.

## Sections

```toml
[[shell]]                               # do shell script, NSTask, Terminal do script
match = "sw_vers -productVersion"
stdout = "14.6"

[[shell]]
match = "curl *docs.example.invalid*"
stdout_file = "stage2.txt"              # relative to this file

[[shell]]
match = '/^ls (\w+)$/'
stdout = ["first call", "second call"]  # one per call, the last repeats

[[shell]]
match = "false *"
exit = 1                                # non-zero: do shell script raises
stderr = "failed"

[[urls]]                                # curl, NSData dataWithContentsOfURL:, NSURLConnection, …
match = "https://docs.example.invalid/*"
body = "the downloaded text"            # or body_file = "stage2.bin"

[[dialogs]]                             # display dialog / display alert / choose from list
match = "/project name/i"               # the dialog's text or prompt
answers = ["demo"]                      # text returned
button = "OK"                           # button returned

[[dialogs]]
match = "Delete everything?"
cancel = true                           # error -128 (User canceled.)

[[conditions]]                          # `if` conditions, by their text as the trace shows it
match = 'if (do shell script "uptime") contains "days" then'
value = false                           # true: the then branch, false: else

[[conditions]]
match = 'if vm is "1" then'
known = true                            # when it evaluates to true…
value = false                           # …take the else branch anyway

[apps."System Events"]                  # app properties and commands, as the trace prints them
"name of every process" = ["Finder", "Dock"]

[apps.Finder]
"name of startup disk" = "Data"

[filesystem.files]                      # files on the fake disk, with their text
"/tmp/config.txt" = "key=value"
"~/Documents/notes.txt" = "hello"       # ~ is the fake home folder

[system_attributes]                     # `system attribute "X"` and $X in shell commands
LANG = "en_US.UTF-8"
```

- **`[[conditions]]`** without `known` answers an unknown condition. With
  `known`, it overrides a condition the emulator could evaluate, like a
  single `--brute-force` flip you chose yourself.
- **`[apps]`:** when a `get` sent to an app has no answer, the emulator
  keeps the reference itself, so `make new folder at desktop` still reads
  as AppleScript. The value is unknown only where it's used as text or a
  number.
- **`[filesystem.files]`** was `[files]` before; that name still works.

## Changing the fake Mac

The same file can change anything in `default_mac.toml`
(`applescript_emulate --print-defaults` prints it). Set only the values you
want different:

```toml
clock = "2026-03-02T14:00:00"           # `current date`; `delay` advances it

[profile]
user = "alice"                          # the home folder becomes /Users/alice
hostname = "alice-mbp"
public_ip = "203.0.113.50"
processes = ["Finder", "Dock", "Notes"] # replaces the whole default list

[sysctl]
"kern.hv_vmm_present" = "1"             # pretend to be a virtual machine

[filesystem]
folders = ["~/Projects", "/Volumes/Backup"]

[assume_files]                          # what --assume-files puts in unknown folders
default_entry = "placeholder"

[[assume_files.rules]]
match = "*/SomeApp/Data"
entries = ["config.json"]
```

| Section | Combined with the defaults |
| --- | --- |
| `clock` | replaces the default |
| `[profile]`, `[sysctl]` | each key you set replaces the default value; the other keys stay. A list replaces the whole list |
| `[filesystem]` `folders` and `files` | added to the defaults. A default folder can't be removed |
| `[[assume_files.rules]]` | tried before the default rules. `default_entry` replaces the default |

What each part of the profile is used for is in
[emulation-model.md](emulation-model.md#the-fake-mac). To change the
defaults for every run, edit `default_mac.toml` itself; the tests run
against it too, so an answers file is the better choice for one sample.

Values you set are still the fake Mac's: an IOC containing `alice-mbp` is
tagged `profile: hostname`, as it would be with the default hostname.

## What `--update-answers` writes

```toml
[[shell]]
match = "sysctl -n hw.model"
stdout = "?"                   # replace with the command's output; "" is an empty output

[[urls]]
match = "https://docs.example.invalid/stage2"
body = "?"

[[conditions]]
match = 'if (do shell script "uptime") contains "days" then'
value = "?"                    # true or false

[filesystem.files]
"/tmp/config.txt" = "?"        # the file's text
```

- **New questions** are added at the end of the file, or at the end of their
  table (`[filesystem.files]`, `[apps."…"]`). The rest of the file, your
  comments included, is left as it is.
- **Questions already in the file** are skipped, whether you answered them
  or not.
- **Replies typed with `-i`** are saved too: a reply to a question that's
  in the file as `"?"` replaces the `"?"`, so the next run replays the
  session.
- **With `--brute-force`**, the questions of every explored path are added.
- If the new entries can't be added without breaking the file (for example
  it defines `files` as an inline table), nothing is written and the
  emulator says why.
- A reply that is literally a question mark can't be written as `"?"`;
  for a command, write `stdout = ["?"]`.
