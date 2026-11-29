"""An offline AppleScript compiler front end: source text -> the
decompiler's AST, without osacompile (no macOS needed, no applications
launched to load their dictionaries).

    from applescript_decompiler.compiler import parse
    script = parse(source)            # an applescript_decompiler.ast.Script
    script = parse(source, lenient=True)   # skip lines it can't read

The AST is the one `decompile_script()` builds from bytecode, so the
emulator, IOC extraction and hashing work the same on source and compiled
scripts. Terms are resolved from the tell target's bundled .sdef, then
Standard Additions, then AppleScript's core terminology (data/core_aeut.json).
See docs/compiler.md.
"""

from applescript_decompiler.compiler.parser import ParseError, parse, parse_lenient

__all__ = ["ParseError", "parse", "parse_lenient"]
