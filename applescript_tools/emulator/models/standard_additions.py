"""Standard Additions: the commands every script has, like `display
dialog`, `do shell script`, `path to`, `the clipboard`, `read`/`write`
and `run script`. They run here even inside `tell application` blocks, as
in AppleScript. Each method is registered by its Apple event code with
`@command`; the interpreter looks commands up with `handler(code)`."""

from __future__ import annotations

import math
import os
import re
from typing import Dict

from applescript_tools.emulator.core import values as V
from applescript_tools.emulator.core.interpreter import preview
from applescript_tools.emulator.core.operators import TEXT_CLASSES
from applescript_tools.emulator.core.render import to_json
from applescript_tools.emulator.models.events import command, commands_of

FOLDERS = {
    "cusr": "{home}", "desk": "{home}/Desktop", "docs": "{home}/Documents", "down": "{home}/Downloads",
    "dlib": "{home}/Library", "asup": "{home}/Library/Application Support", "pref": "{home}/Library/Preferences",
    "temp": "/private/var/folders/xx/T", "apps": "/Applications", "macs": "/System", "trsh": "{home}/.Trash",
    "usrs": "/Users", "boot": "/", "utiƒ": "/Applications/Utilities", "pdoc": "{home}/Pictures",
    "mdoc": "{home}/Movies", "µdoc": "{home}/Music", "pubb": "{home}/Public", "kchn": "{home}/Library/Keychains",
    "scrƒ": "{home}/Library/Scripts", "font": "{home}/Library/Fonts", "empz": "{home}/Library/StartupItems",
}


class StandardAdditions:
    def __init__(self, emu):
        self.emu = emu
        self._commands = commands_of(type(self))  # Apple event code -> method name
        self.handles: Dict[int, dict] = {}  # open for access
        self._next_handle = 0x1F0

    def handler(self, code: str):
        """The method for this command code, or None."""
        name = self._commands.get(code)
        if not name:
            return None
        fn = getattr(self, name)

        def guarded(d, p, frame):
            try:
                return fn(d, p, frame)
            except (V.EmulatorSignal, RecursionError):
                raise
            except Exception as e:  # a bug in the command's model: its result is unknown
                what = name.replace("_", " ")
                return V.Unknown(what, self.emu.model_error("standard additions", what, e))

        return guarded

    @command("sysoexec")
    def do_shell_script(self, d, p, frame):
        return self.emu.shell.run(self.emu.as_text(d), admin=p.get("badm") is True, alter_endings=p.get("alen") is not False)

    @command("sysodlog")
    def display_dialog(self, d, p, frame):
        text = self.emu.as_text(d) if d is not None else ""
        text_s = self.emu.render_text(text)
        buttons = p.get("btns")
        if isinstance(buttons, str):
            buttons = [buttons]
        default_button = p.get("dflt")
        has_answer = "dtxt" in p
        reply = self.emu.answers.dialog(text_s)
        by = "answers"
        if reply is None:
            # Enter: the default answer (or the default button for a dialog without a text field)
            if has_answer:
                default = p.get("dtxt") if isinstance(p.get("dtxt"), str) and p.get("dtxt") else self.emu.answers.profile["dialog_text"]
                context = [f"buttons: {to_json(buttons)}"] + (["hidden answer"] if p.get("htxt") else [])
            else:
                default = self._default_button(buttons, default_button)
                context = [f"button to press, of {to_json(buttons) or ['OK']}"]
            found, typed = self.emu.answers.ask("dialog", text_s, default=default, context=context)
            if found:
                reply, by = ({"text": typed} if has_answer else {"button": typed}), "interactive"
        if reply is None:
            by = "default"
            reply = {}
        if reply.get("cancel"):
            self.emu.event("dialog", text=text_s, buttons=to_json(buttons), answered_by=by, button="Cancel")
            raise V.ASError("User canceled.", -128)
        button = reply.get("button") or self._default_button(buttons, default_button)
        result = V.Record({"bhit": button})
        if has_answer:
            answer = reply.get("text")
            if answer is None:
                default = p.get("dtxt")
                answer = default if isinstance(default, str) and default else self.emu.answers.profile["dialog_text"]
            result.fields["ttxt"] = answer
        if "givu" in p:
            result.fields["gavu"] = False
        if by == "default" and has_answer:
            self.emu.answers.note_unanswered("dialog", text_s, used=result.fields["ttxt"])
        self.emu.event("dialog", text=text_s, title=to_json(p.get("appr")), buttons=to_json(buttons),
                   default_answer=to_json(p.get("dtxt")), hidden_answer=p.get("htxt") or None,
                   reply=to_json(result), answered_by=by)
        return result

    def _default_button(self, buttons, default):
        if isinstance(default, str):
            return default
        if isinstance(buttons, list) and buttons:
            if isinstance(default, int) and 1 <= default <= len(buttons):
                return self.emu.as_text(buttons[default - 1])
            return self.emu.as_text(buttons[-1])
        return "OK"

    @command("sysodisA")
    def display_alert(self, d, p, frame):
        text = self.emu.render_text(self.emu.as_text(d) if d is not None else "")
        buttons = p.get("btns")
        reply = self.emu.answers.dialog(text) or {}
        button = reply.get("button") or self._default_button(buttons if isinstance(buttons, list) else None, p.get("dflt"))
        self.emu.event("dialog", form="alert", text=text, message=to_json(p.get("mesS")), buttons=to_json(buttons),
                   button=button, answered_by="answers" if reply else "default")
        return V.Record({"bhit": button})

    @command("sysonotf")
    def display_notification(self, d, p, frame):
        self.emu.event("notification", text=self.emu.render(d), title=to_json(p.get("appr")), subtitle=to_json(p.get("subt")))
        return V.MISSING

    @command("gtqpchlt")
    def choose_from_list(self, d, p, frame):
        items = d if isinstance(d, list) else [d]
        prompt = self.emu.render_text(p.get("prmp", ""))
        reply = self.emu.answers.dialog(prompt)
        if reply and "text" in reply:
            chosen, by = [reply["text"]], "answers"
        else:
            default = p.get("inSL")
            chosen = default if isinstance(default, list) else [default] if default is not None else items[:1]
            by = "default"
        self.emu.event("dialog", form="choose from list", text=prompt, items=to_json(items), reply=to_json(chosen), answered_by=by)
        return chosen

    def _choose(self, kind, path, p):
        prompt = self.emu.render_text(p.get("prmp", p.get("prmt", "")))
        self.emu.event("dialog", form=kind, text=prompt, reply=path, answered_by="default")
        return V.FileRef(path, "alias")

    @command("sysostdf")
    def choose_file(self, d, p, frame):
        return self._choose("choose file", self.emu.home + "/Documents/document.txt", p)

    @command("sysostfl")
    def choose_folder(self, d, p, frame):
        return self._choose("choose folder", self.emu.home + "/Documents/", p)

    @command("sysonwfl")
    def choose_file_name(self, d, p, frame):
        return self._choose("choose file name", self.emu.home + "/Documents/untitled", p)

    @command("sysottos")
    def say(self, d, p, frame):
        self.emu.event("say", text=self.emu.render(d))
        return V.MISSING

    @command("sysobeep")
    def beep(self, d, p, frame):
        return V.MISSING

    @command("sysodela")
    def delay(self, d, p, frame):
        n = self.emu.as_number(d) if d is not None else 0
        if not V.is_unknown(n):
            self.emu.advance_clock(n)
        self.emu.event("delay", seconds=to_json(n))
        return V.MISSING

    @command("misccurd")
    def current_date(self, d, p, frame):
        return V.ASDate(self.emu.clock)

    @command("sysoGMT")
    def time_to_GMT(self, d, p, frame):
        return 0

    @command("sysosigt")
    def system_info(self, d, p, frame):
        pr = self.emu.answers.profile
        self.emu.event("system_info")
        return V.Record({
            "siav": "2.8", "sisv": pr["os_version"], "sisn": pr["user"], "siln": pr["long_user"],
            "siid": pr["uid"], "siul": pr["locale"], "home": self.emu.vfs.posix_to_hfs(self.emu.home + "/"),
            "sibv": pr["boot_volume"], "sicn": pr["computer_name"], "ldsa": pr["hostname"] + ".local",
            "siip": pr["ip"], "siea": pr["mac"], "sict": pr["cpu"], "sics": -1, "sipm": pr["memory_mb"],
        })

    @command("fndrgstl")
    def system_attribute(self, d, p, frame):
        env = self.emu.environment()
        if d is None:
            return list(env)
        name = self.emu.as_text(d)
        if V.is_unknown(name):
            return V.Unknown(f"system attribute {self.emu.render(name)}")
        value = env.get(name)
        if value is None:
            self.emu.answers.note_unanswered("system_attribute", name)
        self.emu.event("system_attribute", name=name, value=value)
        return value if value is not None else ""

    @command("earsffdr")
    def path_to(self, d, p, frame):
        path = None
        if isinstance(d, V.Constant):
            key = d.code[-4:]
            if key == "egfp":  # frontmost application
                path = f"/Applications/{self.emu.answers.profile.get('frontmost_app', 'Finder')}.app/"
            elif key in FOLDERS:
                path = FOLDERS[key].format(home=self.emu.home) + "/"
                dom = p.get("from")
                if isinstance(dom, V.Constant) and dom.code.endswith(("flds", "fldl")) and path.startswith(self.emu.home):
                    path = path[len(self.emu.home):] or "/"
        elif isinstance(d, (V.ScriptObject, V.ObjCRef)) or d is None:
            path = self.emu.script_path or self.emu.home + "/Downloads/script.scpt"
        elif isinstance(d, V.AppObject):
            path = f"/Applications/{d.name}.app/"
        if path is None:
            path = "/" + self.emu.render(d) + "/"
        self.emu.event("path_to", what=self.emu.render(d), path=path)
        ref = V.FileRef(path, "alias")
        if p.get("rtyp") is not None and isinstance(p["rtyp"], V.Constant) and p["rtyp"].code in TEXT_CLASSES:
            return self.emu.as_text(ref)
        return ref

    @command("sysorpth")
    def path_to_resource(self, d, p, frame):
        base = self.emu.script_path or self.emu.home + "/Downloads/script.scptd"
        path = f"{base.rstrip('/')}/Contents/Resources/{self.emu.as_text(d)}"
        self.emu.event("path_to", what="resource " + self.emu.render(d), path=path)
        return V.FileRef(path, "alias")

    @command("sysontoc")
    def ASCII_character(self, d, p, frame):
        n = self.emu.as_number(d)
        if V.is_unknown(n):
            return V.Unknown(f"ASCII character {self.emu.render(n)}")
        n = int(n)
        return bytes([n]).decode("mac_roman") if 0 <= n < 256 else ""

    @command("sysocton")
    def ASCII_number(self, d, p, frame):
        t = self.emu.as_text(d)
        if V.is_unknown(t) or not t:
            return V.Unknown("ASCII number")
        try:
            return t[0].encode("mac_roman")[0]
        except UnicodeEncodeError:
            return ord(t[0])

    @command("sysooffs")
    def offset(self, d, p, frame):
        needle, hay = self.emu.as_text(p.get("psof", "")), self.emu.as_text(p.get("psin", ""))
        if V.is_unknown(needle) or V.is_unknown(hay):
            return V.Unknown("offset")
        return self.emu.fold(hay).find(self.emu.fold(needle)) + 1

    @command("sysorand")
    def random_number(self, d, p, frame):
        lo, hi = p.get("from"), p.get("to  ")
        if d is not None and hi is None:
            hi = d
        if "seed" in p:
            self.emu.rng.seed(str(p["seed"]))
        lo = 0 if lo is None else self.emu.as_number(lo)
        if hi is None:
            value = self.emu.rng.random()
        else:
            hi = self.emu.as_number(hi)
            if isinstance(lo, int) and isinstance(hi, int):
                value = self.emu.rng.randint(min(lo, hi), max(lo, hi))
            else:
                value = self.emu.rng.uniform(lo, hi)
        self.emu.generated.append(("random", self.emu.as_text(value)))
        return value

    @command("sysorond")
    def round(self, d, p, frame):
        n = self.emu.as_number(d)
        if V.is_unknown(n):
            return n
        mode = p.get("dire")
        code = mode.code[-4:] if isinstance(mode, V.Constant) else "rndN"
        if code == "rndU":
            return math.ceil(n)
        if code == "rndD":
            return math.floor(n)
        if code == "rndZ":
            return int(n)
        if code == "rndS":
            return int(math.floor(abs(n) + 0.5)) * (1 if n >= 0 else -1)
        return int(round(n))

    @command("JonsgClp")
    def the_clipboard(self, d, p, frame):
        self.emu.event("clipboard_read", value=self.emu.clipboard)
        return self.emu.clipboard

    @command("JonspClp")
    def set_the_clipboard(self, d, p, frame):
        self.emu.clipboard = d
        self.emu.event("clipboard_write", value=to_json(d))
        return V.MISSING

    @command("GURLGURL")
    def open_location(self, d, p, frame):
        self.emu.event("network", tool="open location", urls=[self.emu.render_text(self.emu.as_text(d))])
        return V.MISSING

    @command("sysocpls")
    def scripting_components(self, d, p, frame):
        return ["AppleScript", "JavaScript"]

    @command("earslvol")
    def list_disks(self, d, p, frame):
        return [self.emu.answers.profile["boot_volume"]]

    @command("earslfdr")
    def list_folder(self, d, p, frame):
        path = self._file_path(d)
        names, assumed = self.emu.vfs.list_probed(path)
        self.emu.event("list_folder", path=path, entries=names[:50], assumed=assumed or None)
        return names

    @command("sysonfo4")
    def info_for(self, d, p, frame):
        path = self._file_path(d)
        self.emu.event("file_info", path=path)
        return V.Unknown(f"info for {path}")

    # ---- file I/O -----------------------------------------------------------

    def _file_path(self, v) -> str:
        if isinstance(v, V.FileRef):
            return v.path
        if isinstance(v, int) and v in self.handles:
            return self.handles[v]["path"]
        t = self.emu.as_text(v)
        return self.emu.vfs.norm(t) if isinstance(t, str) else self.emu.render(t)

    @command("rdwropen")
    def open_for_access(self, d, p, frame):
        path = self._file_path(d)
        h = self._next_handle
        self._next_handle += 1
        write = p.get("perm") is True
        self.handles[h] = {"path": path, "write": write, "pos": 0}
        self.emu.event("file_open", path=path, write=write, handle=h)
        return h

    @command("rdwrclos")
    def close_access(self, d, p, frame):
        if isinstance(d, int):
            self.handles.pop(d, None)
        return V.MISSING

    @command("rdwrwrit")
    def write(self, d, p, frame):
        target = p.get("refn")
        path = self._file_path(target)
        h = self.handles.get(target) if isinstance(target, int) else None
        if isinstance(d, V.RawData):
            data = d.data
        else:
            t = self.emu.as_text(d)
            data = V.Unknown(self.emu.render(t)) if V.is_unknown(t) else t.encode("utf-8")
        start = p.get("wrat")
        append = isinstance(start, V.Constant) and start.code.endswith("eof ")
        offset = None
        if isinstance(start, int) and not isinstance(start, bool):
            offset = start - 1
        elif h is not None and not append:
            offset = h["pos"]
        seq = self.emu.event("file_write", path=path, size=None if isinstance(data, V.Unknown) else len(data),
                         preview=preview(data))
        f = self.emu.vfs.write(path, data, append=append, offset=offset, seq=seq)
        if h is not None and not isinstance(data, V.Unknown) and not isinstance(f.data, V.Unknown):
            h["pos"] = len(f.data) if append else (offset or 0) + len(data)
        return V.MISSING

    @command("rdwrread")
    def read(self, d, p, frame):
        path = self._file_path(d)
        f = self.emu.vfs.read(path)
        seq = self.emu.event("file_read", path=path)
        if f is None or isinstance(f.data, V.Unknown):
            self.emu.answers.note_unanswered("file", path)
            self.emu.update_event(seq, answered_by="unanswered")
            return V.Unknown(f"contents of {path}", seq)
        data = f.data
        if isinstance(p.get("rdfr"), int):
            data = data[: p["rdfr"]]
        as_cls = p.get("as  ")
        if isinstance(as_cls, V.Constant) and as_cls.code in ("rdat", "data"):
            return V.RawData("rdat", data)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("mac_roman")
        if "rdut" in p:
            stop = self.emu.as_text(p["rdut"])
            if isinstance(stop, str) and stop in text:
                text = text[: text.index(stop) + len(stop)]
        if "deli" in p:
            delims = p["deli"] if isinstance(p["deli"], list) else [p["deli"]]
            delims = [x for x in delims if isinstance(x, str) and x]
            if delims:
                return re.split("|".join(re.escape(x) for x in delims), text)
        self.emu.update_event(seq, answered_by="vfs", size=len(data))
        return text

    @command("rdwrgeof")
    def get_eof(self, d, p, frame):
        f = self.emu.vfs.read(self._file_path(d))
        return 0 if f is None or isinstance(f.data, V.Unknown) else len(f.data)

    @command("rdwrseof")
    def set_eof(self, d, p, frame):
        path = self._file_path(d)
        f = self.emu.vfs.read(path)
        n = p.get("set2", 0)
        if f is not None and isinstance(f.data, bytes) and isinstance(n, int):
            f.data = f.data[:n]
            f.written = True
        elif f is None and n == 0:
            self.emu.vfs.write(path, b"", seq=self.emu.event("file_write", path=path, size=0, via="set eof"))
        return V.MISSING

    # ---- nested scripts ------------------------------------------------------

    @command("sysodsct")
    def run_script(self, d, p, frame):
        lang = p.get("scsy")
        params = p.get("plst")
        if isinstance(lang, str) and lang.lower() != "applescript":
            seq = self.emu.event("run_script", via="run script", language=lang, source=self.emu.render_text(self.emu.as_text(d))[:4000])
            self.emu.answers.note_unanswered("run_script", self.emu.render_text(self.emu.as_text(d))[:2000])
            return V.Unknown(f"run script in {lang}", seq)
        if isinstance(d, V.ScriptObject):
            self.emu.event("run_script", via="run script", script=d.name)
            return self.emu.run_script_object(d, params)
        if isinstance(d, V.FileRef):
            return self.emu.run_file(d.path, params=params)
        if isinstance(d, V.RawData):
            seq = self.emu.event("run_script", via="run script", data_type=d.type, size=len(d.data))
            script = self.emu.decompile_bytes(d.data, seq)
            if script is None:
                return V.Unknown("run script «data»", seq)
            return self.emu.run_nested(script, f"<run script data #{seq}>", seq, params)
        t = self.emu.as_text(d)
        if V.is_unknown(t):
            seq = self.emu.event("run_script", via="run script", source=self.emu.render_text(t)[:4000], answered_by="unanswered")
            return V.Unknown("run script result", seq)
        return self.emu.run_source(t, params=params)

    @command("sysoload")
    def load_script(self, d, p, frame):
        path = self._file_path(d)
        seq = self.emu.event("load_script", path=path)
        script = self.emu.load_compiled(path, seq)
        if script is None:
            return V.Unknown(f"load script {path}", seq)
        return self.emu.build_script(script, f"<loaded {os.path.basename(path)}>")

    @command("sysostor")
    def store_script(self, d, p, frame):
        path = self._file_path(p.get("fpth"))
        seq = self.emu.event("file_write", path=path, via="store script")
        self.emu.vfs.write(path, V.Unknown(f"stored script {self.emu.render(d)}"), seq=seq)
        return V.MISSING
