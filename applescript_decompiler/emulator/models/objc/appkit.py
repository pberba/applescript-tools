"""NSWorkspace (opening URLs, files and apps is recorded) and NSPasteboard
(the emulated clipboard)."""

from __future__ import annotations

from applescript_decompiler.emulator.models.objc.runtime import new


class AppKit:
    """Mixed into ObjCBridge: `self.emu`, and its helpers (`text`, `path`,
    `string`, `data`, `download`, `read_file`, `write_file`)."""

    # ---- NSWorkspace / NSPasteboard ----------------------------------------------

    def c_NSWorkspace_sharedWorkspace(self):
        return new("NSWorkspace", None, "«NSWorkspace»")

    def i_NSWorkspace_openURL_(self, ws, url):
        u = self.text(url)
        if u.startswith("file://"):
            self.emu.event("open", target=self.path(u), via="NSWorkspace")
        else:
            self.emu.event("network", tool="NSWorkspace openURL", urls=[u])
        return True

    def i_NSWorkspace_openFile_(self, ws, path):
        self.emu.event("open", target=self.path(path), via="NSWorkspace")
        return True

    def i_NSWorkspace_launchApplication_(self, ws, name):
        self.emu.event("open", target=self.text(name), via="NSWorkspace launchApplication")
        self.emu._note_app(self.text(name))
        return True

    def c_NSPasteboard_generalPasteboard(self):
        return new("NSPasteboard", None, "«NSPasteboard»")

    def i_NSPasteboard_stringForType_(self, pb, kind=None):
        self.emu.event("clipboard_read", value=self.emu.mac.clipboard, via="NSPasteboard")
        return self.string(self.text(self.emu.mac.clipboard))

    def i_NSPasteboard_setString_forType_(self, pb, s, kind=None):
        self.emu.mac.clipboard = self.text(s)
        self.emu.event("clipboard_write", value=self.emu.mac.clipboard, via="NSPasteboard")
        return True

    def i_NSPasteboard_clearContents(self, pb):
        self.emu.mac.clipboard = ""
        return 0
