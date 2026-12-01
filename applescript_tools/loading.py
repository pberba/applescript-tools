"""Loading scripts, shared by the decompiler and the emulator: compiled
bytes in memory, source text, and password-protected zips as VirusTotal and
MalwareBazaar distribute samples (password `infected`). A sample read from a
zip is never written to disk: it's parsed from memory."""

from __future__ import annotations

import contextlib
import functools
import io
import os
import zipfile
from dataclasses import dataclass, field
from typing import Dict, Optional

DEFAULT_ZIP_PASSWORD = "infected"


def load_bytes(data: bytes):
    """The loaded object tree of a compiled script held in memory (what
    `Loader().load(path)` returns for a file)."""
    from applescript_tools.disassembler.engine import fasparser

    loader = fasparser.Loader()
    loader.f = io.BytesIO(data)
    loader.bigEndian = True
    loader.stack = fasparser.Stack()
    loader.loadTable = fasparser.FasLoadTable(loader)
    loader.loadTable.loadObject(0)
    return loader.stack.pop()


def decompile_bytes(data: bytes):
    """A `Script` AST from compiled script bytes."""
    from applescript_tools.decompiler import decompile_script

    with contextlib.redirect_stderr(io.StringIO()):
        return decompile_script(load_bytes(data)[-1], [])


def decode_source(data: bytes) -> str:
    """AppleScript source text: UTF-16 (with a BOM), UTF-8, else MacRoman
    (Script Editor's old default). Line endings are left alone."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace")
    head = data[:2000]
    if len(head) >= 4 and head.count(0) > len(head) // 4:
        # UTF-16 without a byte-order mark: every other byte is zero
        return data.decode("utf-16-le" if head[1::2].count(0) > head[0::2].count(0) else "utf-16-be", "replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("mac_roman")


def source_text(source: str) -> str:
    """AppleScript source as osascript reads it: without a `#!` line."""
    stripped = source.lstrip("\ufeff \t\r\n")
    if stripped.startswith("#!"):
        ends = [i for i in (stripped.find("\n"), stripped.find("\r")) if i >= 0]
        return stripped[min(ends) + 1:] if ends else ""
    return source


def parse_text(text: str):
    """A `Script` AST from AppleScript source, with the offline compiler.
    If the strict parse fails, lines the parser can't read are skipped:
    the script gets an `unparsed` list of (line, text, error)."""
    from applescript_tools.compiler import parse, parse_lenient

    text = source_text(text)
    try:
        script = parse(text)
        script.unparsed = []
        return script
    except Exception as strict:
        try:
            script, unparsed = parse_lenient(text)
        except Exception:
            raise strict
        script.unparsed = unparsed or [(None, "", f"{type(strict).__name__}: {strict}")]
        return script


def parse_source(data: bytes):
    return parse_text(decode_source(data))


def is_compiled(data: bytes) -> bool:
    return data.startswith(b"Fasd")


def is_jxa(data: bytes) -> bool:
    return b"JsOsaDAS" in data[:64]


@dataclass
class ZipSample:
    member: str  # the script's path inside the zip
    data: bytes
    files: Dict[str, bytes] = field(default_factory=dict)  # every member, for the virtual filesystem


def read_zip(path: str, password: Optional[str] = DEFAULT_ZIP_PASSWORD, member: Optional[str] = None) -> ZipSample:
    """Pick the script out of a (possibly encrypted) zip, in memory: the
    `member` given, else a bundle's main.scpt, else the only compiled
    script (AppleScript or JXA), else the only member."""
    files = _read_members(path, password)
    if member is not None:
        if member not in files:
            raise SystemExit(f"{member!r} is not in {path}; members: {', '.join(sorted(files)) or '(none)'}")
        return ZipSample(member, files[member], files)
    scripts = [n for n, d in files.items() if is_compiled(d) or is_jxa(d)]
    # a .scptd or .app bundle: the main script
    mains = [n for n in scripts if n.endswith("Contents/Resources/Scripts/main.scpt")]
    if len(mains) == 1:
        return ZipSample(mains[0], files[mains[0]], files)
    if len(scripts) == 1:
        return ZipSample(scripts[0], files[scripts[0]], files)
    if not scripts and len(files) == 1:  # e.g. AppleScript source text
        name = next(iter(files))
        return ZipSample(name, files[name], files)
    if not scripts:
        raise SystemExit(f"no compiled AppleScript in {path}; members: {', '.join(sorted(files)) or '(none)'}")
    raise SystemExit(f"several scripts in {path}; pick one with --zip-file: {', '.join(sorted(scripts))}")


def _read_members(path: str, password: Optional[str]) -> Dict[str, bytes]:
    """Every member of the zip, decrypted, in memory. The last two zips read
    are kept, so emulating several members of one zip (or one sample with
    several options) decrypts it once: Python's zip decryption is slow."""
    st = os.stat(path)
    return _read_members_cached(os.path.abspath(path), st.st_mtime_ns, st.st_size, password)


@functools.lru_cache(maxsize=2)
def _read_members_cached(path: str, mtime_ns: int, size: int, password: Optional[str]) -> Dict[str, bytes]:
    pwd = password.encode() if password else None
    try:
        with zipfile.ZipFile(path) as zf:
            return {i.filename: zf.read(i, pwd=pwd) for i in zf.infolist() if not i.is_dir()}
    except NotImplementedError:
        pass  # AES (compression type 99): not in the standard library
    except RuntimeError as e:
        raise SystemExit(f"cannot decrypt {path}: {e} (set the password with --zip-password)")
    try:
        import pyzipper  # type: ignore
    except ImportError:
        raise SystemExit(
            f"{path} is AES-encrypted, which Python's zipfile can't read. Install pyzipper "
            "(`uv run --with pyzipper …` or `pip install pyzipper`), "
            "or re-zip the sample with standard encryption."
        )
    try:
        with pyzipper.AESZipFile(path) as zf:
            if pwd:
                zf.setpassword(pwd)
            return {i.filename: zf.read(i) for i in zf.infolist() if not i.is_dir()}
    except RuntimeError as e:
        raise SystemExit(f"cannot decrypt {path}: {e} (set the password with --zip-password)")
