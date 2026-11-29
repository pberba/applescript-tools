"""The emulation report: trace, IOCs, dropped files and unanswered questions,
as JSON-ready data and as a terminal summary."""

from __future__ import annotations

import hashlib
import ipaddress
import re
from urllib.parse import urlparse

from applescript_decompiler.emulator.core import values as V
from applescript_decompiler.emulator.core.render import to_json

_URL = re.compile(r"(?i)\b(?:https?|ftp)://[^\s'\"<>`|;)\\]+")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_DOMAIN = re.compile(
    r"(?i)\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:com|net|org|io|ru|cn|xyz|top|info|biz|co|me|site|online|club|cc|tk|pw|su|ws|"
    r"us|uk|de|fr|jp|kr|br|nl|ch|se|link|click|shop|store|icu|vip|invalid|example)\b(?![.\w-])"
    # (not followed by another label: `group.com.apple.notes` is not `group.com`)
    # (not .app, .zip, .dev, .live, .in: bundle and file names. Hosts in URLs count whatever their TLD.)
)

# trace event fields that hold text worth scanning for IOCs
_SCAN_FIELDS = ("command", "message", "text", "stdout", "preview", "urls", "decompiled", "value", "specifier",
                "expanded", "decoded", "headers", "data", "form")


def build_report(emu) -> dict:
    events = emu.trace
    dropped = []
    for path, f in sorted(emu.mac.vfs.files.items()):
        if not f.written:
            continue
        entry = {"path": path, "events": f.events}
        if isinstance(f.data, V.Unknown):
            entry["content"] = {"unknown": f.data.render()}
        else:
            entry["size"] = len(f.data)
            entry["sha256"] = hashlib.sha256(f.data).hexdigest()
            entry["type"] = file_type(f.data)
            entry["data"] = f.data
        dropped.append(entry)

    root = getattr(emu, "root_script", None)
    variables = {}
    if emu.run_frame is not None:
        variables["run"] = {k: to_json(v) for k, v in emu.run_frame.locals.items()}
    if root is not None:
        variables["globals"] = {k: to_json(v) for k, v in root.globals.items()}
        variables["properties"] = {
            k: to_json(v) for k, v in root.properties.items() if not isinstance(v, V.ScriptObject)
        }
    report_iocs = extract_iocs(emu)
    provenance = ioc_provenance(emu, report_iocs)
    report_iocs["dropped_sha256"] = [{"path": d["path"], "sha256": d["sha256"], "type": d["type"]}
                                     for d in dropped if "sha256" in d and d["size"]]
    return {
        "status": getattr(emu, "status", None),
        "home": emu.mac.home,
        "result": to_json(getattr(emu, "result", None)),
        "steps": emu.steps,
        "events": events,
        "iocs": report_iocs,
        "ioc_provenance": provenance,
        "dropped_files": dropped,
        "decoded_strings": _maximal(emu.decoded_strings),
        "nested_scripts": emu.nested_scripts,
        "apps": emu.apps_seen,
        "unanswered": emu.answers.unanswered,
        "answered_interactively": emu.answers.typed,
        "variables": variables,
    }


_MAGIC = [
    (b"\xca\xfe\xba\xbe", "Mach-O universal binary"), (b"\xcf\xfa\xed\xfe", "Mach-O 64-bit"),
    (b"\xce\xfa\xed\xfe", "Mach-O 32-bit"), (b"\xfe\xed\xfa\xcf", "Mach-O 64-bit (big-endian)"),
    (b"Fasd", "compiled AppleScript"), (b"PK\x03\x04", "zip"), (b"\x1f\x8b", "gzip"),
    (b"bplist", "binary plist"), (b"<?xml", "XML"), (b"%PDF", "PDF"), (b"\x7fELF", "ELF"), (b"#!", "script"),
    (b"MZ", "Windows executable"), (b"x\x01", "zlib"), (b"x\x9c", "zlib"), (b"\xfd7zXZ", "xz"),
]


def file_type(data: bytes) -> str:
    """A rough file type from the first bytes."""
    for magic, name in _MAGIC:
        if data.startswith(magic):
            return name
    head = data[:512]
    try:
        text = head.decode("utf-8")
    except UnicodeDecodeError:
        return "data"
    if "<html" in text.lower() or "<meta" in text.lower():
        return "HTML"
    return "text" if text.isprintable() or "\n" in text else "data"


def _maximal(strings):
    """Drop strings that are a prefix of a later one: the steps of a string
    built up in a loop, keeping only the finished value."""
    out = []
    for i, s in enumerate(strings):
        if not any(t != s and t.startswith(s) for t in strings[i + 1:]):
            out.append(s)
    return out


# ---- provenance -----------------------------------------------------------------

PROVENANCE_KEYS = ("urls", "domains", "ips", "files_written", "files_read", "files_executed", "paths_probed")

# profile fields that can end up inside an IOC (a URL parameter, a path)
_PROFILE_FIELDS = ("user", "long_user", "computer_name", "hostname", "public_ip", "ip", "mac", "serial",
                   "hardware_uuid", "hw_model", "model_name", "chip", "os_version", "build_version")


def _injected(emu):
    """[(tag, value)]: values the emulator or the analyst supplied, as
    opposed to values the script computed."""
    out = []
    p = emu.answers.profile
    for field in _PROFILE_FIELDS:
        v = p.get(field)
        if isinstance(v, (str, int)) and len(str(v)) >= 3:
            out.append((f"profile: {field}", str(v)))
    if isinstance(p.get("dialog_text"), str) and len(p["dialog_text"]) >= 3:
        out.append(("profile: dialog_text", p["dialog_text"]))

    def replies(spec, *keys):
        for k in keys:
            v = spec.get(k)
            for x in (v if isinstance(v, list) else [v]):
                if isinstance(x, (str, int)) and len(str(x).strip()) >= 3:
                    yield str(x).strip()

    a = emu.answers
    typed = {(t["kind"], t["key"]) for t in a.typed}
    for rules, keys in ((a.shell_rules, ("stdout",)), (a.dialog_rules, ("answers", "answer")),
                        (a.url_rules, ("body",))):
        for rule in rules:
            tag = "interactive" if rule.spec.get("exact") and any(rule.pattern == k for _, k in typed) else "answers"
            out += [(tag, v) for v in replies(rule.spec, *keys)]
    for table in a.apps.values():
        for v in table.values():
            out += [("answers", str(x)) for x in (v if isinstance(v, list) else [v]) if isinstance(x, (str, int))
                    and len(str(x)) >= 3]
    for t in a.typed:
        if isinstance(t.get("value"), str) and len(t["value"].strip()) >= 3:
            out.append(("interactive", t["value"].strip()))
    # values the emulator made up: random numbers, UUIDs
    out += [(f"emulator: {kind}", v) for kind, v in getattr(emu, "generated", []) if len(v) >= 4]
    return out


def _assumed_entries(emu):
    """Placeholder entries --assume-files put in folder listings: {(folder, entry)}."""
    out = set()
    for e in emu.trace:
        if e["kind"] == "list_folder" and e.get("assumed"):
            for entry in e.get("entries") or []:
                out.add((e["path"].rstrip("/"), entry))
    return out


def _generated_re(v: str) -> str:
    """A generated value inside an IOC: `7311` in `/tmp/emu_7311`, not in
    `173110`."""
    return r"(?<![0-9A-Fa-f])" + re.escape(v) + r"(?![0-9A-Fa-f])"


def generic_path(value: str, home: str) -> str:
    """A path as the script wrote it: the fake home folder as ~."""
    if value == home or value.startswith(home + "/"):
        return "~" + value[len(home):]
    return value


def ioc_provenance(emu, iocs: dict) -> dict:
    """For every URL, domain, IP and file path: {value: {"generic", "from"}}.
    `from` is ["script"] when the value contains nothing the emulator or the
    analyst supplied; otherwise the tags of what it contains."""
    injected = _injected(emu)
    assumed = _assumed_entries(emu)
    out = {}
    for key in PROVENANCE_KEYS:
        out[key] = {}
        for value in iocs.get(key, []):
            generic = generic_path(value, emu.mac.home) if key.startswith(("files", "paths")) else value
            for kind, v in getattr(emu, "generated", []):
                if len(v) >= 4:  # shown as {random}, {uuid}: the script's structure, our value
                    generic = re.sub(_generated_re(v), "{" + kind + "}", generic)
            tags = []
            for tag, v in injected:
                if tag.startswith("emulator:"):
                    found = re.search(_generated_re(v), value)
                else:
                    found = re.search(r"(?<![\w.-])" + re.escape(v) + r"(?![\w-])", generic)
                if found and tag not in tags:
                    tags.append(tag)
            for folder, entry in assumed:
                if value == folder + "/" + entry or value.startswith(folder + "/" + entry + "/"):
                    tags.append("assumed")
                    break
            out[key][value] = {"generic": generic, "from": tags or ["script"]}
    return out


def extract_iocs(emu) -> dict:
    texts = []
    for ev in emu.trace:
        if ev["kind"] == "note":  # the emulator's own messages, e.g. the zip's name
            continue
        for key in _SCAN_FIELDS:
            if key == "stdout" and ev.get("answered_by") == "profile":
                continue  # the fake profile's own text (app names, hostnames) is not an IOC
            v = ev.get(key)
            if isinstance(v, str):
                texts.append(v)
            elif isinstance(v, list):
                texts.extend(x for x in v if isinstance(x, str))
    texts.extend(_maximal(emu.decoded_strings))

    urls, ips, domains = [], [], []
    profile_ip = emu.answers.profile.get("ip")
    for t in texts:
        for u in _URL.findall(t):
            if "$" in u or "«" in u:
                continue  # not expanded: the expanded form is scanned too
            _add(urls, u.rstrip(".,'\""))
            try:
                host = urlparse(u).hostname
            except ValueError:
                host = None
            if host:
                _add(ips if _is_ip(host) else domains, host)
        for ip in _IPV4.findall(t):
            if _is_ip(ip) and ip != profile_ip and not ip.startswith(("0.", "127.", "255.")):
                _add(ips, ip)
        for d in _DOMAIN.findall(t):
            if not _is_ip(d):
                _add(domains, d.lower())

    shell = [ev["command"] for ev in emu.trace if ev["kind"] == "shell"]
    files_written = sorted({ev["path"] for ev in emu.trace if ev["kind"] in ("file_write", "file_copy")})
    # reading includes copying: the source of every cp/ditto/mv/Finder duplicate
    files_read = sorted({ev["path"] for ev in emu.trace if ev["kind"] in ("file_read", "load_script")}
                        | {ev["src"] for ev in emu.trace if ev["kind"] == "file_copy" and ev.get("src")})
    # paths the script looked for: folder listings and existence checks (what it targets)
    paths_probed = _dedupe(ev["path"] for ev in emu.trace
                           if ev["kind"] in ("list_folder", "file_check") and ev.get("path"))
    files_executed = _dedupe(ev["path"] for ev in emu.trace if ev["kind"] == "execute")
    return {
        "urls": urls,
        "domains": domains,
        "ips": ips,
        "shell_commands": _dedupe(shell),
        "files_written": files_written,
        "files_read": files_read,
        "files_executed": files_executed,
        "paths_probed": paths_probed,
        "apps": list(emu.apps_seen),
    }


def _is_ip(s: str) -> bool:
    try:
        ipaddress.ip_address(s)
        return True
    except ValueError:
        return False


def _add(lst, item):
    if item not in lst:
        lst.append(item)


def _dedupe(items):
    out = []
    for i in items:
        _add(out, i)
    return out


# ---- terminal summary ---------------------------------------------------------

_SHOW = {
    "shell": lambda e: (f"[{e['via']}] " if e.get("via") else "") + f"do shell script {_clip(repr(e['command']), 70)}"
    + _decoded(e) + _reply(e, "stdout"),
    "keystroke": lambda e: f"keystroke {e['text']!r}" + (f" using {', '.join(e['modifiers'])}" if e.get("modifiers") else "")
    + (f"  -> pastes {e['paste']!r}" if "paste" in e else ""),
    "open": lambda e: f"open {e['target']}" + (f" via {e['via']}" if e.get("via") else ""),
    "dialog": lambda e: f"{e.get('form', 'display dialog')} {e.get('text', '')!r}" + _reply(e, "reply"),
    "apple_event": lambda e: f'tell application "{e["app"]}" to {e["command"]}',
    "app_get": lambda e: f'tell application "{e["app"]}" to get {e["specifier"]}' + _reply(e, "value"),
    "file_write": lambda e: f"write {e['path']}" + (f" ({e['size']} bytes)" if e.get("size") is not None else "")
    + (f" via {e['via']}" if e.get("via") else ""),
    "file_read": lambda e: f"read {e['path']}",
    "event_handler": lambda e: f"emulating the {e['handler']!r} event handler (the script has no run handler)",
    "file_open": lambda e: f"open for access {e['path']}" + (" (write)" if e.get("write") else ""),
    "file_copy": lambda e: f"{'move' if e.get('move') else 'copy'} {e['src']} -> {e['path']}",
    "file_delete": lambda e: f"delete {e['path']}",
    "mkdir": lambda e: f"mkdir {e['path']}",
    "chmod": lambda e: f"chmod {e.get('mode')} {e['path']}",
    "network": lambda e: f"{e.get('tool')} " + (f"{e['method']} " if e.get("method") else "")
    + " ".join(e.get("urls") or []) + (f"  headers={e['headers']}" if e.get("headers") else "")
    + (f"  data={e['data']}" if e.get("data") else "") + (f"  form={e['form']}" if e.get("form") else "")
    + ("  (partial)" if e.get("partial") else ""),
    "run_script": lambda e: f"run script ({e.get('via', '')}{', ' + e['language'] if e.get('language') else ''})"
    + (f" {e['path']}" if e.get("path") else "") + (f" {_clip(e['source'], 100)!r}" if e.get("source") else ""),
    "load_script": lambda e: f"load script {e['path']}",
    "log": lambda e: f"log {e['message']!r}" if isinstance(e["message"], str) else f"log {e['message']}",
    "system_attribute": lambda e: f"system attribute {e['name']!r} -> {e.get('value')!r}",
    "system_info": lambda e: "system info",
    "path_to": lambda e: f"path to {e['what']} -> {e['path']}",
    "clipboard_read": lambda e: "the clipboard",
    "clipboard_write": lambda e: f"set the clipboard to {e['value']!r}",
    "objc_call": lambda e: e["call"],
    "loop_cut": lambda e: f"cut {e['loop']!r}: {e['note']}",
    "parse_skipped": lambda e: f"{e['count']} line(s) not parsed, not emulated: " + "; ".join(e["lines"][:3]),
    "forced_branch": lambda e: f"forced {e['taken']} branch of {e['condition']} (#{e['occurrence']})",
    "execute": lambda e: f"run {e['path']} {' '.join(e.get('args') or [])}".rstrip()
    + ("  (a file the script dropped)" if e.get("dropped") else ""),
    "file_check": lambda e: f"{e.get('test', 'exists')} {e['path']} -> {str(e.get('found')).lower()}"
    + (" (assumed)" if e.get("assumed") else "") + (f" via {e['via']}" if e.get("via") else ""),
    "list_folder": lambda e: f"list {e['path']}" + (f" -> {e['entries']}" if e.get("entries") is not None else "")
    + (" (assumed)" if e.get("assumed") else "") + (f" via {e['via']}" if e.get("via") else ""),
    "process_query": lambda e: f"{e.get('via')} {e['pattern']!r} -> {e['found'] or 'no match'}",
    "call_on_unknown": lambda e: e["call"],
    "call_undefined": lambda e: f"{e['handler']}() not found on {e.get('target')}",
    "perform_selector": lambda e: f"{e['call']}({e['selector']!r}) -> {e['handler']}()"
    + ("" if e.get("found") else "  (no such handler)"),
    "error_skipped": lambda e: f"skipped statement after error {e['number']}: {_clip(e['message'], 150)}",
    "command": lambda e: e["command"],
    "assumption": lambda e: f"assumed {e['assumed']} for unknown condition {_clip(e['condition'], 100)}",
    "uncaught_error": lambda e: f"uncaught error {e['number']}: {e['message']}",
    "emulator_error": lambda e: f"emulator error: {e['error']}",
    "stop": lambda e: f"stopped: {e['reason']}",
}

_QUIET = {"error_raised", "delay", "use", "note", "system_info"}


def _reply(e, key):
    if e.get("answered_by") == "unanswered":
        return "  -> «unanswered»"
    if key in e and e[key] is not None:
        return f"  -> {_clip(repr(e[key]), 160)}  [{e.get('answered_by', '')}]"
    return ""


def _decoded(e) -> str:
    """The decoded script or the expanded commands of a shell event."""
    if e.get("decoded"):
        return "\n" + " " * 23 + "decoded: " + _clip(_oneline("  ⏎ ".join(e["decoded"])), 400)
    if e.get("expanded"):
        return "\n" + " " * 23 + "expanded: " + _clip(_oneline("; ".join(e["expanded"])), 400)
    return ""


def _oneline(s: str) -> str:
    return re.sub(r"\s*\n\s*", " ⏎ ", s.strip())


def _clip(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n] + "…"


# ---- defanging ---------------------------------------------------------------

_SCHEMES = {"http": "hxxp", "https": "hxxps", "ftp": "fxp"}


def defang_host(host: str) -> str:
    """`midas-shell.xyz` -> `midas-shell[.]xyz`, `1.2.3.4` -> `1[.]2[.]3[.]4`."""
    return host.replace(".", "[.]")


def defang_url(url: str) -> str:
    """`https://a.b/c.d` -> `hxxps://a[.]b/c.d`: scheme and host only."""
    m = re.match(r"(?i)^([a-z][a-z0-9+.-]*)://([^/?#]*)(.*)$", url, re.S)
    if not m:
        return url
    scheme, host, rest = m.groups()
    return f"{_SCHEMES.get(scheme.lower(), scheme)}://{defang_host(host)}{rest}"


def defang_iocs(iocs: dict) -> dict:
    out = dict(iocs)
    out["urls"] = [defang_url(u) for u in iocs["urls"]]
    out["domains"] = [defang_host(d) for d in iocs["domains"]]
    out["ips"] = [defang_host(i) for i in iocs["ips"]]
    return out


def defang_text(text: str, iocs: dict) -> str:
    """Every URL, domain and IP of `iocs` in `text`, defanged; and any
    other http(s)/ftp scheme (e.g. a URL with unexpanded `$e`)."""
    for u in sorted(iocs["urls"], key=len, reverse=True):
        text = text.replace(u, defang_url(u))
    for h in sorted(iocs["domains"] + iocs["ips"], key=len, reverse=True):
        text = re.sub(r"(?<![\w.-])" + re.escape(h) + r"(?![\w-])", defang_host(h), text)
    # any other URL (not in the IOC list yet, e.g. in the live interactive trace)
    return _URL.sub(lambda m: defang_url(m.group(0)), text)


def format_event(e: dict, verbose: bool = False):
    """One trace line (None for events hidden unless verbose)."""
    if e["kind"] in _QUIET and not verbose:
        return None
    show = _SHOW.get(e["kind"])
    text = show(e) if show else f"{e['kind']} " + ", ".join(
        f"{k}={_clip(v, 80)}" for k, v in e.items() if k not in ("seq", "kind", "handler", "source") and v is not None
    )
    where = f"  [{e['handler']}]" if e.get("handler") and verbose else ""
    return f"{e['seq']:4d}  {e['kind']:<16} {text if e['kind'] == 'shell' else _clip(text, 300)}{where}"


def next_steps(report: dict, used: dict) -> list:
    """Hints for the next run, from what this one ran into. `used` says
    which options were on: brute_force, assume_files, keep_going,
    interactive, answers."""
    hints = []
    events = report["events"]
    status = report["status"] or ""
    if status == "error" and not used.get("keep_going"):
        err = next((e for e in reversed(events) if e["kind"] == "uncaught_error"), {})
        hints.append(f"It stopped at an error nothing caught ({_clip(str(err.get('message', '')), 80)}): "
                     "-k skips it and goes on, though the real script would stop there.")
    if status.startswith("stopped: step"):
        hints.append("It ran out of steps: raise --max-steps.")
    assumed = {e.get("condition") for e in events if e["kind"] == "assumption"}
    if assumed and not used.get("brute_force"):
        hints.append(f"{len(assumed)} unknown condition(s) took the 'then' branch: --brute-force explores both "
                     "sides (and gets past anti-analysis checks), or answer them with -i or [[conditions]].")
    missing = {e.get("path") for e in events if e["kind"] in ("file_check", "list_folder", "file_read")
               and (e.get("found") is False or e.get("answered_by") == "unanswered")}
    missing -= set(report["iocs"].get("files_written") or [])  # checked, then created by the script
    if missing and not used.get("assume_files"):
        hints.append(f"It looked for {len(missing)} file(s) or folder(s) that aren't on the fake disk: "
                     "--assume-files pretends they exist (or add them under [filesystem] in an answers file).")
    if report["unanswered"]:
        hints.append(f"{len(report['unanswered'])} question(s) are unanswered: --answers answers.toml "
                     "--update-answers adds them to that file with the value \"?\"; replace the ones you know "
                     "and run again (or use -i).")
    return hints


def format_text(report: dict, verbose: bool = False, defang: str = "iocs") -> str:
    """The terminal summary: the trace first, the summary last, so it's what
    the terminal shows. `defang`: "iocs" (the IOC section), "all" (every IOC
    anywhere in the text) or "none"."""
    raw_iocs = report["iocs"]
    iocs = raw_iocs if defang == "none" else defang_iocs(raw_iocs)
    lines = [f"status: {report['status']}   steps: {report['steps']}", "", "== Trace =="]
    for e in report["events"]:
        line = format_event(e, verbose)
        if line is not None:
            lines.append(line)
    if report["decoded_strings"]:
        lines += ["", "== Decoded strings =="]
        lines += [f"  {_clip(repr(s), 200)}" for s in report["decoded_strings"][:50]]
        if len(report["decoded_strings"]) > 50:
            lines.append(f"  … {len(report['decoded_strings']) - 50} more (see --json)")
    if report["dropped_files"]:
        lines += ["", "== Dropped files =="]
        for f in report["dropped_files"]:
            if "data" in f and f["type"] in ("text", "HTML", "XML", "script"):
                lines.append(f"  {f['path']}  {f['size']} bytes  {f['type']}  sha256 {f['sha256']}")
                lines.append(f"      {_clip(_peek(f['data']), 100)!r}")
            elif "data" in f:
                lines.append(f"  {f['path']}  {f['size']} bytes  {f['type']}  sha256 {f['sha256']}")
            else:
                lines.append(f"  {f['path']}  {f['content']['unknown']}")
    bf = report.get("brute_force")
    if bf:
        lines += ["", "== Brute force =="]
        lines.append(f"runs: {bf['runs']} (budget {bf['max_runs']}); deepest: run {bf['best_run']}")
        if bf["flips"]:
            lines.append("branches flipped to get there:")
            lines += [f"  #{f['occurrence']} {_clip(f['condition'], 200)}" for f in bf["flips"]]
        else:
            lines.append("the normal run was the deepest")
        lines.append("runs (flips, IOCs, events, steps, status):")
        lines += [f"  {r['run']:3d}  {r['flips']:2d}  {r['iocs']:3d}  {r['events']:4d}  {r['steps']:6d}  {r['status']}"
                  for r in bf["summary"]]
        others = [(k, o) for k, items in bf["other_paths"].items() for o in items]
        if others:
            lines.append("IOCs only on other explored paths:")
            for key, o in others:
                value = o["value"] if defang == "none" or key not in ("urls", "domains", "ips") else (
                    defang_url(o["value"]) if key == "urls" else defang_host(o["value"]))
                lines.append(f"  {key[:-1] if key.endswith('s') else key:<14} {value}  (run {o['run']})")
    if defang == "all":
        lines = [defang_text(ln, raw_iocs) for ln in lines]

    summary = ["", "== IOCs ==",
               "(origin: script = from the script; profile: = a value of the fake Mac; answers / interactive "
               "= your replies; assumed = --assume-files; forced = only on a brute-forced branch. ~ is the "
               "fake home folder)"]
    prov = report.get("ioc_provenance") or {}
    for key in ("urls", "domains", "ips", "files_written", "files_read", "files_executed", "paths_probed", "apps"):
        if not iocs.get(key):
            continue
        summary.append(f"{key}:")
        shown = []
        for value, display in list(zip(raw_iocs.get(key, []), iocs[key]))[:60]:
            info = prov.get(key, {}).get(value)
            if info is None:
                shown.append((display, ""))
                continue
            text = info["generic"] if key.startswith(("files", "paths")) else display
            shown.append((text, ", ".join(info["from"])))
        width = min(max((len(t) for t, _ in shown), default=0), 90)
        summary += [f"  {t:<{width}}  {o}".rstrip() for t, o in shown]
        if len(iocs[key]) > 60:
            summary.append(f"  … {len(iocs[key]) - 60} more (see --json)")
    if report["unanswered"]:
        summary += ["", "== Unanswered =="]
        for q in report["unanswered"]:
            app = f" [{q['app']}]" if q.get("app") else ""
            summary.append(f"  {q['kind']:<16}{app} {_clip(q['key'], 200)}")
    if report.get("next_steps"):
        summary += ["", "== Next steps =="]
        summary += [f"  - {h}" for h in report["next_steps"]]
    summary += ["", f"status: {report['status']}   steps: {report['steps']}"]
    if defang == "all":
        summary = [defang_text(ln, raw_iocs) for ln in summary]
    return "\n".join(lines + summary)


def _peek(data: bytes) -> str:
    try:
        return data[:120].decode("utf-8")
    except UnicodeDecodeError:
        return data[:60].hex()


def report_json(report: dict) -> dict:
    """The report with bytes made JSON-safe."""
    out = dict(report)
    files = []
    for f in report["dropped_files"]:
        f = dict(f)
        if "data" in f:
            data = f.pop("data")
            try:
                f["text"] = data.decode("utf-8")
            except UnicodeDecodeError:
                f["hex"] = data.hex()
        files.append(f)
    out["dropped_files"] = files
    out["iocs_defanged"] = defang_iocs(report["iocs"])
    return out
