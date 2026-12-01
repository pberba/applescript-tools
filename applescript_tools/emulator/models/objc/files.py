"""NSFileManager: file operations on the virtual disk."""

from __future__ import annotations

from applescript_tools.emulator.core import values as V
from applescript_tools.emulator.models.objc.runtime import new


class Files:
    """Mixed into ObjCBridge: `self.emu`, and its helpers (`text`, `path`,
    `string`, `data`, `download`, `read_file`, `write_file`)."""

    # ---- NSFileManager -----------------------------------------------------------------------

    def c_NSFileManager_defaultManager(self):
        return new("NSFileManager", None, "«NSFileManager»")

    def i_NSFileManager_fileExistsAtPath_(self, fm, path):
        p = self.path(path)
        found, assumed = self.emu.mac.vfs.probe(p)
        self.emu.event("file_check", path=p, test="exists", found=found, via="NSFileManager",
                       assumed=assumed or None)
        return found

    def i_NSFileManager_createDirectoryAtPath_withIntermediateDirectories_attributes_error_(self, fm, path, *rest):
        p = self.path(path)
        self.emu.event("mkdir", path=p, via="NSFileManager")
        self.emu.mac.vfs.mkdir(p)
        return True

    def i_NSFileManager_createFileAtPath_contents_attributes_(self, fm, path, contents=None, attrs=None):
        data = self.unwrap(contents)
        return self.write_file(self.path(path), data if isinstance(data, (bytes, str)) else b"", "NSFileManager")

    def i_NSFileManager_removeItemAtPath_error_(self, fm, path, err=None):
        p = self.path(path)
        self.emu.event("file_delete", path=p, via="NSFileManager")
        self.emu.mac.vfs.remove(p)
        return True

    def _copy(self, src, dst, move):
        s, d = self.path(src), self.path(dst)
        f = self.emu.mac.vfs.read(s)
        seq = self.emu.event("file_copy", src=s, path=d, move=move, via="NSFileManager")
        self.emu.mac.vfs.write(d, f.data if f else V.Unknown(f"contents of {s}"), seq=seq)
        if move:
            self.emu.mac.vfs.remove(s, moved=True)
        return True

    def i_NSFileManager_copyItemAtPath_toPath_error_(self, fm, src, dst, err=None):
        return self._copy(src, dst, False)

    def i_NSFileManager_moveItemAtPath_toPath_error_(self, fm, src, dst, err=None):
        return self._copy(src, dst, True)

    def i_NSFileManager_contentsOfDirectoryAtPath_error_(self, fm, path, err=None):
        p = self.path(path)
        self.emu.event("list_folder", path=p, via="NSFileManager")
        names, assumed = self.emu.mac.vfs.list_probed(p)
        if assumed:
            self.emu.update_event(len(self.emu.trace), entries=names, assumed=True)
        return new("NSArray", [self.string(n) for n in names])

    def i_NSFileManager_homeDirectoryForCurrentUser(self, fm):
        return new("NSURL", "file://" + self.emu.mac.home + "/")
