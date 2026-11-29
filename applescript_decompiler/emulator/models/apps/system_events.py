"""System Events: keystrokes and key codes (⌘V records what it pastes), and
the process list and current user from the fake Mac."""

from __future__ import annotations

import re

from applescript_decompiler.emulator.core import values as V
from applescript_decompiler.emulator.models.apps.base import App, command

# AppleScript key codes for letters, for `key code 9 using command down`
_KEY_CODES = {0: "a", 1: "s", 2: "d", 3: "f", 4: "h", 5: "g", 6: "z", 7: "x", 8: "c", 9: "v", 11: "b", 12: "q",
              13: "w", 14: "e", 15: "r", 16: "y", 17: "t", 31: "o", 32: "u", 34: "i", 35: "p", 36: "return",
              37: "l", 38: "j", 40: "k", 45: "n", 46: "m", 48: "tab", 49: "space", 51: "delete", 53: "escape"}


class SystemEvents(App):
    names = ("System Events", "com.apple.systemevents")

    @command("prcskprs")
    def keystroke(self, d, p, seq):
        text = self.emu.as_text(d)
        return self._keys(self.emu.render_text(text), p.get("faal"), seq)

    @command("prcskcod")
    def key_code(self, d, p, seq):
        key = _KEY_CODES.get(d, f"key code {d}") if isinstance(d, int) else self.emu.render(d)
        return self._keys(key, p.get("faal"), seq)

    def _keys(self, text, mods, seq):
        mods = mods if isinstance(mods, list) else [mods] if mods is not None else []
        names = [self.emu.render_text(self.emu.as_text(m)) for m in mods]
        event = {"text": text, "modifiers": names or None}
        command = any("command" in n for n in names)
        if command and text.lower() == "v":
            event["paste"] = self.emu.render_text(self.emu.as_text(self.emu.mac.clipboard))
        elif command and text.lower() == "c":
            event["copy"] = True
        self.emu.event("keystroke", **event)
        return V.MISSING

    def get(self, src: str, node):
        p = self.emu.answers.profile
        s = src.strip()
        if re.fullmatch(r"name of (every process|processes)", s):
            return True, list(p["processes"]), "profile"
        if s in ("name of current user", "name of the current user"):
            return True, p["user"], "profile"
        return False, None, None
