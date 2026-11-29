"""Terminology tables for the offline compiler: name -> code.

Sources, in lookup order: the current `tell` target's sdef, StandardAdditions,
then AppleScript's core terminology (the `aeut` resource of
AppleScript.component, extracted by extract_aeut.py).
"""

import json
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).parent
APP_SDEFS = HERE.parent / "data"  # the decompiler's bundled app dictionaries


# labels a handler takes without `given` (`on rangeSum from a thru b`)
from applescript_decompiler.ast import PREPOSITIONS  # noqa: E402,F401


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


def load_sdef(path, name):
    d = Dictionary(name)
    root = ET.parse(path).getroot()
    for el in root.iter("command"):
        d.add(el.get("name"), "cmd", el.get("code"), params=_params_of(el))
    for el in root.iter("class"):
        d.add(el.get("name"), "class", el.get("code"))
        if el.get("plural"):
            d.add(el.get("plural"), "class", el.get("code"), plural=True)
    for el in root.iter("property"):
        d.add(el.get("name"), "prop", el.get("code"))
    for en in root.iter("enumeration"):
        for el in en.findall("enumerator"):
            d.add(el.get("name"), "enum", el.get("code"), enumeration=fourcc(en.get("code") or ""))
    for tag in ("value-type", "record-type"):
        for el in root.iter(tag):
            d.add(el.get("name"), "class", el.get("code"))
    return d


@lru_cache(None)
def core():
    d = Dictionary("core")
    suites = json.load(open(HERE / "data" / "core_aeut.json"))["0"]
    legacy = {"QuickDraw Graphics Suite", "QuickDraw Graphics Supplemental Suite", "Table Suite",
              "Macintosh Connectivity Classes"}
    for s in suites:
        if s["name"] in legacy:
            continue  # not in scope for scripts (e.g. `node` stays a variable)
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
    return d


@lru_cache(None)
def standard_additions():
    return load_sdef(APP_SDEFS / "StandardAdditions.sdef", "StandardAdditions")


@lru_cache(None)
def app(name):
    p = APP_SDEFS / f"{name}.sdef"
    return load_sdef(p, name) if p.exists() else None


def lookup(words, i, target=None):
    """Longest match over target app -> StandardAdditions -> core."""
    found = []  # (dictionary rank, term)
    for rank, d in enumerate(([app(target)] if target else []) + [standard_additions(), core()]):
        if d is None:
            continue
        found += [(rank, t) for t in d.match(words, i)]
    if not found:
        return []
    n = max(len(t.words) for _, t in found)
    found = [(r, t) for r, t in found if len(t.words) == n]
    # longest wins; among equals, the closest dictionary wins (the tell
    # target's `folder` class over StandardAdditions' `folder` property)
    best = min(r for r, _ in found)
    return [t for r, t in found if r == best]
