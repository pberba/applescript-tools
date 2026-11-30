"""Types shared by the mini shell, its built-in commands and the recon
commands."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List

from applescript_tools.emulator.core.values import EmulatorSignal


# how an unknown part of a command is written when the command is still
# parsed for its IOCs (`"curl " & «unknown»`): one word, no shell syntax
def unknown_placeholder(i: int) -> str:
    return f"«unknown{i}»"


UNKNOWN_PLACEHOLDER = re.compile(r"«unknown\d+»")


class Unhandled(EmulatorSignal):
    """The mini shell can't answer this. `noted`: the innermost question
    (an unknown program, a URL, an unsupported script) is already in the
    unanswered list, so callers don't add the whole command too."""

    def __init__(self, reason: str, noted: bool = False):
        super().__init__(reason)
        self.noted = noted


class LoopBreak(EmulatorSignal):
    pass


class LoopContinue(EmulatorSignal):
    pass


@dataclass
class ShellResult:
    stdout: str
    exit: int = 0


@dataclass
class ShellContext:
    """Shared by a command and the shells nested in it (`$(…)`, `| bash`)."""

    expanded: List[str] = field(default_factory=list)  # each command after expansion, as run
    decoded: List[str] = field(default_factory=list)  # scripts fed to sh/bash/zsh (e.g. decoded base64)
    probe: bool = False  # the command has unknown parts: record, but answer and write nothing
    profile_used: List[str] = field(default_factory=list)  # commands answered from the fake profile


def split_failure(reply: str):
    """A typed shell reply: `!output` (or `!`) means the command fails with
    exit status 1."""
    if reply.startswith("!"):
        return reply[1:], 1
    return reply, 0
