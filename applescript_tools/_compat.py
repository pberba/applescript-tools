"""The old import name, kept working after the move to `applescript_tools`.

`applescript_decompiler.X` is the same module object as
`applescript_tools.X`: classes, functions and module state are shared, so
code mixing old and new imports works."""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys

ALIASES = {
    "applescript_decompiler": "applescript_tools",
}


class _AliasFinder(importlib.abc.MetaPathFinder, importlib.abc.InspectLoader):
    def find_spec(self, name, path=None, target=None):
        real = _real_name(name)
        if real is None:
            return None
        found = importlib.util.find_spec(real)
        if found is None:
            return None
        return importlib.util.spec_from_loader(name, self, is_package=found.submodule_search_locations is not None)

    def create_module(self, spec):
        module = importlib.import_module(_real_name(spec.name))
        spec.loader_state = module.__spec__  # see exec_module
        return module

    def exec_module(self, module):
        # Already executed under its real name. Importing it under the old one
        # set its `__spec__` to the alias: put its own back, which is what
        # finds its package data (importlib.resources).
        module.__spec__ = module.__spec__.loader_state

    # `python -m applescript_decompiler.decompiler` (runpy) asks the loader for the code
    def get_code(self, fullname):
        real = importlib.util.find_spec(_real_name(fullname))
        return real.loader.get_code(real.name)

    def get_source(self, fullname):
        real = importlib.util.find_spec(_real_name(fullname))
        return real.loader.get_source(real.name)


def _real_name(name: str):
    """`applescript_tools.x` for `applescript_decompiler.x`; None for any other module."""
    for old, new in ALIASES.items():
        if name.startswith(old + "."):
            return new + name[len(old):]
    return None


def install():
    if not any(isinstance(f, _AliasFinder) for f in sys.meta_path):
        sys.meta_path.insert(0, _AliasFinder())
