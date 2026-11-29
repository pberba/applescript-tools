"""Terminal: `do script` runs the command through the shell emulation."""

from __future__ import annotations

from applescript_decompiler.emulator.core import values as V
from applescript_decompiler.emulator.models.apps.base import App, command


class Terminal(App):
    names = ("Terminal", "com.apple.Terminal")

    @command("coredosc")
    def do_script(self, d, p, seq):
        cmd = self.emu.as_text(d) if d is not None else ""
        self.emu.shell.run(cmd, via="Terminal do script", raise_errors=False)
        return V.Unknown("Terminal tab", seq)
