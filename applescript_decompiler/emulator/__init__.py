"""Emulate decompiled AppleScript without running it.

    from applescript_decompiler.emulator import emulate_file, load_answers
    report = emulate_file("sample.scpt", answers=load_answers("answers.json"))

See docs/emulator.md.
"""

from applescript_decompiler.emulator.mac.answers import Answers, load_answers
from applescript_decompiler.emulator.core.interpreter import Emulator
from applescript_decompiler.emulator.cli import emulate_file

__all__ = ["Answers", "Emulator", "emulate_file", "load_answers"]
