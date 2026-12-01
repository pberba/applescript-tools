"""Fake answers: what the emulated environment replies when a script asks
it for something (a dialog, a shell command's output, an app property).

Answers come from, in order: the answers file, the emulator's built-ins
(e.g. `echo`, `base64`), the default Mac profile, an interactive prompt
(`--interactive`), and finally an `Unknown` placeholder. Every answer is
recorded with where it came from, and every question left unanswered is
listed so it can be added to the answers file.

Answers file (TOML, or JSON with the same structure)::

    clock = "2026-01-05T09:30:00"

    [profile]                                 # overrides of DEFAULT_PROFILE
    user = "alice"

    [[shell]]
    match = "sw_vers -productVersion"         # exact
    stdout = "15.1"

    [[shell]]
    match = "curl *"                          # glob
    stdout_file = "stage2.txt"                # relative to the answers file

    [[shell]]
    match = '/^ls (.*)$/'                     # regex (literal string: no escaping)
    stdout = ["a", "b"]                       # one per call, last repeats
    exit = 0

    [[dialogs]]
    match = "/project name/i"                 # matched on the dialog text
    answers = ["demo"]                        # text returned
    button = "OK"

    [apps."System Events"]
    "name of every process" = ["Finder", "Dock"]

    [filesystem.files]                        # (or the older [files])
    "/tmp/config.txt" = "contents"

    [system_attributes]
    LANG = "en_US.UTF-8"
"""

from __future__ import annotations

import fnmatch
import json
import os
from pathlib import Path
import re
import sys
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

def _toml():
    try:
        import tomllib  # Python 3.11+
    except ImportError:  # Python 3.10: the tomli backport (a dependency there)
        import tomli as tomllib  # type: ignore
    return tomllib


DEFAULTS_PATH = Path(__file__).parent / "data" / "default_mac.toml"


def load_defaults() -> dict:
    """The fake Mac: data/default_mac.toml (profile, filesystem, sysctl,
    --assume-files rules)."""
    return _toml().loads(DEFAULTS_PATH.read_text(encoding="utf-8"))


DEFAULTS = load_defaults()
DEFAULT_PROFILE = dict(DEFAULTS["profile"])


# what --interactive can ask about; unknown conditions ("if") are always asked
ASK_KINDS = ("shell", "if", "all-conditionals", "dialog", "url", "app")
UNANSWERED = "?"  # an answers-file value that means "not answered yet", as `?` at the -i prompt
DEFAULT_ASK = ("shell", "url")  # what -i asks about without --ask (unknown ifs are always asked)


class UserStop(BaseException):
    """The analyst stopped the emulation at a prompt (Ctrl-D, Ctrl-C)."""


def parse_bool(v) -> Optional[bool]:
    if isinstance(v, bool):
        return v
    t = str(v).strip().lower()
    if t in ("t", "true", "y", "yes", "1", "then"):
        return True
    if t in ("f", "false", "n", "no", "0", "else"):
        return False
    return None


def _is_placeholder(value, in_list: bool = False) -> bool:
    """`"?"`, or `["?"]` for a dialog's `answers`. A literal question mark
    is still possible elsewhere as a one-item list: `stdout = ["?"]`."""
    return value == UNANSWERED or (in_list and value == [UNANSWERED])


def _without_placeholders(data: dict) -> dict:
    """The answers file without its `"?"` entries: rules, files, app
    properties and attributes that --update-answers wrote and nobody filled
    in yet. They stay questions."""
    data = dict(data)

    def keep(rules, *fields, unless=()):
        out = []
        for r in rules or []:
            answer = next((r[f] for f in fields if f in r), None)
            if _is_placeholder(answer, in_list="answers" in fields) and not any(r.get(u) for u in unless):
                continue
            out.append(r)
        return out

    data["shell"] = keep(data.get("shell"), "stdout", unless=("stdout_file",))
    data["dialogs"] = keep(data.get("dialogs"), "answers", "answer", unless=("button", "cancel"))
    data["urls"] = keep(data.get("urls"), "body", unless=("body_file",))
    data["conditions"] = keep(data.get("conditions"), "value")
    data["apps"] = {app: {k: v for k, v in (table or {}).items() if not _is_placeholder(v)}
                    for app, table in (data.get("apps") or {}).items()}
    if isinstance(data.get("filesystem"), dict):
        fs = dict(data["filesystem"])
        fs["files"] = {k: v for k, v in (fs.get("files") or {}).items() if not _is_placeholder(v)}
        data["filesystem"] = fs
    for section in ("files", "system_attributes"):
        data[section] = {k: v for k, v in (data.get(section) or {}).items() if not _is_placeholder(v)}
    return data


class Answers:
    def __init__(self, data: Optional[dict] = None, base_dir: str = ".", interactive: bool = False,
                 ask_kinds=DEFAULT_ASK, input_fn=None):
        data = data or {}
        self.base_dir = base_dir
        self.interactive = interactive
        self.ask_kinds = set(ASK_KINDS) if "all" in ask_kinds else set(ask_kinds) | {"if"}
        self._input = input_fn  # for tests: a function returning the next line (raise EOFError to stop)
        self.typed: List[dict] = []
        self.before_prompt = None  # set by the emulator: prints the trace so far
        self.display = None  # set by the emulator: how questions are shown (defanged with --defang all)
        data = _without_placeholders(data)  # "?" entries are questions still open
        self.condition_rules = [_Rule(r) for r in data.get("conditions") or []]
        self.profile = dict(DEFAULT_PROFILE)
        self.profile.update(data.get("profile") or {})
        self.clock = data.get("clock") or DEFAULTS.get("clock")
        # the virtual disk: the default folders and files, plus the answers file's
        fs, user_fs = DEFAULTS.get("filesystem") or {}, data.get("filesystem") or {}
        self.folders = list(fs.get("folders") or []) + list(user_fs.get("folders") or [])
        self.fs_files = dict(fs.get("files") or {})
        self.fs_files.update(user_fs.get("files") or {})
        self.fs_files.update(data.get("files") or {})  # the old top-level [files] section
        self.sysctl = dict(DEFAULTS.get("sysctl") or {})
        self.sysctl.update(data.get("sysctl") or {})
        assume, user_assume = DEFAULTS.get("assume_files") or {}, data.get("assume_files") or {}
        self.assume_rules = list(user_assume.get("rules") or []) + list(assume.get("rules") or [])
        self.assume_default = user_assume.get("default_entry") or assume.get("default_entry") or "emulated"
        self.shell_rules = [_Rule(r) for r in data.get("shell") or []]
        self.dialog_rules = [_Rule(r) for r in data.get("dialogs") or []]
        self.url_rules = [_Rule(r) for r in data.get("urls") or []]
        self.apps: Dict[str, Dict[str, Any]] = data.get("apps") or {}
        self.system_attributes: Dict[str, str] = data.get("system_attributes") or {}
        self.unanswered: List[dict] = []
        self._unanswered_keys = set()

    # ---- lookups -----------------------------------------------------

    def shell(self, command: str) -> Optional[dict]:
        """A reply for a whole `do shell script` command: {stdout, exit,
        stderr, rule}, or None."""
        for rule in self.shell_rules:
            if rule.matches(command):
                return rule.reply(self.base_dir)
        return None

    def url(self, url: str) -> Optional[bytes]:
        """The body of a download (curl, NSData dataWithContentsOfURL:), or None."""
        for rule in self.url_rules:
            if rule.matches(url):
                spec = rule.spec
                if "body_file" in spec:
                    with open(os.path.join(self.base_dir, spec["body_file"]), "rb") as f:
                        return f.read()
                return str(spec.get("body", "")).encode("utf-8")
        return None

    def dialog(self, text: str) -> Optional[dict]:
        for rule in self.dialog_rules:
            if rule.matches(text):
                return rule.reply(self.base_dir)
        return None

    def app_get(self, app: str, spec: str):
        """(found, value) for `get <spec>` sent to `app`."""
        table = self.apps.get(app) or {}
        for key, value in table.items():
            if _match(key, spec):
                return True, value
        return False, None

    # ---- interactive -------------------------------------------------

    def wants(self, kind: str) -> bool:
        """Whether --interactive asks about this kind of question."""
        return self.interactive and kind in self.ask_kinds and (self._input is not None or sys.stdin.isatty())

    def ask(self, kind: str, key: str, default: str = "", context=(), app: Optional[str] = None,
            default_exit: int = 0, extra: Optional[dict] = None):
        """(found, reply) typed by the analyst. Enter gives `default`, `?`
        leaves the value unknown (found is False), Ctrl-D/Ctrl-C stop the
        emulation (UserStop). Replies are reused for the same question."""
        if not self.wants(kind):
            return False, None
        if self.before_prompt is not None:
            self.before_prompt()  # the trace since the last prompt, for context
        out = sys.stderr
        from applescript_tools.emulator.analysis.report import printable

        display = self.display or (lambda text: text)  # --defang all: defanged on screen, raw in rules

        def show(text):
            return printable(display(text))  # and no control characters of the script's on screen
        print(f"\n[{kind}] {show(key)}" + (f"   ({app})" if app else ""), file=out)
        for line in context:
            if line:
                print(f"    {show(line)}", file=out)
        shown = default.rstrip("\n") if isinstance(default, str) else str(default)
        if "\n" in shown or len(shown) > 70:
            # a long default (system_profiler, ioreg …): show it above the prompt
            lines = shown.splitlines()
            print("    default reply:", file=out)
            for line in lines[:15]:
                print(f"      | {show(line)}", file=out)
            if len(lines) > 15:
                print(f"      | … {len(lines) - 15} more lines", file=out)
            shown = "the default reply above"
        else:
            shown = repr(shown)
        if default_exit:
            shown += f" (exit {default_exit})"
        hint = ", !… = fails" if kind == "shell" else ""
        print(f"  reply (Enter = {shown}, ? = unknown{hint}, Ctrl-D = stop): ", end="", file=out, flush=True)
        try:
            line = self._input() if self._input is not None else sys.stdin.readline()
        except (EOFError, KeyboardInterrupt):
            raise UserStop()
        if line is None or (self._input is None and line == ""):
            raise UserStop()
        line = line.rstrip("\n")
        if line == "?":
            return False, None
        if line == "":
            self.remember(kind, key, default, app, exit_status=default_exit, extra=extra)
            return True, default  # (the same object: callers can tell Enter from a typed copy)
        reply = line.replace("\\n", "\n")
        self.remember(kind, key, reply, app, extra=extra)
        return True, reply

    def remember(self, kind: str, key: str, reply, app: Optional[str] = None, exit_status: int = 0,
                 extra: Optional[dict] = None):
        """Reuse a typed reply for the rest of the run, and keep it for
        --update-answers."""
        if kind == "if" and parse_bool(reply) is None:
            return  # not t/f: asked again
        if kind == "shell" and isinstance(reply, str) and reply.startswith("!") and not exit_status:
            reply, exit_status = reply[1:], 1  # `!…`: the command fails
        self.typed.append({"kind": kind, "key": key, "value": reply, **({"app": app} if app else {}),
                           **({"exit": exit_status} if exit_status else {}), **(extra or {})})
        if kind == "shell":
            self.shell_rules.insert(0, _Rule({"match": key, "exact": True, "stdout": reply, "exit": exit_status}))
        elif kind == "dialog":
            self.dialog_rules.insert(0, _Rule({"match": key, "exact": True, "answers": [reply]}))
        elif kind == "url":
            self.url_rules.insert(0, _Rule({"match": key, "exact": True, "body": reply}))
        elif kind == "app" and app:
            self.apps.setdefault(app, {})[key] = reply
        elif kind == "if":
            self.condition_rules.insert(0, _Rule({"match": key, "exact": True, "value": reply, **(extra or {})}))

    def condition(self, text: str, known: Optional[bool] = None) -> Optional[bool]:
        """The branch for an `if` (`[[conditions]]`): rules without `known`
        answer unknown conditions; rules with `known = true/false` answer the
        condition when it evaluates to that value (to flip or keep it)."""
        for rule in self.condition_rules:
            rule_known = rule.spec.get("known")
            if (parse_bool(rule_known) if rule_known is not None else None) == known and rule.matches(text):
                return parse_bool(rule.spec.get("value"))
        return None

    def note_unanswered(self, kind: str, key: str, **extra):
        if (kind, key) in self._unanswered_keys:
            return
        self._unanswered_keys.add((kind, key))
        self.unanswered.append({"kind": kind, "key": key, **extra})

    # ---- template ----------------------------------------------------

    def template(self) -> dict:
        """An answers skeleton for every question left unanswered."""
        return template_for(self.unanswered, self.typed)


def _entries(unanswered: List[dict], typed=()):
    """The answers-file entries for replies typed in --interactive and for
    questions nothing answered (with the value "?"). Each is (kind, where,
    key, value, typed): kind "array" with where = the section and value =
    the rule, or kind "table" with where = the table's path and value = the
    reply."""
    seen = set()

    def rule(key, **reply):
        r = {"match": key}
        if any(ch in key for ch in "*?[") or re.fullmatch(r"/.*/[imsx]*", key, re.S):
            r["exact"] = True  # the text is not a pattern
        r.update(reply)
        return r

    for q in [dict(q, typed=True) for q in typed] + [dict(q, value=UNANSWERED) for q in unanswered]:
        kind, key, value, was_typed = q["kind"], q["key"], q.get("value", UNANSWERED), q.get("typed", False)
        ident = (kind, key, q.get("app"), q.get("known"))
        if ident in seen:
            continue
        seen.add(ident)
        if kind == "shell":
            extra = {"exit": q["exit"]} if q.get("exit") else {}
            yield "array", "shell", key, rule(key, stdout=value, **extra), was_typed
        elif kind == "dialog":
            yield "array", "dialogs", key, rule(key, answers=[value]), was_typed
        elif kind == "url":
            yield "array", "urls", key, rule(key, body=value), was_typed
        elif kind == "if":
            extra = {"known": q["known"]} if "known" in q else {}
            v = parse_bool(value) if value != UNANSWERED else UNANSWERED
            yield "array", "conditions", key, rule(key, value=v, **extra), was_typed
        elif kind == "app" and q.get("app"):
            yield "table", ("apps", q["app"]), key, value, was_typed
        elif kind == "file":
            yield "table", ("filesystem", "files"), key, value, was_typed
        elif kind == "system_attribute":
            yield "table", ("system_attributes",), key, value, was_typed


def template_for(unanswered: List[dict], typed=()) -> dict:
    """An answers file (as a dict): replies typed in --interactive, then
    every question left unanswered with the value "?"."""
    out: Dict[str, Any] = {}
    for kind, where, key, value, _ in _entries(unanswered, typed):
        if kind == "array":
            out.setdefault(where, []).append(value)
        else:
            table = out
            for part in where:
                table = table.setdefault(part, {})
            table[key] = value
    return out


_NEW_FILE_HEADER = """\
# Answers for osatool emulate (see docs/answers-file.md).
# "?" means not answered yet: replace it with the reply, or leave it and the
# question stays open. --update-answers adds new questions here.
"""


def update_answers_file(path: str, unanswered: List[dict], typed=()) -> tuple:
    """Add the questions nothing answered to the answers file at `path`
    (created if it doesn't exist), each with the value "?", and the replies
    typed in --interactive. A typed reply fills in its question's "?" in
    place. Questions already in the file are left alone, and so is the rest
    of the file, comments included. Returns (added, filled)."""
    exists = os.path.exists(path)
    if path.endswith(".json"):
        data = json.loads(open(path, encoding="utf-8").read()) if exists else {}
        added, filled = _update_dict(data, unanswered, typed)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
        return added, filled
    text = open(path, encoding="utf-8").read() if exists else _NEW_FILE_HEADER
    data = _toml().loads(text)
    lines = text.rstrip("\n").split("\n")
    added = filled = 0
    for kind, where, key, value, was_typed in _entries(unanswered, typed):
        current = _lookup(data, kind, where, key, value)
        if current is _MISSING:
            if kind == "array":
                lines += ["", f"[[{where}]]"] + _rule_lines(value)
            else:
                _insert_into_table(lines, where, f"{_q(key)} = {_q(value)}")
            added += 1
        elif was_typed and _is_placeholder(current, in_list=where == "dialogs") and _fill_in(lines, kind, where, key, value):
            filled += 1
    new_text = "\n".join(lines) + "\n"
    try:
        _toml().loads(new_text)
    except ValueError as e:  # TOMLDecodeError
        raise ValueError(f"can't add the new questions to {path} ({e}); the file is unchanged. Merge "
                         "duplicate tables (e.g. two [filesystem.files] headers) and try again") from e
    with open(path, "w", encoding="utf-8") as f:
        f.write(new_text)
    return added, filled


_MISSING = object()


def _q(value) -> str:
    return json.dumps(value, ensure_ascii=False)  # JSON strings, lists and booleans are valid TOML


def _rule_lines(rule: dict) -> List[str]:
    return [f"{k} = {_q(v)}" for k, v in rule.items()]


def _lookup(data: dict, kind, where, key, value):
    """What the file already has for this question (its answer), or _MISSING."""
    if kind == "array":
        for r in data.get(where) or []:
            if r.get("match") == key and r.get("known") == value.get("known"):
                field = next((f for f in ("stdout", "answers", "answer", "body", "value") if f in r), None)
                return r.get(field) if field else None
        return _MISSING
    table = data
    for part in where:
        table = table.get(part) if isinstance(table, dict) else None
    if where == ("filesystem", "files") and not (isinstance(table, dict) and key in table):
        table = data.get("files")  # the old [files] section
    return table[key] if isinstance(table, dict) and key in table else _MISSING


def _table_header(where) -> List[str]:
    """The ways the table's header can be written."""
    names = [".".join(_q(p) if not re.fullmatch(r"[A-Za-z0-9_-]+", p) else p for p in where)]
    names.append(".".join(_q(p) for p in where))
    return names


def _find_header(lines, where) -> int:
    for name in _table_header(where):
        rx = re.compile(r"^\s*\[\s*" + re.escape(name) + r"\s*\]\s*(#.*)?$")
        for i, line in enumerate(lines):
            if rx.match(line):
                return i
    return -1


def _insert_into_table(lines, where, entry: str):
    i = _find_header(lines, where)
    if i < 0:
        lines += ["", f"[{_table_header(where)[0]}]", entry]
    else:
        end = i + 1  # after the table's last entry
        while end < len(lines) and not lines[end].lstrip().startswith("["):
            end += 1
        while end > i + 1 and not lines[end - 1].strip():
            end -= 1
        lines.insert(end, entry)


def _fill_in(lines, kind, where, key, value) -> bool:
    """Replace the "?" of this question with a typed reply, in place."""
    placeholder = (_q(UNANSWERED), _q([UNANSWERED]))
    if kind == "array":
        field, answer = next((f, v) for f, v in value.items() if f in ("stdout", "answers", "body", "value"))
        for i, line in enumerate(lines):
            if line.strip() != f"match = {_q(key)}":
                continue
            j = i + 1
            block = []
            while j < len(lines) and not lines[j].lstrip().startswith("["):
                block.append(j)
                j += 1
            known = [lines[b].split("=", 1)[1].strip() for b in block if lines[b].strip().startswith("known =")]
            if known != ([_q(value["known"])] if "known" in value else []):
                continue
            for b in block:
                name, _, rest = lines[b].partition("=")
                if name.strip() == field and rest.split("#", 1)[0].strip() in placeholder:
                    lines[b] = f"{field} = {_q(answer)}"
                    if value.get("exit"):
                        lines.insert(b + 1, f"exit = {value['exit']}")
                    return True
        return False
    i = _find_header(lines, where)
    if i < 0:
        return False
    for b in range(i + 1, len(lines)):
        if lines[b].lstrip().startswith("["):
            break
        name, _, rest = lines[b].partition("=")
        if name.strip() in (_q(key), key) and rest.split("#", 1)[0].strip() in placeholder:
            lines[b] = f"{_q(key)} = {_q(value)}"
            return True
    return False


def _update_dict(data: dict, unanswered, typed) -> tuple:
    added = filled = 0
    for kind, where, key, value, was_typed in _entries(unanswered, typed):
        current = _lookup(data, kind, where, key, value)
        if current is _MISSING:
            if kind == "array":
                data.setdefault(where, []).append(value)
            else:
                table = data
                for part in where:
                    table = table.setdefault(part, {})
                table[key] = value
            added += 1
        elif was_typed and _is_placeholder(current, in_list=where == "dialogs"):
            if kind == "array":
                for r in data[where]:
                    if r.get("match") == key and r.get("known") == value.get("known"):
                        r.update(value)
            else:
                table = data
                for part in where:
                    table = table[part]
                table[key] = value
            filled += 1
    return added, filled


@dataclass
class _Rule:
    spec: dict
    calls: int = 0

    @property
    def pattern(self):
        m = self.spec.get("match", "*")
        if isinstance(m, dict):  # {text: ...} for dialogs
            m = m.get("text", "*")
        return m

    def matches(self, text: str) -> bool:
        if self.spec.get("exact"):
            return str(self.pattern).strip() == text.strip()
        return _match(self.pattern, text)

    def reply(self, base_dir: str) -> dict:
        s = self.spec
        i = self.calls
        self.calls += 1

        def pick(v):
            if isinstance(v, list):
                return v[min(i, len(v) - 1)] if v else ""
            return v

        out = {"rule": self.pattern}
        if "stdout_file" in s:
            path = os.path.join(base_dir, pick(s["stdout_file"]))
            with open(path, "rb") as f:
                out["stdout"] = f.read().decode("utf-8", errors="replace")
        elif "stdout" in s:
            out["stdout"] = "" if pick(s["stdout"]) is None else str(pick(s["stdout"]))
        out["exit"] = int(pick(s.get("exit", 0)) or 0)
        out["stderr"] = str(pick(s.get("stderr", "")) or "")
        if "answers" in s or "answer" in s:
            out["text"] = str(pick(s.get("answers", s.get("answer"))))
        if "button" in s:
            out["button"] = pick(s["button"])
        if s.get("cancel"):
            out["cancel"] = True
        return out


def _match(pattern: str, text: str) -> bool:
    """`/regex/flags`, a glob (`*`, `?`) or an exact string."""
    pattern = str(pattern)
    m = re.fullmatch(r"/(.*)/([imsx]*)", pattern, re.S)
    if m:
        flags = 0
        for ch in m.group(2):
            flags |= {"i": re.I, "m": re.M, "s": re.S, "x": re.X}[ch]
        return re.search(m.group(1), text, flags) is not None
    if any(ch in pattern for ch in "*?["):
        return fnmatch.fnmatchcase(text, pattern)
    return pattern.strip() == text.strip()


def load_answers(path: Optional[str], interactive: bool = False, ask_kinds=DEFAULT_ASK) -> Answers:
    """Load a TOML (`.toml`) or JSON answers file."""
    if not path:
        return Answers(interactive=interactive, ask_kinds=ask_kinds)
    with open(path, "rb") as f:
        raw = f.read()
    if path.endswith(".json"):
        data = json.loads(raw.decode("utf-8"))
    else:
        data = _toml().loads(raw.decode("utf-8"))
    return Answers(data, base_dir=os.path.dirname(os.path.abspath(path)), interactive=interactive,
                   ask_kinds=ask_kinds)


def dump_template(template: dict, path: str):
    """Write an answers file from a dict (e.g. `template_for(...)`) as JSON
    (`.json`) or TOML (anything else). The TOML is written by hand: the
    standard library only reads TOML."""
    if path.endswith(".json"):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(template, f, indent=2, ensure_ascii=False)
            f.write("\n")
        return
    lines = _NEW_FILE_HEADER.rstrip("\n").split("\n")
    for section in ("shell", "dialogs", "urls", "conditions"):
        for rule in template.get(section, []):
            lines += ["", f"[[{section}]]"] + _rule_lines(rule)
    tables = [(("apps", app), table) for app, table in (template.get("apps") or {}).items()]
    tables.append((("filesystem", "files"), (template.get("filesystem") or {}).get("files") or {}))
    tables.append((("system_attributes",), template.get("system_attributes") or {}))
    for where, table in tables:
        if table:
            lines += ["", f"[{_table_header(where)[0]}]"] + [f"{_q(k)} = {_q(v)}" for k, v in table.items()]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
