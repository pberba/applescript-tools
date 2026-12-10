"""`osatool emulate`: emulate a compiled AppleScript and report what it
would do, without running anything."""

from __future__ import annotations

import argparse
import contextlib
import copy
import re
import io
import json
import os
import sys
import zipfile

from applescript_tools import loading
from applescript_tools.emulator.mac.answers import ASK_KINDS, DEFAULT_ASK, Answers, load_answers, update_answers_file
from applescript_tools.emulator.analysis.explore import explore
from applescript_tools.loading import DEFAULT_ZIP_PASSWORD, read_zip
from applescript_tools.emulator.mac.vfs import VFile
from applescript_tools.emulator.core.interpreter import Emulator
from applescript_tools.emulator.observer import EmulationObserver
from applescript_tools.emulator.analysis.report import format_text, next_steps, not_emulated, report_json, warnings


def load_script_ast(path: str):
    """The AST of a compiled script (decompiled) or of source text (parsed)."""
    return load_input(path)[0]


def load_input(path: str, zip_password: str = DEFAULT_ZIP_PASSWORD, member: str = None):
    """(script AST, zip sample or None) for a compiled script, a bundle,
    source text, or a zip holding one of them."""
    from applescript_tools.disassembler.engine.fasparser import Loader
    from applescript_tools.decompiler import decompile_script
    from applescript_tools.jxa import is_jxa, resolve_script_path

    if not os.path.exists(path):
        raise SystemExit(f"{path}: no such file")
    if os.path.isfile(path) and zipfile.is_zipfile(path):
        sample = read_zip(path, zip_password, member)
        if loading.is_jxa(sample.data):
            raise SystemExit(f"{sample.member} is JavaScript for Automation, which is not emulated")
        try:
            if loading.is_compiled(sample.data):
                return loading.decompile_bytes(sample.data), sample
            return _parse_text(sample.data, sample.member), sample
        except SystemExit:
            raise
        except Exception as e:
            raise SystemExit(f"cannot read {sample.member} from {path}: {type(e).__name__}: {e}")
    if os.path.isfile(path) and not _is_compiled(path):
        with open(path, "rb") as f:
            return _parse_text(f.read(), path), None
    if is_jxa(path):
        raise SystemExit("JavaScript for Automation scripts are not emulated (use osatool decompile to read the source)")
    with contextlib.redirect_stderr(io.StringIO()):
        return decompile_script(Loader().load(resolve_script_path(path))[-1], []), None


def _parse_text(data: bytes, label: str):
    """AppleScript source, parsed with the offline compiler, or a shell script."""
    text = loading.decode_source(data)
    first = text.lstrip().split("\n", 1)[0]
    if re.match(r"#!\s*(/usr/bin/env\s+)?(/bin/|/usr/bin/|/usr/local/bin/)?(ba|z|k)?sh\b", first):
        return shell_script(text)  # a shell script: through the shell emulation
    try:
        return loading.parse_source(data)
    except Exception as e:
        raise SystemExit(f"cannot parse {label}: {e} (to emulate osacompile's exact result, compile it with "
                         "osacompile yourself and pass the .scpt; see docs/compiler.md)")


def _vfs_location(zip_path: str, home: str) -> str:
    """Where a zip's members appear on the virtual disk: as if the archive
    had been extracted into ~/Downloads/<zip name>/."""
    stem = os.path.splitext(os.path.basename(zip_path))[0]
    return f"{home}/Downloads/{stem}"


def shell_script(text: str):
    """A Script AST that runs a shell script through the emulator's shell,
    like `do shell script` with its text."""
    from applescript_tools import ast as A

    call = A.CommandCall(command_name="sysoexec", arguments=[A.StringLiteral(value=text)])
    return A.Script(handlers=[A.Handler(name="run", body=[A.ExprStatement(expr=call)])])


def _is_compiled(path: str) -> bool:
    with open(path, "rb") as f:
        head = f.read(16)
    return head.startswith(b"Fasd") or b"JsOsaDAS" in head


def emulate_file(path: str, answers=None, *, observer: EmulationObserver | None = None, **options) -> dict:
    """Emulate a script file (or a zip holding one) and return the report
    (see `report_json`). `brute_force=True` explores both sides of `if`s
    over up to `max_runs` runs and returns the deepest, with the IOCs of
    every explored path; `runs`, a list, gets one entry per run made.
    An optional observer receives execution facts from every attempt."""
    entry = options.pop("entry", None)
    zip_password = options.pop("zip_password", DEFAULT_ZIP_PASSWORD)
    member = options.pop("member", None)
    brute_force = options.pop("brute_force", None)
    if brute_force is True:
        brute_force = "all"  # flip every condition; "unknown" (library only) flips unknown ones
    max_runs = options.pop("max_runs", 40)
    runs = options.pop("runs", None)
    script, sample = load_input(path, zip_password, member)
    answers = answers if answers is not None else Answers()
    stages = {}  # nested stages, parsed once for all the runs

    def run(flips=frozenset()):
        # each run starts from the same answers (rules count their calls) and a fresh disk
        run_answers = copy.deepcopy(answers) if brute_force else answers
        if brute_force:
            run_answers.interactive = False
        emu = Emulator(answers=run_answers, script_path=os.path.abspath(path), branch_mode=brute_force,
                       flips=flips, stages=stages, observer=observer, **options)
        name = os.path.basename(path)
        if sample is not None:
            # the archive's members, as if extracted into ~/Downloads/<zip name>/
            base = _vfs_location(path, emu.mac.home)
            for member_name, data in sample.files.items():
                emu.mac.vfs.files[emu.mac.vfs.norm(base + "/" + member_name)] = VFile(data=data)
            emu.script_path = emu.mac.vfs.norm(base + "/" + sample.member)
            name = sample.member
            emu.event("note", message=f"loaded {sample.member} from {os.path.basename(path)} "
                      f"({len(sample.files)} members, extracted in memory to {base}/)")
        if getattr(script, "unparsed", None):
            from applescript_tools.emulator.core.interpreter import skipped_lines

            emu.event("parse_skipped", lines=skipped_lines(script.unparsed), count=len(script.unparsed),
                      note="the parser couldn't read these lines; they are not emulated")
        emu.run(script, name=name, entry=entry)
        return emu

    report = explore(run, max_runs=max_runs, log=runs) if brute_force else run().report()
    report["not_emulated"] = not_emulated(report)
    report["warnings"] = warnings(report)
    report["next_steps"] = next_steps(report, {
        "brute_force": brute_force, "assume_files": options.get("assume_files"),
        "keep_going": options.get("keep_going"), "interactive": answers.interactive})
    return report


def main(argv=None, prog="applescript_emulate"):
    ap = argparse.ArgumentParser(
        prog=prog,
        description="Emulate an AppleScript (compiled or source) and report what it would do, for triage "
        "without a Mac VM. Nothing is executed: shell commands, dialogs, Apple events, downloads and file "
        "writes get fake answers and are logged. The report is the files it drops and the IOCs; -v adds the "
        "trace, -vv the decoded strings, the questions nothing answered and suggested next steps.",
        epilog=f"Typical runs:  {prog} sample.zip  |  ... --brute-force --assume-files  |  "
        "... --answers a.toml --update-answers, fill in the \"?\" values, run again  |  ... -i. "
        "See docs/emulator.md.",
    )
    ap.add_argument("script", nargs="?", help="compiled .scpt, .scptd or .app, AppleScript source text, a shell "
                    "script, or a zip holding one (e.g. from VirusTotal)")

    g = ap.add_argument_group("input")
    g.add_argument("--zip-password", default=DEFAULT_ZIP_PASSWORD,
                   help=f"password of an encrypted zip (default {DEFAULT_ZIP_PASSWORD!r}, as VirusTotal and "
                   "MalwareBazaar use); AES zips need pyzipper")
    g.add_argument("--zip-file", metavar="PATH", help="the script inside a zip, when it holds several")

    g = ap.add_argument_group("answers")
    g.add_argument("-a", "--answers", metavar="FILE", help="answers file (.toml or .json): replies to questions, "
                   "and changes to the fake Mac. A value of \"?\" means not answered yet")
    g.add_argument("--update-answers", action="store_true",
                   help="add the questions nothing answered to the --answers file (created if missing), each "
                   "with the value \"?\" to fill in, and save the replies typed with -i. The rest of the file "
                   "is kept")
    g.add_argument("-i", "--interactive", action="store_true",
                   help="ask on the terminal when nothing answers a shell command, a download or an unknown if "
                   "condition. Defaults are pre-filled: Enter accepts, ? = leave unknown, Ctrl-D = stop and "
                   "print the summary")
    g.add_argument("--ask", metavar="KINDS", default=None,
                   help="what -i asks about, comma-separated: shell, url, dialog, app, all-conditionals (every "
                   "if, also known ones), or all. Default shell,url; unknown ifs are always asked. Implies -i")
    g.add_argument("--print-defaults", action="store_true",
                   help="print the fake Mac (default_mac.toml) and exit; any of it can be changed in an answers file")

    g = ap.add_argument_group("exploration (off by default: every IOC of a plain run is one the script reaches)")
    g.add_argument("--brute-force", action="store_true",
                   help="run several times, inverting if decisions, and report the deepest run plus IOCs from every "
                   "explored path; gets past anti-VM and other checks. IOCs only seen this way are tagged forced")
    g.add_argument("--assume-files", action="store_true",
                   help="pretend every file and folder the script looks for exists, so file stealers go as far "
                   "as on a real Mac; tagged assumed")
    g.add_argument("-k", "--keep-going", action="store_true",
                   help="skip errors nothing catches and continue with the next statement (more coverage, less "
                   "faithful)")

    g = ap.add_argument_group("output")
    g.add_argument("--json", action="store_true",
                   help="print the report as JSON: the status, the dropped files and the IOCs; -v adds the "
                   "trace (events), -vv everything else")
    g.add_argument("-o", "--out", metavar="FILE", help="also write the whole JSON report to this file")
    g.add_argument("--dump-dir", metavar="DIR", help="write dropped files, nested scripts and report.json here")
    g.add_argument("--defang", choices=("iocs", "all", "none"), default="iocs",
                   help="defang URLs, domains and IPs in the text: in the IOCs and dropped files (default), everywhere, "
                   "or nowhere. JSON keeps raw values; the whole report (-vv, -o) adds iocs_defanged")
    g.add_argument("-v", "--verbose", action="count", default=0,
                   help="-v: the trace and what isn't emulated too. -vv: also the decoded strings, the unanswered questions, the next "
                   "steps and every IOC's origin; every trace event, with the calling handler")

    g = ap.add_argument_group("advanced")
    g.add_argument("--entry", metavar="HANDLER", help="start from this handler instead of run (a user handler, or "
                   "open/idle/quit). Without a run handler, every event handler is emulated")
    g.add_argument("--no-defaults", action="store_true",
                   help="don't answer host-profiling commands and IP lookups from the fake Mac: make them questions")
    g.add_argument("--max-steps", type=int, default=200_000, metavar="N", help="statement budget (default 200000)")
    g.add_argument("--max-runs", type=int, default=40, metavar="N", help="run budget for --brute-force (default 40)")
    args = ap.parse_args(argv)
    if args.print_defaults:
        from applescript_tools.emulator.mac.answers import DEFAULTS_PATH

        print(DEFAULTS_PATH.read_text(encoding="utf-8"), end="")
        return 0
    if not args.script:
        ap.error("a script to emulate is required")

    kinds = tuple(k.strip() for k in args.ask.split(",") if k.strip()) if args.ask else DEFAULT_ASK
    unknown = set(kinds) - set(ASK_KINDS) - {"all"}
    if unknown:
        ap.error(f"--ask: unknown kind(s) {', '.join(sorted(unknown))}; use {', '.join(ASK_KINDS)} or all")
    interactive = args.interactive or args.ask is not None
    if interactive and not sys.stdin.isatty():
        print("--interactive needs a terminal; continuing without prompts", file=sys.stderr)
    if interactive and args.brute_force:
        print("--interactive is ignored with --brute-force (it runs many times)", file=sys.stderr)
    if args.update_answers and not args.answers:
        ap.error("--update-answers needs --answers FILE (the file to add the questions to)")
    if args.answers and not os.path.exists(args.answers) and not args.update_answers:
        ap.error(f"--answers: {args.answers} doesn't exist (add --update-answers to create it)")
    answers = load_answers(args.answers if args.answers and os.path.exists(args.answers) else None,
                           interactive=interactive, ask_kinds=kinds)
    report = emulate_file(
        args.script, answers=answers, entry=args.entry,
        max_steps=args.max_steps,
        keep_going=args.keep_going, zip_password=args.zip_password, member=args.zip_file,
        brute_force=args.brute_force, max_runs=args.max_runs, profile_defaults=not args.no_defaults,
        verbose_trace=args.verbose >= 2, trace_defang=args.defang == "all",
        assume_files=args.assume_files,
    )
    if args.update_answers and report["unanswered"]:  # they're about to be in the file: say so
        report["next_steps"] = [h for h in report["next_steps"] if "--update-answers" not in h] + [
            f"{len(report['unanswered'])} question(s) are unanswered: they're in {args.answers} with the value "
            "\"?\". Replace the ones you know and run again."]
    data = report_json(report)
    if args.json:
        text = json.dumps(report_json(report, args.verbose), indent=2, ensure_ascii=False, default=str)
        # the controls json leaves as they are (DEL, C1), escaped: a terminal would obey them
        print(re.sub("[\x7f-\x9f]", lambda m: "\\u%04x" % ord(m.group()), text))
    else:
        print(format_text(report, verbose=args.verbose, defang=args.defang))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, default=str)
    if args.dump_dir:
        dump(report, data, args.dump_dir)
    if args.update_answers:
        try:  # with --brute-force, the questions of every explored path
            added, filled = update_answers_file(args.answers, report["unanswered"], answers.typed)
        except ValueError as e:
            print(f"\n{e}", file=sys.stderr)
            return 2
        print(f"\n{args.answers}: {added} question(s) added, {filled} filled in from your replies"
              + (' (replace each "?" with a reply, then run again)' if added else ""), file=sys.stderr)
    return 0 if report["status"] == "completed" else 1


def dump(report: dict, data: dict, out_dir: str):
    files_dir = os.path.join(out_dir, "files")
    os.makedirs(files_dir, exist_ok=True)
    names = set()
    for f in report["dropped_files"]:
        if "data" not in f:
            continue
        name = f["path"].strip("/").replace("/", "__") or "root"
        if f.get("deleted"):  # what the path held before the script deleted it: the path may hold a file again
            name += ".deleted" if name + ".deleted" not in names else ".deleted-" + f["sha256"][:8]
        names.add(name)
        with open(os.path.join(files_dir, name), "wb") as out:
            out.write(f["data"])
    for i, nested in enumerate(report["nested_scripts"], 1):
        with open(os.path.join(out_dir, f"nested_{i}_event{nested['event']}.applescript"), "w", encoding="utf-8") as out:
            out.write(nested["source"] + "\n")
    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as out:
        json.dump(data, out, indent=2, ensure_ascii=False, default=str)


def cli():
    sys.exit(main())


if __name__ == "__main__":
    cli()
