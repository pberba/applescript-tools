"""NSAppleScript: its source is emulated as a nested script."""

from __future__ import annotations

from applescript_decompiler.emulator.core import values as V
from applescript_decompiler.emulator.models.objc.runtime import new


class Scripting:
    """Mixed into ObjCBridge: `self.emu`, and its helpers (`text`, `path`,
    `string`, `data`, `download`, `read_file`, `write_file`)."""

    # ---- NSAppleScript -------------------------------------------------------------------------

    def init_NSAppleScript_initWithSource_(self, obj, source):
        obj.state["source"] = self.text(source)
        obj.label = "«NSAppleScript»"
        return obj

    def i_NSAppleScript_executeAndReturnError_(self, obj, err=None):
        result = self.emu.run_source(obj.state.get("source", ""), via="NSAppleScript")
        text = self.emu.as_text(result) if not isinstance(result, V.Unknown) else result
        return new("NSAppleEventDescriptor", text, "«NSAppleEventDescriptor»")

    def i_NSAppleEventDescriptor_stringValue(self, d):
        return d.value if isinstance(d.value, V.Unknown) else self.string(self.text(d.value))
