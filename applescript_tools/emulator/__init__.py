"""Emulate decompiled AppleScript without running it.

    from applescript_tools.emulator import emulate_file, load_answers
    report = emulate_file("sample.scpt", answers=load_answers("answers.json"))

See docs/emulator.md.
"""

from applescript_tools.emulator.mac.answers import Answers, load_answers
from applescript_tools.emulator.core.interpreter import Emulator
from applescript_tools.emulator.cli import emulate_file
from applescript_tools.emulator.observer import BranchOutcome, EmulationObserver

__all__ = ["Answers", "BranchOutcome", "EmulationObserver", "Emulator", "emulate_file", "load_answers"]
