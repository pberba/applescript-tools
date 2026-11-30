"""How a model says which Apple events it emulates: `@command(code)`.

Apple event codes (`coreclon`, `sysoexec`) aren't names, so the models that
answer them (Standard Additions, the applications) register a method per
code. The shell and ObjC models are looked up by name instead (`cmd_curl`,
`i_NSString_length`): a command or selector is already an identifier."""

from typing import Dict


def command(code: str):
    """Register a method for an Apple event code (`coreclon` is duplicate)."""
    def register(fn):
        fn.apple_event = code
        return fn
    return register


def commands_of(cls) -> Dict[str, str]:
    """{Apple event code: method name} for a model class and its bases; a
    subclass's method for a code replaces its base's."""
    found = {}
    for klass in reversed(cls.__mro__):
        for attr, fn in vars(klass).items():
            if getattr(fn, "apple_event", None):
                found[fn.apple_event] = attr
    return found
