"""The base of every application model. A model registers the commands it
emulates with `@command(code)` (a method taking the direct parameter, the
{code: parameter} dict and the event's seq, returning the reply) and can
answer property gets with `get`.
Everything else falls back to the default replies here, which is all an
app without a model (GenericApp) has. Every Apple event is recorded as an
`apple_event` before it gets here; nothing is sent to a real application."""

from __future__ import annotations

from applescript_tools.emulator.core import values as V
from applescript_tools.emulator.models.events import command, commands_of  # noqa: F401 (models import `command` from here)

# commands whose result scripts don't use: they return nothing
_NO_RESULT = {"miscactv", "aevtquit", "aevtoapp", "prcskprs", "prcskcod", "coresetd"}
# commands that return the object they act on: an unknown reference to it
_REFERENCE_RESULT = {"coredelo", "coreclon", "coremove", "corecrel", "aevtodoc", "coreclos", "coresave"}


class App:
    names: tuple = ()  # application names and bundle ids it models

    def __init__(self, emu, name: str = ""):
        self.emu = emu
        self.name = name or (self.names[0] if self.names else "")
        self._commands = commands_of(type(self))

    def command(self, code: str, d, params: dict, seq: int, src: str):
        """The reply to a command sent to the app."""
        name = self._commands.get(code)
        if name is not None:
            return getattr(self, name)(d, params, seq)
        reply = self.default_reply(code, seq, src)
        if V.is_unknown(reply):  # the script gets an unknown value back
            self.emu.update_event(seq, unmodelled=True)
        return reply

    def default_reply(self, code: str, seq: int, src: str):
        if code in _NO_RESULT:
            return V.MISSING
        if code in _REFERENCE_RESULT:
            return V.Unknown(src, seq)
        return V.Unknown(f'{src} of application "{self.name}"', seq)

    def get(self, src: str, node):
        """(found, value, answered_by) for `get <src>` sent to the app."""
        return False, None, None

    def set(self, item, prop: str, value, seq: int):
        """`set <prop> of <item> to <value>`, already recorded as the
        `apple_event` `seq`: what it changes on the fake Mac, if anything."""
