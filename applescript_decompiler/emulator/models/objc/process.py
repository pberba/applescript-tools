"""NSTask and NSPipe (the command runs through the shell emulation) and
NSProcessInfo (from the fake Mac)."""

from __future__ import annotations

import posixpath
import shlex

from applescript_decompiler.emulator.core import values as V
from applescript_decompiler.emulator.models.objc.runtime import new


class Process:
    """Mixed into ObjCBridge: `self.emu`, and its helpers (`text`, `path`,
    `string`, `data`, `download`, `read_file`, `write_file`)."""

    # ---- NSTask / NSPipe ---------------------------------------------------------------------

    def c_NSPipe_pipe(self):
        return new("NSPipe", None, "«NSPipe»", data=b"")

    def i_NSPipe_fileHandleForReading(self, p):
        return new("NSFileHandle", None, "«NSFileHandle»", pipe=p)

    def i_NSFileHandle_readDataToEndOfFile(self, h):
        pipe = h.state.get("pipe")
        data = pipe.state.get("data", b"") if pipe is not None else b""
        if isinstance(data, V.Unknown):
            return data
        return self.data(data, "«NSData from NSTask output»")

    i_NSFileHandle_readDataToEndOfFileAndReturnError_ = i_NSFileHandle_readDataToEndOfFile

    def c_NSTask_launchedTaskWithLaunchPath_arguments_(self, path, args):
        task = new("NSTask", None, "«NSTask»", path=self.text(path), args=[self.text(a) for a in args or []])
        self.i_NSTask_launch(task)
        return task

    def i_NSTask_setLaunchPath_(self, t, path):
        t.state["path"] = self.text(path)
        return V.MISSING

    def i_NSTask_setExecutableURL_(self, t, url):
        t.state["path"] = self.path(url)
        return V.MISSING

    def i_NSTask_setArguments_(self, t, args):
        t.state["args"] = [self.text(a) for a in (args if isinstance(args, list) else [args])]
        return V.MISSING

    def i_NSTask_setCurrentDirectoryPath_(self, t, path):
        t.state["cwd"] = self.text(path)
        return V.MISSING

    def i_NSTask_setStandardOutput_(self, t, pipe):
        t.state["stdout"] = pipe
        return V.MISSING

    def i_NSTask_launch(self, t):
        path, args = t.state.get("path", "?"), t.state.get("args", [])
        name = posixpath.basename(path)
        if name in ("sh", "bash", "zsh") and len(args) >= 2 and args[0] == "-c":
            command = args[1]
        else:
            command = shlex.join([path] + list(args))
        out = self.emu.shell.run(command, via="NSTask", alter_endings=False, raise_errors=False)
        pipe = t.state.get("stdout")
        if isinstance(pipe, V.ObjCRef):
            pipe.state["data"] = out if isinstance(out, V.Unknown) else out.encode("utf-8") + b"\n"
        t.state["status"] = 0
        return V.MISSING

    def i_NSTask_launchAndReturnError_(self, t, error=None):
        self.i_NSTask_launch(t)
        return True

    def i_NSTask_waitUntilExit(self, t):
        return V.MISSING

    def i_NSTask_terminationStatus(self, t):
        return t.state.get("status", 0)

    def i_NSTask_isRunning(self, t):
        return False

    # ---- NSProcessInfo ----------------------------------------------------------------------

    def c_NSProcessInfo_processInfo(self):
        return new("NSProcessInfo", None, "«NSProcessInfo»")

    def i_NSProcessInfo_environment(self, pi):
        self.emu.event("system_attribute", name="(environment)", via="NSProcessInfo")
        return new("NSDictionary", V.Record(dict(self.emu.mac.environment())))

    def i_NSProcessInfo_hostName(self, pi):
        return self.string(self.emu.answers.profile["hostname"])

    def i_NSProcessInfo_operatingSystemVersionString(self, pi):
        p = self.emu.answers.profile
        return self.string(f"Version {p['os_version']} (Build {p['build_version']})")
