"""The mini shell's built-in commands: text tools (`echo`, `printf`,
`base64`, `xxd`, `tr`, `grep`, `awk`, `sed`, …), file tools on the virtual
disk (`mkdir`, `cp`, `rm`, …), downloads (`curl`, `wget`) and nested
interpreters (`sh -c`, `osascript`). Mixed into MiniShell, which dispatches
`name args` to `cmd_name`. Machine queries answered from the fake Mac are in
recon.py. Nothing is executed."""

from __future__ import annotations

import base64
import binascii
import posixpath
import re
import shlex

from applescript_tools.emulator.core.values import SymText, Unknown
from applescript_tools.emulator.mac import network
from applescript_tools.emulator.models.shell import recon, textutils
from applescript_tools.emulator.models.shell.common import ShellResult, Unhandled


class Builtins:
    """Mixed into MiniShell: `self.emu`, `self.vfs`, `self.profile`, `self.ctx`."""

    def cmd_echo(self, args, stdin):
        newline = True
        while args and args[0] in ("-n", "-e", "-E"):
            if args[0] == "-n":
                newline = False
            args = args[1:]
        text = _escapes(" ".join(args))  # macOS /bin/sh echo expands escapes
        if _ESCAPE_STOP in text:
            return ShellResult(text.split(_ESCAPE_STOP)[0])
        return ShellResult(text + ("\n" if newline else ""))

    def cmd_printf(self, args, stdin):
        if not args:
            return ShellResult("")
        fmt, rest = _escapes(args[0]), list(args[1:])
        out = []
        while True:
            def sub(m):
                spec = m.group(1)
                if spec == "%":
                    return "%"
                v = rest.pop(0) if rest else ""
                if spec == "b":
                    return _escapes(v)
                if spec in ("d", "i"):
                    return str(int(v or 0))
                if spec == "x":
                    return format(int(v or 0), "x")
                if spec == "c":
                    return v[:1]
                return v

            out.append(re.sub(r"%[-0-9.]*([sdbixc%])", sub, fmt))
            if not rest or "%" not in fmt:
                break
        return ShellResult("".join(out))

    def cmd_base64(self, args, stdin):
        decode = any(a in ("-d", "-D", "--decode") for a in args)
        files = [a for a in args if not a.startswith("-")]
        if "-i" in args:
            files = [args[args.index("-i") + 1]]
        data = self._read_file(files[0]) if files else stdin
        if decode:
            clean = re.sub(r"\s", "", data)
            clean += "=" * (-len(clean) % 4)
            try:
                raw = base64.b64decode(clean)
            except (binascii.Error, ValueError):  # invalid input, e.g. non-ASCII text: base64 fails
                return ShellResult("", 1)
            return ShellResult(raw.decode("utf-8", "surrogateescape"))
        enc = base64.b64encode(data.encode("utf-8", "surrogateescape")).decode()
        return ShellResult(enc + "\n")

    def cmd_xxd(self, args, stdin):
        files, i = [], 0
        while i < len(args):  # an input file, after options (some take a value: -c 16)
            if args[i] in ("-c", "-l", "-s", "-g", "-o", "-cols", "-len", "-seek"):
                i += 2
                continue
            if not args[i].startswith("-"):
                files.append(args[i])
            i += 1
        data = self._inputs(files[:1], stdin)
        if "-r" in args and "-p" in args:
            hexdigits = re.sub(r"[^0-9a-fA-F]", "", data)
            if len(hexdigits) % 2:
                hexdigits = hexdigits[:-1]
            return ShellResult(bytes.fromhex(hexdigits).decode("utf-8", "surrogateescape"))
        if "-p" in args:
            return ShellResult(data.encode("utf-8", "surrogateescape").hex() + "\n")
        raise Unhandled("xxd " + " ".join(args))

    def cmd_rev(self, args, stdin):
        stdin = self._inputs([a for a in args if not a.startswith("-")], stdin)
        lines = stdin.split("\n")
        return ShellResult("\n".join(line[::-1] for line in lines))

    def cmd_tr(self, args, stdin):
        delete = args and args[0] == "-d"
        sets = [a for a in args if not a.startswith("-")]
        if delete and sets:
            chars = _tr_set(sets[0])
            return ShellResult("".join(c for c in stdin if c not in chars))
        if len(sets) == 2:
            a, b = _tr_set(sets[0]), _tr_set(sets[1])
            b = b + b[-1:] * (len(a) - len(b))
            table = {ord(x): y for x, y in zip(a, b)}
            return ShellResult(stdin.translate(table))
        raise Unhandled("tr " + " ".join(args))

    def _inputs(self, files, stdin) -> str:
        return "".join(self._read_file(f) for f in files) if files else stdin

    def cmd_awk(self, args, stdin):
        try:
            return ShellResult(textutils.awk(args, stdin, self._read_file))
        except textutils.NotModelled:
            raise recon.Unknown()  # ask for this command

    def cmd_sed(self, args, stdin):
        try:
            return ShellResult(textutils.sed(args, stdin, self._read_file))
        except textutils.NotModelled:
            raise recon.Unknown()

    def cmd_grep(self, args, stdin):
        flags, rest = set(), []
        it = iter(args)
        pattern = None
        for a in it:
            if a in ("-e", "--regexp"):
                pattern = next(it, "")
            elif a.startswith("-") and len(a) > 1 and pattern is None and not rest:
                flags.update(a[1:])
            else:
                rest.append(a)
        if pattern is None:
            if not rest:
                raise Unhandled("grep without a pattern")
            pattern, rest = rest[0], rest[1:]
        text = self._inputs(rest, stdin)
        re_flags = re.I if "i" in flags else 0
        regex = re.escape(pattern) if "F" in flags else _bre_to_python(pattern, extended="E" in flags)
        try:
            rx = re.compile(regex, re_flags)
        except re.error:
            raise Unhandled(f"grep pattern {pattern!r}")
        lines = text.splitlines()
        hits = [ln for ln in lines if bool(rx.search(ln)) != ("v" in flags)]
        status = 0 if hits else 1
        if "q" in flags:
            return ShellResult("", status)
        if "c" in flags:
            return ShellResult(f"{len(hits)}\n", status)
        if "o" in flags:
            return ShellResult("".join(m.group(0) + "\n" for ln in lines for m in rx.finditer(ln)), status)
        return ShellResult("".join(h + "\n" for h in hits), status)

    cmd_egrep = lambda self, args, stdin: self.cmd_grep(["-E"] + args, stdin)  # noqa: E731

    def _count_arg(self, args, default=10):
        n, files = default, []
        it = iter(args)
        for a in it:
            if a in ("-n", "-c"):
                n = int(next(it, default))
            elif re.fullmatch(r"-\d+", a):
                n = int(a[1:])
            elif a.startswith("-n") and a[2:].isdigit():
                n = int(a[2:])
            elif not a.startswith("-"):
                files.append(a)
        return n, files

    def cmd_head(self, args, stdin):
        n, files = self._count_arg(args)
        if "-c" in args:
            return ShellResult(self._inputs(files, stdin)[:n])
        return ShellResult("".join(ln + "\n" for ln in self._inputs(files, stdin).splitlines()[:n]))

    def cmd_tail(self, args, stdin):
        n, files = self._count_arg(args)
        lines = self._inputs(files, stdin).splitlines()
        return ShellResult("".join(ln + "\n" for ln in (lines[-n:] if n else [])))

    def cmd_wc(self, args, stdin):
        files = [a for a in args if not a.startswith("-")]
        text = self._inputs(files, stdin)
        if "-l" in args:
            return ShellResult(f"{text.count(chr(10)):8d}\n")
        if "-c" in args:
            return ShellResult(f"{len(text.encode('utf-8', 'surrogateescape')):8d}\n")
        if "-w" in args:
            return ShellResult(f"{len(text.split()):8d}\n")
        return ShellResult(f"{text.count(chr(10)):8d}{len(text.split()):8d}{len(text):8d}\n")

    def cmd_cut(self, args, stdin):
        delim, fields, chars, files = "\t", None, None, []
        it = iter(args)
        for a in it:
            if a == "-w":  # macOS: fields separated by runs of spaces and tabs
                delim = None
            elif a.startswith("-d"):
                delim = a[2:] or next(it, "\t")
            elif a.startswith("-f"):
                fields = a[2:] or next(it, "")
            elif a.startswith("-c"):
                chars = a[2:] or next(it, "")
            else:
                files.append(a)
        spec = fields if fields is not None else chars
        if spec is None:
            raise Unhandled("cut")
        picks = _ranges(spec)
        out = []
        for ln in self._inputs(files, stdin).splitlines():
            if delim is None:  # -w: a leading run of whitespace makes an empty first field
                parts = re.split(r"[ \t]+", ln) if fields is not None else list(ln)
            else:
                parts = ln.split(delim) if fields is not None else list(ln)
            chosen = [parts[i - 1] for i in picks(len(parts)) if 1 <= i <= len(parts)]
            sep = "" if fields is None else " " if delim is None else delim  # characters aren't separated
            out.append(sep.join(chosen) if fields is None or delim is None or delim in ln else ln)
        return ShellResult("".join(x + "\n" for x in out))

    def cmd_xargs(self, args, stdin):
        """`… | xargs` with no command: the input's words on one line, quotes
        removed. With a command it would run it: that's a question."""
        if args:
            raise recon.Unknown()
        try:
            words = shlex.split(stdin)
        except ValueError:
            words = stdin.split()
        return ShellResult(" ".join(words) + "\n" if words else "")

    def cmd_sort(self, args, stdin):
        lines = self._inputs([a for a in args if not a.startswith("-")], stdin).splitlines()
        lines = sorted(lines, reverse="-r" in args)
        if "-u" in args:
            lines = list(dict.fromkeys(lines))
        return ShellResult("".join(ln + "\n" for ln in lines))

    def cmd_uniq(self, args, stdin):
        out = []
        for ln in self._inputs([a for a in args if not a.startswith("-")], stdin).splitlines():
            if not out or out[-1] != ln:
                out.append(ln)
        return ShellResult("".join(ln + "\n" for ln in out))

    def cmd_mktemp(self, args, stdin):
        """A new file (or directory, -d) on the virtual disk, named from the
        template's X's with a predictable suffix."""
        if self.ctx.probe:
            raise Unhandled("mktemp (not run: the command has unknown parts)")
        template = next((a for a in args if not a.startswith("-")), None)
        if template is None:
            template = "/tmp/tmp.XXXXXXXXXX"
        elif "/" not in template and "-t" not in args:
            template = "/tmp/" + template
        self._mktemp_n = getattr(self, "_mktemp_n", 0) + 1
        n = len(template) - len(template.rstrip("X"))
        path = template[: len(template) - n] + (f"emu{self._mktemp_n:02d}" + "x" * n)[:n] if n else template
        path = self.vfs.norm(path)
        if "-d" in args:
            self.emu.event("mkdir", path=path, via="mktemp")
            self.vfs.mkdir(path)
        else:
            seq = self.emu.event("file_write", path=path, size=0, via="mktemp")
            self.vfs.write(path, b"", seq=seq)
        return ShellResult(path + "\n")

    def cmd_uuidgen(self, args, stdin):
        """A fresh UUID, from the emulator's seeded random numbers (runs repeat)."""
        import uuid

        value = str(uuid.UUID(int=self.emu.mac.rng.getrandbits(128), version=4)).upper()
        self.emu.mac.generated.append(("uuid", value))
        return ShellResult(value + "\n")

    def cmd_nohup(self, args, stdin):
        """`nohup cmd …`: runs cmd (its output would go to nohup.out)."""
        return self._builtin(args, stdin) if args else ShellResult("")

    def cmd_pbpaste(self, args, stdin):
        clip = self.emu.as_text(self.emu.mac.clipboard)
        clip = clip if isinstance(clip, str) else clip.render()
        self.emu.event("clipboard_read", value=clip, via="pbpaste")
        return ShellResult(clip)

    def cmd_pbcopy(self, args, stdin):
        if not self.ctx.probe:
            self.emu.mac.clipboard = stdin
            self.emu.event("clipboard_write", value=stdin, via="pbcopy")
        return ShellResult("")

    def cmd_cat(self, args, stdin):
        files = [a for a in args if not a.startswith("-")]
        if not files:
            return ShellResult(stdin)
        return ShellResult("".join(self._read_file(f) for f in files))

    def cmd_date(self, args, stdin):
        fmt = next((a[1:] for a in args if a.startswith("+")), None)
        clock = self.emu.mac.clock
        if fmt is None:
            return ShellResult(clock.strftime("%a %b %d %H:%M:%S UTC %Y") + "\n")
        return ShellResult(clock.strftime(fmt) + "\n")

    def cmd_pwd(self, args, stdin):
        return ShellResult("/\n")

    def cmd_sleep(self, args, stdin):
        self.emu.mac.advance_clock(float(args[0]) if args and _is_number(args[0]) else 0)
        return ShellResult("")

    def cmd_mkdir(self, args, stdin):
        for a in args:
            if not a.startswith("-"):
                path = self.vfs.norm(a)
                self.emu.event("mkdir", path=path, via="shell")
                self.vfs.mkdir(path)
        return ShellResult("")

    def cmd_touch(self, args, stdin):
        for a in args:
            if not a.startswith("-") and not self.vfs.exists(a):
                path = self.vfs.norm(a)
                seq = self.emu.event("file_write", path=path, via="touch", size=0)
                self.vfs.write(path, b"", seq=seq)
        return ShellResult("")

    def cmd_rm(self, args, stdin):
        for a in args:
            if not a.startswith("-"):
                path = self.vfs.norm(a)
                self.emu.event("file_delete", path=path, via="shell")
                self.vfs.remove(path)
        return ShellResult("")

    def cmd_chmod(self, args, stdin):
        paths = [a for a in args[1:] if not a.startswith("-")]
        for p in paths:
            self.emu.event("chmod", path=self.vfs.norm(p), mode=args[0], via="shell")
        return ShellResult("")

    def cmd_cp(self, args, stdin):
        return self._copy(args, move=False)

    def cmd_mv(self, args, stdin):
        return self._copy(args, move=True)

    def cmd_ditto(self, args, stdin):
        return self._copy(args, move=False)

    def _copy(self, args, move):
        paths = [a for a in args if not a.startswith("-")]
        if len(paths) < 2:
            raise Unhandled("cp/mv")
        dst = self.vfs.norm(paths[-1])
        for src in paths[:-1]:
            src_p = self.vfs.norm(src)
            target = dst
            if dst.endswith("/") or dst.rstrip("/") in self.vfs.dirs:
                target = posixpath.join(dst.rstrip("/"), posixpath.basename(src_p.rstrip("/")))
            f = self.vfs.read(src_p)
            data = f.data if f else Unknown(f"contents of {src_p}")
            seq = self.emu.event("file_copy", src=src_p, path=target, move=move, via="shell")
            self.vfs.write(target, data, seq=seq)
            if move:
                self.vfs.remove(src_p, moved=True)
        return ShellResult("")

    def cmd_open(self, args, stdin):
        targets = [a for a in args if not a.startswith("-")]
        for t in targets:
            self.emu.event("open", target=t, via="shell")
        return ShellResult("")

    def cmd_curl(self, args, stdin):
        return self._download("curl", args)

    def cmd_wget(self, args, stdin):
        return self._download("wget", args)

    def _download(self, tool, args):
        urls = [a for a in args if re.match(r"(?i)^(https?|ftp)://", a)]
        flags = _curl_flags(args)
        out_path = flags.pop("output", None)
        seq = self.emu.event("network", tool=tool, urls=urls, partial=self.ctx.probe or None, **flags)
        if self.ctx.probe:
            raise Unhandled(tool)
        body = None
        if len(urls) == 1:
            body, by = network.download(self.emu, urls[0], seq, tool)
            if by == "profile":
                self.ctx.profile_used.append(f"{tool} {urls[0]}")
        if out_path and tool == "curl":
            path = self.vfs.norm(out_path)
            seq = self.emu.event("file_write", path=path, via=tool, size=None if body is None else len(body))
            self.vfs.write(path, body if body is not None else Unknown(f"downloaded {' '.join(urls)}", present=True), seq=seq)
            return ShellResult("")
        if body is not None:
            return ShellResult(body.decode("utf-8", "surrogateescape"))
        # asked as a `url` question: one [[urls]] answer covers it
        raise Unhandled(f"download {' '.join(urls)}", noted=len(urls) == 1)

    def cmd_sh(self, args, stdin):
        """`sh -c 'script'`, `sh script.sh`, or a script piped in
        (`echo … | base64 -d | bash`)."""
        opts = [a for a in args if a.startswith("-") and a != "-c"]
        if "-c" in args:
            i = args.index("-c")
            if i + 1 < len(args):
                return self.run_script(args[i + 1])
        files = [a for a in args if not a.startswith("-")]
        if files:
            return self.run_script(self._read_file(files[0]))
        if opts in ([], ["-s"]) or set(opts) <= {"-s", "-e", "-x", "-u"}:
            return self.run_script(stdin)
        raise Unhandled("sh " + " ".join(args))

    cmd_bash = cmd_sh
    cmd_zsh = cmd_sh

    def cmd_osascript(self, args, stdin):
        """`osascript [-l lang] [-s flags] [-e line]… | file | -  [argument…]`:
        the script is emulated, and the arguments are passed to its run
        handler as a list of text (`on run argv`), {} when there are none."""
        lines, lang, i, file_arg = [], None, 0, None
        while i < len(args):
            if args[i] == "-e" and i + 1 < len(args):
                lines.append(args[i + 1])
                i += 2
            elif args[i] in ("-l", "-s") and i + 1 < len(args):
                if args[i] == "-l":
                    lang = args[i + 1]
                i += 2
            elif args[i].startswith("-") and args[i] != "-":
                i += 1  # -i
            else:
                break  # the program file (unless there are -e lines), then the arguments
        rest = args[i:]
        if not lines and rest:
            file_arg, rest = rest[0], rest[1:]
        argv = list(rest)
        if lang and lang.lower() != "applescript":
            self.emu.event("run_script", language=lang, source="\n".join(lines), via="osascript")
            raise Unhandled("osascript -l " + lang)
        if self.ctx.probe:
            raise Unhandled("osascript (not run: the command has unknown parts)")
        if lines:
            value = self.emu.run_source("\n".join(lines), via="osascript -e", params=argv)
        elif file_arg and file_arg != "-":
            value = self.emu.run_file(self.vfs.norm(file_arg), via="osascript", params=argv)
        elif stdin:  # `osascript <<EOF … EOF`, `… | osascript`, `osascript -`
            value = self.emu.run_source(stdin, via="osascript (stdin)", params=argv)
        else:
            raise Unhandled("osascript")
        text = self.emu.as_text(value) if not isinstance(value, (Unknown, SymText)) else value
        if not isinstance(text, str):
            raise Unhandled("osascript result unknown")
        return ShellResult(text + "\n")


def _bre_to_python(pattern: str, extended: bool) -> str:
    """A grep pattern as a Python regex: `\\|`, `\\(` are operators in basic
    syntax, `|`, `(` in extended syntax (-E)."""
    return textutils.posix_regex(pattern, extended)


def _ranges(spec: str):
    """`1,3-4,6-` for cut: a function from the field count to field numbers."""
    def picks(n):
        out = []
        for part in spec.split(","):
            a, dash, b = part.partition("-")
            lo = int(a) if a else 1
            hi = (int(b) if b else n) if dash else lo
            out.extend(range(lo, hi + 1))
        return out
    return picks


def _curl_flags(args) -> dict:
    """What a curl/wget command sends: method, headers, data, user agent."""
    out = {}
    takes = {"-X": "method", "--request": "method", "-A": "user_agent", "--user-agent": "user_agent",
             "-o": "output", "--output": "output", "-O": "output"}
    lists = {"-H": "headers", "--header": "headers", "-d": "data", "--data": "data", "--data-raw": "data",
             "--data-binary": "data", "--data-urlencode": "data", "-F": "form", "--form": "form"}
    i = 0
    while i < len(args):
        a = args[i]
        if a in takes and i + 1 < len(args):
            out[takes[a]] = args[i + 1]
            i += 2
            continue
        if a in lists and i + 1 < len(args):
            out.setdefault(lists[a], []).append(args[i + 1])
            i += 2
            continue
        i += 1
    if ("data" in out or "form" in out) and "method" not in out:
        out["method"] = "POST"
    return out


_ESCAPE_STOP = "\ue000STOP"  # `\c`: stop printing here (a private-use character, never in real text)


def _escapes(s: str) -> str:
    r"""Backslash escapes of `echo` and `printf`. `\xHH` and `\0NNN` are
    bytes: shell text here is bytes decoded as UTF-8 with surrogateescape,
    so a byte that isn't valid UTF-8 survives until it's written to a file
    (`printf '\xca\xfe' > f` writes those two bytes)."""
    simple = {"n": b"\n", "t": b"\t", "r": b"\r", "\\": b"\\", "a": b"\a", "b": b"\b", "f": b"\f", "v": b"\v"}
    out = bytearray()
    pos = 0
    for m in re.finditer(r"\\(0[0-7]{0,3}|x[0-9a-fA-F]{1,2}|.)", s, re.S):
        out += s[pos:m.start()].encode("utf-8", "surrogateescape")
        pos = m.end()
        e = m.group(1)
        if e in simple:
            out += simple[e]
        elif e == "c":
            out += _ESCAPE_STOP.encode("utf-8")
        elif e.startswith("0"):
            out.append(int(e[1:] or "0", 8) & 0xFF)
        elif e.startswith("x"):
            out.append(int(e[1:], 16))
        else:
            out += ("\\" + e).encode("utf-8", "surrogateescape")
    out += s[pos:].encode("utf-8", "surrogateescape")
    return out.decode("utf-8", "surrogateescape")


def _tr_set(spec: str) -> str:
    spec = _escapes(spec)
    out, i = [], 0
    while i < len(spec):
        if i + 2 < len(spec) and spec[i + 1] == "-":
            out.extend(chr(c) for c in range(ord(spec[i]), ord(spec[i + 2]) + 1))
            i += 3
        else:
            out.append(spec[i])
            i += 1
    return "".join(out)


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False
