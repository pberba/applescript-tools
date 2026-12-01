"""The AppleScriptObjC bridge: `current application's NSString`, calls on
ObjC objects, out parameters (`error:(reference)`) and `performSelector…` on
the script itself. The classes it models are in the other files of this
package, mixed in below; a selector they don't model returns an unknown
object, and every call is recorded as an `objc_call` event."""

from __future__ import annotations

import os

from applescript_tools.emulator.core import values as V
from applescript_tools.emulator.core.render import to_json
from applescript_tools.emulator.mac import network
from applescript_tools.emulator.models.objc.appkit import AppKit
from applescript_tools.emulator.models.objc.files import Files
from applescript_tools.emulator.models.objc.foundation import Foundation
from applescript_tools.emulator.models.objc.network import Network
from applescript_tools.emulator.models.objc.process import Process
from applescript_tools.emulator.models.objc.runtime import (
    BASE_CLASSES, FUNCTIONS, CONSTANTS, CURRENT_APP, UNHANDLED, new,
)
from applescript_tools.emulator.models.objc.scripting import Scripting

REFERENCE = V.Constant("obj ")  # `reference`, as an argument: an out parameter


class ObjCBridge(Foundation, Network, Process, Files, AppKit, Scripting):
    def __init__(self, emu):
        self.emu = emu

    # ---- entry points ------------------------------------------------------

    def class_or_constant(self, name: str):
        if name in CONSTANTS:
            return CONSTANTS[name]
        return V.ObjCRef(f"current application's {name}", cls=name, is_class=True)

    def call(self, target, selector: str, args: list, label: str):
        """The result of `target's selector(args)`, or UNHANDLED."""
        self.raw_args = list(args)  # before unwrapping: the objects themselves
        args = [self.unwrap(a) for a in args]
        if any(V.is_unknown(a) for a in args):
            return UNHANDLED
        if getattr(target, "label", None) == "current application" and not getattr(target, "cls", None):
            fn = getattr(self, "f_" + selector, None) if selector in FUNCTIONS else None
            return fn() if fn else UNHANDLED
        cls = target.cls or ""
        if target.value is None and not target.is_class and cls == "" :
            return UNHANDLED
        if target.is_class:
            if selector in ("alloc", "new"):
                obj = new(cls)
                return obj if selector == "alloc" else self._init(obj, "init", [], label)
            fn = getattr(self, f"c_{cls}_{selector}", None)
            return fn(*args) if fn else UNHANDLED
        if selector.startswith("init"):
            return self._init(target, selector, args, label)
        for c in (cls, BASE_CLASSES.get(cls), "any"):
            fn = getattr(self, f"i_{c}_{selector}", None) if c else None
            if fn is not None:
                return fn(target, *args)
        return UNHANDLED

    def send(self, target, name: str, args: list, call: str):
        """A call on an ObjC object (or `current application`) from the
        script, recorded as an `objc_call` event. Trailing `reference`
        arguments are out parameters (`error:`, `returningResponse:`): the
        call then returns {result, out…}."""
        seq = self.emu.event("objc_call", call=call)
        outs = 0
        while outs < len(args) and args[-1 - outs] == REFERENCE:
            outs += 1
        try:
            result = self.call(target, name, args, call)
        except (V.EmulatorSignal, RecursionError):
            raise
        except Exception as e:  # a bug in the model (or arguments it didn't expect): an unknown object
            self.emu.model_error("objc", call, e)
            result = UNHANDLED
        if result is not UNHANDLED:
            self.emu.update_event(seq, modelled=True, result=to_json(self.unwrap(result, True)))
            return [result] + [V.MISSING] * outs if outs else result
        missing = self._no_rule_for(target, name, args)
        if missing:
            self.emu.update_event(seq, unmodelled=missing)
        if outs:
            return [V.ObjCRef(call)] + [V.Unknown(f"out parameter {i + 1} of {call}", seq) for i in range(outs)]
        return V.ObjCRef(call)

    def _no_rule_for(self, target, name: str, args: list):
        """`Class method` when this unknown result is the model's doing: it
        has no rule for the method. None when the call is unknown because
        its receiver or an argument already was."""
        if any(V.is_unknown(self.unwrap(a)) for a in args):
            return None
        cls = getattr(target, "cls", None)
        if cls:
            return f"{cls} {name}"
        return name if getattr(target, "label", None) == "current application" else None

    def perform_selector(self, target: V.ScriptObject, name: str, args):
        """(result,) for an NSObject `performSelector…` call on a script
        (`my performSelectorOnMainThread:"f:" withObject:x waitUntilDone:true`):
        it calls the script's handler `f_` with the `withObject:` arguments,
        at once (threads and delays aren't emulated). None for other calls."""
        parts = name.split("_")
        if not parts[0].startswith("performSelector") or len(parts) != len(args) + 1 or not args:
            return None
        selector = args[0]
        if not isinstance(selector, str) or not selector.strip():
            return None
        objects = [a for part, a in zip(parts[1:], args[1:]) if part.lower().startswith("withobject")]
        handler_name = selector.strip().replace(":", "_")
        handler, owner = target.find_handler(handler_name.lower())
        seq = self.emu.event("perform_selector", call=name, selector=selector, handler=handler_name,
                         found=handler is not None, note="called at once")
        if handler is None:
            return (V.Unknown(f"{handler_name}(…)", seq),)
        self.emu.call_handler(owner, handler, objects, [], name=handler_name, me=target)
        return (V.MISSING,)

    def as_condition(self, v):
        """An ObjC result used as a boolean (`if fm's fileExistsAtPath:p`):
        its value when the call was modelled, else unknown."""
        if isinstance(v, V.ObjCRef) and v is not CURRENT_APP:
            return self.unwrap(v) if v.value is not None else V.Unknown(v.label)
        return v

    def unwrap(self, v, deep=False):
        """The AppleScript value an ObjC object stands for, when known. An
        array's list is the object's own, so a method that keeps the array
        shares it (`d's setObject:arr forKey:"k"`, then `arr's addObject:x`).
        `deep` is the array bridged to AppleScript, a copy with its items
        bridged too: `(anArray) as list` is a list of text."""
        if isinstance(v, V.ObjCRef) and v.value is not None:
            if not (deep and isinstance(v.value, list)):
                return v.value
            v = v.value
        if isinstance(v, list):  # an AppleScript list is bridged as a copy
            return [self.unwrap(x, True) for x in v]
        return v

    def _init(self, obj: V.ObjCRef, selector: str, args, label):
        fn = getattr(self, f"init_{obj.cls}_{selector}", None) or getattr(
            self, f"init_{BASE_CLASSES.get(obj.cls)}_{selector}", None)
        if fn is not None:
            return fn(obj, *args)
        if selector == "init":
            if obj.cls in ("NSMutableArray", "NSArray"):
                obj.value = []
            elif obj.cls in ("NSMutableDictionary", "NSDictionary"):
                obj.value = V.Record({})
            elif obj.cls in ("NSMutableString", "NSString"):
                obj.value = ""
            return obj
        return UNHANDLED

    # ---- helpers -------------------------------------------------------------

    def text(self, v) -> str:
        v = self.unwrap(v)
        if isinstance(v, bytes):
            return v.decode("utf-8", "replace")
        t = self.emu.as_text(v)
        return t if isinstance(t, str) else t.render()

    def path(self, v) -> str:
        v = self.unwrap(v)
        if isinstance(v, V.FileRef):
            return v.path
        t = self.text(v)
        if t.startswith("file://"):
            t = t[len("file://"):]
        return self.emu.mac.vfs.norm(os.path.expanduser(t) if t.startswith("~") else t)

    def string(self, s: str, label="") -> V.ObjCRef:
        short = s if len(s) <= 40 else s[:40] + "…"
        return new("NSString", s, label or f'«NSString "{short}"»')

    def data(self, b, label="«NSData»") -> V.ObjCRef:
        return new("NSData", b, label)

    def download(self, url: str, via: str, **fields):
        seq = self.emu.event("network", tool=via, urls=[url], **fields)
        body, _ = network.download(self.emu, url, seq, via)
        # unanswered: the request is taken to succeed with content we don't know
        return V.Unknown(f"contents of {url}", seq, present=True) if body is None else body

    def read_file(self, path: str):
        f = self.emu.mac.vfs.read(path)
        seq = self.emu.event("file_read", path=path, via="ObjC")
        if f is None or isinstance(f.data, V.Unknown):
            self.emu.answers.note_unanswered("file", path)
            self.emu.update_event(seq, answered_by="unanswered")
            return V.Unknown(f"contents of {path}", seq)
        return f.data

    def write_file(self, path: str, data, via: str):
        if isinstance(data, str):
            data = data.encode("utf-8")
        seq = self.emu.event("file_write", path=path, via=via,
                             size=None if isinstance(data, V.Unknown) else len(data))
        self.emu.mac.vfs.write(path, data, seq=seq)
        return True

    # ---- functions -------------------------------------------------------------

    def f_NSHomeDirectory(self):
        return self.string(self.emu.mac.home)

    def f_NSUserName(self):
        return self.string(self.emu.answers.profile["user"])

    def f_NSFullUserName(self):
        return self.string(self.emu.answers.profile["long_user"])

    def f_NSTemporaryDirectory(self):
        return self.string(self.emu.mac.environment()["TMPDIR"])

def _append(self, s, other):
    s.value = s.value + self.text(other)
    return V.MISSING


ObjCBridge.i_NSMutableString_appendString_ = _append
ObjCBridge.i_any_description = lambda self, o: self.string(self.text(o.value) if o.value is not None else o.label)



