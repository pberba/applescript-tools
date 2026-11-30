"""The parts of awk and sed scripts use most: one-line field picks and
substitutions. Anything else raises NotModelled, and the command becomes a
question like any program the emulator can't run."""

from __future__ import annotations

import re

_POSIX_CLASSES = {
    "space": r"\s", "blank": r" \t", "digit": "0-9", "alpha": "A-Za-z", "alnum": "A-Za-z0-9",
    "upper": "A-Z", "lower": "a-z", "xdigit": "0-9A-Fa-f", "punct": r"!-/:-@\[-`{-~", "print": r" -~",
    "cntrl": r"\x00-\x1f\x7f",
}


class NotModelled(Exception):
    pass


def posix_regex(pattern: str, extended: bool) -> str:
    """A POSIX regex (basic, or extended with -E) as a Python one."""
    pattern = re.sub(r"\[:(\w+):\]", lambda m: _POSIX_CLASSES.get(m.group(1), m.group(0)), pattern)
    if extended:
        return pattern
    out, i = [], 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern) and pattern[i + 1] in "|(){}+?":
            out.append(pattern[i + 1])
            i += 2
            continue
        if ch == "\\" and i + 1 < len(pattern):
            out.append(pattern[i:i + 2])
            i += 2
            continue
        out.append("\\" + ch if ch in "|(){}+?" else ch)
        i += 1
    return "".join(out)


def _compile(pattern: str, extended: bool, flags=0):
    try:
        return re.compile(posix_regex(pattern, extended), flags)
    except re.error:
        raise NotModelled(f"regex {pattern!r}")


def _lines(text: str):
    return text.split("\n")[:-1] if text.endswith("\n") else (text.split("\n") if text else [])


def _split_top(text: str, sep: str):
    """Split on `sep` outside quotes, /regexes/ and brackets."""
    parts, cur, quote, depth = [], [], None, 0
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(text):
                cur.append(text[i + 1])
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"/":
            quote = ch
            cur.append(ch)
        elif ch in "([{":
            depth += 1
            cur.append(ch)
        elif ch in ")]}":
            depth -= 1
            cur.append(ch)
        elif ch == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return [p.strip() for p in parts]


# ---- awk -----------------------------------------------------------------------------

_AWK_TERM = re.compile(r'\s*("(?:[^"\\]|\\.)*"|\$NF|\$\(NF-\d+\)|\$\d+|NF|NR)')


def _awk_unescape(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s)


class _AwkProgram:
    def __init__(self, program: str):
        self.rules = []  # (pattern or None, [statements] or None for the default `print`)
        rest = program.strip()
        while rest:
            brace = rest.find("{")
            if brace < 0:
                self.rules.append((self._pattern(rest), None))
                break
            pattern = rest[:brace].strip()
            end = self._closing(rest, brace)
            body = rest[brace + 1:end]
            if pattern in ("BEGIN", "END"):
                raise NotModelled(f"awk {pattern} block")
            self.rules.append((self._pattern(pattern) if pattern else None,
                               [s for s in re.split(r"[;\n]", body) if s.strip()] if body.strip() else []))
            rest = rest[end + 1:].strip().lstrip(";").strip()

    @staticmethod
    def _closing(text, start):
        depth, quote = 0, False
        for i in range(start, len(text)):
            ch = text[i]
            if ch == '"' and text[i - 1] != "\\":
                quote = not quote
            elif not quote and ch == "{":
                depth += 1
            elif not quote and ch == "}":
                depth -= 1
                if depth == 0:
                    return i
        raise NotModelled("awk braces")

    @staticmethod
    def _pattern(p: str):
        p = p.strip()
        m = re.fullmatch(r"(!?)/(.*)/", p)
        if m:
            rx = _compile(m.group(2), True)
            neg = bool(m.group(1))
            return lambda line, fields, nr: bool(rx.search(line)) != neg
        m = re.fullmatch(r"NR\s*==\s*(\d+)", p)
        if m:
            n = int(m.group(1))
            return lambda line, fields, nr: nr == n
        m = re.fullmatch(r'\$(\d+)\s*(==|!=)\s*"((?:[^"\\]|\\.)*)"', p)
        if m:
            i, op, want = int(m.group(1)), m.group(2), _awk_unescape(m.group(3))
            return lambda line, fields, nr: ((fields[i] if i < len(fields) else "") == want) == (op == "==")
        m = re.fullmatch(r"\$(\d+)\s*(!?~)\s*/(.*)/", p)
        if m:
            i, op, rx = int(m.group(1)), m.group(2), _compile(m.group(3), True)
            return lambda line, fields, nr: bool(rx.search(fields[i] if i < len(fields) else "")) == (op == "~")
        raise NotModelled(f"awk pattern {p!r}")

    @staticmethod
    def _value(term: str, fields, nr):
        nf = len(fields) - 1
        if term.startswith('"'):
            return _awk_unescape(term[1:-1])
        if term == "NF":
            return str(nf)
        if term == "NR":
            return str(nr)
        if term == "$NF":
            return fields[nf]  # $0 on an empty line
        m = re.fullmatch(r"\$\(NF-(\d+)\)", term)
        i = nf - int(m.group(1)) if m else int(term[1:])
        return fields[i] if 0 <= i < len(fields) else ""

    def _print(self, args: str, fields, nr) -> str:
        if not args.strip():
            return fields[0]
        items = []
        for item in _split_top(args, ","):
            pos, out = 0, []
            while pos < len(item):
                m = _AWK_TERM.match(item, pos)
                if not m:
                    raise NotModelled(f"awk print {args!r}")
                out.append(self._value(m.group(1), fields, nr))
                pos = m.end()
                while pos < len(item) and item[pos] == " ":
                    pos += 1
            items.append("".join(out))
        return " ".join(items)

    def run(self, text: str, fs) -> str:
        out = []
        for nr, line in enumerate(_lines(text), 1):
            if fs is None:
                parts = line.split()
            elif len(fs) == 1 and fs != " ":
                parts = line.split(fs)
            else:
                parts = _compile(fs, True).split(line)
            fields = [line] + parts
            for pattern, statements in self.rules:
                if pattern is not None and not pattern(line, fields, nr):
                    continue
                for st in (statements if statements is not None else ["print"]):
                    st = st.strip()
                    if st == "exit":
                        return "".join(out)
                    if st == "next":
                        break
                    if st == "print" or st.startswith("print ") or st.startswith("print("):
                        args = st[5:].strip()
                        if args.startswith("(") and args.endswith(")"):
                            args = args[1:-1]
                        out.append(self._print(args, fields, nr) + "\n")
                        continue
                    raise NotModelled(f"awk statement {st!r}")
                else:
                    continue
                break
        return "".join(out)


def awk(args, stdin: str, read) -> str:
    """`awk [-F sep] 'program' [file…]`; `read(path)` reads a file."""
    fs, program, files, i = None, None, [], 0
    while i < len(args):
        a = args[i]
        if a == "-F" and i + 1 < len(args):
            fs = args[i + 1]
            i += 2
        elif a.startswith("-F"):
            fs = a[2:]
            i += 1
        elif a.startswith("-"):
            raise NotModelled(f"awk option {a}")
        elif program is None:
            program = a
            i += 1
        else:
            files.append(a)
            i += 1
    if program is None:
        raise NotModelled("awk without a program")
    if fs == "\\t":
        fs = "\t"
    rules = _AwkProgram(program)
    return rules.run("".join(read(f) for f in files) if files else stdin, fs)


# ---- sed -----------------------------------------------------------------------------


def _sed_replacement(repl: str) -> str:
    """A sed replacement (`&`, `\\1`) as a Python re.sub template."""
    out, i = [], 0
    while i < len(repl):
        ch = repl[i]
        if ch == "&":
            out.append(r"\g<0>")
        elif ch == "\\" and i + 1 < len(repl):
            nxt = repl[i + 1]
            i += 1
            if nxt.isdigit():
                out.append(rf"\g<{nxt}>")
            elif nxt == "n":
                out.append("\n")
            elif nxt == "t":
                out.append("\t")
            else:
                out.append(nxt.replace("\\", "\\\\"))
        else:
            out.append(ch.replace("\\", "\\\\"))
        i += 1
    return "".join(out)


def _sed_commands(script: str, extended: bool):
    cmds, i = [], 0
    while i < len(script):
        while i < len(script) and script[i] in " \t\n;":
            i += 1
        if i >= len(script):
            break
        address = None
        m = re.compile(r"(\d+|\$|/((?:[^/\\]|\\.)*)/)").match(script, i)
        if m:
            address = ("re", _compile(m.group(2), extended)) if m.group(2) is not None else ("line", m.group(1))
            i = m.end()
        cmd = script[i] if i < len(script) else ""
        if cmd == "s":
            delim = script[i + 1]
            parts, j, cur = [], i + 2, []
            while j < len(script) and len(parts) < 2:
                ch = script[j]
                if ch == "\\" and j + 1 < len(script):
                    cur.append(script[j:j + 2] if script[j + 1] != delim else delim)
                    j += 2
                    continue
                if ch == delim:
                    parts.append("".join(cur))
                    cur = []
                else:
                    cur.append(ch)
                j += 1
            if len(parts) < 2:
                raise NotModelled("sed s command")
            m = re.compile(r"[gIi0-9]*").match(script, j)
            flags = m.group(0)
            i = m.end()
            rx = _compile(parts[0], extended, re.I if "I" in flags or "i" in flags else 0)
            count = 0 if "g" in flags else 1
            cmds.append((address, "s", (rx, _sed_replacement(parts[1]), count)))
        elif cmd == "d":
            cmds.append((address, "d", None))
            i += 1
        else:
            raise NotModelled(f"sed command {script[i:i + 10]!r}")
    return cmds


def sed(args, stdin: str, read) -> str:
    """`sed [-E] [-e] 'script' [file…]`: s/// and d commands; `read(path)`
    reads a file."""
    scripts, extended, files = [], False, []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-E", "-r"):
            extended = True
        elif a == "-e" and i + 1 < len(args):
            scripts.append(args[i + 1])
            i += 1
        elif a.startswith("-"):
            raise NotModelled(f"sed option {a}")  # -n, -i, …
        elif not scripts:
            scripts.append(a)
        else:
            files.append(a)
        i += 1
    if not scripts:
        raise NotModelled("sed without a script")
    cmds = _sed_commands("\n".join(scripts), extended)
    text = "".join(read(f) for f in files) if files else stdin
    lines = _lines(text)
    out = []
    for n, line in enumerate(lines, 1):
        deleted = False
        for address, cmd, arg in cmds:
            if address is not None:
                kind, a = address
                if kind == "re" and not a.search(line):
                    continue
                if kind == "line" and not ((a == "$" and n == len(lines)) or (a != "$" and int(a) == n)):
                    continue
            if cmd == "d":
                deleted = True
                break
            rx, repl, count = arg
            line = rx.sub(repl, line, count=count)
        if not deleted:
            out.append(line + "\n")
    result = "".join(out)
    if not text.endswith("\n") and result.endswith("\n"):
        result = result[:-1]
    return result
