"""Runtime values of the AppleScript emulator.

Plain Python types stand for the simple AppleScript ones: `str` is text,
`int`/`float` are integer/real, `bool` is boolean and `list` is a list
(shared and mutated in place, like an AppleScript list). The classes here
cover the rest, plus the emulator's own placeholder values:

- `Unknown`: a value the emulator could not compute (an unanswered shell
  command, an app property). It remembers where it came from.
- `SymText`: text built from known parts and `Unknown` parts, e.g.
  `"/Users/" & «do shell script "whoami"»`.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union


class EmulatorSignal(Exception):
    """Base of the exceptions the emulator raises on purpose (an AppleScript
    error, `return`, a command the shell can't answer, the step budget…).
    Anything else raised inside a model is a bug in the emulator: it is
    recorded as a `model_error` and the call's result is unknown, so one bug
    doesn't end the run (see `Emulator.model_error`)."""


class ASError(EmulatorSignal):
    """An AppleScript error (`error "msg" number n`), catchable by `try`.
    `gap`: the emulator raised it because it has no rule for what the
    script did, so a real Mac may well not raise it."""

    def __init__(self, message: Any = "", number: int = -2700, partial: Any = None, offending: Any = None,
                 gap: bool = False):
        super().__init__(message)
        self.gap = gap
        self.message = message
        self.number = number
        self.partial = partial
        self.offending = offending


@dataclass(eq=False)
class Unknown:
    """A placeholder for a value the emulator could not compute."""

    label: str
    event: Optional[int] = None  # seq of the trace event that produced it
    # the value exists but its content is unknown (a downloaded body, a shell
    # command's output): it is never `missing value`
    present: bool = False

    def render(self) -> str:
        return f"«{self.label}»"

    def __repr__(self):
        return self.render()


@dataclass(eq=False)
class SymText:
    """Text with unknown parts: a list of `str` and `Unknown`."""

    parts: List[Union[str, Unknown]]

    def render(self) -> str:
        return "".join(p if isinstance(p, str) else p.render() for p in self.parts)

    def __repr__(self):
        return repr(self.render())


def sym_concat(*items) -> Union[str, SymText]:
    """Join text and unknown parts; plain `str` when nothing is unknown."""
    parts: List[Union[str, Unknown]] = []
    for item in items:
        if isinstance(item, SymText):
            seq = item.parts
        else:
            seq = [item]
        for p in seq:
            if isinstance(p, str) and parts and isinstance(parts[-1], str):
                parts[-1] += p
            elif p != "":
                parts.append(p)
    if all(isinstance(p, str) for p in parts):
        return "".join(parts)
    return SymText(parts)


def is_unknown(v) -> bool:
    """A value the emulator cannot compute with: a placeholder, text with
    placeholder parts, or an application object it could not `get`."""
    return isinstance(v, (Unknown, SymText, Specifier))


@dataclass(eq=False)
class Record:
    """An AppleScript record. Keys are four-character codes for terms
    (`pnam` for `name`) or the user's label names (`age`)."""

    fields: Dict[str, Any] = field(default_factory=dict)

    def __eq__(self, other):
        return isinstance(other, Record) and self.fields == other.fields


class TextKey(str):
    """A record key that is text (an NSDictionary key), never a term code,
    even when it's four characters long (`"name"` isn't `pnam`)."""


@dataclass(frozen=True)
class Constant:
    """A term used as a value: a class (`text`), an enumerator (`yes`), ..."""

    code: str


@dataclass(frozen=True)
class _Missing:
    def __repr__(self):
        return "missing value"


MISSING = _Missing()


@dataclass(eq=False)
class RawData:
    """`«data rdat0102»`: a descriptor type and raw bytes."""

    type: str
    data: bytes


@dataclass(eq=False)
class FileRef:
    """A file, alias or POSIX file, kept as a POSIX path."""

    path: str
    kind: str = "file"  # file | alias | posix

    def __eq__(self, other):
        return isinstance(other, FileRef) and self.path == other.path


@dataclass(eq=False)
class ASDate:
    value: _dt.datetime


@dataclass(eq=False)
class AppObject:
    """`application "Finder"`: commands sent to it are logged, not run."""

    name: str


@dataclass(eq=False)
class Specifier:
    """An object specifier inside an application (`name of every process`),
    kept as an AST node so it prints as AppleScript. It is resolved with an
    implicit `get` when its value is needed."""

    app: str
    node: Any  # applescript_tools.ast node
    unanswered: bool = False  # a `get` of it found no answer: it stays a reference

    def source(self) -> str:
        from applescript_tools.emulator.core.render import clean_source, print_node

        return clean_source(print_node(self.node, target=self.app))

    def render(self) -> str:
        return f'«{self.source()} of application "{self.app}"»'


@dataclass(eq=False)
class ItemRef:
    """`item i of L`: the variable of `repeat with x in L`. Reading it gives
    the item; `set contents of x to v` changes the list."""

    container: list
    index: int

    def get(self):
        return self.container[self.index]

    def set(self, value):
        self.container[self.index] = value


@dataclass(eq=False)
class ObjCRef:
    """Something reached through AppleScriptObjC (`current application's
    NSString`, an NSTask). `emulator.models.objc` models the common classes; calls
    it doesn't model are logged and return unknown ObjCRefs."""

    label: str
    cls: Optional[str] = None  # Cocoa class name (of the class itself, or of an instance)
    is_class: bool = False
    value: Any = None  # the AppleScript value it stands for: text of an NSString, bytes of NSData…
    state: Dict[str, Any] = field(default_factory=dict)  # e.g. an NSTask's launch path


@dataclass(eq=False)
class HandlerValue:
    handler: Any  # ast.Handler
    owner: Any  # ScriptObject


@dataclass(eq=False)
class ScriptObject:
    """A script: the top-level one, a `script ... end script` block, or a
    script loaded from a compiled file."""

    name: str
    properties: Dict[str, Any] = field(default_factory=dict)
    handlers: Dict[str, Any] = field(default_factory=dict)  # name -> ast.Handler
    run_handler: Any = None  # ast.Handler or a list of statements
    parent: Any = None  # ScriptObject or None (AppleScript itself)
    globals: Dict[str, Any] = field(default_factory=dict)  # top-level scripts only
    declared_globals: set = field(default_factory=set)
    outer: Any = None  # lexically enclosing ScriptObject
    closure: Any = None  # Frame of the handler that defined it (its variables stay visible)
    event_handlers: Dict[str, Any] = field(default_factory=dict)  # 'aevtoapp' -> Handler

    def find_handler(self, name: str):
        obj = self
        while isinstance(obj, ScriptObject):
            if name in obj.handlers:
                return obj.handlers[name], obj
            obj = obj.parent
        return None, None

    def find_property_owner(self, name: str):
        obj = self
        while isinstance(obj, ScriptObject):
            if name in obj.properties:
                return obj
            obj = obj.parent
        return None


# ---- classes of values --------------------------------------------------


def class_code(v) -> str:
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "long"
    if isinstance(v, float):
        return "doub"
    if isinstance(v, (str, SymText)):
        return "ctxt"
    if isinstance(v, list):
        return "list"
    if isinstance(v, Record):
        return "reco"
    if isinstance(v, ScriptObject):
        return "scpt"
    if isinstance(v, FileRef):
        return "alis" if v.kind == "alias" else "furl"
    if isinstance(v, ASDate):
        return "ldt "
    if isinstance(v, Constant):
        return "pcls"  # `class of text` is class
    if isinstance(v, RawData):
        return v.type
    if v is MISSING:
        return "pcls"  # `class of missing value` is class too
    return "****"
