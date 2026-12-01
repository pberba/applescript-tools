#!/usr/bin/env python3

import json
import xml.etree.ElementTree as ET
import sys
import os
from pprint import pprint
from collections import defaultdict
from functools import lru_cache
from importlib import resources
import importlib
import importlib.util
from pathlib import Path


def parse_sdef(path):
    return sdef_commands(ET.parse(path).getroot())


def sdef_commands(root):
    # Note: We should be able to parse more, like classes. TODO?
    commands = {}

    # Find all <command> elements anywhere in the document
    for cmd in root.findall(".//command"):
        cmd_code = cmd.get("code")
        cmd_name = cmd.get("name")

        if not cmd_code:
            continue

        params = {}

        for param in cmd.findall("parameter"):
            p_code = param.get("code")
            p_name = param.get("name")

            if p_code and p_name:
                params[p_code] = p_name

        commands[cmd_code] = {
            "name": cmd_name,
            "parameters": params,
        }

    return commands


def load_sdefs_from_folder(folder_path):
    result = defaultdict(dict)

    for filename in os.listdir(folder_path):
        if not filename.lower().endswith(".sdef"):
            continue

        full_path = os.path.join(folder_path, filename)
        app_name = os.path.splitext(filename)[0]  # "Finder.sdef" -> "Finder"

        # Parse the file
        commands = parse_sdef(full_path)

        result[app_name] = commands

    return result


def load_sdefs_from_package():
    return load_package_sdefs()[0]


SDEF_DIR_ENV = "APPLESCRIPT_DECOMPILER_SDEF_DIR"


def load_package_sdefs():
    """Parse each bundled sdef once. Returns (app name -> commands,
    enumerator code -> name), e.g. 'rndS' -> 'as taught in school'; for
    enumerators the first definition wins.

    Directories listed in the APPLESCRIPT_DECOMPILER_SDEF_DIR environment
    variable (os.pathsep-separated) are loaded after the bundled ones, so a
    .sdef dropped there adds terms for an unbundled app, or overrides a
    bundled app's commands when the filename stem matches."""
    result = defaultdict(dict)
    enumerators = {}

    for app_name, root in sdef_roots():
        result[app_name] = sdef_commands(root)
        for enumerator in root.iter("enumerator"):
            code, name = enumerator.get("code"), enumerator.get("name")
            if code and name:
                enumerators.setdefault(code, name)
        # An enumerator code is only unique with its enumeration ('desk' is
        # "desktop" in afdr but "desktop folder" in afdm), so also key each
        # one as the compiled value: enumeration code + enumerator code.
        # Non-printable codes are written in hex (`caution` is 0x00000002).
        for enumeration in root.iter("enumeration"):
            prefix = enumeration.get("code") or ""
            for enumerator in enumeration.findall("enumerator"):
                code, name = enumerator.get("code") or "", enumerator.get("name")
                if not (code and name and len(prefix) == 4):
                    continue
                if code.startswith("0x"):
                    code = bytes.fromhex(code[2:]).decode("latin-1")
                enumerators.setdefault(prefix + code, name)

    return result, enumerators


def sdef_roots(key=None):
    """[(app name, parsed sdef)] for the bundled dictionaries, then those in
    the APPLESCRIPT_DECOMPILER_SDEF_DIR directories. The bundled files are
    parsed once; the others again when `sdef_key()` changes. `key`: a
    `sdef_key()` taken earlier, whose files are the ones read."""
    key = key or sdef_key()
    if _SDEF_ROOTS.get("key") != key:
        roots = list(_bundled_sdef_roots())
        for path, _, _ in key[1]:
            roots.append((Path(path).stem, ET.parse(path).getroot()))  # "Finder.sdef" -> "Finder"
        _SDEF_ROOTS.update(key=key, roots=roots)
    return _SDEF_ROOTS["roots"]


_SDEF_ROOTS = {}  # key: the `sdef_key()` that `roots` was read for


def sdef_key():
    """What the dictionaries are read from, to cache by: the variable's
    value and (path, modification time, size) of each .sdef in its
    directories. It changes when a file is added there, changed or removed."""
    extra_dirs = os.environ.get(SDEF_DIR_ENV, "")
    files = []
    for extra in extra_dirs.split(os.pathsep):
        if extra and os.path.isdir(extra):
            for entry in sorted(os.scandir(extra), key=lambda e: e.name):
                if entry.is_file() and entry.name.lower().endswith(".sdef"):
                    stat = entry.stat()
                    files.append((entry.path, stat.st_mtime_ns, stat.st_size))
    return extra_dirs, tuple(files)


@lru_cache(None)
def _bundled_sdef_roots():
    roots = []
    for entry in sorted(resources.files("applescript_tools.data").iterdir(), key=lambda e: e.name):
        if entry.is_file() and entry.suffix.lower() == ".sdef":
            with entry.open("rb") as f:
                roots.append((entry.stem, ET.parse(f).getroot()))
    return roots


def sdef_root(name, key=None):
    """The dictionary of that name; a file in the variable's directories
    comes before the bundled one. None when there is none."""
    return next((root for app_name, root in reversed(sdef_roots(key)) if app_name == name), None)


# ---- term names: code -> name -------------------------------------------------
#
# Three files in data/ say what a four-character code is called:
#   core_aeut.json       AppleScript's own terms (the `aeut` resource of
#                        AppleScript.component)
#   *.sdef               each application's terms, and Standard Additions'
#   term_overrides.json  the few names those two don't give (see
#                        docs/scripting-dictionaries.md)

# suites of the core terminology that scripts don't see (`node` stays a variable)
LEGACY_CORE_SUITES = {"QuickDraw Graphics Suite", "QuickDraw Graphics Supplemental Suite", "Table Suite",
                      "Macintosh Connectivity Classes"}
# sdef elements that define a term
# (`contents` is a property that stands for its object: Terminal's `selected tab`)
_TERM_TAGS = {"command", "event", "parameter", "class", "property", "contents", "enumerator", "value-type",
              "record-type"}
_COMMAND_TAGS = {"command", "event", "parameter"}

DEFAULT_SUITE = "AppleScript Language"


def _term_key(code):
    """Terms are keyed by four characters: an event's id (`aevtodoc` -> `odoc`)."""
    if code.startswith("0x"):
        code = bytes.fromhex(code[2:]).decode("latin-1")
    return code[4:] if len(code) == 8 else code


def core_terms():
    """{code: name} of AppleScript's own terminology; the first definition of
    a code wins (later ones are plurals and synonyms)."""
    terms = {}

    def add(code, name):
        # a name that isn't words (`<Inheritance>`) is not a term to print
        if code and name and (name[0].isalnum() or len(name) <= 2):
            terms.setdefault(_term_key(code), name)

    for suite in core_suites():
        for event in suite["events"]:
            add(event["code"], event["name"])
            for code, name in event["params"]:
                add(code, name)
        for cls in suite["classes"]:
            add(cls["code"], cls["name"])
            for code, name in cls["props"]:
                add(code, name)
        for code, name in suite["comparisons"]:
            add(code, name)
        for _, items in suite["enums"]:
            for code, name in items:
                add(code, name)
    return terms


@lru_cache(None)
def core_suites():
    """The suites of core_aeut.json that scripts see (read once)."""
    with resources.files("applescript_tools.data").joinpath("core_aeut.json").open(encoding="utf-8") as f:
        return [suite for suite in json.load(f)["0"] if suite["name"] not in LEGACY_CORE_SUITES]


def core_class_codes():
    """The codes of AppleScript's own classes (`TEXT`, `file`, `list`, …)."""
    return {_term_key(cls["code"]) for suite in core_suites() for cls in suite["classes"]}


def core_command_parameters():
    """{command name: {parameter code: name}} for AppleScript's own commands
    (`make`, `duplicate`, …, and the labels of a handler call)."""
    params = {}
    for suite in core_suites():
        for event in suite["events"]:
            for code, name in event["params"]:
                params.setdefault(event["name"], {}).setdefault(code, name)
    return params


def sdef_terms(root, tags=_TERM_TAGS):
    """{code: name} of a scripting dictionary, in document order; the first
    definition of a code wins. A class, property or enumerator comes before
    a command or parameter that ends in the same four characters (System
    Events' `connected`, not `connect`): commands are named by their full
    code, from `load_package_sdefs`."""
    terms, commands = {}, {}
    for el in root.iter():
        code, name = el.get("code"), el.get("name")
        if code and name and el.tag in tags:
            (commands if el.tag in _COMMAND_TAGS else terms).setdefault(_term_key(code), name)
    for code, name in commands.items():
        terms.setdefault(code, name)
    return terms


def standard_additions_terms():
    """Standard Additions classes, properties and enumerators (not command
    parameters, whose codes mean something only for their command)."""
    root = sdef_root("StandardAdditions")
    if root is None:
        return {}
    terms = sdef_terms(root, _TERM_TAGS - _COMMAND_TAGS)
    terms.update(term_overrides().get("StandardAdditions", {}))
    return terms


@lru_cache(None)
def term_overrides():
    """{suite: {code: name}} of term_overrides.json (read once)."""
    with resources.files("applescript_tools.data").joinpath("term_overrides.json").open(encoding="utf-8") as f:
        return {suite: names for suite, names in json.load(f).items() if not suite.startswith("_")}


def get_event_code_mapping():
    """{suite: {code: name}}: "AppleScript Language" for AppleScript's own
    terms, and one suite per scripting dictionary, named like the
    application ("Finder", "System Events", "StandardAdditions")."""
    event_code = defaultdict(dict)
    event_code[DEFAULT_SUITE] = core_terms()
    classes = core_class_codes()
    for app_name, root in sdef_roots():
        # A later file of the same name replaces the bundled one. AppleScript's
        # own classes keep AppleScript's name: dictionaries repeat them, or
        # reuse their codes, under other names (`Text` for `string`, `file URL`
        # for `file`).
        event_code[app_name] = {code: name for code, name in sdef_terms(root).items() if code not in classes}
    for suite, names in term_overrides().items():
        event_code[suite].update(names)
    # the name the published terminology tables use
    event_code["Standard Additions"] = event_code["StandardAdditions"]
    return event_code


def load_object(dotted_path: str):
    """
    Load an object (class, function, etc.) from a dotted path string.

    Examples:
        "local.decrypt" -> from local import decrypt   # local.py in CWD
    """
    try:
        module_path, attr_name = dotted_path.rsplit(".", 1)
    except ValueError:
        raise ValueError(f"Invalid path '{dotted_path}'. Expected format 'module.attr'")

    try:
        # First, try normal import (installed/real modules)
        module = importlib.import_module(module_path)
    except ModuleNotFoundError as e:
        # Only fallback if *this* module is missing, not some dependency inside it
        if e.name != module_path:
            raise

        # Fallback: treat module_path as a local file in the current working directory
        rel_path = Path(*module_path.split(".")).with_suffix(".py")
        file_path = Path.cwd() / rel_path

        if not file_path.exists():
            # No local file either; re-raise original error
            raise ModuleNotFoundError(
                f"Cannot find module '{module_path}' "
                f"either as an installed module or as '{file_path}'."
            ) from e

        spec = importlib.util.spec_from_file_location(module_path, file_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not load module from '{file_path}'")

        module = importlib.util.module_from_spec(spec)
        sys.modules[module_path] = module
        spec.loader.exec_module(module)

    try:
        return getattr(module, attr_name)
    except AttributeError:
        raise ImportError(f"Module '{module_path}' has no attribute '{attr_name}'")

