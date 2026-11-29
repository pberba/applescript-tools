"""The fake Mac a script runs on: its disk, clock, clipboard, random numbers
and the identity in the profile. One machine is shared by everything the
script talks to (AppleScript itself, the shell, apps, ObjC), so a file
`do shell script` writes is the file Finder lists and NSFileManager reads.
Built from `default_mac.toml` and the answers file (`Answers`)."""

from __future__ import annotations

import datetime as _dt
import os
import random
from typing import Dict, List

from applescript_decompiler.emulator.mac.answers import Answers
from applescript_decompiler.emulator.mac.vfs import VFS, VFile


class Machine:
    def __init__(self, answers: Answers, assume_files: bool = False):
        self.answers = answers
        prof = answers.profile
        self.profile = prof
        self.home = prof.get("home") or f"/Users/{prof['user']}"
        self.vfs = VFS(self.home, prof["boot_volume"], folders=answers.folders, assume_rules=answers.assume_rules,
                       assume_default=answers.assume_default)
        for path, content in answers.fs_files.items():  # [filesystem.files]
            data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
            self.vfs.files[self.vfs.norm(path)] = VFile(data=data)
            self.vfs.mkdir(os.path.dirname(self.vfs.norm(path)))
        self.vfs.assume = assume_files  # --assume-files: probed paths exist
        for app in prof.get("applications", []):
            self.vfs.mkdir(f"/Applications/{app}/Contents")
        clock = answers.clock
        self.clock = _dt.datetime.fromisoformat(clock) if clock else _dt.datetime(2026, 1, 5, 9, 30, 0)
        self.rng = random.Random(0)  # seeded: the same "random" numbers every run
        self.clipboard = prof.get("clipboard", "")
        self.generated: List[tuple] = []  # (kind, text) of values made up here: random numbers, UUIDs

    def advance_clock(self, seconds: float):
        """`delay`, `sleep`: time passes without waiting."""
        try:
            self.clock += _dt.timedelta(seconds=float(seconds))
        except (OverflowError, ValueError):
            pass

    def environment(self) -> Dict[str, str]:
        """The process environment (`system attribute`, `$HOME` in the shell)."""
        p = self.profile
        env = {"HOME": self.home, "USER": p["user"], "LOGNAME": p["user"], "SHELL": "/bin/zsh",
               "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TMPDIR": "/private/var/folders/xx/T/",
               "LANG": p["locale"] + ".UTF-8"}
        env.update(self.answers.system_attributes)
        return env
