# Library usage

`applescript_tools` can be used as a Python library: decompiling a compiled
file, reading samples from memory and zips, and using the AST and its
printer on their own. The emulator's library use is in
[emulator.md](emulator.md#library-use).

## Decompile a file

`decompile_script()` returns a `Script` AST node; `.to_source()` renders it
as AppleScript.

```python
from applescript_tools.disassembler.engine.fasparser import Loader
from applescript_tools.decompiler import decompile_script

tree = Loader().load("script.scpt")   # the top-level script object
script = decompile_script(tree[-1], [])   # tree[-1] is the script body
source = script.to_source()           # -> AppleScript as a string
```

- `Loader().load(path)` parses the compiled file into the nested object
  tree. The last
  element of the top-level object is the script body, which is what
  `decompile_script()` takes; the second argument is the list of enclosing
  scopes, empty for a top-level script.
- `to_source(analyzer=…)` still takes an analyzer, which is deprecated
  ([decompiler.md](decompiler.md#analyzers-deprecated)).
- `decompile_script()` prints only warnings (to stderr) as it runs;
  `to_source()` returns the reconstructed source. `run_decompiler(tree)`
  does both steps, prints the source to stdout and returns it. To also get
  the header comments the CLI's `-v` prints (handler signatures,
  properties), set `applescript_tools.decompiler.VERBOSE = True`.

For JavaScript for Automation, there is no bytecode to decompile — read the
stored source directly:

```python
from applescript_tools.jxa import is_jxa, extract_jxa_source

if is_jxa("script.scpt"):
    source = extract_jxa_source("script.scpt")   # the JavaScript source
```

Both accept a `.scptd`/`.app` bundle as well as a bare `.scpt`.

## Scripts in memory and in sample zips

`applescript_tools.loading` is what the `osatool` commands use to read a
sample without writing it to disk:

```python
from applescript_tools import loading

sample = loading.read_zip("sample.zip")          # password "infected" by default
if loading.is_compiled(sample.data):
    script = loading.decompile_bytes(sample.data)   # a Script AST
elif loading.is_jxa(sample.data):
    from applescript_tools.jxa import jxa_source
    source = jxa_source(sample.data)
else:
    script = loading.parse_source(sample.data)      # source text, with the offline compiler
```

- `read_zip(path, password, member)` reads every member into memory
  (`sample.files`) and picks the script: `member` if given, else a bundle's
  `main.scpt`, else the only compiled script, else the only member.
  Standard zip encryption works out of the box; AES-encrypted zips
  (MalwareBazaar's) need `pyzipper`.
- `load_bytes(data)` returns the same object tree as `Loader().load(path)`,
  so `run_decompiler(loading.load_bytes(data))` prints the source.
- `decode_source(data)` decodes source text (UTF-8, UTF-16 with or without a
  byte-order mark, or MacRoman), and `parse_text(text)` parses it, skipping
  lines it can't read (`script.unparsed`).

## Use the AST to render Apple Events

The AST (`applescript_tools.ast`) and its printer are useful on their
own, without decompiling anything: build nodes and call `.to_source()` to
turn a raw Apple Event into readable AppleScript.
[AEMonitor](https://github.com/pberba/AEMonitor), which observes Apple
Events at runtime, uses the package this way — it constructs `CommandCall`,
`BinaryOp`, `Keyword`, … nodes from the events it sees and prints them.

```python
from applescript_tools.ast import (
    BinaryOp, BinaryOpKind, CommandCall, Keyword, StringLiteral, VariableRef,
)

# `get name extension of document file "a.png" of folder "Downloads"
#  of startup disk`, sent to Finder (four-character codes as captured)
def indexed(cls, key, container):
    node = BinaryOp(op=BinaryOpKind.GET_INDEXED, left=Keyword(cls), right=key)
    return BinaryOp(op=BinaryOpKind.GET_PROPERTY, left=node, right=container)

ref = BinaryOp(
    op=BinaryOpKind.GET_PROPERTY,
    left=Keyword("nmxt"),
    right=indexed("docf", StringLiteral("a.png"),
                  indexed("cfol", StringLiteral("Downloads"), Keyword("sdsk"))),
)
src = CommandCall(
    target=VariableRef(name="Finder"), command_name="coregetd", arguments=[ref]
).to_source()
# '(tell application "Finder" coregetd (name extension of (document file
#   "a.png" of (folder "Downloads" of startup disk))))'
```

The printer resolves four-character codes to terms through the bundled
scripting dictionaries, so the `target` name must match an app with a known
dictionary (see [scripting-dictionaries.md](scripting-dictionaries.md)); an
unknown app prints the raw codes.

## Keep the AST and its printed output stable

This AST surface is a supported API. The library consumer
[AEMonitor](https://github.com/pberba/AEMonitor), and any analyzer, is
coupled to it: the node class names, the node fields, the
`BinaryOpKind`/`UnaryOpKind` values (they appear in node reprs), and the
exact strings the printer returns. Renaming a node, changing what it prints,
or reordering an enum **silently breaks** downstream users; nothing in this
repo would fail. `tests/test_ast_api.py` pins this surface: run it after any
AST or printer change, add new enum members at the end, and treat a diff in
its expected output as a breaking change, not a test to update lightly.
