"""`do shell script` (and Terminal's `do script`, NSTask): the answers
file first, then the mini shell (`minishell.py`), then the -i prompt, else
the output is unknown. Nothing is executed."""

from __future__ import annotations

from typing import Optional

from applescript_tools.emulator.core import values as V
from applescript_tools.emulator.models.shell.common import unknown_placeholder
from applescript_tools.emulator.models.shell.minishell import MiniShell, ShellContext, Unhandled, split_failure


class Shell:
    def __init__(self, emu):
        self.emu = emu

    def run(self, cmd, via: Optional[str] = None, admin: bool = False, alter_endings: bool = True,
              raise_errors: bool = True, record_stdout: bool = True):
        """Answer a shell command (`do shell script`, Terminal's `do script`,
        NSTask): answers file, then the mini shell, then --interactive, else
        unknown. Nothing is executed."""
        rendered = cmd if isinstance(cmd, str) else cmd.render()
        seq = self.emu.event("shell", command=rendered, via=via, admin=admin or None)
        reply, by = self.emu.answers.shell(rendered), "answers"
        inner_question = False
        ctx = None
        if reply is None:
            ctx = ShellContext(probe=not isinstance(cmd, str))
            # unknown parts become one-word placeholders, so the probe still parses
            text = cmd if isinstance(cmd, str) else "".join(
                p if isinstance(p, str) else unknown_placeholder(i) for i, p in enumerate(cmd.parts, 1))
            try:
                res = MiniShell(self.emu, ctx=ctx).run(text)
                if not ctx.probe:
                    reply, by = {"stdout": res.stdout, "exit": res.exit, "stderr": ""}, "builtin"
            except Unhandled as e:
                self.emu.update_event(seq, unhandled=str(e))
                inner_question = e.noted
            except (V.EmulatorSignal, RecursionError):
                raise
            except Exception as e:  # a bug in the mini shell: the command stays unanswered
                self.emu.model_error("shell", rendered, e)
                self.emu.update_event(seq, unhandled="emulator error")
            finally:
                # what the command does once decoded: for the trace and the IOCs
                # (also when the analyst stops at a prompt inside it)
                if ctx.decoded:
                    self.emu.update_event(seq, decoded=ctx.decoded)
                if ctx.profile_used:
                    self.emu.update_event(seq, profile=ctx.profile_used)
                if ctx.expanded and ctx.expanded != [text.strip()]:
                    self.emu.update_event(seq, expanded=ctx.expanded)
        if reply is None and not inner_question and isinstance(cmd, str):
            # (a part already asked: an unknown program, a URL, a decoded script)
            found, text = self.emu.answers.ask("shell", rendered, default="", context=[self.emu.current_source()])
            if found:
                out, status = split_failure(text)
                reply, by = {"stdout": out, "exit": status, "stderr": ""}, "interactive"
        if reply is None or "stdout" not in reply and reply.get("exit", 0) == 0:
            if not inner_question and isinstance(cmd, str):
                # (a part was asked instead: an unknown program, a URL, a decoded script)
                self.emu.answers.note_unanswered("shell", rendered)
            self.emu.update_event(seq, answered_by="unanswered")
            return V.Unknown(f"do shell script {_short(rendered, 120)!r}", seq, present=True)  # always text
        if by == "builtin" and ctx is not None and ctx.profile_used:
            by = "profile"  # (some of) the output is the fake profile's
        if reply.get("exit", 0):
            self.emu.update_event(seq, answered_by=by, exit=reply["exit"], stderr=reply.get("stderr"))
            if raise_errors:
                raise V.ASError(reply.get("stderr") or "The command exited with a non-zero status.", reply["exit"])
            return reply.get("stdout", "")
        out = reply.get("stdout", "")
        if out.endswith("\n"):
            out = out[:-1]
        if alter_endings:
            out = out.replace("\r\n", "\r").replace("\n", "\r")
        self.emu.update_event(seq, answered_by=by, stdout=out[:4000] if record_stdout else None)
        return out


def _short(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n] + "…"
