"""Terminology tables for the offline compiler: name -> code.

Sources, in lookup order: the current `tell` target's sdef, StandardAdditions,
then AppleScript's core terminology (the `aeut` resource of
AppleScript.component: data/core_aeut.json). They are the files the
decompiler names terms from (applescript_tools.utils), so the parser reads
what the decompiler prints: the dictionaries in the
APPLESCRIPT_DECOMPILER_SDEF_DIR directories and term_overrides.json too.
"""

from dataclasses import dataclass, field
from functools import lru_cache

# labels a handler takes without `given` (`on rangeSum from a thru b`)
from applescript_tools.ast import PREPOSITIONS  # noqa: F401
from applescript_tools.utils import DEFAULT_SUITE, core_suites, sdef_key, sdef_root, term_overrides


@dataclass
class Term:
    words: tuple
    kind: str  # cmd | class | prop | enum
    code: str
    plural: bool = False
    # commands only: parameter words -> code, and whether it is boolean-ish
    params: dict = field(default_factory=dict)
    source: str = ""
    enumeration: str = ""  # enumerators: the enumeration's code


class Dictionary:
    def __init__(self, name):
        self.name = name
        self.by_first = {}  # first word -> [Term], longest first

    def add(self, name, kind, code, **kw):
        if not name or not code:
            return
        words = tuple(name.lower().split())
        t = Term(words, kind, fourcc(code), source=self.name, **kw)
        lst = self.by_first.setdefault(words[0], [])
        # keep the first definition of the same (words, kind); a command defined
        # twice (`path to` an application / a folder) keeps both parameter sets
        for x in lst:
            if x.words == words and x.kind == kind:
                if kind == "cmd" and x.code == t.code:
                    for k, v in t.params.items():
                        x.params.setdefault(k, v)
                return
        lst.append(t)
        lst.sort(key=lambda x: -len(x.words))

    def match(self, words, i):
        """All terms matching words[i:], longest first."""
        out = []
        for t in self.by_first.get(words[i], []):
            n = len(t.words)
            if tuple(words[i:i + n]) == t.words:
                out.append(t)
        return out


def fourcc(code):
    """sdef codes are 4 chars, or 0x-prefixed hex for non-printable ones"""
    if code.startswith("0x"):
        return bytes.fromhex(code[2:]).decode("latin-1")
    return code


def _params_of(el):
    return {tuple(p.get("name").lower().split()): p.get("code")
            for p in el.findall("parameter") if p.get("name") and p.get("code")}


def load_sdef(root, name):
    d = Dictionary(name)
    for el in root.iter("command"):
        d.add(el.get("name"), "cmd", el.get("code"), params=_params_of(el))
    for el in root.iter("class"):
        d.add(el.get("name"), "class", el.get("code"))
        if el.get("plural"):
            d.add(el.get("plural"), "class", el.get("code"), plural=True)
    for tag in ("property", "contents"):  # `contents`: a property that stands for its object
        for el in root.iter(tag):
            d.add(el.get("name"), "prop", el.get("code"))
    for en in root.iter("enumeration"):
        for el in en.findall("enumerator"):
            d.add(el.get("name"), "enum", el.get("code"), enumeration=fourcc(en.get("code") or ""))
    for tag in ("value-type", "record-type"):
        for el in root.iter(tag):
            d.add(el.get("name"), "class", el.get("code"))
    return _with_overrides(d, name)


def _with_overrides(d, suite):
    """Adds the names term_overrides.json gives and the dictionary doesn't.
    The file doesn't say what a name is, so it is read as a class and as a
    property (System Events' `folder action 1`, `folder actions enabled`).
    A name the dictionary has keeps its code (System Events' `enabled`
    compiles to enaB); with the override's code it is that code's name, not
    a plural (`application`, listed after `app`)."""
    for code, name in term_overrides().get(suite, {}).items():
        words = tuple(name.lower().split())
        same = [t for t in d.by_first.get(words[0], []) if t.words == words and t.kind != "cmd"]
        for t in same:
            if t.code == code:
                t.plural = False
        if not same:
            d.add(name, "class", code)
            d.add(name, "prop", code)
    return d


@lru_cache(None)
def core():
    d = Dictionary("core")
    for s in core_suites():  # without the suites scripts don't see (`node` stays a variable)
        for e in s["events"]:
            d.add(e["name"], "cmd", e["code"],
                  params={tuple(n.lower().split()): k for k, n in e["params"]})
        for c in s["classes"]:
            # aeut lists the plural as a second class with the same code
            plural = any(x["code"] == c["code"] for x in s["classes"][:s["classes"].index(c)])
            d.add(c["name"], "class", c["code"], plural=plural)
            for k, n in c["props"]:
                d.add(n, "prop", k)
        for k, n in s["comparisons"]:
            d.add(n, "enum", k)
        for _, items in s["enums"]:
            for k, n in items:
                d.add(n, "enum", k)
    return _with_overrides(d, DEFAULT_SUITE)


def standard_additions(key=None):
    return app("StandardAdditions", key)


def app(name, key=None):
    """`key`: a `sdef_key()` taken earlier (the parser's, once per parse);
    without it the directories are looked at now."""
    return _dictionary(name, key or sdef_key())


@lru_cache(256)  # (not without limit: a key for every state of the directories)
def _dictionary(name, key):
    """The application's dictionary, from the file the decompiler uses
    (parsed once by utils); built again when the variable or a file in its
    directories changes."""
    root = sdef_root(name, key)
    return load_sdef(root, name) if root is not None else None


def lookup(words, i, target=None, key=None, kind=None):
    """Longest match over target app -> StandardAdditions -> core. `kind`:
    among terms of that kind only (`x as alias` is the class, though
    Standard Additions has a property `alias` too)."""
    found = []  # (dictionary rank, term)
    key = key or sdef_key()
    for rank, d in enumerate(([app(target, key)] if target else []) + [standard_additions(key), core()]):
        if d is None:
            continue
        found += [(rank, t) for t in d.match(words, i) if kind is None or t.kind == kind]
    if not found:
        return []
    n = max(len(t.words) for _, t in found)
    found = [(r, t) for r, t in found if len(t.words) == n]
    # longest wins; among equals, the closest dictionary wins (the tell
    # target's `folder` class over StandardAdditions' `folder` property)
    best = min(r for r, _ in found)
    return [t for r, t in found if r == best]
