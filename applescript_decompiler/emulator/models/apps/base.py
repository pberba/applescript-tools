"""The base of every application model. A model registers the commands it
emulates with `@command(code)` and can answer property gets with `get`.
Everything else falls back to the default replies here, which is all an
app without a model (GenericApp) has. Every Apple event is recorded as an
`apple_event` before it gets here; nothing is sent to a real application."""

from __future__ import annotations

from applescript_decompiler.emulator.core import values as V

# commands whose result scripts don't use: they return nothing
_NO_RESULT = {"miscactv", "aevtquit", "aevtoapp", "prcskprs", "prcskcod", "coresetd"}
# commands that return the object they act on: an unknown reference to it
_REFERENCE_RESULT = {"coredelo", "coreclon", "coremove", "corecrel", "aevtodoc", "coreclos", "coresave"}


def command(code: str):
    """Register a model's method for an Apple event code (`coreclon` for
    duplicate). The method takes (direct parameter, {code: parameter}, the
    event's seq) and returns the reply."""
    def register(fn):
        fn.apple_event = code
        return fn
    return register


class App:
    names: tuple = ()  # application names and bundle ids it models

    def __init__(self, emu, name: str = ""):
        self.emu = emu
        self.name = name or (self.names[0] if self.names else "")
        self._commands = {}
        for klass in reversed(type(self).__mro__):
            for attr, fn in vars(klass).items():
                if getattr(fn, "apple_event", None):
                    self._commands[fn.apple_event] = attr

    def command(self, code: str, d, params: dict, seq: int, src: str):
        """The reply to a command sent to the app."""
        name = self._commands.get(code)
        if name is not None:
            return getattr(self, name)(d, params, seq)
        return self.default_reply(code, seq, src)

    def default_reply(self, code: str, seq: int, src: str):
        if code in _NO_RESULT:
            return V.MISSING
        if code in _REFERENCE_RESULT:
            return V.Unknown(src, seq)
        return V.Unknown(f'{src} of application "{self.name}"', seq)

    def get(self, src: str, node):
        """(found, value, answered_by) for `get <src>` sent to the app."""
        return False, None, None
