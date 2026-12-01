"""`osatool`: the command line of applescript-tools.

    osatool decompile sample.scpt      # applescript_decompile
    osatool disassemble sample.scpt    # applescript_disassemble
    osatool emulate sample.zip         # applescript_emulate
"""

from __future__ import annotations

import sys

COMMANDS = {
    "decompile": ("decompile compiled (run-only) AppleScript and JXA, also from sample zips",
                  "applescript_tools.decompiler", "cli"),
    "disassemble": ("print the bytecode of a compiled script", "applescript_tools.disassembler.disassembler", "cli"),
    "emulate": ("emulate a script with a fake Mac and report what it would do (nothing is executed)",
                "applescript_tools.emulator.cli", "main"),
}


def usage() -> str:
    lines = ["usage: osatool <command> [options] ...", "",
             "Tools for analysing AppleScript (applescript-tools). Commands:", ""]
    lines += [f"  {name:<12} {help_}" for name, (help_, _, _) in COMMANDS.items()]
    lines += ["", "Run `osatool <command> --help` for a command's options, `osatool --version` for the version."]
    return "\n".join(lines)


def main(argv=None) -> int:
    import importlib

    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(usage())
        return 0 if argv else 2
    if argv[0] in ("-V", "--version"):
        from importlib.metadata import PackageNotFoundError, version

        try:
            print(f"osatool (applescript-tools) {version('applescript-tools')}")
        except PackageNotFoundError:
            print("osatool (applescript-tools), not installed")
        return 0
    name, rest = argv[0], argv[1:]
    if name not in COMMANDS:
        print(f"osatool: unknown command {name!r}\n\n{usage()}", file=sys.stderr)
        return 2
    _, module, func = COMMANDS[name]
    entry = getattr(importlib.import_module(module), func)
    try:
        result = entry(rest, prog=f"osatool {name}")
    except BrokenPipeError:  # `osatool … | head`: the reader stopped early
        import os

        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    sys.exit(main())
