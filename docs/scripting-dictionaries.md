# Adding a scripting dictionary (.sdef)

Terms from an application's dictionary (`make`, `selection`, `POSIX path`,
…) are stored in the compiled script only as their four-character codes.
The printer turns them back into readable terms using the `.sdef` files
bundled in `applescript_tools/data/`. Each file is keyed by its
filename stem, which must match the application name in the script's `tell`
block: `Finder.sdef` resolves codes inside `tell application "Finder"`, and
`System Events.sdef` inside `tell application "System Events"`.

Codes from an application without a bundled `.sdef` are printed as the raw
four-character code instead of the term. Export the app's dictionary with
`sdef`, naming the file for the exact application name:

```shell
sdef /Applications/Spotify.app > Spotify.sdef
```

There are two places that file can go.

### Your own directory (no install)

Point the `APPLESCRIPT_DECOMPILER_SDEF_DIR` environment variable at a
directory of `.sdef` files. They are loaded in addition to the bundled ones,
so you can add dictionaries without touching the package:

```shell
mkdir -p ~/.applescript-sdef
sdef /Applications/Spotify.app > ~/.applescript-sdef/Spotify.sdef
APPLESCRIPT_DECOMPILER_SDEF_DIR=~/.applescript-sdef osatool decompile script.scpt
```

The variable may list several directories, separated by `os.pathsep` (`:` on
macOS/Linux). Files there are loaded after the bundled dictionaries, so a
`.sdef` whose filename stem matches a bundled app overrides that app's terms.

### Bundled with the package

To ship a dictionary with the package (e.g. when contributing), drop it in
the data directory instead:

```shell
sdef /Applications/Spotify.app > applescript_tools/data/Spotify.sdef
```

Either way it is picked up automatically: `load_package_sdefs()`
(`utils.py`) parses every `*.sdef` in the data directory and in each
`APPLESCRIPT_DECOMPILER_SDEF_DIR` directory once at import, pulling out
its commands and their parameters, its classes, properties and enumerators.
(The printer's tables are built at import. A library call made later,
`load_package_sdefs()` or the offline compiler, reads the variable again,
and a file added to its directories or changed there since the last call.)
`pyproject.toml` already ships
`data/*.sdef` as package data, so a bundled file installs with the package.
The Standard Additions and AppleScript's own terms are always available
(`StandardAdditions.sdef` and `core_aeut.json`), so commands
with no `tell` block resolve without any extra dictionary.

## What's in the data directory

All terminology is in `applescript_tools/data/`:

| File | What | Read by |
| --- | --- | --- |
| `*.sdef` | app dictionaries and Standard Additions | the decompiler (codes to names) and the offline compiler (names to codes) |
| `core_aeut.json` | AppleScript's own terminology (the `aeut` resource of `AppleScript.component`) | both, for terms that need no `tell` block |
| `term_overrides.json` | the few names neither gives, by suite | both |

How the decompiler names a four-character code (`get_event_code_mapping()`
in `utils.py`):

- **Inside `tell application "X"`:** `X.sdef`'s name for the code, in
  document order: the first definition wins, since later ones are plurals
  and synonyms. A class, property or enumerator comes before a command
  that ends in the same four characters (System Events' `connected`, not
  `connect`): commands are named by their full code. AppleScript's own
  classes keep AppleScript's name there (`string`, not a dictionary's
  `Text`).
- **Otherwise, and for codes the dictionary doesn't have:** AppleScript's
  own name, from `core_aeut.json`.
- **`term_overrides.json` wins over both.** It holds names that older
  scripts use and current dictionaries dropped (Finder's `find`),
  terms System Events includes from files the bundled sdef only refers to
  (`folder action`, `enabled`), and `application`, which the core
  terminology lists after its synonym `app`. To name a code differently,
  add it there under the application's name, or under
  `"AppleScript Language"`. The offline compiler reads a name from this
  file that the dictionary doesn't have as a class and as a property.
