"""Finder: file operations on the virtual disk (duplicate, move, delete,
make, exists), and `name of …` of files and folders."""

from __future__ import annotations

import posixpath
import re
from typing import Optional

from applescript_tools import ast as A
from applescript_tools.ast import BinaryOpKind as B
from applescript_tools.emulator.core import values as V
from applescript_tools.emulator.core.render import RawText
from applescript_tools.emulator.models.apps.base import App, command

# Finder object classes that name a file system item
_ITEM_CLASSES = {"file", "cfol", "docf", "cobj", "alia", "ctnr", "appf", "cdis", "furl"}


class Finder(App):
    names = ("Finder", "com.apple.finder")

    @command("coreclon")
    def duplicate(self, d, p, seq):
        return self._copy(d, p, seq, move=False)

    @command("coremove")
    def move(self, d, p, seq):
        return self._copy(d, p, seq, move=True)

    def _copy(self, d, p, seq, move):
        emu, vfs = self.emu, self.emu.mac.vfs
        dest = self.path(p.get("insh"))
        sources = d if isinstance(d, list) else [d]
        results = []
        for item in sources:
            src = self.path(item)
            if src is None or dest is None:
                emu.update_event(seq, effect="unknown paths")
                return V.Unknown(f"Finder {'move' if move else 'duplicate'}", seq)
            target = posixpath.join(dest, posixpath.basename(src.rstrip("/")))
            f = vfs.read(src)
            data = f.data if f is not None else V.Unknown(f"contents of {src}")
            ev = emu.event("file_copy", src=src, path=target, move=move, via="Finder")
            if src.rstrip("/") in vfs.dirs:
                vfs.mkdir(target)
            else:
                vfs.write(target, data, seq=ev)
            if move:
                vfs.remove(src, moved=True)
            results.append(V.FileRef(target, "alias"))
        return results if isinstance(d, list) else results[0]

    def set(self, item, prop, value, seq):
        """`set name of <item> to …`: a rename on the virtual disk."""
        src = self.path(item)
        if prop != "pnam" or src is None or not isinstance(value, str):
            return
        emu, vfs = self.emu, self.emu.mac.vfs
        src = vfs.norm(src).rstrip("/")
        target = posixpath.join(posixpath.dirname(src), value)
        ev = emu.event("file_copy", src=src, path=target, move=True, via="Finder (rename)")
        inside = lambda p: p == src or p.startswith(src + "/")  # noqa: E731
        for d in sorted(filter(inside, vfs.dirs)):
            vfs.mkdir(target + d[len(src):])
            vfs.remove(d, moved=True)
        for p in list(filter(inside, vfs.files)):
            vfs.write(target + p[len(src):], vfs.files[p].data, seq=ev)
            vfs.remove(p, moved=True)

    @command("coredelo")
    def delete(self, d, p, seq):
        emu = self.emu
        items = d if isinstance(d, list) else [d]
        for item in items:
            path = self.path(item)
            if path is None:
                continue
            emu.event("file_delete", path=path, via="Finder (moved to Trash)")
            emu.mac.vfs.remove(path)
        return V.MISSING

    @command("corecrel")
    def make(self, d, p, seq):
        emu = self.emu
        cls = p.get("kocl")
        cls = cls.code if isinstance(cls, V.Constant) else None
        base = self.path(p.get("insh"))
        props = p.get("prdt")
        name = None
        if isinstance(props, V.Record):
            name = props.fields.get("pnam", props.fields.get("name"))
        if base is None or not isinstance(name, str):
            return V.Unknown("new Finder item", seq)
        path = posixpath.join(base, name)
        if cls == "cfol":
            emu.event("mkdir", path=path, via="Finder")
            emu.mac.vfs.mkdir(path)
        else:
            ev = emu.event("file_write", path=path, size=0, via="Finder make")
            emu.mac.vfs.write(path, b"", seq=ev)
        return V.FileRef(path, "alias")

    @command("coredoex")
    def exists(self, d, p, seq):
        path = self.path(d)
        if path is None:
            return V.Unknown("exists", seq)
        exists, assumed = self.emu.mac.vfs.probe(path)
        self.emu.update_event(seq, value=exists, answered_by="assumed" if assumed else "vfs")
        self.emu.event("file_check", path=path, test="exists", found=exists, via="Finder", assumed=assumed or None)
        return exists

    @command("aevtodoc")
    def open(self, d, p, seq):
        for item in d if isinstance(d, list) else [d]:
            self.emu.event("open", target=self.path(item) or self.emu.render(item), via="Finder")
        return V.MISSING

    @command("fndrempt")
    def empty_trash(self, d, p, seq):
        self.emu.event("file_delete", path=self.emu.mac.home + "/.Trash", via="Finder empty trash")
        return V.MISSING

    # ---- get ------------------------------------------------------------------

    def get(self, src: str, node):
        if src.strip() == "name of startup disk":
            return True, self.emu.answers.profile["boot_volume"], "profile"
        found, value = self._get(node)
        return found, value, "vfs"

    def _get(self, node):
        vfs = self.emu.mac.vfs
        # name of every file of <folder>
        if (isinstance(node, A.BinaryOp) and node.op is B.GET_PROPERTY and isinstance(node.left, A.Keyword)
                and isinstance(node.right, A.BinaryOp) and node.right.op is B.EVERY):
            prop, every = node.left.value, node.right
            folder = self.node_path(every.left)
            cls = every.right.value if isinstance(every.right, A.Keyword) else "cobj"
            if folder is None or prop not in ("pnam", "nmxt"):
                return False, None
            names = []
            for name in vfs.list_probed(folder)[0]:
                full = posixpath.join(folder, name)
                is_dir = full in vfs.dirs
                if cls in ("file", "docf") and is_dir or cls == "cfol" and not is_dir:
                    continue
                names.append(name if prop == "pnam" else posixpath.splitext(name)[1].lstrip("."))
            return True, names
        # name of <item>
        if isinstance(node, A.BinaryOp) and node.op is B.GET_PROPERTY and isinstance(node.left, A.Keyword):
            path = self.node_path(node.right)
            if path is not None and node.left.value == "pnam":
                return True, posixpath.basename(path.rstrip("/")) or self.emu.answers.profile["boot_volume"]
            if path is not None and node.left.value == "nmxt":
                return True, posixpath.splitext(path.rstrip("/"))[1].lstrip(".")
        return False, None

    # ---- paths ----------------------------------------------------------------

    def path(self, v) -> Optional[str]:
        """The POSIX path of a Finder item value, when it can be known."""
        if isinstance(v, V.FileRef):
            return v.path
        if isinstance(v, V.Specifier):
            return self.node_path(v.node)
        if isinstance(v, str):
            return self.emu.mac.vfs.norm(v)
        return None

    def node_path(self, node) -> Optional[str]:
        emu = self.emu
        home = emu.mac.home
        if isinstance(node, A.Keyword):
            return {"desk": home + "/Desktop", "home": home, "sdsk": "/", "trsh": home + "/.Trash"}.get(node.value)
        if isinstance(node, RawText):
            m = re.fullmatch(r'POSIX file "(.*)"', node.text)
            return m.group(1) if m else None
        if isinstance(node, A.StringLiteral):
            return emu.mac.vfs.norm(node.value)
        if isinstance(node, A.BinaryOp) and node.op is B.COERCE:
            return self.node_path(node.left)
        if isinstance(node, A.BinaryOp) and node.op is B.GET_PROPERTY:
            left, right = node.left, node.right
            at_root = isinstance(right, (A.VariableRef, A.AppRef)) and getattr(right, "name", "") in ("__it__", "Finder")
            if isinstance(left, A.Keyword) and at_root:
                return self.node_path(left)
            if isinstance(left, A.BinaryOp) and left.op in (B.GET_INDEXED, B.BY_NAME):
                cls = left.left.value if isinstance(left.left, A.Keyword) else None
                key = left.right.value if isinstance(left.right, A.StringLiteral) else None
                if cls not in _ITEM_CLASSES or key is None:
                    return None
                if cls == "cdis":
                    return "/" if key == emu.answers.profile["boot_volume"] else "/Volumes/" + key
                if at_root:
                    if ":" in key or key.startswith("/"):
                        return emu.mac.vfs.norm(key)
                    return None
                base = self.node_path(right)
                return None if base is None else posixpath.join(base, key)
        return None
