"""The emulator's in-memory filesystem. Nothing touches the real disk."""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from typing import Dict, Optional, Union

from applescript_tools.emulator.core.values import Unknown


@dataclass
class VFile:
    data: Union[bytes, Unknown]
    written: bool = False  # created or changed by the script (a "dropped" file)
    events: list = field(default_factory=list)  # seq of the events that touched it


class VFS:
    def __init__(self, home: str, boot_volume: str, folders=None, assume_rules=None, assume_default="emulated"):
        self.files: Dict[str, VFile] = {}
        self.dirs = {"/", "/tmp", "/Users", home}
        self.home = home
        self.boot_volume = boot_volume
        # --assume-files: paths the script looks for exist (unless it deleted
        # them), and unknown folders hold a placeholder entry
        self.assume = False
        self.deleted = set()
        # (path, VFile) of the files the script wrote and then deleted: still
        # dropped files, with what they held (a stage it runs and cleans up)
        self.removed = []
        self.assume_rules = assume_rules
        self.assume_default = assume_default
        # placeholder entries handed out so far: a default one is a file (a
        # leaf), one from a rule is a folder holding one default entry. So a
        # script walking folders recursively comes to an end.
        self.assumed_files = set()
        self.assumed_dirs = set()
        for folder in folders or []:  # [filesystem] folders of default_mac.toml
            self.mkdir(home + folder[1:] if folder.startswith("~") else folder)

    # ---- paths -------------------------------------------------------

    def norm(self, path: str) -> str:
        """A POSIX path from a POSIX or HFS (`Macintosh HD:Users:x`) one."""
        path = str(path)
        if path.startswith("~"):
            path = self.home + path[1:]
        if ":" in path and not path.startswith("/"):
            path = self.hfs_to_posix(path)
        trailing = path.endswith("/") and len(path) > 1
        path = posixpath.normpath(path)
        if path.startswith("//"):
            path = path[1:]
        if path == "/private/tmp" or path.startswith("/private/tmp/"):
            path = path[len("/private"):]
        return path + ("/" if trailing else "")

    def hfs_to_posix(self, hfs: str) -> str:
        parts = hfs.split(":")
        volume, rest = parts[0], parts[1:]
        rest = [p.replace("/", ":") for p in rest]
        base = "" if volume == self.boot_volume else "/Volumes/" + volume
        return base + "/" + "/".join(rest)

    def posix_to_hfs(self, path: str) -> str:
        path = str(path)
        is_dir = path.endswith("/")
        parts = [p.replace(":", "/") for p in path.strip("/").split("/") if p]
        if parts[:1] == ["Volumes"] and len(parts) > 1:
            hfs = ":".join(parts[1:2] + parts[2:])
            if len(parts) == 2:
                hfs += ":"
        else:
            hfs = ":".join([self.boot_volume] + parts)
            if not parts:
                hfs += ":"
        if is_dir and not hfs.endswith(":"):
            hfs += ":"
        return hfs

    # ---- files -------------------------------------------------------

    def exists(self, path: str) -> bool:
        p = self.norm(path).rstrip("/") or "/"
        return p in self.files or p in self.dirs

    def read(self, path: str) -> Optional[VFile]:
        return self.files.get(self.norm(path).rstrip("/"))

    def write(self, path: str, data, append=False, offset=None, seq=None) -> VFile:
        p = self.norm(path).rstrip("/")
        f = self.files.get(p)
        if f is None:
            f = self.files[p] = VFile(data=b"")
        if isinstance(data, Unknown) or isinstance(f.data, Unknown):
            f.data = data if not append else Unknown(f"contents of {p}")
        elif append:
            f.data = f.data + data
        elif offset is not None:
            base = bytearray(f.data)
            base[offset:offset + len(data)] = data
            f.data = bytes(base)
        else:
            f.data = data
        f.written = True
        self.deleted.discard(p)
        if seq is not None:
            f.events.append(seq)
        self.mkdir(posixpath.dirname(p))
        return f

    def mkdir(self, path: str):
        p = self.norm(path).rstrip("/") or "/"
        self.deleted.discard(p)
        while p not in self.dirs and p != "/":
            self.dirs.add(p)
            p = posixpath.dirname(p)

    def remove(self, path: str, moved: bool = False):
        """`moved`: the file is now at another path (`mv`), not gone."""
        p = self.norm(path).rstrip("/")
        f = self.files.pop(p, None)
        if f is not None and f.written and not moved:
            self.removed.append((p, f))
        self.dirs.discard(p)
        self.deleted.add(p)

    def probe(self, path: str, kind: str = "any"):
        """(found, assumed) for an existence check: kind is any, file, dir
        or nonempty. With `assume`, a path the script never deleted exists."""
        p = self.norm(path).rstrip("/") or "/"
        if kind == "dir":
            found = p in self.dirs
        elif kind in ("file", "nonempty"):
            f = self.files.get(p)
            found = f is not None and (kind == "file" or bool(f.data))
        else:
            found = p in self.files or p in self.dirs
        if found or not self.assume or p in self.deleted or any(p.startswith(d + "/") for d in self.deleted):
            return found, False
        if kind == "dir" and p in self.assumed_files:
            return False, False  # a placeholder file, not a folder
        return True, True

    def list_probed(self, path: str):
        """(names, assumed) for a folder listing. With `assume`, a folder the
        disk doesn't have holds one placeholder entry, named like what such
        a folder usually holds."""
        names = self.listdir(path)
        p = self.norm(path).rstrip("/") or "/"
        if names or not self.assume or p in self.deleted:
            return names, False
        if p in self.assumed_files:
            return [], False  # a placeholder file: nothing inside
        if p in self.assumed_dirs:
            entries, from_rule = [self.assume_default], False
        else:
            entries = placeholder_entries(p, self.assume_rules, self.assume_default)
            from_rule = entries != [self.assume_default]
        for name in entries:
            (self.assumed_dirs if from_rule else self.assumed_files).add(posixpath.join(p, name))
        return entries, True

    def listdir(self, path: str):
        p = self.norm(path).rstrip("/") or "/"
        names = set()
        for q in list(self.files) + list(self.dirs):
            if posixpath.dirname(q) == p and q != p:
                names.add(posixpath.basename(q))
        return sorted(names)


def placeholder_entries(folder: str, rules=None, default: str = "emulated"):
    """The entries an unknown folder pretends to hold (--assume-files): the
    first [[assume_files.rules]] glob matching the folder, else `default`."""
    if rules is None:
        from applescript_tools.emulator.mac.answers import DEFAULTS

        rules = (DEFAULTS.get("assume_files") or {}).get("rules") or []
    import fnmatch

    for rule in rules:
        if fnmatch.fnmatch(folder.rstrip("/"), rule.get("match", "")):
            return list(rule.get("entries") or [default])
    return [default]


def placeholder_entry(folder: str) -> str:
    return placeholder_entries(folder)[0]
